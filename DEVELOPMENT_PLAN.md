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

### Phase 5 — Graph
Files: `graph_engine/{builder,rules,analysis,export}.py`, `intelligence/correlation.py`, `api/v1/graph.py`, entity extraction (IP/user/device from structured fields only).
Exit criteria: Workflow D; test that inferred edges can never be `verified`.

### Phase 6 — Frontend and dashboard
Files: Next.js project, design tokens, layout/sidebar, auth pages, dashboard, investigation/evidence/timeline/graph/findings/custody/reports/admin pages, generated API types, Vitest + RTL tests.
Exit criteria: all 19 pages wired to the real API; no hard-coded results.
(Frontend pages for Phases 3–5 features are built here; backend endpoints exist before the UI that uses them.)

### Phase 7 — AI assistant
Files: `ai/{router,retrieval,prompts,validator}.py`, `ai/providers/{base,anthropic,openai_compat}.py`, `api/v1/assistant.py`, UI components.
Exit criteria: Workflow E in both modes; validator test that fabricated references are removed; behaviour with no API key.

### Phase 8 — Custody and integrity UI + verification
Files: verification endpoints, `scripts/verify_chain.py`, tamper-detection tests (modify one row → verification names the first invalid `seq`), integrity UI.
Exit criteria: Workflow F.

### Phase 9 — Findings and reports
Files: findings service/rules, `reporting/{data,builder,graph_drawing}.py`, reports endpoints and UI.
Exit criteria: Workflow G; PDF contains all 15 required sections generated from DB rows; embedded chain head matches live chain.

### Phase 10 — Integration, e2e, deployment, docs
Files: Playwright journeys (A–H), `README.md`, `LICENSE`, `CONTRIBUTING.md`, `TESTING.md`, `DEPLOYMENT.md`, `render.yaml`, `vercel.json`, synthetic dataset + `seed_demo.py` / `reset_demo.py`.
Exit criteria: all of Workflows A–H run together.

> Synthetic demo data is needed from Phase 3 onward for realistic testing, so `sample_data/` generation is started in Phase 3 and finished in Phase 10.

---

## Acceptance workflows

| ID | Workflow | Status |
|---|---|---|
| A | Register → Login → Create investigation → Open | ⬜ |
| B | Upload → Validate → Store original → SHA-256 → Extract metadata → Save | ⬜ |
| C | Extract events → Normalise → Timeline → Filter → Inspect source | ⬜ |
| D | Correlate → Graph → Explore → Inspect sources | ⬜ |
| E | Ask AI → Retrieve evidence → Grounded answer with refs | ⬜ |
| F | Record activity → Hash-chained audit → Verify chain | ⬜ |
| G | Generate report → Real DB data → PDF → Download | ⬜ |
| H | Multi-user permissions → Unauthorised access blocked | ⬜ |

## Module checklist

| Module | Status |
|---|---|
| 1 Auth & users | ⬜ |
| 2 Investigations | ⬜ |
| 3 Evidence management | ⬜ |
| 4 Evidence analysis | ⬜ |
| 5 Timeline | ⬜ |
| 6 Graph | ⬜ |
| 7 AI assistant | ⬜ |
| 8 Custody & integrity | ⬜ |
| 9 Findings & notes | ⬜ |
| 10 Reports | ⬜ |
| Advanced A–E (correlation, anomaly rules, graph analysis, classification, search) | ⬜ (rule-based baselines; none will be presented as validated AI) |

## Known limitations already decided (will appear in README)
- Hash-chained logs detect partial edits, not a fully recomputed chain by a privileged operator (ARCHITECTURE §7.3).
- AI output is assistive; prompt-injection through evidence text is mitigated, not eliminated.
- Render's default disk is ephemeral; S3-compatible storage backend is ⛔ **not planned for Phase 3** and will be added only if time allows; until then, deployed uploads need a persistent disk.
- Supported file types are limited to PDF, TXT, CSV, JSON/JSONL, JPEG, PNG. No disk images, memory dumps, mailboxes, or archives.
- Timestamps without timezone information cannot be resolved to a true instant; they are flagged, never silently corrected.

## Risks
| Risk | Mitigation |
|---|---|
| Scope is very large for a solo build | Strict phase gating; each phase ends runnable. Advanced features only after core workflows pass. |
| Windows-specific issues (paths, file locks, native wheels) | Pure-Python choices where possible (D8), `pathlib`, avoid symlinks; test setup instructions on a clean checkout. |
| Hash-chain concurrency | Advisory lock per scope + concurrent-write test. |
| LLM output quality/cost | Deterministic router answers many questions with SQL; search-only fallback; strict output validator. |
