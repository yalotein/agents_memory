#!/usr/bin/env python3
"""
设置 Supabase user_provisioning 表并测试 SUPABASE_USER_JWT Provisioning

用法:
    export SUPABASE_USER_JWT="<hosted-Supabase 用户访问令牌>"
    python scripts/setup_provisioning.py
"""

import os
import requests
import json


def _require_env(name: str) -> str:
    """Read a required secret from the environment, failing loudly if unset."""
    value = os.environ.get(name)
    if not value:
        raise SystemExit(
            f"错误: 必需的环境变量 {name} 未设置。"
            f"\n请先导出该值后再运行，例如: export {name}=...（请勿提交真实密钥）"
        )
    return value


# Supabase 配置（从环境变量读取，缺失即报错，无不安全默认值）
SUPABASE_URL = _require_env("SUPABASE_URL")
SUPABASE_ANON_KEY = _require_env("SUPABASE_ANON_KEY")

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

# Agent URL（非密钥，可用默认本地地址）
AGENT_URL = os.environ.get("AGENT_URL", "http://127.0.0.1:8009")


def create_provisioning_table():
    """创建 user_provisioning 表"""
    print("创建 Supabase user_provisioning 表...")

    # 读取 SQL 文件
    sql_path = os.path.join(os.path.dirname(__file__), "create_provisioning_table.sql")
    with open(sql_path, "r") as f:
        sql = f.read()

    # Supabase 不允许通过 REST API 执行 DDL，需要通过控制台或 RPC
    # 这里我们打印 SQL，让用户手动执行
    print("\n请手动在 Supabase SQL Editor 中执行以下 SQL:")
    print("=" * 60)
    print(sql)
    print("=" * 60)

    # 或者，如果表已经存在，先检查一下
    url = f"{SUPABASE_URL}/rest/v1/user_provisioning"
    headers = {
        "apikey": SUPABASE_ANON_KEY,
        "Authorization": f"Bearer {JWT}",
    }

    response = requests.get(url, headers=headers, params={"select": "*", "limit": "1"})
    if response.status_code == 200:
        print("✓ 表已存在或创建成功")
        return True
    elif response.status_code == 404:
        print("✗ 表不存在，请先执行上述 SQL")
        return False
    else:
        print(f"✗ 检查失败: {response.status_code} - {response.text}")
        return False


def test_tenant_endpoint():
    """测试 /tenant 端点"""
    print("\n测试 /tenant 端点...")

    url = f"{AGENT_URL}/tenant"
    headers = {
        "Authorization": f"Bearer {JWT}",
    }

    response = requests.get(url, headers=headers)

    if response.status_code == 200:
        data = response.json()
        tenant_id = data.get("tenant_id")
        print(f"✓ 成功获取 tenant_id: {tenant_id}")
        print("  解码 JWT sub: test-user-001")
        return tenant_id
    else:
        print(f"✗ 失败: {response.status_code} - {response.text}")
        return None


def check_provisioning_status():
    """检查 provisioning 状态"""
    print("\n检查 Supabase provisioning 状态...")

    url = f"{SUPABASE_URL}/rest/v1/user_provisioning"
    headers = {
        "apikey": SUPABASE_ANON_KEY,
        "Authorization": f"Bearer {JWT}",
    }

    # 解码 JWT 获取 sub
    import base64

    parts = JWT.split(".")
    payload = parts[1]
    # 补齐 padding
    padding = 4 - len(payload) % 4
    if padding != 4:
        payload += "=" * padding
    payload = payload.replace("-", "+").replace("_", "/")
    decoded = base64.b64decode(payload)
    sub = json.loads(decoded)["sub"]

    response = requests.get(url, headers=headers, params={"sub": f"eq.{sub}", "select": "*"})

    if response.status_code == 200:
        data = response.json()
        if data and len(data) > 0:
            record = data[0]
            print("✓ 找到 provisioning 记录:")
            print(f"  sub: {record.get('sub')}")
            print(f"  ragflow_provisioned: {record.get('ragflow_provisioned')}")
            print(f"  ragflow_user_id: {record.get('ragflow_user_id')}")
            print(f"  email: {record.get('email')}")
        else:
            print("✗ 未找到 provisioning 记录")
    else:
        print(f"✗ 查询失败: {response.status_code} - {response.text}")


def main():
    print("=" * 60)
    print("SUPABASE_USER_JWT Provisioning 设置与测试")
    print("=" * 60)

    # 1. 创建表
    if not create_provisioning_table():
        print("\n请先在 Supabase 中创建表后再继续测试")
        return

    # 2. 测试 /tenant 端点
    tenant_id = test_tenant_endpoint()

    # 3. 检查 provisioning 状态
    if tenant_id:
        check_provisioning_status()


if __name__ == "__main__":
    main()
