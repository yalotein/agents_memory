/*
标题: Supabase memory 表结构 + RLS policies（按用户隔离）

Input:
 - 参数: 无（在 Supabase SQL Editor 执行本文件）
 - 上下文:
   - Supabase Auth 已启用（RLS 中使用 auth.uid()）
   - 通过 PostgREST 写入时使用用户 JWT（Authorization: Bearer <access_token>）

Output:
 - 副作用:
   - 创建表: public.chat_sessions, public.chat_messages
   - 创建索引与约束
   - 开启 RLS 并创建 policies

Why:
 - 把“用户隔离”下沉到数据库层（RLS），避免 service role 绕过导致串数据。

References:
 - Supabase RLS - https://supabase.com/docs/guides/database/postgres/row-level-security
 - PostgREST auth - https://postgrest.org/en/stable/references/auth.html

Calls:
 - auth.uid(): 获取当前 JWT 对应 user_id

Example:
 - insert chat_sessions: {} -> user_id 默认 = auth.uid()
*/

create extension if not exists pgcrypto;

create table if not exists public.chat_sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid(),
  title text null,
  created_at timestamptz not null default now()
);

create index if not exists chat_sessions_user_id_created_at_idx
  on public.chat_sessions (user_id, created_at desc);

alter table public.chat_sessions enable row level security;

drop policy if exists chat_sessions_select_own on public.chat_sessions;
create policy chat_sessions_select_own
  on public.chat_sessions
  for select
  using (user_id = auth.uid());

drop policy if exists chat_sessions_insert_own on public.chat_sessions;
create policy chat_sessions_insert_own
  on public.chat_sessions
  for insert
  with check (user_id = auth.uid());

drop policy if exists chat_sessions_update_own on public.chat_sessions;
create policy chat_sessions_update_own
  on public.chat_sessions
  for update
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

drop policy if exists chat_sessions_delete_own on public.chat_sessions;
create policy chat_sessions_delete_own
  on public.chat_sessions
  for delete
  using (user_id = auth.uid());


create table if not exists public.chat_messages (
  id uuid primary key default gen_random_uuid(),
  session_id uuid not null references public.chat_sessions(id) on delete cascade,
  user_id uuid not null default auth.uid(),
  role text not null check (role in ('user','assistant','system')),
  content text not null,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists chat_messages_session_id_created_at_idx
  on public.chat_messages (session_id, created_at asc);

create index if not exists chat_messages_user_id_created_at_idx
  on public.chat_messages (user_id, created_at desc);

alter table public.chat_messages enable row level security;

drop policy if exists chat_messages_select_own on public.chat_messages;
create policy chat_messages_select_own
  on public.chat_messages
  for select
  using (user_id = auth.uid());

drop policy if exists chat_messages_insert_own on public.chat_messages;
create policy chat_messages_insert_own
  on public.chat_messages
  for insert
  with check (
    user_id = auth.uid()
    and exists (
      select 1
      from public.chat_sessions s
      where s.id = session_id
        and s.user_id = auth.uid()
    )
  );

drop policy if exists chat_messages_update_own on public.chat_messages;
create policy chat_messages_update_own
  on public.chat_messages
  for update
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

drop policy if exists chat_messages_delete_own on public.chat_messages;
create policy chat_messages_delete_own
  on public.chat_messages
  for delete
  using (user_id = auth.uid());

