# AGENT.md — Cloud Deployment Automation Platform (Global Instructions)

## 1. Project Overview

A third-year college project: a web dashboard that lets a user submit a Git repository, pick a deployment target (a private hypervisor VM or an AWS EC2 instance), and run a real Jenkins pipeline that builds the app with Docker, provisions infrastructure with Terraform, configures hosts with Ansible, applies firewall rules, invokes an AWS Lambda function, and reports the result.

This is an **educational prototype**, not a production platform. A small, honestly-working implementation beats a large, partially-faked one. Never report a feature as working unless it has actually been run and verified.

**No login/authentication.** This dashboard has no user accounts, sessions, or sign-in of any kind — anyone who can reach it can use it. That is an acceptable trade-off only because the dashboard is never exposed to the public internet (see §3). Removing auth does **not** remove the confirmation gates below: every billable or destructive action still requires an explicit, freshly-given confirmation from the project owner in the moment, regardless of who is clicking the button.

## 2. Starting Condition

The project root `cloud_deployment_automation/` starts empty. Build everything from scratch inside it, strictly phase by phase, following `phase_1.md` → `phase_6.md` in order. Do not look for or assume any existing frontend, backend, database, Jenkins server, cloud account, or infrastructure.

## 3. Non-Negotiable Constraints

- No GitHub Actions. CI/CD is Jenkins only.
- No direct hosting platforms (Firebase Hosting, Vercel, Netlify, Render, Railway, or similar).
- **No authentication of any kind.** No login page, no JWT, no API keys gating the dashboard's own endpoints. Precisely because of this, the frontend and backend dev servers bind only to `localhost`/`127.0.0.1` and are never deployed to, or reachable from, the public internet, a shared network, or a cloud VM. The dashboard is a local tool the project owner runs on their own machine.
- Private target first: exactly **one** real hypervisor adapter — Proxmox VE preferred, libvirt/KVM only if Proxmox is unavailable. Never fake a successful private deployment; if no real environment exists, implement the provider interface and clearly document the gap (see `phase_4.md`).
- Public target second: an AWS EC2 instance, provisioned with Terraform. One small, real AWS Lambda function, invoked by the pipeline after deployment.
- No hybrid/multi-cloud, no Kubernetes, no autoscaling/load balancing, no custom container registry, no cost-optimization engine, no general-purpose workflow builder.
- Never commit secrets: `.env`, private keys, `.pem` files, Terraform state/plan files. All are git-ignored starting Phase 1.
- Never create a billable cloud resource, and never run a destructive action (destroy/delete), without first showing exactly what will happen and getting the project owner's explicit, freshly-given confirmation — every single time, not just the first time. This confirmation step is how the project stays safe *without* login-based access control, so it is never skipped or weakened.
- Never expose SSH, the database, Jenkins, the hypervisor, or the Docker socket/API to the public internet by default.
- Firewall management is mandatory and real, not cosmetic, on both targets: host-level firewall (UFW/firewalld) for the private target, and AWS Security Groups for the public target — both following the same plan → apply → verify pattern, and both deny-by-default.
- AWS Security Groups are allow-only (stateful, no explicit deny rules) — never claim a "deny rule" was added to a Security Group; use a Network ACL only if an explicit deny is genuinely required, and say so plainly if that distinction matters for a requested rule.
- Label every mock honestly as a mock, in test output and in conversation. Only a test run against real private/AWS infrastructure may be called a "real" integration test.

## 4. Architecture

```
React Dashboard (no login)
      |
      v
FastAPI Backend  ----  SQLite (deployment records, events, firewall rules, invocations)
      |
      v
Jenkins Parameterized Pipeline
      |
      +-- Terraform ---- Proxmox/KVM VM  /  AWS EC2 instance
      +-- Ansible ------ Linux host configuration + host firewall
      +-- Docker ------- sample application container
      +-- AWS Lambda --- deployment-notifier function
      |
      v
Health check -> result reported back to FastAPI -> dashboard updates
```

The frontend only ever calls the FastAPI backend. The backend validates requests and triggers Jenkins; Jenkins is the only component that touches Terraform, Ansible, Docker, and the hypervisor/AWS APIs directly, using a fixed, reviewed pipeline — never arbitrary shell, Terraform, or Ansible content from the browser.

## 5. Technology Stack

