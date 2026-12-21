# Phase 3 — Backend Core: Data Layer & API (No Authentication)

Depends on: Phases 1–2 complete and approved.

## Goal

Build the real, persistent backend: data model, validated CRUD endpoints for deployments/connections/firewall rules (data-level only — no real hypervisor/cloud calls yet, those arrive in Phases 4–5). There is **no login system in this project** — every endpoint is reachable without credentials, and safety instead comes from the dashboard being localhost-only (see `agent.md` §3) plus explicit confirmation gates on anything billable or destructive. Wire the frontend's stub pages from Phase 1 to these live endpoints.

## Scope

In scope: SQLAlchemy models + Alembic migrations, Pydantic schemas, the full `/api/v1` surface listed in `agent.md`'s architecture (data-only behavior for now — `connections/{id}/test`, `deployments/plan`, and `deployments/{id}/destroy` are stubbed to return "not yet implemented" rather than touching any provider), CORS restricted to the local frontend origin, and real frontend wiring for Overview/New Deployment/History/Firewall Manager/Deployment Detail against this data.
Out of scope: actually triggering Jenkins, actually calling the hypervisor/AWS APIs — those land in Phase 4 (private) and Phase 5 (AWS), reusing these same endpoints. No login, session, API key, or token logic belongs anywhere in this project.

## Implementation Tasks

1. Define SQLAlchemy models: `Deployment`, `DeploymentEvent`, `FirewallRule`, `Connection`, `LambdaInvocation`, covering the fields in the original spec (deployment id, app name, source repo/ref, target [`private` | `aws`], configuration minus secrets, Jenkins build number/URL, status, resource id/endpoint, timestamps in UTC, UUID primary keys).
2. Set up Alembic; generate and apply the initial migration against a local SQLite file.
3. Define Pydantic request/response schemas and implement the endpoints:
   - `GET /api/v1/health` (already exists)
   - `GET/POST /api/v1/connections`, `POST /api/v1/connections/{id}/test` (stub: returns "unknown/unconfigured" until Phase 4+)
   - `POST /api/v1/deployments/plan` (stub: echoes back a validated configuration, no real plan yet)
   - `POST/GET /api/v1/deployments`, `GET /api/v1/deployments/{id}`, `GET /api/v1/deployments/{id}/logs`, `GET /api/v1/deployments/{id}/events`, `POST /api/v1/deployments/{id}/destroy` (stub, disabled until Phase 4)
   - Firewall rule CRUD under `/api/v1/deployments/{id}/firewall-rules` (data-only CRUD; real apply/verify arrives in Phases 4–5)
   - `POST /api/v1/lambda/invoke`, `GET /api/v1/lambda/invocations` (stub until Phase 5 — these are a real AWS Lambda from the start, no naming workaround needed)
4. Implement the deployment status state machine: `pending → planning → awaiting_approval → provisioning → configuring → health_checking → succeeded|failed`, with transitions validated server-side.
5. Explicitly confirm there is no auth layer: no login/session/token models, no `auth` router, no protected-route middleware anywhere in the backend. Add a short code comment at the app's entrypoint stating this is intentional and why (local-only tool, see `agent.md` §3), so a future contributor doesn't "fix" it by bolting one on.
6. Restrict CORS to the frontend's local origin via `CORS_ORIGIN`, and keep the dev server bound to `127.0.0.1`.
7. Wire the frontend: New Deployment form posts real deployments; History lists them with status/target filters; Deployment Detail shows real fields (Jenkins build number shows "not yet triggered" honestly); Firewall Manager does real CRUD against the data layer, clearly labeled "not yet applied to any provider."
8. Tests: validation tests (bad CIDR, bad enum, missing required field → `422`), state-transition tests, and a test asserting every router is reachable with no credentials (documenting the no-auth design, not just an accidental gap).

## Deliverables

- Real, migrated SQLite schema.
- Fully data-wired `/api/v1` surface (provider-touching parts explicitly stubbed and labeled).
- Frontend pages reading/writing real data instead of stub placeholders.
- No auth code anywhere in the repo.

## Verification Criteria

- `alembic upgrade head` runs clean against a fresh DB.
- Can create a deployment via the UI or `curl` with no credentials, see it in History, open its Detail page.
- Posting an invalid CIDR to a firewall rule returns `422` with a clear message.
- `pytest` passes, including the new validation/state tests.
- A repo-wide search for `jwt`, `password`, `login`, `session` (case-insensitive) in `backend/` and `frontend/` returns nothing.

## Manual Actions Required From Project Owner

- None. No accounts, credentials, or auth-related decisions are needed for this phase — that's the point of removing login entirely.

**Do not start Phase 4 until the above is confirmed and the project owner has explicitly approved moving on.**
