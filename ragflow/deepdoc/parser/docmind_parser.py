"""Aliyun Docmind (Document Mind) PDF parser.

Submits the PDF to the Docmind large-model parsing API, polls the job, pages
through the returned layouts and normalizes them into the page/block shape the
Mistral parser already turns into RAGFlow sections (the position tag, crop and
figure-description helpers are inherited).

RAGFlow splits a PDF into page-range tasks that all call parse_pdf with the
same bytes, so the normalized pages are cached by the PDF hash (memory plus a
small temp-dir file) and concurrent tasks share a single Docmind job.
"""

import copy
import hashlib
import io
import json
import logging
import os
import re
import tempfile
import threading
import time
from concurrent.futures import Future
from os import PathLike
from pathlib import Path
from typing import Optional

from pypdf import PdfReader

from deepdoc.parser.mistral_parser import MistralParser
from deepdoc.parser.pdf_parser import MAXIMUM_PAGE_NUMBER
from deepdoc.parser.utils import extract_pdf_outlines

DEFAULT_ENDPOINT = "docmind-api.cn-hangzhou.aliyuncs.com"
LAYOUT_STEP = 100
DONE_STATES = {"success", "fail", "failed"}
RETRIES = 3  # tries per SDK call on transient errors
BACKOFF = 2.0  # seconds, doubled per retry
CACHE_TTL = 6 * 3600
MAX_CACHED_DOCS = 16
NETWORK_ERRORS = (OSError, TimeoutError, ConnectionError)  # requests/urllib3 errors derive from OSError
_URL_QUERY = re.compile(r"(https?://[^\s?\"'<>)]+)\?[^\s\"'<>)]*")  # signed URLs carry their secrets in the query

# Docmind layout type -> the three types the shared section builder knows.
DOCMIND_TYPE = {"table": "table", "figure": "image"}

_LOCK = threading.Lock()
_RENDER_LOCK = threading.Lock()  # pdfium aborts the process when two threads render pages at once
_CACHE: dict[str, tuple[float, list[dict]]] = {}
_INFLIGHT: dict[str, Future] = {}
_DISK = Path(tempfile.gettempdir()) / "docmind_cache"


class DocmindLimitError(RuntimeError):
    """The PDF is over the configured size/page limit; callers may fall back to another parser."""


def _disk_get(key: str) -> Optional[list]:
    path = _DISK / f"{key}.json"
    try:
        if time.time() - path.stat().st_mtime < CACHE_TTL:
            return json.loads(path.read_text())
    except (OSError, ValueError):
        pass
    return None


def _disk_put(key: str, pages: list) -> None:
    """Best effort: the cache holds normalized pages only (figure content, which embeds signed URLs, is already dropped)."""
    try:
        _DISK.mkdir(mode=0o700, exist_ok=True)
        for old in _DISK.glob("*.json"):
            if time.time() - old.stat().st_mtime > CACHE_TTL:
                old.unlink(missing_ok=True)
        tmp = _DISK / f"{key}.{os.getpid()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(pages, f)
        os.replace(tmp, _DISK / f"{key}.json")
    except OSError as e:
        logging.getLogger("DocmindParser").debug("docmind disk cache skipped: %s", e)


