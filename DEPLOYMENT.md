# Deployment notes (optional; no deployment performed)

TRACEPOINT is local-first. The included `render.yaml` and `frontend/vercel.json` are configuration examples only; they do not create cloud resources until an operator intentionally connects the repository to those providers. Review provider pricing, data location, retention, access control, and current plan limits before use.

## Backend on Render

The blueprint describes one FastAPI web service, one PostgreSQL database, and a persistent disk for originals/reports. Configure and verify all values in the Render dashboard before provisioning. The API health check is `/api/v1/health`. Alembic runs in the service start command; use a single instance during migration/startup unless migrations are coordinated externally.

The service needs `DATABASE_URL`, a randomly generated `SECRET_KEY`, `ENVIRONMENT=production`, `LOG_LEVEL`, `STORAGE_ROOT=/var/data/tracepoint`, conservative upload limits, and `WORKER_MODE=inline`. Keep assistant provider keys unset unless intentionally configured; search-only mode remains available. Do not enable bootstrap-admin in a publicly reachable environment. Create an administrator through a controlled operational procedure and rotate credentials.

**Storage warning:** the persistent disk is part of the evidence custody boundary. Restrict access, snapshot/back up the disk and database together, test restore, protect backups, and retain the same storage mount across restarts. Ephemeral container storage will lose uploaded originals and generated reports. The repository does not implement S3/object storage or multi-region replication. Do not host real case evidence until storage, identity, logging, backup, legal and incident-response controls have been reviewed.

## Frontend on Vercel (optional)

Set the Vercel project Root Directory to `frontend`. Add `TRACEPOINT_API_ORIGIN` as the backend's HTTPS origin (no trailing slash); Next.js proxies `/api/v1/*` server-side so the browser uses same-origin API URLs. Never put database or LLM provider secrets in frontend-prefixed variables. Check that the proxied HTTP-only refresh cookie is preserved and that auth, CORS, TLS, and trusted-origin behavior match the chosen domains before any production use.

## Pre-launch checks

- Replace all example credentials and keys; keep secrets in provider secret settings, not files or build logs.
- Use production PostgreSQL with least-privilege accounts, network restrictions, TLS, monitoring, backups and tested recovery.
- Confirm the evidence disk is persistent, encrypted, access-controlled, backed up and sized for the maximum upload workload.
- Review `MAX_UPLOAD_MB`, `MAX_FILES_PER_REQUEST`, timeouts, rate limits, `CORS_ORIGINS`, cookie behavior and proxy body-size limits.
- Run migrations and the full test suite against an isolated database; smoke-test membership isolation and report hash verification after deployment.
- Configure alerting, retention, deletion/legal-hold policy, audit export, and incident response. The current demo reset is a soft-delete operation, not a records-retention solution.
- Obtain an independent security and forensic validation review. This software is not certified for evidentiary use.
