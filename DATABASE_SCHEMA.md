# TRACEPOINT — Database Schema (PostgreSQL 16)

Status: **design baseline; implementation is tracked milestone-by-milestone in `DEVELOPMENT_PLAN.md`.** The schema is implemented through ordered Alembic migrations. If implementation forces a change, this file is updated in the same commit.

Conventions
- Primary keys: `uuid` (default `gen_random_uuid()`), except per-scope chain tables which also carry a `seq`.
- Every table has `created_at timestamptz NOT NULL DEFAULT now()`; mutable tables also `updated_at` (maintained by an ORM hook).
- All timestamps are `timestamptz` (UTC).
- Enums are PostgreSQL enum types (names in `snake_case`).
- Extensions: `pgcrypto`, `citext`, `pg_trgm`; optional `vector` (separate migration, flag-controlled).
- Human-friendly IDs (`INV-2026-0001`, `EV-0001`, `EVT-0001`, `F-0001`) are display IDs; UUIDs remain the keys.

## ER overview

```mermaid
erDiagram
  users ||--o{ user_roles : has
  roles ||--o{ user_roles : grants
  users ||--o{ refresh_tokens : owns
  users ||--o{ investigation_members : joins
  investigations ||--o{ investigation_members : has
  investigations ||--o{ evidence : contains
  evidence ||--o{ evidence_metadata : has
  evidence ||--o{ evidence_processing_jobs : processed_by
  evidence ||--o{ evidence_chunks : yields
  investigations ||--o{ events : has
  evidence ||--o{ events : source_of
  events ||--o{ event_annotations : annotated_by
  investigations ||--o{ entities : has
  investigations ||--o{ evidence_relationships : has
  investigations ||--o{ findings : has
  findings ||--o{ finding_links : cites
  investigations ||--o{ investigation_notes : has
  investigations ||--o{ chain_of_custody : records
  evidence ||--o{ chain_of_custody : about
  investigations ||--o{ audit_logs : records
  investigations ||--o{ reports : produces
  investigations ||--o{ ai_conversations : has
  ai_conversations ||--o{ ai_messages : contains
```

## Enum types

| Enum | Values |
|---|---|
| `investigation_status` | `open`, `active`, `on_hold`, `closed`, `archived` |
| `member_role` | `lead`, `member` |
| `evidence_type` | `pdf`, `txt`, `csv`, `json`, `jpeg`, `png` |
| `evidence_category` | `document`, `image`, `log`, `structured_data`, `other` |
| `evidence_status` | `uploaded`, `queued`, `processing`, `processed`, `failed`, `unsupported` |
| `integrity_status` | `unverified`, `verified`, `mismatch`, `missing` |
| `job_kind` | `analyze`, `reprocess`, `verify_hash` |
| `job_status` | `queued`, `running`, `succeeded`, `failed`, `cancelled` |
| `presence` | `present`, `absent`, `unsupported` |
| `event_origin` | `extracted`, `manual`, `inferred` |
| `timestamp_status` | `parsed`, `missing`, `ambiguous`, `invalid` |
| `tz_basis` | `explicit_offset`, `configured`, `assumed_utc`, `none` |
| `entity_type` | `person`, `device`, `application`, `ip_address`, `account`, `other` |
| `node_type` | `evidence`, `event`, `entity` |
| `relation_type` | `derived_from`, `associated_with`, `created_by`, `referenced_by`, `occurred_before`, `shares_metadata_with`, `connected_through_event`, `duplicate_of`, `mentions` |
| `relation_basis` | `verified`, `inferred`, `manual` |
| `relation_status` | `proposed`, `accepted`, `rejected` |
| `finding_status` | `draft`, `under_review`, `confirmed`, `rejected`, `superseded` |
| `confidence_level` | `undetermined`, `low`, `medium`, `high` |
| `link_type` | `evidence`, `event`, `entity`, `relationship` |
| `message_role` | `user`, `assistant`, `notice` |

---

## 1–4. Identity and access

