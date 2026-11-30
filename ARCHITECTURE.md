# TRACEPOINT — Architecture

> Turn Digital Evidence Into Understandable Intelligence.

Status: **Phase 1 (design).** Nothing in this document is claimed as implemented or tested yet. See `DEVELOPMENT_PLAN.md` for the checklist.

---

## 1. Principles that drive every design decision

1. **Original evidence is immutable.** Originals are written once, content-addressed, never opened for write again, never executed.
2. **Every derived fact carries provenance.** Evidence ID + processor name/version + config hash + locator (page / line / row / JSON pointer).
3. **Fact, inference, and opinion are different data types** — not just different labels in the UI. They are separate enum values in the database (`origin`, `basis`) and are rendered differently everywhere.
4. **The product works without AI.** Search, timeline, graph, integrity, and reports have no dependency on an LLM key.
5. **No fabricated data.** Dashboards and graphs are computed from rows. Empty database → empty states.
6. **Honest integrity claims.** A hash mismatch means "content differs from the recorded hash", not "tampering by a person".

---

## 2. System overview

```mermaid
flowchart LR
  subgraph Browser
    UI[Next.js App Router UI<br/>Tailwind + shadcn/ui<br/>React Flow + Recharts]
  end

  subgraph Vercel
    NX[Next.js server<br/>rewrites /api/* → backend<br/>same-origin to browser]
  end

  subgraph Render["Backend (Render / local)"]
    API[FastAPI /api/v1]
    SVC[Services layer<br/>authz • business rules • transactions]
    W[In-process job worker<br/>polls evidence_processing_jobs]
    subgraph Engines
      PR[Processors<br/>pdf • image • csv • json • txt]
      TL[Timeline engine]
      GR[Graph engine<br/>NetworkX]
      IN[Intelligence<br/>correlation • anomaly rules • classifier]
      AI[AI assistant<br/>retrieval • provider adapters • validator]
      RP[Report builder<br/>ReportLab]
    end
    CH[Custody / audit chain service]
  end

  DB[(PostgreSQL<br/>FTS • optional pgvector)]
  FS[(Evidence storage<br/>originals / derived / reports)]
  LLM[(LLM provider<br/>optional)]

  UI --> NX --> API
  API --> SVC
  SVC --> DB
  SVC --> CH --> DB
  SVC --> FS
  SVC --> W
  W --> PR --> DB
  PR --> FS
  SVC --> TL & GR & IN & RP
  SVC --> AI --> LLM
  AI --> DB
```

### Request path
Browser → Next.js (`/api/*` rewrite) → FastAPI. The browser only ever talks to one origin, which removes CORS and third-party-cookie problems in production. CORS is still configured on the backend for local development and for direct API use.

---

## 3. Decisions, and where they differ from the master prompt

