# auth

Auth helpers used by the LangChain agent.

| Path | What it is |
| --- | --- |
| [__init__.py](__init__.py) | File |
| [live_principal.py](live_principal.py) | Bearer dependency for every platform route: live membership check, 403 for team keys on management routes |
| [throttle.py](throttle.py) | Keyed failure window behind the sign-in limit |
