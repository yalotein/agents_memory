"""Auth seam for the platform: native accounts and access keys only.

* :mod:`live_principal` — the one bearer resolver: an ``sk_am_`` access key
  (hashed lookup plus a live membership check) or an ``ams_`` native session
  token (0014); any other bearer is 401 with no network call.
* :mod:`throttle` — the keyed failure window behind the sign-in limit.
"""

__all__ = ["live_principal", "throttle"]
