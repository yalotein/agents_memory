# 13 · User (owner and member)

**Lens:** user
**Score:** **3.6 / 10**
**Bottom line:** The core idea works: you pick a workspace in agents-memory, the team's files open in native RAGFlow through the gateway, and chats stay private to each account. But the team lifecycle around that core fails for both personas. The owner gets no documented way to obtain a first key on the platform deploy. The member cannot see their own account ID, so the owner has nothing to add. This release removed the code that fills and shows the Workbench tools panel, so memory, annotations, Account & keys and invites can no longer be reached in the browser. A member removed from a team keeps reading and writing team memory through a team key on /agent. The docs also give contradictory accounts of whether the gateway blocks RAGFlow's global Agents, Files and settings.

Reviewed `codex/agents-memory-release-2026-11-17` at `0e8de3a`. Every High and Critical finding below was re-checked by an adversarial skeptic; verdicts are in the [findings register](01-findings-register.md).
- [Correction] USER-01 downgraded Critical → High: Confirmed in code. _api_key_identity checks only api_keys.status (SELECT key_hash, tenant, user_id, status), and _resolve_principal's only shared-scope gate is admit_shared. /agent, /prompt-templates (app.py:786-844) and the a2a router (app.py:694) all bind require_agent_principal (admit_shared=True). The api_keys_shared_scope_check trigger (migration 0005) runs only on INSERT/UPDATE of api_keys, and memberships deletion only writes an audit event. Membership is rechecked only in the MCP KeyResolver (server.py:182-191). Downgraded from Critical because exploitation needs a formerly legitimate member who minted a team key while a member, and guide.html:59 discloses the limitation. The owner still cannot revoke those keys.

---

## User review: team owner and invited member

**Scope.** Worktree `/Users/frankji/Projects/Yalotein/am-release` (branch `codex/agents-memory-release-2026-11-17` @ 0e8de3a). I walked two personas, an owner setting up a team space and an invited member, through README, `docs/usage/platform-deployment.md`, `docs/usage/workspaces-and-annotations.md`, the Workbench (`extensions/memory/web/index.html`, `app.js`, `guide.html`), `am` CLI help, the Skill, the gateway and the RAGFlow navbar mod. Everything here comes from reading code plus one targeted pytest run. No servers were started.

**Score: 3.6 / 10.** The core path works: pick a workspace, the shared team dataset opens in native RAGFlow, chats stay private. The steps around it fail for both personas.

### What is good
- `extensions/memory/teams.py:315-357`: last-owner guard on the same connection as the write, plus an audit trigger (migration 0006).
- `extensions/memory/server.py:185-219`: MCP rechecks live membership on every call, and `workspace_id` is a selector, not a grant.
- `web_gateway.py:280-355, 1015`: HttpOnly opaque session cookie, the RAGFlow key never reaches the browser, dataset lists are filtered, and RAGFlow `/login` redirects to `/workbench`.
- `scripts/platform_deploy.py:30-55`: idempotent init, mode 0600, never prints secrets.
- `workspaces-and-annotations.md:34-46`: states its limits plainly (no sign-up, process-local sessions).

### The happy path, step by step
1. **Deploy.** `platform-deployment.md` stops at `status`. Supabase is off by default, so "login and create key" hits `gotrue.py:29` (`SUPABASE_URL not configured`, 500). The UI shows `登录服务暂时不可用…请稍后重试` ("sign-in service temporarily unavailable, retry later"). README's `am keys mint --local` cannot reach Postgres because it has no host port. **Broken (USER-04).**
2. **Enter a workspace.** This needs `RAGFLOW_API_KEY` (`web_gateway.py:283`), but `ragflow-live-tests.md:64` says that key is *deliberately not* in secrets.env, and the deploy doc never says to deploy RAGFlow. **Broken without outside knowledge.**
3. **Create a team.** Works from the chooser (`app.js:398`).
4. **Invite the member.** The owner must type the member's account ID "shown under Account & keys" (`app.js:372`). That screen is unreachable, the Personal card shows only "Personal", and the CLI has no whoami. A typo still succeeds because `teams.add_member` never checks that the account exists. **Dead end (USER-03).**
5. **Member accepts.** The chooser's direct add needs no acceptance. The invite flow exists, but the invitee cannot list pending invites (no `GET /invites`). **Confusing (USER-06).**
6. **Both see shared docs.** Yes, after up to 20 s of polling. **Shared annotations**: no human surface (USER-08). **Shared memory**: unreachable in the browser (USER-02). **Chats**: private by design, nothing is shared. **Agents/Files/settings**: shared across *all* teams on the deployment, while the guide says they are blocked (USER-05).
7. **Owner removes member.** RAGFlow access ends within about 3 s (gateway directory TTL). MCP is correct. HTTP `/agent`, `/prompt-templates` and `/a2a` still accept the removed member's team key (USER-01).
8. **Refresh / restart / second run.** A refresh inside RAGFlow keeps the session. A gateway restart, `up` rebuild or 8 h expiry sends everyone back to the key-paste screen, and the key was shown only once (USER-07). Re-running `init` is safe.

