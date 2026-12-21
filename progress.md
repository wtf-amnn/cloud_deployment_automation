# Progress Log

Append-only record of work completed, decisions, test results, and blockers by phase.

---

## Phase 1 — Foundation & Environment Scaffolding (2026-12-21)

### Environment Inspection (Task 1)
- **OS:** Windows (NT 10.0.26300.0, 26H2, AMD64; registry `ProductName` reports Windows 10 Home Single Language)
- **Shell:** Windows PowerShell 5.1.26100.10248
- **Node.js:** `v24.22.1` (`C:\Program Files\nodejs\node.exe`)
- **npm:** `11.19.1`
- **Python:** `3.15.2` (default on PATH), plus `uv`-managed `3.12.14` and `3.11.16`
- **Git:** `2.56.0.windows.3`
- **Docker:** `29.9.2` (`build a82e528`) — note: reading `C:\Users\Amaan\.docker\config.json` was denied inside the command sandbox, so `docker compose` plugin check failed there; standalone `docker-compose` `v5.6.1` was found
- **Terraform:** `v1.17.3` (`windows_amd64`)
- **uv:** `0.13.8`
- **WSL:** installed (`C:\windows\system32\wsl.exe`)
- **Java:** **MISSING** (optional locally since Jenkins runs in Docker in Phase 4)
- **Ansible:** **MISSING** (expected natively on Windows; will run inside WSL or the Jenkins/Linux container in Phase 4)

### Work Completed
- Initialized Git repository (`git init`) and created `.gitignore` covering `node_modules/`, `__pycache__/`, `.venv/`, `.env`, `*.pem`, `*.key`, Terraform `.terraform/`, `*.tfstate*`, `*.tfplan`, SQLite `*.db`/`*.sqlite*`, and build outputs.
- Created `.env.example` with placeholder names only (`DATABASE_URL`, `CORS_ORIGIN`, `SSH_ADMIN_CIDR`, `AWS_REGION`), annotated with the phase that introduces each. No auth/login variables exist anywhere.
- Created full directory layout matching `agent.md` §6 with concise placeholder READMEs for `jenkins/`, `infrastructure/terraform/{private,aws}/`, `infrastructure/ansible/playbooks/`, `sample-app/`, and `docs/`.
- Scaffolded `backend/` (FastAPI, Python `3.12.14` venv in `backend/.venv`):
  - `backend/pyproject.toml` pinned to installed versions: `fastapi==0.168.3`, `uvicorn[standard]==0.58.0`, `pytest==9.2.0`, `httpx==0.29.0`
  - `backend/app/main.py` exposing `GET /api/v1/health` (returns `status`, UTC ISO-8601 `timestamp`, `version`), CORS restricted to `CORS_ORIGIN` (default `http://127.0.0.1:5173`), dev entrypoint bound to `127.0.0.1:8000`
  - Stub structure: `app/{api,core,models,schemas,services}/README.md`, `app/providers/base.py`, `app/providers/{private,aws}/README.md`
  - `backend/tests/test_health.py` (sanity test + `TestClient` health endpoint test)
- Scaffolded `frontend/` (React + Vite + TypeScript):
  - Installed and pinned versions: `react@19.3.1`, `react-dom@19.3.1`, `react-router-dom@7.18.8`, `vite@6.4.6`, `typescript@5.9.3`, `vitest@3.2.7`, `jsdom@25.0.1`, `@testing-library/react@16.3.3`, `@testing-library/jest-dom@6.9.1`, `@vitejs/plugin-react@4.7.0`, `@types/react@19.3.4`, `@types/react-dom@19.3.0`
  - Dev/preview servers bound to `127.0.0.1:5173`
  - Stub routes (no real data, no sign-in): Overview (`/`), New Deployment (`/deployments/new`), Deployment Detail (`/deployments/:id`), Firewall Manager (`/firewall`), History (`/history`)
  - Live `HealthWidget` calling `GET http://127.0.0.1:8000/api/v1/health` (overridable via `VITE_API_BASE_URL`), displaying `healthy` or `unreachable` with a working Refresh button
  - `frontend/src/test/App.test.tsx` (sanity test + mocked-fetch unit tests for healthy and unreachable states)
