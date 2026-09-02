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
#  limitations under the License
#
import json
import logging
import os
import os.path
import pathlib
import re
from pathlib import Path
from typing import Optional
import httpx

import flask
from flask import request
from flask_login import current_user, login_required

from api import settings
from api.common.check_team_permission import check_kb_team_permission
from api.constants import FILE_NAME_LEN_LIMIT, IMG_BASE64_PREFIX
from api.db import VALID_FILE_TYPES, VALID_TASK_STATUS, FileSource, FileType, ParserType, TaskStatus
from api.db.db_models import File, Task
from api.db.services import duplicate_name
from api.db.services.document_service import DocumentService, doc_upload_and_parse
from api.db.services.file2document_service import File2DocumentService
from api.db.services.file_service import FileService
from api.db.services.knowledgebase_service import KnowledgebaseService
from api.db.services.task_service import TaskService, cancel_all_task_of, queue_tasks, queue_dataflow
from api.db.services.user_service import UserTenantService
from api.utils import get_uuid
from api.utils.api_utils import (
    get_data_error_result,
    get_json_result,
    server_error_response,
    validate_request,
)
from api.utils.file_utils import filename_type, get_project_base_directory, thumbnail
from api.utils.web_utils import CONTENT_TYPE_MAP, html2pdf, is_valid_url
from deepdoc.parser.html_parser import RAGFlowHtmlParser
from rag.nlp import search, rag_tokenizer
from rag.utils.doc_store_conn import OrderByExpr
from rag.utils.storage_factory import STORAGE_IMPL

@manager.route("/annotations", methods=["POST"])  # noqa: F821
@login_required
@validate_request("doc_id", "type")
def create_annotation():
    """
    Input:
        HTTP POST JSON:
        - doc_id (str): Document ID
        - type (str): Annotation type, "highlight" or "comment"
        - color (str, optional): Highlight annotation color
        - text (str, optional): Annotation text
        - content (str, optional): Annotation content
        - page (int, optional): Page number where the annotation is located
        - positions (list, optional): Coordinates/ranges of the annotation
    Output:
        JSON: {"id": Unique annotation ID} or error message

    Why this implementation:
        Annotations must be strictly bound to the user, knowledge base, and document, thus requiring a series of access validations. A UUID is used to generate a unique annotation ID. All input fields are assembled and written to docStore. Error and authentication feedback is user-friendly.

    References:
        - Flask API design best practices
        - RAGFlow's own permission and index structure

    Functions used (with their functionality and location):
        - request.json: Retrieves request body parameters, Flask
        - DocumentService.get_by_id (api.db.services.document_service): Gets document object metadata
        - DocumentService.accessible (api.db.services.document_service): Checks user access permissions for the document
        - DocumentService.get_tenant_id (api.db.services.document_service): Retrieves tenant ID
        - get_uuid (api.utils): Generates unique ID
        - settings.docStoreConn.insert (settings): Inserts document into docStore
        - search.index_name (rag.nlp): Generates index name for the tenant
        - get_json_result/get_data_error_result/server_error_response (api.utils.api_utils): Returns formatted responses
    """
    req = request.json or {}
    doc_id = req.get("doc_id")
    ann_type = str(req.get("type", "highlight")).lower().strip()
    if ann_type not in ["highlight", "comment"]:
        return get_json_result(data=False, message='`type` must be "highlight" or "comment"', code=settings.RetCode.ARGUMENT_ERROR)
    try:
        logging.info(
            "[annotations.create] uid=%s doc_id=%s type=%s has_positions=%s",
            getattr(current_user, "id", None),
            doc_id,
            ann_type,
            "positions" in req,
        )
        e, doc = DocumentService.get_by_id(doc_id)
        if not e:
            logging.warning("[annotations.create] document not found doc_id=%s", doc_id)
            return get_data_error_result(message="Document not found!")
        if not DocumentService.accessible(doc_id, current_user.id):
            logging.warning("[annotations.create] no authorization uid=%s doc_id=%s", current_user.id, doc_id)
            return get_json_result(data=False, message="No authorization.", code=settings.RetCode.AUTHENTICATION_ERROR)
        tenant_id = DocumentService.get_tenant_id(doc_id)
        if not tenant_id:
            logging.warning("[annotations.create] tenant not found uid=%s doc_id=%s", current_user.id, doc_id)
            return get_data_error_result(message="Tenant not found!")

        ann = {
            "id": get_uuid(),
            "obj_type_kwd": "annotation",
            "annotation_type_kwd": ann_type,
            "kb_id": doc.kb_id,
            "doc_id": doc_id,
            "user_id": current_user.id,
        }
        if "color" in req and isinstance(req["color"], str):
            ann["color_kwd"] = req["color"].strip()
        if "text" in req and isinstance(req["text"], str):
            ann["text"] = req["text"]
        if "content" in req and isinstance(req["content"], str):
            ann["content"] = req["content"]
        if "page" in req and isinstance(req["page"], int):
            ann["page_int"] = int(req["page"])
        if "positions" in req:
            # NOTE: `position_int` is mapped to numeric list (see ES dynamic templates: "*_int").
            # To avoid ES indexing errors, we normalize frontend-friendly dicts into list[int] segments
            # with a fixed length (POSITION_COMPONENT_SIZE=5 in `rag/utils/es_conn.py`).
            raw = req["positions"]
            normalized = []
            if isinstance(raw, list):
                for item in raw:
                    if isinstance(item, (list, tuple)):
                        nums = [0 if v is None else int(v) for v in item]
                        while len(nums) < 5:
                            nums.append(0)
                        normalized.append(nums[:5])
                    elif isinstance(item, dict):
                        # text range annotation: {start,end,...}
                        if "start" in item and "end" in item:
                            normalized.append([int(item.get("start") or 0), int(item.get("end") or 0), 0, 0, 0])
                        else:
                            # box annotation: {x,y,width,height}
                            x = int(item.get("x") or 0)
                            y = int(item.get("y") or 0)
                            w = int(item.get("width") or item.get("w") or 0)
                            h = int(item.get("height") or item.get("h") or 0)
                            normalized.append([x, y, w, h, 0])
                    else:
                        # unsupported item; skip to avoid breaking the whole request
                        continue
            else:
                normalized = raw
            ann["position_int"] = normalized

        errors = settings.docStoreConn.insert([ann], search.index_name(tenant_id), doc.kb_id)
        if errors:
            raise Exception(f"docStoreConn.insert errors: {errors[:3]}")
        logging.info(
            "[annotations.create] inserted ann_id=%s uid=%s doc_id=%s kb_id=%s index=%s",
            ann.get("id"),
            current_user.id,
            doc_id,
            doc.kb_id,
            search.index_name(tenant_id),
        )
        return get_json_result(data={"id": ann["id"]})
    except Exception as e:
        return server_error_response(e)


