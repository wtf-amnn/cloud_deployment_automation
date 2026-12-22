# Local Setup Guide

Everything in this project runs locally on Windows (loopback-only: `127.0.0.1`).

## Prerequisites

- **Node.js** 20+ (verified with `v24.22.1`) and **npm**
- **Python** 3.11+ (backend `.venv` uses `uv`-managed Python `3.12.14`)
- **Docker Desktop** + `docker-compose` (for local Jenkins LTS)
- **Terraform** 1.10+ (verified locally with `v1.17.3`; Jenkins image pins `1.10.5`)
- Optional for live targets:
  - **Private:** Oracle VirtualBox VM (`Ubuntu-Dev`) — see [setup-private-hypervisor.md](setup-private-hypervisor.md)
  - **Public:** AWS CLI + least-privilege IAM user — see [setup-aws.md](setup-aws.md)

## 1. Environment Variables (`.env` vs OS Env)

Copy `.env.example` to `.env` for **non-secret** local configuration only:

```powershell
Copy-Item .env.example .env
```

Key variables loaded by FastAPI (`load_local_env()` with `override=False`, so OS/shell env vars always win):

- `DATABASE_URL` (defaults to `sqlite:///.../backend/cloud_deploy.db`)
- `CORS_ORIGIN` (`http://127.0.0.1:5173`)
- `SSH_ADMIN_CIDR` (your `/32` IP, **never** `0.0.0.0/0`)
- `JENKINS_URL` (`http://127.0.0.1:8081`), `JENKINS_JOB_NAME` (`cloud-deploy-pipeline`), `JENKINS_USER`
- `JENKINS_API_TOKEN` — **secret**: set as a Windows User environment variable or in your shell session only (never in `.env` or Git).
  > **Important:** After setting a Windows User env var, you must **restart the backend in a brand-new terminal** so the Python process inherits it. Otherwise Jenkins returns HTTP `403` (backend reports `502: JENKINS_API_TOKEN is missing`).
- Optional VirtualBox target: `VBOX_VM_NAME`, `VBOX_SSH_HOST`, `VBOX_SSH_PORT`, `VBOX_SSH_USER`, `VBOX_SSH_KEY_PATH`, `VBOX_APP_PORT`
- Optional AWS target: `AWS_PROFILE` (e.g. `cda`), `AWS_REGION`, `AWS_INSTANCE_TYPE`, `LAMBDA_FUNCTION_NAME`, `AWS_SSH_PUBLIC_KEY` (public key only)

## 2. Database Migration & Backend (`127.0.0.1:8000`)

```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head
cd ..
.\backend\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

Verify:
- `GET http://127.0.0.1:8000/api/v1/health` → `{"status":"healthy", ...}`
- `GET http://127.0.0.1:8000/api/v1/providers/status` → shows `private`, `aws`, and `jenkins` (including `auth_configured`)

## 3. Frontend Dashboard (`127.0.0.1:5173`)

In a second terminal:

```powershell
npm --prefix frontend install
npm --prefix frontend run dev
```

Open `http://127.0.0.1:5173` in your browser. There is intentionally **no login page**.

## 4. Jenkins CI/CD (`127.0.0.1:8081`)

```powershell
docker-compose up -d --build jenkins
```

- Open `http://127.0.0.1:8081` (bound strictly to `127.0.0.1`).
- Ensure plugins are installed: **Pipeline**, **Git**, **Credentials Binding**, **SSH Agent**.
- Global credential IDs expected by `jenkins/Jenkinsfile`:
  - `aws-access-key-id` (Secret text)
  - `aws-secret-access-key` (Secret text)
  - `aws-ec2-ssh-key` (SSH Username with private key)
- Pipeline job: `cloud-deploy-pipeline` (Pipeline script from SCM → `jenkins/Jenkinsfile` on branch `*/main`).
- Generate an API token in Jenkins (`User → Configure → API Token`) and store it in your Windows User env var `JENKINS_API_TOKEN` (never in `.env`).

## 5. Running All Automated Tests

```powershell
# Backend unit tests (mocked — no real AWS/hypervisor calls)
.\backend\.venv\Scripts\pytest.exe backend\tests -v

# Sample app unit tests
.\sample-app\.venv\Scripts\pytest.exe sample-app\tests -v

# Frontend unit tests + TypeScript/Vite build
npm --prefix frontend test
npm --prefix frontend run build

# Terraform formatting & validation
terraform fmt -check -recursive infrastructure\terraform\
terraform -chdir=infrastructure\terraform\private validate
terraform -chdir=infrastructure\terraform\aws validate
```
