"""
检查 Supabase 数据
"""
import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# 加载环境变量
env_path = Path(__file__).parent / ".env"
load_dotenv(env_path)

print("=" * 70)
print("检查 Supabase 数据")
print("=" * 70)

supabase_url = os.environ.get('SUPABASE_URL')
supabase_key = os.environ.get('SUPABASE_ANON_KEY')

print(f"\nSupabase URL: {supabase_url}")
print(f"Supabase Key: {supabase_key[:20] if supabase_key else 'None'}...")

if not supabase_url or not supabase_key:
    print("\n❌ 环境变量未设置！")
    print(f"   .env 文件路径: {env_path}")
    print(f"   .env 文件存在: {env_path.exists()}")
    if env_path.exists():
        with open(env_path) as f:
            print(f"\n   .env 文件内容（前5行）:")
            for i, line in enumerate(f.readlines()[:5]):
                print(f"   {line.strip()}")
    sys.exit(1)

from supabase import create_client

client = create_client(supabase_url, supabase_key)

# 检查表是否存在
print("\n检查 Supabase 数据...")

# 尝试查询 chat_sessions
try:
    result = client.table('chat_sessions').select('*').order('created_at', desc=True).limit(10).execute()
    print(f"\n✅ chat_sessions: 找到 {len(result.data)} 条记录")
    if result.data:
        print("\n最近的会话:")
        for session in result.data[:5]:
            sid = session.get('id', '')[:8]
            title = session.get('title', 'N/A') or 'N/A'
            created = session.get('created_at', '')[:19]
            print(f"  - ID: {sid}..., Title: {title}, Created: {created}")
    else:
        print("  ⚠️  没有找到任何会话记录")
except Exception as e:
    print(f"\n❌ chat_sessions 查询失败: {e}")
    print("   可能表不存在，需要在 Supabase 中创建表")

# 尝试查询 chat_messages
try:
    result = client.table('chat_messages').select('session_id, role, content, created_at').order('created_at', desc=True).limit(20).execute()
    print(f"\n✅ chat_messages: 找到 {len(result.data)} 条记录")
    if result.data:
        print("\n最近的消息:")
        for msg in result.data[:10]:
            role = msg.get('role', 'unknown')
            content = msg.get('content', '')[:80].replace('\n', ' ')
            sid = msg.get('session_id', '')[:8]
            created = msg.get('created_at', '')[:19]
            print(f"  - [{role}] {content}... (Session: {sid}..., {created})")
    else:
        print("  ⚠️  没有找到任何消息记录")
except Exception as e:
    print(f"\n❌ chat_messages 查询失败: {e}")
    print("   可能表不存在，需要在 Supabase 中创建表")

# 检查表结构
print("\n" + "=" * 70)
print("提示：在 Supabase 控制台中查看数据")
print("=" * 70)
print(f"""
1. 打开 Supabase 控制台: {supabase_url.replace('/rest/v1', '')}

2. 在左侧菜单中选择:
   - Table Editor
   - 查看 chat_sessions 和 chat_messages 表

3. 或者在 SQL Editor 中执行:
```sql
-- 查看会话数量
SELECT COUNT(*) as total_sessions FROM chat_sessions;

-- 查看消息数量
SELECT COUNT(*) as total_messages FROM chat_messages;

-- 查看最近的会话（带消息数量）
SELECT
  s.id,
  s.title,
  s.created_at,
  COUNT(m.id) as message_count
FROM chat_sessions s
LEFT JOIN chat_messages m ON s.id = m.session_id
GROUP BY s.id
ORDER BY s.created_at DESC
LIMIT 10;
```
""")