- Wrote `README.md`, `progress.md`, and `setup.md`.

### Decisions
- Used `uv`-managed Python `3.12.14` instead of default Python `3.15.2` for `backend/.venv` to ensure smooth binary wheel compatibility while staying on Python 3.11+.
- Bound both frontend (`127.0.0.1:5173`) and backend (`127.0.0.1:8000`) explicitly to loopback per `agent.md` §3.
- Kept backend `CORS_ORIGIN` default aligned strictly with `http://127.0.0.1:5173`.

### Verification Results
- `backend\.venv\Scripts\pytest backend -v`: **2 passed**, 1 Starlette deprecation warning (`httpx` vs `httpx2` in `TestClient`), 1.94s.
- Live backend probe (`uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000`):
  - `GET /api/v1/health` returned `200` with `{"status":"healthy","timestamp":"2026-12-21T10:41:09.780918+00:00","version":"0.1.0"}`
  - `Access-Control-Allow-Origin` returned `http://127.0.0.1:5173`
- `npm --prefix frontend test`: **3 passed** (1 test file, 2.11s). Healthy/unreachable widget tests use **mocked `fetch`** (unit tests, not live integration tests).
- `npm --prefix frontend run build` (`tsc --noEmit && vite build`): succeeded in 794ms.
- Live Vite dev server probe (`http://127.0.0.1:5173/`): returned `200` and contained page title `Cloud Deployment Automation Platform`.
- Forbidden reference check across `.env.example`, `backend/`, and `frontend/src/`: only matched two explicit comments stating `"no user accounts or sign-in"` (in `.env.example:3` and `backend/app/main.py:3`); no password, JWT, login, or auth logic exists.

### Notes / Open Items
- `npm install` reported `3 vulnerabilities (1 moderate, 2 critical)` in the dependency tree and `1 package has install scripts not yet covered by allowScripts: esbuild@0.25.12` (tests and build still passed). Owner may review with `npm --prefix frontend audit` later if desired.
- Interactive end-to-end check in the user's browser (starting backend, checking "healthy", stopping backend, checking "unreachable") was not performed from the headless agent shell; noted for manual confirmation below.
- Waiting for project owner approval before starting Phase 2.

---

## Phase 2 — Sample Application & Containerization (2026-12-21)

### Work Completed
- Built minimal Python/Flask + Gunicorn sample application in `sample-app/`:
  - `sample-app/app.py`: `GET /health` (JSON with `status`, `app`, `version`, `build`, `uptime_seconds`) and `GET /` (HTML showing app name, version, build SHA, uptime, and link to `/health`). Supports optional `APP_VERSION`, `BUILD_SHA`, and `PORT` env vars.
  - `sample-app/requirements.txt` (pinned: `Flask==3.1.3`, `gunicorn==27.0.1`) and `sample-app/requirements-dev.txt` (adds `pytest==9.2.0`).
  - `sample-app/Dockerfile`: multi-stage `python:3.12-slim` build installing runtime packages into `/opt/venv`, copying only `/opt/venv` and `app.py` into runtime stage, running as non-root `appuser` (UID `10001`), `EXPOSE 8080`, built-in Python `HEALTHCHECK`, Gunicorn WSGI entrypoint (`2` workers on `0.0.0.0:8080`).
  - `sample-app/.dockerignore`: excludes `tests/`, `requirements-dev.txt`, caches, `.venv/`, `.git/`, docs, `.env*`, and logs.
  - `sample-app/tests/test_app.py`: pytest tests covering `GET /health` and `GET /`.
  - `sample-app/README.md`: documented endpoints, local run/test steps, Docker build/verify steps, and image tagging convention (`sample-app:<git-short-sha>`, `sample-app:dev` for local dev).
