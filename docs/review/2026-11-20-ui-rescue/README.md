# 2026-11-20 UI rescue screenshots (Phase 5 exit)

Screenshot set from the Phase 5 exit run of the
[release rescue plan](../../plans/2026-11-19-release-rescue/phase-5-human-ui.md). The PNG files
in this folder stay untracked (`.gitignore`: `docs/review/*-ui-rescue/*.png`) under the media
policy that P6-10 enforces; rerun the command below to regenerate them.

## How they were made

Stack: QA Postgres (main QA database), RAGFlow v0.27.2 natively on :9380, the platform on :8009
and the gateway on :18081 with `ragflow/web/dist` built by `npm run build`. Three throwaway
accounts (owner, member, empty) with personal keys exported as `AM_UI_OWNER_KEY`,
`AM_UI_MEMBER_KEY` and `AM_UI_EMPTY_KEY`. The platform ran with
`RATE_LIMIT_PER_SECOND=100 RATE_LIMIT_BURST_SIZE=200 RATE_LIMIT_PER_MINUTE=5000
RATE_LIMIT_IP_PER_MINUTE=5000`, because every browser request reaches the platform from the
gateway's one loopback address.

```bash
AM_UI_E2E=1 pytest -m e2e tests/ui
# 16 passed in 19.84s (commit fbee48a)
```

## Files

| File | What it shows |
|---|---|
| `memory-empty-en-light.png` | Memory screen, empty state, English, light theme |
| `memory-empty-en-dark.png` | Memory screen, empty state, English, dark theme |
| `memory-empty-zh-light.png` | Memory screen, empty state, Chinese, light theme |
| `memory-empty-zh-dark.png` | Memory screen, empty state, Chinese, dark theme |
| `workspaces-zh-dark.png` | Workspaces screen with a team card, Chinese, dark theme |
| `ragflow-member-mode-ja.png` | RAGFlow dataset page in member mode with the workspace chip after the language sync check (Japanese picked in RAGFlow) |

## Result

All 16 browser tests pass in EN and ZH and in light and dark: the annotation form has no raw id
or JSON input; delete shows only on the caller's own rows and the owner sees team rows; a new
access key is shown once behind "I saved it"; forget by id removes a note; the Investigations tab
is read-only; empty states are localized in all four language and theme pairs; there is no tool
console; the remove dialog names the member; Leave shows only on the caller's own row; the
last-owner message and the document title are Chinese in ZH; a reset link sets a password in EN
and ZH. Sign-in by email was checked separately (Live 4). Evidence:
[Phase 5 closed](../../changelogs/2026-11-20-rescue-p5.md).
