# /sync-ragflow

**Quick Command**: Sync RAGFlow upstream updates

---

## 📋 Command Description

`/sync-ragflow` is a shortcut command for `/sync-upstream`, used to sync the latest version of RAGFlow upstream.

---

## 🎯 Features

Automatically executes the following operations:
1. Detect upstream new version
2. Fetch upstream
3. Create merge branch
4. Execute merge
5. Report conflicts (if any)
6. Run tests
7. Generate changelog

---

## 💡 Usage

### Basic Usage

```bash
/sync-ragflow
```

### With Options

```bash
/sync-ragflow --test-only     # Only run tests, don't execute merge
/sync-ragflow --force          # Force merge, skip conflict check
/sync-ragflow --dry-run       # Preview sync operation, don't actually execute
```

---

## 📊 Output Examples

### Successful Sync

```bash
User: /sync-ragflow
Agent: Starting RAGFlow upstream sync...
       Current version: v0.21.1
       Latest version: v0.22.0
       Found 150+ commits, syncing...
       ✅ Merge successful, no conflicts
       Running tests...
       ✅ 245/245 unit tests passed
       ✅ 12/12 integration tests passed
       ✅ 8/10 E2E tests passed
       Generating changelog...
       ✅ Log generated: docs/MERGE_LOG_20260413.md
       Sync complete!
```

### Conflicts Detected

```bash
User: /sync-ragflow
Agent: Starting RAGFlow upstream sync...
       Current version: v0.21.1
       Latest version: v0.22.0
       ⚠️ Merge conflicts detected
       🔴 High priority conflicts:
       1. docker/docker-compose.yml
          Suggestion: Keep port configuration, adopt upstream service definition
       2. api/db/models.py
          Suggestion: Adopt upstream, re-apply custom fields
       Please resolve conflicts manually, then use /resolve-conflicts for help
```

---

## 🔧 How It Works

1. **Detect Updates**
   - Fetch upstream tags
   - Compare version differences
   - Assess update impact

2. **Create Branch**
   - Create from main branch
   - Name: `sync/upstream-{version}`
   - Ensure clean merge environment

3. **Execute Merge**
   - Fetch upstream
   - Merge upstream/main
   - Handle merge conflicts

4. **Run Tests**
   - Unit tests
   - Integration tests
   - E2E tests

5. **Generate Report**
   - Changelog
   - Test report
   - Deployment suggestions

---

## ⚠️ Notes

- **Does not auto-push to origin**: Requires your manual verification before pushing
- **Uses dedicated branch**: Does not affect main branch
- **Requires conflict confirmation**: Does not auto-resolve conflicts

---

## 🎯 Equivalent Commands

`/sync-ragflow` is equivalent to:

```bash
/sync-upstream
```

Or:

```bash
bash scripts/sync-upstream.sh
```

---

## 📚 Related Commands

- `/list-upstream-changes` - View upstream updates
- `/resolve-conflicts` - Resolve conflicts
- `/test-merge` - Test merge
- `/generate-merge-changelog` - Generate changelog

---

## 📚 Related Documentation

- [RAGFlow Update Management Skill](../skills/ragflow-updater/SKILL.md)
- [Upstream Sync Workflow](../../docs/guides/upstream-workflow.md)

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory team
