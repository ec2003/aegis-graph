---
trigger: glob
globs: "apps/web/**"
description: "React 19 + TypeScript + Vite SPA conventions, token security, WCAG 2.1 AA, and pnpm."
---

# Web SPA Rules (`apps/web/`)

Read [`docs/adr/0014-frontend-spa-architecture.md`](../../docs/adr/0014-frontend-spa-architecture.md) and [`docs/SRS.md`](../../docs/SRS.md) (`UI-01`..`UI-10`, `NFR-07`) before editing frontend code.

- **Package manager:** Use `pnpm` inside `apps/web/` (on Windows, run `pnpm install`/`pnpm add` outside the sandbox per terminal rules; run `pnpm test`/`pnpm run` sandboxed).
- **Auth token hygiene:** Keep access JWTs strictly in React memory and rely on `HttpOnly` refresh cookies (`client_mode = 'cookie'`). Keep tokens out of `localStorage`, `sessionStorage`, and URL query strings.
- **TypeScript safety:** Use strict TypeScript with explicit API response types aligned to `openapi.yaml` and [`docs/API Documentation.md`](../../docs/API%20Documentation.md); narrow `unknown` rather than using `any`.
- **Accessibility & UX contracts:** Meet WCAG 2.1 AA (`Playwright` + `axe-core`, zero serious violations). Support keyboard-navigable citations announcing document and page (`UI-01`), PDF.js `bbox` scroll-into-view (`UI-02`), distinct abstention/conflict states (`UI-06`), and `tenant_settings.locale` formatting for dates, numbers, and currency.
- **SSE streaming:** Handle `id: {turn_id}:{seq}`, `Last-Event-ID` replay, `15 s` `ping` heartbeats, `sentences[].claim_id` on `event: answer`, and `SSE_STREAM_EXPIRED` gracefully.