| # | Master prompt said | Decision | Reason |
|---|---|---|---|
| D1 | "Celery and Redis when necessary" | **Not necessary.** Jobs live in the `evidence_processing_jobs` table; an in-process worker claims them with `SELECT … FOR UPDATE SKIP LOCKED`. Redis is not required. | Celery has no official Windows support, and a Postgres-backed queue gives durability, retries, and an audit trail with zero extra infrastructure. The worker interface is isolated so Celery/RQ can replace it later. |
| D2 | JWT or other secure session | **Short-lived access JWT (15 min, held in memory) + rotating refresh token in an httpOnly, `SameSite=Strict`, path-scoped cookie.** Refresh tokens stored hashed (`refresh_tokens`), with reuse detection by token family. | State-changing API calls authenticate with the `Authorization` header, not cookies, so CSRF does not apply to them. Only `/auth/refresh` uses the cookie. |
| D3 | "Secure password hashing" | **Argon2id** (`argon2-cffi`, has Windows wheels). Lockout after repeated failures. | Current best practice. |
| D4 | Roles: Administrator, Investigator | Global roles as specified. **Evidence access is by investigation membership only.** Administrators manage users and see investigation metadata and audit logs, but cannot read evidence content unless added as a member (which is itself audited). | Separation of duties; matches "never allow one investigator to access another's restricted evidence". **Needs your confirmation.** |
| D5 | 17 tables | 17 as specified **plus 5 supporting tables**: `refresh_tokens`, `entities`, `evidence_chunks`, `finding_links`, `event_annotations`. | Graph nodes for people/devices/IPs, retrieval chunks, finding provenance, and timeline annotations need first-class storage. |
| D6 | "Append-only at the application level" | Application-level **plus** database enforcement: `BEFORE UPDATE OR DELETE` triggers raise an exception on `chain_of_custody` and `audit_logs`, and the runtime DB role has `INSERT, SELECT` only. | Cheap and stronger. Still not tamper-proof (see §7.3). |
| D7 | PostgreSQL + "optional pgvector" | **Postgres full-text search is the baseline retrieval.** pgvector is an optional migration enabled by a flag. | pgvector needs a separate native install on Windows; FTS has no extra dependency and is explainable. |
| D8 | File type validation | **Pure-Python signature checks** (no `libmagic`). | `python-magic` is painful on Windows. The six supported formats have simple, checkable signatures; text formats are validated by strict decode + parse. |
| D9 | Typed API integration | Frontend types are **generated from FastAPI's OpenAPI schema** (`openapi-typescript`) and data fetching uses **TanStack Query**. | Prevents frontend/back-end drift. Two small additions beyond the listed stack. |
| D10 | PDF graph in report | Graph drawn directly with ReportLab graphics from NetworkX layout coordinates. | Avoids a matplotlib dependency. |
| D11 | Delete investigation "subject to retention" | **Soft delete** (`deleted_at`). Hard purge only via an admin script, only for closed investigations past a configurable retention period, and the purge itself is logged to the system audit chain. | Custody records must not dangle. |

---

## 4. Repository layout

```
tracepoint/
├─ README.md
├─ LICENSE  CONTRIBUTING.md  .gitignore  .env.example
├─ docs/                        ARCHITECTURE • DATABASE_SCHEMA • API_SPEC • DEVELOPMENT_PLAN • TESTING • DEPLOYMENT
├─ sample_data/                 SYNTHETIC demo files + generator script
├─ storage/                     local evidence store (git-ignored)
│  ├─ originals/                content-addressed, write-once
│  ├─ derived/                  previews, extracted text, per processing job
│  └─ reports/                  generated PDFs
├─ backend/
│  ├─ app/
│  │  ├─ main.py                app factory, middleware, router mount
│  │  ├─ core/                  config (pydantic-settings), logging, db session, errors, pagination
│  │  ├─ api/v1/                routers: auth, users, investigations, evidence, events, graph,
│  │  │                         assistant, findings, notes, custody, audit, reports, dashboard, admin
│  │  ├─ models/                SQLAlchemy 2.0 models
│  │  ├─ schemas/               Pydantic v2 request/response models
│  │  ├─ repositories/          query layer (no business rules)
│  │  ├─ services/              business rules, authz checks, transactions
│  │  ├─ processors/            base.py, registry.py, pdf.py, image.py, csv_proc.py, json_proc.py, text.py
│  │  ├─ timeline_engine/       timestamp parsing/normalisation, event extraction, grouping, export
│  │  ├─ graph_engine/          builder, rules, analysis (components, centrality), export
│  │  ├─ intelligence/          correlation rules, anomaly rules, evidence classifier, search
│  │  ├─ ai/                    router (intent), retrieval, prompts, validator, providers/{base,anthropic,openai_compat}
│  │  ├─ reporting/             data assembly, ReportLab builder, graph drawing
│  │  ├─ security/              passwords, tokens, permissions, rate limits, upload validation, storage paths
│  │  └─ utils/                 hashing, time, ids, canonical JSON
│  ├─ migrations/               Alembic
│  ├─ scripts/                  seed_demo.py, reset_demo.py, verify_chain.py, purge_investigation.py
│  ├─ tests/{unit,integration}/
│  ├─ requirements.txt  requirements-dev.txt  alembic.ini  .env.example
├─ frontend/
│  ├─ app/                      (auth)/login, register • (app)/dashboard, investigations/[id]/{evidence,timeline,graph,assistant,findings,custody,reports}, admin/users, profile, settings
│  ├─ components/{ui,layout,dashboard,investigations,evidence,timeline,graph,assistant,reports}
│  ├─ hooks/  lib/  services/  types/  styles/  public/  tests/
│  ├─ tailwind.config.ts  next.config.mjs  package.json  vercel.json
└─ e2e/                         Playwright
```