- Updated `README.md` feature status table.

### Decisions
- Chose Python `3.12-slim` + Flask + Gunicorn to keep the stack consistent with the backend's Python/pytest tooling and avoid Node/Express sprawl.
- Used `HEALTHCHECK` via stdlib `urllib.request` so the slim image does not need `curl` installed.
- Tagged local dev builds as `sample-app:dev` and reserved `sample-app:<git-short-sha>` for Jenkins builds in Phases 4–5.

### Verification Results
- `sample-app\.venv\Scripts\pytest sample-app\tests -v`: **2 passed** in 1.50s (outside the container).
- `docker build -t sample-app:dev sample-app/`: succeeded (build context `2.87kB`, final image `205MB`).
- Container runtime check (`docker run -d --name sample-app-verify -p 127.0.0.1:8080:8080 sample-app:dev`):
  - `GET http://127.0.0.1:8080/health` → `200`, `{"app":"Cloud Deploy Sample App","build":"dev","status":"healthy","uptime_seconds":0.143,"version":"0.1.0"}`
  - `GET http://127.0.0.1:8080/` → `200`, contains `Cloud Deploy Sample App` and `0.1.0`
  - `docker exec sample-app-verify whoami` → `appuser` (non-root)
  - `docker exec sample-app-verify ls -la /app` → only `app.py` (no test files, dev deps, or caches baked in)
  - Temporary verification container removed after checks.

### Notes / Open Items
- Docker emitted a minor `useradd warning: appuser's uid 10001 is greater than SYS_UID_MAX 999` during build (harmless — user created cleanly as non-root UID 10001).
- Waiting for project owner confirmation and explicit approval before starting Phase 3.

---

## Phase 3 — Backend Core: Data Layer & API (No Authentication) (2026-12-21)

### Work Completed
- Added and pinned `sqlalchemy==2.1.10` and `alembic==1.20.1` in `backend/pyproject.toml`.
- Built SQLAlchemy 2.0 data layer (`backend/app/core/config.py`, `backend/app/core/database.py`, `backend/app/models/entities.py`):
  - Models: `Connection`, `Deployment`, `DeploymentEvent`, `FirewallRule`, `LambdaInvocation` (UUID string PKs, UTC timestamps, SQLite `PRAGMA foreign_keys=ON` enabled on connect).
- Configured Alembic (`backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/script.py.mako`) and generated/applied initial migration `739f43c3a811_initial_schema.py` against local SQLite (`backend/cloud_deploy.db`, git-ignored).
- Implemented Pydantic v2 validation schemas (`backend/app/schemas/api.py`):
  - Validates enums, `repo_url` scheme, CIDR format (`ipaddress.ip_network`), port ranges, ICMP port prohibition, and rejects secret-like config keys.
- Implemented deployment status state machine (`backend/app/services/state_machine.py`) enforcing `pending -> planning -> awaiting_approval -> provisioning -> configuring -> health_checking -> succeeded | failed` (with `failed` reachable from any non-terminal state, and terminal states locked) plus audit event helper (`backend/app/services/audit.py`).
- Implemented `/api/v1` routers (`backend/app/api/{connections,deployments,firewall,lambda_routes}.py`) wired in `backend/app/main.py` with explicit comment documenting intentional no-auth local-only design:
  - `connections`: `GET/POST`, `GET/DELETE /{id}`, `POST /{id}/test` (stubbed `implemented: false`, `unconfigured`).
  - `deployments`: `POST /plan` (dry-run validation stub), `GET/POST`, `status`/`target` filters, `GET /{id}`, `PATCH /{id}/status`, `GET /{id}/logs` (honest empty message), `GET /{id}/events`, `POST /{id}/destroy` (`501`, records `destroy_requested` audit event).
  - `firewall`: `GET/POST`, `PATCH/DELETE /{rule_id}` under `/deployments/{id}/firewall-rules` (data-only CRUD with `applied_state="pending_apply"`, rejects `deny` on `aws` target explaining Security Groups are allow-only, records audit events).
  - `lambda`: `POST /invoke` (`501` stub until Phase 5), `GET /invocations` (`[]` until Phase 5).
