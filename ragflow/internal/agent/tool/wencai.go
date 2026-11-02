//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package tool

import (
	"bytes"
	"context"
	"embed"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"strings"
	"time"

	"github.com/cloudwego/eino/components/tool"
	"github.com/cloudwego/eino/schema"
)

const (
	wencaiToolName         = "iwencai"
	defaultWencaiTopN      = 10
	defaultWencaiQueryType = "stock"
	maxWencaiCookieLength  = 16_384
	wencaiRequestTimeout   = 12 * time.Second
)

//go:embed wencai_bridge.py
var wencaiBridge embed.FS

const wencaiToolDescription = `
iwencai search: search platform is committed to providing hundreds of millions of investors with the most timely, accurate and comprehensive information, covering news, announcements, research reports, blogs, forums, Weibo, characters, etc.
robo-advisor intelligent stock selection platform: through AI technology, is committed to providing investors with intelligent stock selection, quantitative investment, main force tracking, value investment, technical analysis and other types of stock selection technologies.
fund selection platform: through AI technology, is committed to providing excellent fund, value investment, quantitative analysis and other fund selection technologies for foundation citizens.
`

var wencaiQueryTypes = map[string]struct{}{
	"stock":            {},
	"zhishu":           {},
	"fund":             {},
	"hkstock":          {},
	"usstock":          {},
	"threeboard":       {},
	"conbond":          {},
	"insurance":        {},
	"futures":          {},
	"lccp":             {},
	"foreign_exchange": {},
}

// wencaiParams mirrors Python WenCaiParam. Query is model-provided runtime
// input; top_n and query_type are Canvas node configuration.
type wencaiParams struct {
	Query     string `json:"query"`
	TopN      int    `json:"top_n"`
	QueryType string `json:"query_type"`
}

type wencaiEnvelope struct {
	Report string `json:"report"`
	Error  string `json:"_ERROR,omitempty"`
}

// WencaiTool exposes the WenCai tool contract. The provider implementation is
// the same pinned HTTPS Python package used by the Canvas tool.
type WencaiTool struct {
	defaults     wencaiParams
	search       func(context.Context, wencaiParams, string) (string, error)
	cookieSource func() string
}

var _ ToolComponent = (*WencaiTool)(nil)

func NewWencaiTool() *WencaiTool {
	return newWencaiTool(wencaiParams{})
}

func newWencaiTool(defaults wencaiParams) *WencaiTool {
	if defaults.TopN == 0 {
		defaults.TopN = defaultWencaiTopN
	}
	if strings.TrimSpace(defaults.QueryType) == "" {
		defaults.QueryType = defaultWencaiQueryType
	}
	return &WencaiTool{
		defaults: defaults,
		search:   runWencaiSearch,
		cookieSource: func() string {
			return os.Getenv("WENCAI_COOKIE")
		},
	}
}

// Info exposes only Python meta.parameters. Node configuration does not
// belong in the model-emitted function-call schema.
func (w *WencaiTool) Info(_ context.Context) (*schema.ToolInfo, error) {
	return &schema.ToolInfo{
		Name: wencaiToolName,
		Desc: strings.TrimSpace(wencaiToolDescription),
		ParamsOneOf: schema.NewParamsOneOfByParams(map[string]*schema.ParameterInfo{
			"query": {
				Type:     schema.String,
				Desc:     "The question/conditions to select stocks.",
				Required: true,
			},
		}),
	}, nil
}

// InvokableRun returns live WenCai results or an explicit, sanitized error.
func (w *WencaiTool) InvokableRun(ctx context.Context, argsJSON string, _ ...tool.Option) (string, error) {
	select {
	case <-ctx.Done():
		err := ctx.Err()
		return wencaiErrJSON(err), err
	default:
	}

	params := w.defaults
	if strings.TrimSpace(argsJSON) != "" {
		var runtimeParams wencaiParams
		if err := json.Unmarshal([]byte(argsJSON), &runtimeParams); err != nil {
			err = fmt.Errorf("wencai: parse arguments: %w", err)
			return wencaiErrJSON(err), err
		}
		params = mergeWencaiParams(params, runtimeParams)
	}
	params.Query = strings.TrimSpace(params.Query)
	if params.Query == "" {
		return wencaiJSON(wencaiEnvelope{Report: ""}), nil
	}
	if params.TopN <= 0 {
		err := errors.New("wencai: top_n must be a positive integer")
		return wencaiErrJSON(err), err
	}
	if !isWencaiQueryTypeSupported(params.QueryType) {
		err := fmt.Errorf("wencai: unsupported query_type %q", params.QueryType)
		return wencaiErrJSON(err), err
	}
	cookie := ""
	if w.cookieSource != nil {
		cookie = strings.TrimSpace(w.cookieSource())
	}
	if !validWencaiCookie(cookie) {
		err := errors.New("wencai: a valid WENCAI_COOKIE must be configured in the server secret environment")
		return wencaiErrJSON(err), err
	}
	search := w.search
	if search == nil {
		search = runWencaiSearch
	}
	report, err := search(ctx, params, cookie)
	if err != nil {
		if ctx.Err() != nil {
			err = ctx.Err()
		} else if kind := safeWencaiErrorType(err.Error()); kind != "" {
			err = fmt.Errorf("wencai: request failed (%s); check the server credential and provider availability", kind)
		} else {
			err = errors.New("wencai: provider request failed; check the server credential and provider availability")
		}
		return wencaiErrJSON(err), err
	}
	return wencaiJSON(wencaiEnvelope{Report: report}), nil
}

