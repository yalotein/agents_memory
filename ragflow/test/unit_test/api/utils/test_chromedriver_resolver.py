from __future__ import annotations

import pytest

from api.utils.web_utils import __send_devtools, _resolve_chromedriver_binary


def _executable(path):
    path.write_bytes(b"\x7fELFtest driver placeholder")
    path.chmod(0o755)
    return path


def test_resolver_uses_executable_reported_driver(tmp_path):
    driver = _executable(tmp_path / "chromedriver")

    assert _resolve_chromedriver_binary(str(driver)) == str(driver)


def test_resolver_skips_third_party_notice_and_uses_sibling_binary(tmp_path):
    notice = tmp_path / "THIRD_PARTY_NOTICES.chromedriver"
    notice.write_text("license text, not an executable")
    notice.chmod(0o755)
    driver = _executable(tmp_path / "chromedriver")
    driver.chmod(0o644)

    assert _resolve_chromedriver_binary(str(notice)) == str(driver)
    assert driver.stat().st_mode & 0o100


def test_resolver_rejects_missing_or_non_executable_driver(tmp_path):
    notice = tmp_path / "THIRD_PARTY_NOTICES.chromedriver"
    notice.write_text("license text")
    notice.chmod(0o644)

    with pytest.raises(RuntimeError, match="executable ChromeDriver binary"):
        _resolve_chromedriver_binary(str(notice))


def test_send_devtools_uses_supported_selenium_cdp_api():
    class Driver:
        def execute_cdp_cmd(self, cmd, params):
            return {"cmd": cmd, "params": params}

    result = __send_devtools(Driver(), "Page.printToPDF", {"printBackground": True})

    assert result == {"cmd": "Page.printToPDF", "params": {"printBackground": True}}
