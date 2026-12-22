<div align="center">

# 🔎 TRACEPOINT

### Evidence-centric digital investigation workspace

*Upload evidence, verify it has not changed, trace every finding to its source, and export a report.*

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-15-000000?logo=next.js&logoColor=white)
![React](https://img.shields.io/badge/React-19-149ECA?logo=react&logoColor=white)
![Tests](https://img.shields.io/badge/tests-259%20backend%20%7C%207%20frontend%20%7C%204%20e2e-2EA043)
![Data](https://img.shields.io/badge/data-synthetic%20only-orange)
![License](https://img.shields.io/badge/license-MIT-blue)

<img src="docs/images/dashboard.png" alt="TRACEPOINT dashboard with investigation totals and recent audited activity" width="900" />

</div>

> Development project, not a validated forensic appliance. AI output is assistive and inferred relationships are not proof. Use synthetic data only.

## Contents

[Problem](#-problem) · [Solution](#-solution) · [Features](#-features) · [Screenshots](#-screenshots) · [Architecture](#%EF%B8%8F-architecture) · [Tech stack](#-tech-stack) · [Setup](#local-setup-windows-powershell) · [Tests](#tests) · [Limitations](#known-limitations) · [Roadmap](#-roadmap)

## 📌 Problem

Investigators often spread evidence across folders, spreadsheets and notes. It then becomes hard to show where a conclusion came from, or whether a file changed after it was collected.

## 💡 Solution

TRACEPOINT keeps each case in one place. Originals are stored with their SHA-256 hash, derived records point back to their source, and custody and audit entries are linked in hash chains.

## ✨ Features

| Area | What you get |
|---|---|
| 🔐 Access | Argon2 passwords, account lockout, rotating HTTP-only refresh cookies, members-only cases |
| 📂 Evidence | PDF, TXT, CSV, JSON/JSONL, JPEG and PNG upload with signature checks and hashing |
| 🕒 Timeline | Normalized events with source locators; uncertain timestamps are flagged, not guessed |
| 🕸️ Graph | Entities and relationships; inferred links stay proposed until reviewed |
| 🤖 Assistant | Case-scoped search with citation checks; works without an API key |
| 🔗 Integrity | Hash-chained custody and audit logs with tamper detection |
| 📄 Reports | Findings with provenance and PDF reports hash-checked on download |

## 📸 Screenshots

| Relationship graph | Custody and integrity |
|---|---|
| <img src="docs/images/graph.png" alt="Relationship graph of accounts linked to the sample CSV" /> | <img src="docs/images/custody.png" alt="Custody page showing evidence file integrity" /> |

*All screenshots use the synthetic demo case.*

## 🏗️ Architecture

```mermaid
flowchart LR
    B[Browser] --> W[Next.js frontend]
    W -->|/api/v1 proxy| A[FastAPI backend]
    A --> D[(PostgreSQL)]
    A --> S[(Evidence and report storage)]
    A --> J[Inline job worker]
    A -.optional.-> L[AI provider]
```

See [ARCHITECTURE.md](ARCHITECTURE.md), [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) and [API_SPEC.md](API_SPEC.md).

## 🧰 Tech stack

| Layer | Tools |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy, Alembic, Pydantic, NetworkX |
| Database | PostgreSQL 16 |
| Frontend | Next.js 15, React 19, TypeScript, TanStack Query, React Flow |
| Testing | pytest, Vitest, Playwright |
| Deployment config | Render, Vercel |

## 📁 Folder structure

```
backend/      app/, migrations/, scripts/, tests/
frontend/     app/, components/, lib/, types/, tests/, e2e/
sample_data/  synthetic CSV for demos
docs/images/  screenshots
render.yaml   backend deployment blueprint
```

## Local setup (Windows PowerShell)

Requirements: Python 3.12, PostgreSQL 16, Node.js 22.

1. Create a database role and a database **owned by that role** (PostgreSQL 15+ needs this for migrations):

   ```powershell
   psql -U postgres -c "CREATE ROLE tracepoint LOGIN PASSWORD 'choose-a-password';"
   psql -U postgres -c "CREATE DATABASE tracepoint OWNER tracepoint;"
   ```

2. Copy `backend/.env.example` to `backend/.env`. Set `DATABASE_URL`, and set `SECRET_KEY` to the output of:

   ```powershell
   python -c "import secrets; print(secrets.token_hex(32))"
   ```

3. Start the backend:

   ```powershell
   cd backend
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements-dev.txt
   alembic upgrade head
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

   Health check: `http://127.0.0.1:8000/api/v1/health`. API docs: `/docs`.

4. In a second terminal, start the frontend and open `http://localhost:3000`:

   ```powershell
   cd frontend
   npm ci
   npm run dev
   ```

## Configuration

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection (`postgresql+psycopg://...`) |
| `SECRET_KEY` | Token signing secret; never commit it |
| `CORS_ORIGINS` | Allowed frontend origins |
| `STORAGE_ROOT` | Where originals and reports are stored |
| `WORKER_MODE` | `inline` runs jobs in the API process |
| `MAX_UPLOAD_MB` | Upload size limit |
| `ASSISTANT_PROVIDER` | Optional: `anthropic` or `openai_compat`, plus that provider's key |
| `TRACEPOINT_API_ORIGIN` | Frontend only: backend origin if not `http://127.0.0.1:8000` |

## Accounts and demo data

Public registration creates an investigator. To create an administrator, run this from `backend/`:

```powershell
python -m scripts.create_admin --email admin@example.com --name "Your Name"
```

Use `example.com` for test accounts; addresses ending in `.test` are rejected at login and registration.

To load a synthetic case for an existing account, start the backend and then run:

```powershell
python -m scripts.seed_demo --email you@example.com
```

`python -m scripts.reset_demo` previews cleanup; add `--apply` to archive synthetic rows.

## Demo workflow

1. Sign in and open the seeded case.
2. Review evidence and its integrity status.
3. Open the timeline and relationship graph.
4. Search the case from the assistant page.
5. Review findings, verify custody, and generate a PDF report.

## Tests

Backend tests need a separate database whose name ends in `_test`. See [TESTING.md](TESTING.md).

```powershell
# backend/
$env:TEST_DATABASE_URL = "postgresql+psycopg://tracepoint:<password>@localhost:5432/tracepoint_test"
pytest

# frontend/
npm run typecheck
npm test
npm run build
npm run e2e    # backend must be running
```

## Deployment

`render.yaml` (API with a persistent disk) and `frontend/vercel.json` are provided. The PostgreSQL database is created separately. See [DEPLOYMENT.md](DEPLOYMENT.md).

## Known limitations

- The web interface has no controls for timestamp mapping or event extraction, so a timeline for newly uploaded CSV data currently has to be built through the API.
- The web interface has no controls for adding investigation members; use the API.
- Browser tests cover sign-in and case creation through the interface; most later steps are tested through the API.
- Hash chains do not stop a privileged operator from recomputing a whole chain.
- Prompt injection through evidence text is mitigated, not eliminated.
- Times without a timezone are reported as uncertain rather than guessed.
- Pillow 13.0.0 has CVE-2026-137940 (`ImageMath` crash); the application does not use `ImageMath`.
- Disk images, memory dumps, mailboxes and archives are not supported.
- No independent security audit or forensic certification.

## 🚀 Roadmap

- Timestamp mapping and event extraction from the evidence page.
- Member management screen.
- Readable timeline and case overview in place of raw fields.
- Browser tests for upload, timeline, graph, assistant and reports.

## 👩‍💻 Author

**Monisha S** · [GitHub](https://github.com/monishasundaram) · [Portfolio](https://monisha-pf.netlify.app) · [LinkedIn](https://linkedin.com/in/monisha-sundaram)

## License

MADE FOR EDUCATIONAL PURPOSE.