@manager.route("/annotations", methods=["GET"])  # noqa: F821
@login_required
def list_annotations():
    """
    Input:
        HTTP GET parameters:
        - doc_id (str): Document ID (required)
        - page (int, optional): Page number (default 1)
        - page_size (int, optional): Number of annotations per page (default 100, maximum 1000)
    Output:
        JSON: { "total": total count, "annotations": [ list of annotation json ] } or error message

    Rationale:
        To meet frontend pagination needs and index performance considerations, pagination is supported, allowing flexible retrieval of annotation information. Security checks prevent unauthorized access.

    References:
        - RESTful pagination design
        - RAGFlow docStore query pattern

    Functions used and their purpose & location:
        - request.args.get: Get GET parameters, Flask
        - DocumentService.accessible (api.db.services.document_service): Check user access permissions
        - DocumentService.get_by_id (api.db.services.document_service): Retrieve document
        - DocumentService.get_tenant_id (api.db.services.document_service): Retrieve tenant ID
        - settings.docStoreConn.search/getTotal/getFields (settings): Search and parse docStore results
        - search.index_name (rag.nlp): Generate index name
        - get_json_result/get_data_error_result/server_error_response (api.utils.api_utils): Format response
        - OrderByExpr (rag.utils.doc_store_conn): Query sort field class
    """
    doc_id = request.args.get("doc_id", "").strip()
    if not doc_id:
        return get_json_result(data=False, message='Lack of "doc_id"', code=settings.RetCode.ARGUMENT_ERROR)
    try:
        if not DocumentService.accessible(doc_id, current_user.id):
            logging.warning("[annotations.list] no authorization uid=%s doc_id=%s", current_user.id, doc_id)
            return get_json_result(data=False, message="No authorization.", code=settings.RetCode.AUTHENTICATION_ERROR)
        e, doc = DocumentService.get_by_id(doc_id)
        if not e:
            logging.warning("[annotations.list] document not found doc_id=%s", doc_id)
            return get_data_error_result(message="Document not found!")
        tenant_id = DocumentService.get_tenant_id(doc_id)
        if not tenant_id:
            logging.warning("[annotations.list] tenant not found uid=%s doc_id=%s", current_user.id, doc_id)
            return get_data_error_result(message="Tenant not found!")

        page = int(request.args.get("page", 1))
        size = int(request.args.get("page_size", 100))
        page = max(1, page)
        size = min(max(1, size), 1000)

        fields = ["annotation_type_kwd", "color_kwd", "text", "content", "position_int", "page_int", "user_id"]
        res = settings.docStoreConn.search(
            selectFields=fields,
            highlightFields=[],
            condition={"obj_type_kwd": ["annotation"], "doc_id": doc_id},
            matchExprs=[],
            orderBy=OrderByExpr(),
            offset=(page - 1) * size,
            limit=size,
            indexNames=search.index_name(tenant_id),
            knowledgebaseIds=[doc.kb_id],
        )
        total = settings.docStoreConn.getTotal(res)
        rows = settings.docStoreConn.getFields(res, fields)
        logging.info(
            "[annotations.list] uid=%s doc_id=%s total=%s index=%s kb_id=%s",
            current_user.id,
            doc_id,
            total,
            search.index_name(tenant_id),
            doc.kb_id,
        )
        anns = []
        for _id, d in rows.items():
            anns.append({
                "id": _id,
                "type": d.get("annotation_type_kwd"),
                "color": d.get("color_kwd"),
                "text": d.get("text"),
                "content": d.get("content"),
                "positions": d.get("position_int", []),
                "page": d.get("page_int"),
                "user_id": d.get("user_id"),
            })
        return get_json_result(data={"total": total, "annotations": anns})
    except Exception as e:
        return server_error_response(e)


