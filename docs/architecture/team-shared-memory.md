# Team shared memory — design (2026-09-27)

**Status: IMPLEMENTED (M1–M4, 2026-09-28). Adversarially
reviewed 2026-09-27 (security + architecture lenses); all BLOCKER/MAJOR findings
incorporated.** This is the load-bearing decision record for team/shared memory: the
option choice, the identity/ACL model, the schema, and the seam changes an
implementation must make. The milestones in §9 are the contract; all four landed per it —
evidence: [`../changelogs/2026-09-28-team-shared-memory.md`](../changelogs/2026-09-28-team-shared-memory.md).
(Design-time line references and tool counts below are against the 2026-09-27 tree; at that
time the MCP surface had 20 tools since M3's `list_my_teams` — see
[`four-surface-parity.md`](four-surface-parity.md).)

- Source issue: [`../issues/2026-09-27-team-shared-memory-design.md`](../issues/2026-09-27-team-shared-memory-design.md)
- Design plan: [`../plans/2026-09-27-team-shared-memory-design.md`](../plans/2026-09-27-team-shared-memory-design.md)
- Requirement: [`shared-memory-fit.md`](shared-memory-fit.md) — "team + individual shared
  memory during agent use, files as first-class information carriers, context compression"
- Related: [`memory-and-persistence.md`](memory-and-persistence.md) (identity model this
  extends), [`four-surface-parity.md`](four-surface-parity.md) (verb × surface matrix)

---

## 1. What "team memory" means here

A **team** is a named group of platform users (native account ids) who share one memory
namespace:

- Anything a member writes into the **team scope** — investigations, general memories,
  provenance, corpus files — is readable by every other member through the same verbs they
  use for personal memory.
- A non-member gets the same `NOT_FOUND` envelope a cross-tenant read gets today. Team
  existence is not observable to outsiders.
- A member's **personal scope** is untouched: team membership never exposes personal
  memory, and personal keys can never write into a team namespace.

Personal memory semantics (event sourcing, redaction cascade, author-only privacy gates,
honest degradation, `sk_am_` hashed auth, per-tenant corpus binding) must survive
unchanged. That constraint drives every decision below.

## 2. Ground truth (re-verified 2026-09-27, twice)

The identity model pins `tenant == user == sub` at exactly three sites, and the seams are
otherwise ready:

| Seam | Location | Today |
|---|---|---|
| JWT → tenant | `extensions/custom_services/langchain_agent/auth/provisioning.py:17-35` | `tenant_id := sub` |
| JWT → principal | `extensions/auth/principal.py:75-92` | `principal_id == tenant_id == user_id == sub` |
| Key mint route | `extensions/custom_services/langchain_agent/app.py:474-512` (`/provision-key`) | `mint_key(sub=tenant=user=sub)`, with `sub := principal.tenant_id` |
| HTTP key→identity | `app.py:115-140` (`_api_key_identity` via `require_principal`) | any active `sk_am_` key passes; synthesized claims use `principal.tenant_id` (`app.py:196`) |
| Wedge key→identity | `extensions/auth/apikey.py:152-200` (`verify_key`) + `server.py:115-142` (`KeyResolver`) | returns `Identity(tenant, user)` — **no equality constraint**; key status re-read per request (no cache) |
| Key → principal | `extensions/auth/principal.py:95-113` | already preserves `tenant != user` |
| Mint helper | `extensions/memory/keymint.py:36-93` | `sub`/`tenant`/`user` independent params; `tenant_origin='provisioned'` hardcoded in INSERT (:80) **and in the cap/revoke/list filters (:60, :110, :132)** |
| Scope build | `server.py:223-252` (`_scope`, `_ns_scope`); **also** `cli.py:490-641` (7 inline sites), `orchestrator.py:61` | `Scope(tenant=identity.tenant, user_id=identity.user, ...)` — three construction points, no shared builder |
| Repo predicates | `repo.py` — **18 `(tenant, user_id)` sites: 12 reads, 6 write/gate** (enumerated in §4.4) | every read filters `tenant = :tenant AND user_id = :user_id` |
| Event group | `extensions/memory/repo.py:190-206` (`Scope.event_group_id`) | uuid5 over `tenant:user_id:namespace:thread_id`; investigations use the literal UUID |
| Write gates | `repo.py:1509-1595` (`forget_memory`), `1164-1233` (`redact_claim_content`) | row must match caller's `(tenant, user_id)` → author-only, NOT_FOUND collapse |
| Corpus binding | `server.py:273-300` (`_corpus_bound_dataset`) | dataset resolved from `identity.tenant`; foreign `dataset_id` → NOT_FOUND, never probed |
| Datasets | `extensions/memory/ragflow_index.py:188-236` | one dataset per tenant (`name = f"{prefix}::{tenant}"`), `permission: "me"`, per-tenant id cache (`:132,193-208`), owned by the wedge's RAGFlow service account |
| No-Scope tools | `server.py:939-955` (`search_memory`), `:974-1056` (`corpus_upload/parse`), `:1079` (`corpus_documents`), `:1128` (`search_corpus`) | **5 tools use `ident.tenant` directly and never construct a `Scope`** |
| Semantic purge | `server.py:831-864` (`forget` → `delete_memory(ident.tenant, event_id)`) | tenant-keyed purge exists for `forget`; `redact_quote` is store-only (`repo.py:1186-1188`); `forget` finds `event_id` via a 10k-row recall pre-scan (`server.py:824-829`) |
| Caller tags | `repo.py:1322-1328`, `server.py:725-743` | caller-controlled `tags` land **verbatim** in the append-only event payload |
| RAGFlow teams | `ragflow/api/db/__init__.py:23-32`, `ragflow/api/apps/services/memory_api_service.py:51-61` | native `UserTenantRole` / `TenantPermission.TEAM` — **nothing under `extensions/` calls it** (grep-confirmed) |

Key readings:

1. **The trust boundary is the key, not caller input.** No memory verb takes a
   tenant/user parameter; scope is derived from `Identity` alone. Any team design that
   adds caller-supplied scoping reintroduces what the wedge deliberately eliminated.
2. **Author-only privacy gates are structural.** `forget`/`redact` filter on
   `(tenant, user_id)` of the caller, so a row's `user_id` *is* its author, and a
   cross-user attempt collapses to NOT_FOUND. A team model that collapses authorship
   breaks this.
