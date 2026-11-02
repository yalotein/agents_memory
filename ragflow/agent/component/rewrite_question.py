#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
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
import asyncio
import logging
import os

from common.connection_utils import timeout
from rag.llm.chat_model import ERROR_PREFIX

from agent.component.llm import LLM, LLMParam

_logger = logging.getLogger(__name__)


class RewriteQuestionParam(LLMParam):
    """Parameters for rewriting the current user query using chat context."""

    def __init__(self):
        super().__init__()
        self.llm_id = ""
        self.sys_prompt = ""
        self.prompts = [{"role": "user", "content": "{sys.query}"}]
        self.cite = False
        self.language = ""
        self.message_history_window_size = 6
        self.temperature = 0.1
        self.top_p = 0.3
        self.frequency_penalty = 0.7
        self.presence_penalty = 0.4
        self.max_tokens = 256
        self.outputs = {"content": {"type": "string", "value": ""}}

    def check(self):
        super().check()
        if not isinstance(self.message_history_window_size, int) or self.message_history_window_size < 0:
            raise ValueError("[RewriteQuestion] Message window size cannot be negative")
        return True


class RewriteQuestion(LLM):
    """Rewrite a conversational question as a standalone retrieval query."""

    component_name = "RewriteQuestion"

    def _query(self) -> str:
        query = self._canvas.get_variable_value("sys.query")
        if query is None:
            return ""
        if isinstance(query, str):
            return query.strip()
        return str(query).strip()

    def _messages(self, query: str) -> list[dict[str, str]]:
        history = self._canvas.get_history(self._param.message_history_window_size)
        # Canvas history normally ends with the current user query. It is passed
        # separately below so it has a clear, stable instruction boundary.
        if history and history[-1].get("role") == "user" and history[-1].get("content") == query:
            history = history[:-1]
        messages = []
        for item in history:
            role = item.get("role")
            content = item.get("content")
            if role in {"user", "assistant"} and content is not None:
                messages.append({"role": role, "content": str(content)})
        messages.append(
            {
                "role": "user",
                "content": "Rewrite this latest question as one standalone search query. "
                "Preserve its intent and important details. Do not answer it, "
                "explain the rewrite, or add facts. Return only the rewritten query.\n\n"
                f"Latest question: {query}",
            }
        )
        return messages

    @timeout(int(os.environ.get("COMPONENT_EXEC_TIMEOUT", "600")))
    async def _invoke_async(self, **_kwargs):
        if self.check_if_canceled("RewriteQuestion processing"):
            return

        query = self._query()
        if not query:
            self.set_output("_ERROR", "[RewriteQuestion] Query is empty")
            return

        language = str(self._param.language or "the same language as the question").strip()
        system_prompt = (
            "You rewrite user questions for information retrieval. Use "
            f"{language}. Return exactly one concise standalone query, without quotes, "
            "labels, markdown, explanation, or an answer. Preserve names, dates, and "
            "constraints from the conversation; do not invent details."
        )
        error = ""
        for _ in range(self._param.max_retries + 1):
            if self.check_if_canceled("RewriteQuestion processing"):
                return
            messages, fit_error = self.fit_messages(
                system_prompt,
                self._messages(query),
                self.chat_mdl.max_length,
            )
            if fit_error:
                error = fit_error
                break
            answer = await self._generate_async(messages, **self._get_chat_template_kwargs())
            if ERROR_PREFIX in answer:
                error = answer
                continue
            rewritten = str(answer).strip().strip('"').strip()
            if not rewritten:
                error = "[RewriteQuestion] Model returned an empty query"
                continue
            self.set_output("content", rewritten)
            return

        _logger.error("RewriteQuestion failed: %s", error)
        fallback = self.get_exception_default_value()
        if fallback:
            self.set_output("content", fallback)
        else:
            self.set_output("_ERROR", error or "[RewriteQuestion] Query rewrite failed")

    @timeout(int(os.environ.get("COMPONENT_EXEC_TIMEOUT", "600")))
    def _invoke(self, **kwargs):
        return asyncio.run(self._invoke_async(**kwargs))

    def thoughts(self) -> str:
        return "Rewrite the current question using recent conversation context."
