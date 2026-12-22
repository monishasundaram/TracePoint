<div align="center">
 
# 🔎 TRACEPOINT
 
**An evidence-centric workspace for digital investigations**
 
Upload evidence, check that it hasn't changed, trace findings to their source, and export a report.
 
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-15-000000?logo=next.js&logoColor=white)
![Tests](https://img.shields.io/badge/tests-259%20backend%20%7C%207%20frontend%20%7C%204%20e2e-2EA043)
![License](https://img.shields.io/badge/license-MIT-blue)
 
[Features](#features) · [Quick start](#quick-start) · [Architecture](#architecture) · [Tests](#tests) · [Limitations](#known-limitations)
 
<img src="docs/images/dashboard.png" alt="TRACEPOINT dashboard with investigation totals and recent audited activity" width="900" />
 
</div>
 
> [!WARNING]
> This is a development project, **not a validated forensic appliance**. AI output is assistive, and inferred relationships are not proof. Use synthetic data only.
 
## Why TRACEPOINT?
 
Evidence scattered across folders, spreadsheets and notes makes two questions hard to answer:
 
| Question | How TRACEPOINT helps |
|---|---|
| Where did this conclusion come from? | Derived records point back to their source |
| Has this file changed since it was collected? | Originals are stored with their SHA-256 hash |
 
Custody and audit entries are also linked in hash chains, so tampering can be detected ([with limits](#known-limitations)).
 
## Features
 
| Area | What you get |
|---|---|
| 📂 **Evidence** | PDF, TXT, CSV, JSON/JSONL, JPEG and PNG upload with signature checks and hashing |
| 🕒 **Timeline** | Normalized events with source locators; uncertain timestamps are flagged, not guessed |
| 🕸️ **Graph** | Entities and relationships; inferred links stay *proposed* until reviewed |
| 🤖 **Assistant** | Case-scoped search with citation checks; works without an API key |
| 🔗 **Integrity** | Hash-chained custody and audit logs with tamper detection |
| 📄 **Reports** | Findings with provenance; PDF reports are hash-checked on download |
| 🔐 **Access** | Argon2 passwords, account lockout, rotating HTTP-only refresh cookies, members-only cases |
 
## Screenshots
 
| Relationship graph | Custody and integrity |
|---|---|
| <img src="docs/images/graph.png" alt="Relationship graph of accounts linked to the sample CSV" /> | <img src="docs/images/custody.png" alt="Custody page showing evidence file integrity" /> |
 
## Quick start
 
**You need:** Python 3.12, PostgreSQL 16 and Node.js 22.
 
### 1. Create the database
 
The database must be **owned by the application role** (PostgreSQL 15+ needs this for migrations).
 
```bash
psql -U postgres -c "CREATE ROLE tracepoint LOGIN PASSWORD 'choose-a-password';"
psql -U postgres -c "CREATE DATABASE tracepoint OWNER tracepoint;"
```
 
### 2. Configure the backend
 
Copy `backend/.env.example` to `backend/.env`, set `DATABASE_URL`, and set `SECRET_KEY` to the output of:
 
```bash
python -c "import secrets; print(secrets.token_hex(32))"
```
 
### 3. Start the backend
 
<details open>
<summary><b>Windows (PowerShell)</b></summary>
 
```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
 
</details>
 
<details>
<summary><b>macOS / Linux</b></summary>
 
```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
 
</details>
 
### 4. Start the frontend
 
In a second terminal:
 
```bash
cd frontend
npm ci
npm run dev
```
 
| Service | URL |
|---|---|
| Web app | http://localhost:3000 |
| Health check | http://127.0.0.1:8000/api/v1/health |
| API docs | http://127.0.0.1:8000/docs |
 
## Try the demo
 
1. Register an account in the web app (public registration creates an investigator).
2. With the backend running, open another terminal in `backend/`, activate the virtual environment and load a synthetic case:
 
   ```bash
   python -m scripts.seed_demo --email you@example.com
   ```
 
3. Sign in and open the seeded case.
4. Review the evidence and its integrity status.
5. Explore the timeline and relationship graph.
6. Search the case from the assistant page.
7. Review findings, verify custody and generate a PDF report.
 
> [!TIP]
> Use `example.com` addresses for test accounts. Addresses ending in `.test` are rejected at login and registration.
 
**Other admin tasks** (run from `backend/`):
 
```bash
# Create an administrator
python -m scripts.create_admin --email admin@example.com --name "Your Name"
 
# Preview demo cleanup (add --apply to archive synthetic rows)
python -m scripts.reset_demo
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
 
## Architecture
 
```mermaid
flowchart LR
    B[Browser] --> W[Next.js frontend]
    W -->|/api/v1 proxy| A[FastAPI backend]
    A --> D[(PostgreSQL)]
    A --> S[(Evidence and report storage)]
    A --> J[Inline job worker]
    A -.optional.-> L[AI provider]
```
 
| Layer | Tools |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy, Alembic, Pydantic, NetworkX |
| Database | PostgreSQL 16 |
| Frontend | Next.js 15, React 19, TypeScript, TanStack Query, React Flow |
| Testing | pytest, Vitest, Playwright |
| Deployment | Render, Vercel |
 
**Deeper reading:** [Architecture](ARCHITECTURE.md) · [Database schema](DATABASE_SCHEMA.md) · [API spec](API_SPEC.md)
 
### Project layout
 
```text
backend/      app/, migrations/, scripts/, tests/
frontend/     app/, components/, lib/, types/, tests/, e2e/
sample_data/  synthetic CSV for demos
docs/images/  screenshots
render.yaml   backend deployment blueprint
```
 
## Tests
 
Backend tests need a separate database whose name ends in `_test`. See [TESTING.md](TESTING.md).
 
```powershell
# In backend/ (PowerShell)
$env:TEST_DATABASE_URL = "postgresql+psycopg://tracepoint:<password>@localhost:5432/tracepoint_test"
pytest
```
 
On macOS or Linux, set the variable with `export TEST_DATABASE_URL="..."`.
 
```bash
# In frontend/
npm run typecheck
npm test
npm run build
npm run e2e    # backend must be running
```
 
## Deployment
 
The repository includes `render.yaml` (API with a persistent disk) and `frontend/vercel.json`. Create the PostgreSQL database separately. See [DEPLOYMENT.md](DEPLOYMENT.md).
 
## Known limitations
 
**Missing from the web interface**
 
- Timestamp mapping and event extraction. A timeline for newly uploaded CSV data currently has to be built through the API.
- Adding investigation members (use the API).
 
**Security and integrity**
 
- Hash chains do not stop a privileged operator from recomputing a whole chain.
- Prompt injection through evidence text is mitigated, not eliminated.
- Pillow 13.0.0 has CVE-2026-137940 (`ImageMath` crash); the application does not use `ImageMath`.
- There has been no independent security audit or forensic certification.
 
**Scope and testing**
 
- Disk images, memory dumps, mailboxes and archives are not supported.
- Times without a timezone are reported as uncertain rather than guessed.
- Browser tests cover sign-in and case creation through the interface; most later steps are tested through the API.
 
## Roadmap
 
- [ ] Timestamp mapping and event extraction from the evidence page
- [ ] Member management screen
- [ ] Readable timeline and case overview in place of raw fields
- [ ] Browser tests for upload, timeline, graph, assistant and reports
 
## Author
 
**Monisha S** · [GitHub](https://github.com/monishasundaram) · [Portfolio](https://monisha-pf.netlify.app) · [LinkedIn](https://linkedin.com/in/monisha-sundaram)
 
## License
 
Released under the [MIT License](LICENSE).
 
