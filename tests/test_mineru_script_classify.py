"""scripts/test_mineru.py must turn a TLS failure of the MinerU CDN into MINERU_CDN_CERT, wherever it happens."""

import importlib.util
import ssl
import urllib.error
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "test_mineru.py"
spec = importlib.util.spec_from_file_location("test_mineru_script", SCRIPT)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


def test_cert_failure_while_fetching_the_demo_pdf_is_the_cdn_case():
    err = urllib.error.URLError(ssl.SSLCertVerificationError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate has expired"))
    assert script.classify(err)[:2] == ("MINERU_CDN_CERT", 3)


def test_timeout_and_other_failures_keep_their_own_tags():
    assert script.classify(TimeoutError("task timed out waiting"))[:2] == ("MINERU_PENDING", 2)
    tag, code, msg = script.classify(RuntimeError("HTTP 500 from https://mineru.net/x?sig=secret Bearer abc"))
    assert (tag, code) == ("MINERU_FAIL", 1) and "secret" not in msg and "abc" not in msg
