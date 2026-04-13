# agents_memory Upgrade Guide

**Version**: v0.1.0
**Last Updated**: 2026-04-13

---

## 📋 Table of Contents

- [Upgrade Overview](#upgrade-overview)
- [Upgrade Process](#upgrade-process)
- [High-Risk Files List](#high-risk-files-list)
- [Rollback Strategy](#rollback-strategy)
- [Common Questions](#common-questions)

---

## 🎯 Upgrade Overview

### Upgrade Objectives

Upgrade RAGFlow in agents_memory from current version to the latest version, while:
- ✅ Preserving all custom extensions
- ✅ Minimizing conflict resolution
- ✅ Ensuring service stability
- ✅ Complete testing validation

### Upgrade Frequency

- **Recommended Frequency**: Monthly
- **Minimum Frequency**: Quarterly
- **Emergency Upgrade**: When critical security fixes are available

### Pre-Upgrade Preparation

- [ ] Back up database
- [ ] Back up configuration files
- [ ] Notify team members
- [ ] Prepare rollback plan
- [ ] Validate in test environment

---

## 🔄 Upgrade Process

### Step 1: Check Current Version

```bash
cd /Users/xiaozhou/Desktop/repos/agents_memory/ragflow

# View current version
git describe --tags --abbrev=0
# Or view commit
git log --oneline -1
```

### Step 2: Detect New Version

```bash
# Fetch upstream
git fetch upstream --tags

# View latest version
git tag -l "v*" | sort -V | tail -1

# View version differences
git log HEAD..upstream/main --oneline
```

**Using Claude Code Skill:**
```bash
/list-upstream-changes
```

### Step 3: Create Upgrade Branch

```bash
cd /Users/xiaozhou/Desktop/repos/agents_memory/ragflow

# Create dedicated branch
git checkout -b upgrade/ragflow-$(git tag -l "v*" | sort -V | tail -1)
```

### Step 4: Merge Upstream

**Method 1: Using Automation Script (Recommended)**
```bash
cd /Users/xiaozhou/Desktop/repos/agents_memory
bash scripts/sync-upstream.sh
```

**Method 2: Using Claude Code Skill**
```bash
/sync-upstream
```

**Method 3: Manual Execution**
```bash
cd ragflow
git fetch upstream
git merge upstream/main
```

### Step 5: Resolve Conflicts

#### View Conflicted Files

```bash
git diff --name-only --diff-filter=U
```

#### Prioritize High-Risk Files

**Priority 1: Docker Configuration**
```bash
# docker/docker-compose.yml
# Strategy: Preserve port configuration, adopt upstream service definitions
```

**Priority 2: Data Models**
```bash
# api/db/models/
# Strategy: Adopt upstream, reapply custom fields
```

**Priority 3: Configuration Files**
```bash
# conf/
# Strategy: Merge configurations, preserve environment variable overrides
```

#### Conflict Resolution Example

```bash
# 1. View conflicts
git diff docker/docker-compose.yml

# 2. Edit file
code docker/docker-compose.yml

# 3. Mark as resolved
git add docker/docker-compose.yml

# 4. Continue resolving other conflicts
# Repeat above steps
```

**Using Claude Code Skill:**
```bash
/resolve-conflicts
```

### Step 6: Run Tests

```bash
cd /Users/xiaozhou/Desktop/repos/agents_memory

# Run complete test suite
bash scripts/test-upstream-merge.sh
```

**Test Coverage:**
1. Unit tests
2. Integration tests
3. E2E tests
4. Custom extension tests

### Step 7: Generate Changelog

```bash
# Generate detailed log
bash scripts/generate-merge-changelog.sh v0.21.1 v0.22.0

# Log saved to: docs/MERGE_LOG_YYYYMMDD.md
```

### Step 8: Merge to Main Branch

```bash
cd ragflow

# After tests pass, merge to main
git checkout main
git merge upgrade/ragflow-v0.22.0

# Push to remote
git push origin main
```

### Step 9: Deploy

```bash
# 1. Stop services
cd ragflow/docker
docker compose down

# 2. Update code
cd /Users/xiaozhou/Desktop/repos/agents_memory
git pull origin main

# 3. Update dependencies (if any)
cd ragflow
pip install -r requirements.txt

# 4. Database migration
alembic upgrade head

# 5. Restart services
cd docker
docker compose up -d

# 6. Verify services
curl http://localhost:80/api/health
```

---

## ⚠️ High-Risk Files List

### 🔴 High-Risk Files

| File Path | Risk Level | Description | Resolution Strategy |
|---------|-----------|-------------|-------------------|
| `ragflow/docker/docker-compose.yml` | 🔴 High | Docker configuration | Preserve ports/environment variables, adopt service definitions |
| `ragflow/api/db/models/` | 🔴 High | Data models | Adopt upstream, reapply custom fields |
| `ragflow/api/db/alembic/versions/` | 🔴 High | Database migrations | Preserve custom migrations, merge upstream migrations |

### 🟡 Medium-Risk Files

| File Path | Risk Level | Description | Resolution Strategy |
|---------|-----------|-------------|-------------------|
| `ragflow/rag/app/` | 🟡 Medium | RAG application logic | Merge, check custom plugin compatibility |
| `ragflow/agent/component/` | 🟡 Medium | Agent components | Merge, verify custom components |
| `ragflow/conf/` | 🟡 Medium | Configuration files | Merge, preserve environment variable overrides |
| `ragflow/web/src/` | 🟡 Medium | Frontend code | Merge, check custom UI modifications |

### 🟢 Low-Risk Files

| File Path | Risk Level | Description | Resolution Strategy |
|---------|-----------|-------------|-------------------|
| `ragflow/docs/` | 🟢 Low | Documentation | Adopt upstream |
| `ragflow/README.md` | 🟢 Low | README | Adopt upstream |
| `ragflow/LICENSE` | 🟢 Low | License | Adopt upstream |

---

## 🔄 Rollback Strategy

### Method 1: Git Reset (Fast)

```bash
cd ragflow

# 1. View commit before merge
git reflog | grep "before merge"

# 2. Rollback to before merge
git reset --hard <commit-hash>

# 3. Push rollback
git push origin main --force

# 4. Restart services
cd docker
docker compose down
docker compose up -d
```

### Method 2: Revert Merge (Safe)

```bash
cd ragflow

# 1. Revert merge commit
git revert -m 1 <merge-commit-hash>

# 2. Push rollback
git push origin main

# 3. Restart services
cd docker
docker compose down
docker compose up -d
```

### Method 3: Branch Switch (Safest)

```bash
cd ragflow

# 1. Create backup branch before merge
git branch backup-before-upgrade

# 2. Merge upstream
git merge upstream/main

# 3. If there are issues, switch back to backup
git checkout backup-before-upgrade
git branch -D main
git branch main
git push origin main --force

# 4. Restart services
cd docker
docker compose down
docker compose up -d
```

### Post-Rollback Verification

```bash
# 1. Check service status
docker compose ps

# 2. Check logs
docker compose logs -f

# 3. Verify functionality
curl http://localhost:80/api/health

# 4. Run tests
cd /Users/xiaozhou/Desktop/repos/agents_memory
bash scripts/test-upstream-merge.sh
```

---

## 📅 Upgrade Checklist

### Before Upgrade

- [ ] Back up database
  ```bash
  # PostgreSQL
  pg_dump -U postgres ragflow > backup_$(date +%Y%m%d).sql
  ```

- [ ] Back up configuration files
  ```bash
  cp ragflow/conf/service_conf.yaml backup/
  ```

- [ ] Record current version
  ```bash
  git describe --tags --abbrev=0 > VERSION.txt
  ```

- [ ] Notify team members
  ```bash
  # Send email/Slack notification
  # Explain upgrade time and impact
  ```

### During Upgrade

- [ ] Merge in dedicated branch
- [ ] Resolve conflicts one by one
- [ ] Run complete tests
- [ ] Generate changelog
- [ ] Document all decisions

### After Upgrade

- [ ] Verify service startup
  ```bash
  docker compose ps
  curl http://localhost:80/api/health
  ```

- [ ] Verify core functionality
  ```bash
  # Test document upload
  # Test knowledge base creation
  # Test Agent conversation
  ```

- [ ] Verify custom extensions
  ```bash
  # Test LangChain Agent
  # Test Knowledge Frontend
  # Test Supabase integration
  ```

- [ ] Monitor logs
  ```bash
  docker compose logs -f | grep -i error
  ```

- [ ] Notify team upgrade complete

---

## 🚨 Common Questions

### Q1: Service won't start after upgrade?

**Cause**: Configuration file conflicts or dependency changes

**Solution**:
```bash
# 1. Check logs
docker compose logs ragflow-api

# 2. Check configuration
diff backup/service_conf.yaml ragflow/conf/service_conf.yaml

# 3. Rollback configuration
cp backup/service_conf.yaml ragflow/conf/

# 4. Restart service
docker compose restart
```

### Q2: Database migration failed?

**Cause**: Data model conflicts

**Solution**:
```bash
# 1. Check migration status
cd ragflow
alembic current

# 2. View migration history
alembic history

# 3. Manually resolve conflicts
# Edit migration files

# 4. Mark as resolved
alembic stamp head
```

### Q3: Custom extensions not working?

**Cause**: API changes or dependency conflicts

**Solution**:
```bash
# 1. Check extension logs
docker compose logs langchain-agent

# 2. Update extension dependencies
cd extensions/custom-services/langchain_agent
pip install -r requirements.txt

# 3. Check API compatibility
curl http://localhost:80/api/docs
```

### Q4: How to skip a version?

**Method**: Directly merge target version

```bash
# Skip v0.22.0, directly upgrade to v0.23.0
git fetch upstream --tags
git checkout -b upgrade/ragflow-v0.23.0
git merge v0.23.0
```

### Q5: Performance degraded after upgrade?

**Cause**: Configuration changes or resource limits

**Solution**:
```bash
# 1. Check resource usage
docker stats

# 2. Adjust configuration
vim ragflow/docker/docker-compose.yml
# Increase memory limits, etc.

# 3. Restart service
docker compose up -d
```

---

## 📊 Upgrade Report Template

Generate a report after each upgrade:

```markdown
# RAGFlow Upgrade Report

## Basic Information
- **Upgrade Version**: v0.21.1 → v0.22.0
- **Upgrade Date**: 2026-04-13
- **Executor**: Your Name
- **Upgrade Branch**: upgrade/ragflow-v0.22.0

## Upgrade Summary
- **New Features**: ...
- **Bug Fixes**: ...
- **Breaking Changes**: ...

## Conflict Resolution
1. docker/docker-compose.yml
   - Conflict cause: ...
   - Resolution: ...

2. api/db/models.py
   - Conflict cause: ...
   - Resolution: ...

## Test Results
- Unit tests: ✅ 245/245
- Integration tests: ✅ 12/12
- E2E tests: ✅ 8/10
- Custom extensions: ✅ All passed

## Deployment Verification
- Service startup: ✅
- API health: ✅
- Core functionality: ✅
- Custom extensions: ✅

## Issues and Resolutions
- **Issue 1**: ...
  - **Resolution**: ...

## Rollback Preparation
- **Rollback script**: ...
- **Backup location**: ...

## Lessons Learned
- ...
```

---

## 📚 Related Documentation

- [Upstream Sync Workflow](../extensions/docs/guides/upstream-workflow.md)
- [RAGFlow Update Management Skill](../extensions/claude-code-skills/skills/ragflow-updater/SKILL.md)
- [ADR-001: Why Use Fork](../extensions/docs/architecture/ADR-001-ragflow-fork.md)

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory team
