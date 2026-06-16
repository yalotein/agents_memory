#!/usr/bin/env python3
"""
设置 Supabase user_provisioning 表并测试 JWT Provisioning

用法:
    python scripts/setup_provisioning.py
"""

import os
import sys
import requests
import json

# Supabase 配置
SUPABASE_URL = "https://onmsolyfvldzgortcvup.supabase.co"
SUPABASE_ANON_KEY = "sb_publishable_ndYGJtXrYvMRvlUIhm6RrA_X_yGSXXn"

# 测试 JWT
JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ0ZXN0LXVzZXItMDAxIiwicm9sZSI6ImF1dGhlbnRpY2F0ZWQiLCJlbWFpbCI6InRlc3RAZXhhbXBsZS5jb20iLCJleHAiOjE3ODMyMzQ4ODB9.a4F1MAZnspi0R_VnkwCrFYoJEqTo7L-ZH3BPvwKD6nY"

# Agent URL
AGENT_URL = "http://127.0.0.1:8009"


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
        print(f"  解码 JWT sub: test-user-001")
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
    import json

    parts = JWT.split(".")
    payload = parts[1]
    # 补齐 padding
    padding = 4 - len(payload) % 4
    if padding != 4:
        payload += "=" * padding
    payload = payload.replace("-", "+").replace("_", "/")
    decoded = base64.b64decode(payload)
    sub = json.loads(decoded)["sub"]

    response = requests.get(
        url,
        headers=headers,
        params={"sub": f"eq.{sub}", "select": "*"}
    )

    if response.status_code == 200:
        data = response.json()
        if data and len(data) > 0:
            record = data[0]
            print(f"✓ 找到 provisioning 记录:")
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
    print("JWT Provisioning 设置与测试")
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