---

## 5. Evidence pipeline (Workflow B/C)

```
Upload (multipart, streamed)
 ├─ 1. Authz: caller is a member of the investigation
 ├─ 2. Stream to temp file in storage/tmp, computing SHA-256 + counting bytes (enforces MAX_UPLOAD_BYTES while streaming)
 ├─ 3. Validate: extension allow-list, signature check, strict decode/parse for text formats
 ├─ 4. Duplicate check: same sha256 in this investigation → flagged, requires explicit confirm (`allow_duplicate=true`), stored as a record with duplicate_of_id and NO second blob
 ├─ 5. Atomic move into originals/<investigation_uuid>/<sha256[0:2]>/<sha256>  (file mode read-only where the OS allows)
 ├─ 6. ONE DB transaction: evidence row + custody entry UPLOADED (with sha256) + audit entry + processing job (queued)
 └─ 7. Worker claims job → processor → evidence_metadata, evidence_chunks, events, derived artifacts → job succeeded/failed
```

- User-supplied filenames are stored for display only (`original_filename`), never used in a filesystem path. Disk paths derive from UUIDs/hashes, so path traversal is structurally impossible rather than filtered.
- Files are opened read-only by processors. No `eval`, no subprocess on uploaded content, no archive extraction.
- **Reproducibility:** each job records `processor_name`, `processor_version`, `config` + `config_hash`, and `input_sha256`. Re-running with the same triple must yield identical metadata/events; tests assert this.
- Event extraction is idempotent via `events.dedupe_key = sha256(evidence_id | locator | timestamp_text)`.
- Failures are explicit: `error_code` (`CORRUPT_FILE`, `UNSUPPORTED_FEATURE`, `ENCRYPTED_PDF`, `NO_TIMESTAMP_COLUMN`, …) and a human-readable `error_message`.
- Missing metadata is stored as `presence='absent'` (e.g. an image without EXIF) — never silently omitted, never invented.

### Supported formats (Phase 3)
| Type | Library | Extracted |
|---|---|---|
| PDF | PyMuPDF | page text with page locators, document properties, page count, encryption flag |
| JPEG/PNG | Pillow | dimensions, mode, format, EXIF (JPEG) incl. camera make/model/datetime where present, PNG text chunks |
| CSV | stdlib `csv` | columns, row count, timestamp-column candidates; events only from investigator-confirmed column mapping |
| JSON / JSONL | stdlib `json` | structure summary, event array detection; events only from configured timestamp field (JSON Pointer) |
| TXT | stdlib | text chunks with line locators; timestamp patterns from a documented regex set |

---

## 6. Timeline engine

- **Internal time:** `occurred_at_utc` (`timestamptz`).
- **Original preserved:** `original_timestamp_text`, `original_tz`, `tz_basis`.
- `tz_basis` ∈ `explicit_offset` (source string had an offset/Z) · `configured` (investigator set the source timezone) · `assumed_utc` (naive timestamp, no config — flagged in UI) · `none`.
- `timestamp_status` ∈ `parsed` · `missing` · `ambiguous` (e.g. `03/04/2026`) · `invalid`. Ambiguous and naive values are **never silently guessed**: the mapping UI requires a date-order and timezone choice, and the choice is stored in the job config.
- `origin` ∈ `extracted` · `manual` · `inferred`; DB `CHECK` constraints require evidence+job for extracted, an author for manual, and `inferred_from` for inferred.
- Grouping: `group_key` (rule-generated, e.g. same source + same minute bucket) — deterministic and explainable.
- Export: CSV and JSON including original timestamp text and provenance columns.