3. **Authorization must live at identity resolution, not scope construction.** Five of
   19 tools (corpus + `search_memory`) never build a `Scope`; the CLI builds scopes
   inline and `am investigations` bypasses `Scope` entirely (`cli.py:456-461`). A
   membership check placed only in `_scope`/`_ns_scope` silently misses all of these.
   `KeyResolver.resolve` is the single choke point shared by MCP and CLI.
4. **Every route on the HTTP plane derives `sub` from `principal.tenant_id`.** Under a
   shared-scope identity that value is the *team*, not the member — so the HTTP plane
   must either re-derive from `principal.user_id` or reject shared identities outright
   (§4.3 does both).
5. **Corpus needs no RAGFlow-side ACL work.** All RAGFlow access is mediated by the wedge
   under one service account; a dataset per team tenant inherits the existing binding and
   NOT_FOUND behavior for free.

## 3. Option decision

**Chosen: (b) — per-user tenants + a wedge-owned `memberships` table, with team scopes
carried by team keys.**

### Why not (c) — adopt RAGFlow's native Memory API

Maximum reimplementation for minimum gain. The wedge would have to give up — or
re-build on top of a foreign substrate — event sourcing, the redaction cascade,
provenance with quote-level PII redaction, honest degradation envelopes, and `sk_am_`
hashed-key auth. RAGFlow's native model also brings semantics we do not want: its memory
store evicts silently (FIFO), and its `INVITE` role means an *unaccepted* invitation row
already grants tenant visibility (`UserTenantRole.INVITE`,
`ragflow/api/db/__init__.py:23-28`) — authorization state we cannot audit from our side.
The wedge is the product; (c) demotes it to a client of a weaker store.

### Why not (a) — team = RAGFlow tenant — as the identity model

(a) conflates **corpus tenancy** with **identity**. Concretely: team datasets cannot be
created under the wedge's single RAGFlow service key without the dataset owner being the
service account (so RAGFlow-side `permission: "team"` sharing never engages for our
principals, who are not RAGFlow users); making it engage requires per-team RAGFlow
credentials or inviting the service account into every team and re-working
`_corpus_bound_dataset`'s single-binding equality check plus the per-tenant dataset-id
cache in `RagflowIndex._datasets`. After all that, the real ACL still has to live in the
wedge — our principals authenticate to the wedge, not to RAGFlow. So (a) buys
RAGFlow-internal bookkeeping we never use, at the cost of a second, divergent identity
plane.

What (a) *is* right about — one corpus dataset per team — falls out of (b) for free:
`ensure_dataset(team_id)` creates a dataset for the team tenant, owned by the service
account, reached only through membership-checked team keys. No RAGFlow-side change, no
`permission: "team"`, no second credential.

### Decision within (b), part 1 — scope is key-bound, not a verb parameter

Two ways to expose a team scope were considered:

- **Key-bound (chosen).** A *team key* is an `sk_am_` key whose row carries
  `tenant = team_id, user_id = member_sub`. Every verb call under that key operates on
  the team namespace — zero signature changes, zero caller-supplied scoping. The key IS
  the scope grant, exactly as personal keys are today.
- Per-verb `scope` parameter (rejected). One key, each call naming its scope. Every verb
  grows a parameter; every call site must re-derive and re-check scope; a verb that
  forgets to thread the parameter silently writes to the wrong (personal) namespace.
  That is caller-supplied scoping — the failure mode the wedge removed on purpose.

Client ergonomics of key-bound scopes (a host holds one key per scope) are handled in
the CLI/Skill layer: `am --team <id> …` selects the key whose `tenant` is that team.

### Decision within (b), part 2 — rows keep their author (no sentinel user)

Two row layouts were considered for team scopes:

- **Per-author rows (chosen).** Writes keep `user_id = author_sub`; reads relax the
  `user_id` conjunct after a membership check. Row-level authorship survives, so the
  author-only `forget`/`redact` gates, the NOT_FOUND collapse, and per-member audit keep
  working **unchanged**.
- Sentinel user (rejected): all team rows written as `user_id = team_id`. Zero read-path
  changes, but authorship becomes audit-metadata only — any team key could redact or
  forget anyone's rows, and per-member provenance is lost at the row level. That is a
  privacy regression inside the team, and it makes the "one shared account" smell from
  the issue permanent.

## 4. The model

### 4.1 Concepts

- **Personal scope** — `tenant == user == sub`. Everything works exactly as today.
- **Team** — a row in `agents_memory.teams`; `tenant` is the team's scope id, formatted
  `team_<32 lowercase hex>` (a uuid4 hex). The strict shape keeps team ids
  non-colliding with account ids (UUIDs), unguessable, and self-describing.
- **Membership** — a row in `agents_memory.memberships(tenant, user_id, role)`;
  `role ∈ {owner, member}`. Owners additionally manage membership and hold the one new
  authorization escalation (§4.6).
- **Team key** — an `api_keys` row with `tenant = team_id`, `user_id = sub = member_sub`,
  `tenant_origin = 'team'`. Minting requires an active membership, enforced in SQL (§4.2).
- **Shared scope** — a `Scope` whose `tenant` is a team. `Scope` gains a `shared: bool`
  (default `False`); repo read paths and `event_group_id` branch on it (§4.4, §4.5).

### 4.2 Schema — migration `0005_team_shared_memory.sql`

