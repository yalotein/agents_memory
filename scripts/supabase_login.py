#!/usr/bin/env python3
"""
Supabase 用户登录工具（经后端 /login 代理）

登录现在**优先经过编排后端**（auth seam）：

    POST {AGENT_URL}/login  {email, password}
      -> {access_token, refresh_token, ...}

后端持有 anon key 并代理 Supabase GoTrue，客户端只与后端对话。后端不可达时
（连接失败 / 5xx），自动回退到直连 GoTrue 的旧路径，保持可用。

成功后：
  * access_token 写入 ~/.supabase_jwt
  * refresh_token 写入 ~/.supabase_refresh（若返回）
  * 打印 export 提示

用法:
    # 先启动后端：python -m extensions.custom_services.langchain_agent  (:8009)
    python scripts/supabase_login.py
    输入 email 和 password，获取 access_token（短期，约 1 小时过期）
"""

import os
import sys

import requests

# 编排后端地址（非密钥，可用默认本地地址）。登录、刷新都经此 seam。
AGENT_URL = os.environ.get("AGENT_URL", "http://127.0.0.1:8009").rstrip("/")

# 令牌落盘位置。chat_with_agent.py / setup_provisioning.py 会自动读取 ~/.supabase_jwt。
JWT_FILE = os.path.expanduser("~/.supabase_jwt")
REFRESH_FILE = os.path.expanduser("~/.supabase_refresh")


def _require_env(name: str) -> str:
    """Read a required secret from the environment, failing loudly if unset.

    仅在需要直连 GoTrue 回退路径时才调用，因此后端可达时无需设置这些变量。
    """
    value = os.environ.get(name)
    if not value:
        raise SystemExit(
            f"错误: 必需的环境变量 {name} 未设置。"
            f"\n请先导出该值后再运行，例如: export {name}=...（请勿提交真实密钥）"
        )
    return value


def login_via_backend(email, password):
    """优先路径：经后端 /login 代理登录。

    返回完整的 token 响应字典（含 access_token / refresh_token）。
    后端不可达（连接错误 / 502 / 503 / 504）时抛出 ConnectionError，调用方据此回退。
    凭据错误等业务失败（如 401）则照常抛 Exception，不回退。
    """
    url = f"{AGENT_URL}/login"
    try:
        response = requests.post(
            url,
            json={"email": email, "password": password},
            timeout=30,
        )
    except requests.RequestException as exc:
        raise ConnectionError(f"后端 {AGENT_URL} 不可达: {exc}") from exc

    if response.status_code == 200:
        return response.json()

    # 后端自身不可用（网关层错误）才回退；其余（凭据错误等）直接报错。
    if response.status_code in (502, 503, 504):
        raise ConnectionError(f"后端网关错误 {response.status_code}: {response.text}")
    raise RuntimeError(f"登录失败: {response.status_code} - {response.text}")


def refresh_via_backend(refresh_token):
    """经后端 /refresh 用 refresh_token 换取新的 access_token。"""
    url = f"{AGENT_URL}/refresh"
    response = requests.post(url, json={"refresh_token": refresh_token}, timeout=30)
    if response.status_code == 200:
        return response.json()
    raise RuntimeError(f"刷新失败: {response.status_code} - {response.text}")


# ---------------------------------------------------------------------------
# 回退路径：直连 Supabase GoTrue（后端不可达时使用）。
# 配置在函数内部惰性读取，使后端可达时无需设置 SUPABASE_URL / SUPABASE_ANON_KEY。
# ---------------------------------------------------------------------------


def login_via_gotrue(email, password):
    """
    回退：直连 Supabase GoTrue 获取令牌（后端不可达时）。

    返回完整的 token 响应字典（含 access_token / refresh_token）。
    """
    supabase_url = _require_env("SUPABASE_URL").rstrip("/")
    supabase_key = _require_env("SUPABASE_ANON_KEY")

    url = f"{supabase_url}/auth/v1/token?grant_type=password"
    headers = {"apikey": supabase_key, "Content-Type": "application/json"}
    payload = {"email": email, "password": password}

    response = requests.post(url, headers=headers, json=payload, timeout=30)
    if response.status_code == 200:
        return response.json()
    raise RuntimeError(f"登录失败: {response.status_code} - {response.text}")


