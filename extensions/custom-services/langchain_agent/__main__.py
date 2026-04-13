"""
标题: 模块启动入口 - 启动 FastAPI（uvicorn）

Input:
 - 环境变量（见 config.py）

Output:
 - side effects: 监听 HTTP 端口

Why:
 - 统一启动方式：`python -m langchain_agent`

References:
 - Uvicorn - https://www.uvicorn.org/

Calls:
 - uvicorn.run
"""

from __future__ import annotations

import uvicorn

from .config import get_settings


def main() -> None:
    s = get_settings()
    uvicorn.run(
        "langchain_agent.api:app",
        host=s.host,
        port=s.port,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()

