# API SUBTREE

## OVERVIEW
`api/` is the backend authority layer: Flask app factory, route blueprints, Peewee models, service classes, and request validation helpers.

## WHERE TO LOOK
- Routes: `api/apps/*_app.py`
- SDK endpoints: `api/apps/sdk/*.py`
- DB models: `api/db/db_models.py`
- Service logic: `api/db/services/*.py`
- Validation/utilities: `api/utils/validation_utils.py`, `api/utils/api_utils.py`

## CONVENTIONS
- Keep HTTP handlers thin; business logic belongs in `api/db/services/`.
- Use `@validate_request` and parsing helpers from `api/utils/validation_utils.py`.
- Use response helpers from `api/utils/api_utils.py` (`get_json_result`, `get_data_error_result`).
- Auth and permission checks should use existing decorators/helpers, not ad-hoc checks.
- Route module naming is `*_app.py`; blueprint registration is pattern-based.

## ANTI-PATTERNS
- Do not duplicate DB access in routes when a service already exists.
- Do not bypass existing tenant/team permission checks for KB/file operations.
- Do not introduce a second model layer; Peewee in `db_models.py` is canonical.

## COMMANDS
```bash
export PYTHONPATH=$(pwd)
python api/ragflow_server.py
pytest test/testcases/test_http_api/ --level=p2 --client-type=http
```
