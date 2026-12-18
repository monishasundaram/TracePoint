# TRACEPOINT — API Specification (v1)

Base path: `/api/v1`. Live, authoritative documentation is FastAPI's Swagger UI at `/docs` and the OpenAPI JSON at `/openapi.json`; the frontend's TypeScript types are generated from it. This file is the design contract that the implementation must match.

## Conventions

**Auth.** `Authorization: Bearer <access_jwt>` on everything except `register`, `login`, `refresh`, `health`. Refresh uses an httpOnly cookie (`SameSite=Strict`, `Path=/api/v1/auth`).

**Roles.** `A` = administrator · `I` = any authenticated user · `M` = member of the investigation · `L` = lead of the investigation. Non-members receive `404` on investigation-scoped routes.

**Pagination.** `?page=1&page_size=25` (max 100) → `{ "items": [...], "total": 0, "page": 1, "page_size": 25 }`. Sorting: `?sort=field` / `-field`.

**Errors.**
```json
{ "error": { "code": "VALIDATION_ERROR", "message": "…", "details": [ { "field": "title", "issue": "too short" } ], "request_id": "…" } }
```
Codes: `VALIDATION_ERROR` 422 · `UNAUTHENTICATED` 401 · `FORBIDDEN` 403 · `NOT_FOUND` 404 · `CONFLICT` 409 · `FILE_TOO_LARGE` 413 · `UNSUPPORTED_FILE_TYPE` 415 · `FILE_SIGNATURE_MISMATCH` 422 · `DUPLICATE_EVIDENCE` 409 · `RATE_LIMITED` 429 · `AI_NOT_CONFIGURED` 503 (search mode still works).

## Auth and users (Module 1)

