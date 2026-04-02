# SANDBOX SUBTREE

## OVERVIEW
`sandbox/` is an independent code-execution service with Docker-managed runner pools and gVisor runtime requirements.

## WHERE TO LOOK
- Service API: `sandbox/executor_manager/`
- Runtime/security core: `sandbox/executor_manager/core/`, `sandbox/executor_manager/services/`
- Base images: `sandbox/sandbox_base_image/`
- Startup automation: `sandbox/scripts/`, `sandbox/Makefile`
- Integration tests: `sandbox/tests/`

## CONVENTIONS
- Treat `.env.example` as required setup contract.
- Use Makefile targets for normal dev/test workflow.
- Keep security checks centralized in `services/security.py`.
- Keep request schemas and execution logic aligned (`models/schemas.py` ↔ `services/execution.py`).

## ANTI-PATTERNS
- Do not assume macOS-native end-to-end sandbox execution parity with Linux gVisor setup.
- Do not bypass AST security checks in request handlers.
- Do not change container limits/timeouts without matching test updates.

## COMMANDS
```bash
cp .env.example .env
make setup
make build
make start
make test
```
