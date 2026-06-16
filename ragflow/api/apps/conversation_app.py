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
import json
import re
import logging
from copy import deepcopy
from flask import Response, request
from flask_login import current_user, login_required
from api import settings
from api.db import LLMType
from api.db.db_models import APIToken
from api.db.services.conversation_service import ConversationService, structure_answer
from api.db.services.dialog_service import DialogService, ask, chat, gen_mindmap
from api.db.services.document_service import DocumentService
from api.db.services.llm_service import LLMBundle
from api.db.services.search_service import SearchService
from api.db.services.tenant_llm_service import TenantLLMService
from api.db.services.user_service import TenantService, UserTenantService
from api.utils.api_utils import get_data_error_result, get_json_result, server_error_response, validate_request
from rag.prompts.template import load_prompt
from rag.prompts.generator import chunks_format


def _normalize_doc_ids(doc_ids):
    """
    标题: 归一化 doc_ids 输入为 list[str]

    Input:
      - 参数:
          - doc_ids (str|list|None, required): 可能是 CSV 字符串、list、或 None
      - 上下文: 无
      - 依赖: 无

    Output:
      - 返回:
          - list[str]: 清洗后的 doc_id 列表（去空、去首尾空格、保持顺序）
      - 副作用: 无
      - 错误: 无（非法类型返回空列表）

    Why:
      - 后端历史接口允许 `doc_ids` 以字符串传参；新 UI 更倾向于 list 传参，统一为 list 简化后续逻辑。

    References:
      - 无

    Calls:
      - 无

    Example:
      - 输入: "a,b, ,c" -> 输出: ["a","b","c"]
      - 输入: ["a"," b "] -> 输出: ["a","b"]
    """
    if doc_ids is None:
        return []
    if isinstance(doc_ids, str):
        return [d.strip() for d in doc_ids.split(",") if d.strip()]
    if isinstance(doc_ids, list):
        return [str(d).strip() for d in doc_ids if str(d).strip()]
    return []


