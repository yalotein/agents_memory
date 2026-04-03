# RAGFlow 超时配置修改说明

## 已完成的修改

### 1. 修改代码默认超时值

**文件**: `rag/llm/chat_model.py`

**修改位置**:
- 第73-75行 (Base 类)：从 600秒 改为 1800秒
- 第1407-1408行 (LiteLLM 类)：从 600秒 改为 1800秒

**修改内容**:
```python
# 修改前
timeout = int(os.environ.get("LM_TIMEOUT_SECONDS", 600))

# 修改后
timeout = int(os.environ.get("LM_TIMEOUT_SECONDS", 1800))  # 30分钟
```

## 如何生效

### 方式1: 重启 RAGFlow（推荐）

```bash
# 1. 停止当前服务
pkill -f "ragflow_server"
pkill -f "task_executor"

# 2. 重新启动
cd /home/xiaozhou/Projects/ragflow
source .venv/bin/activate
export PYTHONPATH=$(pwd)

# 启动 task executor
python rag/svr/task_executor.py 0 &

# 启动 ragflow server  
python api/ragflow_server.py &
```

### 方式2: 使用启动脚本

```bash
cd /home/xiaozhou/Projects/ragflow
./start_ragflow_extended_timeout.sh
```

### 方式3: 使用环境变量（可选，覆盖代码默认值）

```bash
# 设置更长的超时（比如60分钟）
export LM_TIMEOUT_SECONDS=3600
# 然后启动 RAGFlow
```

## 超时时间说明

| 配置 | 原值 | 新值 | 说明 |
|------|------|------|------|
| LM_TIMEOUT_SECONDS | 600秒 | 1800秒 | LLM/Embedding API 请求超时 |
| LLM_MAX_RETRIES | 5次 | 5次 | 最大重试次数（可选修改） |
| LLM_BASE_DELAY | 2.0秒 | 2.0秒 | 重试延迟（可选修改） |

## 验证修改

重启后，可以检查日志确认新的超时配置：

```bash
# 查看进程
ps aux | grep -E "ragflow_server|task_executor"

# 测试文档处理
python test/debug_test.py
```

## 注意事项

1. **修改生效**：必须重启 RAGFlow 服务才能生效
2. **环境变量优先**：如果设置了 `LM_TIMEOUT_SECONDS` 环境变量，会覆盖代码默认值
3. **推荐配置**：
   - 本地模型：300-600秒足够
   - 远程 API（不稳定）：1800-3600秒
   - 稳定 API：600秒即可

## 长期建议

虽然增加了超时时间，但**强烈建议使用本地 Embedding 模型**：

```bash
# 安装 Ollama
curl -fsSL https://ollama.com/install.sh | sh
ollama pull nomic-embed-text

# 修改 conf/service_conf.yaml
embedding_model:
  base_url: 'http://localhost:11434'
  name: 'nomic-embed-text'
```

**优势**：
- ✅ 响应快（<1秒）
- ✅ 不需要担心超时
- ✅ 不依赖外部服务
- ✅ 免费无限使用

---

**修改完成时间**: 2025-12-08 18:35  
**修改状态**: ✅ 完成，等待重启生效