- Wired all frontend pages via typed API client (`frontend/src/api/client.ts`):
  - Overview (live counts + recent deployments), New Deployment (target-specific fields + dry-run plan stub + real create), History (live table with status/target filters), Deployment Detail (live metadata, honest `"Not yet triggered"` Jenkins status, disabled Destroy button, firewall rules, logs, audit events), Firewall Manager (data-only CRUD with clear `"Not yet applied to any provider"` banner and AWS allow-only note).
- Replaced deprecated `HTTP_422_UNPROCESSABLE_ENTITY` with `HTTP_422_UNPROCESSABLE_CONTENT` in `deployments.py` and `firewall.py`.

### Verification Results
- `backend\.venv\Scripts\pytest backend -v`: **10 passed** in 0.72s (1 Starlette `httpx`/`httpx2` `TestClient` warning). Includes validation `422` tests, state-machine unit + API tests, firewall CRUD & AWS allow-only tests, Lambda/destroy/plan stub tests, and an explicit test asserting every `/api/v1` router responds without credentials (never `401`/`403`).
- `npm --prefix frontend test`: **5 passed** (2 test files, 2.10s). All page/widget tests use **mocked `fetch`** (unit tests, not live browser tests).
- `npm --prefix frontend run build` (`tsc --noEmit && vite build`): succeeded in 751ms.
- Fresh Alembic migration + live HTTP smoke test against a temporary SQLite DB (`127.0.0.1:8001`):
  - `alembic upgrade head` → `Running upgrade -> 739f43c3a811, initial schema`
  - `GET /api/v1/health` → `healthy`
  - `POST /api/v1/deployments` (no credentials) → created `ec3a1d70-6410-491d-bdb0-f43ad40aed1d`, status `pending`
  - `GET /api/v1/deployments` → count `1`
  - `GET /api/v1/deployments/{id}` → `app_name: sample-app`, `jenkins_build_number: null`
  - `POST .../firewall-rules` with `source_cidr: "not-a-cidr"` → HTTP `422`
- Auth-term search (`\b(jwt|password|login|session)\b`, case-insensitive) across `backend/` and `frontend/` (excluding `.venv`, `node_modules`, `dist`, `__pycache__`, `.pytest_cache`, `*.db`, `package-lock.json`):
  - Zero matches for `jwt`, `password`, or `login`.
  - Only `session` matches are SQLAlchemy's ORM `Session` type/import (`backend/app/api/*.py`, `backend/app/core/database.py`, `backend/app/services/audit.py`) and one line in `backend/app/core/README.md` (`"database session setup"`).
- `git check-ignore -v backend\cloud_deploy.db` → ignored by `.gitignore:30:*.db`.

### Notes / Open Items
- No manual actions required in Phase 3. Waiting for project owner explicit approval before starting Phase 4.

---

## Phase 4 — CI/CD Pipeline & Private Hypervisor Deployment + Firewall (2026-12-21)

### Step 0 Decision (Private Hypervisor Availability)
- Asked project owner whether a Proxmox VE server or libvirt/KVM host is available for real testing.
- Owner clarified they do not have / are unfamiliar with these server hypervisors and asked the agent to make the right decision.
- Because this machine runs Windows Home Single Language without a Proxmox VE or libvirt/KVM host, proceeded honestly under **`phase_4.md` Task 10** ("no real environment available"):
  - Implemented the full `InfrastructureProvider` interface, `PrivateHypervisorProvider` adapter with mocked unit tests, honest `"Private: not configured"` gating in API and UI, and plain-language gap documentation in `docs/setup-private-hypervisor.md`.
  - Never faked or marked any private deployment as `succeeded`.

