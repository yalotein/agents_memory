# TEST SUBTREE

## OVERVIEW
`test/` is the main integration/unit test tree for backend APIs and shared utilities.

## WHERE TO LOOK
- Integration suites: `test/testcases/test_http_api/`, `test/testcases/test_web_api/`, `test/testcases/test_sdk_api/`
- Shared fixtures/helpers: `test/testcases/conftest.py`, `test/testcases/libs/`, `test/testcases/utils/`
- Unit tests: `test/unit_test/`

## CONVENTIONS
- Use markers `p1`, `p2`, `p3` for test priority routing.
- Respect fixture layering from `test/testcases/conftest.py`.
- Reuse existing helper functions in `common.py` per test domain.

## ANTI-PATTERNS
- Do not create duplicated auth helpers when fixture helpers already exist.
- Do not skip marker assignment for new integration tests.
- Do not rely on brittle timing sleeps when `wait_for` helpers exist.

## COMMANDS
```bash
pytest test/testcases/ --level=p2 --client-type=http
pytest test/testcases/ --level=p2 --client-type=python_sdk
pytest test/unit_test/ -q
```

## NOTES
- New integration tests should include marker coverage (`p1`/`p2`/`p3`) intentionally.
- Reuse fixture factories and helper utilities before adding ad-hoc setup code.