@manager.route("/annotations/<annotation_id>", methods=["PUT"])  # noqa: F821
@login_required
@validate_request("doc_id")
def update_annotation(annotation_id: str):
    """
    Input:
        URL parameter: annotation_id (str): Annotation ID
        HTTP PUT json body:
            - doc_id (str): Document ID
            - type (str, optional): Annotation type
            - color (str, optional): Color
            - text (str, optional): Text
            - content (str, optional): Content
            - page (int, optional): Page number
            - positions (list, optional): Position ranges
    Output:
        JSON: {"data": true} or {"data": false, "message": "..."} or error information

    Reason for implementation:
        Strictly validate annotation ownership and field validity, only allow limited field updates to ensure data consistency and permission security.

    References:
        - RESTful Patch/Put design
        - RAGFlow annotation structure

    Related functions and their locations:
        - request.json: Get PUT parameters, Flask
        - DocumentService.accessible/get_by_id/get_tenant_id (api.db.services.document_service): Access control, document, tenant ID
        - settings.docStoreConn.update (settings): Update annotation content
        - search.index_name (rag.nlp): Get index name
        - get_json_result/get_data_error_result/server_error_response (api.utils.api_utils): Format response
    """
    req = request.json or {}
    doc_id = req.get("doc_id")
    try:
        if not DocumentService.accessible(doc_id, current_user.id):
            return get_json_result(data=False, message="No authorization.", code=settings.RetCode.AUTHENTICATION_ERROR)
        e, doc = DocumentService.get_by_id(doc_id)
        if not e:
            return get_data_error_result(message="Document not found!")
        tenant_id = DocumentService.get_tenant_id(doc_id)
        if not tenant_id:
            return get_data_error_result(message="Tenant not found!")

        updates = {}
        if "type" in req:
            t = str(req.get("type", "")).lower().strip()
            if t in ["highlight", "comment"]:
                updates["annotation_type_kwd"] = t
        if "color" in req and isinstance(req["color"], str):
            updates["color_kwd"] = req["color"].strip()
        if "text" in req and isinstance(req["text"], str):
            updates["text"] = req["text"]
        if "content" in req and isinstance(req["content"], str):
            updates["content"] = req["content"]
        if "page" in req and isinstance(req["page"], int):
            updates["page_int"] = int(req["page"])
        if "positions" in req:
            raw = req["positions"]
            normalized = []
            if isinstance(raw, list):
                for item in raw:
                    if isinstance(item, (list, tuple)):
                        nums = [0 if v is None else int(v) for v in item]
                        while len(nums) < 5:
                            nums.append(0)
                        normalized.append(nums[:5])
                    elif isinstance(item, dict):
                        if "start" in item and "end" in item:
                            normalized.append([int(item.get("start") or 0), int(item.get("end") or 0), 0, 0, 0])
                        else:
                            x = int(item.get("x") or 0)
                            y = int(item.get("y") or 0)
                            w = int(item.get("width") or item.get("w") or 0)
                            h = int(item.get("height") or item.get("h") or 0)
                            normalized.append([x, y, w, h, 0])
                    else:
                        continue
            else:
                normalized = raw
            updates["position_int"] = normalized
        if not updates:
            return get_json_result(data=False, message="No valid fields to update", code=settings.RetCode.ARGUMENT_ERROR)

        ok = settings.docStoreConn.update(
            condition={"id": annotation_id, "doc_id": doc_id, "obj_type_kwd": ["annotation"]},
            newValue=updates,
            indexName=search.index_name(tenant_id),
            knowledgebaseId=doc.kb_id,
        )
        return get_json_result(data=bool(ok))
    except Exception as e:
        return server_error_response(e)


@manager.route("/annotations/<annotation_id>", methods=["DELETE"])  # noqa: F821
@login_required
@validate_request("doc_id")
def delete_annotation(annotation_id: str):
    """
    Input:
        URL parameter: annotation_id (str): Annotation ID
        HTTP DELETE json/body:
            - doc_id (str): Document ID
    Output:
        JSON: {"data": true} or {"data": false, "message": "..."} or error information

    Why this implementation:
        In addition to authorization check for annotation ownership, it ensures data scope and structure consistency, and the delete operation must be atomic.

    References:
        - RESTful delete and standard authorization
        - RAGFlow annotation deletion design

    Functions used and their functionality & location:
        - request.json: Get parameters, Flask
        - DocumentService.accessible/get_by_id/get_tenant_id (api.db.services.document_service): Permission, document, tenant ID
        - settings.docStoreConn.delete (settings): Execute deletion in docStore
        - search.index_name (rag.nlp): Get index name
        - get_json_result/get_data_error_result/server_error_response (api.utils.api_utils): Standardized response
    """
    req = request.json or {}
    doc_id = req.get("doc_id")
    try:
        if not DocumentService.accessible(doc_id, current_user.id):
            return get_json_result(data=False, message="No authorization.", code=settings.RetCode.AUTHENTICATION_ERROR)
        e, doc = DocumentService.get_by_id(doc_id)
        if not e:
            return get_data_error_result(message="Document not found!")
        tenant_id = DocumentService.get_tenant_id(doc_id)
        if not tenant_id:
            return get_data_error_result(message="Tenant not found!")

        n = settings.docStoreConn.delete(
            condition={"id": annotation_id, "doc_id": doc_id, "obj_type_kwd": ["annotation"]},
            indexName=search.index_name(tenant_id),
            knowledgebaseId=doc.kb_id,
        )
        return get_json_result(data=(n > 0))
    except Exception as e:
        return server_error_response(e)

@manager.route("/upload", methods=["POST"])  # noqa: F821
@login_required
@validate_request("kb_id")
def upload():
    kb_id = request.form.get("kb_id")
    if not kb_id:
        return get_json_result(data=False, message='Lack of "KB ID"', code=settings.RetCode.ARGUMENT_ERROR)
    if "file" not in request.files:
        return get_json_result(data=False, message="No file part!", code=settings.RetCode.ARGUMENT_ERROR)

    file_objs = request.files.getlist("file")
    for file_obj in file_objs:
        if file_obj.filename == "":
            return get_json_result(data=False, message="No file selected!", code=settings.RetCode.ARGUMENT_ERROR)
        if len(file_obj.filename.encode("utf-8")) > FILE_NAME_LEN_LIMIT:
            return get_json_result(data=False, message=f"File name must be {FILE_NAME_LEN_LIMIT} bytes or less.", code=settings.RetCode.ARGUMENT_ERROR)

    e, kb = KnowledgebaseService.get_by_id(kb_id)
    if not e:
        raise LookupError("Can't find this knowledgebase!")
    if not check_kb_team_permission(kb, current_user.id):
        return get_json_result(data=False, message="No authorization.", code=settings.RetCode.AUTHENTICATION_ERROR)

    err, files = FileService.upload_document(kb, file_objs, current_user.id)
    try:
        logging.info(
            "[document.upload] kb_id=%s user=%s filenames=%s err=%s uploaded=%s",
            kb_id,
            getattr(current_user, "id", ""),
            [getattr(f, "filename", "") for f in file_objs],
            err,
            len(files) if files else 0,
        )
    except Exception:
        # best-effort logging only
        pass
    if err:
        return get_json_result(data=files, message="\n".join(err), code=settings.RetCode.SERVER_ERROR)

    if not files:
        return get_json_result(data=files, message="There seems to be an issue with your file format. Please verify it is correct and not corrupted.", code=settings.RetCode.DATA_ERROR)
    files = [f[0] for f in files]  # remove the blob

    run_flag = (request.form.get("run") or TaskStatus.RUNNING.value).strip()
    if run_flag == str(TaskStatus.RUNNING.value):
        kb_table_num_map = {}
        for doc in files:
            try:
                DocumentService.start_run(doc["id"], kb.tenant_id, kb_table_num_map=kb_table_num_map)
            except Exception as e:
                logging.warning("Auto-run failed for doc %s: %s", doc["id"], e)

    return get_json_result(data=files)


