"""Aliyun Docmind (Document Mind) PDF parser.

Submits the PDF to the Docmind large-model parsing API, polls the job, pages
through the returned layouts and normalizes them into the page/block shape the
Mistral parser already turns into RAGFlow sections (the position tag, crop and
figure-description helpers are inherited).
"""

import io
import time
from os import PathLike
from pathlib import Path
from typing import Optional

from deepdoc.parser.mistral_parser import MistralParser
from deepdoc.parser.pdf_parser import MAXIMUM_PAGE_NUMBER
from deepdoc.parser.utils import extract_pdf_outlines

DEFAULT_ENDPOINT = "docmind-api.cn-hangzhou.aliyuncs.com"
LAYOUT_STEP = 100
DONE_STATES = {"success", "fail", "failed"}

# Docmind layout type -> the three types the shared section builder knows.
DOCMIND_TYPE = {"table": "table", "figure": "image"}


class DocmindParser(MistralParser):
    """Parse a PDF through Aliyun Docmind into (sections, tables)."""

    def __init__(
        self,
        access_key_id: str = "",
        access_key_secret: str = "",
        endpoint: str = "",
        *,
        llm_enhancement: bool = False,
        keep_header_footer: bool = True,
        poll_interval: float = 3.0,
        timeout: int = 900,
    ):
        # Skip MistralParser/RAGFlowPdfParser init: nothing local is loaded.
        import logging

        self.access_key_id = access_key_id
        self.access_key_secret = access_key_secret
        self.endpoint = (endpoint or DEFAULT_ENDPOINT).strip().removeprefix("https://").removeprefix("http://").rstrip("/")
        self.llm_enhancement = bool(llm_enhancement)
        self.keep_header_footer = bool(keep_header_footer)
        self.poll_interval = float(poll_interval)
        self.timeout = int(timeout)
        self.outlines: list = []
        self.logger = logging.getLogger(self.__class__.__name__)
        self.page_from = 0
        self.vision_model = None
        self.language = "English"

    def check_installation(self) -> tuple[bool, str]:
        if not (self.access_key_id and self.access_key_secret):
            return False, "Docmind access key id/secret are not configured."
        try:
            import alibabacloud_docmind_api20220711  # noqa: F401
        except ImportError:
            return False, "alibabacloud-docmind-api20220711 is not installed."
        return True, ""

    def _client(self):
        from alibabacloud_docmind_api20220711.client import Client
        from alibabacloud_tea_openapi import models as open_api_models

        cfg = open_api_models.Config(
            access_key_id=self.access_key_id,
            access_key_secret=self.access_key_secret,
            endpoint=self.endpoint,
            connect_timeout=60000,
            read_timeout=60000,
        )
        return Client(cfg)

    def _run_job(self, pdf_bytes: bytes, filename: str, callback=None) -> tuple[list[dict], list[dict]]:
        """Submit, wait, and return (layouts, page_images_meta)."""
        from alibabacloud_docmind_api20220711 import models
        from alibabacloud_tea_util import models as util_models

        ok, reason = self.check_installation()
        if not ok:
            raise RuntimeError(reason)
        client = self._client()
        req = models.SubmitDocParserJobAdvanceRequest(
            file_url_object=io.BytesIO(pdf_bytes),
            file_name=filename,
            llm_enhancement=self.llm_enhancement,
            output_format=["markdown", "visualLayoutInfo"],  # visualLayoutInfo adds `pos`
        )
        job_id = client.submit_doc_parser_job_advance(req, util_models.RuntimeOptions()).body.to_map()["Data"]["Id"]

        deadline = time.monotonic() + self.timeout
        while True:
            data = client.query_doc_parser_status(models.QueryDocParserStatusRequest(id=job_id)).body.to_map().get("Data") or {}
            status = str(data.get("Status", "")).lower()
            if callback:
                callback(0.15 + 0.5 * float(data.get("Processing") or 0) / 100, f"[Docmind] {status or 'queued'}")
            if status in DONE_STATES:
                break
            if time.monotonic() > deadline:
                raise TimeoutError(f"Docmind job did not finish within {self.timeout}s")
            time.sleep(self.poll_interval)
        if status != "success":
            raise RuntimeError(f"Docmind job ended with status {status}")

        layouts: list[dict] = []
        while True:
            body = client.get_doc_parser_result(models.GetDocParserResultRequest(id=job_id, layout_step_size=LAYOUT_STEP, layout_num=len(layouts))).body.to_map()
            batch = (body.get("Data") or {}).get("layouts") or []
            layouts += batch
            if len(batch) < LAYOUT_STEP:
                break
        meta = [o for o in data.get("OutputFormatResult") or [] if o.get("OutputType") == "pageImage"]
        return layouts, (meta[0].get("Pages") or []) if meta else []

    @staticmethod
    def _bbox(pos) -> Optional[list]:
        """Docmind `pos` is 4 corner points in page-image pixels -> [x0, top, x1, bott]."""
        if not pos:
            return None
        xs, ys = [p.get("x", 0) for p in pos], [p.get("y", 0) for p in pos]
        return [min(xs), min(ys), max(xs), max(ys)]

    def _normalize_layouts(self, layouts: list[dict], page_meta: list[dict], from_page: int, to_page: int) -> list[dict]:
        sizes = {m.get("PageIdCurDoc"): {"w": m.get("ImageWidth") or 1, "h": m.get("ImageHeight") or 1} for m in page_meta}
        pages: dict[int, dict] = {}
        for lay in sorted(layouts, key=lambda x: (x.get("pageNum", 0), x.get("index", 0))):
            pn = int(lay.get("pageNum") or 0)
            if not from_page <= pn < to_page:
                continue
            kind = DOCMIND_TYPE.get(lay.get("type"), "text")
            content = (lay.get("markdownContent") if kind == "table" else lay.get("text")) or ""
            if kind == "image":
                content = ""  # markdownContent embeds temporary signed URLs; never store them
            page = pages.setdefault(pn, {"page_num": pn - from_page, "page_size": sizes.get(pn, {"w": 1, "h": 1}), "blocks": []})
            page["blocks"].append({"type": kind, "content": content.strip(), "bbox": self._bbox(lay.get("pos"))})
        return [pages[k] for k in sorted(pages)]

    def parse_pdf(self, filepath: str | PathLike[str], binary=None, callback=None, parse_method: str = "raw", from_page: int = 0, to_page: int = MAXIMUM_PAGE_NUMBER, **kwargs) -> tuple[list, list]:
        self.vision_model = kwargs.pop("vision_model", None)
        self.language = kwargs.pop("lang", None) or "English"
        if binary is not None:
            pdf_bytes = binary.getvalue() if hasattr(binary, "getvalue") else bytes(binary)
        else:
            pdf_bytes = Path(filepath).read_bytes()
        self.outlines = extract_pdf_outlines(pdf_bytes)
        self.__images__(pdf_bytes, zoomin=1)  # page_from stays 0; absolute page index == image index

        if callback:
            callback(0.1, "[Docmind] submitting document")
        layouts, page_meta = self._run_job(pdf_bytes, Path(filepath).name, callback)
        pages = self._normalize_layouts(layouts, page_meta, 0, to_page)
        pages = [p for p in pages if p["page_num"] >= from_page]
        if callback:
            callback(0.75, f"[Docmind] parsed {sum(len(p['blocks']) for p in pages)} blocks across {len(pages)} pages")
        return self._transfer_to_sections(pages, parse_method), []
