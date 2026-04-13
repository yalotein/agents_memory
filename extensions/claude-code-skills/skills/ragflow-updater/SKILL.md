---
name: ragflow-updater
description: RAGFlow fork and upstream sync management - Automated fetch, merge, conflict resolution, testing, and changelog generation
origin: agents-memory
---

# RAGFlow Fork Update Management Skill

## Features

Automate the synchronization process between RAGFlow fork and official upstream:
1. Detect upstream new versions
2. Fetch and compare changes
3. Merge in dedicated branch
4. Resolve conflicts (prioritize high-risk files)
5. Run verification tests
6. Generate changelog

## Prerequisites

- ragflow/ directory must have two remotes configured:
  - `origin`: Your GitHub fork
  - `upstream`: Official RAGFlow repository (https://github.com/infiniflow/ragflow.git)

## Workflow

### Step 1: Check Remote Configuration
```bash
cd ragflow
git remote -v
# Should show:
# origin    https://github.com/YOUR_USERNAME/ragflow.git (fetch)
# origin    https://github.com/YOUR_USERNAME/ragflow.git (push)
# upstream  https://github.com/infiniflow/ragflow.git (fetch)
# upstream  https://github.com/infiniflow/ragflow.git (push)
```

### Step 2: Detect New Version
```bash
cd ragflow
git fetch upstream --tags
CURRENT_TAG=$(git describe --tags --abbrev=0)
LATEST_TAG=$(git tag -l "v*" | sort -V | tail -1)
echo "Current version: $CURRENT_TAG"
echo "Latest version: $LATEST_TAG"
```

### Step 3: View Upstream Changes
```bash
cd ragflow
git log $CURRENT_TAG..$LATEST_TAG --oneline
git diff $CURRENT_TAG..$LATEST_TAG --stat
```

### Step 4: Create Merge Branch
```bash
cd ragflow
git checkout -b merge/upstream-$LATEST_TAG
```

### Step 5: Merge Upstream
```bash
cd ragflow
git merge upstream/main
# Or merge specific tag
# git merge $LATEST_TAG
```

### Step 6: Resolve Conflicts
High-risk files (prioritize handling):
- `ragflow/docker/docker-compose.yml` - Docker configuration
- `ragflow/api/db/models/` - Data models
- `ragflow/rag/app/` - RAG application logic
- `ragflow/agent/component/` - Agent components
- `ragflow/conf/` - Configuration files

**Conflict Resolution Principles:**
1. Preserve your custom modifications (e.g., environment variables, ports)
2. Adopt upstream's new features
3. Record all decisions in CHANGELOG.md

### Step 7: Run Tests
```bash
# Return to agents_memory root directory
cd /Users/xiaozhou/Desktop/repos/agents_memory
bash scripts/test-upstream-merge.sh
```

### Step 8: Generate Changelog
```bash
cd /Users/xiaozhou/Desktop/repos/agents_memory
bash scripts/generate-merge-changelog.sh $CURRENT_TAG $LATEST_TAG
```

### Step 9: Merge to Main Branch
```bash
cd ragflow
# Ensure tests pass
git checkout main
git merge merge/upstream-$LATEST_TAG
git push origin main
```

## Slash Commands

### `/sync-upstream`

**Purpose:** Automatically sync upstream latest code

**Workflow:**
1. Fetch upstream
2. Compare version differences
3. Create merge branch
4. Execute merge
5. Report conflicts (if any)
6. Wait for you to resolve conflicts
7. Run tests
8. Generate changelog

**Example:**
```
User: /sync-upstream
Agent: Starting RAGFlow upstream sync...
       Current version: v0.14.0
       Latest version: v0.15.0
       Found 150+ commits, merging...
       Detected 3 file conflicts, please resolve manually
       High-risk file list:
       - docker/docker-compose.yml
       - api/db/models.py
       - conf/service_conf.yaml
```

### `/list-upstream-changes`

**Purpose:** View upstream changelog

**Example:**
```
User: /list-upstream-changes
Agent: RAGFlow v0.14.0 → v0.15.0 changes:
       🔥 New Features:
       - Support for new vector databases
       - Agent component enhancements
       🐛 Bug Fixes:
       - Fix memory leak
       - Optimize index performance
       ⚠️ Breaking Changes:
       - API endpoint changes
       - Configuration file renamed
```

### `/resolve-conflicts`

**Purpose:** Provide conflict resolution guidance

**Workflow:**
1. List all conflict files
2. Sort by priority (high-risk files first)
3. Provide resolution suggestions
4. Mark resolved conflicts

**Example:**
```
User: /resolve-conflicts
Agent: Detected conflict files:
       🔴 High priority:
       1. docker/docker-compose.yml
          Suggestion: Keep your port configuration, adopt upstream service definition
       2. api/db/models.py
          Suggestion: Adopt upstream model, re-apply custom fields
       🟡 Medium priority:
       3. conf/service_conf.yaml
          Suggestion: Merge configurations, keep custom environment variables
```

### `/test-merge`

**Purpose:** Test merged code

**Test Contents:**
1. Unit tests (pytest)
2. Integration tests (Docker Compose)
3. E2E tests (critical paths)
4. Custom extension tests

**Example:**
```
User: /test-merge
Agent: Starting to test merged code...
       ✅ Unit tests passed (245/245)
       ✅ Integration tests passed (12/12)
       ⚠️ E2E tests: 2 failures
       - test_langchain_agent_integration
       - test_supabase_sync
       Suggestion: Check custom extension compatibility
```

### `/generate-merge-changelog`

**Purpose:** Generate detailed changelog

**Output Format:** Markdown
- Change summary
- File list
- High-risk file warnings
- Custom modification notes
- Rollback steps

**Example:**
```
User: /generate-merge-changelog
Agent: Generating changelog...
       Output: docs/MERGE_LOG_2026-04-13.md
       Includes:
       - RAGFlow version changes
       - File change statistics
       - Conflict resolution records
       - Test results
       - Deployment suggestions
```

## High-Risk File List

| File Path | Risk Level | Description | Conflict Resolution Strategy |
|-----------|------------|-------------|-----------------------------|
| `ragflow/docker/docker-compose.yml` | 🔴 High | Docker configuration | Keep ports/environment variables, adopt service definitions |
| `ragflow/api/db/models.py` | 🔴 High | Data models | Adopt upstream, re-apply custom fields |
| `ragflow/rag/app/` | 🟡 Medium | RAG application logic | Merge, check custom plugin compatibility |
| `ragflow/agent/component/` | 🟡 Medium | Agent components | Merge, verify custom components |
| `ragflow/conf/` | 🟡 Medium | Configuration files | Merge, keep environment variable overrides |
| `ragflow/web/src/` | 🟢 Low | Frontend code | Usually can auto-merge |

## Rollback Strategy

If merge fails or causes serious issues:

### Option 1: Rollback to Pre-Merge
```bash
cd ragflow
git reflog
# Find commit before merge
git reset --hard <commit-hash>
```

### Option 2: Use Branch Isolation
```bash
cd ragflow
# Always merge in dedicated branch
git checkout main
# If merge fails, just delete the branch
git branch -D merge/upstream-$LATEST_TAG
```

### Option 3: Preserve Upstream Original State
```bash
cd ragflow
# Create upstream branch
git checkout upstream/main -b upstream-raw
# Re-apply custom modifications on top of upstream-raw
```

## Best Practices

### 1. Regular Sync
- **Frequency**: Weekly or bi-weekly
- **Timing**: Sync before developing new features to avoid large divergences

### 2. Test-Driven
- **Must**: Run complete tests before merge
- **Priority**: Test high-risk modules first
- **Verify**: Ensure custom extension compatibility

### 3. Documentation Sync
- **Record**: All merge decisions
- **Update**: CHANGELOG.md
- **Notify**: Team members of major changes

### 4. Branch Strategy
```
main (stable)
  ↑
merge/upstream-xxx (merge branch)
  ↑
upstream/main (upstream)
```

## FAQ

### Q: What if there are massive conflicts during merge?
A:
1. Use `/list-upstream-changes` to see scope of changes
2. Evaluate sync cost vs benefit
3. Consider postponing to next version
4. Or adopt manual cherry-pick strategy

### Q: How to handle breaking changes?
A:
1. Identify breaking changes in `/list-upstream-changes`
2. Update custom extension code
3. Run tests to verify
4. Update documentation

### Q: What if performance degrades after merge?
A:
1. Use `/test-merge` to identify issue
2. Check configuration changes
3. Compare with baseline tests
4. Rollback or optimize

### Q: How to skip a version?
A: Directly merge target version tag
```bash
git merge v0.16.0  # Skip v0.15.0
```

## Related Skills

- `agents-memory-dev` - Development workflow
- `testing-automation` - Test automation

## Related Scripts

- `scripts/sync-upstream.sh` - Sync script
- `scripts/test-upstream-merge.sh` - Test script
- `scripts/generate-merge-changelog.sh` - Changelog script

## Related Documentation

- [Upgrade Guide](../../../docs/UPGRADE_GUIDE.md)
- [High-Risk File List](../../../docs/UPGRADE_GUIDE.md#high-risk-file-list)
- [Rollback Strategy](../../../docs/UPGRADE_GUIDE.md#rollback-strategy)