@manager.route("/web_crawl", methods=["POST"])  # noqa: F821
@login_required
@validate_request("kb_id", "name", "url")
def web_crawl():
    kb_id = request.form.get("kb_id")
    if not kb_id:
        return get_json_result(data=False, message='Lack of "KB ID"', code=settings.RetCode.ARGUMENT_ERROR)
    name = request.form.get("name")
    url = request.form.get("url")
    if not is_valid_url(url):
        return get_json_result(data=False, message="The URL format is invalid", code=settings.RetCode.ARGUMENT_ERROR)
    e, kb = KnowledgebaseService.get_by_id(kb_id)
    if not e:
        raise LookupError("Can't find this knowledgebase!")
    if check_kb_team_permission(kb, current_user.id):
        return get_json_result(data=False, message="No authorization.", code=settings.RetCode.AUTHENTICATION_ERROR)

    blob = html2pdf(url)
    if not blob:
        return server_error_response(ValueError("Download failure."))

    root_folder = FileService.get_root_folder(current_user.id)
    pf_id = root_folder["id"]
    FileService.init_knowledgebase_docs(pf_id, current_user.id)
    kb_root_folder = FileService.get_kb_folder(current_user.id)
    kb_folder = FileService.new_a_file_from_kb(kb.tenant_id, kb.name, kb_root_folder["id"])

    try:
        filename = duplicate_name(DocumentService.query, name=name + ".pdf", kb_id=kb.id)
        filetype = filename_type(filename)
        if filetype == FileType.OTHER.value:
            raise RuntimeError("This type of file has not been supported yet!")

        location = filename
        while STORAGE_IMPL.obj_exist(kb_id, location):
            location += "_"
        STORAGE_IMPL.put(kb_id, location, blob)
        doc = {
            "id": get_uuid(),
            "kb_id": kb.id,
            "parser_id": kb.parser_id,
            "parser_config": kb.parser_config,
            "created_by": current_user.id,
            "type": filetype,
            "name": filename,
            "location": location,
            "size": len(blob),
            "thumbnail": thumbnail(filename, blob),
            "suffix": Path(filename).suffix.lstrip("."),
        }
        if doc["type"] == FileType.VISUAL:
            doc["parser_id"] = ParserType.PICTURE.value
        if doc["type"] == FileType.AURAL:
            doc["parser_id"] = ParserType.AUDIO.value
        if re.search(r"\.(ppt|pptx|pages)$", filename):
            doc["parser_id"] = ParserType.PRESENTATION.value
        if re.search(r"\.(eml)$", filename):
            doc["parser_id"] = ParserType.EMAIL.value
        DocumentService.insert(doc)
        FileService.add_file_from_kb(doc, kb_folder["id"], kb.tenant_id)
    except Exception as e:
        return server_error_response(e)
    return get_json_result(data=True)


@manager.route("/create", methods=["POST"])  # noqa: F821
@login_required
@validate_request("name", "kb_id")
def create():
    req = request.json
    kb_id = req["kb_id"]
    if not kb_id:
        return get_json_result(data=False, message='Lack of "KB ID"', code=settings.RetCode.ARGUMENT_ERROR)
    if len(req["name"].encode("utf-8")) > FILE_NAME_LEN_LIMIT:
        return get_json_result(data=False, message=f"File name must be {FILE_NAME_LEN_LIMIT} bytes or less.", code=settings.RetCode.ARGUMENT_ERROR)

    if req["name"].strip() == "":
        return get_json_result(data=False, message="File name can't be empty.", code=settings.RetCode.ARGUMENT_ERROR)
    req["name"] = req["name"].strip()

    try:
        e, kb = KnowledgebaseService.get_by_id(kb_id)
        if not e:
            return get_data_error_result(message="Can't find this knowledgebase!")

        if DocumentService.query(name=req["name"], kb_id=kb_id):
            return get_data_error_result(message="Duplicated document name in the same knowledgebase.")

        kb_root_folder = FileService.get_kb_folder(kb.tenant_id)
        if not kb_root_folder:
            return get_data_error_result(message="Cannot find the root folder.")
        kb_folder = FileService.new_a_file_from_kb(
            kb.tenant_id,
            kb.name,
            kb_root_folder["id"],
        )
        if not kb_folder:
            return get_data_error_result(message="Cannot find the kb folder for this file.")

        doc = DocumentService.insert(
            {
                "id": get_uuid(),
                "kb_id": kb.id,
                "parser_id": kb.parser_id,
                "pipeline_id": kb.pipeline_id,
                "parser_config": kb.parser_config,
                "created_by": current_user.id,
                "type": FileType.VIRTUAL,
                "name": req["name"],
                "suffix": Path(req["name"]).suffix.lstrip("."),
                "location": "",
                "size": 0,
            }
        )

        FileService.add_file_from_kb(doc.to_dict(), kb_folder["id"], kb.tenant_id)

        return get_json_result(data=doc.to_json())
    except Exception as e:
        return server_error_response(e)


