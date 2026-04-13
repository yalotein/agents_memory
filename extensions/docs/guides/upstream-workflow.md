# RAGFlow Upstream Sync Workflow

**Goal**: Safely and efficiently sync RAGFlow official updates to the agents_memory project

---

## 📋 Prerequisites

### 1. Git Remote Configuration

```bash
cd ragflow
git remote -v
```

**You should see:**
```
origin    https://github.com/frankji-groundcontrol/agents_memory.git (fetch)
origin    https://github.com/frankji-groundcontrol/agents_memory.git (push)
upstream  https://github.com/infiniflow/ragflow.git (fetch)
upstream  https://github.com/infiniflow/ragflow.git (push)
```

### 2. Current Branch Status

```bash
git status
# Ensure working directory is clean
# No uncommitted changes
```

---

## 🚀 Sync Workflow

### Method 1: Using Claude Code Skill (Recommended)

```bash
# In agents_memory/ directory
cd /Users/xiaozhou/Desktop/repos/agents_memory

# 1. View upstream changes
/list-upstream-changes

# 2. Sync upstream
/sync-upstream

# 3. Resolve conflicts (if any)
/resolve-conflicts

# 4. Test merge
/test-merge

# 5. Generate changelog
/generate-merge-changelog
```

### Method 2: Using Automated Script

```bash
cd /Users/xiaozhou/Desktop/repos/agents_memory

# Run sync script
bash scripts/sync-upstream.sh
```

**The script will automatically:**
1. Fetch upstream
2. Detect new versions
3. Create merge branch
4. Execute merge
5. Report conflicts
6. Provide next steps guidance

### Method 3: Manual Sync (Full Control)

```bash
# Enter ragflow directory
cd ragflow

# 1. Fetch upstream
git fetch upstream --tags

# 2. View current version
CURRENT_TAG=$(git describe --tags --abbrev=0)
echo "Current version: $CURRENT_TAG"

# 3. View latest version
LATEST_TAG=$(git tag -l "v*" | sort -V | tail -1)
echo "Latest version: $LATEST_TAG"

# 4. View changes
git log ${CURRENT_TAG}..${LATEST_TAG} --oneline
git diff ${CURRENT_TAG}..${LATEST_TAG} --stat

# 5. Create merge branch
git checkout -b merge/upstream-${LATEST_TAG}

# 6. Merge upstream
git merge upstream/main

# 7. Resolve conflicts (if any)
# Edit conflict files
git add <resolved-files>
git commit -m "Merge upstream ${LATEST_TAG}"

# 8. Test
cd /Users/xiaozhou/Desktop/repos/agents_memory
bash scripts/test-upstream-merge.sh

# 9. Merge to main branch
cd ragflow
git checkout main
git merge merge/upstream-${LATEST_TAG}
git push origin main
```

---

## ⚠️ Conflict Resolution

### Prioritize High-Risk Files

**High-Risk File List:**
1. `docker/docker-compose.yml` - Docker configuration
2. `api/db/models.py` - Data models
3. `rag/app/` - RAG application logic
4. `agent/component/` - Agent components
5. `conf/` - Configuration files

### Conflict Resolution Strategy

#### Strategy 1: Keep Custom Configuration

```bash
# Example: docker/docker-compose.yml
# Keep your port configuration
# Adopt upstream service definition

<<<<<<< HEAD
ports:
  - "8080:80"    # Your configuration
=======
ports:
  - "80:80"      # upstream configuration
>>>>>>> upstream/main

# Resolve to:
ports:
  - "8080:80"    # Keep your configuration
```

#### Strategy 2: Adopt Upstream New Features

```bash
# Example: api/db/models.py
# Adopt upstream model
# Re-apply custom fields

# 1. Adopt upstream version
git checkout --theirs api/db/models.py

# 2. Add custom fields
# (Refer to your documentation)
```

#### Strategy 3: Merge Configuration

```bash
# Example: conf/service_conf.yaml
# Merge both versions' configuration

# Use merge tool
git mergetool conf/service_conf.yaml

# Or manually edit
# Keep environment variable overrides
# Adopt upstream new configuration items
```

### Conflict Resolution Process

```bash
# 1. View conflict files
git diff --name-only --diff-filter=U

# 2. Resolve conflicts one by one
for file in $(git diff --name-only --diff-filter=U); do
    echo "Resolving conflict: $file"
    # Open with editor
    code $file
    # Mark as resolved
    git add $file
done

# 3. Commit merge
git commit -m "Merge upstream ${LATEST_TAG} with conflict resolution"
```

---

## 🧪 Testing and Verification

### Unit Tests

```bash
# LangChain Agent tests
cd extensions/custom-services/langchain_agent
pytest tests/ -v

# Other extension tests
cd /Users/xiaozhou/Desktop/repos/agents_memory
pytest extensions/testing/unit/ -v
```

### Integration Tests

