# auth

How the platform checks who is calling. Every platform route takes a bearer credential:
either an access key (`sk_am_...`) or a sign-in session token (`ams_...`). This folder
turns that credential into a user and workspace, and checks it again on every request, so
a removed member or a revoked session stops working at once.

| File | What it does |
| --- | --- |
| [live_principal.py](live_principal.py) | Bearer dependency for every platform route: live membership check, 403 for team keys on management routes |
| [throttle.py](throttle.py) | Keyed failure window behind the sign-in limit. It counts recent failures in this process only, so the limit resets on restart. |
| [__init__.py](__init__.py) | Exposes the modules above |