@manager.route("/list", methods=["POST"])  # noqa: F821
@login_required
def list_docs():
    kb_id = request.args.get("kb_id")
    if not kb_id:
        return get_json_result(data=False, message='Lack of "KB ID"', code=settings.RetCode.ARGUMENT_ERROR)
    tenants = UserTenantService.query(user_id=current_user.id)
    for tenant in tenants:
        if KnowledgebaseService.query(tenant_id=tenant.tenant_id, id=kb_id):
            break
    else:
        return get_json_result(data=False, message="Only owner of knowledgebase authorized for this operation.", code=settings.RetCode.OPERATING_ERROR)
    keywords = request.args.get("keywords", "")

    page_number = int(request.args.get("page", 0))
    items_per_page = int(request.args.get("page_size", 0))
    orderby = request.args.get("orderby", "create_time")
    if request.args.get("desc", "true").lower() == "false":
        desc = False
    else:
        desc = True
    create_time_from = int(request.args.get("create_time_from", 0))
    create_time_to = int(request.args.get("create_time_to", 0))

    req = request.get_json()

    run_status = req.get("run_status", [])
    if run_status:
        invalid_status = {s for s in run_status if s not in VALID_TASK_STATUS}
        if invalid_status:
            return get_data_error_result(message=f"Invalid filter run status conditions: {', '.join(invalid_status)}")

    types = req.get("types", [])
    if types:
        invalid_types = {t for t in types if t not in VALID_FILE_TYPES}
        if invalid_types:
            return get_data_error_result(message=f"Invalid filter conditions: {', '.join(invalid_types)} type{'s' if len(invalid_types) > 1 else ''}")

    suffix = req.get("suffix", [])

    try:
        docs, tol = DocumentService.get_by_kb_id(kb_id, page_number, items_per_page, orderby, desc, keywords, run_status, types, suffix)

        if create_time_from or create_time_to:
            filtered_docs = []
            for doc in docs:
                doc_create_time = doc.get("create_time", 0)
                if (create_time_from == 0 or doc_create_time >= create_time_from) and (create_time_to == 0 or doc_create_time <= create_time_to):
                    filtered_docs.append(doc)
            docs = filtered_docs

        for doc_item in docs:
            if doc_item["thumbnail"] and not doc_item["thumbnail"].startswith(IMG_BASE64_PREFIX):
                doc_item["thumbnail"] = f"/v1/document/image/{kb_id}-{doc_item['thumbnail']}"

        return get_json_result(data={"total": tol, "docs": docs})
    except Exception as e:
        return server_error_response(e)


@manager.route("/filter", methods=["POST"])  # noqa: F821
@login_required
def get_filter():
    req = request.get_json()

    kb_id = req.get("kb_id")
    if not kb_id:
        return get_json_result(data=False, message='Lack of "KB ID"', code=settings.RetCode.ARGUMENT_ERROR)
    tenants = UserTenantService.query(user_id=current_user.id)
    for tenant in tenants:
        if KnowledgebaseService.query(tenant_id=tenant.tenant_id, id=kb_id):
            break
    else:
        return get_json_result(data=False, message="Only owner of knowledgebase authorized for this operation.", code=settings.RetCode.OPERATING_ERROR)

    keywords = req.get("keywords", "")

    suffix = req.get("suffix", [])

    run_status = req.get("run_status", [])
    if run_status:
        invalid_status = {s for s in run_status if s not in VALID_TASK_STATUS}
        if invalid_status:
            return get_data_error_result(message=f"Invalid filter run status conditions: {', '.join(invalid_status)}")

    types = req.get("types", [])
    if types:
        invalid_types = {t for t in types if t not in VALID_FILE_TYPES}
        if invalid_types:
            return get_data_error_result(message=f"Invalid filter conditions: {', '.join(invalid_types)} type{'s' if len(invalid_types) > 1 else ''}")

    try:
        filter, total = DocumentService.get_filter_by_kb_id(kb_id, keywords, run_status, types, suffix)
        return get_json_result(data={"total": total, "filter": filter})
    except Exception as e:
        return server_error_response(e)


@manager.route("/infos", methods=["POST"])  # noqa: F821
@login_required
def docinfos():
    req = request.json
    doc_ids = req["doc_ids"]
    for doc_id in doc_ids:
        if not DocumentService.accessible(doc_id, current_user.id):
            return get_json_result(data=False, message="No authorization.", code=settings.RetCode.AUTHENTICATION_ERROR)
    docs = DocumentService.get_by_ids(doc_ids)
    return get_json_result(data=list(docs.dicts()))


@manager.route("/thumbnails", methods=["GET"])  # noqa: F821
# @login_required
def thumbnails():
    doc_ids = request.args.getlist("doc_ids")
    if not doc_ids:
        return get_json_result(data=False, message='Lack of "Document ID"', code=settings.RetCode.ARGUMENT_ERROR)

    try:
        docs = DocumentService.get_thumbnails(doc_ids)

        for doc_item in docs:
            if doc_item["thumbnail"] and not doc_item["thumbnail"].startswith(IMG_BASE64_PREFIX):
                doc_item["thumbnail"] = f"/v1/document/image/{doc_item['kb_id']}-{doc_item['thumbnail']}"

        return get_json_result(data={d["id"]: d["thumbnail"] for d in docs})
    except Exception as e:
        return server_error_response(e)


