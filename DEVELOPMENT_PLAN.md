# TRACEPOINT — Development Plan & Completion Checklist

Legend: ✅ done and verified · 🟡 written, not yet executed/tested · ⬜ not started · ⛔ known incomplete

**Rule:** an item is only ✅ when it has been *run*, not when the code exists. Written-but-unrun code is 🟡.

## Verification environment (important)

The assistant's sandbox has **no network access**, so it cannot `pip install` / `npm install`, start PostgreSQL, or run Playwright. Consequences:

- Code is written and statically checked where possible (e.g. `python -m py_compile`, import-graph checks on stdlib-only modules, pure-logic unit tests for hashing / timestamp parsing / hash-chain logic that need only the standard library).
- Everything requiring FastAPI, PostgreSQL, Next.js, or a browser is marked 🟡 until **you** run the commands given at the end of each phase and paste the output back. Failures you report get fixed before the next phase starts.
- No result in this project will be described as "tests passed" unless it was executed and the output seen.

## Prerequisites on your Windows 11 machine (needed from Phase 2)

| Tool | Version | Check |
|---|---|---|
| Python | 3.12 | `py -3.12 --version` |
| Node.js | 20 LTS | `node --version` |
| PostgreSQL | 16 (native installer) **or** Docker Desktop | `psql --version` |
| Git | any recent | `git --version` |

Redis is **not** required (ARCHITECTURE D1).

---

## Phases

### Phase 1 — Architecture, schema, structure, API spec
- ✅ `docs/ARCHITECTURE.md`
- ✅ `docs/DATABASE_SCHEMA.md`
- ✅ `docs/API_SPEC.md`
- ✅ `docs/DEVELOPMENT_PLAN.md`
- ✅ Repository folder scaffold
- ⬜ **Decision needed:** D4 (admin cannot read evidence unless a member). Default if no answer: as written.

### Phase 2 — Backend foundation, auth, PostgreSQL, investigations
Files: `backend/requirements*.txt`, `.env.example`, `app/main.py`, `app/core/{config,db,logging,errors,pagination}.py`, `app/models/*` (all 22 tables), Alembic `0001_initial` (enums, tables, indexes, triggers, DB roles), `app/security/{passwords,tokens,permissions}.py`, `app/api/v1/{auth,users,investigations,notes}.py`, services + repositories, `scripts/create_admin.py`, tests for registration/login/refresh/authz/investigation CRUD.
Exit criteria: `alembic upgrade head` succeeds on a fresh DB; Workflow A works via Swagger UI; route-walk authz test passes.

### Phase 3 — Evidence upload, storage, hashing, metadata
Files: `security/upload_validation.py`, `utils/hashing.py`, `services/storage.py` (+`LocalStorage`), `services/evidence_service.py`, `processors/{base,registry,pdf,image,csv_proc,json_proc,text}.py`, worker (`app/worker.py`), custody service with hash chain (needed here because uploads write custody entries), `api/v1/evidence.py`.
Exit criteria: Workflow B; duplicate detection; signature-mismatch rejection; reproducible re-processing test.

### Phase 4 — Timeline
Files: `timeline_engine/{timestamps,extract,grouping,export}.py`, `api/v1/events.py`, anomaly rules (baseline), tests (ambiguous dates, offsets, DST, naive values).
Exit criteria: Workflow C.

### Phase 5 — Graph ✅ (verified 2026-12-16)
Files: `graph_engine/{builder,rules,analysis,export}.py`, `intelligence/correlation.py`, `api/v1/graph.py`, entity extraction (IP/user/device from structured fields only).
Exit criteria: ✅ Workflow D; test that inferred edges can never be `verified`.
Verification: Alembic test database at `0005_graph (head)`; full suite `242 passed, 1 warning`. Graph tests cover structured-only entity extraction, idempotent correlation, same-investigation endpoint validation, inferred-edge review invariants, graph expansion/analysis, source inspection, and JSON/GraphML exports.