---

## 7. Integrity and chain of custody (Workflow F)

### 7.1 Chains
- `chain_of_custody` — evidence-scoped events (UPLOADED, ACCESSED, PROCESSED, ANALYZED, HASH_VERIFIED, EXPORTED, REPORT_INCLUDED, …).
- `audit_logs` — general actions (login, CRUD, permission denials, report generation, admin actions).
- Both tables are hash-chained **per scope**: custody per investigation; audit per investigation or `system`.

### 7.2 Entry hash
```
entry_hash = SHA-256( canonical_json({
  scope, seq, prev_hash, occurred_at (UTC ISO-8601, µs), actor_id,
  action, target_type, target_id, evidence_id, details }) )
```
- `canonical_json`: UTF-8, sorted keys, no whitespace, explicit `null`, no floats in hashed fields (decimals as strings).
- `seq` is assigned inside the same transaction under `pg_advisory_xact_lock(hash(scope))`, so concurrent writers cannot fork a chain. The genesis entry has `prev_hash = 64 zeros`.
- `occurred_at` is set by the server (`clock_timestamp()` in the same transaction), never by the client.
- **Verification** recomputes every entry hash and checks `prev_hash` linkage, `seq` contiguity, and that the latest chain head matches the head recorded in the most recent report snapshot.

### 7.3 Limitations (to be stated in README and in every PDF report)
- Someone with database-owner access can disable triggers, rewrite rows **and** recompute all hashes; hash chaining detects *partial* edits, not a fully recomputed chain.
- The chain is only as trustworthy as the host and its clock. There is no external timestamping authority or write-once medium in the baseline.
- Mitigation available later: periodically publish the chain head (e.g. in a report, an e-mail, a Git commit, or an RFC 3161 timestamp). Reports already embed the chain head.
- A hash **mismatch** is reported as `integrity_status = mismatch` ("current content differs from the hash recorded at upload"). The UI and reports explicitly state that this does not establish cause, intent, or malicious modification; `missing` (file not found) is a separate status.

---

## 8. Relationship graph engine (Workflow D)

Nodes: `evidence`, `event`, `entity` (person/device/application/ip_address/account/other).
Every edge has `basis`:

| basis | Meaning | Examples |
|---|---|---|
| `verified` | Derivable deterministically from system records | identical SHA-256 (`duplicate_of`); event extracted from evidence (`connected_through_event`); entity extracted from a structured field |
| `inferred` | Produced by a named heuristic; carries `rule_id`, `rationale`, `confidence`, supporting record IDs | same EXIF device model; same IP string in two files; events within N seconds |
| `manual` | Asserted by an investigator; carries author and rationale | "derived from" |

Rules are versioned (`R-HASH-DUP`, `R-EVENT-SOURCE`, `R-META-SHARED`, `R-TIME-PROX`, `R-ENTITY-MENTION`, …). Inferred edges start as `status = proposed` and are shown dashed in the UI with a persistent "INFERRED — not proof" badge; investigators can accept or reject them. **A shared attribute is never promoted to `verified`.**

NetworkX builds an in-memory `MultiDiGraph` per request from rows; analyses: weakly connected components, degree and betweenness centrality, k-hop expansion, shortest path. Export: node-link JSON and GraphML.

---

## 9. AI assistant (Workflow E)

