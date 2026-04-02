# Operations Documentation

This section contains guides for deploying, operating, and maintaining RAGFlow Agent.

## Quick Links

| Topic | Description |
|-------|-------------|
| [Deployment Guide](#deployment) | How to deploy RAGFlow Agent |
| [Environment Setup](#environment-setup) | Required environment variables and dependencies |
| [Monitoring](#monitoring) | Health checks and logging |
| [Backup & Recovery](#backup-recovery) | Data backup and restore procedures |
| [Troubleshooting](#troubleshooting) | Common issues and solutions |

## Deployment Guide

### Prerequisites

- Python 3.10
- Docker & Docker Compose
- 8GB RAM minimum (16GB recommended)

### Quick Start

```bash
# Clone the repository
git clone <repository-url>
cd ragflow_agent

# Start services
docker compose -f docker/docker-compose-base.yml up -d

# Run backend
bash docker/launch_backend_service.sh
```

## Environment Setup

### Required Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `MYSQL_HOST` | MySQL database host | localhost |
| `ES_HOST` | Elasticsearch host | localhost |
| `MINIO_HOST` | MinIO object storage host | localhost |
| `REDIS_HOST` | Redis cache host | localhost |
| `RAGFLOW_SECRET_KEY` | JWT secret key (>=32 chars) | **Required** |

### Optional Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `HTTP_API_TEST_LEVEL` | Test level for CI (p1/p2/p3) | p2 |

## Monitoring

### Health Checks

- **API Health:** `GET http://localhost:9380/v1/system/version`
- **Sandbox Health:** `GET http://localhost:9385/healthz`

### Logs

- **Backend logs:** Standard output from `api/ragflow_server.py`
- **Task executor logs:** Standard output from `rag/svr/task_executor.py`
- **Sandbox logs:** Docker logs for `sandbox-executor-manager`

## Backup & Recovery

### Data Backup

- **Database:** MySQL dump through `mysqldump`
- **Object Storage:** MinIO data at `docker/volumes/minio_data`
- **Configuration:** `.env` files (NOT version controlled)

### Recovery Procedures

See [Troubleshooting](#troubleshooting) for disaster recovery steps.

## Troubleshooting

### Common Issues

| Issue | Symptom | Solution |
|-------|----------|----------|
| **Service won't start** | Container exits immediately | Check environment variables in `.env` |
| **Import errors** | Module not found | Ensure `PYTHONPATH=$(pwd)` is set |
| **Database connection** | Connection refused | Verify MySQL is running on port 5455 |
| **Sandbox timeout** | Code execution hangs | Check gVisor availability |

### Emergency Contacts

- **On-Call:** [Contact information]
- **Documentation:** See [docs/](../README.md)
- **Issues:** [GitHub Issues](https://github.com/rebeccaz4/ragflow_agent/issues)

---

**Owner:** @rebeccaz4
**Last Updated:** 2026-04-02
**Status:** Active