### Phase 6 — Frontend and dashboard ✅ (verified 2026-12-16)
Files: Next.js project, design tokens, layout/sidebar, auth pages, dashboard, investigation/evidence/timeline/graph/findings/custody/reports/admin pages, generated API types, Vitest + RTL tests.
Exit criteria: all 19 pages wired to the real API; no hard-coded results.
(Frontend pages for Phases 3–5 features are built here; backend endpoints exist before the UI that uses them.)

Verification: 19 App Router pages; OpenAPI declarations generated from `backend.app.openapi()` with `openapi-typescript`; `npm run typecheck` passed; `npm test` passed (5 tests, 3 files); `npm run build` passed. Access tokens stay in memory, refresh tokens remain HTTP-only cookies, and all data views use same-origin API requests with no synthetic results.

The Findings and Reports screens are now backed by the Phase 9 APIs and persist their data through the investigation-scoped services.

### Phase 7 — AI assistant ✅ (verified 2026-12-17)
Files: `app/ai/{retrieval,prompts,validator}.py`, `app/ai/providers/{base,anthropic,openai_compat}.py`, `app/api/v1/assistant.py`, assistant persistence models/migration, and interactive frontend assistant UI.
Exit criteria: Workflow E in both modes; validator test that fabricated references are removed; behaviour with no API key.
Verification: full backend suite `250 passed, 1 warning`; includes search-only and mocked-provider LLM workflows, deterministic SQL counts, stable citations, fabricated-reference removal, uncited-fact downgrade, membership checks, cross-investigation isolation, saved conversation history, and report-draft persistence. Frontend strict TypeScript passed; Vitest `5 passed` (3 files); production Next.js build passed. Generated OpenAPI declarations include the assistant contract. Search-only is the default with no configured key; provider keys remain environment-only.

### Phase 8 — Custody and integrity UI + verification ✅ (verified 2026-12-17)
Files: verification endpoints, `scripts/verify_chain.py`, tamper-detection tests (modify one row → verification names the first invalid `seq`), integrity UI.
Exit criteria: Workflow F.
Verification: full backend suite `250 passed, 1 warning`; custody tampering test identifies the first invalid sequence; `verify_chain.py` compiled and its CLI help ran successfully. Frontend strict typecheck, 5 tests (3 files), and production build passed. The CLI can check custody and audit chains and optionally compare an independently stored chain head.

### Phase 9 — Findings and reports ✅ (verified 2026-12-17)
Files: findings service/rules, `reporting/{data,builder,graph_drawing}.py`, reports endpoints and UI.
Exit criteria: ✅ Workflow G; PDF contains all 15 required sections generated from DB rows; embedded chain heads match live custody and audit chains.

Verification: `alembic upgrade head` succeeded; `reportlab>=4.2,<5` was installed from requirements; full backend suite `254 passed, 2 warnings in 47.66s`. Phase 9 integration tests cover finding CRUD/status/provenance, cross-investigation link rejection, all 15 PDF headings extracted from the generated DB-derived PDF, snapshot/live custody and audit head equality, download hash mismatch rejection, and membership protection. Frontend strict typecheck passed; Vitest `7 passed` (4 files, including two Phase 9 UI interactions); production Next.js build passed. OpenAPI declarations were regenerated from the running API and contain Findings and Reports routes. Warnings: Starlette's httpx test-client deprecation and PyMuPDF's deprecated `fitz` import.

### Phase 10 — Integration, e2e, deployment, docs 🟡 (implementation in progress)
Files: Backend A–H acceptance journey and dashboard APIs, Playwright browser smoke test, `README.md`, `LICENSE`, `CONTRIBUTING.md`, `TESTING.md`, `DEPLOYMENT.md`, `render.yaml`, `frontend/vercel.json`, synthetic dataset + `seed_demo.py` / `reset_demo.py`.
Exit criteria: all of Workflows A–H run together.

