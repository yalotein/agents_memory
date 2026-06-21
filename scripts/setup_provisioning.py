#!/usr/bin/env python3
"""
经后端 /tenant 验证 SUPABASE_USER_JWT 的 provisioning（身份 -> tenant 映射）

provisioning 现在由编排后端拥有：客户端带上 Bearer 令牌请求

    GET {AGENT_URL}/tenant   (Authorization: Bearer <access_token>)
      -> {sub, tenant_id, email, provisioned}

后端用 JWT_SECRET 验签（HS256），从 sub 解析 tenant，并在配置了
SUPABASE_SERVICE_ROLE_KEY 时尽力 upsert user_provisioning 行（provisioned 反映是否成功）。
客户端不再自行解码 JWT，也不直连 Supabase 做映射。

user_provisioning 表的 DDL 仍需先在 Supabase 中执行一次（见 create_provisioning_table.sql）。

用法:
    # 先登录拿令牌：python scripts/supabase_login.py
    # 启动后端：python -m extensions.custom_services.langchain_agent  (:8009)
    python scripts/setup_provisioning.py
"""

import os

import requests


# 用户访问令牌（短期、随登录签发，故不存放在 secrets.env）。运行时按序解析：
#   1) 环境变量 SUPABASE_USER_JWT
#   2) 旧变量名 JWT（向后兼容）
#   3) ~/.supabase_jwt 文件（由 scripts/supabase_login.py 写入）
def _resolve_user_jwt() -> str:
    token = os.environ.get("SUPABASE_USER_JWT") or os.environ.get("JWT")
    if not token:
        jwt_file = os.path.expanduser("~/.supabase_jwt")
        if os.path.exists(jwt_file):
            with open(jwt_file) as fh:
                token = fh.read().strip()
    return token or ""


JWT = _resolve_user_jwt()
if not JWT:
    raise SystemExit(
        "错误: 未找到 Supabase 用户访问令牌。"
        "\n请先运行 `python scripts/supabase_login.py` 生成 ~/.supabase_jwt，"
        "\n或导出 SUPABASE_USER_JWT=...（短期令牌，请勿提交）"
    )

# 编排后端地址（非密钥，可用默认本地地址）。
AGENT_URL = os.environ.get("AGENT_URL", "http://127.0.0.1:8009").rstrip("/")


def print_provisioning_ddl():
    """打印 user_provisioning 表的 DDL，供首次手动在 Supabase SQL Editor 执行。

    Supabase 不允许通过 REST API 执行 DDL；后端的尽力 upsert 依赖该表已存在。
    """
    sql_path = os.path.join(os.path.dirname(__file__), "create_provisioning_table.sql")
    if not os.path.exists(sql_path):
        print(f"（未找到 {sql_path}，跳过 DDL 打印）")
        return
    with open(sql_path, "r") as f:
        sql = f.read()
    print("\n首次使用前，请在 Supabase SQL Editor 中执行以下 SQL（若表尚不存在）:")
    print("=" * 60)
    print(sql)
    print("=" * 60)


def fetch_tenant():
    """经后端 /tenant 解析当前令牌的 tenant 映射。

    返回 {sub, tenant_id, email, provisioned} 或 None（失败时已打印原因）。
    """
    print("\n请求后端 /tenant（携带 Bearer 令牌）...")

    url = f"{AGENT_URL}/tenant"
    headers = {"Authorization": f"Bearer {JWT}"}

    try:
        response = requests.get(url, headers=headers, timeout=30)
    except requests.RequestException as exc:
        print(f"✗ 后端 {AGENT_URL} 不可达: {exc}")
        print("  请先启动后端: python -m extensions.custom_services.langchain_agent")
        return None

    if response.status_code == 200:
        data = response.json()
        print("✓ 成功解析 tenant 映射:")
        print(f"  sub:         {data.get('sub')}")
        print(f"  tenant_id:   {data.get('tenant_id')}")
        print(f"  email:       {data.get('email')}")
        print(f"  provisioned: {data.get('provisioned')}")
        if data.get("provisioned"):
            print("  （后端已尽力 upsert user_provisioning 行）")
        else:
            print(
                "  （未 upsert：后端缺少 SUPABASE_SERVICE_ROLE_KEY 配置，或表不存在/写入失败；"
                "tenant 映射仍可用，tenant_id == sub）"
            )
        return data

    if response.status_code == 401:
        print("✗ 未授权 (401): 令牌缺失或无效/过期。请重新登录: python scripts/supabase_login.py")
        return None

    print(f"✗ 失败: {response.status_code} - {response.text}")
    return None


def main():
    print("=" * 60)
    print("SUPABASE_USER_JWT Provisioning 设置与测试（经后端 /tenant）")
    print("=" * 60)

    # 1. 提示一次性的表 DDL（后端尽力 upsert 依赖该表）。
    print_provisioning_ddl()

    # 2. 经后端 /tenant 验证令牌并解析 tenant 映射 + provisioning 状态。
    fetch_tenant()


if __name__ == "__main__":
    main()