```
roles
  id            smallint PK
  name          text UNIQUE NOT NULL            -- 'administrator' | 'investigator'

users
  id                  uuid PK
  email               citext UNIQUE NOT NULL
  display_name        text NOT NULL
  password_hash       text NOT NULL             -- Argon2id; never serialised by any API schema
  is_active           boolean NOT NULL DEFAULT true
  failed_login_count  int NOT NULL DEFAULT 0
  locked_until        timestamptz
  last_login_at       timestamptz
  created_at, updated_at

user_roles
  user_id  uuid FK users ON DELETE CASCADE
  role_id  smallint FK roles
  PRIMARY KEY (user_id, role_id)

refresh_tokens                                  -- supporting table (D2/D5)
  id          uuid PK
  user_id     uuid FK users ON DELETE CASCADE
  family_id   uuid NOT NULL                     -- reuse detection: reuse of a revoked token revokes the whole family
  token_hash  char(64) UNIQUE NOT NULL          -- SHA-256 of the opaque token
  expires_at  timestamptz NOT NULL
  revoked_at  timestamptz
  created_at
  INDEX (user_id), INDEX (family_id)
```

## 5–6. Investigations

```
investigations
  id            uuid PK
  case_number   text UNIQUE NOT NULL            -- 'INV-<year>-<4+ digits>' from a DB sequence
  title         text NOT NULL CHECK (length(title) BETWEEN 3 AND 200)
  description   text NOT NULL DEFAULT ''
  status        investigation_status NOT NULL DEFAULT 'open'
  tags          text[] NOT NULL DEFAULT '{}'
  is_synthetic  boolean NOT NULL DEFAULT false  -- demo data flag, shown as a banner
  created_by    uuid FK users
  archived_at   timestamptz
  deleted_at    timestamptz                     -- soft delete; see ARCHITECTURE D11
  search_vector tsvector                        -- title+description+tags
  created_at, updated_at
  INDEX (status) WHERE deleted_at IS NULL
  GIN (tags), GIN (search_vector)

investigation_members
  investigation_id uuid FK investigations ON DELETE RESTRICT
  user_id          uuid FK users ON DELETE RESTRICT
  member_role      member_role NOT NULL DEFAULT 'member'
  added_by         uuid FK users
  added_at         timestamptz NOT NULL DEFAULT now()
  PRIMARY KEY (investigation_id, user_id)
  INDEX (user_id)
  -- invariant (service + deferred trigger): every active investigation has ≥ 1 'lead'
```

## 7–9. Evidence