class DocmindParser(MistralParser):
    """Parse a PDF through Aliyun Docmind into (sections, tables)."""

    jobs_submitted = 0  # process-wide count of Docmind jobs; tests read it to prove dedup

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
        max_mb: float = 100,
        max_pages: int = 1000,
    ):
        # Skip MistralParser/RAGFlowPdfParser init: nothing local is loaded.
        self.access_key_id = access_key_id
        self.access_key_secret = access_key_secret
        self.endpoint = (endpoint or DEFAULT_ENDPOINT).strip().removeprefix("https://").removeprefix("http://").rstrip("/")
        self.llm_enhancement = bool(llm_enhancement)
        self.keep_header_footer = bool(keep_header_footer)
        self.poll_interval = float(poll_interval)
        self.timeout = int(timeout)
        self.max_mb = float(max_mb)  # <= 0 disables the guard
        self.max_pages = int(max_pages)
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

    def _redact(self, text) -> str:
        """Drop keys and URL query strings (signed URLs) from any text we raise or log."""
        text = str(text)
        for secret in (self.access_key_id, self.access_key_secret):
            if secret:
                text = text.replace(secret, "<redacted>")
        return _URL_QUERY.sub(r"\1", text)

    def _failure(self, what: str, code, status, message) -> RuntimeError:
        """Map an SDK exception or error body to a clear RuntimeError (transient ones are flagged)."""
        code, message = str(code or ""), self._redact(message or "")
        probe = f"{code} {message}".lower() if code or status else ""  # no code = local/network error: do not keyword-match its text
        detail = f"{code}: {message}".strip(": ")
        if any(w in probe for w in ("notactivated", "not activated", "not open", "not subscribed", "unactivated", "activate")):
            err = RuntimeError(f"Docmind service is not activated for this Aliyun account ({detail}); activate Document Mind in the Aliyun console.")
        elif "policy expired" in probe:  # the one-shot OSS upload policy outlived a slow upload; a retry gets a fresh one
            err = RuntimeError(f"Docmind {what} failed, the upload policy expired ({detail}).")
            err.transient = True
        elif code.startswith(("InvalidAccessKey", "SignatureDoesNotMatch", "Forbidden", "NoPermission", "Unauthorized")) or status in (401, 403):
            err = RuntimeError(f"Docmind authentication failed ({detail}); check DOCMIND_ACCESS_KEY_ID/SECRET and that the RAM user has AliyunDocmindFullAccess.")
        elif any(w in probe for w in ("quota", "throttl", "toomany", "exceed", "limit")) or status == 429:
            err = RuntimeError(f"Docmind quota or rate limit reached ({detail}); retry later or raise the quota in the Aliyun console.")
            err.transient = "throttl" in probe or status == 429  # throttling clears with backoff, an exhausted quota does not
        elif status is not None and status >= 500:
            err = RuntimeError(f"Docmind {what} failed on the server side ({detail}).")
            err.transient = True
        else:
            err = RuntimeError(f"Docmind {what} failed ({detail}).")
        return err

    def _call(self, what: str, fn) -> dict:
        """Run one SDK call with bounded retries; returns the response body as a dict."""
        for attempt in range(RETRIES):
            try:
                body = fn().body.to_map()
                if "Data" in body and not body.get("Code"):
                    return body
                err = self._failure(what, body.get("Code"), None, body.get("Message"))  # error reported in the body
            except Exception as e:  # SDK exceptions carry code/status_code; network errors do not
                err = self._failure(what, getattr(e, "code", None), getattr(e, "status_code", None), str(e) or type(e).__name__)
                if not hasattr(err, "transient") and isinstance(e, NETWORK_ERRORS):
                    err.transient = True
            if not getattr(err, "transient", False) or attempt == RETRIES - 1:
                raise err from None
            delay = BACKOFF * 2**attempt
            self.logger.warning("[Docmind] %s failed (attempt %d/%d), retrying in %.1fs: %s", what, attempt + 1, RETRIES, delay, err)
            time.sleep(delay)
        raise AssertionError("unreachable")

    def _check_limits(self, pdf_bytes: bytes) -> None:
        mb = len(pdf_bytes) / 1048576
        if self.max_mb > 0 and mb > self.max_mb:
            raise DocmindLimitError(f"PDF is {mb:.1f} MB, over DOCMIND_MAX_MB={self.max_mb:g}")
        if self.max_pages > 0:
            try:
                pages = len(PdfReader(io.BytesIO(pdf_bytes)).pages)
            except Exception:
                return  # unreadable here; let Docmind decide
            if pages > self.max_pages:
                raise DocmindLimitError(f"PDF has {pages} pages, over DOCMIND_MAX_PAGES={self.max_pages}")

    def _run_job(self, pdf_bytes: bytes, filename: str, callback=None) -> tuple[list[dict], list[dict]]:
        """Submit, wait, and return (layouts, page_images_meta)."""
        from alibabacloud_docmind_api20220711 import models
        from alibabacloud_tea_util import models as util_models

        ok, reason = self.check_installation()
        if not ok:
            raise RuntimeError(reason)
        client = self._client()
        # page_index probe (live): only "1-N" prefix ranges are accepted ("2-3", "1,2,3", "[2-3]" are rejected),
        # so a later page-range task could not be cheaper than the whole document; we parse once and slice locally.
        with _LOCK:
            DocmindParser.jobs_submitted += 1
        job_id = self._call(
            "submit",
            lambda: client.submit_doc_parser_job_advance(
                models.SubmitDocParserJobAdvanceRequest(
                    file_url_object=io.BytesIO(pdf_bytes),
                    file_name=filename,
                    llm_enhancement=self.llm_enhancement,
                    output_format=["markdown", "visualLayoutInfo"],  # visualLayoutInfo adds `pos`
                ),
                util_models.RuntimeOptions(),
            ),
        )["Data"]["Id"]

        deadline = time.monotonic() + self.timeout
        while True:
            data = self._call("status query", lambda: client.query_doc_parser_status(models.QueryDocParserStatusRequest(id=job_id))).get("Data") or {}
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
            body = self._call(
                "result fetch",
                lambda: client.get_doc_parser_result(models.GetDocParserResultRequest(id=job_id, layout_step_size=LAYOUT_STEP, layout_num=len(layouts))),
            )
            batch = (body.get("Data") or {}).get("layouts") or []
            layouts += batch
            if len(batch) < LAYOUT_STEP:
                break
        meta = [o for o in data.get("OutputFormatResult") or [] if o.get("OutputType") == "pageImage"]
        return layouts, (meta[0].get("Pages") or []) if meta else []

    def _document_pages(self, pdf_bytes: bytes, filename: str, callback=None) -> list[dict]:
        """Normalized pages of the whole PDF: one Docmind job per document, shared by concurrent page-range tasks.

        ponytail: the cache and in-flight guard are per process (threads of one executor). A second executor
        process, or a restart mid-job, can still submit the same PDF again; the on-disk cache only helps once
        the first job has finished. Add a lock file or DB row if multi-process executors become routine.
        """
        key = f"{hashlib.sha256(pdf_bytes).hexdigest()}-e{int(self.llm_enhancement)}"
        now = time.time()
        with _LOCK:
            hit = _CACHE.get(key)
            if hit and now - hit[0] < CACHE_TTL:
                pages, fut, owner = hit[1], None, False
            else:
                pages, fut = None, _INFLIGHT.get(key)
                owner = fut is None
                if owner:
                    fut = _INFLIGHT[key] = Future()
        if pages is None and owner:
            try:
                pages = _disk_get(key)
                if pages is None:
                    self._check_limits(pdf_bytes)
                    layouts, meta = self._run_job(pdf_bytes, filename, callback)
                    pages = self._normalize_layouts(layouts, meta, 0, MAXIMUM_PAGE_NUMBER)
                    _disk_put(key, pages)
                with _LOCK:
                    _CACHE[key] = (time.time(), pages)
                    for old in sorted(_CACHE, key=lambda k: _CACHE[k][0])[: max(0, len(_CACHE) - MAX_CACHED_DOCS)]:
                        del _CACHE[old]
                fut.set_result(pages)
            except BaseException as e:
                fut.set_exception(e)
                raise
            finally:
                with _LOCK:
                    _INFLIGHT.pop(key, None)
        elif pages is None:
            if callback:
                callback(0.15, "[Docmind] waiting for the document job started by another page-range task")
            pages = fut.result(timeout=self.timeout + 120)
        elif callback:
            callback(0.15, "[Docmind] reusing the cached parse of this document")
        return copy.deepcopy(pages)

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

        if callback:
            callback(0.1, "[Docmind] submitting document")
        pages = self._document_pages(pdf_bytes, Path(filepath).name, callback)
        pages = [p for p in pages if from_page <= p["page_num"] < to_page]
        with _RENDER_LOCK:
            self.__images__(pdf_bytes, zoomin=1)  # page_from stays 0; absolute page index == image index
        if callback:
            callback(0.75, f"[Docmind] parsed {sum(len(p['blocks']) for p in pages)} blocks across {len(pages)} pages")
        return self._transfer_to_sections(pages, parse_method), []