### Work Completed
- **Provider interface (`backend/app/providers/base.py`):** Defined `InfrastructureProvider` (`is_configured`, `provision_vm`, `get_status`, `start`, `stop`, `delete` with `confirmed=True` gate, `list_rules`, `plan_rule_change`, `apply_rule_change` with `extra_confirmed`, `verify_rules`) plus normalized dataclasses and `ConfirmationRequiredError`.
- **Private adapter (`backend/app/providers/private/adapter.py`):** Implemented `PrivateHypervisorProvider` with injectable `PrivateHypervisorTransport`, sensitive-port detection (`22, 3389, 3306, 5432, 6379, 27017, 1433`), broad CIDR warnings, delete confirmation gate, and UFW `plan -> apply -> verify` flow. Defaults to unconfigured (`is_configured() -> False`).
- **Jenkins setup (`docker-compose.yml`, `jenkins/Jenkinsfile`, `jenkins/README.md`):**
  - Local Jenkins LTS container (`jenkins/jenkins:lts-jdk17`) bound strictly to `127.0.0.1:8081` / `127.0.0.1:50000` with persistent volume `cda_jenkins_home`.
  - Declarative parameterized `jenkins/Jenkinsfile` covering validation, checkout, sample-app tests, Docker build, Terraform validate/plan, manual `input` approval gate, apply/destroy placeholders, Ansible + UFW playbook step, health check, and `post { always { ... } }` callback to FastAPI.
- **Jenkins backend client (`backend/app/services/jenkins.py`):** Moved `httpx==0.29.0` to runtime deps; implemented `build_pipeline_parameters` (rejects `0.0.0.0/0` SSH CIDR) and `trigger_jenkins_build` (reads `JENKINS_URL`/`JENKINS_JOB_NAME`/`JENKINS_USER`/`JENKINS_API_TOKEN` from env only).
- **Terraform & Ansible templates:**
  - `infrastructure/terraform/private/{main.tf,variables.tf,outputs.tf,README.md}` (template only, validates cleanly without a live Proxmox server).
  - `infrastructure/ansible/playbooks/deploy-and-firewall.yml` (installs Docker, runs `sample-app` with `unless-stopped`, configures UFW deny-by-default with restricted `ssh_admin_cidr` and app port, verifies `/health`, captures `ufw status numbered`).
- **Backend API updates:**
  - Added `GET /api/v1/providers/status` (`private`, `aws`, `jenkins` readiness).
  - Added `POST /api/v1/deployments/{id}/trigger` (refuses unconfigured private with `503` and AWS until Phase 5 with `501`).
  - Added `POST /api/v1/deployments/{id}/callback` (blocks marking unconfigured private deployments `succeeded` with `409`).
  - Updated `POST /api/v1/deployments/{id}/destroy` to require explicit `{"confirmed": true}` (`400` if missing).
  - Added `POST /api/v1/deployments/{id}/firewall-rules/plan` returning dry-run summary and sensitive-port warnings.
- **Frontend updates:** Overview displays live provider/Jenkins readiness badges and `"Private: not configured"` banner; New Deployment shows honest `"Private: not configured"` banner; Firewall Manager labels rules `"untested against real infrastructure"` and adds a working **Preview Plan** button.
- **Gap documentation:** Wrote `docs/setup-private-hypervisor.md` explaining Proxmox VE / libvirt/KVM plainly and listing what is required to enable real private deployments later.

### Verification Results
- `backend\.venv\Scripts\pytest backend -v`: **15 passed** in 0.83s (1 Starlette `httpx`/`httpx2` warning).
  - Mocked tests in `test_phase4_private_and_jenkins.py` are **unit tests using mocks**, NOT real hypervisor/Jenkins tests.
