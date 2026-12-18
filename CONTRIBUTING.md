# Contributing

Thanks for helping improve TRACEPOINT. Keep changes small, explain any schema/API behavior change, and preserve evidence provenance and investigation boundaries.

## Before changing code

- Read `ARCHITECTURE.md`, `DATABASE_SCHEMA.md`, `API_SPEC.md`, and the relevant phase in `DEVELOPMENT_PLAN.md`.
- Do not commit secrets, real case data, customer exports, generated evidence, or local `.env` files. Use only synthetic fixtures in `sample_data/` and keep them unmistakably labelled.
- Do not publish or sync this repository without explicit authorization from its owner.

## Implementation expectations

- Investigation-scoped routes require membership checks; missing/non-member resources should not disclose case existence.
- Mutations should validate scope and write an audit record transactionally. Custody/audit logs are append-only; retain source locators and integrity semantics.
- Keep original uploads immutable. Derived content must remain traceable to source evidence and processor details.
- Never label inferred or heuristic relationships as verified facts. Assistant output is assistive and citations must resolve to records in the same investigation.
- Keep access tokens ephemeral and refresh tokens HTTP-only; never place secrets in browser storage or logs.
- Migrations must be reversible where practical and tested against a disposable PostgreSQL database.

## Validation

Run the backend suite with `TEST_DATABASE_URL` pointing to a database whose name ends in `_test`; the fixture explicitly rejects other names. Run frontend typecheck, Vitest and production build. For UI changes, run the optional Playwright journey against disposable local services. See `TESTING.md`.

## Pull request notes

Describe behavior changes, data migrations, security implications, commands run, and known failures. Include focused tests. Do not claim forensic/legal validation, security certification, or AI accuracy without independent supporting evidence.