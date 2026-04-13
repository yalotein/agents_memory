# agents_memory Claude Code Skills

**Claude Code skill set for automated development and management of the agents_memory project**

---

## 📋 Overview

This skill set provides comprehensive development support for the agents_memory project, including:
- RAGFlow Fork update management
- Development workflow automation
- Test automation
- Documentation management

---

## 🎯 Core Skills

### Main Skill

**File**: `SKILL.md`

**Features**: Core skills for the agents_memory project
- Project overview
- Core functionality description
- Development standards

**Usage**:
```bash
# Automatically activated in Claude Code
# When you're working in the agents_memory project
```

### Sub-skills

#### 1. RAGFlow Update Management

**File**: `skills/ragflow-updater/SKILL.md`

**Features**: Manage synchronization between RAGFlow Fork and upstream
- `/sync-upstream` - Sync upstream updates
- `/list-upstream-changes` - View upstream changes
- `/resolve-conflicts` - Conflict resolution guidance
- `/test-merge` - Test merge
- `/generate-merge-changelog` - Generate changelog

**Usage**:
```bash
# View upstream updates
/list-upstream-changes

# Sync updates
/sync-upstream
```

#### 2. Development Workflow

**File**: `skills/agents-memory-dev/SKILL.md`

**Features**: agents_memory development workflow
- `/dev-setup` - Development environment setup
- `/run-tests` - Run tests
- `/build-extension` - Build extension

**Usage**:
```bash
# Setup development environment
/dev-setup

# Run tests
/run-tests
```

#### 3. Test Automation

**File**: `skills/testing-automation/SKILL.md`

**Features**: Test automation workflow
- Automatically run unit tests
- Automatically run integration tests
- Automatically run E2E tests
- Generate test reports

**Usage**:
```bash
# Run all tests
/run-tests --all

# Run specific tests
/run-tests --unit
```

---

## 🤖 Agent Definitions

### RAGFlow Sync Specialist

**File**: `agents/ragflow-sync-specialist.md`

**Features**: Agent specialized in handling RAGFlow upstream synchronization

**Responsibilities**:
- Detect upstream updates
- Execute sync operations
- Handle merge conflicts
- Verify sync results

### Test Automation Engineer

**File**: `agents/test-automation-engineer.md`

**Features**: Test automation engineer Agent

**Responsibilities**:
- Write test cases
- Run test suites
- Generate test reports
- Analyze test results

---

## 📝 Slash Commands

### /sync-ragflow

**File**: `commands/sync-ragflow.md`

**Features**: Quick command to sync RAGFlow upstream

**Usage**:
```bash
/sync-ragflow
```

**Equivalent to**:
```bash
/sync-upstream
```

### /run-tests

**File**: `commands/run-tests.md`

**Features**: Quick command to run test suite

**Usage**:
```bash
/run-tests
```

**Options**:
- `--all` - Run all tests
- `--unit` - Only run unit tests
- `--integration` - Only run integration tests
- `--e2e` - Only run E2E tests
- `--coverage` - Generate coverage report
- `--verbose` - Verbose output
- `--parallel` - Run tests in parallel

---

## 🚀 Quick Start

### 1. Activate Skills

Skills are automatically activated when:
- You're working in the agents_memory project
- You open agents_memory related files
- You run related commands

### 2. View Available Skills

```bash
# In Claude Code
/help

# View specific skill
/skill ragflow-updater
```

### 3. Use Skills

```bash
# Sync RAGFlow
/sync-upstream

# Development environment setup
/dev-setup

# Run tests
/run-tests
```

---

## 📚 Related Documentation

- [Main skill file](SKILL.md)
- [RAGFlow Update Management](skills/ragflow-updater/SKILL.md)
- [Development Workflow](skills/agents-memory-dev/SKILL.md)
- [Test Automation](skills/testing-automation/SKILL.md)

---

## 🤝 Contributing

Want to add new skills or modify existing ones?

1. Create new skill file in `skills/` directory
2. Write following the skill template
3. Update this README
4. Submit PR

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory team
