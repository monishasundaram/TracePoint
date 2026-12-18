# Testing TRACEPOINT

Run tests from the directories shown. Backend tests require a local PostgreSQL server and Python dependencies from `backend/requirements-dev.txt`; the test fixture refuses to run unless `TEST_DATABASE_URL` names a database ending in `_test`. It applies migrations to that database. Never point test runs at a development, staging, or production database.

## Backend suite

From `backend/` in PowerShell:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://tracepoint:tracepoint_dev_password@localhost:5432/tracepoint_test"
.\.venv\Scripts\python.exe -m pytest -q
```

The `test_acceptance_workflows.py` integration journey exercises workflows A–H in one test: signup/login and case creation; upload/hash/process/integrity; mapped timeline extraction and source lookup; graph construction; grounded assistant search; custody/audit verification; provenance-linked finding and PDF download; and member versus non-member permissions. Other integration tests isolate error cases, transitions, invalid uploads, chain tampering, and report section/hash behavior.

## Frontend checks

From `frontend/`:

```powershell
npm ci
npm run typecheck
npm test
npm run build
```

If API types need regeneration, start the backend and run `npm run api:types` (uses `http://127.0.0.1:8000/openapi.json` unless `TRACEPOINT_OPENAPI_URL` is set).

## Browser acceptance test

Install the Playwright Chromium binary once and start the backend API as described in README. Playwright starts the Next.js frontend automatically if it is not already running, and reuses an existing frontend in a local non-CI run. From `frontend/`, run:

```powershell
npx playwright install chromium
npm run e2e
```

The `workflows.spec.ts` journey exercises A–H against the running API (registration, login, case creation, evidence upload/hash/process, event mapping/source lookup, graph, grounded search, custody/audit verification, finding/report generation, and member isolation), then signs in through the browser and opens the case. `auth-investigation.spec.ts` separately covers signup/login and case creation in the UI. These tests create real rows in the configured backend database; use a disposable local database and remove test accounts/cases using normal administrative procedures. Set `E2E_BASE_URL` when the frontend is not at `http://127.0.0.1:3000`; custom frontend URLs must already be serving. Set `TRACEPOINT_E2E_API_ORIGIN` when the backend is not at `http://127.0.0.1:8000`.

## Workflow coverage map

| Workflow | Primary automated coverage |
|---|---|
| A — register, login, create/open | `test_auth.py`, `test_investigations.py`, Playwright journey |
| B — upload, validate, hash, process | `test_evidence.py`, integrated acceptance |
| C — extract/normalize timeline/source | `test_timeline.py`, integrated acceptance |
| D — graph and provenance | `test_graph.py`, integrated acceptance |
| E — grounded assistant/search | `test_assistant.py`, integrated acceptance |
| F — custody/audit hash chains | `test_audit_chain.py`, `test_evidence.py`, integrated acceptance |
| G — database-backed report/PDF/download | `test_findings_reports.py`, integrated acceptance |
| H — member access and isolation | route-protection and per-module tests, integrated acceptance |

Warnings from third-party deprecations do not imply a test failure; track them for dependency maintenance.