def _parse_kb_scopes(req: dict, user_id: str):
    """
    标题: 解析多知识库范围（kb_scopes/kb_ids/doc_ids）为最终检索参数

    Input:
      - 参数:
          - req (dict, required): request.json
          - user_id (str, required): 当前用户 ID
      - 上下文:
          - 兼容旧接口:
              - kb_ids: list[str]（仅按库全量）
              - doc_ids: list[str]|str（全局文档白名单）
          - 新接口:
              - kb_scopes: list[{"kb_id": str, "doc_ids": list[str]|str|optional}]
                - 若某个 kb_scope 提供 doc_ids：表示该库只选这些文件
                - 若某个 kb_scope 不提供/为空 doc_ids：表示该库全量文件
      - 依赖:
          - DocumentService.get_accessible_doc_kb_map: 批量权限校验与 kb 归属
          - DocumentService.get_all_doc_ids_by_kb_ids: 全量库 doc 扩展（仅在需要混合“部分+全量”语义时）

    Output:
      - 返回:
          - (kb_ids: list[str], doc_ids: list[str]|None, err: str|None)
            - doc_ids=None 表示不启用文档白名单（按 kb 全量检索）
      - 副作用:
          - db: 只读查询（权限校验 / 可选全量扩展）
      - 错误:
          - err 非空时表示参数不合法或包含不可访问 doc_id

    Why:
      - 检索层当前只支持 “kb_id terms” + “doc_id terms” 的 AND 过滤；
        为支持“某些库全量、某些库部分”的混合选择，我们在必要时把“全量库”展开为其全部 doc_id。
      - 保持向后兼容：旧请求只传 kb_ids 或 doc_ids 仍然工作。

    References:
      - Elasticsearch bool filter/terms query

    Calls:
      - DocumentService.get_accessible_doc_kb_map (api.db.services.document_service): 批量权限校验
      - DocumentService.get_all_doc_ids_by_kb_ids (api.db.services.document_service): 全量库 doc 展开

    Example:
      - 输入: kb_scopes=[{kb_id:"kb1",doc_ids:["d1"]},{kb_id:"kb2"}]
        输出: kb_ids=["kb1","kb2"], doc_ids=["d1", ...kb2所有doc...]
      - 输入: kb_ids=["kb1","kb2"]
        输出: kb_ids=["kb1","kb2"], doc_ids=None
    """
    # Start from legacy fields.
    kb_ids = req.get("kb_ids", []) or []
    if isinstance(kb_ids, str):
        kb_ids = [k.strip() for k in kb_ids.split(",") if k.strip()]
    if not isinstance(kb_ids, list):
        return [], None, "`kb_ids` must be a list (or csv string)."

    legacy_doc_ids = _normalize_doc_ids(req.get("doc_ids", None))

    kb_scopes = req.get("kb_scopes", None)
    if kb_scopes is None:
        # No new scope provided; just return legacy values.
        if legacy_doc_ids:
            # Validate accessible & keep only those in accessible scope; fail fast on any invalid.
            doc_kb = DocumentService.get_accessible_doc_kb_map(legacy_doc_ids, user_id)
            missing = [d for d in legacy_doc_ids if d not in doc_kb]
            if missing:
                return kb_ids, None, f"Some `doc_ids` are not accessible: {missing[:5]}"
            # If user also provided kb_ids, ensure docs belong to selected kbs (when kb_ids is non-empty)
            if kb_ids:
                out_of_scope = [d for d, kid in doc_kb.items() if kid not in set(kb_ids)]
                if out_of_scope:
                    return kb_ids, None, f"Some `doc_ids` are not in selected `kb_ids`: {out_of_scope[:5]}"
            return (list(dict.fromkeys(kb_ids)), list(dict.fromkeys(legacy_doc_ids)), None)
        return (list(dict.fromkeys(kb_ids)), None, None)

    if not isinstance(kb_scopes, list):
        return [], None, "`kb_scopes` must be a list."

    # Parse kb_scopes into two buckets: explicit doc whitelist vs full-kb.
    scoped_kb_ids = []
    scoped_doc_ids = []
    full_kb_ids = []
    for item in kb_scopes:
        if not isinstance(item, dict):
            return [], None, "`kb_scopes` items must be objects."
        kid = (item.get("kb_id") or "").strip()
        if not kid:
            return [], None, "`kb_scopes[].kb_id` is required."
        scoped_kb_ids.append(kid)
        item_doc_ids = _normalize_doc_ids(item.get("doc_ids", None))
        if item_doc_ids:
            scoped_doc_ids.extend(item_doc_ids)
        else:
            full_kb_ids.append(kid)

    # kb_ids are union of legacy kb_ids and kb_scopes kb_ids.
    kb_ids = list(dict.fromkeys(list(kb_ids) + scoped_kb_ids))

    # Merge legacy doc_ids too (if provided), treating it as an additional global whitelist.
    if legacy_doc_ids:
        scoped_doc_ids.extend(legacy_doc_ids)

    scoped_doc_ids = list(dict.fromkeys(scoped_doc_ids))
    full_kb_ids = list(dict.fromkeys(full_kb_ids))

    # If no doc_ids are specified anywhere, keep doc_ids=None (full KB mode).
    if not scoped_doc_ids:
        if not kb_ids:
            return [], None, "No knowledge scope selected (empty kb_ids)."
        return kb_ids, None, None

    # Validate doc accessibility in batch.
    doc_kb = DocumentService.get_accessible_doc_kb_map(scoped_doc_ids, user_id)
    missing = [d for d in scoped_doc_ids if d not in doc_kb]
    if missing:
        return kb_ids, None, f"Some `doc_ids` are not accessible: {missing[:5]}"

    # Ensure all scoped docs are inside selected kb_ids (kb_ids may be empty if caller forgot).
    if not kb_ids:
        kb_ids = list(dict.fromkeys(list(doc_kb.values())))
    out_of_scope = [d for d, kid in doc_kb.items() if kid not in set(kb_ids)]
    if out_of_scope:
        return kb_ids, None, f"Some `doc_ids` are not in selected `kb_ids`: {out_of_scope[:5]}"

    # Mixed mode: some KBs are full, some are partial. Since retrieval uses AND( kb_id in kb_ids, doc_id in doc_ids ),
    # we must expand full-kb docs into the whitelist to preserve semantics.
    if full_kb_ids:
        try:
            full_docs = DocumentService.get_all_doc_ids_by_kb_ids(full_kb_ids)
            expanded = [row.get("id") for row in full_docs if row.get("id")]
        except Exception as e:
            return kb_ids, None, f"Failed to expand full KB docs: {e}"
        if expanded:
            # Filter expanded docs by accessibility again (defense-in-depth).
            expanded_kb = DocumentService.get_accessible_doc_kb_map(expanded, user_id)
            scoped_doc_ids.extend(list(expanded_kb.keys()))
            scoped_doc_ids = list(dict.fromkeys(scoped_doc_ids))

    return kb_ids, scoped_doc_ids, None


