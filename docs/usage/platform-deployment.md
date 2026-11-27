# Platform deployment

This page is for the operator who installs agents-memory for a team on one Docker host.
It covers the platform itself, the RAGFlow stack it talks to, the first account, remote
access, health checks, backups and shutdown. For a quick first run, follow the
[Get started](../../README.md#get-started) steps in the README; come here when you need
the details behind a step.

A few terms used below:

- The **platform** is the agents-memory API. It owns accounts, teams, access keys and agent
  memory, and keeps them in a private Postgres database.
- The **gateway** (also called the Web gateway) is the one address people open in a browser.
  It serves the **Workbench**, the sign-in and workspace app, and RAGFlow's own pages.
- A **workspace** is where documents and memories live. Everyone has a personal workspace,
  and each team has one.
- A **tenant** is a private account inside RAGFlow. The platform creates one tenant per
  workspace, so one workspace never sees another's files.
- The **service key** (`RAGFLOW_API_KEY`) is the platform's own RAGFlow API key. It is used
  for the hidden memory datasets and never reaches a browser.

This deployment runs the platform API, the gateway with the Workbench, and private Postgres.
RAGFlow runs as its own Compose stack ([Self-hosted RAGFlow in Docker](#self-hosted-ragflow-in-docker)).
Some parts are still partial; check
[component-status.md](../architecture/component-status.md) before you promise a feature.

## Initialize and run

You need Python 3.13 and Docker Compose 2.20.0 or newer. The vendored RAGFlow compose file
uses `include:` and `depends_on.required`, which older Compose versions do not support.

From the repository root:

```bash
python scripts/platform_deploy.py init     # adds database passwords to secrets.env
python scripts/platform_deploy.py check    # checks settings; prints error: / warning: lines
python scripts/platform_deploy.py up       # builds and starts the stack, waits until healthy
python scripts/platform_deploy.py status   # lists the containers and their health
```

`up` returns successfully once every Compose health check passes, and it waits up to three
minutes for that. `status` should then show the services as running and healthy.

### What `init` does

`init` keeps whatever is already in `secrets.env` and appends only the missing
`AM_POSTGRES_PASSWORD`, `AM_APP_PASSWORD`, `AM_MIGRATE_PASSWORD` and `AM_MAINT_PASSWORD`.
The values are generated, URL-safe and never printed, and the file is mode 0600. Running
`init` again leaves existing credentials unchanged. It refuses to write when an existing value is weak
or when a secret file is a symlink.

### What `check` and `up` verify first

Both run a preflight before any Compose call. Each problem prints one line on stderr.

| Kind | Exit | Condition |
| --- | --- | --- |
| `error:` | 1 | Docker Compose is missing or older than 2.20.0. |
| `error:` | 1 | `MAIL_BACKEND` is not one of `resend\|smtp\|none`, or it is missing its `MAIL_FROM` / `RESEND_API_KEY` / `SMTP_HOST`. |
| `error:` | 1 | `AM_RAGFLOW_TOKEN_KEYS`, `AM_RAGFLOW_TENANT_SALT`, `RAGFLOW_PROVISIONER_EMAIL` or `RAGFLOW_PROVISIONER_PASSWORD` is empty. Without them no workspace can open its RAGFlow tenant. |
| `error:` | 1 | `check --native` only: `ragflow/web/dist/index.html` is missing (see [Running the gateway natively](#running-the-gateway-natively)). |
| `warning:` | - | `RAGFLOW_API_KEY` is empty. |
| `warning:` | - | `AM_PLATFORM_RAGFLOW_URL` is unset or uses `host.docker.internal` while `AM_RAGFLOW_DOCKER_NETWORK` is unset. A loopback-bound dockerized RAGFlow is unreachable that way; set `AM_RAGFLOW_DOCKER_NETWORK=docker_ragflow` and `AM_PLATFORM_RAGFLOW_URL=http://ragflow-cpu:9380`. |
| `warning:` | - | `MAIL_BACKEND=none`. |

Warnings do not stop the run. Fix errors and run the command again.

### Building the image

`platform_deploy.py up` builds the RAGFlow UI inside the image, so the build needs npm
registry access. The image's `web` stage runs `npm ci` and `npm run build` from the
tracked `ragflow/web` sources. You need no local Node.js or `ragflow/web/dist`, and a stale
local build is never shipped.

`platform_deploy.py up` uses the default npm registry. To build through an npm mirror
instead, build the image directly and pass `--build-arg NPM_REGISTRY=<mirror>` to
`docker build -f deploy/Dockerfile.platform .`.

### Running the gateway natively

A gateway run on the host, instead of in Compose, serves `ragflow/web/dist`. Without the
build it still starts and serves the Workbench and `/am/v1`; RAGFlow API routes answer `503`
`RAGFLOW_UNAVAILABLE` (`ragflow_web_not_built`), RAGFlow pages say that documents are not set
up, and `/healthz` reports `dist`. Build it with Node `^20.19 || >=22.12`:

```bash
cd ragflow/web && npm ci && npm run build
```

Then verify with `python scripts/platform_deploy.py check --native`. It needs no
`secrets.env` and runs no Compose command.

### What runs, and on which ports

The [Compose file](../../deploy/docker-compose.platform.yml) first creates the database roles and
schema, then runs the packaged SQL migrations as `am_migrate`, then starts the non-root
platform process as `am_app`. The platform image uses
[hashed runtime pins](../../deploy/requirements.platform.lock).

| Service | Default host address | Settings |
| --- | --- | --- |
| Gateway and Workbench | `http://127.0.0.1:18081` | `AM_GATEWAY_BIND`, `AM_GATEWAY_PORT` |
| Platform API | loopback port 18080 | `AM_PLATFORM_BIND`, `AM_PLATFORM_PORT` |
| Postgres | no host port | - |

Keep both ports bound to loopback unless a private, authenticated ingress is in front of
them. These defaults are for local use; remote access needs an explicitly configured
private ingress, such as [Tailscale Serve](#private-remote-browser-access-with-tailscale-serve),
and its own checks from a remote client.

### How the gateway handles requests

The gateway forwards platform requests with the caller's own credentials. For RAGFlow
requests it checks live workspace membership on every request, then calls RAGFlow with
that workspace's own tenant token. The browser never receives a RAGFlow key.

Only the routes that RAGFlow's dataset, chat and search pages need are forwarded, each
scoped to the selected workspace. Every other RAGFlow route returns 403. The route table is
`agents_memory/platform/gateway/policy.py`; the page-by-page audit is
[ragflow-workspace-route-audit.md](../architecture/ragflow-workspace-route-audit.md).

Deployments that ran the 2026-11-17 pass-through gateway (`0e8de3a`) must rotate the RAGFlow
service key; see [Rotate the RAGFlow service key](#rotate-the-ragflow-service-key).

### Browser sessions

When someone signs in to the Workbench, the gateway keeps their browser session in Postgres
(`agents_memory.gateway_sessions`, migration 0015). It reaches the database through
`AGENTS_MEMORY_DSN`, which the Compose file sets to the app role. Sessions survive a
gateway restart or a worker change.

- A session lasts 8 hours.
- An account keeps at most 5 sessions; opening a sixth ends the oldest.
- A sweeper deletes expired rows every 5 minutes.
- The table stores the cookie's sha256 and a sealed credential that only the cookie itself
  opens.

Without `AGENTS_MEMORY_DSN` the gateway still starts, but every `/workbench/session` route
and every cookie-carrying RAGFlow request answers 503 `STORE_UNAVAILABLE`.

### Accounts and mail

Identity is built in. Accounts, `ams_` session tokens and `sk_am_` access keys all live in
the `agents_memory` schema, so sign-in needs no extra service or setting.

Emailed links (invites, resets, sign-in links) need the mail settings in
[accounts.md](accounts.md). The Compose file passes them to the `platform` service only.
Every variable the Compose files read is listed in `config/secrets.env.example`: section 6 for
mail, section 2 for the platform deployment.

### Run a second, isolated deployment

The helper uses the Compose project `agents-memory-platform` by default. For a parallel or
isolated deployment on the same Docker host, choose a unique lowercase project name and
unused loopback ports before `init` and `up`, for example:

```bash
export AM_COMPOSE_PROJECT_NAME=agents-memory-qa
export AM_PLATFORM_PORT=18480
export AM_GATEWAY_PORT=18481
```

Keep the same `AM_COMPOSE_PROJECT_NAME` and port settings for `status` and `down`. A
different project name addresses a different stack and a different data volume.

### Health checks

| Endpoint | Served by | What it checks |
| --- | --- | --- |
| `GET /health` | platform | The process is alive. |
| `GET /ready` | platform | The necessary database tables, using the runtime role, and that row-level security binds that role: `503` `STORE_UNAVAILABLE` (`rls_inactive`) when RLS is off or the role has `BYPASSRLS`, unless `AM_RLS_OPTIONAL=1`. With `RAGFLOW_API_KEY` empty it answers `200` with `"mode": "memory_only"` (documents are off; the Workbench hides their screens). Otherwise it answers `503` `RAGFLOW_UNAVAILABLE` (`tenancy_not_configured`) when `AM_RAGFLOW_TOKEN_KEYS` or `AM_RAGFLOW_TENANT_SALT` is missing, and `"mode": "full"` when ready. |
| `GET /healthz` | gateway | See below. |

`/health` and `/ready` stay at the platform root, unversioned. Neither claims that RAGFlow,
the models or the parser are ready.

The gateway answers `GET /healthz` itself. It runs these checks concurrently, each within
3 seconds:

- `dist`: the RAGFlow web build is present.
- `token_keys`: `AM_RAGFLOW_TOKEN_KEYS` is set and parseable. The gateway holds no RAGFlow
  service key.
- `ragflow`: RAGFlow answers `GET /api/v1/system/ping`.
- `platform`: the platform answers `GET /ready`.

Any failure is `503` `RAGFLOW_UNAVAILABLE`, with the failing names in
`error.details.failed`. The Compose gateway health check uses `/healthz`, so a stopped
RAGFlow marks the gateway `unhealthy`. Platform `/ready` alone does not cover RAGFlow.

### Private remote browser access with Tailscale Serve

Use this only after the exact candidate has passed its technical acceptance. Tailscale
Serve publishes the gateway over HTTPS to your private tailnet (your Tailscale network);
it does not make the site public. The server and the browser device must be signed in to
the same authorized tailnet, and the tailnet ACL must allow the intended user to reach this
node. Do not use `tailscale funnel` for this deployment.

The commands assume the default gateway port, 18081. If `AM_GATEWAY_PORT` is set, use that
port consistently. First check that the gateway answers locally:

```bash
gateway_port=${AM_GATEWAY_PORT:-18081}
curl -fsS "http://127.0.0.1:$gateway_port/healthz" >/dev/null
```

The command prints nothing and exits 0 when the gateway is healthy. Then, on the server,
create the private ingress and look up its assigned URL:

```bash
gateway_port=${AM_GATEWAY_PORT:-18081}
sudo tailscale serve --bg "http://127.0.0.1:$gateway_port"
tailscale serve status
tailscale status
```

`tailscale serve status` shows the HTTPS hostname for this server. Open it from a browser
device on the same tailnet, and verify sign-in and an authenticated read before handing the
URL to the owner.

Keep Postgres and the platform API on loopback; Serve should target the gateway only. Do not
configure Serve before the candidate is accepted, since that makes the application reachable
to tailnet users.

Behind Serve (or any TLS proxy) every browser reaches the gateway from the proxy's address.
To keep one rate-limit budget per browser, list the proxy in `AM_GATEWAY_TRUSTED_PROXIES`
in `secrets.env`: `127.0.0.1` for a proxy on the same host as a native gateway, or the
proxy's address as the gateway container sees it under Compose. The gateway then takes the
right-most address the proxy appended to `X-Forwarded-For`; from any other peer the header is
ignored. Signed-in requests are limited per credential either way.

To clean up after stopping an isolated acceptance deployment, use
`sudo tailscale serve reset` only when the node has no other Serve services. On a shared
node, remove only the entry created for this application and keep unrelated Serve
configuration. Inspect `tailscale serve status` before and after cleanup. Never remove or
stop other tailnet services as part of platform cleanup.

Remote acceptance still means testing the HTTPS hostname from a separate tailnet client,
including sign-in, persistence and the supported Web flows. A local health check or Serve
status alone is not acceptance.

## Self-hosted RAGFlow in Docker

RAGFlow stores, parses and searches the documents. This walk-through starts RAGFlow in
Docker on the same host and fills in the `secrets.env` values the platform needs to use it.
Each step says where a value comes from and links to the page with the full details.

`ragflow/docker/docker-compose.yml` is the only supported entry. The `-go`, `-macos` and
`-CN-oc9` variants are upstream files left unmodified. Every published port in it and in
`docker-compose-base.yml` binds to `${RAGFLOW_BIND_HOST:-127.0.0.1}`, so RAGFlow is reachable
from this host only.

1. **Create RAGFlow's settings file.**

   ```bash
   ./scripts/gen_secrets.sh                      # fills ELASTIC/MYSQL/MINIO/REDIS_PASSWORD
   python scripts/platform_deploy.py ragflow-env # writes ragflow/docker/.env, mode 0600
   ```

   `ragflow-env` copies the tracked `ragflow/docker/.env.example` (upstream `v0.27.2` with
   every password blanked) and fills the blank `*_PASSWORD` lines from `secrets.env`. It
   never prints values, and it never overwrites an existing `ragflow/docker/.env` (or a
   symlink there). It exits 1 and names the variable when `ELASTIC_PASSWORD`,
   `MYSQL_PASSWORD`, `MINIO_PASSWORD` or `REDIS_PASSWORD` is missing, empty or still
   `CHANGEME...`, or when a value holds whitespace, quotes, `#`, `$` or a backslash.

2. **Start RAGFlow.**

   ```bash
   docker compose -f ragflow/docker/docker-compose.yml --profile cpu up -d
   docker compose -f ragflow/docker/docker-compose.yml ps
   ```

   The first start downloads several images. `ps` should list `ragflow-cpu` and its stores
   as running. RAGFlow's API is then on `127.0.0.1:9380` and its admin server on
   `127.0.0.1:9381`.

   `ADMIN_DEFAULT_PASSWORD` stays blank unless `secrets.env` sets it. The admin server then
   writes a random first password for the bootstrap admin to
   `logs/admin_bootstrap_password.txt` inside the container, which the compose file mounts
   at `ragflow/docker/ragflow-logs/admin_bootstrap_password.txt` on the host. You need it in
   step 6.

3. **Point the platform at RAGFlow's Docker network.** The platform containers cannot reach
   a loopback-bound RAGFlow through `host.docker.internal`, so they join RAGFlow's network
   instead. Set in `secrets.env`:

   ```bash
   AM_RAGFLOW_DOCKER_NETWORK=docker_ragflow
   AM_PLATFORM_RAGFLOW_URL=http://ragflow-cpu:9380
   AM_PLATFORM_RAGFLOW_ADMIN_URL=http://ragflow-cpu:9381
   ```

   | Variable | Meaning |
   | --- | --- |
   | `AM_RAGFLOW_DOCKER_NETWORK` | RAGFlow's Compose network. When it is set, `platform_deploy.py` also applies `deploy/docker-compose.platform.ragflow.yml`, which attaches the `platform`, `gateway` and `retention` services to it. |
   | `AM_PLATFORM_RAGFLOW_URL` | RAGFlow's REST API as seen from inside the platform containers (default `http://host.docker.internal:9380`). |
   | `AM_PLATFORM_RAGFLOW_ADMIN_URL` | RAGFlow's admin server as seen from inside the containers (default `http://host.docker.internal:9381`). The Compose file passes it to the `platform` and `ragflow-tenants` services as `RAGFLOW_ADMIN_URL`. The RAGFlow container's admin server listens on all container interfaces, while its host port stays loopback-bound. |

   `RAGFLOW_BASE_URL` and `RAGFLOW_ADMIN_URL` in `secrets.env` (defaults
   `http://127.0.0.1:9380` and `http://127.0.0.1:9381`) are for scripts and services run on
   the host, such as the bootstrap in step 5 and the admin CLI in step 6. The containers do
   not read them.

4. **Add your model keys.** RAGFlow needs an embedding model to index documents, and a chat
   model to answer in RAGFlow Chats. Each new workspace tenant gets these as its defaults.
   Set in `secrets.env`:

   | Variable | Used for |
   | --- | --- |
   | `DASHSCOPE_API_KEY`, `DASHSCOPE_BASE_URL`, `DASHSCOPE_EMBED_MODEL` | The embedding model. All three are needed; without them new tenants get no model defaults. |
   | `AM_AGENT_API_KEY` | The chat model key (your OpenRouter key). The Compose file passes it to the platform as `RAGFLOW_LLM_API_KEY`. |
   | `OPENROUTER_CHAT_MODEL` | The chat model id. Without it (or without `AM_AGENT_API_KEY`), RAGFlow Chats answer `No default chat model for tenant`. |
   | `AM_AGENT_BASE_URL`, `RAGFLOW_LLM_FACTORY` | Optional. The chat provider's URL and RAGFlow provider name; empty means OpenRouter. |

   The platform and the `ragflow-tenants` reconcile job read the same values, and
   reconcile applies a changed profile to existing tenants. Setting `AM_AGENT_API_KEY`
   does not turn on paid assistant calls by itself; that needs `AM_AGENT_MODE=llm` (see
   [Optional model-backed agent](#optional-model-backed-agent)). How to get, check and
   rotate the keys: [DashScope](keys/dashscope/README.md) and
   [OpenRouter](keys/openrouter/README.md).

5. **Create the RAGFlow service key (`RAGFLOW_API_KEY`).** This is the API key of a
   dedicated RAGFlow user that the platform uses for the hidden memory datasets. Leave the
   line empty until you have a real key; a placeholder value causes confusing 401 errors.

   RAGFlow's sign-up normally sends an email code. Without an email server, the bootstrap
   script registers the service user, creates the key and writes it into the empty
   `RAGFLOW_API_KEY=` line. Set `AM_RAGFLOW_SERVICE_EMAIL` in `secrets.env` first
   (`./scripts/gen_secrets.sh` fills `AM_RAGFLOW_SERVICE_PASSWORD`), then:

   ```bash
   .venv/bin/python -m scripts.acceptance.ragflow_bootstrap --write-secrets   # {"ready": true, "token_created": true, ...}
   .venv/bin/python -m scripts.acceptance.ragflow_bootstrap --check           # reads only; rc 0 when ready
   ```

   The defaults reach this Docker RAGFlow and its Redis on `127.0.0.1`, using
   `REDIS_PASSWORD`. A working key is never replaced. Exit codes, the Redis settings and
   the manual REST recipe are in
   [One-time tenant bootstrap](ragflow-live-tests.md#one-time-tenant-bootstrap-ragflow-rest-only-no-restarts).
   If RAGFlow can send email, you can instead create the key in the RAGFlow UI: avatar (top
   right) > API > "API KEY" > Create new key. It starts with `ragflow-`.

6. **Create the provisioner account (`RAGFLOW_PROVISIONER_EMAIL`,
   `RAGFLOW_PROVISIONER_PASSWORD`).** This is a dedicated RAGFlow admin account that the
   platform uses to create one RAGFlow tenant per workspace. You choose the email and
   password, write them to `secrets.env`, and create the account once with RAGFlow's admin
   CLI against `127.0.0.1:9381`, signed in as the bootstrap admin from step 2. Never reuse
   the bootstrap admin itself. Steps:
   [RAGFlow provisioner](ragflow-tenants.md#ragflow-provisioner). With either value
   empty, no workspace tenants are provisioned.

7. **Check and start the platform.**

   ```bash
   python scripts/platform_deploy.py check
   python scripts/platform_deploy.py up
   ```

   `check` should print no `RAGFLOW_API_KEY` or `AM_PLATFORM_RAGFLOW_URL` warning. After
   `up`, `curl -fsS http://127.0.0.1:18081/healthz` exits 0 when the gateway reaches
   RAGFlow and the platform. Continue with [First owner and team](#first-owner-and-team).

`RAGFLOW_BIND_HOST=0.0.0.0` in `ragflow/docker/.env` re-exposes RAGFlow and its stores
(MySQL, MinIO, Elasticsearch, Redis) on every interface. Set it only behind a firewall.

### RAGFlow admin server for a native RAGFlow

The platform provisions one RAGFlow tenant per workspace through the RAGFlow admin server
on port `9381`, signed in as the provisioner. The Docker stack above starts the admin server
for you. If you run RAGFlow natively on the host instead:

- Start it next to the API server with
  `cd ragflow && $RAGFLOW_PYTHON admin/server/admin_server.py`. It binds `ADMIN_SVR_HOST`
  (default `127.0.0.1`).
- Host runs use `RAGFLOW_ADMIN_URL`, default `http://127.0.0.1:9381`. The platform
  containers use `AM_PLATFORM_RAGFLOW_ADMIN_URL`, whose default
  `http://host.docker.internal:9381` reaches the host.
- On a Linux Docker host, `host.docker.internal` reaches the host through the Docker
  bridge, so a loopback bind is unreachable. Set `ADMIN_SVR_HOST` to the Docker bridge
  address (for example `172.17.0.1`), never `0.0.0.0` on a public interface.

## First owner and team

Sign-up is by invite or operator only. After `up`, create the first account:

```bash
python scripts/platform_deploy.py create-user --email owner@example.com
```

This runs `am admin users create --email <email>` in the `platform` container and prints a
one-time set-password link (`#/password?token=`, valid 7 days) to the terminal only.
Nothing stores or logs the link. A malformed email exits 2 before any Compose call.

The owner opens the link, sets a password, and signs in at
`http://127.0.0.1:18081/workbench`. There they create a team and add members by email
on its **Members** tab.

Without mail (`MAIL_BACKEND=none`), run `create-user` for a member before adding them, or
later run `am accounts link <email> --purpose invite` in the `platform` container. The
README's [Get started](../../README.md#get-started) section walks the whole path.

## HTTP API base: `/am/v1`

The platform API lives under `/am/v1`. The gateway proxies the whole `/am/` prefix to the
platform. The main route groups are:

- Identity: `POST|DELETE /am/v1/auth/session`, `/am/v1/auth/password`, magic-link and
  password-reset links, and `GET /am/v1/me`.
- Access keys: `/am/v1/keys`, `DELETE /am/v1/keys/{key_id}` and
  `POST /am/v1/keys/{key_id}/rotate`. Creating and rotating need a session plus the password
  ([Access keys and passwords](accounts.md#access-keys-and-passwords)). `GET /am/v1/keys`
  answers a documented model: each key carries its shape (`key_prefix`, `key_last4`) and
  `last_used_at` beside its label, host, state and expiry.
- Workspaces: `GET /am/v1/workspaces`.
- Tool calls: `GET /am/v1/tools` and `POST /am/v1/tools/{name}`.
- Team, invite, retention, agent-message and A2A routes.

The OpenAPI document declares `bearerAuth`, and each route lists the credentials it accepts
in `x-am-credentials`. A native session token counts as a personal credential. A *pinned
key* (a key locked to one workspace) gets `403 PINNED_KEY_NOT_ALLOWED` on key management.

There is no `/refresh`: a session lasts 8 hours, then the user signs in again. The old
root routes (`/tenant`, `/login`, `/auth/password`, `/magic-link`, `/provision-key`,
`/keys*`, `/memory/tools*`, `/prompt-templates*` and the rest) were removed in 0.3.0 and
answer 404; see [upgrading to 0.3.0](upgrading-to-0.3.md#removed-aliases).

## Connect an agent

The platform serves the memory MCP tools over streamable HTTP at `/am/v1/mcp/`, with
stateless JSON responses. The trailing slash matters. Teammates connect with only a
personal or pinned key; they need no database DSN or RAGFlow key:

```bash
claude mcp add --transport http agents-memory https://<platform-host>/am/v1/mcp/ \
  --header 'Authorization: Bearer ${AGENTS_MEMORY_API_KEY}'
```

The single quotes matter: Claude Code saves `${AGENTS_MEMORY_API_KEY}` as written and
expands it when it connects, so the key never lands in its config file.

How requests are authenticated:

- Every request needs `Authorization: Bearer <personal-key>`, or a pinned key or an `ams_`
  session token. Cookies are ignored, and the gateway never injects the Workbench session
  into this path.
- A missing bearer is `401 UNAUTHORIZED` with `WWW-Authenticate: Bearer`.
- A removed member's pinned key gets the same `404 WORKSPACE_NOT_AVAILABLE` as `/am/v1/me`.
- Tool calls run as the bearer. A credential sent as a tool argument is stripped, with an
  `IGNORED_ARGUMENT` warning.
- Without a configured store the endpoint answers `503 STORE_UNAVAILABLE`.

A quick check against the Docker deployment's platform port:

```bash
curl -s http://127.0.0.1:18080/am/v1/mcp/ -H "Authorization: Bearer $AM_KEY" \
  -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | jq '.result.tools|length'
```

It prints `26`, the number of tools. For a platform run natively with
`scripts/start_all.sh`, use port 8009 instead of 18080. For single-user local work, keep
the stdio server (`am mcp serve`).

## Workbench

The gateway serves the Workbench at `/workbench`. It has six task screens: Sign in,
Workspaces, Team, Annotations, Memory and Access keys. It has no tool console and no agent,
A2A or prompt screens. People sign in with email and password, or with a personal access
key; the session is kept as described in [Browser sessions](#browser-sessions). Team owners
add members by email or account ID, or remove them. How to use each screen:
[workspaces-and-annotations.md](workspaces-and-annotations.md).

The browser transport exposes `/am/v1/tools` and `/am/v1/tools/{name}` over the same
guarded tools as stdio MCP. Operator aliases and body-supplied credentials are rejected.
JSON request size is bounded to 1 MiB on every `/am/v1` route of the platform, and to 16 MiB
on `/am/v1/tools/*` and the MCP mount. On those two a body that nests lists or objects deeper
than 64 levels, or that the JSON parser refuses for a reason other than malformed JSON (an
integer literal past the interpreter's digit limit, for instance), is `400 VALIDATION_ERROR`
naming the body. A malformed body gets that answer on `/am/v1/tools/*` too. The MCP mount hands
it on instead, and the `mcp` package answers its own `400`, a JSON-RPC parse error (`-32700`)
that is not the platform's error envelope. Bodies the gateway reads itself (`/workbench/*`, the
RAGFlow language change, chat and search configuration) are bounded to 1 MiB. Anything larger
is `413` `PAYLOAD_TOO_LARGE` with `details.limit_bytes`, answered before any route reads the
body. Uploads stream through unbounded by the gateway.

## A2A peers

A2A (agent-to-agent) lets the platform call other agents over HTTP. It is configured for
the HTTP API only; the Workbench has no A2A screen.

**Frozen.** This relay speaks a private 0.1 dialect, not the public A2A 1.0 protocol, and it
is not the product's A2A layer: remote agents join debates through agents_debate. It gets
no new features; see [the frozen relay record](../issues/2026-11-22-frozen-a2a-relay.md).

Peers are listed in the private `AM_A2A_WEB_PEERS_JSON` setting in `secrets.env`, which the
Compose file passes to the platform as `A2A_WEB_PEERS_JSON`. Each entry holds the peer URL,
a per-caller credential, the allowed actions and the allowed users and workspaces. Peer
credentials stay on the server. Use HTTPS for remote peers; plain HTTP is accepted only for
loopback test agents. For example:

```json
[
  {
    "id": "research",
    "name": "Research agent",
    "base_url": "https://agent.example.com",
    "agent_id": "agent_research",
    "api_key": "<caller key issued to agent_web>",
    "allowed_actions": ["health_check", "ask_peer"],
    "allowed_targets": ["agent_beta"],
    "allowed_tenants": ["<tenant UUID>"],
    "allowed_users": []
  }
]
```

How the platform enforces each entry:

- The A2A routes are `GET /am/v1/a2a/peers`, `GET .../peers/{peer_id}/skills` and
  `POST .../peers/{peer_id}/calls`. They take an optional `workspace_id`: a query parameter
  on the GETs, a body field on the call. It is resolved with live team membership, like
  `/am/v1/agent/messages`. Without it, the credential's own workspace is used.
- `allowed_tenants` is checked against that workspace, and `allowed_users` against the
  user.
- An `ask_peer` call is relayed only when its nested `action` is in `allowed_actions` (and
  is not `ask_peer`) and its nested `target` is in `allowed_targets`. `allowed_targets` is
  optional and defaults to empty, so `ask_peer` relays nothing until targets are listed.
  Otherwise the call is 403 `PEER_ACL_DENIED` before any peer request.
- A peer response body larger than 256 KiB is 502 `PEER_CALL_FAILED` with
  `details.reason` `response_too_large`.

The peer must recognize the platform's caller id and permit its key and actions in its own
inbound ACL. The caller id is `AM_A2A_WEB_CALLER_ID` in `secrets.env`, passed to the
platform as `A2A_WEB_CALLER_ID` (default `agent_web`). Calls the peer rejects as
unauthorized or forbidden are shown as failed results with the peer's HTTP status and
trace ID; peer credentials are never returned.

### The demo fleet

For the demo fleet (`deploy/docker-compose.test.yml`), `agent_web` is listed under
`external_callers` in `config/test_agents.yaml`. It is a key-only caller, never a call
target, and it is allowed to call `agent_alpha`. Its key is `A2A_WEB_KEY` in `secrets.env`
(`./scripts/gen_secrets.sh` creates it); put the same value in the peer's `api_key`.

Every key comes from the environment. The yaml holds no keys, and there is no default key
or `sk_a2a_` prefix fallback, so an unregistered caller is always 401. The fleet containers
receive an explicit environment list with no `env_file`: `A2A_ALPHA_KEY`, `A2A_BETA_KEY`,
`A2A_GAMMA_KEY`, `A2A_WEB_KEY` and the fleet database password only, never RAGFlow, LLM or
platform secrets. Start it with:

```bash
docker compose --env-file secrets.env -f deploy/docker-compose.test.yml up -d --build
```

## Documents and RAGFlow

Document features need a configured RAGFlow and working model provider access.
`AM_PLATFORM_RAGFLOW_URL` selects the RAGFlow URL. `RAGFLOW_API_KEY` is required for
document operations. Without it, the document tools answer with a `RAGFLOW_UNCONFIGURED`
warning: nothing is stored and a search returns no results, never fabricated ones, and
memory-only operation keeps working. The other warnings the tools answer are listed in
[corpus-file-ingest.md](corpus-file-ingest.md#when-the-index-cannot-be-reached-all-four-tools).
The platform's private database is separate from any database you already run.

The optional LangGraph agent runs model-directed follow-up retrieval through the same
workspace index as `search_documents`, routed to the workspace's RAGFlow tenant. The model
receives only a read-only retrieval tool whose one argument is the question. The server
fixes the workspace and the result limit, so the model cannot choose dataset IDs or change
datasets or chats. The platform does not call RAGFlow MCP, which stays operator-only.

## Rotate the RAGFlow service key

The platform calls RAGFlow with one service key, `RAGFLOW_API_KEY`, for the hidden memory
datasets only. The gateway does not receive it; it forwards with each workspace's own
tenant token.

The 2026-11-17 pass-through gateway (`0e8de3a`) let any signed-in member read and create
tokens on the service tenant, so every host that ran it must rotate the key. Rotate it
again whenever the key may have been exposed.

1. Sign in to RAGFlow at `:9380` as the service user and create a new API token.
2. Set `RAGFLOW_API_KEY` in `secrets.env` to the new value. Edit the file directly; do not
   paste the value into a shell history, a ticket or a log.
3. Restart the platform with
   `docker compose -f deploy/docker-compose.platform.yml up -d platform`, or restart the native
   process.
4. Delete every other token on the service tenant, including the old one.

Check the result without printing either key: a request to
`http://127.0.0.1:9380/api/v1/datasets` with the old key returns a RAGFlow authentication
error, and the same request with the new key returns `"code":0`.

## Database backup and clean-target restore (partial coverage)

This procedure covers only the platform PostgreSQL database. It does not back up RAGFlow
documents, object storage, search indexes, service credentials or configuration, and it
does not provide scheduled backup or point-in-time recovery. A full backup and restore
procedure is not finished yet.

A dump contains investigation and memory content. Store it with restrictive permissions,
and encrypt it off-host yourself.

On the source deployment, write a PostgreSQL custom-format dump to a private backup
directory outside the repository:

```bash
set -euo pipefail
umask 077
backup_dir=/secure/backup/location
mkdir -p -- "$backup_dir"
backup_file="$backup_dir/agents-memory-$(date -u +%Y%m%dT%H%M%SZ).dump"
if [[ -e "$backup_file" || -L "$backup_file" ]]; then
  echo "Backup path already exists; choose another timestamp or location" >&2
  exit 1
fi
backup_tmp=$(mktemp "$backup_dir/.agents-memory-backup.XXXXXXXXXX")
trap 'rm -f -- "$backup_tmp"' EXIT
# Match this to the source deployment's AM_COMPOSE_PROJECT_NAME. The default
# applies only when the source deployment uses the helper's default project.
source_project=${AM_COMPOSE_PROJECT_NAME:-agents-memory-platform}
if ! docker compose --project-name "$source_project" \
  --env-file secrets.env -f deploy/docker-compose.platform.yml \
  exec -T postgres pg_dump -U am_admin -Fc agents_memory > "$backup_tmp"; then
  echo "pg_dump failed; temporary dump will be removed" >&2
  exit 1
fi
if [[ ! -s "$backup_tmp" ]]; then
  echo "pg_dump produced an empty dump; refusing to publish it" >&2
  exit 1
fi
# Refuse replacement even if another process created the final path after the
# earlier check. GNU mv -T -n is a same-directory, no-clobber rename here.
if ! mv -T -n -- "$backup_tmp" "$backup_file"; then
  echo "Could not publish the backup; temporary dump will be removed" >&2
  exit 1
fi
if [[ -e "$backup_tmp" || -L "$backup_tmp" ]]; then
  echo "Backup path appeared concurrently; existing file was preserved" >&2
  exit 1
fi
trap - EXIT
sha256sum "$backup_file"
```

The last line prints the dump's sha256 digest. Record it separately and send it to the
target host through a trusted channel.

To restore, use a **separate fresh deployment**:

1. Clone the repo on the target host and run `python scripts/platform_deploy.py init`
   there, so it gets its own database credentials.
2. Copy the dump securely to that host.
3. Work from the target repo root. In the commands below, set `backup_file` to the exact
   verified path of the copied dump, `backup_sha256` to the source digest, and `project` to
   a unique Compose project name.
4. On a host that already runs another deployment, pick unused loopback ports and export
   `AM_PLATFORM_PORT`/`AM_GATEWAY_PORT` before running Compose. The example uses the
   defaults.

The script checks the digest before it starts Postgres or runs any destructive command. It
then starts only the target Postgres, creates the roles the dump names, replaces its empty
database from the dump, and starts the rest of the stack:

```bash
set -euo pipefail
backup_file=/secure/restore/location/agents-memory-YYYYMMDDTHHMMSSZ.dump
backup_sha256=PASTE_SOURCE_SHA256_HERE
project=REPLACE_WITH_UNIQUE_PROJECT_NAME
if [[ ! "$backup_sha256" =~ ^[[:xdigit:]]{64}$ ]]; then
  echo "Set backup_sha256 to the 64-digit source checksum" >&2
  exit 1
fi
if [[ "$project" == *REPLACE* || ! "$project" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
  echo "Set project to a unique lowercase Compose project name" >&2
  exit 1
fi
if ! printf '%s  %s\n' "$backup_sha256" "$backup_file" | \
  sha256sum --check --status; then
  echo "Backup checksum verification failed; refusing restore" >&2
  exit 1
fi
# Inspect Docker's read-only inventory before starting or changing anything.
# Compose labels catch stopped and running project resources; the exact volume
# check also catches an unlabeled volume that would collide with this DB volume.
target_volume="${project}_platform_data"
existing_containers=$(docker ps -aq --filter "label=com.docker.compose.project=$project")
if [[ -n "$existing_containers" ]]; then
  echo "Compose project already has containers; choose another project name" >&2
  exit 1
fi
existing_project_volumes=$(docker volume ls -q \
  --filter "label=com.docker.compose.project=$project")
if [[ -n "$existing_project_volumes" ]]; then
  echo "Compose project already has volumes; choose another project name" >&2
  exit 1
fi
all_volume_names=$(docker volume ls --format '{{.Name}}')
while IFS= read -r existing_volume; do
  if [[ "$existing_volume" == "$target_volume" ]]; then
    echo "Target database volume already exists; choose another project name" >&2
    exit 1
  fi
done <<< "$all_volume_names"
docker compose --project-name "$project" --env-file secrets.env \
  -f deploy/docker-compose.platform.yml up -d --wait --wait-timeout 180 postgres
# Create the roles the dump's owners and grants name. Roles belong to the whole
# server, so they survive the dropdb below.
docker compose --project-name "$project" --env-file secrets.env \
  -f deploy/docker-compose.platform.yml run --rm provision
docker compose --project-name "$project" --env-file secrets.env \
  -f deploy/docker-compose.platform.yml exec -T postgres \
  dropdb --maintenance-db=postgres --if-exists -U am_admin agents_memory
docker compose --project-name "$project" --env-file secrets.env \
  -f deploy/docker-compose.platform.yml exec -T postgres \
  createdb --maintenance-db=postgres -U am_admin --owner=am_admin agents_memory
# A new database lets PUBLIC connect, and the dump does not carry database ACLs:
# close it again as provision does when it creates the database.
docker compose --project-name "$project" --env-file secrets.env \
  -f deploy/docker-compose.platform.yml exec -T postgres \
  psql -q -U am_admin -d postgres -c 'REVOKE CONNECT ON DATABASE agents_memory FROM PUBLIC'
cat "$backup_file" | docker compose --project-name "$project" \
  --env-file secrets.env -f deploy/docker-compose.platform.yml exec -T postgres \
  pg_restore --exit-on-error -U am_admin -d agents_memory
docker compose --project-name "$project" --env-file secrets.env \
  -f deploy/docker-compose.platform.yml up -d --build --wait --wait-timeout 180
platform_port=${AM_PLATFORM_PORT:-18080}
gateway_port=${AM_GATEWAY_PORT:-18081}
curl -fsS "http://127.0.0.1:$platform_port/ready" >/dev/null
curl -fsS "http://127.0.0.1:$gateway_port/healthz" >/dev/null
docker compose --project-name "$project" --env-file secrets.env \
  -f deploy/docker-compose.platform.yml ps
```

The script ends by listing the target's containers; they should be running and healthy.
Before switching users to the target, check `/ready`, authenticate with a key that was
valid on the source, and verify a known investigation and finding. Keep the source
untouched until the target is validated.

A dated database-restore exercise used two independent projects and volumes with different
random database passwords; its local QA report is not distributed with this repository. The
`restore` step of `scripts/gate_local.sh` runs the database half of this script on a fresh
throwaway Postgres every time the gate runs, and fails unless the restored database dumps
equal to the source and PUBLIC cannot connect to it.
Restoring files and indexes, and testing an operator-managed encrypted off-host backup,
are still outstanding.

## Stop and retain data

```bash
python scripts/platform_deploy.py down
```

This removes the deployment's containers and network and keeps the named data volume. Do
not use volume-removal flags for an ordinary shutdown.

Changing a database password after the first initialization needs a separate, coordinated
role-rotation procedure. Editing the values in `secrets.env` alone does not reset an
existing database volume.

## Tenant model diagnostics

`scripts/check_tenant_models.py` checks the model settings of RAGFlow tenants.

- `--tenant <id>` checks only that tenant, including scoped Docmind diagnostics. An unknown
  tenant is a failure.
- Without `--tenant`, it reports on all tenants.
- It only reports by default; repairs need an explicit `--fix`.

Missing Postgres host, port, user or database fields use the documented local defaults.

## Optional model-backed agent

The platform has an optional assistant behind `POST /am/v1/agent/messages`. By default
(`AM_AGENT_MODE=memory`) it runs the deterministic memory step and makes no model calls.
`AM_AGENT_MODE=llm` selects the LangGraph recall/respond/persist graph.

The LangGraph mode needs the `agent` extra (`pip install ".[agent]"`); the platform image
already includes it. To opt into provider calls, set `AM_AGENT_API_KEY`,
`AM_AGENT_BASE_URL` and `AGENTS_MEMORY_AGENT_MODEL` in the git-ignored `secrets.env`.
Existing root provider keys are not forwarded by default. These calls can incur provider
charges. Real-provider acceptance is still pending.

The graph validates citation indices against recalled memory, and returns 503 when the
provider configuration or the model call fails. It never substitutes a successful echo for
a failed model call. This minimal graph does not certify corpus or tool integration, or
durable graph checkpoints.
