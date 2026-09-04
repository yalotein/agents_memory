#!/usr/bin/env python3
"""
与 Agent 对话的交互式脚本

使用方式:
    export SUPABASE_USER_JWT="your_jwt_token"
    python scripts/chat_with_agent.py
"""

import os
import sys
import uuid

import requests

# 配置
BASE_URL = os.getenv("AGENT_URL", "http://127.0.0.1:8009").rstrip("/")
# 用户访问令牌（短期、不存放在 secrets.env）。运行时解析：
# 环境变量 SUPABASE_USER_JWT -> 旧名 JWT -> ~/.supabase_jwt 文件 -> 交互输入。
JWT = os.getenv("SUPABASE_USER_JWT") or os.getenv("JWT") or ""
if not JWT:
    _jwt_file = os.path.expanduser("~/.supabase_jwt")
    if os.path.exists(_jwt_file):
        with open(_jwt_file) as _fh:
            JWT = _fh.read().strip()

if not JWT:
    print("未找到 Supabase 用户访问令牌。请任选其一：")
    print("  python scripts/supabase_login.py   # 生成 ~/.supabase_jwt")
    print('  export SUPABASE_USER_JWT="<token>"')
    print("\n或者在此直接输入:")
    JWT = input("SUPABASE_USER_JWT: ").strip()

if not JWT:
    print("SUPABASE_USER_JWT 不能为空")
    sys.exit(1)

# 颜色
GREEN = "\033[92m"
BLUE = "\033[94m"
YELLOW = "\033[93m"
RED = "\033[91m"
RESET = "\033[0m"

# 会话 ID：本地生成并随每条消息发给后端 /agent（其 session_id 字段可选）。
# 内存/会话归属由编排后端拥有，客户端不再直连 Supabase 建会话。
session_id = str(uuid.uuid4())

print(f"{GREEN}╔══════════════════════════════════════╗{RESET}")
print(f"{GREEN}║     RAGFlow Agent 对话工具          ║{RESET}")
print(f"{GREEN}╚══════════════════════════════════════╝{RESET}")
print(f"\n会话 ID: {session_id[:12]}...")
print(f"Agent URL: {BASE_URL}")
print("\n输入 'quit' 或 'exit' 退出\n")

while True:
    try:
        user_input = input(f"{BLUE}你:{RESET} ").strip()

        if not user_input:
            continue

        if user_input.lower() in ["quit", "exit", "q"]:
            print(f"{YELLOW}再见！{RESET}")
            break

        # 发送请求
        try:
            response = requests.post(
                f"{BASE_URL}/agent",
                headers={"Authorization": f"Bearer {JWT}"},
                json={"message": user_input, "session_id": session_id},
                timeout=120,
            )

            if response.status_code == 200:
                result = response.json()

                # 当前后端：agent body 仍缺席，/agent 在鉴权 + 解析 tenant 后
                # Orchestrator slice returns {response, recalled[], thread_id, ...};
                # the old placeholder returned {status, note, echo}. Handle all shapes.
                if "answer" in result:
                    answer = result.get("answer") or "No answer"
                    print(f"{GREEN}Agent:{RESET} {answer}")
                    trace = result.get("trace", "")
                    if trace:
                        print(f"{YELLOW}[Trace]{RESET} {trace[:100]}...")
                elif "response" in result:
                    print(f"{GREEN}Agent:{RESET} {result.get('response')}")
                    recalled = result.get("recalled") or []
                    if recalled:
                        print(f"{YELLOW}[Recalled {len(recalled)}]{RESET}")
                else:
                    status = result.get("status", "ok")
                    note = result.get("note", "")
                    echo = result.get("echo", "")
                    print(f"{GREEN}Agent[{status}]:{RESET} {echo}")
                    if note:
                        print(f"{YELLOW}[Note]{RESET} {note}")
            elif response.status_code == 401:
                print(f"{RED}未授权 (401): 令牌缺失或无效/过期。{RESET}")
                print("请重新登录: python scripts/supabase_login.py")
            else:
                print(f"{RED}错误: HTTP {response.status_code}{RESET}")
                print(response.text)

        except requests.Timeout:
            print(f"{RED}请求超时{RESET}")
        except Exception as e:
            print(f"{RED}请求失败: {e}{RESET}")

    except KeyboardInterrupt:
        print(f"\n{YELLOW}再见！{RESET}")
        break
    except EOFError:
        break
