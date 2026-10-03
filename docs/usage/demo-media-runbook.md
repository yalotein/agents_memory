# Demo media runbook — seeding, screenshots, demo video (manual)

The old automated demo toolchain (`scripts/capture_screenshots.py`, `record_hybrid.py`,
`record_demo_video.py` and their ffmpeg/cursor helpers) was retired on 2026-09-29: it
drove a debug-Chrome against the Vue frontend, which is **not part of this checkout**
(partial snapshot), so it could never be re-verified here. This runbook is the
supported replacement. Everything below works against the loopback stack
(RAGFlow API on `:9380`); the web UI itself is tier c — **not runnable in this
snapshot** (see [`../architecture/component-status.md`](../architecture/component-status.md)).

## 1. Seed demo data into RAGFlow (automated, REST)

`scripts/seed_demo_data.py` was retargeted to the v0.27.2 REST surface and is the one
kept automation. It creates a nonce-scoped demo dataset, uploads three demo documents,
parses them, waits for `run=DONE` with real chunks, creates a chat assistant, and —
by default — deletes everything again (zero residue). `--keep` leaves the dataset and
assistant in place for a manual UI demo.

```bash
source scripts/secrets.sh
export RAGFLOW_API_KEY=$(PGPASSWORD="$RAGFLOW_PG_PASSWORD" psql \
  -h "$RAGFLOW_PG_HOST" -p "$RAGFLOW_PG_PORT" -U "$RAGFLOW_PG_USER" \
  -d "$RAGFLOW_PG_DATABASE" -tA \
  -c "SELECT token FROM api_token ORDER BY create_time DESC LIMIT 1")
.venv/bin/python scripts/seed_demo_data.py --keep
```

Prerequisite: the one-time tenant embedding bootstrap in
[`ragflow-live-tests.md`](ragflow-live-tests.md) must already be done (parse fails at
the bind step otherwise). `RAGFLOW_API_KEY` is deliberately **not** in `secrets.env`.

## 2. Capture README screenshots (manual)

1. Bring up the web UI (tier c — full stack) and sign in.
2. Walk the feature pages and screenshot each at 1600×900 (2× scale):
   login, datasets, dataset files, chats, one chat conversation with a
   streamed cited answer, agents, agent templates, search apps, files,
   profile → model, profile → MCP, profile → team.
3. Save the PNGs under `docs/assets/screenshots/` and record them in a
   `docs/assets/screenshots/README.md` index table.
4. Reference them from [`../../README.md`](../../README.md) (and
   [`../../README_zh.md`](../../README_zh.md)) in the media section.

## 3. Record the demo video (manual)

1. Seed with `--keep` (section 1), then re-run without `--keep` after the take.
2. Screen-record one slow take: sign in → home → open a chat assistant →
   ask "How do I pick a chunk template for my documents?" → let the cited
   answer stream in. Keep the pace deliberate.
3. Post-process however you like (a cursor overlay is optional; the retired
   `burn_cursor.py` approach is not required).
4. Save the final MP4 as `docs/assets/demo-video/demo.mp4` with a one-line
   `docs/assets/demo-video/README.md`, and reference it from the READMEs.

## Route map (v0.27.2 REST, as used by the seed script)

The pre-v0.27.2 Flask-Login web shim and `/v1/*` page API are gone; everything below
is Bearer-token (`Authorization: Bearer <RAGFLOW_API_KEY>`) under `/api/v1`:

| Step | Route |
|---|---|
| List / find datasets | `GET /datasets?name=<name>` |
| Create dataset | `POST /datasets` `{name, permission}` (embedding model = tenant default) |
| Upload documents | `POST /datasets/{id}/documents` (multipart `file`) |
| Trigger parse | `POST /datasets/{id}/documents/parse` `{document_ids: [...]}` |
| Parse status | `GET /datasets/{id}/documents?page=&page_size=` — poll `run` to `DONE` |
| Create chat assistant | `POST /chats` `{name, dataset_ids, prompt_config, ...}` |
| Delete assistants / datasets | `DELETE /chats` / `DELETE /datasets` `{ids: [...]}` |

## Troubleshooting

- **Parse FAILs with `disk usage exceeded flood-stage watermark`**: the loopback
  Elasticsearch has gone read-only (host disk is nearly full). Deployment-local fix:
  raise the transient watermarks and clear the block —
  `PUT /_cluster/settings` `{cluster.routing.allocation.disk.watermark.{low,high,flood_stage}}`
  (e.g. `50gb/30gb/15gb`) then `PUT /_all/_settings` `{index.blocks.read_only_allow_delete: null}`.
  The setting is transient (resets on ES restart); freeing disk is the durable fix.