| Method | Path | Who | Notes |
|---|---|---|---|
| POST | `/auth/register` | public | Creates `investigator`. First-ever user becomes `administrator` only if `ALLOW_BOOTSTRAP_ADMIN=true`; otherwise use `scripts/create_admin.py`. Password policy: ≥ 12 chars, not in a common-password list, not equal to email. |
| POST | `/auth/login` | public | Returns `{access_token, expires_in, user}`; sets refresh cookie. Rate-limited, lockout after N failures. |
| POST | `/auth/refresh` | cookie | Rotates refresh token; reuse of a revoked token revokes the family. |
| POST | `/auth/logout` | I | Revokes the refresh family; clears cookie. |
| GET | `/users/me` | I | Profile. |
| PATCH | `/users/me` | I | `display_name`. |
| POST | `/users/me/password` | I | Requires current password; revokes other sessions. |
| GET | `/users` | A (members' picker: I, limited fields) | List/search users. |
| PATCH | `/users/{id}` | A | Activate/deactivate, change role. Cannot remove the last administrator. |

## Investigations (Module 2)

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/investigations` | I | Only those the caller is a member of. Filters: `status`, `tag`, `q`, `member=me`. |
| POST | `/investigations` | I | Creator becomes `lead`; assigns `case_number`. |
| GET | `/investigations/{id}` | M | With counts (evidence, events, findings). |
| PATCH | `/investigations/{id}` | L | title, description, status, tags. |
| POST | `/investigations/{id}/archive` · `/unarchive` | L | |
| DELETE | `/investigations/{id}` | L (A for admin-purge flow) | Soft delete; blocked unless status is `closed`/`archived`; audited. |
| GET/POST | `/investigations/{id}/members` | M / L | Add by user id with `member_role`. |
| DELETE | `/investigations/{id}/members/{user_id}` | L | Cannot remove last lead. |
| GET | `/investigations/{id}/history` | M | Audit entries for this investigation. |
| GET/POST | `/investigations/{id}/notes` | M | |
| PATCH/DELETE | `/investigations/{id}/notes/{note_id}` | author or L | Edit/delete are audited. |

## Evidence (Modules 3 & 4)

| Method | Path | Who | Notes |
|---|---|---|---|
| POST | `/investigations/{id}/evidence` | M | `multipart/form-data`, one or many `files[]`, optional `description`, `tags`, `allow_duplicate`. Returns per-file result: `created` / `rejected` with code. Progress is client-side (XHR upload events). |
| GET | `/investigations/{id}/evidence` | M | Filters: `type`, `status`, `integrity`, `tag`, `category`, `q` (FTS), `uploaded_by`. |
| GET | `/investigations/{id}/evidence/{eid}` | M | Metadata, status, latest job, integrity. Writes `ACCESSED` custody entry. |
| PATCH | `/investigations/{id}/evidence/{eid}` | M | `description`, `tags`, `category` only. Never touches the file. |
| GET | `/investigations/{id}/evidence/{eid}/download` | M | Original bytes, `attachment` + `nosniff`; writes `DOWNLOADED` custody entry. |
| GET | `/investigations/{id}/evidence/{eid}/preview` | M | Re-encoded image thumbnail or text excerpt (never raw original). |
| GET | `/investigations/{id}/evidence/{eid}/metadata` | M | Grouped by namespace, includes `presence: absent` rows. |
| GET | `/investigations/{id}/evidence/{eid}/content` | M | Extracted text chunks with locators (paged). |
| GET | `/investigations/{id}/evidence/{eid}/columns` | M | CSV/JSON field candidates + timestamp-column suggestions. |
| PUT | `/investigations/{id}/evidence/{eid}/mapping` | M | Timestamp column/field, source timezone, date order, title/description columns. Validated; stored in `processing_config`. |
| POST | `/investigations/{id}/evidence/{eid}/analyze` | M | Queues `analyze`/`reprocess` job → `202 {job_id}`. |
| GET | `/investigations/{id}/evidence/{eid}/jobs` | M | Job history with processor name/version, status, errors. |
| POST | `/investigations/{id}/evidence/{eid}/verify` | M | Recalculates SHA-256 of stored original; compares with recorded hash; updates `integrity_status`; custody entry `HASH_VERIFIED`. |
| POST | `/investigations/{id}/evidence/verify-all` | L | Queues `verify_hash` jobs for all evidence. |
| GET | `/investigations/{id}/jobs` | M | Pending/running/failed overview. |

## Timeline (Module 5)

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/investigations/{id}/events` | M | Filters: `from`, `to` (UTC), `evidence_id[]`, `origin[]`, `timestamp_status[]`, `category`, `q`, `group_key`. Sorted by time; events with missing timestamps returned in a separate `undated` bucket when `include_undated=true`. |
| GET | `/investigations/{id}/events/{event_id}` | M | Includes source evidence reference, locator, raw record, annotations. |
| POST | `/investigations/{id}/events` | M | Manual event (`origin=manual`); timestamp + timezone required. |
| PATCH/DELETE | `/investigations/{id}/events/{event_id}` | author or L | Only `manual` events are editable/deletable. Extracted events are read-only (re-extract instead). |
| POST | `/investigations/{id}/events/{event_id}/annotations` | M | |
| POST | `/investigations/{id}/timeline/extract` | M | Re-run extraction for evidence ids with current mapping → jobs. |
| GET | `/investigations/{id}/timeline/compare` | M | `evidence_id=a&evidence_id=b` → aligned events + overlaps/gaps. |
| GET | `/investigations/{id}/timeline/anomalies` | M | Rule-based findings (rule id, description, supporting event ids). Labelled "heuristic". |
| GET | `/investigations/{id}/timeline/export` | M | `?format=csv|json`; writes `EXPORTED` custody entries. |

## Graph (Module 6)

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/investigations/{id}/graph` | M | Nodes + edges (`basis`, `status`, `rule_id`, `rationale`, `confidence`). Filters: `node_type[]`, `basis[]`, `relation_type[]`, `q`, `include_rejected`. |
| GET | `/investigations/{id}/graph/nodes/{type}/{node_id}` | M | Node detail + source records. |
| GET | `/investigations/{id}/graph/expand` | M | `node=type:id&hops=1..3`. |
| GET | `/investigations/{id}/graph/analysis` | M | Components, degree/betweenness centrality, clusters. |
| POST | `/investigations/{id}/graph/correlate` | M | Runs correlation rules → proposes `inferred` edges; returns counts per rule. |
| POST | `/investigations/{id}/relationships` | M | Manual relationship with mandatory rationale. |
| PATCH | `/investigations/{id}/relationships/{rid}` | M | Accept / reject proposed edge (records reviewer). |
| POST/GET | `/investigations/{id}/entities` | M | Manual entity create; list. |
| GET | `/investigations/{id}/graph/export` | M | `?format=json|graphml`. |

## AI assistant (Module 7)

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/assistant/status` | I | `{provider, configured, mode: "llm"|"search_only"}`. No secrets. |
| GET/POST | `/investigations/{id}/assistant/conversations` | M | |
| GET | `/investigations/{id}/assistant/conversations/{cid}` | M | Messages with citations. |
| POST | `/investigations/{id}/assistant/conversations/{cid}/messages` | M | `{content}` → assistant message (see below). Rate-limited. |
| POST | `/investigations/{id}/assistant/search` | M | Hybrid search only (keyword + metadata filters + optional vectors) with source records; no generation. |
| POST | `/investigations/{id}/assistant/report-draft` | M | Preliminary narrative draft from findings/timeline with citations; stored as a draft, not a finding. |

Assistant response shape:
```json
{
  "id": "…", "mode": "deterministic|search_only|llm",
  "content": "…",
  "sections": { "facts": [{"text":"…","refs":["EV-0003 p.2"]}], "observations": [], "hypotheses": [], "recommendations": [], "insufficient_evidence": [] },
  "citations": [{ "ref": "EV-0003", "record_type": "evidence_chunk", "record_id": "…", "locator": {"page": 2} }],
  "validation": { "dropped_refs": [], "downgraded": 0 },
  "disclaimer": "AI-assisted analysis — not forensic proof."
}
```

## Findings (Module 9)

| Method | Path | Who | Notes |
|---|---|---|---|
| GET/POST | `/investigations/{id}/findings` | M | Filters: `status`, `category`, `q`. |
| GET/PATCH | `/investigations/{id}/findings/{fid}` | M | Includes linked evidence/events/entities/relationships with the related timeline events and graph nodes. |
| PUT | `/investigations/{id}/findings/{fid}/links` | M | Replace links with per-link `observation`. |
| POST | `/investigations/{id}/findings/{fid}/status` | M | Transition rules enforced (e.g. `confirmed` requires ≥ 1 link and confidence ≠ `undetermined`). |

Create accepts `{title, category?, summary, confidence?, limitations?}`; new findings start in `draft`. Patch accepts those editable fields. Link replacement accepts `{links:[{link_type,target_id,observation?}]}` where `link_type` is `evidence|event|entity|relationship`. Every target is verified to belong to the same investigation; foreign or missing targets return `404`. A finding under review or confirmed must have determined confidence; confirmation additionally requires at least one source link. Only the documented status transitions are allowed. Mutations are audited.

## Custody, integrity, audit (Module 8)

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/investigations/{id}/custody` | M | Filters: `evidence_id`, `action`, `actor`, date range. |
| GET | `/investigations/{id}/evidence/{eid}/custody` | M | Per-evidence timeline of custody. |
| POST | `/investigations/{id}/custody/verify` | M | Verifies the hash chain → `{valid, entries_checked, first_invalid_seq, head_hash}`. |
| GET | `/investigations/{id}/integrity` | M | Summary: counts by `integrity_status`, last verification time. |
| GET | `/investigations/{id}/audit` | M | Investigation-scope audit entries. |
| GET | `/admin/audit` | A | System-scope audit entries. |
| POST | `/admin/audit/verify` | A | Verifies the system chain. |

## Reports (Module 10)

| Method | Path | Who | Notes |
|---|---|---|---|
| POST | `/investigations/{id}/reports` | M | Options: sections, date range. Synchronous for demo-size cases; returns report record. Audit + custody (`REPORT_INCLUDED` per evidence item). |
| GET | `/investigations/{id}/reports` | M | |
| GET | `/investigations/{id}/reports/{rid}/download` | M | `application/pdf`, re-hashes file and compares with stored `sha256` before serving. |

Report creation accepts `{title?,sections?,date_from?,date_to?}`. Date filters must include an explicit timezone offset and apply to parsed timeline events; undated or non-parsed events remain visible. Empty `sections` means all 15 sections, in canonical order:

`case_overview`, `executive_summary`, `scope_methodology`, `evidence_inventory`, `integrity_status`, `processing_history`, `timeline`, `timeline_quality`, `entity_index`, `relationship_analysis`, `findings_register`, `finding_provenance`, `investigator_notes`, `custody_history`, `audit_and_limitations`.

The response contains report UUID, title, PDF SHA-256 and size, request parameters, and a `source_snapshot` with database row counts plus custody/audit validity, sequence, and head hash. Generation locks both append-only chains through PDF creation and the database commit; the PDF embeds these generation-time heads. Later download activity does not alter the snapshot. Missing or hash-mismatched PDFs are not served.

## Dashboard and admin

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/dashboard/summary` | I | Membership-scoped totals: investigations (total/open/active), evidence, timeline events, and findings. |
| GET | `/dashboard/activity` | I | Recent audit actions for accessible investigations plus a 14-day UTC activity-count series. |
| GET | `/health` | public | Liveness + DB check; no version or config disclosure. |

Synthetic sample seeding is intentionally a local CLI workflow, not a public HTTP route: `python -m scripts.seed_demo` imports the fictional `sample_data/` fixture through authenticated APIs. `python -m scripts.reset_demo --apply` archives and soft-deletes only rows explicitly flagged `is_synthetic`; it retains dependent records and files.

## Cross-cutting requirements (verified by tests)
1. Every route under `/investigations/{id}/…` depends on `require_membership`; a test walks the router table and fails otherwise.
2. No response model contains `password_hash`, `token_hash`, `storage_key`, or secrets.
3. Evidence reads that are meaningful for custody (`GET evidence/{eid}`, `download`, `preview`) emit a custody entry.
4. All list endpoints paginate; all mutating endpoints write an audit entry in the same transaction.