@manager.route("/set", methods=["POST"])  # noqa: F821
# @login_required
def set_conversation():
    req = request.json
    conv_id = req.get("conversation_id")
    is_new = req.get("is_new")
    name = req.get("name", "New conversation")
    req["user_id"] = current_user.id

    if len(name) > 255:
        name = name[0:255]

    del req["is_new"]
    if not is_new:
        del req["conversation_id"]
        try:
            if not ConversationService.update_by_id(conv_id, req):
                return get_data_error_result(message="Conversation not found!")
            e, conv = ConversationService.get_by_id(conv_id)
            if not e:
                return get_data_error_result(message="Fail to update a conversation!")
            conv = conv.to_dict()
            return get_json_result(data=conv)
        except Exception as e:
            return server_error_response(e)

    try:
        e, dia = DialogService.get_by_id(req["dialog_id"])
        if not e:
            return get_data_error_result(message="Dialog not found")
        conv = {
            "id": conv_id,
            "dialog_id": req["dialog_id"],
            "name": name,
            "message": [{"role": "assistant", "content": dia.prompt_config["prologue"]}],
            "user_id": current_user.id,
            "reference": [],
        }
        ConversationService.save(**conv)
        return get_json_result(data=conv)
    except Exception as e:
        return server_error_response(e)


@manager.route("/get", methods=["GET"])  # noqa: F821
# @login_required
def get():
    conv_id = request.args["conversation_id"]
    try:
        e, conv = ConversationService.get_by_id(conv_id)
        if not e:
            return get_data_error_result(message="Conversation not found!")
        tenants = UserTenantService.query(user_id=current_user.id)
        avatar = None
        for tenant in tenants:
            dialog = DialogService.query(tenant_id=tenant.tenant_id, id=conv.dialog_id)
            if dialog and len(dialog) > 0:
                avatar = dialog[0].icon
                break
        else:
            return get_json_result(data=False, message="Only owner of conversation authorized for this operation.", code=settings.RetCode.OPERATING_ERROR)

        for ref in conv.reference:
            if isinstance(ref, list):
                continue
            ref["chunks"] = chunks_format(ref)

        conv = conv.to_dict()
        conv["avatar"] = avatar
        return get_json_result(data=conv)
    except Exception as e:
        return server_error_response(e)


@manager.route("/getsse/<dialog_id>", methods=["GET"])  # type: ignore # noqa: F821
def getsse(dialog_id):
    token = request.headers.get("Authorization").split()
    if len(token) != 2:
        return get_data_error_result(message='Authorization is not valid!"')
    token = token[1]
    objs = APIToken.query(beta=token)
    if not objs:
        return get_data_error_result(message='Authentication error: API key is invalid!"')
    try:
        e, conv = DialogService.get_by_id(dialog_id)
        if not e:
            return get_data_error_result(message="Dialog not found!")
        conv = conv.to_dict()
        conv["avatar"] = conv["icon"]
        del conv["icon"]
        return get_json_result(data=conv)
    except Exception as e:
        return server_error_response(e)


@manager.route("/rm", methods=["POST"])  # noqa: F821
# @login_required
def rm():
    conv_ids = request.json["conversation_ids"]
    try:
        for cid in conv_ids:
            exist, conv = ConversationService.get_by_id(cid)
            if not exist:
                return get_data_error_result(message="Conversation not found!")
            tenants = UserTenantService.query(user_id=current_user.id)
            for tenant in tenants:
                if DialogService.query(tenant_id=tenant.tenant_id, id=conv.dialog_id):
                    break
            else:
                return get_json_result(data=False, message="Only owner of conversation authorized for this operation.", code=settings.RetCode.OPERATING_ERROR)
            ConversationService.delete_by_id(cid)
        return get_json_result(data=True)
    except Exception as e:
        return server_error_response(e)


@manager.route("/list", methods=["GET"])  # noqa: F821
# @login_required
def list_conversation():
    dialog_id = request.args["dialog_id"]
    try:
        if not DialogService.query(tenant_id=current_user.id, id=dialog_id):
            return get_json_result(data=False, message="Only owner of dialog authorized for this operation.", code=settings.RetCode.OPERATING_ERROR)
        convs = ConversationService.query(dialog_id=dialog_id, order_by=ConversationService.model.create_time, reverse=True)

        convs = [d.to_dict() for d in convs]
        return get_json_result(data=convs)
    except Exception as e:
        return server_error_response(e)