```
question
 ├─ Intent router (deterministic): date-range, keyword, missing-timestamp, count/list questions → answered directly from SQL, no LLM
 ├─ Retrieval: Postgres FTS over evidence_chunks, events, findings, notes (ts_rank) + metadata filters (+ optional vectors)
 ├─ Context pack: top-K records, each tagged with a stable reference, e.g. [EV-0003 p.2], [EVT-0041], [REL-0007]
 ├─ Provider adapter (Anthropic / OpenAI-compatible, env-configured) — prompt requires JSON output with sections:
 │     facts[] • observations[] • hypotheses[] • recommendations[] • insufficient_evidence[]   (each item cites refs)
 ├─ Validator: every cited ref must exist in the retrieved set AND belong to this investigation; invalid items are dropped/flagged;
 │     facts without any citation are downgraded to observations; guilt/culpability language is blocked
 └─ Response stored in ai_messages with retrieval trace, citations, provider/model, validation result
```
- Without an API key the assistant runs in **search mode**: same retrieval and citations, no generated prose; the UI says so.
- Every response is labelled "AI-assisted analysis — not forensic proof".
- Only records of the selected investigation are retrievable; the investigation filter is applied in SQL, not in the prompt.
- Evidence text is **untrusted input** (prompt-injection risk): it is delimited in the prompt, the model is told it is data, and outputs are validated as above. This reduces but does not eliminate the risk; documented in the README.

---

## 10. Security model

- **AuthN:** Argon2id, lockout, access JWT (15 min) + rotating hashed refresh tokens.
- **AuthZ:** one `require_membership(investigation_id, min_role)` dependency used on **every** investigation-scoped route; a test enumerates all routes and fails if one under `/investigations/{id}` lacks it. Non-members get `404` (not `403`) to avoid confirming existence.
- **Uploads:** size limit enforced during streaming, extension + signature checks, no execution, no archive extraction, random storage keys.
- **Transport/headers:** CORS allow-list from env; security headers (`X-Content-Type-Options`, `Content-Security-Policy` on Next.js, `Referrer-Policy`); evidence downloads served with `Content-Disposition: attachment` and `nosniff`; image previews are re-encoded thumbnails, not the original bytes.
- **Rate limits:** `slowapi` on auth, upload, and assistant endpoints.
- **Secrets:** environment only; `.env` git-ignored; nothing secret in `NEXT_PUBLIC_*`.
- **Errors:** uniform JSON error envelope; no stack traces in responses; structured JSON logs with request IDs.

---

## 11. Design system (tokens)

| Token | Value | Use |
|---|---|---|
| `bg` | `#050505` | page background |
| `sidebar` | `#090B12` | navigation |
| `primary` | `#173FAD` | fills (buttons, active states) with white text (≈ 8.9:1) |
| `accent` | `#456FF0` | links, focus rings, chart strokes, text on dark (≈ 4.7:1) |
| `text` | `#F5F7FA` | primary text |
| `muted` | `#9299A8` | secondary text (≈ 7:1 on `bg`) |
| `glass` | `rgba(255,255,255,0.045)` | panels |
| `glass-border` | `rgba(255,255,255,0.09)` | panel borders |
| `success` / `warning` / `critical` | `#22C55E` / `#F59E0B` / `#EF4444` | status |

**Accessibility note:** `#173FAD` on `#050505` has only ≈ 2.3:1 contrast, so it is used for **fills and borders, never for text or thin icons on dark surfaces**; `#456FF0` is used wherever blue must be readable.

Rules: glass only on cards, floating inspectors, modals, graph detail panels, and nav; `backdrop-filter` blur ≤ 16 px; one spacing scale (4 px base); Inter via `next/font`; Lucide icons; motion limited to page-transition fades and hover states, honouring `prefers-reduced-motion`. Evidence-origin colours are consistent app-wide: extracted = accent, manual = muted-white, inferred = warning with dashed styling.

---

## 12. Local and deployed runtime

- **Windows 11 local:** Python 3.12, Node 20 LTS, PostgreSQL 16 (native installer or Docker Desktop). No Redis, no Celery. One command each for backend, frontend; the worker starts inside the API process (`WORKER_MODE=inline`) or separately (`python -m app.worker`).
- **Deploy:** frontend on Vercel (rewrites to backend URL), backend on Render, managed PostgreSQL. Render's default filesystem is ephemeral, so **uploaded evidence will be lost on redeploy/restart unless a persistent disk or object storage is used.** The storage layer is behind a `StorageBackend` interface; Phase 3 ships `LocalStorage`; an S3-compatible backend is a planned, separately tracked item and will be marked incomplete until implemented and tested.