Progress: Added an integrated backend A–H acceptance journey, Playwright signup/login/create/open and full A–H live-server tests, synthetic CSV fixture, interactive demo seeder, dry-run-by-default synthetic-only soft reset, project/testing/contribution/deployment docs, and optional Render/Vercel configuration. Normalized standard `postgres://` / `postgresql://` inputs to the installed psycopg v3 driver for runtime and Alembic. User-provided Windows verification (2026-12-18): full backend suite `257 passed, 2 warnings in 40.62s`; `py_compile` passed for both demo scripts, the integrated journey and DB URL test; both demo CLI help commands passed. The venv-upgrade command itself returned Permission denied, but the existing `.venv` successfully ran the suite. Frontend strict typecheck passed; Vitest `7 passed` (4 files); production build passed. First live Playwright run: full A–H test passed; signup smoke returned 422 because its synthetic email used `example.test`; changed it to `example.com` and frontend typecheck passed. The latest user smoke-test rerun stopped immediately with `ERR_CONNECTION_REFUSED` at `127.0.0.1:3000` because the Next.js server was not running; no registration assertions executed in that run. Updated Playwright configuration to start/reuse Next.js automatically for the default local URL, and updated `TESTING.md`. A user screenshot then exposed dashboard summary/activity 404s: both requested routes were absent. Added authenticated `/dashboard/summary` and `/dashboard/activity` endpoints with investigation-membership scoping, real case/evidence/event/finding totals, recent case audit actions, and a UTC 14-day activity series; added route integration tests, updated the dashboard to render real recent activity, and corrected `API_SPEC.md`. After this fix, frontend strict typecheck, Vitest `7 passed` (4 files), and production build all pass. Backend py_compile/pytest could not be run in this execution session because its Python launcher/venv is unavailable, and the local API at port 8000 was not running for OpenAPI verification. Regenerating frontend OpenAPI declarations and runtime verification of the dashboard API and corrected Playwright browser flow remain pending. No deployment or publish was performed.

> Synthetic demo data is needed from Phase 3 onward for realistic testing, so `sample_data/` generation is started in Phase 3 and finished in Phase 10.

---

---

---

---

## Acceptance workflows

| ID | Workflow | Status |
|---|---|---|
| A | Register → Login → Create investigation → Open | ✅ |
| B | Upload → Validate → Store original → SHA-256 → Extract metadata → Save | ✅ |
| C | Extract events → Normalise → Timeline → Filter → Inspect source | ✅ |
| D | Correlate → Graph → Explore → Inspect sources | ✅ |
| E | Ask AI → Retrieve evidence → Grounded answer with refs | ✅ |
| F | Record activity → Hash-chained audit → Verify chain | ✅ |
| G | Generate report → Real DB data → PDF → Download | ✅ |
| H | Multi-user permissions → Unauthorised access blocked | ✅ |

## Module checklist

| Module | Status |
|---|---|
| 1 Auth & users | ✅ |
| 2 Investigations | ✅ |
| 3 Evidence management | ✅ |
| 4 Evidence analysis | ✅ |
| 5 Timeline | ✅ |
| 6 Graph | ✅ |
| 7 AI assistant | ✅ |
| 8 Custody & integrity | ✅ |
| 9 Findings & notes | ✅ |
| 10 Reports | ✅ |
| Advanced A–E (correlation, anomaly rules, graph analysis, classification, search) | ⬜ (rule-based baselines; none will be presented as validated AI) |

## Known limitations already decided (will appear in README)
- Hash-chained logs detect partial edits, not a fully recomputed chain by a privileged operator (ARCHITECTURE §7.3).
- AI output is assistive; prompt-injection through evidence text is mitigated, not eliminated.
- Object storage is not implemented; any deployment that stores evidence requires a persistent local disk with controlled access and tested backups.
- Supported file types are limited to PDF, TXT, CSV, JSON/JSONL, JPEG, PNG. No disk images, memory dumps, mailboxes, or archives.
- Timestamps without timezone information cannot be resolved to a true instant; they are flagged, never silently corrected.

## Risks
| Risk | Mitigation |
|---|---|
| Scope is very large for a solo build | Strict phase gating; each phase ends runnable. Advanced features only after core workflows pass. |
| Windows-specific issues (paths, file locks, native wheels) | Pure-Python choices where possible (D8), `pathlib`, avoid symlinks; test setup instructions on a clean checkout. |
| Hash-chain concurrency | Advisory lock per scope + concurrent-write test. |
| LLM output quality/cost | Deterministic router answers many questions with SQL; search-only fallback; strict output validator. |
