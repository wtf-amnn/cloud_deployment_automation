# Security Model — Cloud Deployment Automation Platform

## Intentional No-Login Design (Localhost Only)

By explicit project specification (`agent.md` §3), this educational prototype has **no user accounts, no login page, no passwords, no JWTs, and no session cookies**. Every `/api/v1/*` endpoint is intentionally callable without credentials.

**Why that trade-off is acceptable here — and when it is NOT:**
- Both the React dashboard (`127.0.0.1:5173`) and FastAPI backend (`127.0.0.1:8000`) bind strictly to the **loopback interface (`127.0.0.1`)**.
- Jenkins (`127.0.0.1:8081`), VirtualBox SSH NAT forwarding (`127.0.0.1:2222`), and the forwarded sample-app port (`127.0.0.1:8080`) also bind strictly to `127.0.0.1`.
- **Do NOT deploy this dashboard to a public server, cloud VM, tunnel, or shared LAN** without first adding proper authentication, TLS, and RBAC.

## Defense-in-Depth Controls Still Enforced

Removing login does **not** remove safety gates:

1. **Explicit confirmation gates:**
   - Creating a deployment uses a **Review** step with an explicit **AWS Cost Warning** when AWS is selected.
   - Triggering `terraform apply` or `terraform apply -destroy` in Jenkins pauses at a manual `input` **Approval Gate**.
   - `POST /api/v1/deployments/{id}/destroy` requires `{"confirmed": true}` in the JSON body (HTTP `400` otherwise) and a checkbox confirmation in the UI.
   - Sensitive or broad firewall rule changes (e.g., `0.0.0.0/0` on port `22`) require `extra_confirmed: true` in the backend and an explicit confirmation checkbox in the UI.
2. **Audit event trail:** Every deployment creation, status transition, trigger, trigger failure, firewall rule change, health check context, and destroy request is recorded in `deployment_events` in SQLite.
3. **Strict CORS:** FastAPI allows only `CORS_ORIGIN` (`http://127.0.0.1:5173`).
4. **Input & SSRF protections:**
   - Pydantic v2 validates enums, repository URL schemes, CIDRs (`ipaddress.ip_network`), port ranges, ICMP port prohibition, and rejects secret-like config keys.
   - `SSH_ADMIN_CIDR` rejects `0.0.0.0/0` and `::/0` in both FastAPI and `jenkins/Jenkinsfile`.
   - `POST /api/v1/deployments/{id}/health-check` restricts schemes to `http`/`https` and blocks the cloud metadata IP `169.254.169.254`.
   - `build_ufw_command()` validates parameters strictly to prevent shell injection over SSH.
   - Jenkins runs a fixed, reviewed `jenkins/Jenkinsfile` from Git — never arbitrary shell/Terraform/Ansible from the browser.
5. **Secrets hygiene:**
   - `.env`, `*.pem`, `*.key`, `*.tfstate*`, `*.tfplan`, and `*.db` are git-ignored.
   - `JENKINS_API_TOKEN` lives in an OS/shell environment variable (never `.env`).
   - AWS credentials (`aws-access-key-id`, `aws-secret-access-key`, `aws-ec2-ssh-key`) live in Jenkins Credentials Binding (or local `~/.aws/credentials` profile `cda`).
   - No Docker socket is mounted inside the Jenkins container.
6. **Provider-accurate firewall rules:**
   - Private target (`Ubuntu-Dev`): UFW deny-by-default incoming, allow outgoing.
   - AWS target: Security Groups are stateful and **allow-only**. Explicit `deny` rules are rejected by the backend with a plain explanation that deny rules require a Network ACL.
   - EC2 root EBS volumes are encrypted and IMDSv2 is enforced (`http_tokens = "required"`).
7. **Non-root container:** `sample-app` runs as non-root `appuser` (UID `10001`).
8. **Safe log viewing:** Deployment Detail displays a bounded excerpt (last 8,000 characters) of Jenkins logs and falls back gracefully if Jenkins is unreachable.