- `npm --prefix frontend test`: **5 passed** (1.93s, mocked `fetch` unit tests).
- `npm --prefix frontend run build` (`tsc --noEmit && vite build`): succeeded in 719ms.
- `terraform fmt -check -recursive infrastructure/terraform/private`, `terraform init -backend=false`, `terraform validate`: **Success! The configuration is valid.**
- `docker-compose config --quiet`: **OK**.
- `docker-compose up -d jenkins`: container `cda-jenkins` running, bound to `127.0.0.1:8081->8080/tcp` and `127.0.0.1:50000->50000/tcp`. HTTP probe returned `200` (initial admin password NOT printed or committed).

### Notes / Open Items
- Manual actions pending: finish Jenkins first-time web wizard (`http://127.0.0.1:8081`), install recommended plugins (Pipeline, Git, Credentials Binding), and explicitly confirm no private hypervisor is available before approving Phase 5 (AWS).


### Phase 4 Follow-Up — Real VirtualBox Target (`Ubuntu-Dev`) Enabled & Verified (2026-12-21)

- **Decision (per project owner approval, Option 1):** Use existing Oracle VirtualBox VM **`Ubuntu-Dev`** (Ubuntu 25.04 64-bit, 2 vCPU, 4 GB RAM, user `aman`) as the real private deployment target.
- **Accuracy note (`agent.md` §3):** Oracle VirtualBox is a local desktop hypervisor, **not** Proxmox VE or libvirt/KVM. All API responses, code comments, and docs explicitly label this provider as **`virtualbox`**.
- **Done:**
  - Added localhost-only VirtualBox NAT port forwarding rules live via `VBoxManage` (`127.0.0.1:2222` → guest `22`, `127.0.0.1:8080` → guest `8080`).
  - Added `backend/app/providers/private/vbox_ssh.py` (`VirtualBoxSshTransport`, `parse_ufw_status`, shell-injection-safe `build_ufw_command`); `delete()` removes only the managed `sample-app` Docker container, never the `Ubuntu-Dev` VM.
  - Updated `config.py`, `adapter.py`, `private/__init__.py`, `api/providers.py`, `api/firewall.py` (new live `GET /live`, `POST /apply`, `POST /verify`), `schemas/api.py`, `.env.example`, and `docs/setup-private-hypervisor.md`.
  - Isolated unit tests from ambient hypervisor env vars in `backend/tests/conftest.py` and added mocked unit tests in `backend/tests/test_phase4_private_and_jenkins.py`.
- **Unit test results (mocked — NOT real VM tests):**
  - `backend\.venv\Scripts\pytest.exe backend\tests -v` → **18 passed**.
- **Real integration verification against live `Ubuntu-Dev` (NOT mocked):**
  - SSH key auth (`aman@127.0.0.1:2222`, `cda_ubuntu_dev_ed25519`): **passed** (`SSH_CONNECTION=10.0.2.2 ... 22`, Docker `29.1.3` accessible without sudo, `sudo -n ufw` working).
  - Built `sample-app:vbox-local` (`71b668c91377`) directly inside `Ubuntu-Dev` and deployed via `PrivateHypervisorProvider.provision_vm`.
  - Real HTTP health check from Windows: `GET http://127.0.0.1:8080/health` → **200** `{"app":"Cloud Deploy Sample App","build":"vbox-local","status":"healthy",...}` both before and after enabling UFW.
  - Enabled UFW safely (default incoming `deny`, outgoing `allow`, rules `[1] 22/tcp` and `[2] 8080/tcp` allowed from VirtualBox NAT gateway `10.0.2.2/32`).
  - Verified full FastAPI round-trip (`GET /api/v1/providers/status`, `POST /firewall-rules/plan`, `POST /firewall-rules/apply` add + delete of temporary `18080/tcp` rule, `GET /firewall-rules/live`, `POST /firewall-rules/verify`, and `400` block for broad SSH `0.0.0.0/0` without `extra_confirmed=true`). Temporary rule `18080/tcp` was removed and confirmed gone (`observed_rules` returned to the 2 real rules).
  - Note: Real `ufw status numbered` returns `Status: inactive` with no rules listed until UFW is enabled (observed during initial pre-enable add; fixed by enabling UFW after allowing NAT gateway SSH `10.0.2.2/32`).