```
evidence
  id                 uuid PK
  investigation_id   uuid FK investigations ON DELETE RESTRICT NOT NULL
  evidence_no        int NOT NULL               -- per-investigation counter → 'EV-0001'
  original_filename  text NOT NULL              -- display only; never used in paths
  declared_mime      text
  detected_type      evidence_type NOT NULL
  size_bytes         bigint NOT NULL CHECK (size_bytes > 0)
  sha256             char(64) NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$')
  storage_key        text NOT NULL              -- originals/<inv_uuid>/<aa>/<sha256>; opaque to clients
  duplicate_of_id    uuid FK evidence           -- set when flagged duplicate; shares the blob
  description        text NOT NULL DEFAULT ''
  category           evidence_category NOT NULL DEFAULT 'other'   -- auto-suggested, editable
  tags               text[] NOT NULL DEFAULT '{}'
  status             evidence_status NOT NULL DEFAULT 'uploaded'
  integrity_status   integrity_status NOT NULL DEFAULT 'unverified'
  last_verified_at   timestamptz
  processing_config  jsonb NOT NULL DEFAULT '{}' -- column mappings, source tz, date order
  uploaded_by        uuid FK users NOT NULL
  search_vector      tsvector
  created_at, updated_at
  UNIQUE (investigation_id, evidence_no)
  INDEX (investigation_id, sha256), INDEX (investigation_id, status), INDEX (investigation_id, detected_type)
  GIN (tags), GIN (search_vector)

evidence_processing_jobs
  id                 uuid PK
  evidence_id        uuid FK evidence ON DELETE RESTRICT NOT NULL
  kind               job_kind NOT NULL
  status             job_status NOT NULL DEFAULT 'queued'
  processor_name     text, processor_version text
  config             jsonb NOT NULL DEFAULT '{}'
  config_hash        char(64)
  input_sha256       char(64)                   -- hash of the bytes actually read
  attempts           int NOT NULL DEFAULT 0
  error_code         text, error_message text
  summary            jsonb                       -- counts: metadata rows, chunks, events, warnings
  requested_by       uuid FK users
  locked_by          text, locked_at timestamptz -- worker claim (SKIP LOCKED)
  queued_at timestamptz DEFAULT now(), started_at, finished_at
  INDEX (status, queued_at), INDEX (evidence_id)

evidence_metadata
  id          uuid PK
  evidence_id uuid FK evidence ON DELETE RESTRICT NOT NULL
  job_id      uuid FK evidence_processing_jobs NOT NULL
  namespace   text NOT NULL                     -- 'file','pdf','exif','png','csv','json','text'
  key         text NOT NULL
  presence    presence NOT NULL DEFAULT 'present'
  value       jsonb                             -- NULL when absent/unsupported
  UNIQUE (job_id, namespace, key)
  INDEX (evidence_id, namespace, key)
  INDEX (namespace, key, (value #>> '{}'))      -- supports shared-metadata correlation

evidence_chunks                                 -- supporting table (D5): retrieval units
  id          uuid PK
  evidence_id uuid FK evidence ON DELETE RESTRICT NOT NULL
  job_id      uuid FK evidence_processing_jobs NOT NULL
  chunk_index int NOT NULL
  locator     jsonb NOT NULL                    -- {"page":2} | {"lines":[10,24]} | {"rows":[5,5]} | {"pointer":"/events/3"}
  text        text NOT NULL
  search_vector tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED
  UNIQUE (job_id, chunk_index)
  GIN (search_vector)
  -- optional later migration: embedding vector(N) + HNSW index
```

Metadata and chunks are keyed by `job_id`, so reprocessing never overwrites earlier results; the UI shows the latest succeeded job and the history remains.

## 10. Timeline events

```
events
  id                       uuid PK
  investigation_id         uuid FK investigations ON DELETE RESTRICT NOT NULL
  event_no                 int NOT NULL                    -- 'EVT-0001'
  origin                   event_origin NOT NULL
  occurred_at_utc          timestamptz                     -- NULL when timestamp_status <> 'parsed'
  timestamp_status         timestamp_status NOT NULL
  original_timestamp_text  text
  original_tz              text                            -- IANA name or '+05:30'
  tz_basis                 tz_basis NOT NULL DEFAULT 'none'
  precision                text NOT NULL DEFAULT 'second'  -- 'day'|'minute'|'second'|'subsecond'
  title                    text NOT NULL
  description              text NOT NULL DEFAULT ''
  category                 text
  evidence_id              uuid FK evidence
  job_id                   uuid FK evidence_processing_jobs
  source_locator           jsonb                           -- row number / JSON pointer / line / page
  raw_record               jsonb                           -- original record, unmodified
  group_key                text
  inferred_from            jsonb                           -- {rule_id, input_event_ids[], rationale}
  dedupe_key               char(64)                        -- extracted events only
  created_by               uuid FK users
  search_vector            tsvector
  created_at, updated_at
  UNIQUE (investigation_id, event_no)
  UNIQUE (investigation_id, dedupe_key) WHERE origin = 'extracted'
  CHECK (origin <> 'extracted' OR (evidence_id IS NOT NULL AND job_id IS NOT NULL AND source_locator IS NOT NULL))
  CHECK (origin <> 'manual'    OR created_by IS NOT NULL)
  CHECK (origin <> 'inferred'  OR inferred_from IS NOT NULL)
  CHECK ((timestamp_status = 'parsed') = (occurred_at_utc IS NOT NULL))
  INDEX (investigation_id, occurred_at_utc), INDEX (investigation_id, evidence_id), INDEX (investigation_id, group_key)
  GIN (search_vector)

event_annotations                                         -- supporting table (D5)
  id uuid PK, event_id uuid FK events ON DELETE CASCADE, author_id uuid FK users,
  body text NOT NULL, created_at
```

