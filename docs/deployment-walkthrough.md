# Deployment Walkthrough & Behind-the-Scenes Guide (`Test_1`)

This guide documents real end-to-end tests of deploying [`https://github.com/wtf-amnn/Test_1`](https://github.com/wtf-amnn/Test_1) (a Vite + React 19 single-page app) on both the **private target** (VirtualBox `Ubuntu-Dev`) and the **public target** (AWS EC2 via Jenkins), recorded on **2026-12-22**.

It is written so you can explain both flows step-by-step during demos, vivas, or presentations.

---

## 1. Quick Summary of Test Results

| Target | Deployment ID | Final Status | Endpoint / Result |
| --- | --- | --- | --- |
| **Private** (VirtualBox `Ubuntu-Dev`) | `d6396eed-1d2a-4f15-aea3-27d33f870625` | **`succeeded`** | Live at `http://127.0.0.1:8100` (HTTP 200, Vite React SPA served by Nginx, `sample-app` on `:8080` untouched) |
| **Public** (AWS EC2 via Jenkins #9) | `f41a0ea1-3ea7-4ba3-84e0-fa2e138bb603` | **`failed`** (honest block) | Stopped at `terraform plan`: AWS Organizations SCP `p-1df3r26k` explicitly denies `ec2:DescribeVpcs` and `ec2:DescribeImages`. Zero billable AWS resources created. |

---

## 2. Why "Failed to fetch" Happened (+ Fixes Applied)

When a browser shows `Failed to fetch`, the frontend's `fetch("http://127.0.0.1:8000/api/v1/...")` call never received a valid CORS-allowed HTTP response. During testing we found **three real causes / traps**:

1. **Backend (and frontend) weren't running:** Only Jenkins (`127.0.0.1:8081`) and VirtualBox `Ubuntu-Dev` (`127.0.0.1:2222`, `:8080`) were listening. Ports `8000` (FastAPI) and `5173` (Vite) were closed, so every API call failed at TCP connect.
2. **Relative SQLite path trap (fixed):** `.env` sets `DATABASE_URL=sqlite:///./cloud_deploy.db`. Launching `uvicorn app.main:app --app-dir backend` from the **repo root** created an empty `0`-byte `cloud_deploy.db` in the repo root instead of reading `backend/cloud_deploy.db` (81 KB, with Alembic tables). Fixed in [`backend/app/core/config.py`](../backend/app/core/config.py) so `sqlite:///./...` always resolves relative to `backend/`, and deleted the stray empty root DB.
3. **Strict CORS origin (`127.0.0.1` vs `localhost`):** `.env` sets `CORS_ORIGIN=http://127.0.0.1:5173`. Always open **`http://127.0.0.1:5173`** (not `http://localhost:5173`), or the browser blocks responses and reports `Failed to fetch`.

### Additional Bugs Found & Fixed During Live Testing

1. **Docker bridge DNS blocked by UFW on `Ubuntu-Dev` (`rc=127: sh: vite: not found`):**
   - Previous failed deploy `25767e53` stopped during `npm run build` because `node_modules/.bin` and `node_modules/vite` were empty.
   - Root cause: `Ubuntu-Dev` has UFW set to `Default: deny (incoming), allow (outgoing), deny (routed)`. That blocked outbound DNS/HTTPS inside Docker's default bridge network during `docker build` (`wget: bad address 'registry.npmjs.org'`).
   - Fix: updated [`infrastructure/scripts/deploy_repo.py`](../infrastructure/scripts/deploy_repo.py) to pass `--network=host` to `docker build` (and `--no-audit --no-fund` to `npm ci`/`npm install`) so builds resolve npm/PyPI cleanly **without** weakening UFW's inbound or routed firewall rules.
2. **Truncated failure logs in `private_deployer.py`:**
   - Error messages were sliced to `[:500]` characters before being written to `deployment.logs`, hiding the real `docker build` failure line.
   - Fix: updated [`backend/app/services/private_deployer.py`](../backend/app/services/private_deployer.py) to append up to 4,000 chars of failure details under `[failed-detail]` in `deployment.logs` while keeping event summaries concise.

---

## 3. What `Application Exposure` Means

In **New Deployment**, the dropdown controls **who is allowed to connect to the deployed app's HTTP port** in the firewall/Security Group:

| Option | Firewall Rule Created | Who Can Reach the App Port | Best Used For |
| --- | --- | --- | --- |
| **`internal`** | Allow TCP `<app_port>` only from `SSH_ADMIN_CIDR` (in `.env`: `106.192.48.210/32`) | **Only your own IP address** (`/32` = single IP) | Private testing, college demos, internal tools |
| **`public`** | Allow TCP `<app_port>` from `0.0.0.0/0` (every IPv4 address) | **Anyone on the internet** who knows the IP and port | Public websites or apps meant for external users |

**Important security details:**
- **SSH (port `22`) is never opened to `0.0.0.0/0`**, even when `exposure = public`. It stays locked to `SSH_ADMIN_CIDR` (enforced by Pydantic, `jenkins/Jenkinsfile`, Terraform, and Ansible).
- **Where it takes effect in code:**
  - **AWS:** [`infrastructure/terraform/aws/main.tf`](../infrastructure/terraform/aws/main.tf) sets `app_cidrs = var.application_exposure == "public" ? ["0.0.0.0/0"] : [var.ssh_admin_cidr]`, and [`infrastructure/ansible/playbooks/aws-deploy-and-firewall.yml`](../infrastructure/ansible/playbooks/aws-deploy-and-firewall.yml) applies the matching UFW rule inside the EC2 guest as defense-in-depth.
  - **Private (VirtualBox `Ubuntu-Dev`):** Currently, [`backend/app/services/private_deployer.py`](../backend/app/services/private_deployer.py) always binds VirtualBox NAT forwarding strictly to `127.0.0.1:<host_port>` and sets the guest UFW source to `10.0.2.2/32` (the VirtualBox NAT gateway IP representing your host PC). So on local VirtualBox, the app is **always reachable only from your own PC** regardless of whether you select `internal` or `public`.

---

## 4. Architecture Comparison (How Both Paths Work)

```mermaid
flowchart TD
    UI["React Dashboard\n(127.0.0.1:5173)"] -->|"POST /api/v1/deployments\nPOST .../trigger"| API["FastAPI Backend\n(127.0.0.1:8000)"]
    API --> DB[("SQLite\nbackend/cloud_deploy.db")]

    API -->|"target = private (virtualbox)"| PD["private_deployer.py\n(background thread)"]
    PD -->|"1. GitHub tarball API\n(optional Bearer token)"| GH["GitHub: wtf-amnn/Test_1"]
    PD -->|"2. Allocate free port\n(8100-8999)"| PA["port_allocator.py"]
    PD -->|"3. SSH upload + run\ndeploy_repo.py"| VM["Ubuntu-Dev VM\n(127.0.0.1:2222)"]
    VM -->|"4. Auto-detect SPA\ndocker build --network=host\nnode:20-alpine -> nginx:alpine"| CNT["Container: cda-test-1-private-d6396eed\nHost port 8100 -> Container port 80"]
    VM -->|"5. UFW allow 8100/tcp\nfrom 10.0.2.2/32"| UFW["UFW Firewall"]
    PD -->|"6. VBoxManage natpf1\n127.0.0.1:8100 -> guest:8100"| NAT["VirtualBox NAT"]
    PD -->|"7. HTTP probe\nhttp://127.0.0.1:8100"| CNT

    API -->|"target = aws\nPOST /buildWithParameters"| JK["Jenkins LTS (Docker)\n(127.0.0.1:8081)"]
    JK -->|"Checkout Jenkinsfile\nfrom origin/main"| REPO["Platform Git Repo"]
    JK -->|"terraform fmt/init/validate/plan"| TF["Terraform AWS Module\n(VPC, AMI, EC2, SG, Lambda, DynamoDB)"]
    TF -.->|"Currently blocked by\nSCP p-1df3r26k"| AWS["AWS (us-east-1)"]
    JK -->|"POST .../callback"| API
```

---

## 5. Step-by-Step: Private Deployment (`Ubuntu-Dev` VirtualBox)

### What You Do (Frontend / API)
1. Open `http://127.0.0.1:5173/deployments/new`.
2. Fill in:
   - **App Name:** `test-1-private`
   - **Target:** `private` (Private Hypervisor VM)
   - **Exposure:** `internal`
   - **Repo URL:** `https://github.com/wtf-amnn/Test_1`
   - **Branch/Ref:** `main`
   - **Preferred Port:** `8080`
3. Click **Review Deployment** → **Confirm & Create Deployment** (`POST /api/v1/deployments`).
4. Click **Build & Deploy** (`POST /api/v1/deployments/{id}/trigger`).

### What Happens Behind the Scenes (Verified Trace)
1. **Validation & record creation (`pending`):** FastAPI validates the request via Pydantic, inserts a row into `backend/cloud_deploy.db`, and records a `created` audit event.
2. **Direct trigger dispatch:** Because `target == "private"` and `get_private_provider_kind() == "virtualbox"`, FastAPI skips Jenkins and spawns a background daemon thread (`execute_private_repo_deployment`) inside `backend/app/services/private_deployer.py`. No manual approval prompt is required.
3. **Repository fetch (`planning`):**
   - `parse_github_url()` extracts `("wtf-amnn", "Test_1")`.
   - `fetch_repo_archive()` downloads `https://api.github.com/repos/wtf-amnn/Test_1/tarball/main` (34,219 bytes). For private GitHub repos, an optional transient PAT is sent only in the `Authorization: Bearer` header and never saved to SQLite or logs.
   - `strip_tarball_root()` removes GitHub's wrapper folder and rejects path-traversal entries (`..`, absolute paths).
4. **Multi-app port allocation:**
   - `port_allocator.py` reads reserved ports (`22, 2222, 5173, 8000, 8080, 8081, 50000`), active DB ports, and existing VirtualBox NAT rules (`8080` is already used by `sample-app`).
   - It skips `8080` and assigns **`8100`** so multiple apps run side by side without interfering.
   - App ID becomes **`test-1-private-d6396eed`**.
5. **SSH upload & remote build (`provisioning`):**
   - Streams the `.tar.gz` archive and `infrastructure/scripts/deploy_repo.py` over SSH (`127.0.0.1:2222`) into `/home/aman/cda-apps/test-1-private-d6396eed/`.
   - `deploy_repo.py` inspects `package.json`, sees `react` + `vite` + `scripts.build`, and detects **`spa` (container port 80)**.
   - Generates `.cda.Dockerfile` (multi-stage: `node:20-alpine` runs `npm ci --legacy-peer-deps --no-audit --no-fund && npm run build`, then copies `dist/` into `nginx:alpine`) and `.cda.nginx.conf` (SPA `try_files $uri $uri/ /index.html;`).
   - Builds `cda-test-1-private-d6396eed:latest` (**103 MB**) with `docker build --network=host`.
   - Starts container `cda-test-1-private-d6396eed` with `--label cda.app_id=test-1-private-d6396eed`, `--restart unless-stopped`, and `-p 0.0.0.0:8100:80`.
6. **Guest firewall (UFW) update:**
   - Runs `sudo -n ufw allow in from 10.0.2.2/32 to any port 8100 proto tcp comment "CDA app test-1-private-d6396eed"`.
   - Verified active rules inside `Ubuntu-Dev`:
     - `[1] 22/tcp ALLOW IN 10.0.2.2` (SSH)
     - `[2] 8080/tcp ALLOW IN 10.0.2.2` (`sample-app`)
     - `[3] 8100/tcp ALLOW IN 10.0.2.2` (`test-1-private-d6396eed`)
7. **Host NAT forwarding (`configuring`):**
   - `VBoxManage controlvm Ubuntu-Dev natpf1 "cda-test-1-private-d6396eed,tcp,127.0.0.1,8100,,8100"`.
   - Bound strictly to `127.0.0.1` so the app isn't exposed to the LAN.
8. **Double health check (`health_checking` → `succeeded`):**
   - First inside the VM (`deploy_repo.py`), then from your Windows host (`_probe_forwarded_url`) probing `/health` → `/api/health` → `/` → `/docs`.
   - Note: Nginx's SPA fallback (`try_files ... /index.html`) returns `HTTP 200` with `index.html` for `/health`.
   - Recorded `resource_endpoint = http://127.0.0.1:8100` and status **`succeeded`**.
   - **Verified live response:** `HTTP 200` returning `<title>test-1</title>` with `/assets/index-B44o1zsz.js` and `/assets/index-DykytF2W.css`.

### Cleanup (Per-App Destroy)
Clicking **Destroy** (with checkbox confirmation) removes **only** that app's containers, images, Docker network, UFW rule (`8100/tcp`), and VirtualBox NAT rule — leaving `Ubuntu-Dev` and `sample-app` (`:8080`) untouched.

---

## 6. Step-by-Step: Public Deployment (AWS EC2 via Jenkins)

### What You Do (Frontend / API)
1. Open `http://127.0.0.1:5173/deployments/new`.
2. Fill in:
   - **App Name:** `test-1-aws-public`
   - **Target:** `aws` (AWS EC2 Instance)
   - **Exposure:** `public` (port `8080` open to `0.0.0.0/0`; SSH `22` stays locked to `SSH_ADMIN_CIDR`)
   - **Repo URL:** `https://github.com/wtf-amnn/Test_1`
   - **Branch/Ref:** `main`
   - **AWS Region / Instance Type:** `us-east-1` / `t3.micro`
3. Read the **AWS Cost Warning**, click **Review Deployment** → **Confirm & Create Deployment**.
4. Click **Build & Deploy (Jenkins)**.

### What Happens Behind the Scenes (Verified Trace — Build #9)
1. **Validation & record creation (`pending`):** FastAPI writes the deployment row to SQLite (free — no AWS calls yet).
2. **Jenkins trigger:** FastAPI verifies AWS credentials/profile are set, checks `SSH_ADMIN_CIDR` is not `0.0.0.0/0` (it uses `106.192.48.210/32` from `.env`), checks `AWS_SSH_PUBLIC_KEY` contains no private key material, and calls:
   - `POST http://127.0.0.1:8081/job/cloud-deploy-pipeline/buildWithParameters` (HTTP `201`, queue item `18` → build **`#9`**).
   - Auth uses `JENKINS_USER` + `JENKINS_API_TOKEN` from the backend OS environment.
3. **Jenkins SCM checkout (`planning`):**
   - Jenkins calls back `POST http://host.docker.internal:8000/api/v1/deployments/{id}/callback` to set status `planning` and record build `#9`.
   - **Important note observed in build #9:** Jenkins pulls `jenkins/Jenkinsfile` from **`origin/main`** (`5caf60a`, `"first commit"`), so your **local uncommitted edits** to `jenkins/Jenkinsfile` (which replace `Test Sample App` with `Clone Target Repository` + `Inspect Target Repo` and make `APPROVAL_REQUIRED` optional) will **not** run in Jenkins until committed and pushed to GitHub.
4. **Pipeline stages executed in build #9:**
   - `Validate Parameters` → passed
   - `Checkout Source` → checked out `5caf60a`
   - `Test Sample App` → created venv, ran `pytest sample-app/tests -v` (`2 passed in 0.09s`)
   - `Build Docker Image` → skipped (no Docker CLI/socket inside Jenkins container for security)
   - `Terraform Validate & Plan` → ran `terraform fmt -check`, `terraform init -backend=false`, `terraform validate`, and `terraform plan` using Jenkins Credentials Binding (`aws-access-key-id`, `aws-secret-access-key`)
5. **Why build #9 stopped (`failed`):**
   - AWS Organizations Service Control Policy (`arn:aws:organizations::668668057765:policy/o-b3fwek3eiu/service_control_policy/p-1df3r26k`) returned **HTTP 403 `UnauthorizedOperation`** on:
     - `ec2:DescribeVpcs` (`data.aws_vpc.default`)
     - `ec2:DescribeImages` (`data.aws_ami.ubuntu`)
   - Because the plan failed, Jenkins skipped `Approval Gate`, `Terraform Apply / Destroy`, `Ansible Configure & Firewall`, `Health Check`, and `Invoke AWS Lambda Notifier`.
   - Jenkins' `post { always }` webhook called back FastAPI with `status: "failed"`, cleanly updating the dashboard. **Zero AWS resources were created.**
6. **What happens once the SCP is lifted (or on an unrestricted personal AWS account):**
   - `terraform apply` creates:
     - `aws_key_pair` (using your public SSH key only)
     - `aws_security_group` (stateful, allow-only: SSH `22` from `SSH_ADMIN_CIDR`, app port `8080` from `0.0.0.0/0` for `public` or `SSH_ADMIN_CIDR` for `internal`)
     - `aws_instance` (`t3.micro`, Ubuntu 24.04, encrypted 16 GB `gp3`, IMDSv2 enforced)
     - `aws_dynamodb_table` (`cda-deployment-notifications`, `PAY_PER_REQUEST`, encrypted)
     - `aws_lambda_function` (`cda-deployment-notifier`, least-privilege `PutItem` + CloudWatch logs)
   - Ansible (`aws-deploy-and-firewall.yml`) installs Docker + UFW (defense-in-depth), uploads the repo tarball + `deploy_repo.py`, builds/runs the app, and enforces UFW rules matching `application_exposure`.
   - Jenkins verifies HTTP reachability on `http://<EC2_PUBLIC_IP>:8080`, invokes Lambda to record the notification in DynamoDB, and posts `succeeded` back to FastAPI.

---

## 7. Side-by-Side Comparison (Easy to Explain)

| Aspect | Private (`Ubuntu-Dev` VirtualBox) | Public (AWS EC2) |
| --- | --- | --- |
| **Orchestrator** | FastAPI background thread (`private_deployer.py`) | Jenkins LTS in Docker (`jenkins/Jenkinsfile`) |
| **Target host** | Existing local VirtualBox VM (`Ubuntu-Dev`) | New EC2 instance (`t3.micro`, Ubuntu 24.04) |
| **How repo is fetched** | GitHub tarball API in FastAPI (optional transient PAT) | `git clone` in Jenkins (once updated `Jenkinsfile` is pushed) |
| **IaC / Provisioning** | None needed (VM already exists) | Terraform (`infrastructure/terraform/aws/`) |
| **App deployment** | SSH + `deploy_repo.py` → Docker container | Ansible + `deploy_repo.py` → Docker container |
| **Multi-app support** | Yes — unique port `8100–8999`, isolated container/label | One EC2 instance per deployment (`deployment_id` prefix) |
| **Firewall** | UFW (`10.0.2.2/32` only) + localhost-only NAT forward | AWS Security Group (allow-only) + guest UFW |
| **Effect of `exposure`** | Always localhost-only (`127.0.0.1`) on VirtualBox | `internal` = `SSH_ADMIN_CIDR`, `public` = `0.0.0.0/0` |
| **Cost** | $0 (local machine) | Potentially billable (EC2, EBS, Lambda, DynamoDB) |
| **Notifications** | SQLite `deployment_events` audit log | SQLite audit log + AWS Lambda → DynamoDB |

---

## 8. How to Run Locally Without "Failed to fetch"

1. Start Docker Desktop & Jenkins (`http://127.0.0.1:8081`):
   ```powershell
   docker-compose up -d jenkins
   ```
2. Ensure VirtualBox VM `Ubuntu-Dev` is running (for private deployments).
3. Start FastAPI backend in a terminal that has `JENKINS_API_TOKEN` set (`http://127.0.0.1:8000`):
   ```powershell
   .\backend\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 127.0.0.1 --port 8000
   ```
4. Start Vite frontend in a second terminal (`http://127.0.0.1:5173`):
   ```powershell
   npm --prefix frontend run dev
   ```
5. Open **`http://127.0.0.1:5173`** (always `127.0.0.1`, not `localhost`).
