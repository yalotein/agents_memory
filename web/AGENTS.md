# WEB FRONTEND SUBTREE

## OVERVIEW
`web/` is the primary React 18 + Umi 4 app. It contains active legacy/new page pairs; verify target path before edits.

## WHERE TO LOOK
- Pages/routes: `web/src/pages/`
- Shared UI: `web/src/components/`, `web/src/components/ui/`
- API services: `web/src/services/`
- Global hooks: `web/src/hooks/`
- Types/interfaces: `web/src/interfaces/`
- Utilities: `web/src/utils/`, `web/src/lib/utils.ts`

## CONVENTIONS
- New request code should prefer `web/src/utils/next-request.ts`.
- Use `cn()` from `web/src/lib/utils.ts` for class composition.
- Keep API payload key conversion at boundary utilities; do not snake_case manually per component.
- Agent canvas state is centralized in `web/src/pages/agent/store.ts`.
- Validate whether you are editing legacy path (`chat`, `search`, `file-manager`, `user-setting`) or newer counterpart (`next-chats`, `next-search`, `files`, `profile-setting`).

## ANTI-PATTERNS
- Do not add a third duplicated component variant when legacy/new pair already exists.
- Do not copy utility helpers (`formatBytes`, request wrappers) into page files.
- Do not mix unrelated UI systems in one component without necessity (AntD + shadcn + Radix).

## COMMANDS
```bash
npm install
npm run dev
npm run lint
npm run test
```