@manager.route("/completion", methods=["POST"])  # noqa: F821
# @login_required
@validate_request("conversation_id", "messages")
def completion():
    req = request.json
    msg = []
    for m in req["messages"]:
        if m["role"] == "system":
            continue
        if m["role"] == "assistant" and not msg:
            continue
        msg.append(m)
    message_id = msg[-1].get("id")
    chat_model_id = req.get("llm_id", "")
    req.pop("llm_id", None)

    chat_model_config = {}
    for model_config in [
        "temperature",
        "top_p",
        "frequency_penalty",
        "presence_penalty",
        "max_tokens",
    ]:
        config = req.get(model_config)
        if config:
            chat_model_config[model_config] = config

    try:
        e, conv = ConversationService.get_by_id(req["conversation_id"])
        if not e:
            return get_data_error_result(message="Conversation not found!")
        conv.message = deepcopy(req["messages"])
        e, dia = DialogService.get_by_id(conv.dialog_id)
        if not e:
            return get_data_error_result(message="Dialog not found!")
        del req["conversation_id"]
        del req["messages"]

        # Optional: support kb_scopes/kb_ids/doc_ids to control retrieval scope for this completion call.
        kb_ids, doc_ids, err = _parse_kb_scopes(req, current_user.id)
        if err:
            return get_data_error_result(message=err)
        if kb_ids:
            dia.kb_ids = kb_ids
        if doc_ids:
            # Pass as list; dialog_service.chat now supports list or CSV.
            req["doc_ids"] = doc_ids

        if not conv.reference:
            conv.reference = []
        conv.reference = [r for r in conv.reference if r]
        conv.reference.append({"chunks": [], "doc_aggs": []})

        if chat_model_id:
            if not TenantLLMService.get_api_key(tenant_id=dia.tenant_id, model_name=chat_model_id):
                req.pop("chat_model_id", None)
                req.pop("chat_model_config", None)
                return get_data_error_result(message=f"Cannot use specified model {chat_model_id}.")
            dia.llm_id = chat_model_id
            dia.llm_setting = chat_model_config

        is_embedded = bool(chat_model_id)
        # NOTE: `chat(dia, msg, stream, **kwargs)` already receives `stream` as a positional argument
        # in the SSE branch. If request JSON also contains {"stream": true/false}, passing it again
        # via **req will cause: TypeError: chat() got multiple values for argument 'stream'.
        stream_flag = bool(req.get("stream", True))
        req.pop("stream", None)

        def stream():
            nonlocal dia, msg, req, conv
            try:
                for ans in chat(dia, msg, True, **req):
                    ans = structure_answer(conv, ans, message_id, conv.id)
                    yield "data:" + json.dumps({"code": 0, "message": "", "data": ans}, ensure_ascii=False) + "\n\n"
                if not is_embedded:
                    ConversationService.update_by_id(conv.id, conv.to_dict())
            except Exception as e:
                logging.exception(e)
                yield "data:" + json.dumps({"code": 500, "message": str(e), "data": {"answer": "**ERROR**: " + str(e), "reference": []}}, ensure_ascii=False) + "\n\n"
            yield "data:" + json.dumps({"code": 0, "message": "", "data": True}, ensure_ascii=False) + "\n\n"

        if stream_flag:
            resp = Response(stream(), mimetype="text/event-stream")
            resp.headers.add_header("Cache-control", "no-cache")
            resp.headers.add_header("Connection", "keep-alive")
            resp.headers.add_header("X-Accel-Buffering", "no")
            resp.headers.add_header("Content-Type", "text/event-stream; charset=utf-8")
            return resp

        else:
            answer = None
            for ans in chat(dia, msg, **req):
                answer = structure_answer(conv, ans, message_id, conv.id)
                if not is_embedded:
                    ConversationService.update_by_id(conv.id, conv.to_dict())
                break
            return get_json_result(data=answer)
    except Exception as e:
        return server_error_response(e)