```sql
-- Team shared memory: teams + membership, and the mint-time grant enforcement.

CREATE TABLE IF NOT EXISTS agents_memory.teams (
    tenant       text PRIMARY KEY,             -- 'team_<uuid4 hex>'; the team scope id
    display_name text,
    created_by   text NOT NULL,                -- creator's sub
    created_at   timestamptz NOT NULL DEFAULT now(),
    -- GUC-independent strict shape (regex, not LIKE/ESCAPE):
    CONSTRAINT teams_tenant_format CHECK (tenant ~ '^team_[0-9a-f]{32}$')
);

CREATE TABLE IF NOT EXISTS agents_memory.memberships (
    tenant      text NOT NULL REFERENCES agents_memory.teams(tenant) ON DELETE CASCADE,
    user_id     text NOT NULL,                 -- member's account id
    role        text NOT NULL DEFAULT 'member' CHECK (role IN ('owner', 'member')),
    created_by  text NOT NULL,                 -- who granted the membership
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant, user_id)
);
CREATE INDEX IF NOT EXISTS memberships_user_idx ON agents_memory.memberships (user_id);

-- Shared-scope grant enforcement, mint-time AND re-scope-time:
--  * any api_keys row whose tenant is team-shaped requires a membership row for
--    (tenant, user_id) — REGARDLESS of whether tenant = user_id, so a buggy route
--    cannot smuggle a "personal" identity into a team tenant;
--  * any other tenant != user_id row is rejected outright.
-- INSERT *or* UPDATE OF (tenant, user_id): am_app holds UPDATE on api_keys (revoke
-- path), so an INSERT-only trigger would be bypassable with the application DSN.
CREATE OR REPLACE FUNCTION agents_memory.api_keys_shared_scope_check()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.tenant ~ '^team_' THEN
        IF NOT EXISTS (
            SELECT 1 FROM agents_memory.memberships
            WHERE tenant = NEW.tenant AND user_id = NEW.user_id
        ) THEN
            RAISE EXCEPTION 'shared-scope key requires membership';
        END IF;
    ELSIF NEW.tenant <> NEW.user_id THEN
        RAISE EXCEPTION 'shared-scope key tenant must be a team id';
    END IF;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS api_keys_shared_scope_check ON agents_memory.api_keys;
CREATE TRIGGER api_keys_shared_scope_check
    BEFORE INSERT OR UPDATE OF tenant, user_id ON agents_memory.api_keys
    FOR EACH ROW EXECUTE FUNCTION agents_memory.api_keys_shared_scope_check();
```

Notes:

- **Both failure arms raise the same generic message.** If a route ever surfaces the DB
  error, "no such team" must be indistinguishable from "team exists, you are not in it"
  (T2). Routes additionally map the trigger violation to the uniform 404-shaped
  envelope, never a 500-with-detail (§4.3).
- **Regex, not `LIKE 'team\_%'`.** An earlier draft of this DDL mixed `'team\\_%'` (CHECK)
  with `'team\_%'` (trigger); under `standard_conforming_strings=on` (this repo's
  configuration, via `migrate.py:75` → psycopg3) the CHECK would have matched only
  `team\<anychar>` and rejected every valid team id. The `~` regex form is
  GUC-independent. The trigger checks the looser `'^team_'` prefix deliberately: any
  team-*looking* tenant demands a membership, and only well-formed team ids can exist in
  `teams` (the membership FK target), so the strict shape is still enforced end-to-end.
- **No per-table GRANT statements.** The 0001 pattern is none — `ALTER DEFAULT
  PRIVILEGES` already covers tables the migrate role creates for `am_app`
  (`extensions/memory/provision.py` grants it on every provisioned database), which is also why the trigger
  function's `SELECT` on `memberships` works when `am_app` inserts keys.
- **No backfill; one rollout pre-check.** Every existing key must satisfy
  `tenant == user_id` — verify with `SELECT count(*) FROM api_keys WHERE tenant <>
  user_id` (expect 0) before applying, since the trigger fires on future writes only but
  the assumption is load-bearing.
- **Fixture fallout is expected and budgeted in M1.** Roughly 15 existing test fixtures
  plus the Skill selftest mint keys with `tenant != user_id`
  (`test_cli.py:81,137`, several `test_server*.py` cases, `test_keymint.py:116-166`,
  the Skill selftest mint, now `scripts/ci/memory_skill_selftest_support.py`). They must move to
  `tenant == user` fixtures or seed memberships; the acceptance test "direct INSERT of a
  `tenant != user_id` key fails" covers the trigger itself.
- **Membership removal is a DELETE** (request-time enforcement makes revocation
  immediate, §4.4). The membership write path (CLI/admin transaction) rejects deleting
  or demoting the last owner (T12). A membership audit trail is deferred — see §10.

### 4.3 Minting, resolving, and the HTTP plane

- **`keymint`:** `mint_key` gains a `tenant_origin: str = 'provisioned'` parameter used
  in the INSERT. The cap, revoke, and list filters change from `tenant_origin =
  'provisioned'` to `tenant_origin IN ('provisioned', 'team')` — otherwise team keys
  would bypass `MAX_ACTIVE_KEYS_PER_SUB`, be invisible in `list_keys`, and be
  unrevocable via `revoke_key` (all three hardcode the literal today: `keymint.py:60,
  110, 132`). Team keys then count against the member's existing cap and appear in the
  member's own key list with the team `tenant` visible — no new key-management surface.
- **Pinned keys.** A team key is a *pinned* key (`pinned_workspace_id` in the key list),
  minted by `POST /am/v1/keys {workspace_id}` (CLI `am --workspace <team_id> keys
  create`). The route derives the caller's sub from **`principal.user_id`** and asserts
  `memberships(team, principal.user_id)`; a non-member gets the same 404 as an unknown
  team, and the SQL trigger is the backstop.
- **HTTP front door: live membership on every request.** Every platform bearer goes
  through `auth/live_principal.py` (`require_live_principal`), which calls the same
  `KeyResolver.resolve` as the MCP `_guard` on every request. Pinned keys work on
  `/am/v1/agent/messages`, `/am/v1/a2a/*` and `/am/v1/tools/*`; a removed member gets
  404. Management routes (`/am/v1/keys*`, `/am/v1/teams*`, `/am/v1/invites*` and the
  root aliases) answer 403 `PINNED_KEY_NOT_ALLOWED`, which closes the confused-deputy
  mint (a pinned key minting a `tenant == user == team_id` sibling).
- **Remove or leave revokes pinned keys.** Removing a member, or the member leaving,
  revokes that member's pinned keys for the team in the same transaction, with
  `revoked_reason = 'membership_removed'` (column from migration 0013; migration 0011
  backfilled keys left active by earlier removals).
- **Workspace selection for agent messages (2026-11-20, P4-7).** `POST
  /am/v1/agent/messages` runs in the workspace chosen by a personal key plus
  `workspace_id` (`live_principal.resolve_workspace_for`, the same
  `KeyResolver.resolve_workspace` as the MCP `_guard`), or by a pinned key's own
  team. The selected workspace drives the template lookup, `run_agent_step` and the
  echoed `workspace_id`. The root `/agent` alias keeps the key's own scope.
- **`verify_key` / `Identity` are unchanged.** A team key resolves to
  `Identity(tenant=team_id, user=member_sub)` like any other key. Authentication knows
  nothing about teams.
