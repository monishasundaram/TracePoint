# Synthetic sample data

`synthetic_access_log.csv` is entirely fictional and exists only for local development, tests, and demonstrations. Names are placeholders. IP addresses use the RFC 5737 documentation ranges (`203.0.113.0/24` and `198.51.100.0/24`), not operational endpoints. Do not treat these rows as evidence or as representative of a real incident.

Use `python -m scripts.seed_demo --email <existing-user>` from `backend/` to import the sample into a clearly tagged synthetic investigation. If seeding stops partway, inspect `python -m scripts.reset_demo` (dry run), then use `--apply` to soft-delete the synthetic case before trying again. Reset only acts on investigations explicitly flagged `is_synthetic=true` and writes audit records. The fixture contains no secrets, real personal data, or original evidence.
