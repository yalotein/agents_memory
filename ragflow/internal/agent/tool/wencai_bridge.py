"""Small, secret-safe bridge from the Go tool to the locked Python provider."""

import json
import os
import sys


COOKIE_FIELDS = {"user", "userid", "ticket"}
MAX_COOKIE_LENGTH = 16_384
MAX_REPORT_LENGTH = 12_000


def validate_cookie(cookie: str) -> bool:
    if not cookie or len(cookie) > MAX_COOKIE_LENGTH or "\r" in cookie or "\n" in cookie:
        return False
    fields = set()
    for part in cookie.split(";"):
        name, separator, value = part.partition("=")
        if separator and value.strip():
            fields.add(name.strip().lower())
    return COOKIE_FIELDS.issubset(fields)


def main() -> int:
    try:
        request = json.load(sys.stdin)
        cookie = os.environ.get("WENCAI_COOKIE", "").strip()
        if not validate_cookie(cookie):
            print(json.dumps({"error_type": "InvalidCredential"}))
            return 0

        import pywencai

        top_n = max(1, int(request["top_n"]))
        result = pywencai.get(
            query=str(request["query"]),
            query_type=str(request["query_type"]),
            perpage=str(top_n),
            cookie=cookie,
            loop=False,
            retry=1,
            sleep=0,
            log=False,
            strict=True,
            request_params={"allow_redirects": False},
        )
        if result is None or getattr(result, "empty", False):
            report = "No matching records."
        elif hasattr(result, "head") and hasattr(result, "to_string"):
            report = result.head(top_n).to_string(
                index=False,
                max_rows=top_n,
                max_cols=50,
                max_colwidth=160,
            )
        else:
            report = str(result)[:MAX_REPORT_LENGTH]
        print(json.dumps({"report": report[:MAX_REPORT_LENGTH]}, ensure_ascii=False))
        return 0
    except Exception as error:  # Provider exceptions may contain URLs or response data.
        error_type = type(error).__name__
        if not error_type.isascii() or not error_type.isidentifier():
            error_type = "ProviderError"
        print(json.dumps({"error_type": error_type}))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