@manager.route("/change_status", methods=["POST"])  # noqa: F821
@login_required
@validate_request("doc_ids", "status")
def change_status():
    req = request.get_json()
    doc_ids = req.get("doc_ids", [])
    status = str(req.get("status", ""))

    if status not in ["0", "1"]:
        return get_json_result(data=False, message='"Status" must be either 0 or 1!', code=settings.RetCode.ARGUMENT_ERROR)

    result = {}
    for doc_id in doc_ids:
        if not DocumentService.accessible(doc_id, current_user.id):
            result[doc_id] = {"error": "No authorization."}
            continue

        try:
            e, doc = DocumentService.get_by_id(doc_id)
            if not e:
                result[doc_id] = {"error": "No authorization."}
                continue
            e, kb = KnowledgebaseService.get_by_id(doc.kb_id)
            if not e:
                result[doc_id] = {"error": "Can't find this knowledgebase!"}
                continue
            if not DocumentService.update_by_id(doc_id, {"status": str(status)}):
                result[doc_id] = {"error": "Database error (Document update)!"}
                continue

            status_int = int(status)
            if not settings.docStoreConn.update({"doc_id": doc_id}, {"available_int": status_int}, search.index_name(kb.tenant_id), doc.kb_id):
                result[doc_id] = {"error": "Database error (docStore update)!"}
            result[doc_id] = {"status": status}
        except Exception as e:
            result[doc_id] = {"error": f"Internal server error: {str(e)}"}

    return get_json_result(data=result)


@manager.route("/rm", methods=["POST"])  # noqa: F821
@login_required
@validate_request("doc_id")
def rm():
    req = request.json
    doc_ids = req["doc_id"]
    if isinstance(doc_ids, str):
        doc_ids = [doc_ids]

    for doc_id in doc_ids:
        if not DocumentService.accessible4deletion(doc_id, current_user.id):
            return get_json_result(data=False, message="No authorization.", code=settings.RetCode.AUTHENTICATION_ERROR)

    root_folder = FileService.get_root_folder(current_user.id)
    pf_id = root_folder["id"]
    FileService.init_knowledgebase_docs(pf_id, current_user.id)
    errors = ""
    kb_table_num_map = {}
    for doc_id in doc_ids:
        try:
            e, doc = DocumentService.get_by_id(doc_id)
            if not e:
                return get_data_error_result(message="Document not found!")
            tenant_id = DocumentService.get_tenant_id(doc_id)
            if not tenant_id:
                return get_data_error_result(message="Tenant not found!")

            b, n = File2DocumentService.get_storage_address(doc_id=doc_id)

            TaskService.filter_delete([Task.doc_id == doc_id])
            if not DocumentService.remove_document(doc, tenant_id):
                return get_data_error_result(message="Database error (Document removal)!")

            f2d = File2DocumentService.get_by_document_id(doc_id)
            deleted_file_count = 0
            if f2d:
                deleted_file_count = FileService.filter_delete([File.source_type == FileSource.KNOWLEDGEBASE, File.id == f2d[0].file_id])
            File2DocumentService.delete_by_document_id(doc_id)
            if deleted_file_count > 0:
                STORAGE_IMPL.rm(b, n)

            doc_parser = doc.parser_id
            if doc_parser == ParserType.TABLE:
                kb_id = doc.kb_id
                if kb_id not in kb_table_num_map:
                    counts = DocumentService.count_by_kb_id(kb_id=kb_id, keywords="", run_status=[TaskStatus.DONE], types=[])
                    kb_table_num_map[kb_id] = counts
                kb_table_num_map[kb_id] -= 1
                if kb_table_num_map[kb_id] <= 0:
                    KnowledgebaseService.delete_field_map(kb_id)
        except Exception as e:
            errors += str(e)

    if errors:
        return get_json_result(data=False, message=errors, code=settings.RetCode.SERVER_ERROR)

    return get_json_result(data=True)


@manager.route("/run", methods=["POST"])  # noqa: F821
@login_required
@validate_request("doc_ids", "run")
def run():
    req = request.json
    import logging
    command = req
    logging.warning(f"command is {command}")
    # Permission check for all docs first
    for doc_id in req["doc_ids"]:
        if not DocumentService.accessible(doc_id, current_user.id):
            return get_json_result(data=False, message="No authorization.", code=settings.RetCode.AUTHENTICATION_ERROR)
    try:
        kb_table_num_map = {}
        for id in req["doc_ids"]:
            # Prepare run info for updating status/progress
            info = {"run": str(req["run"]), "progress": 0}
            if str(req["run"]) == TaskStatus.RUNNING.value and req.get("delete", False):
                info["progress_msg"] = ""
                info["chunk_num"] = 0
                info["token_num"] = 0

            tenant_id = DocumentService.get_tenant_id(id)
            if not tenant_id:
                return get_data_error_result(message="Tenant not found!")
            e, doc = DocumentService.get_by_id(id)
            if not e:
                return get_data_error_result(message="Document not found!")

            # Cancel logic
            if str(req["run"]) == TaskStatus.CANCEL.value:
                if str(doc.run) == TaskStatus.RUNNING.value:
                    cancel_all_task_of(id)
                else:
                    return get_data_error_result(message="Cannot cancel a task that is not in RUNNING status")
            # (Re-)run logic, possibly clear chunk stats if delete/redo
            if all([("delete" not in req or req["delete"]), str(req["run"]) == TaskStatus.RUNNING.value, str(doc.run) == TaskStatus.DONE.value]):
                DocumentService.clear_chunk_num_when_rerun(doc.id)

            # Update run status
            DocumentService.update_by_id(id, info)
            # Optional task/index cleanup if delete
            if req.get("delete", False):
                TaskService.filter_delete([Task.doc_id == id])
                if settings.docStoreConn.indexExist(search.index_name(tenant_id), doc.kb_id):
                    settings.docStoreConn.delete({"doc_id": id}, search.index_name(tenant_id), doc.kb_id)

            # Launch processing job if running
            if str(req["run"]) == TaskStatus.RUNNING.value:
                doc = doc.to_dict()
                doc["tenant_id"] = tenant_id

                doc_parser = doc.get("parser_id", ParserType.NAIVE)
                if doc_parser == ParserType.TABLE:
                    kb_id = doc.get("kb_id")
                    if not kb_id:
                        continue
                    if kb_id not in kb_table_num_map:
                        count = DocumentService.count_by_kb_id(kb_id=kb_id, keywords="", run_status=[TaskStatus.DONE], types=[])
                        kb_table_num_map[kb_id] = count
                        if kb_table_num_map[kb_id] <= 0:
                            KnowledgebaseService.delete_field_map(kb_id)
                # Dataflow pipeline vs scheduler fallback
                # To clarify:
                # We want to always try the external scheduler first. Only if the scheduler submission fails
                # (e.g., it's unavailable), then fall back to internal pipeline or internal queue.
                #
                # The "external scheduler" is NOT implemented in `scheduler_app.py`. That file is only
                # a proxy/router for compatibility with other systems. The real scheduler is an external,
                # configured service reachable via SCHEDULER_BASE_URL, and `_scheduler_submit_document_job`
                # sends a request to it.
                #
                # This code will:
                # 1. Always try to submit to the external scheduler (uploads all info of the task there);
                # 2. If that fails AND a pipeline is defined, fall back to internal pipeline;
                # 3. If that fails and NO pipeline, queue task locally as a last resort.
                bucket, name = File2DocumentService.get_storage_address(doc_id=doc["id"])
                if not DocumentService._scheduler_submit_document_job(
                    doc, bucket, name, command=command, priority=5, task_type=str(req["run"])
                ):
                    # Scheduler is not available or submission failed
                    if doc.get("pipeline_id", ""):
                        # Fall back to local dataflow pipeline
                        queue_dataflow(tenant_id, flow_id=doc["pipeline_id"], task_id=get_uuid(), doc_id=id)
                    else:
                        # Last resort: queue the task locally
                        queue_tasks(doc, bucket, name, 0)

        return get_json_result(data=True)
    except Exception as e:
        return server_error_response(e)

