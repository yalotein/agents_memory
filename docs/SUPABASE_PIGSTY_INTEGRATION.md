# Connecting `agents_memory` to the Pigsty (self-hosted) Supabase — URL + anon key only

> **Status change (2026-09-27): OPTIONAL integration.** Per the 2026-09-27 decision, plain
> PostgreSQL is the only required backend and the `sk_am_` Postgres-backed key plane is the
> primary auth on every surface. This document now describes the **optional** JWT plane:
> when `SUPABASE_URL` + `SUPABASE_ANON_KEY` are set, the HTTP app also accepts Supabase user
> JWTs and the login brokers work; when unset, the JWT plane returns a clean 503 and
> everything else (MCP, CLI, `/agent` with `sk_am_`) runs Postgres-only. See
> [`architecture/orchestrator.md`](architecture/orchestrator.md#auth-seam-real-the-orchestrator-front-door).

**Status:** applied (2026-06-22). The orchestrator authenticates and authorizes
using **only** `SUPABASE_URL` + `SUPABASE_ANON_KEY`. It does **not** hold or read
`JWT_SECRET` or any service-role key.

This document records what changed, why it's safe, and how to test/extend it.

---

## 1. What actually talks to Supabase

Only **one** runtime is on the Supabase critical path:

| Runtime | Launch | Supabase use |
|---|---|---|
| **Host orchestrator** `langchain_agent` (:8009) | `scripts/start_all.sh` → `python -m extensions.custom_services.langchain_agent` | `/login`,`/refresh` (GoTrue) + `/tenant`,`/agent` (remote token verify). **URL + anon only.** |
| Docker A2A fleet `agent-alpha/beta/gamma` (8010-8012) | `docker compose -f docker-compose.test.yml up` | **None** — `extensions/testing/demo_agent/main.py` never reads `SUPABASE_URL`/`SUPABASE_KEY`; its compose `http://supabase_rest:3000` is the fleet's own PostgREST stub. **Untouched.** |

---

## 2. Per-runtime `SUPABASE_URL` rule

Pigsty Kong publishes `0.0.0.0:8000` on the host.

- **Host process (orchestrator):** `http://127.0.0.1:8000` — loopback to the host's published port (simplest, always available). **Set in `secrets.env`.**
- **Docker container (only if it ever needs Pigsty):** `http://89.167.105.66:8000` (the **host IP**). **Never `127.0.0.1` inside a container** — that's the container itself.
  - Alternatives: `extra_hosts: ["host.docker.internal:host-gateway"]` + `http://host.docker.internal:8000`, or attach to the external `supabase_default` network and use `http://supabase-kong:8000`.

> ⚠️ Ordering trap: `scripts/secrets.sh` bulk-exports `secrets.env` **before**
> `start_all.sh`'s `${SUPABASE_URL:-…}` default — so a placeholder value would
> win. `SUPABASE_URL` must hold a real value in `secrets.env` (it now does).

---

## 3. Config changes (`secrets.env`) — applied

```ini
# host orchestrator → Pigsty Kong via loopback
SUPABASE_URL=http://127.0.0.1:8000
# Pigsty publishable/anon key — the ONLY non-URL credential the app uses
SUPABASE_ANON_KEY=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.<…anon…>

# DISABLED (commented) — the app no longer reads these:
# JWT_SECRET=…          (token verification is now remote)
# SERVICE_ROLE_KEY=…    (provisioning no longer uses a service role)
```

`SUPABASE_ANON_KEY` (app var) is **distinct** from the vendored-stack `ANON_KEY`;
the latter belongs to `supabase-project` and is left alone. If you still run the
vendored `supabase-project` stack from this same `secrets.env`, re-enable its
`JWT_SECRET`/`SERVICE_ROLE_KEY` (the values are preserved, just commented).

---

## 4. Code changes — applied

No change to `app.py` route signatures or `require_user`.

### 4.1 `auth/jwt_verify.py` — remote verification
`verify_token` previously HS256-decoded with `JWT_SECRET` (fail-closed when
unset). It now calls **`GET {SUPABASE_URL}/auth/v1/user`** with
`apikey: <anon>` + `Authorization: Bearer <token>` through the monkeypatchable
`jwt_verify._get` seam. GoTrue validates signature/exp/session; we project the
user into the same claim contract `{"sub","email","aud","role"}` and still
enforce the audience (`SUPABASE_JWT_AUD`, default `authenticated`).

Failure modes (fail-closed): missing token → 401 (no network); URL/anon unset →
500; non-200 from GoTrue → 401; unreachable/non-JSON → 502; resolved user has no
`id` → 401.

### 4.2 `auth/provisioning.py` — no service role
`tenant_for` no longer attempts the `user_provisioning` upsert (that needed a
service-role key). It returns `{"sub","tenant_id"==sub,"email","provisioned":False}`
for **JWT-plane** callers. Server-side provisioning is **disabled** on the URL+anon path.
The **key plane** is different: `GET /tenant` in `app.py` answers `provisioned: true`
for `sk_am_`-key callers — the presented key is itself the provisioned credential.

> **Want provisioning back without a service role (Option B)?** Thread the
> caller's already-validated Bearer token into `tenant_for` and upsert to
> `{SUPABASE_URL}/rest/v1/user_provisioning` with `apikey=<anon>` +
> `Authorization: Bearer <user token>`, behind an RLS policy on
> `auth.jwt()->>'sub'` (a user upserts only their own row). `app.py` `/tenant`
> and `/agent` would need to pass the raw token through `require_user`.

### Trade-off
Remote verification adds one network round-trip per protected request and shifts
the failure mode from local-crypto to upstream availability (mapped to 502).
In exchange: only URL + anon needed, plus server-side session-revocation checks.

---

## 5. Tests — updated

`tests/test_auth_lib.py` and `tests/test_auth_app.py` now monkeypatch the
`jwt_verify._get` seam (a `Bearer tok-<sub>` resolves to user `<sub>`; other
tokens are 401) instead of minting local HS256 tokens. The local-crypto cases
(`alg=none`, bad-signature, expired, fail-closed-without-secret) are GoTrue's
responsibility now and were replaced by remote-verify equivalents. The
provisioning upsert tests were removed (the path no longer exists).

```bash
python -m pytest tests/test_auth_lib.py tests/test_auth_app.py -q   # 33 passed
```

---

## 6. How to test against the live Pigsty Supabase

```bash
source scripts/secrets.sh          # exports SUPABASE_URL + SUPABASE_ANON_KEY

# Kong/GoTrue reachable
curl -fsS "$SUPABASE_URL/auth/v1/health" -H "apikey: $SUPABASE_ANON_KEY" && echo ok

# Create (autoconfirm on) + login a user, then exercise the REAL verify path:
python - <<'PY'
import os, json, urllib.request, importlib
anon, base = os.environ["SUPABASE_ANON_KEY"], os.environ["SUPABASE_URL"]
def post(p, b):
    r = urllib.request.Request(base+p, data=json.dumps(b).encode(),
        headers={"apikey":anon,"Content-Type":"application/json"}, method="POST")
    return json.loads(urllib.request.urlopen(r).read())
tok = post("/auth/v1/token?grant_type=password",
           {"email":"you@example.com","password":"…"})["access_token"]
jv = importlib.import_module("extensions.custom_services.langchain_agent.auth.jwt_verify")
print(jv.verify_token(tok))     # {'sub':…, 'email':…, 'aud':'authenticated', 'role':'authenticated'}
PY
```

Through the running orchestrator (`bash scripts/start_all.sh`, port 8009):
`POST /login` → session; `GET /tenant` with `Authorization: Bearer <access_token>`
→ `{sub, tenant_id, email, provisioned:false}` for a JWT (with an `sk_am_` key:
`provisioned:true`, `email:null`); no header / bad token → 401.

---

## 7. Files touched

- `secrets.env` — set `SUPABASE_URL`, `SUPABASE_ANON_KEY`; commented `JWT_SECRET`, `SERVICE_ROLE_KEY`.
- `extensions/custom_services/langchain_agent/auth/jwt_verify.py` — remote `/auth/v1/user` verify.
- `extensions/custom_services/langchain_agent/auth/provisioning.py` — dropped service-role upsert.
- `extensions/custom_services/langchain_agent/app.py` — docstring updated (no longer reads `JWT_SECRET`).
- `tests/test_auth_lib.py`, `tests/test_auth_app.py` — updated to the remote-verify model.
- `docker-compose.test.yml` — *not changed* (fleet doesn't use Supabase; see §2 if it ever should).

## 8. Security notes

- The Pigsty Supabase currently uses the **demo** anon key (`iss: supabase-demo`)
  and a demo `JWT_SECRET` server-side. For anything beyond local/testing, rotate
  the Pigsty JWT secret + keys and update `SUPABASE_ANON_KEY` here accordingly.
- `scripts/setup_provisioning.py` (standalone, service-role based) existed only under
  the old provisioning model and has been **deleted from the tree**; nothing references
  it anymore. (It was previously described here as "not used by this URL+anon path" —
  stale even then, since the file was already gone.)