## 11. Graph

```
entities                                                  -- supporting table (D5)
  id                uuid PK
  investigation_id  uuid FK investigations ON DELETE RESTRICT NOT NULL
  entity_type       entity_type NOT NULL
  label             text NOT NULL
  normalized_value  text NOT NULL                          -- lower-cased/trimmed key for dedupe
  attributes        jsonb NOT NULL DEFAULT '{}'
  origin            event_origin NOT NULL                  -- extracted | manual
  source_evidence_id uuid FK evidence
  is_fictional      boolean NOT NULL DEFAULT false         -- synthetic demo entities
  created_by        uuid FK users
  UNIQUE (investigation_id, entity_type, normalized_value)

evidence_relationships
  id                uuid PK
  investigation_id  uuid FK investigations ON DELETE RESTRICT NOT NULL
  src_type          node_type NOT NULL,  src_id uuid NOT NULL
  dst_type          node_type NOT NULL,  dst_id uuid NOT NULL
  relation_type     relation_type NOT NULL
  basis             relation_basis NOT NULL
  status            relation_status NOT NULL DEFAULT 'accepted'   -- inferred edges start 'proposed'
  rule_id           text                                           -- e.g. 'R-META-SHARED@1'
  rationale         text NOT NULL
  confidence        numeric(3,2) CHECK (confidence BETWEEN 0 AND 1)
  supporting        jsonb NOT NULL DEFAULT '{}'                    -- IDs / values that triggered the rule
  created_by        uuid FK users                                  -- NULL for system rules
  reviewed_by       uuid FK users, reviewed_at timestamptz
  CHECK (basis <> 'inferred' OR (rule_id IS NOT NULL AND confidence IS NOT NULL))
  CHECK (basis <> 'manual'   OR created_by IS NOT NULL)
  CHECK (NOT (src_type = dst_type AND src_id = dst_id))
  UNIQUE (investigation_id, src_type, src_id, dst_type, dst_id, relation_type, basis)
  INDEX (investigation_id, src_type, src_id), INDEX (investigation_id, dst_type, dst_id)
```
Polymorphic endpoints cannot have a foreign key. Integrity is enforced in the service layer (target must exist and belong to the same investigation), and `scripts/check_integrity.py` reports dangling references; this trade-off is deliberate and documented.

## 12–13. Findings and notes

```
findings
  id uuid PK, investigation_id uuid FK, finding_no int, UNIQUE (investigation_id, finding_no)
  title text NOT NULL, category text, summary text NOT NULL
  status finding_status NOT NULL DEFAULT 'draft'
  confidence confidence_level NOT NULL DEFAULT 'undetermined'
  limitations text NOT NULL DEFAULT ''
  author_id uuid FK users, search_vector tsvector (generated), created_at, updated_at
  CHECK (finding_no >= 1), title length 3..200
  CHECK (status NOT IN ('under_review','confirmed') OR confidence <> 'undetermined')
  INDEX (investigation_id, created_at), INDEX (investigation_id, status), GIN (search_vector)

finding_links                                               -- supporting table (D5): provenance
  finding_id uuid FK findings ON DELETE CASCADE
  link_type  link_type NOT NULL
  target_id  uuid NOT NULL
  observation text NOT NULL DEFAULT ''
  PRIMARY KEY (finding_id, link_type, target_id)
  -- service rule: targets must belong to the same investigation; confirmed findings retain ≥ 1 link

investigation_notes
  id uuid PK, investigation_id uuid FK, author_id uuid FK users,
  body text NOT NULL, pinned boolean DEFAULT false, created_at, updated_at
  -- edits are written to audit_logs with before/after hashes
```

## 14–15. Custody and audit (append-only, hash-chained)

