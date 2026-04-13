# KNOWLEDGE VUE FRONTEND SUBTREE

## OVERVIEW
`knowledge/frontend-vue/` is a separate Vue 3 + Vite app, distinct from the main React/Umi frontend in `web/`.

## WHERE TO LOOK
- App source: `knowledge/frontend-vue/src/`
- Build config: `knowledge/frontend-vue/vite.config.ts`
- Package metadata: `knowledge/frontend-vue/package.json`

## CONVENTIONS
- Keep this app isolated from `web/` conventions unless intentionally porting features.
- Follow Vue 3 composition patterns already used in this subtree.
- Keep API adapter behavior explicit when mirroring backend contracts.

## ANTI-PATTERNS
- Do not assume React helper utilities exist here.
- Do not mix route/component structures from `web/` without adaptation.
- Do not change port/proxy assumptions without updating local docs.

## COMMANDS
```bash
cd knowledge/frontend-vue
npm install
npm run dev
npm run build
```

## NOTES
- This subtree is local/custom; keep changes scoped and documented for maintainers.
- When syncing behavior with `web/`, port intentionally instead of copy-pasting component patterns.