@manager.route("/tts", methods=["POST"])  # noqa: F821
# @login_required
def tts():
    req = request.json
    text = req["text"]

    tenants = TenantService.get_info_by(current_user.id)
    if not tenants:
        return get_data_error_result(message="Tenant not found!")

    tts_id = tenants[0]["tts_id"]
    if not tts_id:
        return get_data_error_result(message="No default TTS model is set")

    tts_mdl = LLMBundle(tenants[0]["tenant_id"], LLMType.TTS, tts_id)

    def stream_audio():
        try:
            for txt in re.split(r"[，。/《》？；：！\n\r:;]+", text):
                for chunk in tts_mdl.tts(txt):
                    yield chunk
        except Exception as e:
            yield ("data:" + json.dumps({"code": 500, "message": str(e), "data": {"answer": "**ERROR**: " + str(e)}}, ensure_ascii=False)).encode("utf-8")

    resp = Response(stream_audio(), mimetype="audio/mpeg")
    resp.headers.add_header("Cache-Control", "no-cache")
    resp.headers.add_header("Connection", "keep-alive")
    resp.headers.add_header("X-Accel-Buffering", "no")

    return resp


@manager.route("/delete_msg", methods=["POST"])  # noqa: F821
# @login_required
@validate_request("conversation_id", "message_id")
def delete_msg():
    req = request.json
    e, conv = ConversationService.get_by_id(req["conversation_id"])
    if not e:
        return get_data_error_result(message="Conversation not found!")

    conv = conv.to_dict()
    for i, msg in enumerate(conv["message"]):
        if req["message_id"] != msg.get("id", ""):
            continue
        assert conv["message"][i + 1]["id"] == req["message_id"]
        conv["message"].pop(i)
        conv["message"].pop(i)
        conv["reference"].pop(max(0, i // 2 - 1))
        break

    ConversationService.update_by_id(conv["id"], conv)
    return get_json_result(data=conv)


@manager.route("/thumbup", methods=["POST"])  # noqa: F821
# @login_required
@validate_request("conversation_id", "message_id")
def thumbup():
    req = request.json
    e, conv = ConversationService.get_by_id(req["conversation_id"])
    if not e:
        return get_data_error_result(message="Conversation not found!")
    up_down = req.get("thumbup")
    feedback = req.get("feedback", "")
    conv = conv.to_dict()
    for i, msg in enumerate(conv["message"]):
        if req["message_id"] == msg.get("id", "") and msg.get("role", "") == "assistant":
            if up_down:
                msg["thumbup"] = True
                if "feedback" in msg:
                    del msg["feedback"]
            else:
                msg["thumbup"] = False
                if feedback:
                    msg["feedback"] = feedback
            break

    ConversationService.update_by_id(conv["id"], conv)
    return get_json_result(data=conv)


@manager.route("/ask", methods=["POST"])  # noqa: F821
@login_required
@validate_request("question", "kb_ids")
def ask_about():
    """
    标题: POST /v1/conversation/ask - 多知识库问答（支持库内文件选择）

    Input:
      - Body(JSON):
          - question (str, required): 用户问题
          - kb_ids (list[str], required): 参与检索的知识库 ID（可为空列表；若传 kb_scopes 会自动补全）
          - doc_ids (list[str]|str, optional): 全局文档白名单（旧字段）
          - kb_scopes (list[object], optional): 新的知识范围结构
              - item.kb_id (str, required): 知识库 ID
              - item.doc_ids (list[str]|str, optional): 该库内选中的文件（为空表示该库全量）
          - search_id (str, optional): 复用 SearchApp 的默认 search_config
          - similarity_threshold (float, optional): 覆盖默认召回阈值
      - Headers:
          - Authorization: Bearer <token> (required)
      - Context:
          - current_user.id: 用于权限校验与召回

    Output:
      - 200 (SSE): data: {code,message,data:{answer,reference,...}}
      - 错误: {code,message}

    Why:
      - 检索层天然支持 `doc_ids` 白名单；该路由补齐“kb 级文件选择”的表达能力（kb_scopes -> doc_ids）。

    References:
      - SSE 事件流：`text/event-stream`
      - Elasticsearch/OpenSearch terms filter（kb_id/doc_id）

    Calls:
      - _parse_kb_scopes (api/apps/conversation_app.py): 解析并校验知识范围
      - ask (api.db.services.dialog_service#ask): 执行检索增强问答

    Example:
      - 输入:
          {"question":"...","kb_ids":[],"kb_scopes":[{"kb_id":"kb1","doc_ids":["d1","d2"]}]}
        输出: 仅在 kb1 的 d1/d2 范围检索并回答
    """
    req = request.json
    uid = current_user.id
    # Logging request level authentication info helps diagnose 401s from downstream services.
    logging.info(
        "[conversation.ask] user=%s auth=%s cookie=%s body=%s",
        uid,
        request.headers.get("Authorization", ""),
        request.headers.get("Cookie", ""),
        req,
    )

    search_id = req.get("search_id", "")
    search_app = None
    search_config = {}
    if search_id:
        search_app = SearchService.get_detail(search_id)
    if search_app:
        search_config = search_app.get("search_config", {})

    # Allow frontend to pass optional retrieval controls (keeps backward compatibility with tests).
    # This aligns with the test payload style (JSON body) while supporting doc-level filtering.
    merged_search_config = dict(search_config or {})
    kb_ids, doc_ids, err = _parse_kb_scopes(req, uid)
    if err:
        return get_data_error_result(message=err)
    if not kb_ids:
        return get_json_result(data=False, message="No knowledge scope selected.", code=settings.RetCode.ARGUMENT_ERROR)
    req["kb_ids"] = kb_ids
    if isinstance(doc_ids, list) and doc_ids:
        merged_search_config["doc_ids"] = doc_ids

    # Lowering similarity threshold helps cross-language queries (e.g. ZH question vs EN PDF) avoid empty recall.
    if "similarity_threshold" in req:
        try:
            merged_search_config["similarity_threshold"] = float(req.get("similarity_threshold"))
        except Exception:
            pass

    def stream():
        nonlocal req, uid
        try:
            for ans in ask(req["question"], req["kb_ids"], uid, search_config=merged_search_config):
                yield "data:" + json.dumps({"code": 0, "message": "", "data": ans}, ensure_ascii=False) + "\n\n"
        except Exception as e:
            logging.exception(
                "[conversation.ask] streaming error question=%s kb_ids=%s", req.get("question"), req.get("kb_ids")
            )
            yield "data:" + json.dumps({"code": 500, "message": str(e), "data": {"answer": "**ERROR**: " + str(e), "reference": []}}, ensure_ascii=False) + "\n\n"
        yield "data:" + json.dumps({"code": 0, "message": "", "data": True}, ensure_ascii=False) + "\n\n"
   
    resp = Response(stream(), mimetype="text/event-stream")
    resp.headers.add_header("Cache-control", "no-cache")
    resp.headers.add_header("Connection", "keep-alive")
    resp.headers.add_header("X-Accel-Buffering", "no")
    resp.headers.add_header("Content-Type", "text/event-stream; charset=utf-8")
    
    return resp


@manager.route("/mindmap", methods=["POST"])  # noqa: F821
# @login_required
@validate_request("question", "kb_ids")
def mindmap():
    req = request.json
    search_id = req.get("search_id", "")
    search_app = SearchService.get_detail(search_id) if search_id else {}
    search_config = search_app.get("search_config", {}) if search_app else {}
    kb_ids = search_config.get("kb_ids", [])
    kb_ids.extend(req["kb_ids"])
    kb_ids = list(set(kb_ids))

    mind_map = gen_mindmap(req["question"], kb_ids, search_app.get("tenant_id", current_user.id), search_config)
    if "error" in mind_map:
        return server_error_response(Exception(mind_map["error"]))
    return get_json_result(data=mind_map)


@manager.route("/related_questions", methods=["POST"])  # noqa: F821
# @login_required
@validate_request("question")
def related_questions():
    req = request.json

    search_id = req.get("search_id", "")
    search_config = {}
    if search_id:
        if search_app := SearchService.get_detail(search_id):
            search_config = search_app.get("search_config", {})

    question = req["question"]

    chat_id = search_config.get("chat_id", "")
    chat_mdl = LLMBundle(current_user.id, LLMType.CHAT, chat_id)

    gen_conf = search_config.get("llm_setting", {"temperature": 0.9})
    if "parameter" in gen_conf:
        del gen_conf["parameter"]
    prompt = load_prompt("related_question")
    ans = chat_mdl.chat(
        prompt,
        [
            {
                "role": "user",
                "content": f"""
Keywords: {question}
Related search terms:
    """,
            }
        ],
        gen_conf,
    )
    return get_json_result(data=[re.sub(r"^[0-9]\. ", "", a) for a in ans.split("\n") if re.match(r"^[0-9]\. ", a)])
