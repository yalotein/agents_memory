# Docmind glue for rag/app/naive.py, kept in a sibling module so the vendored
# upstream file carries only a minimal hook (easier upstream syncs). Everything
# Docmind-specific we operate lives here; naive.py's by_docmind is a thin
# wrapper that passes its own by_deepdoc as the size/page-limit fallback.

from __future__ import annotations

import logging

from deepdoc.parser.docmind_parser import DocmindLimitError

from common.constants import LLMType
from api.db.services.llm_service import LLMBundle
from api.db.joint_services.tenant_model_service import (
    get_tenant_default_model_by_type,
    resolve_model_config,
)


def parse_docmind(
    filename,
    *,
    binary=None,
    from_page=0,
    to_page,
    lang="Chinese",
    callback=None,
    pdf_cls=None,
    parse_method: str = "raw",
    docmind_llm_name: str | None = None,
    tenant_id: str | None = None,
    deepdoc_fallback=None,
    **kwargs,
):
    pdf_parser = None
    if tenant_id:
        if not docmind_llm_name:
            try:
                from api.db.joint_services.tenant_model_service import ensure_docmind_from_env

                docmind_llm_name = ensure_docmind_from_env(tenant_id)
            except Exception as e:
                logging.warning(f"fallback to env docmind: {e}")

        if docmind_llm_name:
            try:
                ocr_model_config = resolve_model_config(tenant_id, LLMType.OCR, docmind_llm_name)
                ocr_model = LLMBundle(tenant_id=tenant_id, model_config=ocr_model_config, lang=lang)
                pdf_parser = ocr_model.mdl
                if "vision_model" not in kwargs:
                    try:
                        vision_model_config = get_tenant_default_model_by_type(tenant_id, LLMType.VISION)
                        kwargs["vision_model"] = LLMBundle(tenant_id=tenant_id, model_config=vision_model_config, lang=lang)
                    except Exception as vlm_err:
                        logging.info(f"[Docmind] no vision model for tenant; skipping figure description: {vlm_err}")
                sections, tables = pdf_parser.parse_pdf(
                    filepath=filename,
                    binary=binary,
                    callback=callback,
                    parse_method=parse_method,
                    from_page=from_page,
                    to_page=to_page,
                    lang=lang,
                    **kwargs,
                )
                return sections, tables, pdf_parser
            except DocmindLimitError as e:
                logging.warning(f"[Docmind] {e}; falling back to DeepDOC for {filename}")
                if callback:
                    callback(0.1, f"[Docmind] {e}; using DeepDOC instead")
                if deepdoc_fallback is not None:
                    return deepdoc_fallback(filename, binary, from_page, to_page, lang, callback, pdf_cls, tenant_id=tenant_id, **kwargs)
                return None, None, None
            except Exception as e:
                logging.error(f"Failed to parse pdf via LLMBundle Docmind ({docmind_llm_name}): {e}")
                if callback:
                    callback(-1, f"Failed to parse pdf via Docmind ({docmind_llm_name}): {e}")
                # Swallowing this made do_handle_task report an empty-chunk
                # completion (progress 1.0) for the failed range, and the
                # document flipped FAIL -> DONE with partial chunks. Raise so
                # the task keeps -1 and the document stays FAIL.
                raise

    if callback:
        callback(-1, "Docmind not found.")
    raise RuntimeError("Docmind model not found or not configured.")
