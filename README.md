# Cloud Deployment Automation Platform

An educational third-year college project: a local web dashboard that lets a user submit a Git repository, choose a deployment target (a private hypervisor VM or an AWS EC2 instance), and run a real Jenkins pipeline using Docker, Terraform, Ansible, firewall rules, and an AWS Lambda notifier.

> **Local-only tool with no authentication.**
> This prototype has **no login, user accounts, or authentication of any kind**. Both the frontend and backend dev servers bind strictly to `127.0.0.1` and must never be exposed to the public internet, a shared network, or a cloud VM. Safety for billable or destructive actions is enforced through explicit, freshly-given confirmation gates (added in later phases).

## Prerequisites

- **Node.js** (LTS / 20+) and **npm**
- **Python 3.11+** (recommended: Python 3.12 via `uv` or standard installer; avoids wheel gaps on bleeding-edge Python releases)
- **Git**
- **Docker Desktop / Engine** (required from Phase 4 for local Jenkins)
- **Terraform** (required from Phase 4)
- **Ansible** (required from Phase 4; on Windows, run via WSL or inside a Linux/Jenkins container)
- **Java** (optional locally — Jenkins runs inside Docker in Phase 4)

## Repository Layout

```text
cloud_deployment_automation/
  frontend/                React + Vite + TypeScript dashboard (localhost-only)
  backend/                 FastAPI API (app/api, core, models, schemas, services, providers/{base.py, private, aws})
  jenkins/                 Jenkinsfile & setup notes (Phase 4)
  infrastructure/
    terraform/private/     Private hypervisor Terraform module (Phase 4)
    terraform/aws/         AWS EC2, Security Group & Lambda module (Phase 5)
    ansible/playbooks/     Linux host config & firewall playbooks (Phase 4)
  sample-app/              Sample containerized app (Phase 2)
  docs/                    Architecture, setup & demo docs (Phases 4–6)
```

## Running Locally (Phase 1)

Copy `.env.example` to `.env` if you want to override defaults (no secrets are needed in Phase 1).

### Backend (FastAPI on `127.0.0.1:8000`)

```powershell
# Using the virtual environment created in backend/.venv
backend\.venv\Scripts\activate
cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Health check: `GET http://127.0.0.1:8000/api/v1/health`

### Frontend (React + Vite on `127.0.0.1:5173`)

```powershell
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5173`. The sidebar health widget polls `GET http://127.0.0.1:8000/api/v1/health` and displays **healthy** when the backend is running or **unreachable** when it is stopped.

### Running Tests

```powershell
# Backend tests (from backend/)
backend\.venv\Scripts\pytest

# Frontend tests (from frontend/)
npm --prefix frontend test
```

## Documentation

- [docs/architecture.md](docs/architecture.md) — component diagram and end-to-end flow
- [docs/setup-local.md](docs/setup-local.md) — local Windows setup, env vars, Jenkins, and test commands
- [docs/setup-private-hypervisor.md](docs/setup-private-hypervisor.md) — `Ubuntu-Dev` (VirtualBox) target setup & Proxmox/libvirt note
- [docs/setup-aws.md](docs/setup-aws.md) — least-privilege IAM permissions, cost warning, SCP blocker, cleanup checklist
- [docs/security.md](docs/security.md) — intentional no-login local-only security model & confirmation gates
- [docs/demo-script.md](docs/demo-script.md) — step-by-step college presentation script

## Feature Status (Phase 6 Complete — Code, Tests & Docs)

| Feature | Status |
|---|---|
| Repository skeleton, `.gitignore`, `.env.example` | Done (Phase 1) |
| FastAPI backend health endpoint (`GET /api/v1/health`) | Done (Phase 1) |
| React + Vite dashboard shell & live health-check widget | Done (Phase 1) |
| Sample containerized app (`sample-app/`) | Done (Phase 2) |
| SQLite database, SQLAlchemy models, Alembic & `/api/v1` CRUD API | Done (Phase 3) |
| Local Jenkins container (`cda-jenkins:phase5`), `Jenkinsfile`, provider interface | Done (Phase 4–5) |
| Private deployment (`Ubuntu-Dev`, honestly labeled `virtualbox`) | Verified live (SSH, Docker, `/health`, UFW `plan → apply → verify`) |
| AWS EC2, Security Groups, Lambda & DynamoDB code/IaC | Validated & unit-tested (mocked); live apply blocked by AWS Organizations SCP (`p-1df3r26k`) |
| Phase 6 dashboard polish (Overview live tests, Review step, cost warning, stages, `/health-check`) | Done & tested |
| Documentation set, full test suite, secrets scan | Done (2026-12-22) |
