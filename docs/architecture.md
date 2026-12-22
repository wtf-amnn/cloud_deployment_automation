# Architecture — Cloud Deployment Automation Platform

This platform is a **local-only educational prototype** that lets a single operator submit a Git repository, pick either a **private VirtualBox Linux VM (`Ubuntu-Dev`)** or an **AWS EC2 instance**, trigger a fixed parameterized **Jenkins** pipeline, manage real host/cloud firewall rules using `plan → apply → verify`, invoke an **AWS Lambda** deployment notifier, and view live status and audit logs.

## Component Diagram

```text
+-------------------------------------------------------------------+
|  React + Vite + TypeScript Dashboard (127.0.0.1:5173, NO LOGIN)   |
|  Overview | New Deployment | Deployment Detail | Firewall | Hist. |
+-------------------------------+-----------------------------------+
                                | HTTP JSON (CORS locked to 127.0.0.1:5173)
                                v
+-------------------------------------------------------------------+
|  FastAPI Backend (127.0.0.1:8000, /api/v1, NO AUTH MIDDLEWARE)    |
|  - Pydantic v2 validation & secret-key rejection                  |
|  - SQLAlchemy 2.0 + Alembic -> SQLite (backend/cloud_deploy.db)   |
|  - Deployment state machine & append-only DeploymentEvent audit   |
|  - Safe HTTP /health probe (blocks metadata IP 169.254.169.254)   |
|  - Provider adapters:                                             |
|      * PrivateHypervisorProvider -> VirtualBoxSshTransport (SSH)  |
|      * AwsProvider -> Boto3AwsTransport (EC2 SG + Lambda)         |
+---------------+-------------------------------+-------------------+
                |                               |
                | buildWithParameters           | direct SSH (UFW) / boto3 (SG, Lambda, STS)
                v                               v
+-------------------------------+    +-------------------------------------+
|  Jenkins LTS in Docker        |    |  Managed Infrastructure Targets     |
|  (127.0.0.1:8081)             |    |                                     |
|  Fixed jenkins/Jenkinsfile    |--->|  Private: VirtualBox Ubuntu-Dev VM  |
|  - Terraform 1.10.5           |    |    (127.0.0.1:2222 SSH, :8080 app)  |
|  - Ansible + community.general|    |    Docker + UFW deny-by-default     |
|  - AWS CLI 2.44.5             |    |                                     |
|  - Credentials Binding only   |    |  Public: AWS (us-east-1 default)    |
|  - No Docker socket mounted   |    |    EC2 t3.micro + allow-only SG     |
+---------------+---------------+    |    Lambda (cda-deployment-notifier) |
                |                    |    DynamoDB notifications table     |
                | POST .../callback  +-------------------------------------+
                v
     FastAPI updates status, Jenkins build link, resource ID/endpoint, logs
```

## Key Design Decisions

1. **No authentication (intentional, local-only):** Both frontend (`127.0.0.1:5173`) and backend (`127.0.0.1:8000`) bind strictly to loopback. Safety for billable or destructive actions relies on explicit confirmation gates rather than user accounts or JWTs.
2. **Browser never talks directly to Jenkins, AWS, or the VM:** Every request goes through FastAPI so validation, audit logging, and confirmation checks happen server-side.
3. **Fixed, reviewed pipeline:** Jenkins runs `jenkins/Jenkinsfile` from Git with typed parameters (`DEPLOYMENT_ID`, `DEPLOYMENT_TARGET`, `APPLICATION_EXPOSURE`, `SSH_ADMIN_CIDR`, `APPROVAL_REQUIRED`, `DESTROY_MODE`, etc.) — never arbitrary shell, Terraform, or Ansible submitted from the browser.
4. **Honest private provider labeling:** Per `agent.md` §3, Proxmox VE / libvirt/KVM are preferred, but this Windows host uses an existing Oracle VirtualBox VM (`Ubuntu-Dev`). The API and UI explicitly report the provider kind as `virtualbox`.
5. **Real firewall lifecycle (`plan → apply → verify`):**
   - Private (`Ubuntu-Dev`): UFW host firewall (deny incoming by default, allow outgoing, SSH restricted to NAT gateway / admin CIDR).
   - AWS: EC2 Security Groups (stateful, allow-only — explicit `deny` rules are rejected with a plain explanation that deny requires a Network ACL). UFW also runs inside the EC2 guest for defense-in-depth.

## End-to-End Request Flow

1. User completes **New Deployment** (target-specific fields, optional dry-run `POST /api/v1/deployments/plan`, explicit **Review** step, then `POST /api/v1/deployments`).
2. User clicks **Trigger Jenkins Build** on **Deployment Detail** (`POST /api/v1/deployments/{id}/trigger`).
   - FastAPI verifies the target provider and Jenkins config, rejects `SSH_ADMIN_CIDR=0.0.0.0/0`, and sends `buildWithParameters` to Jenkins.
   - Any Jenkins HTTP or connection error is wrapped as `JenkinsTriggerError` and returned as HTTP `502` (with CORS headers preserved) rather than an unhandled `500`.
3. Jenkins executes:
   - `Validate Parameters` → `Checkout Source` → `Test Sample App` → `Build Docker Image` (when Docker CLI is present) → `Terraform Validate & Plan` → **`Approval Gate`** (`input` pause) → `Terraform Apply / Destroy` → `Ansible Configure & Firewall` → `Health Check` → `Invoke AWS Lambda Notifier` (AWS only).
4. Each stage posts status updates back to `POST /api/v1/deployments/{id}/callback`, updating the state machine (`pending → planning → awaiting_approval → provisioning → configuring → health_checking → succeeded | failed`) and appending audit events.
5. On **Deployment Detail**, the operator inspects stage pills, live Jenkins build link, safe console log excerpt, resource ID/endpoint, live `/health` probe (`POST /api/v1/deployments/{id}/health-check`), firewall rules, and Lambda invocation records.
6. On **Firewall Manager**, the operator previews a plan (`POST .../firewall-rules/plan`), checks extra confirmation for broad/sensitive rules, applies (`POST .../apply`), and verifies live state (`GET .../live`, `POST .../verify`).
7. On **Overview**, the operator checks totals (total/private/aws/succeeded/failed/connections), runs live `POST /api/v1/connections/{id}/test` checks, triggers manual test Lambda invocations (`POST /api/v1/lambda/invoke`), and reviews recent activity.