func runWencaiSearch(ctx context.Context, params wencaiParams, cookie string) (string, error) {
	if ctx == nil {
		ctx = context.Background()
	}
	requestContext, cancel := context.WithTimeout(ctx, wencaiRequestTimeout)
	defer cancel()
	bridge, err := wencaiBridge.ReadFile("wencai_bridge.py")
	if err != nil {
		return "", errors.New("embedded WenCai bridge is unavailable")
	}
	payload, err := json.Marshal(map[string]any{
		"query":      params.Query,
		"query_type": params.QueryType,
		"top_n":      params.TopN,
	})
	if err != nil {
		return "", errors.New("unable to encode WenCai request")
	}
	cmd := exec.CommandContext(requestContext, "python3", "-c", string(bridge))
	cmd.Stdin = bytes.NewReader(payload)
	cmd.Env = wencaiChildEnvironment(cookie)
	output, err := cmd.Output()
	if requestContext.Err() != nil {
		return "", requestContext.Err()
	}
	if err != nil {
		return "", errors.New("WenCai Python bridge failed")
	}
	var response struct {
		Report    string `json:"report"`
		ErrorType string `json:"error_type"`
	}
	if err := json.Unmarshal(output, &response); err != nil {
		return "", errors.New("WenCai Python bridge returned an invalid response")
	}
	if response.ErrorType != "" {
		return "", errors.New(response.ErrorType)
	}
	return response.Report, nil
}

func wencaiChildEnvironment(cookie string) []string {
	allowed := []string{"PATH", "HOME", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR", "TMPDIR"}
	env := make([]string, 0, len(allowed)+1)
	for _, name := range allowed {
		if value, ok := os.LookupEnv(name); ok {
			env = append(env, name+"="+value)
		}
	}
	return append(env, "WENCAI_COOKIE="+cookie)
}

func validWencaiCookie(cookie string) bool {
	if cookie == "" || len(cookie) > maxWencaiCookieLength || strings.ContainsAny(cookie, "\r\n") {
		return false
	}
	fields := make(map[string]struct{})
	for _, part := range strings.Split(cookie, ";") {
		key, value, found := strings.Cut(part, "=")
		if found && strings.TrimSpace(value) != "" {
			fields[strings.ToLower(strings.TrimSpace(key))] = struct{}{}
		}
	}
	for _, required := range []string{"user", "userid", "ticket"} {
		if _, ok := fields[required]; !ok {
			return false
		}
	}
	return true
}

func safeWencaiErrorType(value string) string {
	if len(value) == 0 || len(value) > 80 {
		return ""
	}
	for _, char := range value {
		if (char < 'A' || char > 'Z') && (char < 'a' || char > 'z') && char != '_' {
			return ""
		}
	}
	return value
}

func mergeWencaiParams(defaults, params wencaiParams) wencaiParams {
	if params.Query == "" {
		params.Query = defaults.Query
	}
	if params.TopN == 0 {
		params.TopN = defaults.TopN
	}
	if strings.TrimSpace(params.QueryType) == "" {
		params.QueryType = defaults.QueryType
	}
	return params
}

// ComponentSpec returns the Python-compatible WenCai Canvas surface.
func (w *WencaiTool) ComponentSpec() ComponentSpec {
	return ComponentSpec{
		Inputs: map[string]string{
			"query": "The question/conditions to select stocks.",
		},
		Outputs: map[string]string{
			"report": "WenCai query report.",
		},
		InputForm: map[string]any{
			"query": map[string]any{
				"name": "Query",
				"type": "line",
			},
		},
	}
}

// BuildComponentOutputs converts WenCai's complete tool envelope into its
// public Canvas outputs.
func (w *WencaiTool) BuildComponentOutputs(envelope map[string]any) map[string]any {
	report, _ := envelope["report"].(string)
	return map[string]any{"report": report}
}

func isWencaiQueryTypeSupported(queryType string) bool {
	_, ok := wencaiQueryTypes[queryType]
	return ok
}

func wencaiJSON(env wencaiEnvelope) string {
	b, err := json.Marshal(env)
	if err != nil {
		return fmt.Sprintf(`{"_ERROR":"wencai: marshal result: %s"}`, err)
	}
	return string(b)
}

func wencaiErrJSON(err error) string {
	return wencaiJSON(wencaiEnvelope{Error: err.Error()})
}