### Findings, worst first
- **USER-01 Critical**: `app.py:224` `if identity.tenant != identity.user and not admit_shared:` is the only shared-scope gate, `/agent` passes `admit_shared=True`, and nothing on that path queries `memberships`. guide.html:59 even admits the team keys survive removal.
- **USER-02 High**: `app.js:171` `byId('workspace-tools').hidden = true;` and nothing ever unhides it. The release deleted `catalog = (await api('/memory/tools')).tools`. `tests/test_memory_web_api.py::test_workbench_renderer_has_no_html_interpretation_sink` **fails** at line 135.
- **USER-03 High**: account-ID dead end. `teams.py:239-260` inserts any `user_id`.
- **USER-04 High**: no first-owner path or RAGFlow prerequisites in the deploy doc.
- **USER-05 High**: `guide.html:108` "The gateway blocks those global APIs" vs `web_gateway.py:864` "pass native RAGFlow operations through by default" and `:878` service-key injection. `platform-deployment.md:29-30` still says "does not inject operator keys".
- **USER-06 Medium**: two membership models, and the invite one can't be completed from the UI.
- **USER-07 Medium**: `web_gateway.py:145` in-process session dict.
- **USER-08 Medium**: annotations need hand-entered character offsets and nothing in RAGFlow displays them.
- **USER-09 Medium**: `README.md:137` "three honest tiers", none of them the team workspace.
- **USER-10 Low**: zh-only strings in English mode (`app.js:435, 470, 268`).
- **USER-11 Low**: a team key in the Workbench gets "Could not verify the agents-memory account" (`web_gateway.py:251`).
- **USER-12 Low**: one-click Remove with no confirmation, and the RAGFlow profile shows the workspace name instead of the person.

### Lead verification
| Lead | Status from this role |
|---|---|
| L4 gateway passthrough | **Confirmed**, and the docs contradict each other on it (guide.html:108 vs web_gateway.py:864/878 vs platform-deployment.md:29). Live check of cross-team canvas visibility left to the coordinator. |
| L5 in-process sessions | **Confirmed**: user impact is that restart, rebuild or the 8 h expiry forces a key re-paste with no self-service re-mint (USER-07). |
| L6 CLI coverage | **Confirmed, plus**: no `whoami` and no invite/accept in the CLI, so the account-ID handoff fails on that surface too. |
| L9 Workbench | **Confirmed and worse**: the whole tools panel is unreachable, not just hand-listed routes (USER-02). The failing test proves it. |
| L10 web dist | **Confirmed**: documented as an `npm ci && npm run build` step, so the Docker build fails without it. |
| New | `tests/test_memory_web_api.py` fails on this branch. The `/agent` team-key membership bypass was not among the leads. |
| L1-L3, L7, L8, L11, L12 | Not re-run by this role. |

### Recommendations
1. Fix USER-01 and add a remove-then-`/agent` test.
2. Restore the Workbench catalog and Tools entry, then rerun the browser e2e.
3. Show the account ID on the Personal card and reject unknown IDs.
4. Ship `platform_deploy.py mint-owner` plus RAGFlow prerequisites, and link them from the README.
5. Make the docs and the gateway agree on RAGFlow global pages. Prefer deny-by-default.
6. Pick one membership model for the pilot.

### The first three minutes, rewritten
1. `python scripts/platform_deploy.py init && up` prints: "Platform up at http://127.0.0.1:18081. RAGFlow: connected (or: not configured, see step X). Run `platform_deploy.py mint-owner --identity alice` to get your first key."
2. Alice opens :18081, pastes her key, and the Personal card shows **"Your account ID: alice [Copy]"**. She types "Research" and clicks **Create team**.
3. Alice sends Bob the deploy URL. Bob gets a key from the operator (or signs in, if Supabase is on), copies **his** ID from his Personal card and sends it to Alice. Alice pastes it into **Add member**. A wrong ID returns "No such account". Bob's chooser shows "Research" within 20 s, and both open the same Files list in RAGFlow. A banner reads "Agents, Files and Models in RAGFlow are shared by everyone on this server".
4. When Alice clicks **Remove** and confirms, Bob's RAGFlow tab, MCP client and `/agent` key all stop working on their next request.

### What this role would do first
Add the live-membership check for shared identities in `_resolve_principal`, revoke team keys in `remove_member`, and add the one test that proves a removed teammate is locked out on every surface. Every other problem here makes the pilot harder to use. This one lets someone the owner removed keep reading the team's memory.

*Not checked: live RAGFlow behavior of the passthrough routes; Supabase-mode account IDs end to end.*
