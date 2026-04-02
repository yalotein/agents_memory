# Documentation Migration Mapping

This file tracks the movement of documentation from old locations to new organized locations.

## Redirect Mapping

### explanation/ → docs/develop/api-internals/

| Old Path | New Path | Status |
|----------|----------|--------|
| `explaination/API.md` | `docs/develop/api-internals/API.md` | ✅ Moved |
| `explaination/document_app_explaination.md` | `docs/develop/api-internals/document_app_explaination.md` | ✅ Moved |

### knowledge/doc/ → docs/develop/knowledge-subsystem/

| Old Path | New Path | Status |
|----------|----------|--------|
| `knowledge/doc/API_DESIGN.md` | `docs/develop/knowledge-subsystem/API_DESIGN.md` | ✅ Moved |
| `knowledge/doc/DESIGN_DOC.md` | `docs/develop/knowledge-subsystem/DESIGN_DOC.md` | ✅ Moved |
| `knowledge/doc/IMPLEMENTATION_GUIDE.md` | `docs/develop/knowledge-subsystem/IMPLEMENTATION_GUIDE.md` | ✅ Moved |

## Notes

- Old directories (`explaination/`, `knowledge/doc/`) can be removed after validation
- Consider adding redirect stubs if other projects link to these paths
- Update any internal references to use new paths

---

**Created:** 2026-04-02
**Owner:** @rebeccaz4
