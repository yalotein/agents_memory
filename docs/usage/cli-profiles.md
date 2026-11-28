# CLI profiles and credentials

This page explains how the `am` command-line tool decides where to connect, which workspace
to use and which access key to send. Read it when you set up `am` on a new machine, write a
script or cron job around it, or need to know why `am` picked a particular key.

A few terms first:

- A *profile* is a named set of connection settings, such as "the server at this URL".
- A *workspace* is where documents and memories live. Everyone has a personal workspace
  (`personal`), and each team has one, named by the team id.
- An *access key* is the secret that `am` sends to the agents-memory API to prove who you are.
- A *session* is a short-lived sign-in, opened with a password, that `am` uses to create or
  check an access key.

## Profiles

`am` reads its profiles from `~/.config/agents_memory/config.toml`. Each profile is a
`[profiles.<name>]` table of strings:

| Key | Meaning |
|---|---|
| `mode` | `api` (talk to the server over HTTP) or `local` (run in process against the database) |
| `url` | the server address, for api mode |
| `workspace` | the default workspace for this profile |
| `identity` | in local mode, the default user for `--as` |

The config file never holds a secret.

Two profiles are built in:

- `default` is an api profile. It connects to `$AGENTS_MEMORY_ORCHESTRATOR_URL`, or to
  `http://127.0.0.1:8009` when that is unset.
- `local` runs in process over `AGENTS_MEMORY_DSN`.

Any other name is a new api profile until something saves it.

## How `am` picks the profile, workspace and key

Each setting has an order of sources. The first one that is set wins.

| Setting | Order |
|---|---|
| Profile | `--profile`, then `$AM_PROFILE`, then `default` |
| Workspace | `--workspace`, then `$AGENTS_MEMORY_WORKSPACE_ID`, then `$AM_WORKSPACE` (the older name; when both are set and differ, `am` warns and uses `$AGENTS_MEMORY_WORKSPACE_ID`), then the profile's `workspace`, then `personal` |
| Access key (api mode) | `--api-key-stdin` (the first stdin line), then `$AGENTS_MEMORY_API_KEY`, then the keyring entry named by `$AGENTS_MEMORY_KEY_ALIAS` (the ring file is `$AGENTS_MEMORY_KEYRING`), then the profile key, then the profile session |

To save a default workspace for the current profile, run `am workspaces use <id>`. It checks
the id against `workspaces list` before it saves it.

## Saved credentials

Keys and sessions are saved in `~/.config/agents_memory/credentials.json`, keyed by profile.
The file has mode 0600, so only you can read it. Set `$AGENTS_MEMORY_CREDENTIALS` to use a
different path.

If you still have a credentials file from 0.1 (one single login), `am` reads it as the
`default` profile's key. Its saved `orchestrator_url` is ignored, so set
`$AGENTS_MEMORY_ORCHESTRATOR_URL` or sign in again. `$AGENTS_MEMORY_DEMO_KEY` is no longer read.

## Sign in and sign out

```bash
am auth login --email you@example.com --profile default
```

`am auth login [--email <email>] [--profile <name>]` asks for your password. When stdin is not
a terminal, it reads the password from the first stdin line instead. It then opens an 8-hour
session through `POST /am/v1/auth/session`.

Next it looks for an access key. If the profile already has a saved key and
`GET /am/v1/me` still answers for the same account, it reuses that key. Otherwise it creates a
new one with the label `am-cli`. You should see:

```text
Signed in as <email>. Access key <key_id> saved to profile <name>.
```

The key itself is never printed. An expired session is not refreshed; sign in again.

`am auth logout` revokes the saved key and the session, then deletes the profile's
credentials. Add `--keep-key` to keep the key.

## Create a key for a script

`am keys create` prints the plaintext key once, and only to a terminal. In a script, add
`--json` and read the `api_key` field:

```bash
am --profile local --as <name> keys create --json
```

Without `--json`, a run that is not on a terminal exits 3 (`VALIDATION_ERROR`) before it sends
any request.

Over an api profile, `am keys create` and `am keys rotate <key-id>` need the session that
`am auth login` saved, and they ask for the password every time (the first stdin line when
stdin is not a terminal). A key alone cannot create keys. `--expires-days N` makes the key
stop working after N days.

A keyring file (`$AGENTS_MEMORY_KEYRING`) must be readable by its owner only
(`chmod 600`); a file that group or others can read is refused with `VALIDATION_ERROR`.

## Destructive commands ask first

These commands print a one-line impact before they send any request:

- `keys revoke`, `auth logout`
- `teams delete`, `teams leave`, `teams transfer`, `teams members remove`
- `teams retention run` (not with `--dry-run`)
- `memory forget`, `provenance redact`, `annotations delete`, `prompts delete`
- `admin users disable`

On a terminal they then ask `Continue? [y/N]`, and the default is No. Without a terminal, or
with `--json`, they need `--yes`; otherwise they exit 3 with `CONFIRMATION_REQUIRED`. Scripts
and cron jobs should always pass `--yes`.

## Output language

Human output is English or Chinese. That covers impact lines, prompts, table headers, empty
states, and the `error:` and `hint:` lines. `am` picks the language from `--lang en|zh`, then
`$AM_LANG`, then `$LANG`. Any value that starts with `zh` means Chinese; anything else means
English.

`am me language set zh` (or `en`) saves a language on your account (`PATCH /am/v1/me`). It does not
change CLI output; invite, reset and sign-in mail to you use it first, and the Workbench opens in
it in a browser that has no choice of its own.

`--json` output is never translated. It prints the result as is, and errors as one envelope
with both `message` and `message_zh`.

## Old command spellings

The 0.1 spellings were removed in 0.3.0 and now fail with a usage error (exit 2). The table
of old and new names is in
[upgrading to 0.3.0](upgrading-to-0.3.md#removed-aliases).
