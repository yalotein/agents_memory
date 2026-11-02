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
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestWencai_NonemptyQueryRequiresCookie(t *testing.T) {
	t.Parallel()
	ctx := t.Context()

	wencai := NewWencaiTool()
	wencai.cookieSource = func() string { return "" }
	wencai.search = func(context.Context, wencaiParams, string) (string, error) {
		t.Fatal("provider must not be called without a Cookie")
		return "", nil
	}
	out, err := wencai.InvokableRun(ctx, `{"query":"商业航天"}`)
	if err == nil || !strings.Contains(err.Error(), "WENCAI_COOKIE") {
		t.Fatalf("err = %v, want an explicit missing-cookie error (out=%s)", err, out)
	}
	var env wencaiEnvelope
	if jsonErr := json.Unmarshal([]byte(out), &env); jsonErr != nil {
		t.Fatalf("output is not valid JSON: %v (raw=%s)", jsonErr, out)
	}
	if env.Report != "" || env.Error != err.Error() {
		t.Fatalf("envelope = %+v, want empty report and matching _ERROR", env)
	}
}

func TestWencai_ValidCookieRunsProviderAndReturnsReport(t *testing.T) {
	t.Parallel()
	const cookie = "user=opaque-user; userid=opaque-id; ticket=opaque-ticket"
	wencai := newWencaiTool(wencaiParams{TopN: 7, QueryType: "fund"})
	wencai.cookieSource = func() string { return cookie }
	called := false
	wencai.search = func(_ context.Context, params wencaiParams, gotCookie string) (string, error) {
		called = true
		if params.Query != "科技主题基金" || params.TopN != 7 || params.QueryType != "fund" {
			t.Fatalf("params = %+v, want query and node defaults", params)
		}
		if gotCookie != cookie {
			t.Fatal("provider did not receive the server cookie")
		}
		return "fund report", nil
	}
	out, err := wencai.InvokableRun(t.Context(), `{"query":"科技主题基金"}`)
	if err != nil {
		t.Fatalf("InvokableRun: %v (out=%s)", err, out)
	}
	var envelope wencaiEnvelope
	if err := json.Unmarshal([]byte(out), &envelope); err != nil {
		t.Fatalf("output is not valid JSON: %v (raw=%s)", err, out)
	}
	if !called || envelope.Report != "fund report" || envelope.Error != "" {
		t.Fatalf("called=%v envelope=%+v", called, envelope)
	}
	if strings.Contains(out, cookie) {
		t.Fatal("result leaked the server cookie")
	}
}

func TestWencai_ProviderErrorIsSanitized(t *testing.T) {
	t.Parallel()
	const cookie = "user=opaque-user; userid=opaque-id; ticket=opaque-ticket"
	wencai := NewWencaiTool()
	wencai.cookieSource = func() string { return cookie }
	wencai.search = func(context.Context, wencaiParams, string) (string, error) {
		return "", errors.New("provider error: " + cookie + " https://signed.example/token")
	}
	out, err := wencai.InvokableRun(t.Context(), `{"query":"商业航天"}`)
	if err == nil || !strings.Contains(err.Error(), "provider request failed") {
		t.Fatalf("err = %v, want sanitized provider failure (out=%s)", err, out)
	}
	if strings.Contains(out, cookie) || strings.Contains(out, "signed.example") {
		t.Fatalf("provider error leaked sensitive data: %s", out)
	}
}

func TestWencai_RejectsMalformedCookieBeforeProvider(t *testing.T) {
	t.Parallel()
	wencai := NewWencaiTool()
	wencai.cookieSource = func() string { return "user=u; userid=i\r\nX-Evil: yes; ticket=t" }
	wencai.search = func(context.Context, wencaiParams, string) (string, error) {
		t.Fatal("provider must not be called with a malformed cookie")
		return "", nil
	}
	_, err := wencai.InvokableRun(t.Context(), `{"query":"商业航天"}`)
	if err == nil || !strings.Contains(err.Error(), "WENCAI_COOKIE") {
		t.Fatalf("err = %v, want malformed-cookie rejection", err)
	}
}

