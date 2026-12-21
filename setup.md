# Setup Log

Running record of environment variables, external accounts, and manual actions. Never store real secret values in this file.

## Environment Variables (from `.env.example`)

| Variable | Introduced | Purpose | Value Set? |
|---|---|---|---|
| `DATABASE_URL` | Phase 3 | SQLite URL (default: `sqlite:///.../backend/cloud_deploy.db`) | Default active |
| `CORS_ORIGIN` | Phase 1 | Allowed local frontend origin (`http://127.0.0.1:5173`) | Placeholder/default |
| `SSH_ADMIN_CIDR` | Phase 4 | Admin `/32` CIDR allowed for SSH during provisioning (never `0.0.0.0/0`) | Placeholder only |
| `JENKINS_URL` | Phase 4 | Local Jenkins URL (`http://127.0.0.1:8081`) | Placeholder/optional |
| `JENKINS_JOB_NAME` | Phase 4 | Parameterized Jenkins job name (`cloud-deploy-pipeline`) | Default active |
| `VBOX_VM_NAME` | Phase 4 (VirtualBox) | Local VirtualBox VM name (`Ubuntu-Dev`) | Optional env var |
| `VBOX_SSH_HOST` | Phase 4 (VirtualBox) | Localhost NAT SSH host (`127.0.0.1`) | Optional env var |
| `VBOX_SSH_PORT` | Phase 4 (VirtualBox) | Localhost NAT SSH port (`2222`) | Optional env var |
| `VBOX_SSH_USER` | Phase 4 (VirtualBox) | Ubuntu VM login user (`aman`) | Optional env var |
| `VBOX_SSH_KEY_PATH` | Phase 4 (VirtualBox) | Path to local ed25519 SSH private key (path only, never committed) | Optional env var |
| `VBOX_APP_PORT` | Phase 4 (VirtualBox) | Localhost NAT forwarded app port (`8080`) | Optional env var |
| `AWS_REGION` | Phase 5 | AWS region for EC2, Security Groups, and Lambda | Default `us-east-1` |
| `AWS_INSTANCE_TYPE` | Phase 5 | Default EC2 instance type (free-tier-eligible) | Default `t3.micro` |
| `LAMBDA_FUNCTION_NAME` | Phase 5 | Notifier Lambda function name | Default `cda-deployment-notifier` |

Optional frontend override (not required in `.env`): `VITE_API_BASE_URL` (defaults to `http://127.0.0.1:8000`).

## External Accounts

None required in Phase 1.

## Pending Manual Actions (Phase 1)

1. **Prerequisites (already mostly installed):**
   - Already present: Node.js `v24.22.1`, npm `11.19.1`, Python `3.15.2` (and `uv`-managed `3.12.14` / `3.11.16`), Git `2.56.0.windows.3`, Docker `29.9.2`, `docker-compose` `v5.6.1`, Terraform `v1.17.3`, WSL.
   - Missing **Java**: not required locally because Jenkins will run in Docker in Phase 4. If you still want Java locally:
     ```powershell
     winget install --id EclipseAdoptium.Temurin.21.JDK -e
     ```
   - Missing **Ansible**: Ansible does not run natively on Windows. Plan to run it inside WSL (Ubuntu) or inside the Jenkins Docker container in Phase 4. To verify/install inside WSL later:
     ```bash
     wsl -- sudo apt update && sudo apt install -y ansible
     ```
2. **Verify Docker Desktop works outside the sandbox** (optional now, required before Phase 4):
   ```powershell
   docker version
   docker compose version
   ```
3. **Optional browser smoke check of Phase 1 health widget:**
   - Start backend: `backend\.venv\Scripts\uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000`
   - Start frontend: `npm --prefix frontend run dev`
   - Open `http://127.0.0.1:5173` and verify the sidebar widget shows **healthy**; stop the backend and click **Refresh** to verify it shows **unreachable**.
4. **Confirm approval** to begin Phase 2. *(Completed 2026-12-21.)*

## Pending Manual Actions (Phase 2)

1. **Confirm Docker builds and runs `sample-app:dev` on your machine** (optional re-run; already verified by the agent):
   ```powershell
   docker build -t sample-app:dev sample-app/
   docker run -d --name sample-app-dev -p 127.0.0.1:8080:8080 sample-app:dev
   curl http://127.0.0.1:8080/health
   docker exec sample-app-dev whoami
   docker rm -f sample-app-dev
   ```
2. **No credentials or cloud resources** are required in Phase 2.
3. **Confirm approval** to begin Phase 3. *(Completed 2026-12-21.)*

## Pending Manual Actions (Phase 3)

- **None.** No accounts, credentials, or cloud resources are needed in Phase 3.
- Optional sanity check:
  ```powershell
  # Backend (in backend/)
  .\.venv\Scripts\alembic upgrade head
  .\.venv\Scripts\uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

  # Frontend (from repo root)
  npm --prefix frontend run dev
  ```
  Open `http://127.0.0.1:5173`, create a deployment in **New Deployment**, inspect it in **History** and **Deployment Detail**, and add/edit/delete a rule in **Firewall Manager** (try an invalid CIDR to see the `422` validation error).