```bash
# RAGFlow service tests
cd ragflow/docker
docker compose -f docker-compose-test.yml up --abort-on-container-exit
```

### E2E Tests

```bash
# MCP tests
cd extensions/testing/e2e/mcp_test
bash run_test.sh

# Or use pytest
pytest extensions/testing/e2e/ -v
```

### Verification Checklist

- [ ] Unit tests pass
- [ ] Integration tests pass
- [ ] E2E tests pass
- [ ] Docker services start normally
- [ ] API endpoints respond normally
- [ ] Custom extensions work properly

---

## 📝 Changelog

### Auto-Generate

```bash
cd /Users/xiaozhou/Desktop/repos/agents_memory
bash scripts/generate-merge-changelog.sh v0.21.1 v0.22.0
```

**Generated log includes:**
- Version change information
- Commit statistics
- File change list
- High-risk file warnings
- Test results
- Deployment recommendations

### Manual Recording

Record in `docs/MERGE_LOG_YYYYMMDD.md`:

```markdown
# RAGFlow Upgrade Log

## Basic Information
- Upgrade version: v0.21.1 → v0.22.0
- Upgrade date: 2026-04-13
- Merge branch: merge/upstream-v0.22.0

## Change Summary
- New features...
- Bug fixes...
- Breaking changes...

## Conflict Resolution
- docker/docker-compose.yml: Keep port configuration
- api/db/models.py: Adopt upstream, re-apply custom fields

## Test Results
- Unit tests: ✅ 245/245
- Integration tests: ✅ 12/12
- E2E tests: ✅ 8/10

## Deployment Recommendations
1. Backup database
2. Update configuration files
3. Restart services
4. Verify functionality
```

---

## 🔄 Rollback Strategy

### Option 1: Quick Rollback

```bash
cd ragflow

# View commit before merge
git reflog

# Rollback to pre-merge state
git reset --hard <merge-before-commit>

# Push to remote
git push origin main --force
```

### Option 2: Create Rollback Branch

```bash
cd ragflow

# Create backup branch before merge
git checkout main
git branch backup-before-merge

# Merge upstream
git merge upstream/main

# If issues, rollback
git checkout backup-before-merge
git branch -D main  # Delete problematic main
git branch main     # Recreate main
git push origin main --force
```

### Option 3: Use Revert

```bash
cd ragflow

# Revert merge commit
git revert -m 1 <merge-commit-hash>

# Push rollback
git push origin main
```

---

## 📅 Regular Sync Schedule

### Recommended Frequency

- **Monthly Sync**: For stable versions
- **Bi-weekly Sync**: For active development
- **On-demand Sync**: When important feature updates are available

### Pre-Sync Checklist

- [ ] Review upstream changelog
- [ ] Assess change scope
- [ ] Check for breaking changes
- [ ] Prepare rollback plan
- [ ] Notify team members

### Post-Sync Verification

- [ ] Run complete test suite
- [ ] Verify custom extensions
- [ ] Check configuration files
- [ ] Update documentation
- [ ] Notify team members

---

## 🎯 Best Practices

### 1. Branch Isolation

```bash
# Always merge in dedicated branch
git checkout -b merge/upstream-v0.22.0

# Don't merge directly in main branch
# ❌ git checkout main
# ❌ git merge upstream/main
```

### 2. Small Steps

```bash
# Sync regularly, avoid large divergence
# Don't wait until too far behind to sync
```

### 3. Document Everything

```bash
# Record all merge decisions
# Record conflict resolution process
# Generate detailed changelog
```

### 4. Test-Driven

```bash
# Before merge: Verify in test environment
# After merge: Run complete tests
# Before production: Verify in staging environment
```

### 5. Team Collaboration

```bash
# Before sync: Notify team
# During sync: Share progress
# After sync: Share experiences
```

---

## 🆘 FAQ

### Q1: How to skip a version?

```bash
# Directly merge target version
git merge v0.23.0  # Skip v0.22.0
```

### Q2: How to merge only specific features?

```bash
# Use cherry-pick
git cherry-pick <commit-hash>
```

### Q3: What if there are too many conflicts?

```bash
# 1. Assess sync cost
git diff --stat upstream/main

# 2. Consider postponing to next version
# Or adopt manual cherry-pick strategy
```

### Q4: How to verify merge success?

```bash
# 1. Run complete tests
bash scripts/test-upstream-merge.sh

# 2. Check service status
cd ragflow/docker
docker compose ps

# 3. Verify API endpoints
curl http://localhost:80/api/health
```

---

## 📚 Related Documentation

- [RAGFlow Update Management Skill](../claude-code-skills/skills/ragflow-updater/SKILL.md)
- [Upgrade Guide](../../docs/UPGRADE_GUIDE.md)
- [ADR-001: Why Use Fork](../architecture/ADR-001-ragflow-fork.md)

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory Team