func TestWencai_RejectsEmptyRequiredCookieValues(t *testing.T) {
	t.Parallel()
	for _, cookie := range []string{
		"user=; userid=i; ticket=t",
		"user=u; userid= ; ticket=t",
		"user=u; userid=i; ticket=",
	} {
		if validWencaiCookie(cookie) {
			t.Errorf("validWencaiCookie(%q) = true, want false", cookie)
		}
	}
}

func TestWencai_PythonBridgeReceivesOnlyAllowlistedEnvironment(t *testing.T) {
	t.Parallel()
	env := wencaiChildEnvironment("user=u; userid=i; ticket=t")
	joined := strings.Join(env, "\n")
	if !strings.Contains(joined, "WENCAI_COOKIE=user=u; userid=i; ticket=t") {
		t.Fatal("child environment is missing the WenCai cookie")
	}
	for _, forbidden := range []string{"OPENAI_API_KEY=", "RAGFLOW_API_KEY=", "SUPABASE_ANON_KEY="} {
		if strings.Contains(joined, forbidden) {
			t.Fatalf("child environment inherited unrelated secret %q", forbidden)
		}
	}
}

func TestWencai_RunnerPassesEmbeddedBridgePayloadAndSecret(t *testing.T) {
	tempDir := t.TempDir()
	python := filepath.Join(tempDir, "python3")
	payloadFile := filepath.Join(tempDir, "payload.json")
	bridgeFile := filepath.Join(tempDir, "bridge.py")
	cookieFile := filepath.Join(tempDir, "cookie")
	leakedSecretFile := filepath.Join(tempDir, "leaked-secret")
	script := "#!/bin/sh\n" +
		"[ \"$1\" = \"-c\" ] || exit 41\n" +
		"printf '%s' \"$2\" > " + shellQuote(bridgeFile) + "\n" +
		"cat > " + shellQuote(payloadFile) + "\n" +
		"printf '%s' \"$WENCAI_COOKIE\" > " + shellQuote(cookieFile) + "\n" +
		"if [ \"${OPENAI_API_KEY+x}\" = x ]; then printf leaked > " + shellQuote(leakedSecretFile) + "; fi\n" +
		"printf '%s' '{\"report\":\"bridge report\"}'\n"
	if err := os.WriteFile(python, []byte(script), 0o700); err != nil {
		t.Fatalf("write fake Python executable: %v", err)
	}
	t.Setenv("PATH", tempDir+string(os.PathListSeparator)+"/usr/bin:/bin")
	t.Setenv("OPENAI_API_KEY", "must-not-be-inherited")
	const cookie = "user=u; userid=i; ticket=t"
	report, err := runWencaiSearch(t.Context(), wencaiParams{
		Query: "商业航天", TopN: 4, QueryType: "stock",
	}, cookie)
	if err != nil {
		t.Fatalf("runWencaiSearch: %v", err)
	}
	if report != "bridge report" {
		t.Fatalf("report = %q, want bridge report", report)
	}
	payload, err := os.ReadFile(payloadFile)
	if err != nil {
		t.Fatalf("read bridge payload: %v", err)
	}
	var got wencaiParams
	if err := json.Unmarshal(payload, &got); err != nil {
		t.Fatalf("decode bridge payload %q: %v", payload, err)
	}
	if got.Query != "商业航天" || got.TopN != 4 || got.QueryType != "stock" {
		t.Fatalf("bridge payload = %+v", got)
	}
	bridge, err := os.ReadFile(bridgeFile)
	if err != nil || !strings.Contains(string(bridge), "pywencai.get") {
		t.Fatalf("embedded bridge source not passed to Python: err=%v", err)
	}
	gotCookie, err := os.ReadFile(cookieFile)
	if err != nil || string(gotCookie) != cookie {
		t.Fatalf("child cookie = %q, err=%v", gotCookie, err)
	}
	if _, err := os.Stat(leakedSecretFile); !os.IsNotExist(err) {
		t.Fatalf("unrelated application secret reached the child process: stat err=%v", err)
	}
}

