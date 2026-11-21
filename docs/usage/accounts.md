# Accounts: first account, invites, resets and disabling

Since 0.1.3 identity is native: accounts live in `agents_memory.accounts` (migration
[0014](../../extensions/memory/migrations/0014_native_accounts.sql)), passwords are stored as
scrypt hashes, and sign-in returns an 8-hour `ams_` session token checked in Postgres on every
request. There is no public sign-up: an operator creates accounts with the CLI, and team owners
add people by email (owner decisions 7 and 21). Code:
[`extensions/memory/accounts.py`](../../extensions/memory/accounts.py),
[`extensions/memory/cli/admin_users.py`](../../extensions/memory/cli/admin_users.py).

`am admin users` is an operator command. It runs only against the host database
(`AGENTS_MEMORY_DSN`), never over HTTP. Load it the usual way (`source scripts/secrets.sh`).

## Provision the database

Run once per environment, before `python -m extensions.memory.migrate`. It works on any
Postgres 13 or newer (plain, Pigsty, or a managed provider's Postgres used as plain Postgres) and creates
the `agents_memory` database, the `am_migrate` (DDL) and `am_app` (runtime DML) roles and the
`agents_memory` schema. Code: [`extensions/memory/provision.py`](../../extensions/memory/provision.py).

```bash
# Owner DSN: a role with CREATEDB and CREATEROLE (superuser, dbuser_dba, a managed provider's postgres).
AM_PG_OWNER_DSN=<owner dsn> AM_APP_PASSWORD=<app password> AM_MIGRATE_PASSWORD=<migrate password> \
  python scripts/provision_postgres.py [--database agents_memory] [--reset-passwords]
# {"database": "agents_memory", "created": {"database": true, "app_role": true,
#  "migrate_role": true, "schema": true}, "warnings": []}
```

- Re-running is safe: every `created` value is `false` and nothing changes.
- An existing role keeps its password unless you pass `--reset-passwords` (use it to rotate).
- Passwords are sent only as SCRAM-SHA-256 verifiers, so server statement logs never hold them.
- A database the script creates is closed to `PUBLIC`; an existing shared database is not.
- `warnings` lists `public schema CREATE not revoked (not owner)` when the owner role does not
  own the `public` schema. On Postgres 15+ `PUBLIC` has no `CREATE` there anyway; on 13 and 14
  ask the schema owner to run `REVOKE CREATE ON SCHEMA public FROM PUBLIC`.
- Docker: `docker-compose.platform.yml` runs the same module as the one-shot `provision`
  service before `migrate`.

## First account

```bash
read -rs AM_PW; printf '%s\n' "$AM_PW" | am admin users create --email owner@example.test --password-stdin
# Created account <uuid> (owner@example.test, active).
```

Passwords are read only from the first stdin line (or a no-echo prompt when stdin is a
terminal), never from a flag. A password is 12 to 256 characters.

Sign in with `POST /login {email, password}`. The answer keeps the 0.1.x session shape
(`access_token`, `refresh_token` = `null`, `token_type`, `expires_in`, `user`), so the
Workbench and `am auth login` work unchanged. Wrong password, unknown email and a pending account
all get the same 401 `invalid email or password`; a disabled account gets 403; 10 failed
logins for one email within 15 minutes get 429 with `Retry-After`, even with the right password.

## Invites and resets (one-time links)

Without `--password-stdin`, `create` makes a `pending` account and prints a set-password link
once:

```bash
am admin users create --email invitee@example.test
# Set-password link (valid 7 days, shown once): <public-url>/workbench#/password?token=<token>
```

The person opens the link and sets a password (`POST /auth/password {token, password}` → 204);
the account becomes `active`. A used, expired or unknown link answers 400
`invalid or expired link`. The token is stored only as a sha256 hash and travels in the URL
fragment. The link base is `AM_PUBLIC_URL` (default `http://127.0.0.1:18081`).

With no mail backend (`MAIL_BACKEND=none`, the default), the operator prints a one-time link and
passes it on:

```bash
am accounts link person@example.test --purpose magic --local    # or invite, reset
# http://127.0.0.1:18081/workbench#/auth/magic?token=<token>
```

Mail settings and rate limits: [Resend key runbook](keys/resend/README.md).

Reset a password:

```bash
am admin users reset-password --email person@example.test                 # prints a link (valid 1 hour)
printf '%s\n' "$NEW_PW" | am admin users reset-password --email person@example.test --password-stdin
```

Setting a password, by link or by stdin, revokes the account's sessions and its open invite
and reset links.

## Disabling

```bash
am admin users disable --email person@example.test --yes
# Disabled <uuid>: <n> sessions and <m> keys revoked.
```

Without `--yes` the command exits 3 and changes nothing. Disabling revokes every session,
every open link and every active `sk_am_` key of the account (`revoked_reason =
'account_disabled'`). There is no re-enable command; create a new account instead. An unknown
account prints `error: account not found` and exits 1. A disabled account cannot mint a new key either: its sessions and keys stop working at once.

## Moving pre-0014 users

Migration 0014 turns every existing `user_id` (from memberships and API keys) into a `pending`
account with no email, so team rosters and keys keep working. The old external sign-in stopped
working at 0.1.3. For each person, the operator claims their old id and gives them a link:

```bash
am admin users create --user-id <old-user-id> --email person@example.test
# Set-password link (valid 7 days, shown once): ...
```

The person sets a password through the printed link and then signs in natively under the same
`user_id`, so their personal memory and team memberships stay theirs. Only `sk_am_` access keys
and `ams_` session tokens are accepted as bearers; anything else is 401.

## Team membership

Adding a member (`POST /am/v1/teams/{team_id}/members`, `am teams members add <team-id> <email>`) needs an existing
`active` or `pending` account; an unknown or disabled id answers 404 `account not found`
(CLI: `[USER_NOT_FOUND]`, exit 6). See
[team-shared-memory.md § Membership flow (0.1.3)](../architecture/team-shared-memory.md#membership-flow-013).
