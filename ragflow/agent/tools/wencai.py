#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
import os
from abc import ABC

from agent.tools.base import ToolBase, ToolMeta, ToolParamBase
from common.connection_utils import timeout

_COOKIE_FIELDS = {"user", "userid", "ticket"}
_MAX_COOKIE_LENGTH = 16_384


def _validate_wencai_cookie(cookie: str) -> bool:
    if not cookie or len(cookie) > _MAX_COOKIE_LENGTH or "\r" in cookie or "\n" in cookie:
        return False
    fields = set()
    for part in cookie.split(";"):
        name, separator, value = part.partition("=")
        if separator and value.strip():
            fields.add(name.strip().lower())
    return _COOKIE_FIELDS.issubset(fields)


def _format_wencai_result(result, top_n: int) -> str:
    if result is None:
        return "No matching records."
    if hasattr(result, "head") and hasattr(result, "to_string"):
        if getattr(result, "empty", False):
            return "No matching records."
        return result.head(top_n).to_string(
            index=False,
            max_rows=top_n,
            max_cols=50,
            max_colwidth=160,
        )
    if isinstance(result, dict):
        sections = []
        for name, value in result.items():
            rendered = _format_wencai_result(value, top_n)
            if rendered != "No matching records.":
                sections.append(f"{name}:\n{rendered}")
        return "\n\n".join(sections) if sections else "No matching records."
    return str(result)[:12_000]


class WenCaiParam(ToolParamBase):
    """
    Define the WenCai component parameters.
    """

    def __init__(self):
        self.meta: ToolMeta = {
            "name": "iwencai",
            "description": """
iwencai search: search platform is committed to providing hundreds of millions of investors with the most timely, accurate and comprehensive information, covering news, announcements, research reports, blogs, forums, Weibo, characters, etc.
robo-advisor intelligent stock selection platform: through AI technology, is committed to providing investors with intelligent stock selection, quantitative investment, main force tracking, value investment, technical analysis and other types of stock selection technologies.
fund selection platform: through AI technology, is committed to providing excellent fund, value investment, quantitative analysis and other fund selection technologies for foundation citizens.
""",
            "parameters": {"query": {"type": "string", "description": "The question/conditions to select stocks.", "default": "{sys.query}", "required": True}},
        }
        super().__init__()
        self.top_n = 10
        self.query_type = "stock"

    def check(self):
        self.check_positive_integer(self.top_n, "Top N")
        self.check_valid_value(self.query_type, "Query type", ["stock", "zhishu", "fund", "hkstock", "usstock", "threeboard", "conbond", "insurance", "futures", "lccp", "foreign_exchange"])

    def get_input_form(self) -> dict[str, dict]:
        return {"query": {"name": "Query", "type": "line"}}


class WenCai(ToolBase, ABC):
    component_name = "WenCai"

    @timeout(int(os.environ.get("COMPONENT_EXEC_TIMEOUT", "12")))
    def _invoke(self, **kwargs):
        if self.check_if_canceled("WenCai processing"):
            return

        query = str(kwargs.get("query") or "").strip()
        if not query:
            self.set_output("report", "")
            return ""

        cookie = os.environ.get("WENCAI_COOKIE", "").strip()
        if not _validate_wencai_cookie(cookie):
            error = "WenCai requires a valid WENCAI_COOKIE configured in the server secret environment."
            self.set_output("_ERROR", error)
            return error

        try:
            import pywencai

            top_n = int(self._param.top_n)
            result = pywencai.get(
                query=query,
                query_type=self._param.query_type,
                perpage=str(top_n),
                cookie=cookie,
                loop=False,
                retry=1,
                sleep=0,
                log=False,
                strict=True,
                request_params={"allow_redirects": False},
            )
            report = _format_wencai_result(result, top_n)
            self.set_output("report", report)
            return report
        except Exception as exc:  # noqa: BLE001 - sanitize provider exceptions before exposing them
            # Provider exceptions can contain signed URLs or response fragments.
            # Keep those details, and the account cookie, out of Canvas output/logs.
            error = f"WenCai request failed ({type(exc).__name__}); check the server-side credential and provider availability."
            self.set_output("_ERROR", error)
            return error

    def thoughts(self) -> str:
        return "Pulling live financial data for `{}`.".format(self.get_input().get("query", "-_-!"))