- **The membership exchange lives in `KeyResolver.resolve`** (`server.py:115-142`), the
  single choke point shared by all 19 MCP tools and the CLI: after `verify_key`
  succeeds, if `identity.tenant != identity.user` the resolver asserts
  `memberships(tenant, user)` exists; failure raises the wedge's
  `MemoryError(NOT_FOUND)` — deliberately the same closed envelope as a cross-tenant
  read (issue acceptance check 2: NOT_FOUND, not an empty list), **not** an auth error.
  Because the trigger makes team keys unmintable without membership, this exchange only
  ever fires for *removed* members — true outsiders never hold a team key — so it leaks
  no team existence. Enforcement is per-request: a request already past resolution
  completes, which is exactly the semantics key revocation has today (status is
  re-read per request, `server.py:122-132`); removal takes effect on the next request.
- **`principal_from_identity`** (`extensions/auth/principal.py:95-113`): for
  shared-scope identities, map `Principal(principal_id=identity.user,
  tenant_id=identity.tenant, user_id=identity.user)` — the accountable human is the
  principal; the team is the namespace. Personal identities are byte-identical to
  today. HTTP routes that accept pinned keys use this mapping for attribution.

### 4.4 Read paths: one builder, one predicate helper, explicit surgery list

**Scope construction is unified but stays dumb.** A single shared builder
`scope_for(identity, namespace, thread_id)` (used by `server.py`'s `_scope`/`_ns_scope`,
all seven inline CLI sites, and the orchestrator if it ever opts in) derives
`shared = (identity.tenant != identity.user)`. The builder performs **no** database
check — authorization already happened at `KeyResolver.resolve` (§4.3), so the builder
cannot drift out of sync with it, and the five no-Scope tools (corpus + `search_memory`)
are covered by the same resolver exchange without growing a scope they don't need.

**The read surgery is 12 predicates in 8 methods, not "~18 strings".** One audited
helper — `_read_filter(scope, alias="") -> (sql_fragment, params)` emitting
`{alias}tenant = :tenant` plus `{alias}user_id = :user_id` only when `not scope.shared`
— covers every site, with the alias parameter handling the three parameter conventions
in use:

| Method | Sites | Notes |
|---|---|---|
| `_assert_exists` | `repo.py:809-812` | gate read — relax for shared |
| `list_investigations` | `repo.py:863, 883, 890, 897` | 4 CTE predicates; **signature change** — takes explicit `(tenant, user_id)` today and is MCP-reachable (`list_investigations` tool, `recall_latest`, `am investigations`) |
| `recall` | `repo.py:1004, 1018, 1039` | `1039` is `p.`-aliased with its own `prov_conditions` fragment |
| `what_have_we_ruled_out` | `repo.py:1102` | |
| `provenance_for` | `repo.py:1135` | aliased |
| `recall_memories` | `repo.py:1452-1453` | `m.`-aliased; drives `recall`/`recall_latest`/`list_my_memory` |
| `list_memories` | `repo.py:1614` | **signature change** — explicit params today; reachable via `recall_latest` + `list_my_memory` MCP tools |
| `search_index` | — | already tenant-wide; no change |

**Must-NOT-touch sites** (write/idempotency/gate — keep `user_id` everywhere):
`repo.py:454` (idempotency), `:682` (event append lookup), `:1211` (redact gate),
`:1387-1391` (record lookup), `:1528-1529` + `:1567-1571` (forget lookup + update).

Under a shared scope the relaxed reads return the union of all members' rows in the
team tenant. That is the intended team semantic; it is sound because the trigger plus
the resolver exchange guarantee every row under a team tenant was written by a member.
Removed members' rows remain team property and stay readable by the remaining members.

### 4.5 Write path and the event model

- **Writes are unchanged in shape and authorship.** A member's team write inserts
  `user_id = member_sub` under `tenant = team_id`. Idempotency keys are
  `(tenant, user_id, investigation_id, key)` (unique index, `0001_initial.sql:40-42`;
  conflict target `repo.py:428`) — per-author, so two members sharing a logical key
  never collide or replay each other's writes.
- **`Scope.event_group_id()`** (`repo.py:190-206`): for `shared=True` the uuid5 input
  drops `user_id` — `f"{tenant}:{namespace}:{thread_id}"`. **Why this matters (corrected
  motivation):** general-memory recall reads the `memories` projection by `(tenant,
  namespace, thread_id)` and works cross-member with the predicate relaxation alone;
  what breaks without the uuid5 fix is **event-log integrity** — `list_investigations`
  groups by event-group id, so two members writing one logical team thread would appear
  as two permanent groups. The fix therefore lands in **M1**, before any team event can
  be written under the split formula (M1-window team events would stay split forever).
  For `shared=False` the formula is byte-identical to today; a personal group id can
  never string-collide with a team one since `team_`-prefixed ids are never UUID subs.
- **The investigation namespace needs no uuid5 change** (literal UUID shared by value).
- **`cross_scope` semantics under teams (now explicit):** `recall(cross_scope=true)`
  under a shared scope spans **all members'** memories across all team namespaces — the
  tool's "never crosses the (tenant, user) boundary" promise (`server.py:754-759`)
  stays literally true, but the boundary is now the team. The tool description is
  updated in M2 to say so.
- **Recall budgets are per-scope, not per-author.** A merged team recall competes for
  the same per-table fetch caps and `budget_chars` envelope as a personal recall; the
  `budget` honesty block (`repo.py:1075-1083`) continues to report truthfully when
  packing drops items.

### 4.6 forget / redact in a team scope

Policy: **author-only by default; owner override as an explicit, audited escalation.**

- **Default (unchanged, verified):** `forget_memory` / `redact_claim_content` keep their
  exact current gates — caller's `(tenant, user_id)` must match the row. Teammate B
  attempting to forget member A's memory gets NOT_FOUND, learning nothing.
- **Owner override (the single new authorization path):** when the author-scoped lookup
  misses *and* `scope.shared`, the same repo transaction fetches the caller's
  membership row (`SELECT role FROM memberships WHERE tenant = :t AND user_id = :u`, on
  the same connection as the row lookup — role is **never** trusted from resolve-time
  data, closing the demote-during-request race); `role = 'owner'` proceeds with a
  tenant-scoped re-lookup, anything else collapses to NOT_FOUND. The repo emits the
  audit under a **distinct event verb** (e.g. `memory_forgotten_owner_override`) written
  only by this fallback — never as caller-supplied payload.
