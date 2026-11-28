# Phase 9: Annotations inside the RAGFlow document viewer

- **Release:** 0.2.3.
- **Goal:** members read, create and delete workspace annotations inside RAGFlow's PDF, text
  and Markdown previewers. The panel uses the 0.2.0 tool surface (`POST /am/v1/tools/*`)
  through the gateway's identity injection. This closes the FEAT-07 remainder (the viewer half;
  the Workbench half shipped in P5-5).
- **Why this order:** this is the smallest overhaul stream: no migration, no new route family,
  and at most 24 changed lines across three vendored previewers. It lands on the P8 acceptance
  oracle and before tenancy, so P10's migration remaps annotation document ids once, against a
  viewer that already depends on them.
- **Depends on phases:**
  - P0: P0-5 (same-origin check, SameSite=Strict cookie), P0-6 (member mode keyed on
    `appConf.workbenchUrl`; the gateway's `conf.json` always sets it).
  - P3: P3-4 (`list_annotations` without `dataset_id`, served from Postgres; `create_annotation`
    verifies the document and fails closed), P3-5 (owner moderation with an in-transaction role
    read, idempotent audited deletes).
  - P4: P4-2 (error envelope with `message_zh`), P4-3 (descriptions of 80 words or fewer),
    P4-4 (canonical annotation tools), P4-5 (`POST /am/v1/tools/{name}` RPC and the `/am/`
    gateway prefix).
  - P5: P5-2 (`GET /workbench/session`, `may_inject_identity`, `X-AM-Workbench: 1`), P5-5
    (Workbench Annotations screen and the `tests/ui` fixtures), P5-8 (`AppConf.workspaceKind`,
    the RAGFlow locale parity test).
  - P6: P6-3 (`tests/test_vendored_ragflow.py`), P6-5 (ledger and notice tests).
  - P8: P8-4 (acceptance documents scenario), P8-13 (acceptance passes gate every tag).
- **Conventions for this phase:**
  - Commands run from the execution-worktree root with the project venv active. `WEB` is
    `ragflow/web`. `$PY` is `.venv/bin/python`.
  - `PYTEST` is `env AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> AGENTS_MEMORY_REQUIRE_DB=1 $PY -m pytest -p no:cacheprovider -q`.
    `<qa dsn>` is a loopback database named `qa` or `test`. Skips do not count as passes.
  - Live stack: the loopback QA Postgres (checked with a DSN `SELECT 1`, never a container or process listing),
    RAGFlow native on :9380 (admin :9381 untouched in this phase), the platform on :8009 and
    the gateway on :18081 serving `ragflow/web/dist`. Credentials come from
    `source scripts/secrets.sh`. Live checks use `$OWNER_KEY` and `$MEMBER_KEY` (personal keys
    of one team's owner and member) and placeholders `<team_id>`, `<doc_id>`; no value is
    printed. Cookie jars live under `/tmp` and are deleted after the check.
  - Every vendored commit adds its own `ragflow/UPSTREAM.md` row under the section
    "### 2026-11 agents-memory viewer annotations (P9)", and every touched code file carries
    the P6-5 notice: `// Added by agents-memory; see ragflow/UPSTREAM.md` for new files,
    `// Modified by agents-memory; see ragflow/UPSTREAM.md` for upstream files (after the
    license header), `/* ... */` in CSS. P6-5's `tests/test_vendored_ragflow.py` checks both.
  - RAGFlow web tests are Jest with a recording `fetch` fake (`test-utils.tsx`) and
    `fireEvent`; `@testing-library/user-event` is not a declared dependency. Keyboard paths
    are covered by Playwright in P9-6.
- **Exit check:**

  ```bash
  (cd ragflow/web && npx jest --no-coverage src/components/am-annotations src/components/document-preview src/locales src/layouts)
  # -> Test Suites: all passed; Tests: 0 failed
  (cd ragflow/web && npx oxlint src/components/am-annotations src/components/document-preview)
  # -> Found 0 warnings and 0 errors.
  (cd ragflow/web && npx tsc --noEmit); echo "tsc=$?"
  # -> tsc=0 (no output before it)
  docker build -f Dockerfile.platform --target web -t am-web:p9 . \
    && docker run --rm am-web:p9 sh -c 'grep -l amAnnotations /src/ragflow/web/dist/assets/*.js | wc -l'
  # -> 1 or more
  $PYTEST extensions/memory/test_annotations_viewer_flags.py tests/test_web_gateway_identity.py tests/test_vendored_ragflow.py
  # -> all passed, 0 failed, 0 skipped
  git diff --numstat v0.2.2 -- ragflow/web/src/components/document-preview/pdf-preview.tsx \
    ragflow/web/src/components/document-preview/txt-preview.tsx \
    ragflow/web/src/components/document-preview/md/index.tsx | awk '{s+=$1+$2} END {print s}'
  # -> 24 or fewer (16 expected: pdf 8, txt 4, md 4)
  wc -l ragflow/web/src/components/am-annotations/* | awk '$2!="total" && $1>500' | wc -l
  # -> 0
  curl -s http://127.0.0.1:18081/conf.json | jq -r .workbenchUrl
  # -> /workbench
  AM_UI_E2E=1 pytest -m e2e tests/ui/test_ragflow_viewer_annotations.py
  # -> 4 passed (PDF create and reload, text re-anchor after reload, delete rules, zh keyboard path)
  bash scripts/acceptance/run.sh --fleet up --require all   # run twice
  # -> last line each time: ACCEPTANCE PASS run=<id> scenarios=8/8 ... residue=0 ...
  ```

## Tasks

### Task P9-1: Annotation rows carry mine and can_delete from one shared predicate
**Findings:** none of its own; it supplies the permission data for FEAT-07 (closed in P9-6).
**Depends on:** P3-4, P3-5, P4-3, P4-4

**Files:**
- Modify: `extensions/memory/annotations.py`:
  - add the module constant `CAN_DELETE_SQL`;
  - `list_annotations` (P3-4 signature) aliases the table `a` and selects `mine` and
    `can_delete`, both mapped to `bool` in each row;
  - the `_validate_locator` docstring (`0e8de3a` :41-47): text offsets are hints into the text
    as the viewer renders it (UTF-16 code units, as the browser counts them), PDF notes store
    `page` and normalized `rects` only, and the quote is authoritative. Validation is unchanged.
- Modify: `extensions/memory/server_tools_annotations.py`. `list_annotations` passes the two
  fields through unchanged (no code change if it already returns the domain rows). The locator
  sentence of the `create_annotation` description becomes: "locator: optional; a 1-based page,
  normalized page rectangles, or zero-based text offsets used as hints. Always pass the verbatim
  quote; the viewer anchors by quote first." The description stays at 80 words or fewer
  (P4-3's schema test).
- Modify: `docs/usage/workspaces-and-annotations.md` ("Locator format", `0e8de3a` :83-89):
  the quote is authoritative, offsets are UTF-16 hints, PDF notes keep page and rectangles, and
  list rows carry `mine` and `can_delete`.
- Test: `extensions/memory/test_annotations_viewer_flags.py` (create)

**Interfaces:**
- Consumes:
  - P3-4 `annotations.list_annotations(conn, identity, *, document_id: str | None = None, limit: int = 100) -> dict`
  - P3-5 `annotations.delete_annotation(conn, identity, *, annotation_id: str) -> {"annotation_id", "deleted": bool, "already_deleted": bool, "owner_override": bool}`
  - P4-4 MCP `list_annotations(document_id: str | None = None, limit: int = 50, workspace_id=None) -> dict`
  - P1-1 test support: `_seed_team`, `_seed_membership`, `_new_team_tenant`,
    `_seed_two_member_team`, `_remove_membership`, `_tool_fns`, `_StubIndex`, `_is_error`
- Produces:
  - `annotations.CAN_DELETE_SQL: str`, a boolean SQL expression over alias `a` with bind `:me`:

    ```sql
    (a.author_user_id = :me
     OR (a.visibility = 'team' AND EXISTS (
           SELECT 1 FROM agents_memory.memberships m
           WHERE m.tenant = a.tenant AND m.user_id = :me AND m.role = 'owner')))
    ```
  - Every `list_annotations` row (domain, MCP, `/am/v1/tools/list_annotations`) gains
    `mine: bool` (`a.author_user_id = :me`) and `can_delete: bool`. Output fields only; no input
    changes.

- [x] **Step 1: Write the failing test**

```python
# extensions/memory/test_annotations_viewer_flags.py
import sqlalchemy as sa
from extensions.auth.apikey import Identity
from extensions.memory import annotations
from extensions.memory.errors import MemoryError
from extensions.memory.server import build_server
from extensions.memory._server_test_support import (
    requires_db,
    _seed_team,
    _seed_membership,
    _new_team_tenant,
    _seed_two_member_team,
    _remove_membership,
    _tool_fns,
    _StubIndex,
    _is_error,
)

pytestmark = requires_db
OWNER, MEMBER = "u-owner-p9", "u-member-p9"


def _team(conn):
    t = _new_team_tenant()
    _seed_team(conn, t)
    _seed_membership(conn, t, OWNER, "owner")
    _seed_membership(conn, t, MEMBER)
    return Identity(t, OWNER), Identity(t, MEMBER)


def _new(conn, who, vis):
    return annotations.create_annotation(
        conn, who, dataset_id="ds", document_id="doc-1", body=vis, visibility=vis
    )["annotation_id"]


def _rows(conn, who):
    return {
        r["annotation_id"]: r
        for r in annotations.list_annotations(conn, who, document_id="doc-1")["annotations"]
    }


def test_rows_flag_mine_and_can_delete(conn):
    owner, member = _team(conn)
    m_team, m_priv, o_team = (
        _new(conn, member, "team"),
        _new(conn, member, "private"),
        _new(conn, owner, "team"),
    )
    o, m = _rows(conn, owner), _rows(conn, member)
    assert m_priv not in o
    assert (o[m_team]["mine"], o[m_team]["can_delete"]) == (False, True)
    assert (o[o_team]["mine"], o[o_team]["can_delete"]) == (True, True)
    assert (m[o_team]["mine"], m[o_team]["can_delete"]) == (False, False)
    assert (m[m_priv]["mine"], m[m_priv]["can_delete"]) == (True, True)


def test_can_delete_matches_delete_outcome(conn):
    owner, member = _team(conn)
    for who in (owner, member):
        for vis in ("team", "private"):
            _new(conn, who, vis)
    for caller in (owner, member):
        for aid, row in _rows(conn, caller).items():
            sp = conn.begin_nested()
            try:
                ok = annotations.delete_annotation(conn, caller, annotation_id=aid)["deleted"]
            except MemoryError:
                ok = False
            sp.rollback()
            assert ok is row["can_delete"], (caller.user, row["visibility"], row["mine"])


def test_demoted_owner_loses_can_delete(conn):
    owner, member = _team(conn)
    aid = _new(conn, member, "team")
    conn.execute(
        sa.text(
            "UPDATE agents_memory.memberships SET role='member' WHERE tenant=:t AND user_id=:u"
        ),
        {"t": owner.tenant, "u": OWNER},
    )
    assert _rows(conn, owner)[aid]["can_delete"] is False


def test_personal_rows_are_mine_and_deletable(conn):
    me = Identity("u-solo-p9", "u-solo-p9")
    annotations.create_annotation(conn, me, dataset_id="ds", document_id="doc-1", body="x")
    (row,) = _rows(conn, me).values()
    assert (row["mine"], row["can_delete"]) == (True, True)


def test_tool_rows_carry_flags_and_removed_member_gets_nothing(conn, repo):
    team, a, _b, key_a, _key_b = _seed_two_member_team(conn)
    aid = _new(conn, Identity(team, a), "team")
    tools = _tool_fns(build_server(repo=repo, index=_StubIndex()))
    (row,) = tools["list_annotations"](document_id="doc-1", api_key=key_a)["annotations"]
    assert (row["mine"], row["can_delete"]) == (True, True)
    _remove_membership(conn, team, a)
    assert _is_error(
        tools["list_annotations"](document_id="doc-1", api_key=key_a), "WORKSPACE_NOT_AVAILABLE"
    )
    assert _is_error(
        tools["delete_annotation"](annotation_id=aid, api_key=key_a), "WORKSPACE_NOT_AVAILABLE"
    )
```

- [x] **Step 2: Run it to verify it fails.** `$PYTEST extensions/memory/test_annotations_viewer_flags.py`.
  Expected: `KeyError: 'mine'` in the first four tests and in the tool test; the removed-member
  asserts are not reached. If the QA DSN is unset the run errors under `REQUIRE_DB=1`.
- [x] **Step 3: Implement.**
  - `CAN_DELETE_SQL` as above. The list SELECT reads `FROM agents_memory.document_annotations a`,
    adds `(a.author_user_id = :me) AS mine` and `{CAN_DELETE_SQL} AS can_delete`, binds
    `me = identity.user`, and maps both to `bool`.
  - `delete_annotation` keeps P3-5's `SELECT ... FOR UPDATE` plus the in-transaction
    `role ... FOR SHARE` read; the test above pins that the two rules agree.
  - The docstring and the description sentence as listed.
- [x] **Step 4: Run to verify it passes.**
  `$PYTEST extensions/memory/test_annotations_viewer_flags.py extensions/memory/test_annotations.py extensions/memory/test_annotations_moderation.py extensions/memory/test_server_annotations.py extensions/memory/test_server_schema.py`
  -> 0 failed. `ruff check extensions/memory` is clean, and `wc -l extensions/memory/annotations.py`
  is 500 or fewer.
- [x] **Step 5: Live check.** Restart the platform on :8009, then:

  ```bash
  curl -s -X POST http://127.0.0.1:8009/am/v1/tools/list_annotations \
    -H "Authorization: Bearer $OWNER_KEY" -H 'Content-Type: application/json' \
    -d '{"workspace_id":"<team_id>","document_id":"<doc_id>"}' \
    | jq '[.annotations[] | has("mine") and has("can_delete")] | all'
  # -> true
  ```
- [x] **Step 6: Commit.** `git add extensions/memory/annotations.py extensions/memory/server_tools_annotations.py extensions/memory/test_annotations_viewer_flags.py docs/usage/workspaces-and-annotations.md && git commit -m "feat(memory): annotation rows carry mine and can_delete from one shared predicate"`

### Task P9-2: Quote-anchored locator math
**Findings:** none of its own; FEAT-07 drift survival.
**Depends on:** P6-5

**Files:**
- Create: `ragflow/web/src/components/am-annotations/anchor.ts` (pure functions, no React)
- Create: `ragflow/web/src/components/am-annotations/anchor.test.ts`
- Modify: `ragflow/UPSTREAM.md` (open the section "### 2026-11 agents-memory viewer annotations
  (P9)"; one row per new file, task P9-2, date, "added; not imported by upstream code yet")

**Interfaces:**
- Consumes: `ScaledPosition`, `Scaled` types from `react-pdf-highlighter@7.0.0`
  (`{x1, y1, x2, y2, width, height, pageNumber?}`).
- Produces:

```ts
export type Rect = { x: number; y: number; width: number; height: number };
export type Locator = { page?: number; start_offset?: number; end_offset?: number; rects?: Rect[] };
export const MAX_QUOTE = 8000;   // UTF-16 units; stricter than the server's code-point limit
export const MAX_RECTS = 50;     // the server's limit
export function documentIdFromPreviewUrl(url: string): string | null;   // ^/api/v1/documents/([^/?#]+)/preview$
export function pdfLocator(pos: ScaledPosition): { page: number; rects: Rect[] } | null;
export function toScaledPosition(loc: Locator): ScaledPosition | null;  // null without page and rects
export function offsetsFromRange(root: Node, range: Range): { start: number; end: number } | null;
export function rangeFromOffsets(root: Node, start: number, end: number): Range | null;
export function resolveTextAnchor(text: string,
  a: { quote?: string | null; start_offset?: number; end_offset?: number }): { start: number; end: number } | null;
```

- [x] **Step 1: Write the failing test**

```ts
// Added by agents-memory; see ragflow/UPSTREAM.md
import { documentIdFromPreviewUrl, MAX_RECTS, offsetsFromRange, pdfLocator, rangeFromOffsets,
  resolveTextAnchor, toScaledPosition } from './anchor';
const S = (x1: number, y1: number, x2: number, y2: number, pageNumber = 1) =>
  ({ x1, y1, x2, y2, width: 600, height: 800, pageNumber });

test('pdf rects are normalized, clamped, and carry no offsets', () => {
  const loc = pdfLocator({ pageNumber: 1, boundingRect: S(60, 80, 650, 100), rects: [S(60, 80, 300, 100), S(590, 0, 650, 10)] });
  expect(loc).toEqual({ page: 1, rects: [{ x: 0.1, y: 0.1, width: 0.4, height: 0.025 },
                                         { x: 590 / 600, y: 0, width: 10 / 600, height: 10 / 800 }] });
  expect(loc).not.toHaveProperty('start_offset');
});
test('a selection spanning pages is refused', () => {
  expect(pdfLocator({ pageNumber: 1, boundingRect: S(0, 0, 10, 10), rects: [S(0, 0, 10, 10, 1), S(0, 0, 10, 10, 2)] })).toBeNull();
});
test('zero-size rects drop and more than 50 collapse to the bounding rect', () => {
  const many = Array.from({ length: MAX_RECTS + 1 }, (_, i) => S(0, i, 60, i + 8));
  expect(pdfLocator({ pageNumber: 1, boundingRect: S(0, 0, 60, 58), rects: many })!.rects).toEqual([{ x: 0, y: 0, width: 0.1, height: 58 / 800 }]);
  expect(pdfLocator({ pageNumber: 1, boundingRect: S(5, 5, 5, 9), rects: [S(5, 5, 5, 9)] })!.rects).toEqual([]);
});
test('stored rects round-trip to a unit-size ScaledPosition', () => {
  const pos = toScaledPosition({ page: 2, rects: [{ x: 0.1, y: 0.2, width: 0.3, height: 0.05 }] })!;
  expect(pos.pageNumber).toBe(2);
  expect(pos.rects[0]).toMatchObject({ x1: 0.1, y1: 0.2, x2: 0.4, y2: 0.25, width: 1, height: 1, pageNumber: 2 });
  expect(toScaledPosition({ page: 2 })).toBeNull();
});
test('quote wins over drifted offsets and picks the nearest occurrence', () => {
  expect(resolveTextAnchor('alpha beta gamma beta', { quote: 'beta', start_offset: 17, end_offset: 21 })).toEqual({ start: 17, end: 21 });
  expect(resolveTextAnchor('xx alpha beta gamma beta', { quote: 'beta', start_offset: 6, end_offset: 10 })).toEqual({ start: 9, end: 13 });
  expect(resolveTextAnchor('alpha', { quote: 'delta', start_offset: 0, end_offset: 5 })).toBeNull();
  expect(resolveTextAnchor('alpha', { start_offset: 0, end_offset: 5 })).toEqual({ start: 0, end: 5 });
  expect(resolveTextAnchor('alpha', { start_offset: 2, end_offset: 9 })).toBeNull();
});
test('offsets are UTF-16 units', () => {
  expect(resolveTextAnchor('\u{1D7D8} note', { quote: 'note' })).toEqual({ start: 3, end: 7 });
});
test('DOM offsets round-trip across text nodes', () => {
  const root = document.createElement('div'); root.innerHTML = '<p>alpha <b>beta</b></p><p> gamma</p>';
  const r = rangeFromOffsets(root, 6, 16)!;
  expect(r.toString()).toBe('beta gamma'); expect(offsetsFromRange(root, r)).toEqual({ start: 6, end: 16 });
});
test('only RAGFlow document preview URLs enable the feature', () => {
  expect(documentIdFromPreviewUrl('/api/v1/documents/abc/preview')).toBe('abc');
  expect(documentIdFromPreviewUrl('/api/v1/files/abc')).toBeNull();
  expect(documentIdFromPreviewUrl('/api/v1/documents/abc/preview?x=1')).toBeNull();
});
```

- [x] **Step 2: Run it to verify it fails.** `cd ragflow/web && npx jest --no-coverage src/components/am-annotations/anchor.test.ts`.
  Expected: `Cannot find module './anchor'`.
- [x] **Step 3: Implement** `anchor.ts` with the notice on line 1:
  - `pdfLocator`: null if any rect's `pageNumber` differs from `pos.pageNumber`; per rect clamp
    `x1/width`, `x2/width`, `y1/height`, `y2/height` to 0..1, then `width = x2c - x1c` and
    `height = y2c - y1c` (so `x + width <= 1` within the server tolerance); drop sizes `<= 0`;
    more than `MAX_RECTS` collapse to the normalized bounding rect with the comment
    `// shortcut: one bounding rect above 50 rects; store per-line rects if long PDF quotes need them`.
  - `toScaledPosition`: rects become `{x1: x, y1: y, x2: x + width, y2: y + height, width: 1, height: 1, pageNumber}`;
    the bounding rect is their union. react-pdf-highlighter scales unit rects exactly
    (`dist/lib/coordinates.js`).
  - `resolveTextAnchor`: the stored offsets if `text.slice(start, end) === quote`; otherwise the
    `indexOf` occurrence of the quote nearest the stored `start_offset` (first occurrence when
    there is none); otherwise, only when no quote is stored, the offsets if they are in bounds;
    otherwise null.
  - `offsetsFromRange` / `rangeFromOffsets`: a `TreeWalker(NodeFilter.SHOW_TEXT)` walk; the
    start offset is the length of `Range(root start, range start).toString()`.
- [x] **Step 4: Run to verify it passes.** `npx jest --no-coverage src/components/am-annotations/anchor.test.ts && npx oxlint src/components/am-annotations`
  -> 8 passed, 0 warnings. From the repo root, `$PYTEST tests/test_vendored_ragflow.py -k "ledgered or notice"` -> passed.
- [x] **Step 5: Live check.** None at runtime: nothing imports `anchor.ts` yet. `(cd ragflow/web && npx tsc --noEmit)` exits 0.
- [x] **Step 6: Commit.** `git add ragflow/web/src/components/am-annotations/anchor.ts ragflow/web/src/components/am-annotations/anchor.test.ts ragflow/UPSTREAM.md && git commit -m "feat(ragflow-web): quote-anchored locator math for viewer annotations"`

### Task P9-3: Annotation client, panel and bilingual keys
**Findings:** none of its own; it adds the RAGFlow-viewer surface that USER-08 names (USER-08 closes at P5-5, which ships its register fix), and the CRIT-05 residue (the panel
lists notes when the file fails; a degraded create keeps the draft).
**Depends on:** P9-1, P9-2, P5-2, P5-8, P0-5, P0-6, P4-2

**Files:**
- Create in `ragflow/web/src/components/am-annotations/`:
  - `api.ts` (transport, context, react-query hooks, error text)
  - `selection-popover.tsx` (Annotate button and the comment form for a fresh selection)
  - `annotation-panel.tsx` (toggle, list, New annotation form, delete dialog, live regions)
  - `am-annotations.css` (panel layout; `::highlight(am-annotation)` with a `.dark` variant)
  - `index.ts` (re-exports `AnnotationPanel`, `SelectionPopover`, `useAmContext`, `amTool`, `AmError`)
  - `test-utils.tsx` (test-only helpers; never imported by product code)
  - `annotation-panel.test.tsx`
- Modify: `ragflow/web/src/locales/en.ts`, `zh.ts`, `zh-traditional.ts` (static
  `translation.amAnnotations` keys below; one notice line each is already present from P6-5)
- Modify: `ragflow/web/src/locales/__tests__/agents-memory-keys.test.ts` (P5-8; `KEYS` gains
  every `amAnnotations.*` key)
- Modify: `ragflow/UPSTREAM.md` (rows for each file above)
- Modify: `tests/test_web_gateway_identity.py` (one row pinning the annotation tools)

**Interfaces:**
- Consumes:
  - P5-2 `GET /workbench/session` -> 200 `{workspace_id, workspace_name, dataset_id, expires_at, language}`,
    401 `NO_SESSION`, 404 `WORKSPACE_NOT_AVAILABLE`; `may_inject_identity(method, url_path, headers) -> bool`
    with `IDENTITY_PATH_RE` matching `tools/[a-z_]+`.
  - P5-8 `AppConf {appName, workbenchUrl?, workspaceName?, workspaceKind?: 'personal' | 'team'}`
    via `useFetchAppConf()`.
  - P4-5 `POST /am/v1/tools/{name}`; P4-2 envelope `{error: {code, message, message_zh, request_id, details}}`
    and warnings `{code, message, message_zh}`.
  - P9-1 rows; P3-5 delete result `{annotation_id, deleted, already_deleted, owner_override}`.
  - P9-2 `Locator`, `documentIdFromPreviewUrl`, `MAX_QUOTE`.
- Produces:

```ts
export const AM_TOOLS = '/am/v1/tools/';
export class AmError extends Error { code: string; status: number; messageZh?: string }
export type AnnotationRow = { annotation_id: string; author_user_id: string; document_id: string;
  quote: string | null; body: string | null; locator: Locator; visibility: 'private' | 'team';
  created_at: string; updated_at: string; mine: boolean; can_delete?: boolean };
export type AmContext = { workspaceId: string; workspaceKind: 'personal' | 'team'; documentId: string };
export type Draft = { quote: string; locator: Locator; comment: string; visibility: 'private' | 'team' };
export async function amTool<T>(name: string, args: Record<string, unknown>): Promise<T>;
export function useAmContext(previewUrl: string): AmContext | null;
export function useDocumentAnnotations(ctx: AmContext | null): UseQueryResult<AnnotationRow[], AmError>;
export function useCreateAnnotation(ctx: AmContext | null): UseMutationResult<AnnotationRow | { warnings: unknown[] }, AmError, Draft>;
export function useDeleteAnnotation(ctx: AmContext | null): UseMutationResult<{ deleted: boolean; already_deleted: boolean }, AmError, string>;
export function errorText(err: unknown, lng: string, t: TFunction): string;
export function SelectionPopover(props: { ctx: AmContext; draft: Draft; onDraft(d: Draft): void; onDone(saved: boolean): void }): JSX.Element;
export function AnnotationPanel(props: { ctx: AmContext; isPdf: boolean; draft: Draft | null; onDraft(d: Draft | null): void;
  unresolvedIds: ReadonlySet<string>; onShow(row: AnnotationRow): void }): JSX.Element;
```

Behavior (binding):
- **Transport.** `amTool` is a plain same-origin `fetch(AM_TOOLS + name, {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-AM-Workbench': '1'}, body})`.
  It never sends `Authorization`, so RAGFlow's bearer never reaches the platform; the gateway
  injects the session credential (P5-2). A non-JSON body, `!res.ok`, or a body with `error`
  throws `AmError(code ?? 'http_' + status, message, status)` with `messageZh` from
  `message_zh`. No new allowlist: P5-2's `IDENTITY_PATH_RE` already covers the three tools.
- **When it turns on.** All of: `appConf.workbenchUrl` is set (P0-6 flag, injected by the
  gateway so it survives a dist rebuild); `documentIdFromPreviewUrl(url)` is non-null; and
  `GET /workbench/session` returned 200. Otherwise the component renders nothing and makes no
  `/am/` or `/workbench/` call (an upstream deployment without the gateway is unchanged).
- **Context.** The session is read once per mount: the query key carries a per-mount id,
  `gcTime: 0`, `retry: false`, `refetchOnWindowFocus: false`, no interval. `workspaceKind`
  comes from `appConf.workspaceKind`. The workspace stays paired with the document whose
  preview the gateway just authorized; P3-4's fail-closed document check on create is the
  backstop for a race.
- **List.** Key `['amAnnotations', workspaceId, documentId]`; args `{workspace_id, document_id, limit: 200}`;
  `refetchInterval: (q) => (q.state.error ? false : 15000)`, `refetchIntervalInBackground: false`,
  `refetchOnWindowFocus: true` (the app default is false), `retry: (n, e) => !(e instanceof AmError && e.status < 500) && n < 2`.
  On a 401, 403 or 404, `queryClient.removeQueries` for that key, polling stops, and the panel
  shows `loadFailed` with no rows. Rows render as text only.
- **Create.** Args `{workspace_id, document_id, quote, body, locator, visibility}`. Saved only
  when the result has `annotation_id`; a result with a warning and no id keeps the draft and
  shows `notSaved` with the warning text. In a personal workspace, visibility is `private` and
  the control is hidden; in a team workspace it defaults to `team`.
- **Delete.** Shown only when `row.can_delete === true` (an older server without the field
  hides it). A Radix `AlertDialog` with focus on Cancel; `deleteBody` for own rows,
  `deleteOthersBody` for a moderation delete. `already_deleted` counts as success.
- **Errors** show `messageZh` when the active language starts with `zh`, else `message`; a
  non-JSON or network failure shows `unavailable`. No client error dictionary.
- **Accessibility.** The toggle is a button with `aria-expanded`; the panel is
  `<aside role="region" aria-label=…>` at the right edge, `z-10`; a `role="status"` region
  announces saves and deletes, a `role="alert"` region carries failures; New annotation is
  prefilled from `draft` and announces `restored` when a draft was recovered.

| Key (`amAnnotations.`) | en.ts | zh.ts | zh-traditional.ts |
|---|---|---|---|
| `toggle` / `annotate` / `new` | Annotations / Annotate / New annotation | 批注 / 添加批注 / 新建批注 | 批註 / 新增批註 / 新增批註 |
| `quote` / `comment` / `visibility` | Quoted text / Comment / Visibility | 引用文本 / 评论 / 可见范围 | 引用文字 / 評論 / 可見範圍 |
| `private` / `team` | Only me / Team members | 仅自己 / 团队成员 | 僅自己 / 團隊成員 |
| `save` / `cancel` / `delete` | Save / Cancel / Delete… | 保存 / 取消 / 删除… | 儲存 / 取消 / 刪除… |
| `deleteTitle` / `deleteBody` | Delete this annotation? / Irreversible. | 删除这条批注？ / 不可撤销。 | 刪除這條批註？ / 無法復原。 |
| `deleteOthersBody` | Irreversible. You are deleting a teammate's annotation; the audit log records who deleted it. | 不可撤销。你正在删除团队成员的批注，审计日志会记录删除人。 | 無法復原。你正在刪除團隊成員的批註，稽核日誌會記錄刪除者。 |
| `empty` / `loadFailed` | No annotations yet. / Could not load annotations | 暂无批注。 / 无法加载批注 | 尚無批註。 / 無法載入批註 |
| `notFound` | This passage is no longer found in the file | 文件中已找不到这段文字 | 檔案中已找不到這段文字 |
| `page` / `showInDocument` / `showingPage` | Page {{page}} / Show in document / Showing page {{page}} | 第 {{page}} 页 / 在文档中显示 / 正在显示第 {{page}} 页 | 第 {{page}} 頁 / 在文件中顯示 / 正在顯示第 {{page}} 頁 |
| `onePageOnly` / `tooLong` | Select text on one page at a time. / The selection is too long to quote (8,000 characters at most). | 每次只能选择同一页上的文字。 / 所选内容过长，最多可引用 8,000 个字符。 | 每次只能選取同一頁上的文字。 / 所選內容過長，最多可引用 8,000 個字元。 |
| `saved` / `deleted` / `restored` | Annotation saved / Annotation deleted / Draft restored | 批注已保存 / 批注已删除 / 已恢复草稿 | 批註已儲存 / 批註已刪除 / 已恢復草稿 |
| `notSaved` / `unavailable` | Not saved: {{reason}} Your text is kept. / The annotation service is unavailable. | 未保存：{{reason}} 已保留你输入的内容。 / 批注服务不可用。 | 未儲存：{{reason}} 已保留你輸入的內容。 / 批註服務無法使用。 |
| `you` / `teammate` | You / Teammate | 你 / 队友 | 你 / 隊友 |

- [x] **Step 1: Write the failing test**

```tsx
// Added by agents-memory; see ragflow/UPSTREAM.md
// annotation-panel.test.tsx
import { act, fireEvent, screen } from '@testing-library/react';
import type { AppConf } from '@/hooks/logic-hooks';
import { flush, installFetch, lastBody, openPanel, renderPanel, row, setLang } from './test-utils';
let mockConf: AppConf;
jest.mock('@/hooks/logic-hooks', () => ({ ...jest.requireActual('@/hooks/logic-hooks'), useFetchAppConf: () => mockConf }));
beforeEach(async () => { jest.useFakeTimers(); await setLang('en');
  mockConf = { appName: 'RAGFlow', workbenchUrl: '/workbench', workspaceKind: 'team' }; });

test('inert without workbenchUrl or outside a document preview URL', async () => {
  const f = installFetch({ list: [] });
  mockConf = { appName: 'RAGFlow' }; renderPanel('/api/v1/documents/doc-1/preview'); await flush();
  mockConf = { appName: 'RAGFlow', workbenchUrl: '/workbench' }; renderPanel('/api/v1/files/doc-1'); await flush();
  expect(f.calls).toEqual([]); expect(screen.queryByRole('region')).toBeNull();
});
test('every call is same-origin with the workbench header and no Authorization', async () => {
  const f = installFetch({ list: [row()] }); await openPanel();
  for (const c of f.calls.filter((c) => c.url.startsWith('/am/v1/tools/'))) {
    expect(c.init.credentials).toBe('same-origin');
    expect(c.init.headers).toMatchObject({ 'X-AM-Workbench': '1' }); expect(c.init.headers).not.toHaveProperty('Authorization');
  }
});
test('rows render as text and the toggle is labelled in zh', async () => {
  installFetch({ list: [row({ body: '<b>x</b>' })] }); await setLang('zh-Hans'); await openPanel();
  expect(screen.getByRole('button', { name: /批注/ })).toHaveAttribute('aria-expanded', 'true');
  expect(screen.getByText('<b>x</b>')).toBeInTheDocument();
});
test('Delete appears only for can_delete true; moderation dialog focuses Cancel', async () => {
  installFetch({ list: [row({ annotation_id: 'a1', mine: false, can_delete: true }), row({ annotation_id: 'a2', mine: false, can_delete: false }),
                        row({ annotation_id: 'a3', mine: true, can_delete: undefined })] });
  await openPanel();
  expect(screen.getAllByRole('button', { name: 'Delete…' })).toHaveLength(1);
  fireEvent.click(screen.getByRole('button', { name: 'Delete…' }));
  expect(screen.getByRole('alertdialog')).toHaveTextContent("You are deleting a teammate's annotation");
  expect(document.activeElement).toHaveTextContent('Cancel');
});
test('a degraded create keeps the draft and shows the reason', async () => {
  const f = installFetch({ list: [], create: { workspace_id: 'team_a', degraded: true,
    warnings: [{ code: 'RAGFLOW_UNAVAILABLE', message: 'RAGFlow is unavailable.', message_zh: 'RAGFlow 暂不可用。' }] } });
  await openPanel(); fireEvent.click(screen.getByRole('button', { name: 'New annotation' }));
  fireEvent.change(screen.getByLabelText('Comment'), { target: { value: 'keep me' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' })); await flush();
  expect(screen.getByRole('alert')).toHaveTextContent('Not saved: RAGFlow is unavailable.');
  expect(screen.getByLabelText('Comment')).toHaveValue('keep me');
  expect(lastBody(f.calls, 'create_annotation').visibility).toBe('team');
});
test('a personal workspace sends private and hides the visibility control', async () => {
  mockConf = { ...mockConf, workspaceKind: 'personal' }; const f = installFetch({ list: [], create: row() });
  await openPanel(); fireEvent.click(screen.getByRole('button', { name: 'New annotation' }));
  expect(screen.queryByLabelText('Visibility')).toBeNull();
  fireEvent.change(screen.getByLabelText('Comment'), { target: { value: 'x' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' })); await flush();
  expect(lastBody(f.calls, 'create_annotation').visibility).toBe('private');
});
test('errors show message_zh in zh', async () => {
  installFetch({ list: [], createError: [404, { error: { code: 'NOT_FOUND', message: 'Not found.', message_zh: '未找到。' } }] });
  await setLang('zh-Hans'); await openPanel(); fireEvent.click(screen.getByRole('button', { name: '新建批注' }));
  fireEvent.change(screen.getByLabelText('评论'), { target: { value: 'x' } });
  fireEvent.click(screen.getByRole('button', { name: '保存' })); await flush();
  expect(screen.getByRole('alert')).toHaveTextContent('未找到。');
});
test('membership loss clears cached rows and stops polling', async () => {
  const f = installFetch({ list: [row({ body: 'secret' })] });
  await openPanel(); expect(screen.getByText('secret')).toBeInTheDocument();
  f.failList(404, { error: { code: 'WORKSPACE_NOT_AVAILABLE', message: 'Workspace not available.', message_zh: '空间不可用。' } });
  await act(() => jest.advanceTimersByTimeAsync(15000));
  expect(screen.queryByText('secret')).toBeNull(); expect(screen.getByText('Could not load annotations')).toBeInTheDocument();
  const n = f.calls.length; await act(() => jest.advanceTimersByTimeAsync(30000)); expect(f.calls.length).toBe(n);
});
test('the session is read once per mount and list keys keep that workspace', async () => {
  const f = installFetch({ list: [] }); renderPanel('/api/v1/documents/doc-1/preview'); await flush();
  f.setActive('team_b'); await act(() => jest.advanceTimersByTimeAsync(15000));
  expect(f.calls.filter((c) => c.url === '/workbench/session')).toHaveLength(1);
  expect(lastBody(f.calls, 'list_annotations').workspace_id).toBe('team_a');
});
```

```python
# tests/test_web_gateway_identity.py (appended)
@pytest.mark.parametrize("tool", ["list_annotations", "create_annotation", "delete_annotation"])
def test_viewer_annotation_tools_get_the_session_identity_only_with_the_header(tool):
    path = f"/am/v1/tools/{tool}"
    assert may_inject_identity("POST", path, {"x-am-workbench": "1"}) is True
    assert may_inject_identity("POST", path, {}) is False
    assert (
        may_inject_identity("POST", path, {"x-am-workbench": "1", "authorization": "Bearer caller"})
        is False
    )
```

  The P5-8 locale test gains the 29 `amAnnotations.*` keys in its `KEYS` list.
- [x] **Step 2: Run it to verify it fails.** `cd ragflow/web && npx jest --no-coverage src/components/am-annotations src/locales`.
  Expected: `Cannot find module './test-utils'` and the locale test reports
  `amAnnotations.toggle` undefined in all three locales. `$PYTEST tests/test_web_gateway_identity.py -k viewer_annotation`
  passes on arrival: it pins P5-2's existing allowlist so a later edit cannot drop these tools.
- [x] **Step 3: Implement** the files and behavior above.
  - `test-utils.tsx`: `installFetch({list, create?, createError?, del?})` replaces
    `globalThis.fetch` with a recorder answering `/workbench/session` (`team_a` until
    `setActive`) and `/am/v1/tools/*`, returning `{calls, failList(status, body), setActive(ws)}`;
    `row(overrides)`, `wrapper` (fresh `QueryClient` with `retry: false` defaults overridden
    per query by the hooks), `renderPanel(url)`, `openPanel()`, `flush()`,
    `lastBody(calls, tool)`, `setLang(lng)` (via `changeLanguageAsync` from
    `@/locales/config`), `selectText(el, text)`, `pos(page, rects)`.
  - `am-annotations.css` is imported by `annotation-panel.tsx`; Jest maps CSS to the style mock.
  - Every new file starts with the notice; each file stays at 500 lines or fewer
    (`annotation-panel.tsx` about 220, `api.ts` about 150).
  - `ragflow/UPSTREAM.md` gains one row per new file and per locale edit ("static
    `amAnnotations` keys for the viewer annotation panel; upstream behavior unchanged").
- [x] **Step 4: Run to verify it passes.** `cd ragflow/web && npx jest --no-coverage src/components/am-annotations src/locales && npx oxlint src/components/am-annotations && npx tsc --noEmit`
  -> all passed, 0 warnings, exit 0. Then `$PYTEST tests/test_web_gateway_identity.py tests/test_vendored_ragflow.py` -> 0 failed.
- [x] **Step 5: Live check.** Gateway on :18081 against the platform on :8009:

  ```bash
  J=$(mktemp); trap 'rm -f "$J"' EXIT
  curl -s -c "$J" -o /dev/null -w '%{http_code}\n' -X PUT http://127.0.0.1:18081/workbench/session \
    -H "Authorization: Bearer $MEMBER_KEY" -H 'Content-Type: application/json' -H 'Origin: http://127.0.0.1:18081' \
    -d '{"workspace_id":"<team_id>"}'                                                   # -> 200
  curl -s -b "$J" -X POST http://127.0.0.1:18081/am/v1/tools/list_annotations -H 'X-AM-Workbench: 1' \
    -H 'Origin: http://127.0.0.1:18081' -H 'Content-Type: application/json' \
    -d '{"workspace_id":"<team_id>","document_id":"<doc_id>"}' | jq '.annotations | length'   # -> a number
  curl -s -b "$J" -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:18081/am/v1/tools/create_annotation \
    -H 'X-AM-Workbench: 1' -H 'Origin: http://evil.test' -H 'Content-Type: application/json' \
    -d '{"workspace_id":"<team_id>","document_id":"<doc_id>","body":"x"}'               # -> 403
  curl -s -b "$J" -X POST http://127.0.0.1:18081/am/v1/tools/list_annotations -H 'Origin: http://127.0.0.1:18081' \
    -H 'Content-Type: application/json' -d '{"workspace_id":"<team_id>"}' | jq -r .error.code   # -> UNAUTHORIZED
  ```
- [x] **Step 6: Commit.** `git add ragflow/web/src/components/am-annotations ragflow/web/src/locales/en.ts ragflow/web/src/locales/zh.ts ragflow/web/src/locales/zh-traditional.ts ragflow/web/src/locales/__tests__/agents-memory-keys.test.ts ragflow/UPSTREAM.md tests/test_web_gateway_identity.py && git commit -m "feat(ragflow-web): viewer annotation panel over the same-origin tool surface, EN/ZH keys"`

### Task P9-4: PDF previewer hook
**Findings:** none of its own; FEAT-07 (PDF).
**Depends on:** P9-3, P3-4

**Files:**
- Create: `ragflow/web/src/components/am-annotations/use-pdf-annotations.tsx`
- Create: `ragflow/web/src/components/am-annotations/use-pdf-annotations.test.tsx`
- Modify: `ragflow/web/src/components/document-preview/pdf-preview.tsx`, at most 5 changed lines
  plus the notice line after the license header (`0e8de3a` line numbers):
  - the import of `useAmPdfAnnotations`;
  - `const am = useAmPdfAnnotations(url, state);` after `:68`;
  - `:127` `onSelectionFinished={am.onSelectionFinished}`;
  - `:168` `highlights={am.highlights}`;
  - `{am.panel}` as the last child of the root `<div>`, after `</Loader>` (`:172`), so the panel
    lists notes even when the PDF fails to load.
- Modify: `ragflow/UPSTREAM.md` (rows for the hook files and `pdf-preview.tsx`: "five gated
  lines; upstream behavior unchanged without `workbenchUrl`")

**Interfaces:**
- Consumes: P9-2 `pdfLocator`, `toScaledPosition`; P9-3 `useAmContext`, `useDocumentAnnotations`,
  `SelectionPopover`, `AnnotationPanel`, `Draft`; `react-pdf-highlighter@7.0.0`
  `onSelectionFinished(position: ScaledPosition, content: {text?: string; image?: string}, hideTipAndSelection: () => void, transformSelection: () => void) => JSX.Element | null`
  and `IHighlight {id, position, content, comment: {text, emoji}}`.
- Produces:

```ts
export function useAmPdfAnnotations(url: string, base?: IHighlight[]): {
  highlights: IHighlight[];
  onSelectionFinished: (position: ScaledPosition, content: { text?: string; image?: string },
                        hideTipAndSelection: () => void, transformSelection: () => void) => JSX.Element | null;
  panel: JSX.Element | null;
};
```

- [x] **Step 1: Write the failing test**

```tsx
// Added by agents-memory; see ragflow/UPSTREAM.md
import { fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import type { AppConf } from '@/hooks/logic-hooks';
import { flush, installFetch, lastBody, pos, row, wrapper } from './test-utils';
import { useAmPdfAnnotations } from './use-pdf-annotations';
let mockConf: AppConf;
jest.mock('@/hooks/logic-hooks', () => ({ ...jest.requireActual('@/hooks/logic-hooks'), useFetchAppConf: () => mockConf }));
const PREVIEW = '/api/v1/documents/doc-1/preview';
const BASE = [{ id: 'chunk-1', position: pos(1, [[0, 0, 10, 10]]), content: { text: 'c' }, comment: { text: '', emoji: '' } }];
beforeEach(() => { mockConf = { appName: 'RAGFlow', workbenchUrl: '/workbench', workspaceKind: 'team' }; });

test('disabled without workbenchUrl: base highlights, no-op selection, no panel', () => {
  mockConf = { appName: 'RAGFlow' }; const f = installFetch({ list: [] });
  const { result } = renderHook(() => useAmPdfAnnotations(PREVIEW, BASE), { wrapper });
  expect(result.current.highlights).toBe(BASE); expect(result.current.panel).toBeNull();
  expect(result.current.onSelectionFinished(pos(1, [[60, 80, 300, 100]]), { text: 'x' }, jest.fn(), jest.fn())).toBeNull();
  expect(f.calls).toEqual([]);
});
test('rows with rects merge after the base highlights with am: ids and the body as comment', async () => {
  installFetch({ list: [row({ annotation_id: 'a1', body: 'note', locator: { page: 1, rects: [{ x: 0.1, y: 0.1, width: 0.4, height: 0.025 }] } }),
                        row({ annotation_id: 'a2', locator: { page: 2 } })] });
  const { result } = renderHook(() => useAmPdfAnnotations(PREVIEW, BASE), { wrapper });
  await waitFor(() => expect(result.current.highlights).toHaveLength(2));
  expect(result.current.highlights[0]).toBe(BASE[0]);
  expect(result.current.highlights[1]).toMatchObject({ id: 'am:a1', comment: { text: 'note', emoji: '' } });
});
test('a selection saves page and rects only', async () => {
  const f = installFetch({ list: [], create: row() });
  const { result } = renderHook(() => useAmPdfAnnotations(PREVIEW, []), { wrapper });
  await waitFor(() => expect(result.current.panel).not.toBeNull());
  const transform = jest.fn();
  render(result.current.onSelectionFinished(pos(1, [[60, 80, 300, 100]]), { text: 'beta' }, jest.fn(), transform)!, { wrapper });
  fireEvent.click(screen.getByRole('button', { name: 'Annotate' })); expect(transform).toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('Comment'), { target: { value: 'why' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' })); await flush();
  expect(lastBody(f.calls, 'create_annotation')).toEqual({ workspace_id: 'team_a', document_id: 'doc-1', quote: 'beta', body: 'why',
    visibility: 'team', locator: { page: 1, rects: [{ x: 0.1, y: 0.1, width: 0.4, height: 0.025 }] } });
});
test('a two-page or image selection shows guidance and never creates', async () => {
  const f = installFetch({ list: [] });
  const { result } = renderHook(() => useAmPdfAnnotations(PREVIEW, []), { wrapper });
  await waitFor(() => expect(result.current.panel).not.toBeNull());
  const two = { ...pos(1, [[0, 0, 10, 10]]), rects: [...pos(1, [[0, 0, 10, 10]]).rects, ...pos(2, [[0, 0, 10, 10]]).rects] };
  render(result.current.onSelectionFinished(two, { text: 'x' }, jest.fn(), jest.fn())!, { wrapper });
  expect(screen.getByText('Select text on one page at a time.')).toBeInTheDocument();
  expect(result.current.onSelectionFinished(pos(1, [[0, 0, 10, 10]]), { image: 'data:' }, jest.fn(), jest.fn())).toBeNull();
  expect(f.calls.some((c) => c.url.endsWith('create_annotation'))).toBe(false);
});
test('click-away keeps the typed comment for the panel form', async () => {
  installFetch({ list: [] }); const { result } = renderHook(() => useAmPdfAnnotations(PREVIEW, []), { wrapper });
  await waitFor(() => expect(result.current.panel).not.toBeNull());
  const tip = render(result.current.onSelectionFinished(pos(1, [[60, 80, 300, 100]]), { text: 'beta' }, jest.fn(), jest.fn())!, { wrapper });
  fireEvent.click(screen.getByRole('button', { name: 'Annotate' }));
  fireEvent.change(screen.getByLabelText('Comment'), { target: { value: 'keep' } }); tip.unmount();
  render(result.current.panel!, { wrapper }); fireEvent.click(screen.getByRole('button', { name: /Annotations/ }));
  fireEvent.click(screen.getByRole('button', { name: 'New annotation' }));
  expect(screen.getByLabelText('Comment')).toHaveValue('keep'); expect(screen.getByLabelText('Quoted text')).toHaveValue('beta');
  expect(screen.getByRole('status')).toHaveTextContent('Draft restored');
});
```

- [x] **Step 2: Run it to verify it fails.** `cd ragflow/web && npx jest --no-coverage src/components/am-annotations/use-pdf-annotations.test.tsx`.
  Expected: `Cannot find module './use-pdf-annotations'`.
- [x] **Step 3: Implement.**
  - The draft lives in hook state; `SelectionPopover` writes it through `onDraft`, so a
    click-away that unmounts the tip (`PdfHighlighter.js:167-175`) leaves it for the panel form.
  - Annotate calls `transformSelection()`. `content.image` returns `null`; `pdfLocator(...) === null`
    returns the `onePageOnly` guidance element; a quote longer than `MAX_QUOTE` returns the
    `tooLong` guidance.
  - `highlights = useMemo(() => [...(base ?? []), ...rows.flatMap(toHighlight)])`, where
    `toHighlight` uses `toScaledPosition` and skips rect-less rows (the panel shows them as
    `Page N`). Highlight layers render in separate React roots, so the popup stays
    context-free: it is the existing `HighlightPopup` reading `comment.text`.
  - Show in document scrolls `.page[data-page-number=N]` into view and announces `showingPage`.
  - Disabled returns `{highlights: base ?? [], onSelectionFinished: () => null, panel: null}`;
    with `base` given, `highlights` is the same array, so the existing scroll-to-first effect
    (`pdf-preview.tsx:72-82`, keyed on `state`) is untouched.
  - The `pdf-preview.tsx` edits and the ledger rows.
- [x] **Step 4: Run to verify it passes.** `cd ragflow/web && npx jest --no-coverage src/components/am-annotations src/components/document-preview && npx oxlint src/components/am-annotations src/components/document-preview && npx tsc --noEmit`
  -> all passed, 0 warnings, exit 0. `git diff --numstat HEAD -- ragflow/web/src/components/document-preview/pdf-preview.tsx`
  shows 6 added and 2 deleted lines. `$PYTEST tests/test_vendored_ragflow.py` -> 0 failed.
- [x] **Step 5: Live check.** Rebuild with `python scripts/platform_deploy.py up` (Docker web
  stage), or `cd ragflow/web && npm run build` and a gateway restart. In a browser at :18081,
  signed in as the owner with the team workspace open, go to
  `/document/<pdf_doc_id>?ext=pdf`:
  - select text, Annotate, type a comment, Save: a highlight appears, hovering shows the
    comment, and the panel count goes up by 1;
  - on the chunk page `/chunk/parsed/chunks?id=<dataset_id>&doc_id=<pdf_doc_id>`, clicking a
    chunk card still scrolls to its highlight;
  - start another annotation, click outside the tip, open New annotation: the comment and quote
    are restored;
  - stop native RAGFlow and Save a new note: `Not saved: …` shows and the text stays; restart
    RAGFlow and Save: it succeeds.
- [x] **Step 6: Commit.** `git add ragflow/web/src/components/am-annotations/use-pdf-annotations.tsx ragflow/web/src/components/am-annotations/use-pdf-annotations.test.tsx ragflow/web/src/components/document-preview/pdf-preview.tsx ragflow/UPSTREAM.md && git commit -m "feat(ragflow-web): annotate and highlight inside the PDF preview"`

### Task P9-5: Text and Markdown previewer hooks
**Findings:** none of its own; FEAT-07 (text and Markdown).
**Depends on:** P9-3

**Files:**
- Create: `ragflow/web/src/components/am-annotations/text-annotations.tsx`
- Create: `ragflow/web/src/components/am-annotations/text-annotations.test.tsx`
- Modify: `ragflow/web/src/components/document-preview/txt-preview.tsx` (notice, import, and
  `<AmTextAnnotations url={url}>` / `</AmTextAnnotations>` around the
  `{!loading && <pre …>{data}</pre>}` line, `0e8de3a` :97; the wrap sits outside the
  conditional so the panel lists notes when the file fails and `loading` stays true)
- Modify: `ragflow/web/src/components/document-preview/md/index.tsx` (notice, import, and the
  same wrap around the `<article>` inside `{!loading && (…)}`, `0e8de3a` :99-103; the error
  early return at :84 keeps the panel hidden, a documented limit)
- Modify: `ragflow/UPSTREAM.md` (rows for the new files and both previewers)

**Interfaces:**
- Consumes: P9-2 `offsetsFromRange`, `rangeFromOffsets`, `resolveTextAnchor`, `MAX_QUOTE`;
  P9-3 `useAmContext`, `useDocumentAnnotations`, `SelectionPopover`, `AnnotationPanel`, `Draft`.
- Produces: `export function AmTextAnnotations(props: { url: string; children: React.ReactNode }): JSX.Element`.
  Disabled, it renders `children` unwrapped (upstream DOM unchanged). Enabled, it renders
  `<div className="relative"><div ref={textRoot}>{children}</div>{popover}{panel}</div>` and
  registers one global CSS highlight named `am-annotation`.

- [x] **Step 1: Write the failing test**

```tsx
// Added by agents-memory; see ragflow/UPSTREAM.md
import { fireEvent, render, screen } from '@testing-library/react';
import type { AppConf } from '@/hooks/logic-hooks';
import { flush, installFetch, lastBody, openPanel, row, selectText, wrapper } from './test-utils';
import { AmTextAnnotations } from './text-annotations';
let mockConf: AppConf;
jest.mock('@/hooks/logic-hooks', () => ({ ...jest.requireActual('@/hooks/logic-hooks'), useFetchAppConf: () => mockConf }));
const PREVIEW = '/api/v1/documents/doc-1/preview';
const highlight = () => (CSS as any).highlights.get('am-annotation');
beforeEach(() => {
  mockConf = { appName: 'RAGFlow', workbenchUrl: '/workbench', workspaceKind: 'team' };
  (CSS as any).highlights = new Map();   // extends the jest-setup CSS object, never replaces it
  (globalThis as any).Highlight = class { ranges: Range[]; size: number; constructor(...r: Range[]) { this.ranges = r; this.size = r.length; } };
});

test('disabled renders the children only', () => {
  mockConf = { appName: 'RAGFlow' };
  const { container } = render(<AmTextAnnotations url={PREVIEW}><pre>alpha</pre></AmTextAnnotations>, { wrapper });
  expect(container.firstChild?.nodeName).toBe('PRE');
});
test('re-anchors by quote after the text drifts', async () => {
  installFetch({ list: [row({ annotation_id: 'a1', quote: 'beta', locator: { start_offset: 6, end_offset: 10 } })] });
  render(<AmTextAnnotations url={PREVIEW}><pre>xx alpha beta</pre></AmTextAnnotations>, { wrapper }); await flush();
  expect(highlight().ranges.map((r: Range) => r.toString())).toEqual(['beta']);
});
test('a vanished quote is marked not found once the text is present', async () => {
  installFetch({ list: [row({ annotation_id: 'a1', quote: 'delta' })] });
  render(<AmTextAnnotations url={PREVIEW}><pre>alpha beta</pre></AmTextAnnotations>, { wrapper }); await openPanel();
  expect(screen.getByText('This passage is no longer found in the file')).toBeInTheDocument();
});
test('nothing is marked unresolved while the text is still loading', async () => {
  installFetch({ list: [row({ annotation_id: 'a1', quote: 'beta' })] });
  render(<AmTextAnnotations url={PREVIEW}>{false}</AmTextAnnotations>, { wrapper }); await openPanel();
  expect(screen.queryByText('This passage is no longer found in the file')).toBeNull();
  expect(screen.getByText('beta')).toBeInTheDocument();
});
test('a selection inside the text saves quote and UTF-16 offsets', async () => {
  const f = installFetch({ list: [], create: row() });
  render(<AmTextAnnotations url={PREVIEW}><pre>alpha beta</pre></AmTextAnnotations>, { wrapper }); await flush();
  selectText(screen.getByText('alpha beta'), 'beta');
  fireEvent.click(screen.getByRole('button', { name: 'Annotate' }));
  fireEvent.change(screen.getByLabelText('Comment'), { target: { value: 'why' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' })); await flush();
  expect(lastBody(f.calls, 'create_annotation')).toMatchObject({ quote: 'beta', visibility: 'team', locator: { start_offset: 6, end_offset: 10 } });
});
test('an over-long selection is refused before any call', async () => {
  const f = installFetch({ list: [] }); const long = 'x'.repeat(8001);
  render(<AmTextAnnotations url={PREVIEW}><pre>{long}</pre></AmTextAnnotations>, { wrapper }); await flush();
  selectText(screen.getByText(long), long);
  expect(screen.getByText(/too long to quote/)).toBeInTheDocument();
  expect(f.calls.some((c) => c.url.endsWith('create_annotation'))).toBe(false);
});
test('without CSS.highlights it still lists notes and draws nothing', async () => {
  delete (CSS as any).highlights; installFetch({ list: [row({ quote: 'beta', body: 'note' })] });
  render(<AmTextAnnotations url={PREVIEW}><pre>alpha beta</pre></AmTextAnnotations>, { wrapper }); await openPanel();
  expect(screen.getByText('note')).toBeInTheDocument();
});
```

- [x] **Step 2: Run it to verify it fails.** `cd ragflow/web && npx jest --no-coverage src/components/am-annotations/text-annotations.test.tsx`.
  Expected: `Cannot find module './text-annotations'`.
- [x] **Step 3: Implement.**
  - `selectionchange`, `mouseup` and `keyup` record the last non-collapsed selection whose range
    lies inside `textRoot`; Annotate opens `SelectionPopover` with `{quote: range.toString(), locator: offsetsFromRange(...)}`.
    A quote over `MAX_QUOTE` shows `tooLong` instead of Annotate.
  - Anchors resolve only when `textRoot.textContent` is non-empty, via `resolveTextAnchor`;
    unresolved ids go to the panel. When `'highlights' in CSS`, the hook sets
    `CSS.highlights.set('am-annotation', new Highlight(...ranges))` and deletes it on unmount,
    with the comment `// shortcut: one global highlight name; use per-instance names if two text previewers ever mount together`.
  - Show in document scrolls the resolved range's start container into view.
  - The two previewer edits and the ledger rows.
- [x] **Step 4: Run to verify it passes.** `cd ragflow/web && npx jest --no-coverage src/components/am-annotations src/components/document-preview && npx oxlint src/components/am-annotations src/components/document-preview && npx tsc --noEmit`
  -> all passed, 0 warnings, exit 0. `git diff --numstat v0.2.2 -- ragflow/web/src/components/document-preview | awk '{s+=$1+$2} END {print s}'`
  prints 24 or fewer. `$PYTEST tests/test_vendored_ragflow.py` -> 0 failed.
- [x] **Step 5: Live check.** Rebuild as in P9-4. Open `/document/<txt_doc_id>?ext=txt`:
  select a phrase, Annotate, Save; the highlight appears and survives a reload. Repeat with
  `/document/<md_doc_id>?ext=md`. Stop native RAGFlow and reload the `.txt` viewer: the file
  fails, and the panel still lists the note.
- [x] **Step 6: Commit.** `git add ragflow/web/src/components/am-annotations/text-annotations.tsx ragflow/web/src/components/am-annotations/text-annotations.test.tsx ragflow/web/src/components/document-preview/txt-preview.tsx ragflow/web/src/components/document-preview/md/index.tsx ragflow/UPSTREAM.md && git commit -m "feat(ragflow-web): annotate text and Markdown previews with quote re-anchoring"`

### Task P9-6: Browser check, docs and the 0.2.3 release
**Findings:** FEAT-07
**Depends on:** P9-4, P9-5, P8-13, P5-5

**Files:**
- Create: `tests/ui/test_ragflow_viewer_annotations.py`
- Modify: `tests/ui/conftest.py` (P5-4/P5-5): add `seeded_viewer_documents(seeded_team, owner_key) -> {"pdf_id", "txt_id"}`.
  It uploads a generated two-page PDF (`content_base64`) and a `.txt` (`content`) through
  `/am/v1/tools/upload_document` with `workspace_id = seeded_team["team_id"]`. The PDF comes
  from `_two_page_pdf(lines: list[str]) -> bytes`, a minimal PDF 1.4 writer (catalog, pages, two
  Helvetica text pages, xref offsets computed from the byte buffer). Nothing is parsed, so no
  embedding cost.
- Modify: `scripts/acceptance/scenarios/documents.py` (P8-4): the outsider viewer checks below.
- Modify: `docs/usage/workspaces-and-annotations.md`: a section "Annotating in the document
  viewer".
- Modify: `docs/architecture/component-status.md` (`0e8de3a` :37: annotations now render and
  are created inside the RAGFlow PDF, text and Markdown viewers; link the changelog).
- Create: `docs/changelogs/<tag-date>-viewer-annotations-0.2.3.md`; Modify: `docs/changelogs/README.md`.
- Modify: `docs/plans/2026-11-17-github-refresh.md` (a `### 0.2.3` block under "Release gate record").
- Modify: `pyproject.toml` (`version = "0.2.3"`) and `uv.lock` (`uv lock`).

**Interfaces:**
- Consumes:
  - P5-4 fixtures `ui_base_url`, `owner_key`, `member_key`, `seeded_team -> {team_id, name, member_user_id, member_label}`,
    `ui_page(lang, theme, key)`; P5-5 `seeded_document`.
  - P5-2 `PUT /workbench/session {workspace_id}` with `X-AM-Workbench: 1`.
  - P8 kit: `run(ctx, env)` scenario contract, `kit.check(...)`, `personas` (`owner`,
    `member`, `removed`, `outsider` as `Persona(label, user_id, key)`), the documents scenario's
    team document registered in the run registry.
- Produces: the `e2e` UI test module, check ids `documents.viewer_outsider_list`,
  `documents.viewer_outsider_create` and `documents.viewer_outsider_preview`, and the 0.2.3
  release record.

- [x] **Step 1: Write the failing test**

```python
# tests/ui/test_ragflow_viewer_annotations.py
import httpx, pytest

pytestmark = pytest.mark.e2e


def _enter(page, base, team_id):
    r = page.request.put(
        f"{base}/workbench/session",
        data={"workspace_id": team_id},
        headers={"X-AM-Workbench": "1", "Origin": base},
    )
    assert r.status == 200


def _rpc(base, key, tool, **args):
    return httpx.post(
        f"{base}/am/v1/tools/{tool}", json=args, headers={"Authorization": f"Bearer {key}"}
    ).json()


def _delete_all(base, key, team_id, doc_id):
    for row in _rpc(base, key, "list_annotations", workspace_id=team_id, document_id=doc_id)[
        "annotations"
    ]:
        _rpc(
            base, key, "delete_annotation", workspace_id=team_id, annotation_id=row["annotation_id"]
        )


def _annotate(page, comment):
    page.wait_for_timeout(600)  # react-pdf-highlighter debounces 500 ms
    page.get_by_role("button", name="Annotate").click()
    page.get_by_label("Comment").fill(comment)
    page.get_by_role("button", name="Save").click()
    page.get_by_role("status").filter(has_text="Annotation saved").wait_for()


def test_owner_annotates_pdf_and_highlight_survives_reload(
    ui_page, ui_base_url, owner_key, seeded_team, seeded_viewer_documents
):
    page = ui_page("en", "light", owner_key)
    _enter(page, ui_base_url, seeded_team["team_id"])
    try:
        page.goto(f"{ui_base_url}/document/{seeded_viewer_documents['pdf_id']}?ext=pdf")
        page.locator(".textLayer span").first.select_text()
        _annotate(page, "pdf-note")
        assert page.locator(".Highlight__part").count() >= 1
        page.reload()
        page.locator(".Highlight__part").first.wait_for()
        page.locator(".Highlight__part").first.hover()
        assert page.locator(".Highlight__popup").inner_text() == "pdf-note"
    finally:
        _delete_all(
            ui_base_url, owner_key, seeded_team["team_id"], seeded_viewer_documents["pdf_id"]
        )


def test_text_note_reanchors_after_reload(
    ui_page, ui_base_url, owner_key, seeded_team, seeded_viewer_documents
):
    page = ui_page("en", "dark", owner_key)
    _enter(page, ui_base_url, seeded_team["team_id"])
    try:
        page.goto(f"{ui_base_url}/document/{seeded_viewer_documents['txt_id']}?ext=txt")
        page.locator("pre").evaluate(
            "(el) => { const t = el.firstChild, i = t.data.indexOf('beta'); const r = document.createRange();"
            " r.setStart(t, i); r.setEnd(t, i + 4); const s = getSelection(); s.removeAllRanges(); s.addRange(r);"
            " el.dispatchEvent(new MouseEvent('mouseup', {bubbles: true})); }"
        )
        _annotate(page, "txt-note")
        page.reload()
        page.locator("pre").wait_for()
        assert page.evaluate("CSS.highlights.get('am-annotation').size") == 1
    finally:
        _delete_all(
            ui_base_url, owner_key, seeded_team["team_id"], seeded_viewer_documents["txt_id"]
        )


def test_member_cannot_delete_owner_team_note_and_owner_can_delete_member_note(
    ui_page, ui_base_url, owner_key, member_key, seeded_team, seeded_viewer_documents
):
    team, doc = seeded_team["team_id"], seeded_viewer_documents["txt_id"]
    _rpc(
        ui_base_url,
        owner_key,
        "create_annotation",
        workspace_id=team,
        document_id=doc,
        quote="alpha",
        body="owner-note",
        visibility="team",
    )
    _rpc(
        ui_base_url,
        member_key,
        "create_annotation",
        workspace_id=team,
        document_id=doc,
        quote="gamma",
        body="member-note",
        visibility="team",
    )
    try:
        member = ui_page("en", "light", member_key)
        _enter(member, ui_base_url, team)
        member.goto(f"{ui_base_url}/document/{doc}?ext=txt")
        member.get_by_role("button", name="Annotations").click()
        assert (
            member.get_by_role("listitem")
            .filter(has_text="owner-note")
            .get_by_role("button", name="Delete…")
            .count()
            == 0
        )
        owner = ui_page("en", "light", owner_key)
        _enter(owner, ui_base_url, team)
        owner.goto(f"{ui_base_url}/document/{doc}?ext=txt")
        owner.get_by_role("button", name="Annotations").click()
        owner.get_by_role("listitem").filter(has_text="member-note").get_by_role(
            "button", name="Delete…"
        ).click()
        dialog = owner.get_by_role("alertdialog")
        assert "audit log" in dialog.inner_text()
        dialog.get_by_role("button", name="Delete…").click()
        owner.get_by_role("status").filter(has_text="Annotation deleted").wait_for()
        assert owner.get_by_text("member-note").count() == 0
    finally:
        _delete_all(ui_base_url, owner_key, team, doc)
        _delete_all(ui_base_url, member_key, team, doc)


def test_zh_keyboard_path_creates_a_note(
    ui_page, ui_base_url, member_key, seeded_team, seeded_viewer_documents
):
    page = ui_page("zh", "light", member_key)
    _enter(page, ui_base_url, seeded_team["team_id"])
    try:
        page.goto(f"{ui_base_url}/document/{seeded_viewer_documents['txt_id']}?ext=txt")
        toggle = page.get_by_role("button", name="批注")
        toggle.focus()
        page.keyboard.press("Enter")
        page.get_by_role("button", name="新建批注").focus()
        page.keyboard.press("Enter")
        page.get_by_label("评论").fill("kbd-note")
        page.get_by_role("button", name="保存").press("Enter")
        page.get_by_role("status").filter(has_text="批注已保存").wait_for()
        assert page.get_by_text("kbd-note").count() == 1
    finally:
        _delete_all(
            ui_base_url, member_key, seeded_team["team_id"], seeded_viewer_documents["txt_id"]
        )
```

  Acceptance (`scripts/acceptance/scenarios/documents.py`, after the existing uploads; the
  outsider is P8-3's persona with no membership in the team):
  - `documents.viewer_outsider_list`: `POST /am/v1/tools/list_annotations {workspace_id: <team>, document_id: <doc>}`
    with the outsider's key -> 404, `error.code == "WORKSPACE_NOT_AVAILABLE"`, no `annotations` key.
  - `documents.viewer_outsider_create`: the same with `create_annotation` -> 404, and the owner's
    `list_annotations` count is unchanged.
  - `documents.viewer_outsider_preview`: the outsider opens a gateway session on their personal
    workspace, then `GET /api/v1/documents/<doc>/preview` with that cookie -> 403 and no file
    bytes; cookie plus `X-AM-Workbench: 1` on `list_annotations` for the team -> 404
    `WORKSPACE_NOT_AVAILABLE`.
- [x] **Step 2: Run it to verify it fails.** `AM_UI_E2E=1 pytest -m e2e tests/ui/test_ragflow_viewer_annotations.py`.
  Expected: 4 errors, `fixture 'seeded_viewer_documents' not found`. `bash scripts/acceptance/run.sh --only documents`
  passes but its evidence has no `documents.viewer_outsider_*` ids.
- [x] **Step 3: Implement.**
  - The fixture and the three acceptance checks as above.
  - `docs/usage/workspaces-and-annotations.md`, English only:
    - select text, Annotate, Comment, and visibility (Team members by default in a team
      workspace; personal workspaces are always Only me);
    - who sees Delete (your own notes; owners also on team-visible notes) and that deletes are
      **irreversible**, audited by verb, actor and ids, with no content kept in the audit row;
    - the list refreshes every 15 s while the tab is visible and after your own writes;
    - the keyboard path (Annotations toggle, New annotation, Save);
    - re-parsing a document keeps notes (the preview serves the stored file), and text notes
      re-anchor by quote;
    - a stale tab cannot post into another workspace: the workspace is read when the viewer
      opens, and create checks that the document is in that workspace (P3-4);
    - known limits: no area or multi-page PDF selection; rect-less PDF notes (made by agents)
      show as "Page N" without an inline highlight; the CSS Highlight API needs Chrome 105+,
      Safari 17.2+ or Firefox 140+; no panel when a `.md` file fails to load; authors show as
      You or Teammate; server messages in zh-Hant show the Simplified `message_zh`.
  - `component-status.md` and the changelog (what shipped, the vendored files and the
    previewer line count, the two acceptance run ids, the Jest/oxlint/tsc counts).
  - The `### 0.2.3` gate block:
    - [ ] the full `bash scripts/gate_local.sh` summary block (mode full, dirty=no, result PASS) for the exact commit
    - [ ] the Phase 9 exit check outputs are recorded, redacted
    - [ ] two consecutive `bash scripts/acceptance/run.sh --fleet up --require all` passes
      with residue 0: run ids `<id-1>`, `<id-2>` (owner decision 18)
    - [ ] `AM_UI_E2E=1 pytest -m e2e tests/ui/test_ragflow_viewer_annotations.py`: 4 passed
    - [ ] owner approval (name, date)
  - Version 0.2.3 in `pyproject.toml`; `uv lock`.
- [ ] **Step 4: Run to verify it passes.**

  ```bash
  ruff check . && $PYTEST -m "not e2e" && bash scripts/ci/run_memory_gates.sh
  # -> 0 errors; 0 failed, 0 skipped
  AM_UI_E2E=1 pytest -m e2e tests/ui/test_ragflow_viewer_annotations.py
  # -> 4 passed
  bash scripts/acceptance/run.sh --fleet up --require all && bash scripts/acceptance/run.sh --fleet up --require all
  # -> both last lines: ACCEPTANCE PASS ... scenarios=8/8 ... residue=0; evidence lists the three viewer_outsider ids as PASS
  .venv/bin/am --version
  # -> am 0.2.3 (<short sha>)
  ```
- [x] **Step 5: Live check.** Run the phase exit check on the compose stack
  (`python scripts/platform_deploy.py up`): the Docker web stage contains `amAnnotations`, the
  served `conf.json` has `workbenchUrl`, and a manual pass in the browser covers the restart
  limit: stop RAGFlow and restart the platform; with a cold dataset lookup `GET /workbench/session`
  may fail, the panel is then hidden, and no error page appears. The same manual pass opens
  the two other hosts of the shared previewers that O3's review found,
  `pages/dataflow-result/index.tsx` and the next-search `document-preview-modal`: the panel
  lists the same rows there, and a removed member sees `loadFailed` with no rows.
- [x] **Step 6: Commit.** `git add tests/ui/test_ragflow_viewer_annotations.py tests/ui/conftest.py scripts/acceptance/scenarios/documents.py docs/usage/workspaces-and-annotations.md docs/architecture/component-status.md docs/changelogs/<tag-date>-viewer-annotations-0.2.3.md docs/changelogs/README.md docs/plans/2026-11-17-github-refresh.md pyproject.toml uv.lock`
  then `git commit -m "chore(release): 0.2.3 viewer annotations, browser check and release record (FEAT-07)"`.
  The owner ticks the gate and pushes `v0.2.3`; the worker does not tag.

## Phase exit

Exit run 2026-11-21 (owner decision 23: no 0.2.3 version, tag, two-pass acceptance or gate block;
those belong to the 0.3.0 release). Evidence and the open boxes below:
[`../../changelogs/2026-11-20-rescue-p9.md`](../../changelogs/2026-11-20-rescue-p9.md).

- [x] The header exit check passes, and its output is pasted (redacted) into the 0.2.3 gate block.
- [ ] `ruff check .` prints `All checks passed!`; full `pytest -m "not e2e"` and
  `scripts/ci/run_memory_gates.sh` report 0 failed with no DB skips.
- [x] `ragflow/UPSTREAM.md` has a row for every vendored path this phase touched (the
  `am-annotations/` files, the three previewers, the three locale files and the locale test), and
  every code file carries the notice (`tests/test_vendored_ragflow.py`).
- [x] The previewer diff since `v0.2.2` is 24 changed lines or fewer.
- [x] FEAT-07 is closed by P9-6: the coverage table in the master plan maps it there, and
  `component-status.md` no longer says the viewer lacks annotations.
- [ ] `docs/changelogs/<tag-date>-viewer-annotations-0.2.3.md` is indexed; the tracker and its
  history record Phase 9 done; the owner has tagged `v0.2.3`.

## Deviations from skeleton

1. **P9-2 re-anchors by quote plus the stored offset, not by stored prefix and suffix.** The
   skeleton note names prefix and suffix, but the locator validator accepts only `page`,
   `start_offset`, `end_offset` and `rects` (`annotations.py` `_validate_locator`), and O3's
   review rejected W3C prefix/suffix selectors. Storing them would need a validator change
   and a contract row for no measured gain. The nearest occurrence to the stored
   `start_offset` breaks ties between repeated quotes.
2. **P9-1 runs `test_server_schema.py`** without editing it: the `create_annotation`
   description changes one sentence, and P4-3's 80-word and wording rules must still hold.
3. **No new `conf.json` pin.** The flag is `workbenchUrl` (alignment "RAGFlow member-mode
   flag"), and `tests/test_web_gateway.py::test_gateway_advertises_same_origin_workbench_from_runtime_config`
   already proves the gateway adds it when the dist `conf.json` holds only `appName`, so a dist
   rebuild cannot turn the panel off. The exit check keeps the live `curl` line.
4. **The identity-test row passes on arrival** (P9-3 Step 2). It pins P5-2's existing
   `IDENTITY_PATH_RE` for the three tools; there is no new allowlist and nothing to fail first.
5. **The browser test uses the standalone viewer route `/document/<id>?ext=pdf|txt`.** It
   renders the same leaf previewers as the chunk page without needing a parsed document, so the
   UI run spends no embedding tokens. The chunk-page path (chunk highlights still scroll) is the
   P9-4 live check.
6. **`index.ts` exports only the P9-3 pieces.** The PDF and text previewers import
   `use-pdf-annotations` and `text-annotations` directly, so P9-4 and P9-5 do not edit
   `index.ts`, which is outside their file lists.
7. **The zh-Hant label gap closes.** O3 listed "zh-Hant users see English" as a limit; under the
   alignment the keys are static in `zh-traditional.ts` and covered by P5-8's parity test.
   Server messages in zh-Hant still use the Simplified `message_zh`, which is documented.