- **Remaining manual actions before Phase 5:** finish the local Jenkins setup wizard at `http://127.0.0.1:8081` (install Pipeline, Git, Credentials Binding plugins) and explicitly approve starting Phase 5 (AWS EC2, Security Groups, and Lambda).


## Phase 5 — AWS Public Cloud, Lambda & Security Groups (Code Ready; Paused Before Real AWS Apply) (2026-12-21)

- **Done (zero billable AWS resources created):**
  - Wrote `infrastructure/terraform/aws/` (`versions.tf`, `variables.tf`, `main.tf`, `outputs.tf`, `README.md`) using default VPC (no NAT Gateway charge), `t3.micro` Ubuntu 24.04 EC2 with IMDSv2 + encrypted EBS, allow-only Security Group (SSH restricted to `ssh_admin_cidr`, rejecting `0.0.0.0/0`), `cda-deployment-notifications` DynamoDB table (`PAY_PER_REQUEST`, encrypted), and `cda-deployment-notifier` Lambda (`python3.12`) with least-privilege execution role.
  - Drafted least-privilege IAM policy JSON for owner review at `infrastructure/terraform/aws/iam-policy.example.json` (scoped to project EC2/SG/keypair/Lambda/DynamoDB resources only).
  - Wrote `infrastructure/lambda/deployment_notifier/handler.py` validating `{deployment_id, status, message}` (rejects secret-like keys and invalid statuses) and writing to DynamoDB.
  - Wrote `infrastructure/ansible/playbooks/aws-deploy-and-firewall.yml` (Docker + `sample-app` + UFW defense-in-depth, commenting that AWS Security Groups are allow-only).
  - Extended `jenkins/Jenkinsfile` with AWS parameters (`AWS_REGION`, `AWS_INSTANCE_TYPE`, `LAMBDA_FUNCTION_NAME`), AWS playbook selection, and Lambda invoke stage stub wired for Jenkins Credentials Binding.
  - Implemented `backend/app/providers/aws/adapter.py` (`AwsProvider`, `Boto3AwsTransport`), updated `config.py`, `services/jenkins.py`, `api/providers.py`, `api/deployments.py`, `api/firewall.py`, and `api/lambda_routes.py` (`POST /api/v1/lambda/invoke` & `GET /api/v1/lambda/invocations`). Refuses honestly with `503` when AWS credentials/profile are unset.
  - Added `docs/setup-aws.md`, updated `.env.example` and `.gitignore` (`.build/`).
