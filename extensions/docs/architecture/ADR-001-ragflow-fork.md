# ADR-001: Using Fork Instead of Submodule

**Status**: Accepted
**Date**: 2026-04-13
**Decision Maker**: agents_memory Team

---

## 📋 Context

The agents_memory project is based on secondary development of RAGFlow, requiring:
1. Keeping synchronized with RAGFlow official code
2. Adding custom extensions and services
3. Maintaining clear code organization
4. Supporting team collaborative development

### Initially Considered Approach

Initially considered using **Git Submodule** to manage RAGFlow:
```bash
agents_memory/
├── ragflow/          # Git submodule (pointing to official repo)
├── extensions/       # Custom extensions
└── ...
```

**Submodule Advantages:**
- ✅ Clear code separation
- ✅ Can lock to specific version
- ✅ Simple update mechanism (`git submodule update`)

**Submodule Disadvantages:**
- ❌ Not flexible enough: cannot commit changes within submodule
- ❌ Difficult team collaboration: every developer needs to configure submodule
- ❌ Cannot directly contribute back to official repository
- ❌ Complex CI/CD configuration

---

## 🎯 Decision

**Use GitHub Fork to manage RAGFlow, not Git Submodule**

### Architecture Design

```
agents_memory project structure:
├── ragflow/                    # Forked RAGFlow (complete repo)
│   ├── .git/                   # Fork's git history
│   ├── api/                    # RAGFlow API
│   ├── rag/                    # RAGFlow core
│   └── ...
│
├── extensions/                 # Custom extensions (independent from ragflow)
│   ├── custom-services/
│   ├── integrations/
│   └── testing/
│
└── scripts/                    # Sync scripts
    └── sync-upstream.sh
```

### Git Remote Configuration

```bash
# Remote configuration for ragflow/ directory
origin    https://github.com/frankji-groundcontrol/agents_memory.git  # Your fork
upstream  https://github.com/infiniflow/ragflow.git                  # Official repo
```

---

## 💡 Rationale

### 1. More Flexible Merge Control

**Fork Approach:**
```bash
# Can selectively merge upstream updates
git fetch upstream
git merge upstream/main          # or
git merge upstream/v0.22.0       # or
git cherry-pick <commit-hash>    # Selectively merge specific commits
```

**Submodule Approach:**
```bash
# Can only update entire submodule
git submodule update --remote
```

### 2. Easy Rollback and Version Management

**Fork Approach:**
```bash
# Complete git history
git reflog                        # View all operations
git reset --hard <commit>         # Rollback to any version
git checkout -b rollback-branch   # Create rollback branch
```

**Submodule Approach:**
```bash
# Can only switch to a specific commit in submodule
git submodule update --checkout --recursive
```

### 3. Support Direct Contribution

**Fork Approach:**
```bash
# Modify based on RAGFlow
# → Commit to your fork
# → Create Pull Request to official repo
# → Contribute your improvements
```

**Submodule Approach:**
```bash
# Cannot contribute directly
# Need to separately fork RAGFlow
# Increases complexity
```

### 4. Simplify CI/CD Configuration

**Fork Approach:**
```yaml
# .github/workflows/ci.yml
- name: Sync upstream
  run: |
    git fetch upstream
    git merge upstream/main
    # Simple and direct
```

**Submodule Approach:**
```yaml
# Requires additional configuration
- name: Checkout submodules
  uses: actions/checkout@v3
  with:
    submodules: recursive
```

### 5. Better Team Collaboration

**Fork Approach:**
- Team members can fork the same repository
- Each member has their own origin
- Unified upstream configuration
- Clear contribution workflow

**Submodule Approach:**
- Each .gitmodules configuration may be different
- Sync status difficult to track
- Prone to version inconsistencies

---

## ⚖️ Trade-offs

### Challenges of Fork Approach

1. **Need to Handle Merge Conflicts Manually**
   - **Mitigation**: Create high-risk file list, provide conflict resolution guides
   - **Tool Support**: Claude Code Skill (`/resolve-conflicts`)

2. **Need to Regularly Sync Upstream**
   - **Mitigation**: Automated scripts (`sync-upstream.sh`)
   - **Reminder Mechanism**: Periodically check upstream updates

3. **Git History May Grow**
   - **Impact**: Repository size increases
   - **Mitigation**: Regularly clean unnecessary branches

### Comparison with Submodule

| Aspect | Fork | Submodule |
|--------|------|-----------|
| **Flexibility** | ✅ High | ❌ Low |
| **Merge Control** | ✅ Full control | ❌ Can only bulk update |
| **Contribution Workflow** | ✅ Direct PR | ❌ Need additional fork |
| **Team Collaboration** | ✅ Simple | ❌ Complex |
| **CI/CD** | ✅ Simple | ❌ Requires additional config |
| **Conflict Handling** | ⚠️ Manual | ✅ Auto isolation |
| **Learning Curve** | ⚠️ Need to understand Git | ✅ Simple |

**Conclusion**: Fork approach advantages far outweigh disadvantages

---

## 🎯 Impact

### Code Organization

- ✅ `ragflow/` is a complete Git repository
- ✅ `extensions/` completely independent from ragflow
- ✅ Clear separation of responsibilities

### Development Workflow

**Standard Development Workflow:**
```bash
# 1. Sync upstream
/sync-upstream

# 2. Create feature branch
git checkout -b feature/my-extension

# 3. Develop (in extensions/)
# 4. Test
/run-tests

# 5. Commit
git add .
git commit -m "feat: add my extension"
git push origin feature/my-extension
```

**Upstream Update Workflow:**
```bash
# 1. Check updates
/list-upstream-changes

# 2. Sync updates
/sync-upstream

# 3. Resolve conflicts (if any)
/resolve-conflicts

# 4. Test
/test-merge

# 5. Merge to main branch
git checkout main
git merge merge/upstream-v0.22.0
git push origin main
```

### Documentation Requirements

All RAGFlow modifications must be recorded in:
- CHANGELOG.md
- Upgrade documentation
- Conflict resolution records

---

## 📚 Related Documentation

- [Upstream Sync Workflow](../guides/upstream-workflow.md)
- [Upgrade Guide](../../docs/UPGRADE_GUIDE.md)
- [RAGFlow Update Management Skill](../claude-code-skills/skills/ragflow-updater/SKILL.md)

---

## 🔄 Follow-up Actions

### Completed

- [x] Configure Fork architecture
- [x] Add upstream remote
- [x] Create sync scripts
- [x] Create Claude Code Skills
- [x] Write conflict resolution guide

### Ongoing

- [ ] Regularly sync upstream updates (monthly)
- [ ] Maintain high-risk file list
- [ ] Optimize sync process
- [ ] Collect user feedback

---

**Decision Date**: 2026-04-13
**Reviewer**: agents_memory Team
**Status**: ✅ Accepted and Implemented