@manager.route("/rename", methods=["POST"])  # noqa: F821
@login_required
@validate_request("doc_id", "name")
def rename():
    req = request.json
    if not DocumentService.accessible(req["doc_id"], current_user.id):
        return get_json_result(data=False, message="No authorization.", code=settings.RetCode.AUTHENTICATION_ERROR)
    try:
        e, doc = DocumentService.get_by_id(req["doc_id"])
        if not e:
            return get_data_error_result(message="Document not found!")
        if pathlib.Path(req["name"].lower()).suffix != pathlib.Path(doc.name.lower()).suffix:
            return get_json_result(data=False, message="The extension of file can't be changed", code=settings.RetCode.ARGUMENT_ERROR)
        if len(req["name"].encode("utf-8")) > FILE_NAME_LEN_LIMIT:
            return get_json_result(data=False, message=f"File name must be {FILE_NAME_LEN_LIMIT} bytes or less.", code=settings.RetCode.ARGUMENT_ERROR)

        for d in DocumentService.query(name=req["name"], kb_id=doc.kb_id):
            if d.name == req["name"]:
                return get_data_error_result(message="Duplicated document name in the same knowledgebase.")

        if not DocumentService.update_by_id(req["doc_id"], {"name": req["name"]}):
            return get_data_error_result(message="Database error (Document rename)!")

        informs = File2DocumentService.get_by_document_id(req["doc_id"])
        if informs:
            e, file = FileService.get_by_id(informs[0].file_id)
            FileService.update_by_id(file.id, {"name": req["name"]})

        tenant_id = DocumentService.get_tenant_id(req["doc_id"])
        title_tks = rag_tokenizer.tokenize(req["name"])
        es_body = {
            "docnm_kwd": req["name"],
            "title_tks": title_tks,
            "title_sm_tks": rag_tokenizer.fine_grained_tokenize(title_tks),
        }
        if settings.docStoreConn.indexExist(search.index_name(tenant_id), doc.kb_id):
            settings.docStoreConn.update(
                {"doc_id": req["doc_id"]},
                es_body,
                search.index_name(tenant_id),
                doc.kb_id,
            )

        return get_json_result(data=True)
    except Exception as e:
        return server_error_response(e)


@manager.route("/get/<doc_id>", methods=["GET"])  # noqa: F821
# @login_required
def get(doc_id):
    try:
        e, doc = DocumentService.get_by_id(doc_id)
        if not e:
            return get_data_error_result(message="Document not found!")

        b, n = File2DocumentService.get_storage_address(doc_id=doc_id)
        response = flask.make_response(STORAGE_IMPL.get(b, n))

        ext = re.search(r"\.([^.]+)$", doc.name.lower())
        ext = ext.group(1) if ext else None
        if ext:
            if doc.type == FileType.VISUAL.value:
                content_type = CONTENT_TYPE_MAP.get(ext, f"image/{ext}")
            else:
                content_type = CONTENT_TYPE_MAP.get(ext, f"application/{ext}")
            response.headers.set("Content-Type", content_type)
        return response
    except Exception as e:
        return server_error_response(e)


