#!/bin/bash
# Solution: Use local embedding model

echo "解决方案：使用本地 embedding 模型"
echo "========================================="
echo ""
echo "选项1: 使用 Ollama (推荐)"
echo "  1. 安装 Ollama: curl -fsSL https://ollama.com/install.sh | sh"
echo "  2. 下载模型: ollama pull nomic-embed-text"
echo "  3. 修改 conf/service_conf.yaml:"
echo "     embedding_model:"
echo "       base_url: 'http://localhost:11434'"
echo "       name: 'nomic-embed-text'"
echo ""
echo "选项2: 使用 Xinference"
echo "  1. 安装: pip install xinference"
echo "  2. 启动: xinference-local --host 0.0.0.0 --port 9997"
echo "  3. 部署模型: xinference launch --model-name bge-base-zh-v1.5"
echo "  4. 修改 conf/service_conf.yaml"
echo ""
echo "选项3: 更换为其他 API 提供商"
echo "  - 使用国内可用的 API 服务"
echo "  - 如：硅基流动、通义千问等"
echo ""
echo "========================================="