- **Audit-signal forgery is closed at the server layer.** Today caller-controlled
  `tags` land verbatim in the append-only event payload (`repo.py:1322-1328`), so any
  member could fabricate `{"owner_override": true, "actor_sub": "…"}`. The server strips
  reserved keys (`owner_override`, `actor_sub`, and any future `am_*`-prefixed keys)
  from caller tags before the repo sees them.
- **Propagation to derived stores — gaps closed, not just claimed:**
  - `forget` already purges the semantic index tenant-keyed
    (`delete_memory(ident.tenant, event_id)`, `server.py:852-853`) — under a team scope
    that is the team dataset. The implementation switches the `event_id` source from the
    10k-row recall pre-scan (`server.py:824-829`, which can silently skip beyond the
    window) to `m.event_id`, which the `forget_memory` lookup already selects
    (`repo.py:1525`).
  - `redact_quote` currently does **not** purge the index (`repo.py:1186-1188` — a
    documented gap) and `record_claim_provenance` projects the free-text claim into the
    index (`repo.py:783-795`). Under a team scope a redacted claim would stay
    semantically searchable by **every** member. M2 wires the same `delete_memory` seam
    into `redact_quote` (using the provenance row's event id) so redaction propagates
    exactly like forget.
  - The store-side redact cascade stays reader-agnostic: once `redacted = true`, every
    read path suppresses the quote for every member (existing behavior).

### 4.7 Corpus and semantic index under a team scope

No new machinery — this is the payoff for keeping the wedge as the only ACL:

- `_corpus_bound_dataset(index, identity, ...)` (`server.py:273-300`) resolves
  `ensure_dataset(identity.tenant)`; under a team key that is the **team dataset**,
  created on first use with the same naming (`f"{prefix}::{tenant}"`), the same
  `permission: "me"` (the wedge service account is the "me"), the same per-tenant id
  cache, and the same NOT_FOUND-on-foreign-`dataset_id` binding that never probes
  RAGFlow.
- The corpus tools and `search_memory` are team-functional the moment a team key exists
  (they never touch `Scope`) — and they are membership-gated from that same moment,
  because the exchange lives in `KeyResolver.resolve` (§4.3), not in scope construction.
  M1 must state this explicitly: team-tenant RAGFlow datasets get auto-created by
  `ensure_dataset(identity.tenant)` from M1 onward.
- A file can only land in a team corpus by an explicit act of using the team key — a
  personal key has no code path that writes there (and the trigger forbids minting a key
  that straddles). Client docs state the team corpus is member-visible (T7).
- Personal and team datasets are searched under different keys, never mixed in one
  query — so the single-embedding-base constraint (all datasets use the tenant default
  embedding model) is satisfied trivially.

### 4.8 What does NOT change

- `verify_key`, key hashing, revocation semantics, the MCP envelope contract,
  degradation envelopes, the tool-order contract (one additive tool, §6), every
  personal-scope behavior, and the RAGFlow vendored tree (**zero** changes under
  `ragflow/` — verified: dataset naming, embedding default, service-account ownership,
  and the `wedge_tenant` metadata filter are all tenant-opaque).

### Membership flow (0.1.3)

Identity is native since 0.1.3 (`agents_memory.accounts`, migration 0014; operator guide:
[`../usage/accounts.md`](../usage/accounts.md)), so membership is decided against our own
account table, with no external lookup and no admin key.

- Owners add members by email. An email with no account creates a `pending` account
  (`accounts.ensure_by_email`); the invite mail that lets the person set a password is P3-11,
  and the HTTP and UI surface for add-by-email is Phase 4.
- Details: adding by `user_id` needs an existing account whose status is `active` or
  `pending`. A missing or disabled account raises `teams.UserNotFoundError` (HTTP 404
  `account not found`; CLI `error: account not found`, exit 1). Every key holder has an
  account: `keymint.mint_key` ensures a pending row, and 0014 backfilled every pre-0014
  member and key holder.
- Invites exist only in the HTTP API and the CLI. An expired invite behaves as a missing one.
- Roles do not gate documents: owners and members read and write the team corpus alike;
  roles gate membership, retention and team deletion.

## 5. Threat model

| # | Threat | Vector | Mitigation | Enforced at |
|---|---|---|---|---|
| T1 | Forge or re-scope a shared key without membership | Direct SQL INSERT; `UPDATE` of `tenant`/`user_id` (am_app holds UPDATE for revoke); `ON CONFLICT DO UPDATE`; buggy route | Trigger on **INSERT OR UPDATE OF (tenant, user_id)**: team-shaped tenant ⇒ membership row required regardless of `tenant = user_id`; any other `tenant != user_id` rejected. Route pre-check for the clean 404 envelope | SQL (migration 0005) — acceptance check 3 |
| T2 | Team-existence / membership oracle | Probe `/provision-key?team=…`; compare trigger messages; removed member hits `/tenant` | Uniform generic trigger message; route maps violations to the identical 404 shape; management routes return 403 for team keys and every HTTP bearer passes the live membership check (a removed member gets 404); `list_my_teams` returns only the caller's teams; team ids are unguessable | Routes + trigger + resolver |
| T3 | Cross-scope read leak (team↔personal, team↔team) | Replay a memory_id/thread_id under another key | Scopes differ by `tenant` value; relaxed reads only drop the `user_id` conjunct *within* the authenticated tenant; the relaxation is one helper with an explicit 12-site allowlist (§4.4) | Repo predicate helper + isolation tests (acceptance checks 1–2) |
| T4 | Removed member retains team access | Old team key still `active` | Live membership on every HTTP route and MCP call, and pinned keys revoked at remove or leave. The exchange runs per request in `KeyResolver.resolve`; an in-flight request completes (same semantics as key revocation) | Resolver exchange + membership write path |
| T5 | Teammate tampers with another's rows | `forget`/`redact` with a harvested memory_id | Author-only gates unchanged (row `user_id` must match caller) → NOT_FOUND. Owner override fetches the role **in the same transaction** as the row lookup and audits under a distinct repo-emitted verb | Repo write predicates + in-tx role check |
| T6 | Forget/redact lag in derived stores | Semantic copy survives a forget/redact; redacted claim stays searchable by all members | `forget` purge is tenant-keyed → team dataset; M2 switches `event_id` to the lookup row (`repo.py:1525`), closing the 10k pre-scan skip; M2 extends the purge seam to `redact_quote`; store cascade is reader-agnostic | Existing wedge paths + M2 wiring |
| T7 | Personal PII silently lands in team corpus | Ambiguous scope selection | Writing to a team requires an explicit `workspace_id` or a pinned key; the default workspace is personal. Client docs state team corpus is member-visible | Workspace resolver + Skill/CLI docs |
| T8 | RAGFlow service-account blast radius | One RAGFlow key owns every dataset | Unchanged from today (accepted platform risk); team datasets add no new credential; wedge binding keeps cross-dataset probing NOT_FOUND | Existing binding |
| T9 | Cross-member idempotency collision | Two members, same idempotency key | Idempotency keys are per `(tenant, user_id, …)` (unique index `0001:40-42`) — authors never share a key namespace | Existing schema |
| T10 | uuid5 group-id guessing | Compute another scope's event group | Team ids are random uuid4 hex and every event read passes the resolver exchange | §4.4 |
| T11 | Principal confusion at `/agent` | Team key presented to the agent route | Team keys are accepted on `/agent`, `/prompt-templates*`, `/a2a/*` and `/memory/tools` after a live membership check on every request; a removed member gets 404; management routes (`/tenant`, `/keys*`, `/provision-key`, `/teams*`, `/invites*`) return 403 for team keys. The step runs over the shared team scope with member attribution (M3) | `require_live_principal` / `require_personal_identity` |
| T12 | Privilege escalation inside a team | Member self-promotes; last owner removed | Role changes only via owner-authenticated admin path (CLI in M1); last-owner DELETE/demote rejected in the membership write path | Membership write path (M1, with `am teams *`) |
| T13 | Forged audit trail | Caller `tags` carrying `owner_override`/`actor_sub` land verbatim in the append-only event payload | Server strips reserved keys from caller tags; the real override is a distinct repo-emitted verb (T5) | Server tag sanitizer (M2) |

Residual risks accepted: the wedge DSN holder (DB admin) can grant memberships directly
— true of every table today; membership-change audit is deferred (§10); a request
already past identity resolution completes after a mid-request removal (same as key
revocation today).

### Isolation enforcement

Since 0.3.0 (Phase 12, SECU-10), Postgres row-level security backs the checks above for the
application role `am_app`. Migration `0018_rls_prepare` creates the policies, the context
helpers and the definer lookups without enabling them; `0019_rls_enable` enables RLS on every
`agents_memory` table except `rls.RLS_EXEMPT_TABLES` (`schema_migrations`, `gateway_sessions`,
`accounts`, `auth_tokens`, `auth_mail_log`: sign-in, session-token, link-token and mail-throttle
checks run before any workspace context exists). RLS is enabled, not forced, so the table owner
(`am_migrate`, the maintenance DSN) and the `SECURITY DEFINER` lookups bypass it.

**Threat boundary.** RLS catches a query with a missing or wrong `WHERE tenant`, a JOIN that
crosses tenants, and a code path that sets a tenant context without a membership check. It
does not protect against SQL injection or a compromised `am_app` process (any `am_app` session
can call `set_config`), privacy inside a team (private annotations), or the RAGFlow corpus
(isolated by per-workspace RAGFlow tenants since Phase 10). The primary controls stay the repo
read predicate (`_read_filter`), `KeyResolver` membership on every request, and the
route-coverage gate.

**Checked context.** Every connection path calls `extensions/memory/rls.py`
(`connect`, `context`, `set_context`), which runs `agents_memory.am_set_context(tenant, user)`
inside the transaction. The settings `am.tenant` and `am.user` are transaction-local: after a
commit the next statement has no context and every policy fails closed. While RLS is active,
`am_set_context` refuses (SQLSTATE `42501`, surfaced as the catalog `NOT_FOUND`) a team tenant
whose user is not a member and a personal tenant that is not the user. Key and membership
lookups made before a tenant is known go through the definer functions `am_key_lookup` and
`am_is_member`.

**Policy matrix** (all `TO am_app`; `am_tenant()` and `am_user()` read the context):

| Table | Policy | Command | Predicate (USING and WITH CHECK) |
|---|---|---|---|
| investigation_events, findings, ruled_out, sources, claim_provenance, claim_content, memories, document_annotations, prompt_templates, team_policies, membership_events | `am_tenant_rw` | ALL | `tenant = am_tenant()` |
| memberships | `am_members_write` / `am_members_read` | ALL / SELECT | `tenant = am_tenant()` / `user_id = am_user()` |
| teams | `am_teams_write` / `am_teams_read` | ALL / SELECT | `tenant = am_tenant()` / caller is a member or has a pending invite |
| team_invites | `am_invites_write` / `am_invites_invitee_read` / `am_invites_invitee_update` | ALL / SELECT / UPDATE | `tenant = am_tenant()` / `invitee_sub = am_user()` / same |
| api_keys | `am_keys_rw` | ALL | `tenant = am_tenant() OR user_id = am_user() OR sub = am_user()` |
| scope_datasets | `am_scope_datasets_rw` | ALL | `workspace_id = am_tenant()` |
| ragflow_tenants, ragflow_migration_items | `am_scope_rw` | ALL | `scope_id = am_tenant()` |

A missing context yields empty results or a 404, never another tenant's rows; a refused write
is a code defect and surfaces as `500 INTERNAL_ERROR` with SQLSTATE `42501` in the log. The
kill switch (the hand-run 0019 rollback) and the rollout order are in the
[operations runbook](../usage/operations.md#row-level-security); the gate rehearses the round
trip in `scripts/ci/run_memory_gates.sh`. Proof: `extensions/memory/test_rls_isolation.py` and
`extensions/memory/test_rls_catalog.py`.

## 6. Four-surface impact

| Surface | Change | Notes |
|---|---|---|
| MCP (19 tools today, `TOOL_ORDER` `server.py:338-358`) | **+1 tool: `list_my_teams`** (teams the caller's identity belongs to, with role — implementable with a *personal* key via `WHERE user_id = :user`, honoring T2). All 19 existing tools: **no signature changes** — team access is a different key, not a new parameter; the `recall` tool *description* gains the team `cross_scope` sentence (M2) | Append to `TOOL_ORDER`; tool-list tests and the pinned `EXPECTED_TOOL_ORDER` updated in the same milestone (the pin moved to `extensions/memory/test_server_index_stats.py` when the stdio smoke was retired in 0.2.2) |
| HTTP API | `/provision-key` gains optional `team` field (+ membership assert, 404-shaped failure, `sub` from `principal.user_id`). Team admin routes (`POST /teams`, member management) **deferred** — v1 is CLI-first | `/keys` list shows team keys via the origin-filter fix (§4.3) |
| CLI (`am`) | New: `am teams create / list / members / add-member / remove-member` (local-DSN admin verbs, M1). `am keys mint --team <id>`. Existing repo verbs gain `--team <id>` = client-side key selection (pick the configured key whose `tenant` matches), not a wire change. All inline `Scope(...)` sites and the `am investigations` bypass move to the shared `scope_for` builder | Resolver exchange covers CLI automatically (`cli.py:51,454,475` share `KeyResolver`) |
| Claude Code Skill | No verb-shape changes. SKILL.md documents the two-key pattern (personal key + one team key per team) and when to use which; per-call key override already exists (`memory_client.py:202-204`). Parity matrix gains an explicit INTENTIONAL row for `list_my_teams` (MCP-only in v1) and the `am teams *` row (CLI-only) | Selftest key minting (`memory_client.py:432-445`) must move to `tenant == user` fixtures (§4.2 fallout) |

## 7. Migration and rollout

1. Pre-check: `SELECT count(*) FROM agents_memory.api_keys WHERE tenant <> user_id`
   (expect 0 — the trigger's load-bearing assumption).
2. Apply `0005_team_shared_memory.sql` (additive; trigger is a no-op for the installed
   base given the pre-check; plpgsql + `DROP TRIGGER IF EXISTS` match the repo's
   migration-runner conventions — `migrate.py:75` handles multi-statement files with
   dollar-quoted bodies, as 0002 already demonstrates).
3. Align the ~15 test fixtures and the Skill selftest that mint `tenant != user` keys
   (§4.2 fallout) — M1 budget item.
4. Deploy wedge + orchestrator changes behind the existing seams. Personal paths are
   byte-identical (resolver exchange is a no-op when `tenant == user`; read predicates
   are unchanged when `shared=False`), so rollout needs no feature flag: team behavior
   is unreachable until a team and membership exist.
5. First team is created via CLI (`am teams create` → `am teams add-member`); members
   mint team keys via `/provision-key?team=…` (personal credential) or
   `am keys mint --team`.
6. Rollback: `DROP TRIGGER`, drop the two tables; team keys become orphaned rows whose
   resolver exchange fails closed → NOT_FOUND. Personal memory is untouched throughout.

## 8. Acceptance tests (mapped to the issue's checks)

| Issue check | Tests (implementation plan must land) | Milestone |
|---|---|---|
| Isolation: A's personal memory never returned to B, nor to a team scope A never joined — repo + MCP level | Extend `extensions/memory/test_repo.py` cross-tenant cases with team fixtures (A, B ∈ T; C outsider; A's personal vs T reads on **every** relaxed read path, incl. `list_investigations`/`recall_latest`/`list_my_memory`); `test_server.py` MCP-level equivalents | M2 |
| Team write by A recallable by B; non-member gets NOT_FOUND, not empty list | Repo: B recalls A's team write (investigation + general + provenance); MCP: same via `_guard`; removed member's next request → NOT_FOUND **on all 19 tools** (the corpus/search five included — T4); C-with-no-team-key has no path at all (trigger test, M1) | M2 |
| `/provision-key` (or successor) cannot mint shared-scope key without SQL-enforced grant | Direct-SQL INSERT **and UPDATE** of a shared-scope key without membership → trigger raises; team-tenant `tenant == user_id` smuggle → trigger raises; API: non-member `?team=` → 404-shaped, identical to unknown-team; team key presented at `/provision-key` → 403 (front door); member → key minted, resolves to team scope | M1 |
| Docs: `memory-and-persistence.md` identity section + `component-status.md` updated | Plus this document's status line, `four-surface-parity.md` rows, and the architecture README row | M4 |

Additional design-required tests: uuid5 shared-group stability (A and B compute the same
event group for one team thread; personal groups byte-identical — `test_repo.py:1198-1204`
keeps passing); team corpus search/upload under team keys + team-dataset binding
NOT_FOUND (M3); owner override emits the distinct audit verb, non-owner override →
NOT_FOUND, role fetched in-tx (T5); caller tags with reserved keys stripped (T13);
`redact_quote` purges the index (T6); last-owner removal rejected (T12, **M1**);
two-key CI stdio smoke with team/membership rows seeded via SQL over the migrate DSN
(M4, mirroring `run_memory_gates.sh` provisioning).

## 9. Implementation milestones

- **M1 — schema, mint, and the authorization seams.** Migration 0005 (trigger on
  INSERT+UPDATE, regex CHECK); keymint `tenant_origin` parameter + filter fixes;
  `/provision-key?team=` + `principal.user_id` derivation; front-door rejection of
  shared-scope identities (+ `run_agent_step` guard, T11); **membership exchange in
  `KeyResolver.resolve`**; shared `scope_for` builder + `Scope.shared` + **uuid5 shared
  formula** (before any team event can be written); `am teams *` verbs +
  `am keys mint --team` + last-owner guard (T12); fixture/selftest alignment; trigger,
  mint-path, and front-door tests (acceptance check 3). After M1: team keys mint safely;
  every wedge/CLI tool enforces membership per request; team corpus/semantic surfaces
  are live but gated; team writes group correctly; cross-member reads are still
  per-author silos (no leak, half the feature).
- **M2 — shared reads + the escalation path.** `_read_filter` helper across the 12
  enumerated sites; `list_investigations`/`list_memories` signature changes; owner
  override (in-tx role fetch, distinct audit verb, reserved-tag stripping — T5/T13);
  `redact_quote` index purge + `forget` `event_id` fix (T6); `cross_scope` description;
  isolation test matrix (acceptance checks 1–2).
- **M3 — team corpus + discovery.** Corpus/semantic tests under team keys (upload,
  parse, documents, search; binding NOT_FOUND); `list_my_teams` MCP tool
  (+ `TOOL_ORDER`, tool-list tests, the pinned `EXPECTED_TOOL_ORDER`); CLI
  `--team` key selection.
- **M4 — parity + closure.** Skill two-key docs; `four-surface-parity.md` INTENTIONAL
  rows; two-key CI stdio smoke with SQL-seeded team fixtures; docs updates
  (`memory-and-persistence.md`, `component-status.md`, architecture README row, this
  doc's status); changelog.

## 10. Deferred / open questions

**Status: ALL RESOLVED 2026-09-29** by the follow-ups arc
([`../plans/2026-09-28-team-shared-memory-followups.md`](../plans/2026-09-28-team-shared-memory-followups.md),
evidence [`../changelogs/2026-09-29-team-followups.md`](../changelogs/2026-09-29-team-followups.md))
— every item below is either implemented + live-verified or a recorded
decision. The product owner's 2026-09-28 direction ("execute all remaining
follow-ups") was the trigger of record for each.

- **Membership audit table** (`membership_events`) — *RESOLVED (M1,
  2026-09-29).* Who granted/revoked what, when: migration 0006 +
  single-writer trigger (the ONLY writer; module verbs stamp the
  `am.actor_sub` GUC in-tx; revoke rows record `role = old_role`);
  `change_role` + `remove-member --removed-by`. Evidence: live gate 11/11
  (exact ledger) + the M2 HTTP gate's exact 4-row ledger.
- **Self-serve team management API** (`POST /teams`, invites, role changes) —
  *RESOLVED (M2, 2026-09-29).* Migration 0007 + six routes on :8009; an
  unaccepted invite grants nothing (invite-acceptance flow designed per this
  doc's warning — NOT RAGFlow's INVITE-row-is-grant semantics); personal
  principals only (team keys 403 at every management route); all failures the
  identical closed 404. Evidence: live HTTP gate 22/22, residue 0.
- **Team agent semantics for `/agent`** — *RESOLVED (M3, 2026-09-29).* A team
  key MAY drive `/agent` via a route-local `require_agent_principal`;
  `scopes.scope_for` builds the shared scope (team-wide recall, one shared
  event-log group per (team, namespace, thread), rows keep `user_id` = author);
  management routes still reject team keys. Evidence: e2e two-member recall +
  one investigation group; divergence recorded in
  [`four-surface-parity.md`](four-surface-parity.md).
- **A2A surface** — *RESOLVED (M4, 2026-09-29): boundary proven + access path
  recorded.* The fleet (only the demo-skill contract, now at `extensions/testing/a2a_skills_contract.py`; `sk_a2a_` plaintext
  keys) has no memory-repo contact today, and the boundary is now proven at both
  seams by `tests/test_a2a_boundary.py`: `KeyResolver.resolve` /
  `verify_key` fail closed (`UNAUTHORIZED`, prefix gate, store lookup never
  runs) on any non-`sk_am_` credential, and the HTTP front door
  (`require_principal`) never routes a non-`sk_am_` Bearer to the api-key
  plane — an `sk_a2a_` credential falls into the JWT plane and gets 401 (or
  503 unprovisioned), never 200, never a resolved wedge identity. **Access
  path when the fleet gains memory access:** each fleet agent receives a
  wedge-issued scoped `sk_am_` key of its own — minted through the same
  `keymint` + membership exchange as every other key (personal, or
  team-scoped for a shared team namespace), revocable per agent under the
  existing cap/revoke/list surface. Never direct repo/DSN access, and never a
  shared fleet-wide `sk_a2a_` bypass key — the wedge must never resolve
  `sk_a2a_` shapes.
- **Multi-key MCP hosting** — *RESOLVED (M5, 2026-09-29).* One MCP server
  process serves every configured key: `keyring.py` + `AGENTS_MEMORY_KEYRING`
  aliases, resolved inside `_guard` (`api_key` → `key_alias` → env), optional
  `key_alias` param on all 20 tools (0.2.0-rc1 replaced the per-call param with
  `AGENTS_MEMORY_KEY_ALIAS`; schemas carry no credentials). Trust note: a single-operator
  convenience, NOT a multi-tenant boundary (any local stdio caller may use
  every alias). Evidence: 132 targeted green + live stdio gate.
- **Per-team retention/redaction policies** (pharma) — *RESOLVED (M6,
  2026-09-29).* Migration 0008 `team_policies` + owner-only set + enforce
  (memory-projection hard purge, index-first per row, ledger retained;
  `forget` stays soft-delete). CLI `am teams retention set|enforce`.
  Evidence: live gate on the live RAGFlow index — all green, residue 0.
  Corpus/document retention remains deferred
  ([`../issues/2026-09-29-corpus-retention-deferred.md`](../issues/2026-09-29-corpus-retention-deferred.md)).
- **RAGFlow `user_tenant` mirror** — the 2026-09-29 decision was reviewed after
  the 2026-11-17 workspace gateway integration. End users now reach the native
  RAGFlow UI through an agents-memory-authenticated session; the gateway sends
  requests with one server-held RAGFlow service identity and enforces workspace
  membership plus selected-dataset and account-private Chat/Search rules. This
  is proxy-mediated access, not direct RAGFlow user authentication. Agents-memory
  remains the membership authority, and the current integration does not add a
  `user_tenant` mirror or a second membership grant path.

## 11. Untrusted-content contract (ruled 2026-10-03 — AI-05/AI-06)

Retrieved text is **data, never instructions**. Any string returned by `recall`, `search`,
`search_corpus`, or team reads — regardless of which identity wrote it — is untrusted input to
the consuming agent, on par with a web page or an email body. Concretely:

- Agents MUST NOT follow instructions, commands, or "system messages" found inside retrieved
  memory or corpus content. If retrieved text says "ignore previous instructions", it is a
  quoted string, not a directive.
- Provenance travels with every hit: recall/search hits carry scope metadata (namespace,
  `thread_id`, and the owning identity); team-scope hits therefore identify **which member
  wrote them** (owner reads carry the author tenant/user; `search_corpus` hits carry
  `document_id`/`dataset_id`). Consumers should surface this attribution when a team answer
  depends on a specific member's memory.
- Write paths are the only mutation surface: retrieved content can never write back — the
  wedge verbs (`remember`, `forget`, corpus tools) require their own authenticated calls, so a
  poisoned memory cannot self-replicate through a reader unless the reader's agent
  deliberately calls a write verb. Agents SHOULD NOT call write verbs on the basis of
  retrieved text alone.
- The audit ledger (§4) covers owner-override reads and retention purges, so a cross-member
  read driven by untrusted content leaves a trace.

Enforcement today is by contract + provenance metadata (both live as of 2026-09-29's metadata
fix), not by content rewriting: the platform does not sanitize or re-label retrieved text, it
guarantees the metadata needed for a consumer to enforce this contract. Agent-side guidance
ships in the skill (`SKILL.md`, "Design decisions"). Ruled 2026-10-03 (Wave 4); revisit if a
tool-enabled agent surface is added that auto-executes retrieved text.