@manager.route("/change_parser", methods=["POST"])  # noqa: F821
@login_required
@validate_request("doc_id")
def change_parser():

    req = request.json
    if not DocumentService.accessible(req["doc_id"], current_user.id):
        return get_json_result(data=False, message="No authorization.", code=settings.RetCode.AUTHENTICATION_ERROR)

    e, doc = DocumentService.get_by_id(req["doc_id"])
    if not e:
        return get_data_error_result(message="Document not found!")

    def reset_doc():
        nonlocal doc
        e = DocumentService.update_by_id(doc.id, {"pipeline_id": req["pipeline_id"], "parser_id": req["parser_id"], "progress": 0, "progress_msg": "", "run": TaskStatus.UNSTART.value})
        if not e:
            return get_data_error_result(message="Document not found!")
        if doc.token_num > 0:
            e = DocumentService.increment_chunk_num(doc.id, doc.kb_id, doc.token_num * -1, doc.chunk_num * -1, doc.process_duration * -1)
            if not e:
                return get_data_error_result(message="Document not found!")
            tenant_id = DocumentService.get_tenant_id(req["doc_id"])
            if not tenant_id:
                return get_data_error_result(message="Tenant not found!")
            if settings.docStoreConn.indexExist(search.index_name(tenant_id), doc.kb_id):
                settings.docStoreConn.delete({"doc_id": doc.id}, search.index_name(tenant_id), doc.kb_id)

    try:
        if "pipeline_id" in req and req["pipeline_id"] != "":
            if doc.pipeline_id == req["pipeline_id"]:
                return get_json_result(data=True)
            DocumentService.update_by_id(doc.id, {"pipeline_id": req["pipeline_id"]})
            reset_doc()
            return get_json_result(data=True)

        if doc.parser_id.lower() == req["parser_id"].lower():
            if "parser_config" in req:
                if req["parser_config"] == doc.parser_config:
                    return get_json_result(data=True)
            else:
                return get_json_result(data=True)

        if (doc.type == FileType.VISUAL and req["parser_id"] != "picture") or (re.search(r"\.(ppt|pptx|pages)$", doc.name) and req["parser_id"] != "presentation"):
            return get_data_error_result(message="Not supported yet!")
        if "parser_config" in req:
            DocumentService.update_parser_config(doc.id, req["parser_config"])
        reset_doc()
        return get_json_result(data=True)
    except Exception as e:
        return server_error_response(e)


@manager.route("/image/<image_id>", methods=["GET"])  # noqa: F821
# @login_required
def get_image(image_id):
    try:
        arr = image_id.split("-")
        if len(arr) != 2:
            return get_data_error_result(message="Image not found.")
        bkt, nm = image_id.split("-")
        response = flask.make_response(STORAGE_IMPL.get(bkt, nm))
        response.headers.set("Content-Type", "image/JPEG")
        return response
    except Exception as e:
        return server_error_response(e)


@manager.route("/upload_and_parse", methods=["POST"])  # noqa: F821
@login_required
@validate_request("conversation_id")
def upload_and_parse():
    if "file" not in request.files:
        return get_json_result(data=False, message="No file part!", code=settings.RetCode.ARGUMENT_ERROR)

    file_objs = request.files.getlist("file")
    for file_obj in file_objs:
        if file_obj.filename == "":
            return get_json_result(data=False, message="No file selected!", code=settings.RetCode.ARGUMENT_ERROR)

    doc_ids = doc_upload_and_parse(request.form.get("conversation_id"), file_objs, current_user.id)

    return get_json_result(data=doc_ids)


@manager.route("/parse", methods=["POST"])  # noqa: F821
@login_required
def parse():
    url = request.json.get("url") if request.json else ""
    if url:
        if not is_valid_url(url):
            return get_json_result(data=False, message="The URL format is invalid", code=settings.RetCode.ARGUMENT_ERROR)
        download_path = os.path.join(get_project_base_directory(), "logs/downloads")
        os.makedirs(download_path, exist_ok=True)
        from seleniumwire.webdriver import Chrome, ChromeOptions

        options = ChromeOptions()
        options.add_argument("--headless")
        options.add_argument("--disable-gpu")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_experimental_option("prefs", {"download.default_directory": download_path, "download.prompt_for_download": False, "download.directory_upgrade": True, "safebrowsing.enabled": True})
        driver = Chrome(options=options)
        driver.get(url)
        res_headers = [r.response.headers for r in driver.requests if r and r.response]
        if len(res_headers) > 1:
            sections = RAGFlowHtmlParser().parser_txt(driver.page_source)
            driver.quit()
            return get_json_result(data="\n".join(sections))

        class File:
            filename: str
            filepath: str

            def __init__(self, filename, filepath):
                self.filename = filename
                self.filepath = filepath

            def read(self):
                with open(self.filepath, "rb") as f:
                    return f.read()

        r = re.search(r"filename=\"([^\"]+)\"", str(res_headers))
        if not r or not r.group(1):
            return get_json_result(data=False, message="Can't not identify downloaded file", code=settings.RetCode.ARGUMENT_ERROR)
        f = File(r.group(1), os.path.join(download_path, r.group(1)))
        txt = FileService.parse_docs([f], current_user.id)
        return get_json_result(data=txt)

    if "file" not in request.files:
        return get_json_result(data=False, message="No file part!", code=settings.RetCode.ARGUMENT_ERROR)

    file_objs = request.files.getlist("file")
    txt = FileService.parse_docs(file_objs, current_user.id)

    return get_json_result(data=txt)


@manager.route("/set_meta", methods=["POST"])  # noqa: F821
@login_required
@validate_request("doc_id", "meta")
def set_meta():
    req = request.json
    if not DocumentService.accessible(req["doc_id"], current_user.id):
        return get_json_result(data=False, message="No authorization.", code=settings.RetCode.AUTHENTICATION_ERROR)
    try:
        meta = json.loads(req["meta"])
        if not isinstance(meta, dict):
            return get_json_result(data=False, message="Only dictionary type supported.", code=settings.RetCode.ARGUMENT_ERROR)
        for k, v in meta.items():
            if not isinstance(v, str) and not isinstance(v, int) and not isinstance(v, float):
                return get_json_result(data=False, message=f"The type is not supported: {v}", code=settings.RetCode.ARGUMENT_ERROR)
    except Exception as e:
        return get_json_result(data=False, message=f"Json syntax error: {e}", code=settings.RetCode.ARGUMENT_ERROR)
    if not isinstance(meta, dict):
        return get_json_result(data=False, message='Meta data should be in Json map format, like {"key": "value"}', code=settings.RetCode.ARGUMENT_ERROR)

    try:
        e, doc = DocumentService.get_by_id(req["doc_id"])
        if not e:
            return get_data_error_result(message="Document not found!")

        if not DocumentService.update_by_id(req["doc_id"], {"meta_fields": meta}):
            return get_data_error_result(message="Database error (meta updates)!")

        return get_json_result(data=True)
    except Exception as e:
        return server_error_response(e)
