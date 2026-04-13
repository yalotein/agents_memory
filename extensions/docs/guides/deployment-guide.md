# agents_memory Deployment Guide

**Production Environment Deployment Manual**

---

## 📋 Table of Contents

- [Deployment Architecture](#deployment-architecture)
- [Docker Deployment](#docker-deployment)
- [Configuration Management](#configuration-management)
- [Monitoring and Logging](#monitoring-and-logging)
- [Security Configuration](#security-configuration)

---

## 🏗️ Deployment Architecture

### Production Environment Architecture

```
┌─────────────────────────────────────────┐
│            Load Balancer               │
│            (Nginx/HAProxy)             │
└─────────────┬───────────────────────┬─────┘
                │                       │
        ┌───────▼───────┐       ┌──────▼──────┐
        │              │       │             │
    ┌───▼──┐      ┌───▼──┐  ┌───▼──┐      ┌───▼──┐
    │ Web │      │ API  │  │ Agent│  ┌──┴────┐ │     │
    └───┬─┘      └──┬───┘  └───┬──┘  │ Supa │ │     │
        │            │       │      │ base  │ │     │
    ┌───▼────────────▼───────▼───┐ │      │ │     │
    │      RAGFlow Services     │ │      │ │     │
    │                         │ └──────┘ │     │
    └─────────────────────────┘         │     │
                                        │     │
    ┌─────────────────────────────────┘     │
    │          Database Cluster           │
    │       (PostgreSQL + Vector)          │
    └─────────────────────────────────────┘
```

---

## 🐳 Docker Deployment

### Complete Deployment

#### 1. Prepare Configuration Files

```bash
cd /Users/xiaozhou/Desktop/repos/agents_memory

# Copy environment variable templates
cp ragflow/.env.example ragflow/.env
cp extensions/integrations/supabase/.env.example extensions/integrations/supabase/.env
```

#### 2. Edit Configuration

```bash
# Edit RAGFlow configuration
vim ragflow/.env

# Edit Supabase configuration
vim extensions/integrations/supabase/.env
```

**Key Configuration:**
```bash
# RAGFlow API
RAGFLOW_API_URL=https://api.yourdomain.com
RAGFLOW_API_KEY=your-api-key

# Database
DATABASE_URL=postgresql://user:pass@postgres:5432/ragflow

# Supabase
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_KEY=your-anon-key

# LangChain
LANGCHAIN_API_KEY=your-langchain-key
LANGCHAIN_TRACING_V2=true
```

#### 3. Build Images

```bash
# Build RAGFlow image
cd ragflow/docker
docker compose build

# Build custom extension images
cd extensions/custom-services/langchain_agent
docker build -t langchain-agent:latest .
```

#### 4. Start Services

```bash
# Start with production configuration
cd docker
docker compose -f docker-compose.prod.yml up -d
```

#### 5. Verify Deployment

```bash
# Check service status
docker compose ps

# Check health status
curl https://api.yourdomain.com/health
```

---

## ⚙️ Configuration Management

### Environment Variables

**Production Environment Required Variables:**

```bash
# RAGFlow
RAGFLOW_API_URL=https://api.yourdomain.com
RAGFLOW_API_KEY=your-secret-key
RAGFLOW_PORT=80

# Database
DATABASE_URL=postgresql://user:pass@postgres:5432/ragflow
POSTGRES_USER=postgres
POSTGRES_PASSWORD=strong-password
POSTGRES_DB=ragflow

# Supabase
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_KEY=your-anon-key
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key

# LangChain
LANGCHAIN_API_KEY=sk-...
LANGCHAIN_TRACING_V2=true
OPENAI_API_KEY=sk-...

# Application
ENVIRONMENT=production
LOG_LEVEL=INFO
DEBUG=false
```

### Key Management

**Using Environment Variables:**
```bash
# Export keys
export RAGFLOW_API_KEY="your-key"
export DATABASE_PASSWORD="strong-password"
```

**Using Key Management Services:**
- AWS Secrets Manager
- HashiCorp Vault
- Azure Key Vault

---

## 📊 Monitoring and Logging

### Application Monitoring

#### Prometheus + Grafana

```yaml
# docker-compose.yml
services:
  prometheus:
    image: prom/prometheus
    ports:
      - "9090:9090"
    volumes:
      - ./prometheus.yml:/etc/prometheus/prometheus.yml

  grafana:
    image: grafana/grafana
    ports:
      - "3000:3000"
    environment:
      - GF_SECURITY_ADMIN_PASSWORD=admin
```

#### Health Checks

```bash
# RAGFlow API health check
curl https://api.yourdomain.com/api/health

# Database health check
docker exec postgres pg_isready -U postgres
```

### Log Collection

#### Using ELK Stack

```yaml
services:
  elasticsearch:
    image: elasticsearch:8.0.0
    ports:
      - "9200:9200"

  logstash:
    image: logstash:8.0.0
    volumes:
      - ./logstash.conf:/usr/share/logstash/pipeline/logstash.conf

  kibana:
    image: kibana:8.0.0
    ports:
      - "5601:5601"
```

#### Application Logs

```python
import logging
from pythonjsonlogger import jsonlogger

logger = logging.getLogger(__name__)
logger.addHandler(logging.StreamHandler())
```

---

## 🔒 Security Configuration

### 1. Network Security

```yaml
# docker-compose.yml
services:
  ragflow-api:
    networks:
      - backend
    ports:
      - "127.0.0.1:80:80"  # Only listen on localhost
    environment:
      - BIND_ADDRESS=0.0.0.0
```

### 2. HTTPS Configuration

```nginx
server {
    listen 443 ssl;
    server_name api.yourdomain.com;

    ssl_certificate /etc/nginx/ssl/cert.pem;
    ssl_certificate_key /etc/ssl/keys/key.pem;

    location / {
        proxy_pass http://ragflow-api:80;
    }
}
```

### 3. Firewall

```bash
# Only open necessary ports
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 22/tcp
ufw enable
```

### 4. Security Headers

```python
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://yourdomain.com"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["api.yourdomain.com"]
)
```

---

## 🚀 Deployment Steps

### Phase 1: Prepare Deployment

```bash
# 1. Backup database
pg_dump -U postgres ragflow > backup_$(date +%Y%m%d).sql

# 2. Check code
git pull origin main

# 3. Run tests
/run-tests --all
```

### Phase 2: Deploy Application

```bash
# 1. Stop old services
cd docker
docker compose -f docker-compose.prod.yml down

# 2. Pull latest images
docker compose -f docker-compose.prod.yml pull

# 3. Start new services
docker compose -f docker-compose.prod.yml up -d

# 4. Run database migrations
docker compose exec ragflow-api alembic upgrade head

# 5. Verify deployment
curl https://api.yourdomain.com/api/health
```

### Phase 3: Monitor and Verify

```bash
# 1. Check service status
docker compose ps

# 2. View logs
docker compose logs -f

# 3. Check resource usage
docker stats

# 4. Run smoke tests
pytest extensions/testing/e2e/ --browser=chromium
```

---

## 📈 Performance Optimization

### 1. Resource Limits

```yaml
services:
  ragflow-api:
    deploy:
      resources:
        limits:
          cpus: '2'
          memory: 4G
        reservations:
          cpus: '0.5'
          memory: 1G
```

### 2. Connection Pool

```python
# SQLAlchemy connection pool
from sqlalchemy.pool import QueuePool

engine = create_engine(
    DATABASE_URL,
    poolclass=QueuePool,
    pool_size=20,
    max_overflow=40,
    pool_timeout=30
)
```

### 3. Caching

```python
import redis

# Redis cache
cache = redis.Redis(
    host='redis',
    port=6379,
    decode_responses=True
)
```

---

## 🔄 Upgrade Strategy

### Rolling Upgrade

```bash
# 1. Backup
pg_dump -U postgres ragflow > backup.sql

# 2. Pull new version
git pull origin main
docker compose pull

# 3. Restart services
docker compose up -d

# 4. Verify
curl https://api.yourdomain.com/health
```

### Blue-Green Deployment

```bash
# 1. Backup
cp .env .env.backup

# 2. Update code
git pull origin main

# 3. Start new containers
docker compose up -d --no-deps --build

# 4. Stop old containers after verification
# (automatic)
```

---

## 🎯 Monitoring and Alerts

### Alert Configuration

```yaml
# prometheus/alerts.yml
groups:
  - name: critical
    rules:
      - alert: ServiceDown
        expr: up == 0
        for: 5m
        annotations:
          summary: "Service is down"
```

### Notification Channels

- Slack integration
- Email alerts
- PagerDuty integration

---

## 📚 Related Documentation

- [Development Guide](../../DEVELOPMENT.md)
- [Upgrade Guide](../../UPGRADE_GUIDE.md)
- [ADR-002: Extension Architecture](../architecture/ADR-002-extension-structure.md)

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory Team
