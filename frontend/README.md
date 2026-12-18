# Tracepoint frontend

Plain-local Next.js App Router UI for the Tracepoint FastAPI service. This project is not connected to a hosted site or remote Git service.

## Local development

1. Start the backend at `http://127.0.0.1:8000` and ensure its database is ready.
2. In this directory, run `npm install` and then `npm run dev`.
3. Open `http://localhost:3000`.

The Next.js rewrite proxies `/api/v1/*` to `TRACEPOINT_API_ORIGIN`, defaulting to `http://127.0.0.1:8000`. Set that variable in `.env.local` only when the local backend uses another origin. Browser requests remain same-origin. Access tokens are kept in React memory; refresh tokens remain in the backend's HTTP-only cookie.

## Checks

- `npm test` — Vitest and Testing Library.
- `npm run typecheck` — strict TypeScript checks.
- `npm run build` — production Next.js build.
- `npm run api:types` — generate `types/openapi.d.ts` from the running backend OpenAPI endpoint (override with `TRACEPOINT_OPENAPI_URL`).

Some screens target documented later-phase backend routes. They make real requests and show backend errors or empty states; they never insert sample records to make a page appear populated.
