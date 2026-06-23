# Security & Release Gates

## Findings

### Blocker — P3 Is Not A Runtime Deployment Gate

`docs/plans/2026-06-17-fix-and-improve-roadmap.md:43` gates P3 only "after P0", but P3 contains
runtime hardening for MCP arbitrary file read, destructive tools, Supabase ports/JWT, and A2A ACL
(`:148`, `:154`, `:163`). The source review says the platform is not production-ready because of
committed secrets and MCP arbitrary host file read
(`docs/review/2026-06-17-production-readiness/README.md:7-13`).

**Team impact:** a team can complete P0/P0b and still deploy a runtime with critical attack surface.

**Correction:** change the phase table gate to:

```md
P3 gate: P0/P0b complete; mandatory before any network-exposed, shared, or production-like runtime.
Rule: P0/P0b make the repo shareable; P3 is the minimum deploy gate.
```

### Blocker — P0 Omits Supabase Dashboard And Internal Secret Defaults

P0 covers JWT/ANON/SERVICE_ROLE, Realtime `DB_ENC_KEY`, and MinIO defaults
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:72-75`). The security review also flags Supabase
dashboard credentials and internal encryption/signing defaults
(`docs/review/2026-06-17-production-readiness/security.md:113`).

**Team impact:** P0 can pass while known admin and crypto defaults remain deployable.

**Correction:** add `sb-rotate-dashboard-internal-secrets` to P0:

```md
| sb-rotate-dashboard-internal-secrets | Generate/env-source Supabase dashboard password, dashboard username if needed, Vault/PG Meta/Logflare/SECRET_KEY_BASE-style internal secrets | M/med | known Supabase upstream defaults are absent from committed env/compose, preflight rejects them, and generated placeholders are documented in `.env.example` |
```

### High — P0b Does Not Close Or Quarantine Every Secret-Bearing Ref

The roadmap identifies several independent secret-bearing roots and offers scrub vs archive/delete
choices (`docs/plans/2026-06-17-fix-and-improve-roadmap.md:86-97`), but the DoD only verifies
rewritten refs (`:102`). Local ref inspection on 2026-06-21 also found an extra remote branch named in
architecture docs but omitted from the roadmap:
`origin/feature/english-translation-and-project-structure`.

**Team impact:** `new-update` can be clean while another retained remote ref still leaks compromised
content.

**Correction:** add `sec-remote-ref-disposition`:

```md
Done when every local/remote head and tag is enumerated, assigned `scrub`, `delete`, or `quarantine`,
and every retained ref passes the same secret scan after rewrite.
```

### High — The Secret Sentinel Set Is Not Auditable

P0 says a tree-wide grep must pass (`docs/plans/2026-06-17-fix-and-improve-roadmap.md:60-61`), P0
mentions a consolidated sentinel source (`:77`), and P0b uses `<full sentinel set>` (`:101`). The repo
rules also say no secrets in plans/docs/commits (`AGENTS.md:35`).

**Team impact:** release gates depend on an undefined regex and could either miss real secrets or
encourage copying secret values into more docs.

**Correction:** define a single scanner source, for example `scripts/security/secret_sentinels.yml`,
used by P0 preflight, P0b pre-scrub, and CI. The roadmap should reference redacted labels such as
`<RAGFLOW_SERVICE_CONF_DEV_SECRET>` and `<MINIO_DEFAULT_PASSWORD>` rather than reprinting literals.

### High — P4 Is Gated Wholesale Instead Of Per Execution Surface

P4 asks one owner question for sandbox `/run`, ExeSQL, crawler, and `code_exec`
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:170-171`). The source findings are separate
surfaces with separate reachability: ExeSQL, sandbox executor-manager, crawler redirects, and
`eval(stdout)` (`docs/review/2026-06-17-production-readiness/security.md:46-56`, `:110-111`).

**Team impact:** one "not reachable" answer can incorrectly skip a different reachable surface.

**Correction:** replace the single P4 gate with a matrix:

```md
| Surface | Present in checkout | Enabled by config | Externally reachable | Probe/evidence | Action |
| sandbox /run | | | | | fix / skip with evidence |
| ExeSQL | | | | | fix / skip with evidence |
| crawler | | | | | fix / skip with evidence |
| code_exec | | | | | fix / skip with evidence |
```

Uncertainty should default to fixing or disabling.

### High — `crypt.py` Open Question Allows An Insecure P0 Outcome

The P0 task says the RSA passphrase should come from env
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:68`), but the open question still allows keeping
the current hard-coded upstream passphrase (`:231`). The code currently imports both PEMs with a
literal passphrase in `ragflow/api/utils/crypt.py:30`, `:39`, and `:55`.

**Team impact:** P0 can close while the known login-key passphrase remains in code.

**Correction:** make this binary:

```md
Either approve `ragflow/api/utils/crypt.py` as a local-mod security exception and require
`RAGFLOW_RSA_PASSPHRASE`, or P0 remains blocked for any shared/deployed target.
```

### Medium — Frozen-Lock Guard Is Missing Before PyPI Mirror Fix

The roadmap defers PyPI fallback to P5 (`docs/plans/2026-06-17-fix-and-improve-roadmap.md:79-80`,
`:204`). The dependency review notes the existing lock hashes reduce integrity risk only while
installs remain frozen (`docs/review/2026-06-17-production-readiness/dependencies.md:10-18`).

**Team impact:** an early dependency refresh can reintroduce single-mirror supply-chain trust before
the P5 fix.

**Correction:** add a hard rule:

```md
Until `imp-pypi-fallback` lands, only frozen installs are allowed. No lock refresh, package bump, or
vendored dependency edit without explicit approval and fresh source/CVE verification.
```

### Medium — MCP Destructive Gate Uses A Brittle Count Criterion

The roadmap accepts `>=9 _require_destructive` sites
(`docs/plans/2026-06-17-fix-and-improve-roadmap.md:155`). The source review asks for centralized
gating so future tools cannot forget it
(`docs/review/2026-06-17-production-readiness/security.md:41-44`).

**Team impact:** a numeric grep can pass while a registered delete/rm path remains ungated.

**Correction:** replace the count with a registry/static test that enumerates all destructive tool
names and proves each requires both the enable flag and confirm token.