- **Tests & checks (all mocked — NOT real AWS tests):**
  - `backend\.venv\Scripts\pytest.exe backend\tests -v` → **23 passed** (new mocked tests in `backend/tests/test_phase5_aws_and_lambda.py`; updated Phase 3 Lambda unconfigured test assertion from `501` to `503`).
  - `terraform fmt -check -recursive infrastructure\terraform\` → **passed (`FMT_OK`)**.
  - `python -m py_compile infrastructure\lambda\deployment_notifier\handler.py` → **passed**.
- **Blocked / awaiting owner manual actions (before any real `terraform apply`):**
  - AWS account + billing alerts, review & attach least-privilege IAM policy (`iam-policy.example.json`), add IAM access key/secret to Jenkins Credentials only, confirm region/instance type/`SSH_ADMIN_CIDR`/EC2 SSH public key, and give explicit confirmation before the first real billable `terraform apply` (and before any `terraform destroy`).
  - `terraform init -backend=false && terraform validate` on `infrastructure/terraform/aws/` → **Success! The configuration is valid.** (`hashicorp/aws v5.100.0`, `hashicorp/archive v2.8.1`). Zero AWS resources created.


### Phase 5 Completion Pass (2026-12-22)

- **Checked owner's progress:**
  - Local AWS CLI installed (`aws-cli/2.44.5`), currently unconfigured (`profile`, `access_key`, `secret_key`, `region` unset locally).
  - Jenkins global credential IDs confirmed present (values never read or printed): `aws-access-key-id`, `aws-secret-access-key`.
  - SSH public key `~/.ssh/cda-deployment.pub` exists locally (private key never read or printed).
  - Missing in Jenkins: `aws-ec2-ssh-key` credential and the `cloud-deploy-pipeline` job (`/var/jenkins_home/jobs` is empty).
- **Fixed & completed (zero billable AWS resources created):**
  - Built custom Jenkins image `jenkins/Dockerfile` (`cda-jenkins:phase5`) and updated `docker-compose.yml` to include `python3`, `python3-venv`, Terraform `1.10.5`, Ansible `[core 2.22.1]` + `community.general:14.1.0`, and AWS CLI `2.44.5` (deliberately no Docker socket mount). Recreated `cda-jenkins` reusing `cda_jenkins_home`; verified credential IDs survived intact.
  - Fixed `LambdaInvokeRequest.function_name` default in `backend/app/schemas/api.py` (`None` instead of `"deployment-notifier"`) so omitting it falls back to `cda-deployment-notifier`.
  - Added `get_aws_ssh_public_key()` and optional `SSH_PUBLIC_KEY` Jenkins parameter support (rejecting private key headers) in `config.py`, `jenkins.py`, and `deployments.py`.
  - Updated `infrastructure/terraform/aws/iam-policy.example.json` to include `ec2:ModifySecurityGroupRules` (live SG edits) and `iam:UntagRole`.
  - Updated `infrastructure/ansible/playbooks/aws-deploy-and-firewall.yml` and `jenkins/Jenkinsfile` so Ansible copies `sample-app/` to the EC2 guest and builds the Docker image on-host (no container registry required), and `DESTROY_MODE` handles omitted `SSH_PUBLIC_KEY` cleanly.
  - Completed Phase 5 frontend UI:
    - `OverviewPage.tsx`: added manual AWS Lambda test invocation control (`POST /api/v1/lambda/invoke`) and invocation history table (`GET /api/v1/lambda/invocations`), honest readiness badges/banners.
    - `FirewallManagerPage.tsx`: wired live plan → apply → verify UI (`GET /live`, `POST /apply`, `POST /verify`), extra confirmation checkbox for sensitive/broad rules (`0.0.0.0/0` port 22 etc.), allow-only enforcement on AWS target, and honest state badges (`verified`, `failed`, `applied_mismatch`, `pending_apply`).
    - `DeploymentDetailPage.tsx`: wired Trigger Jenkins Build button, Destroy confirmation panel (`confirmed: true`), clickable Jenkins build link, and per-deployment Lambda invocations table.
    - `NewDeploymentPage.tsx`: added `application_exposure` selector (`internal`/`public`) and live target readiness banners.
- **Verification (unit tests use MOCKS — NOT real AWS calls):**
  - `backend\.venv\Scripts\pytest.exe backend\tests -v` → **25 passed** (added mocked `Boto3AwsTransport` tests, default `function_name` fallback test, private-key rejection test; updated stale Phase 3 logs message assertion).
  - `npm --prefix frontend test` → **8 passed** (added mocked-fetch tests for Overview Lambda invocation, Firewall Manager broad-SSH extra-confirmation gate, and Deployment Detail destroy confirmation).
  - `npm --prefix frontend run build` (`tsc --noEmit && vite build`) → succeeded.
  - `terraform fmt -check -recursive infrastructure\terraform\` → passed; `terraform validate` on `infrastructure/terraform/aws/` → **Success! The configuration is valid.**
  - `docker-compose config --quiet` → OK; `python -m py_compile` on Lambda handler → OK.
- **Remaining before real end-to-end AWS run & teardown:** see Phase 5 manual steps in `setup.md`.