func shellQuote(value string) string {
	return "'" + strings.ReplaceAll(value, "'", "'\\''") + "'"
}

func TestWencai_EmptyQueryIsNoop(t *testing.T) {
	t.Parallel()
	for _, args := range []string{`{"query":""}`, `{}`, ``} {
		out, err := NewWencaiTool().InvokableRun(t.Context(), args)
		if err != nil {
			t.Fatalf("InvokableRun(%q) errored: %v (out=%s)", args, err, out)
		}
		var env wencaiEnvelope
		if jsonErr := json.Unmarshal([]byte(out), &env); jsonErr != nil {
			t.Fatalf("output is not valid JSON: %v (raw=%s)", jsonErr, out)
		}
		if env.Report != "" || env.Error != "" {
			t.Fatalf("envelope = %+v, want empty report and no error", env)
		}
	}
}

func TestWencai_RejectsMalformedJSON(t *testing.T) {
	t.Parallel()
	ctx := t.Context()

	out, err := NewWencaiTool().InvokableRun(ctx, `{not json`)
	if err == nil {
		t.Fatal("expected malformed JSON error")
	}
	if !strings.Contains(err.Error(), "parse arguments") {
		t.Fatalf("err = %q, want parse arguments", err.Error())
	}
	var env wencaiEnvelope
	if jsonErr := json.Unmarshal([]byte(out), &env); jsonErr != nil {
		t.Fatalf("output is not valid JSON: %v (raw=%s)", jsonErr, out)
	}
	if env.Error == "" {
		t.Fatal("_ERROR is empty, want parse error")
	}
}

func TestWencai_RespectsCanceledContext(t *testing.T) {
	t.Parallel()
	ctx := t.Context()

	ctx, cancel := context.WithCancel(ctx)
	cancel()
	out, err := NewWencaiTool().InvokableRun(ctx, `{"query":"商业航天"}`)
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("err = %v, want context.Canceled", err)
	}
	var env wencaiEnvelope
	if jsonErr := json.Unmarshal([]byte(out), &env); jsonErr != nil {
		t.Fatalf("output is not valid JSON: %v (raw=%s)", jsonErr, out)
	}
	if env.Error != context.Canceled.Error() {
		t.Fatalf("_ERROR = %q, want %q", env.Error, context.Canceled.Error())
	}
}

func TestWencai_InfoMatchesPythonMeta(t *testing.T) {
	t.Parallel()
	ctx := t.Context()

	info, err := NewWencaiTool().Info(ctx)
	if err != nil {
		t.Fatalf("Info: %v", err)
	}
	if info.Name != "iwencai" {
		t.Fatalf("Name = %q, want iwencai", info.Name)
	}
	if strings.Contains(info.Desc, "STUB") || strings.Contains(info.Desc, "unsupported") {
		t.Fatalf("Desc still exposes stub behavior: %q", info.Desc)
	}
	schema, err := info.ParamsOneOf.ToJSONSchema()
	if err != nil {
		t.Fatalf("ToJSONSchema: %v", err)
	}
	raw, err := json.Marshal(schema)
	if err != nil {
		t.Fatalf("marshal schema: %v", err)
	}
	params := string(raw)
	if !strings.Contains(params, `"query"`) || !strings.Contains(params, `"required":["query"]`) {
		t.Fatalf("schema does not require query: %s", params)
	}
	if strings.Contains(params, `"top_n"`) || strings.Contains(params, `"query_type"`) {
		t.Fatalf("schema leaked node parameters: %s", params)
	}
}

