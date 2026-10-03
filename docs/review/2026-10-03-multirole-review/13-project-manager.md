# project-manager — score 6.4

Review target: branch `main` @ `a859ed4` + uncommitted working tree (the working tree IS the product).

# Project-manager review — agents_memory @ main (working tree)

**Scope.** README.md/README_zh.md, CONTRIBUTING.md, LICENSE/NOTICE, pyproject
metadata, docs/plans, docs/changelogs, docs/review, docs/issues, HANDOFF.md,
git history, and the 244-file uncommitted working tree that — per the role
brief — *is* the product.

## The one thing that matters: the product is not in git

The last commit is `a859ed4` (2026-09-26, "Run memory CI on Python 3.13").
`git rev-parse HEAD origin/main` returns the same hash on both. Everything
since — team shared memory (migrations 0005–0008), retention enforcement,
keyring multi-key MCP, the 20-tool surface, the corpus ingest trio, five live
CI gates, the coverage ratchet, and 27 changelog/issue/plan records — exists
only as 129 modified files (+13,535/−3,302), 115 untracked files, and 25
deletions in one working tree. There is no stash, no tag, no release, no
second copy. HANDOFF.md:79 states the invariant plainly: "No git commits —
this submodule's work stays in the working tree."

This is a coherent *process* choice; it is an incoherent *product* state. A
stranger running the README's step 1 (`git clone`) receives the 2026-09-26
tree and none of the capabilities the README advertises. GitHub CI — which
the repo rightly treats as a security floor ("it must go RED on a seeded
cross-tenant leak", ci.yml:54-60) — has never executed against the advertised
product. And a week's live-verified work has zero redundancy: one stray
`git clean -fdx`, one failed rebase, one disk event. The zero-commit arc is
the single barrier between "excellent private project" and "releasable
artifact", and it is entirely self-imposed.

## Stranger-path: the English door is honest, the floor is not

The English README is a model of honesty: a three-tier quick start that
labels tier c "NOT runnable in this snapshot" (README.md:180-190), demo
media replaced by a manual-runbook note (README.md:17-21), and every claimed
feature traceable to component-status.md. Tier a (A2A fleet) and tier b
(memory wedge) are runnable: `gen_secrets.sh` exists and is executable,
`extensions/memory/migrate.py` exists, the MCP JSON block is copy-pasteable,
and the e2e suite self-skips instead of failing when keys are unset.

But the Python floor contradicts itself across five surfaces. Code says
`requires-python = ">=3.13"` (pyproject.toml:9); README_zh says "Python ≥
3.11" for both runnable tiers (README_zh.md:124-125); CONTRIBUTING says
"Python 3.11" twice (:18, :53); the ground-truth matrix says
`requires-python>=3.11` (component-status.md:32); CI's setup steps are
*named* "Set up Python 3.11" while installing 3.13 (ci.yml:24/90/139); and
ruff targets py311 on a 3.13-only codebase (pyproject.toml:70). A zh-first
user on Python 3.11 — explicitly permitted by the Chinese README — fails at
the very first `pip install`. When docs and metadata disagree, the stranger
loses.

## Legal surface and vendored-tree governance

Two attribution defects sit on the compliance path. NOTICE:13 still records
the vendored RAGFlow as "Version: 0.21.1" (and :23 repeats it) while the
tree synced to upstream v0.27.2 on 2026-09-26 (ragflow/UPSTREAM.md:3) — the
first document any license review reads is wrong. Worse, UPSTREAM.md's own
new section claims "Local modifications to the vendored tree: None … the
tree is still byte-identical to upstream" (:17-22), while the same working
tree carries +190/−18 across 7 modified vendored files plus one new file
(MINERU env keys in common/constants.py, qwen3.7-text-embedding in
conf/models/aliyun.json, mineru_parser.py +49, three rag/llm model files).
The designated sync ledger is falsified by the tree it documents; the next
sync will either clobber or double-apply those fixes.

## Governance machinery: genuinely strong

The docs apparatus is the best part of this repo. The plans task board closes
every row with dated live-gate evidence and residue-0 assertions
(docs/plans/README.md:56-72); the issue register is a set of bounded
fix-prompts with explicit RESOLVED/owner-gated dispositions rather than a
graveyard; component-status.md maintains a numbered drift ledger it re-verifies;
and the media-not-tracked policy is recorded with its joint
secrets/history-scrub condition (CONTRIBUTING.md:68-73). Lint and test gates
are deterministic by construction — the ruff 0.16.9 default rule set is
enumerated so upgrades cannot silently move the gate, and the 27% coverage
ratchet is CI-enforced. CI itself grew real hard gates this week: throwaway
Postgres for cross-tenant isolation, compose image builds, and credential
endpoint tests.

## Smaller frictions

README_zh.md:189 ships a literal `TODO(you)` HTML comment with a placeholder
`user-attachments/<your-video-id>` URL that the English README replaced with
the runbook note. docs/changelogs/README.md:17 still says "Entries: None
yet" while listing 28 entries below and 37 files on disk — painful under a
zero-commit arc where changelogs *are* the history. CONTRIBUTING.md:49's
"run what CI runs" command omits the coverage floor and one testpath, so a
documented-green push can go red in CI. HANDOFF.md's heading date
("2026-09-29") lags its 10-03 body. And 14 remote branches — including
`origin/master` next to `origin/main` — invite checkout confusion.

## Claims vs vapor, honestly adjudicated

The feature matrix (README.md:59-70) claims investigation-grade memory,
provenance, compressed recall, multi-tenancy, and an MCP server — all
verified real by the live gates and 547+222 green tests. The web UI, agent
canvas, and LangGraph orchestrator are claimed *only* as vendored-engine or
design-stage capability, and tier c is explicitly fenced. That is the
correct way to run a partial snapshot: the README's boldest sentence is its
honesty. The one non-editable-install caveat (setup.py build_py is new and
editable-only tested) is worth closing before any PyPI step.

## Release gate

**Not releasable: nothing since 2026-09-26 is committed, tagged, or backed
up, so there is no artifact to ship — the first release action is one pushed
commit (squash-arc acceptable) plus a v0.1.0 tag, and until then every claim
in the README exists on exactly one disk.**

## What this role would do first

>-
