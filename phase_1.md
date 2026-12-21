# Phase 1 — Foundation & Environment Scaffolding

Depends on: nothing (starting point). Read `agent.md` first.

## Goal

Stand up the monorepo skeleton, basic tooling, and a local dev loop with a working health check on both frontend and backend. Nothing here touches Docker-for-deployment, Jenkins, Terraform, or any hypervisor/cloud — those start in later phases. No login is ever built, in this phase or any other.

## Scope

In scope: repo structure, `.gitignore`, `.env.example`, frontend stub, backend stub with `/api/v1/health`, minimal test harness, README.
Out of scope: Docker Compose for Jenkins/cloud dependencies (introduced in Phase 4 — SQLite needs no backing service, so nothing needs containerizing yet), any real business logic, any cloud/hypervisor credentials.

## Implementation Tasks

1. Inspect the local environment and report findings before writing code: OS, Node.js version, Python version, Git, Docker, Docker Compose, Java, Terraform, Ansible — note what's installed and what's missing.
2. Create the directory structure from `agent.md` §6 (empty placeholder folders are fine where a phase hasn't reached them yet; `providers/` gets `base.py`, `private/`, and `aws/`).
3. Initialize git (if not already) and add a `.gitignore` covering: `node_modules/`, `__pycache__/`, `.venv/`, `.env`, `*.pem`, `*.key`, Terraform `.terraform/`, `*.tfstate*`, `*.tfplan`, build output directories.
4. Create `.env.example` with placeholder names only (no real values): `DATABASE_URL`, `CORS_ORIGIN`, `AWS_REGION` (used from Phase 5), `SSH_ADMIN_CIDR` (used from Phase 4). Comment each with which phase introduces it. There is no `JWT_SECRET`, `ADMIN_USERNAME`, or `ADMIN_PASSWORD_HASH` anywhere in this project — the dashboard has no login.
5. Scaffold the frontend: React + Vite + TypeScript in `frontend/`, with stub pages for Overview, New Deployment, Deployment Detail, Firewall Manager, and History (routing only, no real data yet), plus a small health-check widget that calls the backend. No sign-in screen, no auth guard on any route.
6. Scaffold the backend: FastAPI in `backend/` with `pyproject.toml`, `app/main.py` exposing `GET /api/v1/health` (status, timestamp, version), binding to `127.0.0.1` in local dev config, and the empty `api/ core/ models/ schemas/ services/ providers/{base.py, private/, aws/}` structure with short README stubs explaining what each will hold.
7. Add a minimal test harness: one trivial backend test (pytest) plus a health-check test, and one trivial frontend test (e.g. Vitest), so `pytest` and the frontend test command both run clean from the start.
8. Write `README.md`: project overview, prerequisites, how to run the frontend and backend dev servers, a note that this is a local-only tool with no authentication, and a "feature status" section (mark everything as not yet implemented beyond health checks).

## Deliverables

- Full repo skeleton matching `agent.md` §6.
- Working frontend dev server with stub pages and a live health-check widget.
- Working backend dev server exposing `/api/v1/health`.
- `.gitignore`, `.env.example`, `README.md`.
- Passing test harness (backend + frontend).

## Verification Criteria

- `npm install && npm run dev` serves the frontend without errors.
- Backend runs (e.g. `uvicorn app.main:app --reload`) and `GET /api/v1/health` returns `200` with a JSON body.
- The frontend health widget shows "healthy" when the backend is running and a clear "unreachable" state when it isn't.
- `pytest` passes; the frontend test command passes.
- `git status` shows no `.env`, keys, or build artifacts staged.
- Nothing in `.env.example`, the backend, or the frontend references a password, JWT, or login concept.

## Manual Actions Required From Project Owner

- Install any missing prerequisite reported in Task 1 (Node.js LTS, Python 3.11+, Git, Docker Desktop/Engine). The agent should give exact install commands for your OS once it knows what's missing.
- Nothing cloud-related yet — no credentials or billable resources in this phase.

**Do not start Phase 2 until the above is confirmed and the project owner has explicitly approved moving on.**
