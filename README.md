# TRACEPOINT

TRACEPOINT is a local-first, evidence-centric digital investigations workspace. It combines a FastAPI API and PostgreSQL database with a plain local Next.js application. Evidence is uploaded as an original, hashed, and processed into derived records; timelines, relationships, findings, provenance and PDF reports are scoped to investigation membership.

This repository is a development project, not a validated forensic appliance. AI responses are assistive, heuristic relationships are not proof, and the documented limitations below apply.

## Features

- Registration/login with short-lived access tokens and rotating HTTP-only refresh cookies.
- Membership-protected investigations, evidence uploads with SHA-256, processing jobs, metadata and extracted text.
- Timestamp mapping, normalized event timelines, provenance locators and source inspection.
- Entity and relationship graph; inferred links remain proposed until reviewed.
- Investigation-scoped search/assistant with validated citations; search-only mode works without a provider key.
- Custody and audit hash-chain verification, findings with source links, and generated PDFs whose stored hash is checked at download.
- Local Next.js pages consume the real API. The frontend does not manufacture sample records or store access tokens persistently.

## Requirements

- Python 3.12, PostgreSQL 14 or later, and Node.js 20 or later.
- A local PostgreSQL role/database; a default development example is in `backend/.env.example`.

## Local setup (Windows PowerShell)

1. Create a database and role, then copy `backend/.env.example` to `backend/.env`. Change `DATABASE_URL` to your local PostgreSQL connection and generate a private secret, for example:

   ```powershell
   python -c "import secrets; print(secrets.token_hex(32))"
   ```

   Put the output in `SECRET_KEY`; never commit `.env` or share production values.

2. Create the Python environment, install dependencies, and migrate from `backend/`:

   ```powershell
   cd backend
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements-dev.txt
   alembic upgrade head
   ```

3. Start the API in one terminal from `backend/`:

   ```powershell
   .\.venv\Scripts\Activate.ps1
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

   Check `http://127.0.0.1:8000/api/v1/health`; interactive API docs are at `/docs`.

4. In a second terminal, install and start the plain local Next.js app:

   ```powershell
   cd frontend
   npm ci
   npm run dev
   ```

   Open `http://localhost:3000`. The Next.js rewrite proxies `/api/v1/*` to `http://127.0.0.1:8000`. For another API origin, set `TRACEPOINT_API_ORIGIN` in `frontend/.env.local` before starting Next.js.

For an initial local administrator, use `python -m scripts.create_admin --email you@example.test --name "Your Name"` from `backend/`; its password prompt is interactive. Public registration creates an investigator role, not an administrator.

## Optional synthetic demonstration

The fixture at `sample_data/synthetic_access_log.csv` contains fictional actors and RFC 5737 documentation-only IP addresses. With the backend running and an existing user account, run `python -m scripts.seed_demo --email you@example.test` from `backend/`; the password is requested interactively. The seeder adds a clearly synthetic case, evidence, timeline, finding and report. To clean it up, first inspect `python -m scripts.reset_demo` (dry run), then explicitly apply with `python -m scripts.reset_demo --apply`. Reset archives and soft-deletes only rows flagged `is_synthetic=true`; it never hard-deletes evidence or storage files.

## Verification and contribution

See [TESTING.md](TESTING.md) for backend/frontend checks and integrated acceptance journeys, [CONTRIBUTING.md](CONTRIBUTING.md) for change guidelines, and [DEPLOYMENT.md](DEPLOYMENT.md) for optional self-managed deployment notes. Deployment manifests are examples, not a publication action.

## Known limitations

- Hash chains detect partial edits, not a privileged operator who can recompute an entire chain.
- Prompt injection through evidence text is mitigated, not eliminated; generated analysis must be reviewed by an investigator.
- Inferred relationships are rule-based hypotheses. They are not verified evidence and cannot be promoted to a `verified` state.
- Timestamp strings without an explicit or configured timezone cannot be resolved to a unique instant; uncertainty is reported, not silently corrected.
- Supported files are PDF, TXT, CSV, JSON/JSONL, JPEG and PNG. Disk images, memory dumps, mailboxes and archives are out of scope.
- The local filesystem storage backend is not a substitute for a managed evidence vault. A persistent, backed-up disk is required for a server deployment; object storage is not implemented.
- This project has not been independently security-audited or validated for legal, regulatory, or forensic certification use.

## License

MIT; see [LICENSE](LICENSE).
