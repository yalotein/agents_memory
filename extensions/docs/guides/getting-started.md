# agents_memory Quick Start Guide

**Welcome to agents_memory!**

---

## 🎯 5-Minute Quick Start

### Prerequisites

- Docker >= 24.0.0
- Docker Compose >= v2.26.1
- Python >= 3.10
- Node.js >= 18
- Git

---

## 🚀 Step 1: Get the Project

### Option 1: Clone the Project

```bash
git clone https://github.com/frankji-groundcontrol/agents_memory.git
cd agents_memory
```

### Option 2: Use Current Directory

If you're already in the project directory:

```bash
# Verify current location
pwd
# Should be at /Users/xiaozhou/Desktop/repos/agents_memory
```

---

## 🔧 Step 2: Set Up Development Environment

### Automatic Setup (Recommended)

```bash
# Run setup script
bash scripts/setup-development.sh
```

**The script will automatically:**
- ✅ Check prerequisites
- ✅ Configure Git remote
- ✅ Install Python dependencies
- ✅ Install Node.js dependencies
- ✅ Configure environment variables
- ✅ Initialize database

### Manual Setup

If automatic setup fails, you can manually execute:

```bash
# 1. Configure Git remote (in ragflow/ directory)
cd ragflow
git remote add upstream https://github.com/infiniflow/ragflow.git
git fetch upstream
cd ..

# 2. Install Python dependencies
pip install -r extensions/custom-services/langchain_agent/requirements.txt

# 3. Install Node.js dependencies
cd extensions/custom-services/knowledge/frontend-vue
npm install
cd ../..

# 4. Create .env file
cat > ragflow/.env << 'EOF'
RAGFLOW_API_URL=http://localhost:80
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/ragflow
EOF
```

---

## 🐳 Step 3: Start Services

### Start RAGFlow Core Services

```bash
cd ragflow/docker
docker compose up -d
```

**Wait for services to start** (approximately 2-3 minutes)

Verify services:
```bash
curl http://localhost:80/api/health
```

### Start Custom Extensions (Optional)

```bash
# Start Supabase
cd extensions/integrations/supabase
docker compose up -d

# Start Knowledge Frontend (development mode)
cd extensions/custom-services/knowledge/frontend-vue
npm run dev
```

---

## ✅ Step 4: Verify Installation

### Run Tests

```bash
# Using Claude Code Skill
/run-tests

# Or manually run
pytest extensions/testing/unit/ -v
```

### Access Services

- **RAGFlow**: http://localhost:80
- **Knowledge Frontend**: http://localhost:3001
- **API Documentation**: http://localhost:80/docs

---

## 📚 Next Steps

### Learn the Project

1. **Read Documentation**
   - [Project README](../../README.md)
   - [Development Guide](../../docs/DEVELOPMENT.md)
   - [Extension Index](../README.md)

2. **Understand Architecture**
   - [ADR-001: Why Use Fork](architecture/ADR-001-ragflow-fork.md)
   - [ADR-002: Extension Modular Architecture](architecture/ADR-002-extension-structure.md)

3. **View Examples**
   - [LangChain Agent Example](../../custom-services/langchain_agent/)
   - [Knowledge Frontend Example](../../custom-services/knowledge/)

### Start Development

1. **Create Your First Extension**
   ```bash
   mkdir -p extensions/custom-services/my-extension
   cd extensions/custom-services/my-extension
   # Develop...
   ```

2. **Run Tests**
   ```bash
   /run-tests --all
   ```

3. **Check Updates**
   ```bash
   /list-upstream-changes
   ```

---

## 🆘 FAQ

### Q1: Docker service failed to start?

**A**: Check port conflicts
```bash
# Check port 80
lsof -i :80

# If occupied, modify port mapping in docker-compose.yml
```

### Q2: Python dependency installation failed?

**A**: Use virtual environment
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Q3: Node.js dependency installation failed?

**A**: Clear cache and retry
```bash
rm -rf node_modules package-lock.json
npm install
```

### Q4: How to sync RAGFlow updates?

**A**: Use sync command
```bash
/sync-upstream
```

---

## 🎯 Core Concepts

### Fork Architecture

```
RAGFlow Official      Your Fork           Local
───────────           ────────────           ─────
infiniflow/    →    frankji/      →    agents_memory/
ragflow             agents_memory        ragflow/
                                          + extensions/
```

### Modular Design

```
agents_memory/
├── ragflow/          # RAGFlow core
└── extensions/       # Custom extensions
    ├── custom-services/
    ├── integrations/
    └── testing/
```

---

## 📞 Get Help

- **Documentation**: Check [docs/](../../docs/) directory
- **Issues**: Submit [GitHub Issues](https://github.com/frankji-groundcontrol/agents_memory/issues)
- **Discussions**: Participate in [GitHub Discussions](https://github.com/frankji-groundcontrol/agents_memory/discussions)

---

## 🎉 Congratulations!

You can now:
- ✅ Develop custom extensions
- ✅ Sync RAGFlow updates
- ✅ Run tests
- ✅ Deploy services

**Enjoy using!** 🚀

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory Team
