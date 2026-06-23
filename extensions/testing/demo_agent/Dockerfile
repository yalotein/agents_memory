# Demo Agent Dockerfile
# 用于真实多智能体测试的轻量级 Agent

FROM python:3.11-slim

WORKDIR /app

# 安装依赖
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# NOTE: the docker-compose build context is the repo root (.), so COPY sources
# must be paths relative to the repo root, not relative to this Dockerfile.
COPY extensions/testing/demo_agent/requirements.demo.txt .

RUN pip install --no-cache-dir -r requirements.demo.txt

# 复制 Agent 代码 (main.py lands at /app/main.py for `uvicorn main:app`)
COPY extensions/testing/demo_agent/ .

# 创建日志目录
RUN mkdir -p /app/logs

# 暴露端口
EXPOSE 8000

# 健康检查
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# 启动 Agent
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