```
chain_of_custody
  id                uuid PK
  investigation_id  uuid FK investigations NOT NULL
  evidence_id       uuid FK evidence               -- NULL for case-level actions
  seq               bigint NOT NULL                -- contiguous per investigation
  action            text NOT NULL                  -- UPLOADED | ACCESSED | DOWNLOADED | PROCESSED | ANALYZED | HASH_VERIFIED | EXPORTED | REPORT_INCLUDED | DUPLICATE_FLAGGED
  actor_id          uuid FK users NOT NULL
  occurred_at       timestamptz NOT NULL           -- server clock_timestamp()
  details           jsonb NOT NULL DEFAULT '{}'    -- includes sha256 where relevant
  prev_hash         char(64) NOT NULL              -- genesis = 64 × '0'
  entry_hash        char(64) NOT NULL
  UNIQUE (investigation_id, seq)
  INDEX (evidence_id, seq)

audit_logs
  id uuid PK
  scope        text NOT NULL                       -- 'system' | 'inv:<uuid>'
  seq          bigint NOT NULL
  actor_id     uuid FK users                       -- NULL for failed logins of unknown users
  action       text NOT NULL
  target_type  text, target_id uuid
  ip           inet, user_agent text
  details      jsonb NOT NULL DEFAULT '{}'
  occurred_at  timestamptz NOT NULL
  prev_hash char(64) NOT NULL, entry_hash char(64) NOT NULL
  UNIQUE (scope, seq)
  INDEX (actor_id, occurred_at)

-- enforcement (migration):
CREATE FUNCTION forbid_mutation() RETURNS trigger AS $$ BEGIN RAISE EXCEPTION 'append-only table'; END $$ LANGUAGE plpgsql;
CREATE TRIGGER chain_no_update BEFORE UPDATE OR DELETE OR TRUNCATE ON chain_of_custody ...
CREATE TRIGGER audit_no_update BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_logs ...
-- runtime role `tracepoint_app` gets INSERT, SELECT only on both tables; migrations run as `tracepoint_owner`.
```
Hash definition and limitations: `ARCHITECTURE.md` §7.

## 16. Reports

```
reports
  id uuid PK, investigation_id uuid FK, generated_by uuid FK users
  title text NOT NULL, storage_key text NOT NULL
  sha256 char(64) NOT NULL, size_bytes bigint NOT NULL
  parameters jsonb NOT NULL                        -- which sections, filters
  source_snapshot jsonb NOT NULL                   -- row counts, integrity summary, and both verified chain heads at generation time
  generated_at timestamptz NOT NULL DEFAULT now()
  CHECK (size_bytes > 0), CHECK (sha256 is 64 lowercase hex characters)
  INDEX (investigation_id, generated_at)
```

Generated PDFs use a UUID-derived key under `reports/<investigation_uuid>/<report_uuid>.pdf`, never a user-supplied path. The report row, `REPORT_GENERATED` audit/custody entries, per-evidence `REPORT_INCLUDED` custody entries, source snapshot, and PDF digest are written as one transaction. The PDF is removed if generation or commit fails; downloads re-hash the file before serving it.

## 17. AI

```
ai_conversations
  id uuid PK, investigation_id uuid FK, user_id uuid FK, title text, created_at

ai_messages
  id uuid PK, conversation_id uuid FK ON DELETE CASCADE
  role message_role NOT NULL
  content text NOT NULL
  mode text                    -- 'deterministic' | 'search_only' | 'llm'
  structured jsonb             -- facts / observations / hypotheses / recommendations / insufficient_evidence
  citations jsonb              -- [{ref:'EV-0003', locator:{...}, record_id:uuid}]
  retrieval jsonb              -- query, filters, ranked record ids + scores
  validation jsonb             -- dropped refs, downgraded items, blocked phrases
  provider text, model text, created_at
  INDEX (conversation_id, created_at)
```

---

## Index and retention notes
- All investigation-scoped tables lead their indexes with `investigation_id` — authorisation filters and common queries use the same prefix.
- Evidence blobs are never deleted by normal operations. Purge (admin script) removes blobs only for closed investigations past retention and writes a final system-scope audit entry containing the purged evidence hashes.
- Row counts per table are small enough for a student-scale deployment, but the FTS and metadata indexes are included from the start because retrofitting them is harder than adding them.
