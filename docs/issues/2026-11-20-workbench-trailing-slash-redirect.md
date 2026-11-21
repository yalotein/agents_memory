# 2026-11-20 Gateway `/workbench/` redirects to the platform origin

**Status:** resolved 2026-11-20 (`85535d9`, rescue Phase 5 exit). After P5-3 the trailing-slash
path answered a proxied 404; the platform now serves the Workbench page at `/workbench/`, so the
gateway answers 200 `text/html` with no redirect. Test: `tests/test_memory_web_api.py`
(`test_workbench_assets_do_not_allow_path_traversal`). Originally open, low; recorded by the Phase 1 exit run of the
[release rescue plan](../plans/2026-11-19-release-rescue/2026-11-19-release-rescue.md)
([exit record](../changelogs/2026-11-20-rescue-p1.md)).

## What is wrong

On the gateway (`:18081`), `GET /workbench` serves the Workbench (200), but `GET /workbench/`
is proxied to the platform, which answers `307` with an absolute `Location` on its own origin
(`http://127.0.0.1:8009/workbench`). The browser then runs the Workbench from the platform
origin, where `GET /workbench/session` is 404 and `POST /workbench/session` is 405, so Enter
workspace fails. Measured with `curl -w '%{http_code} %{redirect_url}'` on `f4535eb`.

## Fix direction

The gateway answers `/workbench/` itself with a relative redirect to `/workbench` (or serves
the same page), with a gateway test. Owner task: P5-3 (Workbench rebuild) or any earlier
gateway task that touches `gateway/app.py`.
