# security

Tests of the secret scanner in [`scripts/security/`](../../scripts/security/README.md).

| File | What it is |
| --- | --- |
| [test_scan_secrets.py](test_scan_secrets.py) | Checks that the scanner flags the insecure fixture and real-looking keys, passes the clean fixture and placeholders, and never prints a full secret |
| [__init__.py](__init__.py) | Package marker |
