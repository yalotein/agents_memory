# Platform foundation deployment

Execution plan: [deep-test execution](../plans/2026-10-13-deep-test-execution.md).
This deploys the platform API, the Workbench workspace chooser and private Postgres.
It does not deploy or certify the entire RAGFlow feature set. Current release
acceptance remains incomplete; do not call this a full-stack release.

## Initialize and run

From the repository root, with Python 3.13 and Docker Compose 2.20.0 or newer
(the vendored RAGFlow compose uses `include:` and `depends_on.required`):

```bash
python scripts/platform_deploy.py init
python scripts/platform_deploy.py check
python scripts/platform_deploy.py up
python scripts/platform_deploy.py status
```

`platform_deploy.py up` builds the RAGFlow UI inside the image, so the build
needs npm registry access. To build the image directly through an npm mirror,
pass `--build-arg NPM_REGISTRY=<mirror>` to `docker build -f Dockerfile.platform .`
(`platform_deploy.py up` uses the default registry). The image's `web` stage runs
`npm ci` and `npm run build` from the tracked `ragflow/web` sources, so no local
Node.js or `ragflow/web/dist` is needed and a stale local build is never shipped.

`check` and `up` run a preflight before any Compose call. Errors (exit 1, one
`error:` line each on stderr): Docker Compose missing or older than 2.20.0, and a
`MAIL_BACKEND` outside `resend|smtp|none` or missing its `MAIL_FROM` /
`RESEND_API_KEY` / `SMTP_HOST`. Warnings (printed, not fatal): an empty
`RAGFLOW_API_KEY`, an `AM_PLATFORM_RAGFLOW_URL` that is unset or uses
`host.docker.internal` while `AM_RAGFLOW_DOCKER_NETWORK` is unset (a loopback-bound
dockerized RAGFlow is unreachable that way; set
`AM_RAGFLOW_DOCKER_NETWORK=docker_ragflow` and
`AM_PLATFORM_RAGFLOW_URL=http://ragflow-cpu:9380`), and `MAIL_BACKEND=none`.

**Native gateway.** A gateway run on the host instead of in Compose serves
`ragflow/web/dist`, so build it with Node `^20.19 || >=22.12`
(`cd ragflow/web && npm ci && npm run build`) and verify with
`python scripts/platform_deploy.py check --native`, which needs no `secrets.env`
and runs no Compose command.