- **Confirm approval** to begin Phase 4. *(Completed 2026-12-21.)*

## Pending Manual Actions (Phase 4)

1. **Finish the local Jenkins setup wizard** (Jenkins is already running at `http://127.0.0.1:8081`):
   - Retrieve the initial admin password locally (never paste it into chat or commit it):
     ```powershell
     docker exec cda-jenkins cat /var/jenkins_home/secrets/initialAdminPassword
     ```
   - Open `http://127.0.0.1:8081`, unlock Jenkins with that password, and install the required plugins: **Pipeline**, **Git**, and **Credentials Binding** (or "Install suggested plugins", which includes all three).
   - Create an admin user inside Jenkins for your own local access.
2. **Confirm private target setup (completed 2026-12-21 via Option 1):**
   - `Ubuntu-Dev` (VirtualBox, user `aman`) is configured with localhost-only NAT forwarding (`127.0.0.1:2222 -> 22`, `127.0.0.1:8080 -> 8080`), SSH key auth (`cda_ubuntu_dev_ed25519`), Docker `29.1.3`, and UFW `0.36.2` (active, deny incoming by default, allowing `22/tcp` and `8080/tcp` from `10.0.2.2/32`).
   - Honestly labeled as **`virtualbox`** (not Proxmox VE or libvirt/KVM) — see [docs/setup-private-hypervisor.md](docs/setup-private-hypervisor.md).
   - No password or private key material was shared or committed.
3. **Confirm approval** to begin Phase 5 (AWS EC2, Security Groups, and Lambda).


## Pending Manual Actions (Phase 5 — Pause Before Any Real AWS Apply)

**Already done (verified 2026-12-22):**
- Local AWS CLI installed (`aws-cli/2.44.5`).
- Jenkins credentials `aws-access-key-id` and `aws-secret-access-key` present (GLOBAL scope; values never read).
- Local SSH public key `~/.ssh/cda-deployment.pub` present (private key kept outside repo, never read).
- Custom Jenkins image `cda-jenkins:phase5` built and running at `http://127.0.0.1:8081` with `python3`, Terraform `1.10.5`, Ansible `2.22.1` (+ `community.general:14.1.0`), and AWS CLI `2.44.5`.

**Still required from project owner before running a real AWS deployment:**
1. **AWS account & billing alerts:** Confirm billing alerts are enabled in the AWS Billing Console before creating any billable resource.
2. **Verify least-privilege IAM policy:** Ensure your IAM user has [infrastructure/terraform/aws/iam-policy.example.json](infrastructure/terraform/aws/iam-policy.example.json) attached (updated 2026-12-22 to include `ec2:ModifySecurityGroupRules` and `iam:UntagRole`) with `<REGION>` and `<ACCOUNT_ID>` replaced — never root/admin.
3. **Configure local AWS CLI profile (optional for backend/dashboard live Lambda & SG calls):** Run `aws configure --profile cda` locally (never paste secrets into chat or `.env`), then start the backend with `$env:AWS_PROFILE="cda"` (and `$env:AWS_REGION="<region>"`).
4. **Add EC2 SSH private key credential in Jenkins:** Under **Manage Jenkins → Credentials → System → Global credentials**, add ID `aws-ec2-ssh-key` (Kind: **SSH Username with private key**, Username: `ubuntu`, paste the private key matching `~/.ssh/cda-deployment.pub`).
5. **Create the Jenkins Pipeline job (`cloud-deploy-pipeline`):** Create a Pipeline job pointing to `jenkins/Jenkinsfile` (or paste/SCM from your Git repo), and ensure **Jenkins URL + API token** are set in your backend shell (`JENKINS_URL=http://127.0.0.1:8081`, `JENKINS_JOB_NAME=cloud-deploy-pipeline`, `JENKINS_USER`, `JENKINS_API_TOKEN`) so the dashboard can trigger builds and fetch live console logs.
6. **Provide non-secret deployment parameters:** Confirm AWS region (default `us-east-1`), instance type (default `t3.micro`, free-tier-eligible — confirm you understand charges may apply beyond free tier), your current public IP as `SSH_ADMIN_CIDR` (`/32`, never `0.0.0.0/0`), and pass the contents of `~/.ssh/cda-deployment.pub` as `SSH_PUBLIC_KEY` (or `$env:AWS_SSH_PUBLIC_KEY`).
7. **Note on first-time Git repo:** `git log` currently has no commits yet — commit and push (or use local Pipeline script) so Jenkins' `checkout scm` can read `jenkins/Jenkinsfile` and `sample-app/`.
8. **Explicit confirmations required before execution:**
   - Separate confirmation immediately before the first real `terraform apply` (EC2 + Security Group + DynamoDB + Lambda).
   - Separate confirmation immediately before the first real `terraform destroy`.
   - Separate approval before starting **Phase 6**.