def sign_up(email, password):
    """
    在 Supabase 注册新用户（直连 GoTrue；后端不代理注册）。

    返回完整的 token 响应字典。
    """
    supabase_url = _require_env("SUPABASE_URL").rstrip("/")
    supabase_key = _require_env("SUPABASE_ANON_KEY")

    url = f"{supabase_url}/auth/v1/signup"
    headers = {"apikey": supabase_key, "Content-Type": "application/json"}
    payload = {"email": email, "password": password}

    response = requests.post(url, headers=headers, json=payload, timeout=30)
    if response.status_code == 200:
        return response.json()
    raise RuntimeError(f"操作失败: {response.status_code} - {response.text}")


def magic_link_login(email):
    """
    发送 Magic Link 登录链接（直连 GoTrue）。

    返回 (是否成功, 消息)。
    """
    supabase_url = _require_env("SUPABASE_URL").rstrip("/")
    supabase_key = _require_env("SUPABASE_ANON_KEY")

    url = f"{supabase_url}/auth/v1/magiclink"
    headers = {"apikey": supabase_key, "Content-Type": "application/json"}
    payload = {"email": email}

    response = requests.post(url, headers=headers, json=payload, timeout=30)
    if response.status_code == 200:
        return True, "Magic Link 已发送到你的邮箱，请点击邮件中的链接登录"
    return False, f"发送失败: {response.status_code} - {response.text}"


def _extract_tokens(data):
    """从 token 响应中取出 access_token / refresh_token（兼容嵌套结构）。"""
    if not isinstance(data, dict):
        return None, None
    access = data.get("access_token")
    if not access:
        access = data.get("user", {}).get("access_token") if isinstance(
            data.get("user"), dict
        ) else None
    if not access:
        access = data.get("authentication", {}).get("access_token") if isinstance(
            data.get("authentication"), dict
        ) else None
    refresh = data.get("refresh_token")
    return access, refresh


def _save_tokens(access, refresh):
    """落盘 access/refresh 令牌并打印 export 提示。"""
    with open(JWT_FILE, "w") as f:
        f.write(access)
    print(f"\n✓ access_token 已自动保存到 {JWT_FILE}")
    print('导出命令: export SUPABASE_USER_JWT="$(cat ~/.supabase_jwt)"')

    if refresh:
        with open(REFRESH_FILE, "w") as f:
            f.write(refresh)
        print(f"✓ refresh_token 已自动保存到 {REFRESH_FILE}")


def _login_prefer_backend(email, password):
    """优先后端 /login，不可达则回退直连 GoTrue。返回 token 响应字典。"""
    try:
        print(f"\n登录中（经后端 {AGENT_URL}/login）...")
        return login_via_backend(email, password)
    except ConnectionError as exc:
        print(f"⚠ 后端不可达，回退到直连 GoTrue: {exc}")
        print("登录中（直连 Supabase GoTrue）...")
        return login_via_gotrue(email, password)


if __name__ == "__main__":
    print("=== Supabase 用户认证（经后端 /login 代理）===\n")

    email = input("Email: ").strip()

    if not email:
        print("错误: Email 不能为空")
        sys.exit(1)

    print("\n选择登录方式:")
    print("1. 密码登录 (优先经后端 /login；后端不可达时回退直连 GoTrue)")
    print("2. Magic Link 登录 (直连 GoTrue，发送登录链接到邮箱)")
    print("3. 注册新用户 (直连 GoTrue)")
    action = input("\n请输入 1/2/3: ").strip()

    try:
        if action == "3":
            password = input("Password: ").strip()
            print("\n注册中...")
            data = sign_up(email, password)
            print("✓ 注册成功！")
        elif action == "2":
            success, msg = magic_link_login(email)
            if success:
                print(f"✓ {msg}")
                print("\n请检查你的邮箱并点击链接，然后使用方式1登录")
                sys.exit(0)
            else:
                print(f"✗ {msg}")
                sys.exit(1)
        else:
            password = input("Password: ").strip()
            data = _login_prefer_backend(email, password)
            print("✓ 登录成功！")

        access, refresh = _extract_tokens(data)
        if access:
            print(f"\n你的 access_token:\n{access}")
            print("\n导出命令:")
            print(f'export SUPABASE_USER_JWT="{access}"')
            _save_tokens(access, refresh)
        else:
            print("\n⚠ 未在响应中找到 access_token（可能需要先确认邮箱）。")

    except Exception as e:
        print(f"\n✗ 错误: {e}")

        # 显示详细错误信息以便调试
        if "email_not_confirmed" in str(e):
            print("\n提示: 邮箱需要确认")
            print("解决方案:")
            print("1. 在 Supabase 控制台手动确认用户")
            print("2. 或者关闭 'Confirm email' 设置后重新注册")

        sys.exit(1)