func TestWencai_BuildByNameAcceptsNodeParams(t *testing.T) {
	t.Parallel()

	built, err := BuildByName("wencai", map[string]any{
		"top_n":      float64(20),
		"query_type": "fund",
	})
	if err != nil {
		t.Fatalf("BuildByName: %v", err)
	}
	wencai, ok := built.(*WencaiTool)
	if !ok {
		t.Fatalf("built type = %T, want *WencaiTool", built)
	}
	if wencai.defaults.TopN != 20 {
		t.Fatalf("defaults.TopN = %d, want 20", wencai.defaults.TopN)
	}
	if wencai.defaults.QueryType != "fund" {
		t.Fatalf("defaults.QueryType = %q, want fund", wencai.defaults.QueryType)
	}
}

func TestWencai_BuildByNameUsesPythonDefaults(t *testing.T) {
	t.Parallel()

	built, err := BuildByName("wencai", nil)
	if err != nil {
		t.Fatalf("BuildByName: %v", err)
	}
	wencai := built.(*WencaiTool)
	if wencai.defaults.TopN != 10 || wencai.defaults.QueryType != "stock" {
		t.Fatalf("defaults = %+v, want top_n=10 query_type=stock", wencai.defaults)
	}
}

func TestWencai_BuildByNameRejectsInvalidNodeParams(t *testing.T) {
	t.Parallel()

	cases := []struct {
		name   string
		params map[string]any
	}{
		{name: "zero top_n", params: map[string]any{"top_n": 0}},
		{name: "fractional top_n", params: map[string]any{"top_n": 1.5}},
		{name: "string top_n", params: map[string]any{"top_n": "10"}},
		{name: "invalid query_type", params: map[string]any{"query_type": "crypto"}},
		{name: "non-string query_type", params: map[string]any{"query_type": 1}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			if _, err := BuildByName("wencai", tc.params); err == nil {
				t.Fatalf("BuildByName(%v) succeeded, want validation error", tc.params)
			}
		})
	}
}

func TestWencai_BuildByNameIgnoresUnrelatedCanvasParams(t *testing.T) {
	t.Parallel()

	built, err := BuildByName("wencai", map[string]any{
		"top_n":   float64(20),
		"outputs": map[string]any{"report": map[string]any{}},
		"setups":  map[string]any{"query": "configured query"},
	})
	if err != nil {
		t.Fatalf("BuildByName: %v", err)
	}
	wencai := built.(*WencaiTool)
	if wencai.defaults.TopN != 20 {
		t.Fatalf("defaults.TopN = %d, want 20", wencai.defaults.TopN)
	}
}

func TestWencai_ComponentContract(t *testing.T) {
	t.Parallel()

	wencai := NewWencaiTool()
	spec := wencai.ComponentSpec()
	if _, ok := spec.Inputs["query"]; !ok {
		t.Fatalf("component inputs missing query: %#v", spec.Inputs)
	}
	if _, ok := spec.Outputs["report"]; !ok {
		t.Fatalf("component outputs missing report: %#v", spec.Outputs)
	}
	query, ok := spec.InputForm["query"].(map[string]any)
	if !ok || query["name"] != "Query" || query["type"] != "line" {
		t.Fatalf("query input form = %#v", spec.InputForm["query"])
	}
	outputs := wencai.BuildComponentOutputs(map[string]any{
		"report":        "market report",
		"tool_metadata": map[string]any{"request_id": "request-1"},
	})
	if outputs["report"] != "market report" {
		t.Fatalf("component outputs = %#v", outputs)
	}
}

func TestWencai_MergeDefaults(t *testing.T) {
	t.Parallel()

	got := mergeWencaiParams(
		wencaiParams{Query: "configured", TopN: 20, QueryType: "fund"},
		wencaiParams{Query: "商业航天"},
	)
	if got.Query != "商业航天" || got.TopN != 20 || got.QueryType != "fund" {
		t.Fatalf("merged params = %+v", got)
	}
}