The Compose project starts the API,
private Postgres, and same-origin Web gateway. The UI defaults to
`http://127.0.0.1:18081`; the API remains on loopback port 18080. The gateway
proxies platform requests with the caller's own credentials. For RAGFlow
requests it keeps the caller's agents-memory key on the server, checks live
workspace membership, and calls RAGFlow with the configured service key
(`RAGFLOW_API_KEY`); the browser never receives that key. Only the routes the
dataset, chat and search pages need are forwarded, each scoped to the selected
workspace; every other RAGFlow route returns 403. The route table is
`extensions/platform/gateway/policy.py`; the
page-by-page audit is
[ragflow-workspace-route-audit.md](../architecture/ragflow-workspace-route-audit.md).
Deployments that ran the 2026-11-17 pass-through gateway (`0e8de3a`) must rotate
the RAGFlow service key; see
[Rotate the RAGFlow service key](#rotate-the-ragflow-service-key).

**Sessions.** The gateway keeps each browser session in Postgres
(`agents_memory.gateway_sessions`, migration 0015), reached through `AGENTS_MEMORY_DSN`; the
Compose file sets it to the app role. Sessions survive a gateway restart or a worker change.
A session lasts 8 hours; an account keeps at most 5, and opening a sixth ends the oldest. A
sweeper deletes expired rows every 5 minutes. The table stores the cookie's sha256 and a
sealed credential that only the cookie itself opens. Without `AGENTS_MEMORY_DSN` the gateway
still starts, but every `/workbench/session` route and every cookie-carrying RAGFlow request
answers 503 `STORE_UNAVAILABLE`.
These defaults are for local
acceptance; remote access requires an explicitly configured private ingress
(for example, a Tailscale Serve endpoint) and separate remote-client checks.

Identity is native: accounts, `ams_` session tokens and `sk_am_` access keys
all live in the `agents_memory` schema, so sign-in needs no extra service or
setting. Emailed links need the mail settings in [accounts.md](accounts.md);
the compose file passes them to the `platform` service only, and every
variable the compose files read is listed in `secrets.env.example` (section 6
for mail, section 2 for the platform deployment).

`init` preserves existing `secrets.env` contents and appends only missing
`AM_POSTGRES_PASSWORD`, `AM_APP_PASSWORD` and `AM_MIGRATE_PASSWORD`. Values
are generated, URL-safe, never printed, and the file is mode 0600. Repeating
initialization leaves existing credentials unchanged. Weak pre-existing values
and symlinked secret files are rejected before writing.

The [Compose file](../../docker-compose.platform.yml) initializes roles/schema,
runs the packaged SQL migrations as `am_migrate`, then starts the non-root
platform process as `am_app`. Postgres has no host port. The platform defaults
to loopback host port 18080, with configurable `AM_PLATFORM_BIND` and
`AM_PLATFORM_PORT`; the gateway defaults to loopback port 18081 and can be
configured with `AM_GATEWAY_BIND` and `AM_GATEWAY_PORT`. Keep both bound to
loopback unless a private authenticated ingress is configured. The platform
image uses [hashed runtime pins](../../requirements.platform.lock).

### Private remote browser access with Tailscale Serve

Use this only after the exact candidate has passed its technical acceptance.
The server and the browser device must be signed in to the same authorized
tailnet, and the tailnet ACL must allow the intended user to reach this node.
This publishes the gateway to that tailnet over HTTPS; it does not make the
site public. Do not use `tailscale funnel` for this deployment.

The commands below assume the default gateway port, 18081. If
`AM_GATEWAY_PORT` is set, use that configured port consistently:

```bash
gateway_port=${AM_GATEWAY_PORT:-18081}
curl -fsS "http://127.0.0.1:$gateway_port/healthz" >/dev/null
```

Then, on the server, create the private ingress and inspect its assigned URL:

```bash
gateway_port=${AM_GATEWAY_PORT:-18081}
sudo tailscale serve --bg "http://127.0.0.1:$gateway_port"
tailscale serve status
tailscale status
```

Open the HTTPS hostname shown for this server from a browser device connected
to the same tailnet. Verify login and an authenticated read before handing the
URL to the owner. Keep Postgres and the platform API on loopback; Serve should
target the Web gateway only. Do not configure Serve until the candidate is
accepted, since that would make the application reachable to tailnet users.

To remove this node's Serve configuration after stopping an isolated
acceptance deployment, use `sudo tailscale serve reset` only when the node has
no other Serve services. On a shared node, remove only the entry created for
this application and preserve unrelated Serve configuration. Inspect
`tailscale serve status` before and after cleanup. Never remove or stop other
tailnet services as part of platform cleanup.

Remote acceptance still requires testing the HTTPS hostname from a separate
tailnet client, including authentication, persistence, and the supported Web
flows. A successful local health check or Serve status alone is not acceptance.

The deployment helper uses Compose project `agents-memory-platform` by default.
For a parallel or isolated deployment on the same Docker host, choose a unique
lowercase project name and unused loopback ports before `init`/`up`, for example:

```bash
export AM_COMPOSE_PROJECT_NAME=agents-memory-qa
export AM_PLATFORM_PORT=18480
export AM_GATEWAY_PORT=18481
```

Keep the same `AM_COMPOSE_PROJECT_NAME` and port settings for `status` and
`down`; a different project name addresses a different stack and volume. The
`up` action waits up to three minutes for Compose health checks before it
returns successfully.

`/health` is process liveness. `/ready` verifies the necessary database tables
using the runtime role, and answers `503` `RAGFLOW_UNAVAILABLE`
(`tenancy_not_configured`) when `AM_RAGFLOW_TOKEN_KEYS` or `AM_RAGFLOW_TENANT_SALT` is missing. Neither claims RAGFlow/model/parser readiness. Both stay
at the platform root, unversioned.

The gateway answers `GET /healthz` itself: within 3 seconds per check, run
concurrently, it confirms the RAGFlow web build (`dist`), the workspace-token key ring
(`token_keys`: `AM_RAGFLOW_TOKEN_KEYS` set and parseable; the gateway holds no RAGFlow service
key since 0.3.0), RAGFlow `GET /api/v1/system/ping` (`ragflow`) and platform
`GET /ready` (`platform`). Any failure is `503` `RAGFLOW_UNAVAILABLE` with the
failing names in `error.details.failed`. The Compose gateway health check uses
`/healthz`, so a stopped RAGFlow marks the gateway `unhealthy`; platform `/ready`
alone does not cover RAGFlow.

## Self-hosted RAGFlow in Docker

`ragflow/docker/docker-compose.yml` is the only supported entry; the `-go`, `-macos`
and `-CN-oc9` variants are upstream files left unmodified. Every published port in
it and in `docker-compose-base.yml` binds to `${RAGFLOW_BIND_HOST:-127.0.0.1}`.

```bash
./scripts/gen_secrets.sh                      # fills ELASTIC/MYSQL/MINIO/REDIS_PASSWORD
python scripts/platform_deploy.py ragflow-env # writes ragflow/docker/.env, mode 0600
docker compose -f ragflow/docker/docker-compose.yml --profile cpu up -d
```

`ragflow-env` copies the tracked `ragflow/docker/.env.example` (upstream `v0.27.2`
with every password blanked) and fills the blank `*_PASSWORD` lines from
`secrets.env`. It exits 1 with the variable name when `ELASTIC_PASSWORD`,
`MYSQL_PASSWORD`, `MINIO_PASSWORD` or `REDIS_PASSWORD` is missing, empty or still
`CHANGEME...`, or when a value holds whitespace, quotes, `#`, `$` or a backslash.
It never overwrites an existing `ragflow/docker/.env` (or a symlink there) and
never prints values. `ADMIN_DEFAULT_PASSWORD` stays blank unless `secrets.env`
sets it, so the admin server writes a random first password to
`logs/admin_bootstrap_password.txt`.

To reach this RAGFlow from the platform containers, set in `secrets.env`:

```bash
AM_RAGFLOW_DOCKER_NETWORK=docker_ragflow
AM_PLATFORM_RAGFLOW_URL=http://ragflow-cpu:9380
```

`RAGFLOW_BIND_HOST=0.0.0.0` in `ragflow/docker/.env` re-exposes RAGFlow and its
stores (MySQL, MinIO, Elasticsearch, Redis) on every interface; set it only behind
a firewall.

### RAGFlow admin server (required from 0.3.0)

The platform provisions one RAGFlow tenant per workspace through the RAGFlow admin
server on port `9381`, signed in as the dedicated provisioner superuser from
`RAGFLOW_PROVISIONER_EMAIL` and `RAGFLOW_PROVISIONER_PASSWORD` (create it once:
[operations, "RAGFlow provisioner"](operations.md#ragflow-provisioner)).

- Native RAGFlow: start it next to the API server with
  `cd ragflow && $RAGFLOW_PYTHON admin/server/admin_server.py`; it binds
  `ADMIN_SVR_HOST` (default `127.0.0.1`).
- Platform containers: set `RAGFLOW_ADMIN_URL=http://host.docker.internal:9381` in
  `secrets.env` (host runs keep the default `http://127.0.0.1:9381`).
- On a Linux docker host, `host.docker.internal` reaches the host through the docker
  bridge, so a loopback bind is unreachable: set `ADMIN_SVR_HOST` to the docker bridge
  address (for example `172.17.0.1`), never `0.0.0.0` on a public interface.
- Chat default: each new tenant gets the embedding model from `DASHSCOPE_*` and, when
  `AM_AGENT_API_KEY` and `OPENROUTER_CHAT_MODEL` are set, that chat model. Without it RAGFlow
  Chats answer `No default chat model for tenant`. The platform and the `ragflow-tenants`
  reconcile job read the same values, and reconcile adds a changed profile to existing tenants.

## First owner and team

Sign-up is invite or operator only. After `up`, `python scripts/platform_deploy.py create-user
--email owner@example.com` runs `am admin users create --email <email>` in the `platform` container and prints
a one-time set-password link (`#/password?token=`, valid 7 days) to the terminal only; nothing
stores or logs it. A malformed email exits 2 before any Compose call. The owner signs in at
`http://127.0.0.1:18081/workbench`, creates a team and adds members by email under "Manage
team". Without mail (`MAIL_BACKEND=none`) run `create-user` for a member before the add, or
later `am accounts link <email> --purpose invite` in the `platform` container. README
[tier (d)](../../README.md#d-team-workspace-in-the-browser) walks the whole path.

## HTTP API base: `/am/v1`

The platform API lives under `/am/v1` (interface contract, section 6): identity
(`POST|DELETE /am/v1/auth/session`, `/am/v1/auth/password`, magic-link and
password-reset links, `GET /am/v1/me`), keys (`/am/v1/keys`, `DELETE
/am/v1/keys/{key_id}`, `POST /am/v1/keys/{key_id}/rotate`), `GET
/am/v1/workspaces`, and the tool RPC (`GET /am/v1/tools`, `POST
/am/v1/tools/{name}`). The OpenAPI document declares `bearerAuth`, and each
route lists the credentials it accepts in `x-am-credentials`. A native session
token counts as a personal credential. Pinned keys get `403
PINNED_KEY_NOT_ALLOWED` on key management. The gateway proxies the whole `/am/`
prefix to the platform.

The 0.1.x root routes (`/tenant`, `/login`, `/auth/password`, `/magic-link`,
`/provision-key`, `/keys*`, `/memory/tools*`, `/prompt-templates*` and the
rest) were removed in 0.3.0 and answer 404; see
[upgrading to 0.3.0](upgrading-to-0.3.md#removed-aliases-phase-13).
There is no `/refresh`: a session lasts 8 hours, then the user signs in again.
Team, invite, retention, agent-message and A2A routes are under `/am/v1` too.

## Connect an agent

The platform serves the memory MCP tools over streamable HTTP at `/am/v1/mcp/`
(stateless JSON responses; the trailing slash matters). Teammates connect with
only a personal or pinned key and need no DSN or RAGFlow key:

```bash
claude mcp add --transport http agents-memory https://<platform-host>/am/v1/mcp/ \
  --header "Authorization: Bearer $AGENTS_MEMORY_API_KEY"
```

Every request needs `Authorization: Bearer <personal-key>` (or a pinned key or
`ams_` session token); cookies are ignored and the gateway never injects the
Workbench session into this path. A missing bearer is `401 UNAUTHORIZED` with
`WWW-Authenticate: Bearer`; a removed member's pinned key gets the same `404
WORKSPACE_NOT_AVAILABLE` as `/am/v1/me`. Tool calls run as the bearer, and a
credential sent as a tool argument is stripped with an `IGNORED_ARGUMENT`
warning. Without a configured store the endpoint answers `503
STORE_UNAVAILABLE`. A quick check (26 tools):

```bash
curl -s http://127.0.0.1:8009/am/v1/mcp/ -H "Authorization: Bearer $AM_KEY" \
  -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | jq '.result.tools|length'
```

Single-user local work keeps the stdio server (`am mcp serve`).

## Workbench

The platform serves `/workbench`, with personal/team API-key authentication.
The browser transport exposes `/am/v1/tools` and `/am/v1/tools/{name}` over the
same guarded tools as stdio MCP. A request must use its own bearer key;
operator aliases and body-supplied credentials are rejected. Keys remain in tab
memory, not localStorage. JSON request size is bounded to 16 MiB, and the
browser file chooser accepts at most 10 MiB.

The Workbench is the workspace chooser: it lists workspaces, shows team members
(owners add by email or account ID, or remove) and creates teams. It has no tool console;
task screens arrive in 0.2.0. Investigations, memory, corpus and annotations are
used through MCP, the `am` CLI or the Skill.

A2A is configured for the HTTP API only; the Workbench has no A2A screen. A2A
peer URLs, per-caller credentials, allowed actions, and allowed user/team scopes
are supplied to the platform through the private `AM_A2A_WEB_PEERS_JSON`
environment variable. Use HTTPS for remote peers; plain HTTP is accepted only for
loopback test agents. Peer credentials stay server-side. For example, the private env file can contain:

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

`allowed_tenants` is checked against the selected workspace: the A2A routes
(`GET /am/v1/a2a/peers`, `GET .../peers/{peer_id}/skills`, `POST .../peers/{peer_id}/calls`)
take an optional `workspace_id` (query parameter on the GETs, body field on the call),
resolved with live team membership like `/am/v1/agent/messages`; without it the
credential's own workspace is used. `allowed_users` is checked against the user.
An `ask_peer` call is relayed only when its nested `action` is in `allowed_actions`
(and is not `ask_peer`) and its nested `target` is in `allowed_targets` (optional,
default empty, so `ask_peer` relays nothing until targets are listed); otherwise it is
403 `PEER_ACL_DENIED` before any peer request. A peer response body larger than
256 KiB is 502 `PEER_CALL_FAILED` with `details.reason` `response_too_large`.

The A2A peer must recognize the configured `A2A_WEB_CALLER_ID` (default
`agent_web`) and permit its key and actions in its own inbound ACL. Calls that
the peer rejects as unauthorized or forbidden are shown as failed results with
their peer HTTP status and trace ID; peer credentials are never returned.

For the demo fleet (`docker-compose.test.yml`), `agent_web` is listed under
`external_callers` in `config/test_agents.yaml` (a key-only caller, never a call
target) and is allowed to call `agent_alpha`. Its key is `A2A_WEB_KEY` in
`secrets.env` (`./scripts/gen_secrets.sh` creates it); put the same value in the
peer's `api_key`. Every key comes from the environment: the yaml holds no keys and
there is no default key or `sk_a2a_` prefix fallback, so an unregistered caller is
always 401. The fleet containers receive an explicit environment list with no
`env_file`: `A2A_ALPHA_KEY`, `A2A_BETA_KEY`, `A2A_GAMMA_KEY`, `A2A_WEB_KEY` and the fleet
database password only, never RAGFlow, LLM or platform secrets. Start it with
`docker compose --env-file secrets.env -f docker-compose.test.yml up -d --build`.

A private same-origin gateway serves the built RAGFlow frontend and the workbench;
complete account UX, cross-plane identity/ACL integration and release tests remain
pending. Do not present it as complete owner acceptance yet.

Corpus operations require a configured external RAGFlow and actual provider
access. `AM_PLATFORM_RAGFLOW_URL` selects its URL. `RAGFLOW_API_KEY` is
required for document operations and for workspace entry; without it,
`POST /workbench/session` returns 503 and memory-only operation keeps working.
Unconfigured corpus operations report degradation
rather than fabricated retrieval. The private foundation database is distinct
from pre-existing operator databases.

The optional LangGraph agent runs model-directed follow-up retrieval through the
same workspace index as `search_documents` (routed to the workspace's RAGFlow
tenant). The model only receives a read-only retrieval tool
whose only argument is the question; the server fixes the workspace and the
result limit, so the model cannot choose dataset IDs or invoke dataset/chat
mutations. The platform does not call RAGFlow MCP, which stays operator-only.

## Rotate the RAGFlow service key

The platform calls RAGFlow with one service key, `RAGFLOW_API_KEY`, for the
hidden memory datasets only; since 0.3.0 the gateway does not receive it and
forwards with each workspace's own tenant token. The
2026-11-17 pass-through gateway (`0e8de3a`) let any signed-in member read and
mint tokens on the service tenant, so every host that ran it must rotate the
key. Rotate it again whenever the key may have been exposed.

1. Sign in to RAGFlow at `:9380` as the service user and create a new API
   token.
2. Set `RAGFLOW_API_KEY` in `secrets.env` to the new value. Edit the file
   directly; do not paste the value into a shell history, a ticket or a log.
3. Restart the platform:
   `docker compose -f docker-compose.platform.yml up -d platform`, or
   restart the native process.
4. Delete every other token on the service tenant, including the old one.

Check the result without printing either key: a request to
`http://127.0.0.1:9380/api/v1/datasets` with the old key returns a RAGFlow
authentication error, and the same request with the new key returns
`"code":0`.

## Database backup and clean-target restore (partial coverage)

This procedure covers only the platform PostgreSQL database. A dump contains
investigation and memory content and must be stored with restrictive permissions
and encrypted off-host by the operator. It does not back up RAGFlow documents,
object storage, search indexes, service credentials, or configuration, and it
does not provide scheduled backup or point-in-time recovery. The complete D05
acceptance therefore remains open.

On the source deployment, write a PostgreSQL custom-format dump outside the
repository, using a private backup directory:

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
  --env-file secrets.env -f docker-compose.platform.yml \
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

To restore into a **separate fresh deployment**, first clone the repo on the
target host and run `python scripts/platform_deploy.py init` there to create
independent database credentials. Copy the dump securely to that host. Work from
the target repo root and set `backup_file` in the commands below to the exact
verified path of that copied dump. Choose a unique Compose project name. On the
same host as another deployment, select unused loopback ports and export
`AM_PLATFORM_PORT`/`AM_GATEWAY_PORT` before running Compose; the example below
uses the defaults. Start only the target Postgres first, then replace its empty
database from the dump. Record the source `sha256sum` output separately and
convey it to the target through a trusted channel; the target checks this digest
before starting Postgres or running any destructive restore command.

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
  -f docker-compose.platform.yml up -d --wait --wait-timeout 180 postgres
docker compose --project-name "$project" --env-file secrets.env \
  -f docker-compose.platform.yml exec -T postgres \
  dropdb --maintenance-db=postgres --if-exists -U am_admin agents_memory
docker compose --project-name "$project" --env-file secrets.env \
  -f docker-compose.platform.yml exec -T postgres \
  createdb --maintenance-db=postgres -U am_admin --owner=am_admin agents_memory
cat "$backup_file" | docker compose --project-name "$project" \
  --env-file secrets.env -f docker-compose.platform.yml exec -T postgres \
  pg_restore --exit-on-error -U am_admin -d agents_memory
docker compose --project-name "$project" --env-file secrets.env \
  -f docker-compose.platform.yml up -d --build --wait --wait-timeout 180
platform_port=${AM_PLATFORM_PORT:-18080}
gateway_port=${AM_GATEWAY_PORT:-18081}
curl -fsS "http://127.0.0.1:$platform_port/ready" >/dev/null
curl -fsS "http://127.0.0.1:$gateway_port/healthz" >/dev/null
docker compose --project-name "$project" --env-file secrets.env \
  -f docker-compose.platform.yml ps
```

Before switching users to the target, check `/ready`, authenticate with a key
that was valid in the source, and verify a known investigation and finding.
Keep the source untouched until the target is validated. A dated database-restore exercise used two independent projects/volumes and different random database passwords; its local QA report is not distributed with this repository. Restoring files/indexes and testing an operator-managed encrypted off-host backup remain outstanding.
Restoring files/indexes and testing an operator-managed encrypted off-host
backup remain outstanding.

## Stop and retain data

```bash
python scripts/platform_deploy.py down
```

This removes the deployment containers/network and preserves the named data
volume. Do not use volume-removal flags for ordinary shutdown. Password changes
after first initialization require a separate coordinated role-rotation procedure;
editing env values alone does not reset an existing database volume.

## Tenant model diagnostics

`scripts/check_tenant_models.py --tenant <id>` checks only the requested tenant,
including scoped Docmind diagnostics. An unknown tenant is a failure. Omitting
the flag retains all-tenant reporting; repair remains explicit `--fix`. Missing
Postgres host/port/user/database fields use the documented local defaults.

## Optional model-backed agent

Install the `agent` extra for the LangGraph mode (`pip install ".[agent]"`).
The platform image includes this extra. Default `AM_AGENT_MODE=memory` runs the
existing deterministic memory slice. Explicit `AM_AGENT_MODE=llm` selects the
recall/respond/persist graph. Configure `AM_AGENT_API_KEY`, `AM_AGENT_BASE_URL`
and `AGENTS_MEMORY_AGENT_MODEL` in git-ignored `secrets.env` to opt into provider
calls. Existing root provider keys are not forwarded by default. These calls
can incur provider charges. Real-provider acceptance is still pending.

The graph validates citation indices against recalled memory and returns 503
when provider configuration or execution fails. It does not substitute a
successful echo for a failed model call. Corpus/tool integration and durable
graph checkpoints are not certified by this minimal graph.