| Layer | Technology | Notes |
|---|---|---|
| Frontend | React + Vite + TypeScript | Dashboard only; no direct cloud/Jenkins calls; localhost-only |
| Backend | Python + FastAPI | `/api/v1` prefix, Pydantic schemas, async for anything long-running, no auth middleware |
| Database | SQLite + SQLAlchemy + Alembic | Sufficient for a single-user local prototype; no Postgres unless a real need appears |
| CI/CD | Jenkins, run locally via Docker (see `phase_4.md`) | Declarative pipeline, credentials binding, no inline shell built from user input |
| IaC | Terraform | Separate `private/` and `aws/` modules, state scoped per deployment |
| Host config | Ansible | Linux guest configuration, Docker install, host firewall |
| Containerization | Docker | Sample app + its Dockerfile |
| Private infra | Proxmox VE (preferred) or libvirt/KVM | One adapter only; interface-only + documented if no real environment exists |
| Public cloud | AWS | EC2 instance, Security Group, Lambda, one small notification store (DynamoDB table or S3) |
| Testing | Pytest, a frontend test runner (e.g. Vitest), `terraform fmt`/`validate` | Mocks labeled as mocks; real-infra tests kept separate from unit tests |

Pin and document actual dependency versions as they are installed — never invent version numbers in advance.

## 6. Repository Structure

```
cloud_deployment_automation/
  agent.md  phase_1.md ... phase_6.md  progress.md  setup.md
  README.md  .gitignore  .env.example  docker-compose.yml
  frontend/      React dashboard
  backend/       FastAPI app: api/ core/ models/ schemas/ services/ providers/{base.py, private/, aws/}
  jenkins/       Jenkinsfile, README
  infrastructure/terraform/{private,aws}/
  infrastructure/ansible/playbooks/
  sample-app/    the app actually built and deployed
  docs/          architecture, setup-local, setup-private-hypervisor, setup-aws, security, demo-script
```

Keep it proportionate — no empty abstraction layers, and no file that doesn't serve something actually implemented in the current phase.

## 7. Global Development & Security Rules

- Validate everything server-side; the frontend only shows fields relevant to the selected target and never calls AWS, Jenkins, Terraform, or the hypervisor directly.
- Long-running work (provisioning) always runs through Jenkins asynchronously — an API request never blocks on it.
- Use a least-privilege Proxmox API token (scoped to one resource pool) and least-privilege AWS IAM (scoped to the specific resources this project creates, never admin/root credentials).
- Cloud/hypervisor credentials live only in the Jenkins credential store (or the owner's local shell for one-off CLI checks) — never in `.env`, never in the repository, never printed to logs or to `progress.md`/`setup.md`.
- CORS is restricted to the local frontend origin.
- Require a plan/diff before any apply, and verification against the real provider after any apply (Terraform, Security Groups/NSGs, host firewall).
- Require a second, more explicit confirmation before any firewall change that could lock out management access, and before any destroy/delete action.
- Default inbound rules are restrictive: never open SSH/RDP or database ports to `0.0.0.0/0` by default.
- Every deployment, rule change, and destructive action is recorded as a deployment event for audit — this event log is the project's substitute for an auth-based audit trail, so keep it honest and complete.
- No dead buttons and no fake status in the UI — a feature that isn't wired yet is visibly disabled with an explanation, never a convincing fake.
- Because there is no login, never add anything that behaves like one later (no "quick password" field, no hidden token check) without the project owner explicitly asking for that scope change.

## 8. Execution Workflow (read before starting any phase)

1. Work **one phase at a time**, strictly in order (`phase_1.md` → `phase_6.md`).
2. At the start of a phase, re-read that phase's file in full before writing any code.
3. At the end of a phase: run its verification criteria for real, update `progress.md` with what was done, decided, tested, and blocked, and update `setup.md` with any new environment variables, accounts, or pending manual actions. Then **stop**.
4. Present the project owner with (a) a short summary of what was built and verified, and (b) the exact list of manual actions from that phase's "Manual Actions Required" section, with precise step-by-step instructions for each.
5. **Do not start the next phase until the project owner explicitly approves and confirms every manual action for the phase just finished is complete.** A general "looks good" about something else in the conversation is not approval to proceed.
6. If something blocks implementation, could cost money, or could weaken security, stop and ask rather than guessing. For everything else, use the documented defaults in the relevant phase file.

## 9. Phase Index

| # | Phase | File | Depends on |
|---|---|---|---|
| 1 | Foundation & Environment Scaffolding | `phase_1.md` | — |
| 2 | Sample Application & Containerization | `phase_2.md` | 1 |
| 3 | Backend Core — Data Layer & API (no auth) | `phase_3.md` | 1, 2 |
| 4 | CI/CD & Private Hypervisor Deployment + Firewall | `phase_4.md` | 1–3 |
| 5 | AWS Public Cloud Deployment, Lambda & Security Groups | `phase_5.md` | 4 |
| 6 | Frontend Integration, Verification & Demo | `phase_6.md` | 1–5 |

Phase-specific tasks, deliverables, and manual actions live only in each phase's own file — none of that is duplicated here.

## 10. Maintained Files

- `progress.md` — append-only log of work, decisions, test results, and blockers, kept current at the end of every phase.
- `setup.md` — running record of every environment variable, external account, and manual action, with real secret values never written into it.
