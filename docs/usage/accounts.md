# Accounts: first account, invites, resets and disabling

This guide is for the operator who runs agents-memory: the person who sets up the database,
creates the first account and helps people who are locked out. Team owners who only want to
add people to a team can do that in the Workbench; see
[Members tab](workspaces-and-annotations.md#members-tab).

## How accounts work

- An **account** is one person, identified by email. Accounts live in Postgres, in
  `agents_memory.accounts`. Passwords are stored as scrypt hashes.
- There is **no public sign-up**. An operator creates accounts with the CLI, and team owners
  add people by email.
- **Signing in** gives you a *session*: an `ams_` token that lasts 8 hours and is checked in
  Postgres on every request.
- An account is `pending` until its owner sets a password, then `active`. A `disabled`
  account can no longer sign in.

The operator commands are `am admin users` (`create`, `reset-password`, `disable`) and
`am accounts link <email> --purpose magic` (or `invite`, `reset`). They run only against
the host database (`AGENTS_MEMORY_DSN`), never over HTTP. Load your settings first, the
usual way: `source scripts/secrets.sh`.

Code: [`agents_memory/memory/accounts.py`](../../agents_memory/memory/accounts.py) and
[`agents_memory/memory/cli/admin_users.py`](../../agents_memory/memory/cli/admin_users.py). The
table comes from migration
[0014](../../agents_memory/memory/migrations/0014_native_accounts.sql).

## Provision the database

Do this once per environment, before `python -m agents_memory.memory.migrate`. It works on any
Postgres 15 or newer (migration 0004 builds an index with `NULLS NOT DISTINCT`): plain Postgres,
Pigsty, or a managed provider's Postgres used as plain Postgres. It creates:

- the `agents_memory` database and the `agents_memory` schema;
- the `am_migrate` role, which changes tables (DDL);
- the `am_app` role, which the application runs as (DML).

Code: [`agents_memory/memory/provision.py`](../../agents_memory/memory/provision.py).

```bash
# Owner DSN: a role with CREATEDB and CREATEROLE (superuser, dbuser_dba, a managed provider's postgres).
AM_PG_OWNER_DSN=<owner dsn> AM_APP_PASSWORD=<app password> AM_MIGRATE_PASSWORD=<migrate password> \
  python scripts/provision_postgres.py [--database agents_memory] [--reset-passwords]
# {"database": "agents_memory", "created": {"database": true, "app_role": true,
#  "migrate_role": true, "schema": true}, "warnings": []}
```

The script prints what it created. On the first run every `created` value is `true`.

- **Re-running is safe.** Every `created` value is then `false`, and nothing changes.
- **Passwords.** An existing role keeps its password unless you pass `--reset-passwords`
  (use it to rotate). Passwords are sent only as SCRAM-SHA-256 verifiers, so server
  statement logs never contain them.
- **Access.** A database the script creates is closed to `PUBLIC`; an existing shared
  database is left as it is.
- **Warnings.** `warnings` lists `public schema CREATE not revoked (not owner)` when the
  owner role does not own the `public` schema. On Postgres 15+ `PUBLIC` cannot create
  there anyway. On 13 and 14, ask the schema owner to run
  `REVOKE CREATE ON SCHEMA public FROM PUBLIC`.
- **Docker.** `deploy/docker-compose.platform.yml` runs the same module as the one-shot
  `provision` service before `migrate`.

## First account

Create the first account with a password you type in:

```bash
read -rs AM_PW; printf '%s\n' "$AM_PW" | am admin users create --email owner@example.test --password-stdin
# Created account <uuid> (owner@example.test, active).
```

`read -rs` reads the password without showing it, and the command creates an `active`
account. Passwords are read only from the first line of stdin (or from a prompt that does
not echo, when stdin is a terminal), never from a flag. A password is 12 to 256 characters.

The new user can now sign in at `/workbench`. Behind the scenes, the Workbench and
`am auth login` call `POST /am/v1/auth/session` with `{email, password}`. The answer is
`{access_token, token_type, expires_at, user_id, email}`; there is no refresh token, so
sign in again after 8 hours. Errors:

| Situation | Answer |
| --- | --- |
| Wrong password, unknown email, or a `pending` account | 401 `INVALID_CREDENTIALS` (the same answer for all three) |
| Disabled account (only after the password matched) | 403 `ACCOUNT_DISABLED` |
| 10 failed sign-ins for one email within 15 minutes | 429 `RATE_LIMITED` with `Retry-After`, even with the right password |

## Invites and resets (one-time links)

A one-time link lets a person set a password or sign in without you knowing their password.

**Invite someone.** Without `--password-stdin`, `create` makes a `pending` account and prints
a set-password link once:

```bash
am admin users create --email invitee@example.test
# Set-password link (valid 7 days, shown once): <public-url>/workbench#/password?token=<token>
```

Send the link to the person. The printed text says 7 days, but the invite link is in fact
valid for 14 days (`INVITE_TTL_S` in
[`accounts.py`](../../agents_memory/memory/accounts.py)). The person opens the link and sets a
password, and the account becomes `active`. Behind the scenes this is
`POST /am/v1/auth/password` with `{token, password}`, which answers 204. A used, expired or
unknown link answers 400 `TOKEN_INVALID`.

The token is stored only as a sha256 hash and travels in the URL fragment (after `#`), so
it does not reach server logs. The start of the link is `AM_AUTH_LINK_BASE` when set (the
agents-debate origin, which answers the same `#/auth/*` and `#/password` routes), else
`AM_PUBLIC_URL` (default `http://127.0.0.1:18081`).

**Print a link when email is not set up.** With no mail backend (`MAIL_BACKEND=none`, the
default), print a one-time link and pass it on yourself:

```bash
am accounts link person@example.test --purpose magic    # or invite, reset
# http://127.0.0.1:18081/workbench#/auth/magic?token=<token>
```

A `magic` link signs the person in (valid 15 minutes, active accounts only), `reset` sets a
new password (1 hour), and `invite` sets the first password (14 days). When a mail backend
is configured, the same command emails the link instead and prints
`Sent the <purpose> link to <email>.` Mail settings and rate limits are in the
[Resend key runbook](keys/resend/README.md).

**Reset a password.** Either print a reset link, or set the password directly:

```bash
am admin users reset-password --email person@example.test                 # prints a link (valid 1 hour)
printf '%s\n' "$NEW_PW" | am admin users reset-password --email person@example.test --password-stdin
```

Setting a password, by link or by stdin, signs the account out everywhere and cancels its
open invite, reset and sign-in links.

## Disabling

Disable an account when someone leaves:

```bash
am admin users disable --email person@example.test --yes
# Disabled <uuid>: <n> sessions and <m> keys revoked.
```

- **Confirmation.** Without `--yes`, the command asks on a terminal; in a script it exits 3
  and changes nothing.
- **What it revokes.** Every session, every open link and every active `sk_am_` key of the
  account (`revoked_reason = 'account_disabled'`). They stop working at once, and the
  account cannot create a new key.
- **No undo.** There is no re-enable command; create a new account instead.
- **Unknown account.** The command prints `error: account not found` and exits 1.

## Moving pre-0014 users

This applies only if you are upgrading a deployment that used the old external sign-in,
which stopped working in 0.1.3. Migration 0014 turned every existing `user_id` (from team
memberships and API keys) into a `pending` account with no email, so team rosters and keys
keep working.

For each person, claim their old id with their email and send them the printed link:

```bash
am admin users create --user-id <old-user-id> --email person@example.test
# Set-password link (valid 7 days, shown once): ...
```

The person sets a password through the link and then signs in under the same `user_id`, so
their personal memory and team memberships stay theirs. Only `sk_am_` access keys and
`ams_` session tokens are accepted as bearer tokens; anything else gets 401.

## Access keys and passwords

- Creating or rotating a key (`POST /am/v1/keys`, `POST /am/v1/keys/{key_id}/rotate`) needs an
  `ams_` session and the account password in the body (`password`), on every call. A key
  cannot create keys: it gets 403 `SESSION_REQUIRED` (no `WWW-Authenticate`, so a Workbench
  signed in with a key stays signed in; the Workbench hides Create and Rotate for a key sign-in).
  `am keys create` and `am keys rotate <key-id>` use the session `am auth login` saved and ask for the
  password each time.
  A wrong password is 401 `INVALID_CREDENTIALS`; it does not end the session. Ten wrong
  passwords for one account in 15 minutes make these calls answer 429 until the window passes,
  and the wrong password that reaches the limit also revokes the session that sent it. A call
  refused because the limit was already reached (by sign-in misses, say) keeps its session.
- A key may carry an expiry: `expires_days` (1-3650) on create, `--expires-days N` on the
  CLI. After it the key stops working, and `GET /am/v1/keys?include_revoked=true` lists it as
  `expired`. Rotation keeps the expiry.
- A key keeps a shape, its first characters (`key_prefix`) and its last four (`key_last4`),
  written when it is minted or rotated, and `last_used_at`, written when the key is verified
  (at most once every five minutes for one key). `GET /am/v1/keys` returns the three. Neither
  the shape nor the stored hash can rebuild a key. A key minted before migration 0025 shows no
  shape; its last use is filled the first time it is used.
- Setting a new password through a reset link revokes every active key of the account
  (`revoked_reason` `password_reset`), as well as its sessions and open links. Redeeming an
  invite link revokes no keys.
- Sign-in allows 10 failed attempts per email and client address in 15 minutes, and 100 per
  email from any address; past that it answers 429.

## Team membership

Owners add people to a team in the Workbench ([Members tab](workspaces-and-annotations.md#members-tab)),
with `POST /am/v1/teams/{team_id}/members`, or with `am teams members add <team-id> <email>`.

- An email with no account becomes a `pending` account that joins at once (201), and the
  person is emailed an invite link (or you print one with
  `am accounts link <email> --purpose invite`).
- An account that already exists is only invited: the answer is 202 with an `invite_id`, and
  the person joins when they accept the invite (`POST /am/v1/invites/{invite_id}/accept`, or
  `am teams invites accept <invite-id>`). Nobody is put into a team without saying yes.
- An account id that is unknown or disabled, or the email of a disabled account, answers
  404 `USER_NOT_FOUND` (CLI exit 6).

The design is in
[Team shared memory: Adding people to a team](../architecture/team-shared-memory.md#adding-people-to-a-team).
