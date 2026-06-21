#!/usr/bin/env python3
"""
Supabase 用户登录工具

用法:
    python scripts/supabase_login.py
    输入 email 和 password，获取 JWT
"""
import requests
import os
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
SUPABASE_KEY = _require_env("SUPABASE_ANON_KEY")

def login(email, password):
    """
    通过 Supabase 登录获取 JWT
    
    参数:
        email: 用户邮箱
        password: 用户密码
    
    返回:
        JWT token (字符串)
    """
    url = f"{SUPABASE_URL}/auth/v1/token?grant_type=password"
    
    headers = {
        "apikey": SUPABASE_KEY,
        "Content-Type": "application/json"
    }
    
    payload = {
        "email": email,
        "password": password
    }
    
    response = requests.post(url, headers=headers, json=payload)
    
    if response.status_code == 200:
        data = response.json()
        return data.get("access_token")
    else:
        raise Exception(f"登录失败: {response.status_code} - {response.text}")

def sign_up(email, password):
    """
    在 Supabase 注册新用户
    
    参数:
        email: 用户邮箱
        password: 用户密码
    
    返回:
        JWT token (字符串)
    """
    url = f"{SUPABASE_URL}/auth/v1/signup"
    
    headers = {
        "apikey": SUPABASE_KEY,
        "Content-Type": "application/json"
    }
    
    payload = {
        "email": email,
        "password": password
    }
    
    response = requests.post(url, headers=headers, json=payload)
    
    if response.status_code == 200:
        data = response.json()
        # 尝试从不同的位置获取 access_token
        token = data.get("access_token")
        if not token:
            token = data.get("user", {}).get("access_token")
        if not token:
            token = data.get("authentication", {}).get("access_token")
        return token
    else:
        raise Exception(f"操作失败: {response.status_code} - {response.text}")

def magic_link_login(email):
    """
    发送 Magic Link 登录链接

    参数:
        email: 用户邮箱

    返回:
        是否成功发送
    """
    url = f"{SUPABASE_URL}/auth/v1/magiclink"

    headers = {
        "apikey": SUPABASE_KEY,
        "Content-Type": "application/json"
    }

    payload = {
        "email": email
    }

    response = requests.post(url, headers=headers, json=payload)

    if response.status_code == 200:
        return True, "Magic Link 已发送到你的邮箱，请点击邮件中的链接登录"
    else:
        return False, f"发送失败: {response.status_code} - {response.text}"

if __name__ == "__main__":
    print("=== Supabase 用户认证 ===\n")

    email = input("Email: ").strip()

    if not email:
        print("错误: Email 不能为空")
        exit(1)

    print("\n选择登录方式:")
    print("1. 密码登录 (需要邮箱已确认)")
    print("2. Magic Link 登录 (发送登录链接到邮箱)")
    print("3. 注册新用户")
    action = input("\n请输入 1/2/3: ").strip()

    try:
        if action == "3":
            password = input("Password: ").strip()
            print("\n注册中...")
            jwt = sign_up(email, password)
            print(f"✓ 注册成功！")
        elif action == "2":
            success, msg = magic_link_login(email)
            if success:
                print(f"✓ {msg}")
                print("\n请检查你的邮箱并点击链接，然后使用方式1登录")
                exit(0)
            else:
                print(f"✗ {msg}")
                exit(1)
        else:
            password = input("Password: ").strip()
            print("\n登录中...")
            jwt = login(email, password)
            print(f"✓ 登录成功！")

        if jwt:
            print(f"\n你的 JWT:\n{jwt}")
            print("\n导出命令:")
            print(f'export JWT="{jwt}"')

            # 保存到文件
            jwt_file = os.path.expanduser("~/.supabase_jwt")
            with open(jwt_file, 'w') as f:
                f.write(jwt)
            print(f"\n✓ JWT 已自动保存到 {jwt_file}")
            print(f"导出命令: export JWT=\"$(cat ~/.supabase_jwt)\"")

    except Exception as e:
        print(f"\n✗ 错误: {e}")

        # 显示详细错误信息以便调试
        if "email_not_confirmed" in str(e):
            print("\n提示: 邮箱需要确认")
            print("解决方案:")
            print("1. 在 Supabase 控制台手动确认用户")
            print("2. 或者关闭 'Confirm email' 设置后重新注册")

        exit(1)
