# Phase 4 — CI/CD Pipeline & Private Hypervisor Deployment + Firewall

Depends on: Phases 1–3 complete and approved. This is the first phase that touches real infrastructure (if a private hypervisor is available) — read it fully before starting.

## Goal

Stand up a real local Jenkins instance, write the parameterized pipeline, provision a VM on a private hypervisor with Terraform, configure it and its host firewall with Ansible, deploy the sample app container, and report the result back to the backend. The private target is deployed **before** the public (AWS) target, which is Phase 5. Firewall management for this target is real host-level firewall (UFW/firewalld), not optional or stubbed.

## Scope

In scope: Jenkins (local Docker container), Jenkins credentials, the provider interface, `infrastructure/terraform/private/`, `jenkins/Jenkinsfile`, the Ansible host-config + firewall playbook, real backend-to-Jenkins triggering, real status/log reporting, and a fully live Firewall Manager page for the private target.
Out of scope: AWS/Terraform-for-AWS, the Lambda function, AWS Security Groups — those are Phase 5.

## Step 0 — Before writing provisioning code

Ask the project owner directly: *"Do you have access to a Proxmox VE server, or a libvirt/KVM host, that this project can use for real testing? If so, which one?"* Do not write anything beyond the provider interface until this is answered.

## Implementation Tasks

1. Define the provider interface in `backend/app/providers/base.py`: `provision_vm`, `get_status`, `start`/`stop`, `delete` (delete requires explicit confirmation, same pattern as every destroy action in this project), plus firewall methods `list_rules`, `plan_rule_change`, `apply_rule_change`, `verify_rules`.
2. Add a `docker-compose.yml` service for Jenkins (first real use of Compose in this project), with a persistent volume so configuration survives restarts. Document how to retrieve Jenkins' initial admin password.
3. Install required Jenkins plugins: Pipeline, Git, Credentials Binding.
4. Configure Jenkins credentials (in the Jenkins UI, never in the repo): a Proxmox API token (or libvirt connection details + SSH key), an SSH private key credential for the VM, a Git access token only if the sample-app/backend repo is private.
5. **If a real environment is available:** implement `infrastructure/terraform/private/` for the chosen provider — Proxmox via its REST API with a scoped API token, or libvirt/KVM via the Python libvirt bindings or `virsh` over SSH — provisioning a VM from an agreed template/image, with outputs (VM id, IP address).
6. Write `jenkins/Jenkinsfile` (declarative) with parameters (`DEPLOYMENT_ID`, `DEPLOYMENT_TARGET`, `APPLICATION_EXPOSURE`, `SOURCE_REPOSITORY`, `SOURCE_REF`, `DOCKER_IMAGE`, `APPROVAL_REQUIRED`, plus provider-specific params for the private target) and stages: validate params → checkout → install/build/test the sample app → `docker build` → `terraform fmt`/`validate` → `terraform plan` (state keyed per deployment id) → publish a concise plan summary → a manual `input` approval step before touching real infrastructure → `terraform apply` → Ansible host configuration and firewall setup → HTTP health check → report status/resource info/safe logs back to FastAPI in a `post { always { ... } }` block so failures are reported too.
7. Backend: implement the real `POST /api/v1/deployments` trigger for the private target (calls the Jenkins remote API with validated parameters), real `/destroy` (triggers a destroy pipeline, itself requiring a separate confirmation step before Terraform destroy runs), and real log/event retrieval from the Jenkins build API and from what Jenkins posts back.
8. Ansible playbook: configure the guest (install Docker if absent, pull and run the container with a restart policy), and apply host firewall rules (UFW or firewalld) — deny-by-default, allow only the app port, restrict SSH to `SSH_ADMIN_CIDR`. This is the project's firewall implementation for the private target; there is no NSG/Security Group equivalent here, so the host firewall is the real and only enforcement point.
9. Firewall Manager, for real on the private target: implement provider methods to list current UFW/firewalld rules over SSH (or via an agent), and to plan/apply/delete a rule change, then re-fetch the rules afterward to verify the change actually took effect. Surface plan → applied/failed → verified status per rule in the UI. Require an explicit extra confirmation flag before allowing a sensitive port (22, 3389, common DB ports) to be opened broadly. Record every rule change as a deployment event.
10. **If no real environment is available:** implement the interface and its unit tests against a mocked transport only; the dashboard must show the private target clearly as "not configured" rather than allowing a deployment to be started against it. Write `docs/setup-private-hypervisor.md` explaining exactly what's missing and what it would take to complete this adapter later. The Firewall Manager UI for the private target still gets built against the mock so its shape is proven, but is clearly labeled as untested against real infrastructure.
11. Tests: backend unit tests for correct Jenkins parameter construction (mocked HTTP call), `terraform fmt`/`validate` run as a CI-style check, provider adapter unit tests against mocked transport/API calls (clearly labeled as mocks), firewall plan/apply/verify flow tests.

## Deliverables

- Running local Jenkins with configured credentials.
- Provider interface in `backend/app/providers/base.py`.
- `infrastructure/terraform/private/` module (real implementation, or interface + mocked tests if no environment exists), `jenkins/Jenkinsfile`, Ansible host-config + firewall playbook.
- Backend fully wired to trigger, monitor, and report on real Jenkins builds for the private target.
- A fully live Firewall Manager page for the private target.
- One full, real private-hypervisor VM deployment demonstrated and then torn down (if a real environment exists), or `docs/setup-private-hypervisor.md` documenting the gap (if not).

## Verification Criteria

- Starting a deployment from the dashboard against the private target produces a real Jenkins build that proceeds through every stage above, pausing at the approval gate before `apply`.
- If a real environment exists: after approval, the VM exists on the hypervisor; the sample app answers on its IP; the health check passes; the dashboard shows `succeeded`; adding a firewall rule through the dashboard is confirmed to match reality by re-querying the guest's firewall directly; running `/destroy` removes the VM, confirmed empty on the hypervisor afterward.
- If no real environment exists: the dashboard shows "Private: not configured", the adapter's unit tests pass against mocks, and no deployment against the private target is ever marked `succeeded`.
- No hypervisor credential ever appears in a git-tracked file, a log line, or a chat message.

## Manual Actions Required From Project Owner

**Only if a real private environment is available:**
- Provide the Proxmox host address and a scoped API token (least privilege: VM lifecycle actions on one resource pool only) — or the libvirt connection URI plus SSH key access to the hypervisor host.
- Add that credential to Jenkins' credential store yourself (Manage Jenkins → Credentials) — do not paste it into chat, `.env`, or any file in the repo.
- Confirm the VM template/image to clone from, and which network/bridge new VMs should attach to.
- Provide `SSH_ADMIN_CIDR` — the IP range allowed to SSH into the VM.
- Give an explicit confirmation before the first real VM is provisioned, and again before any test VM is deleted.

**If no real environment is available:**
- A single explicit confirmation that none is available, so the agent documents the blocker instead of asking again later. No credentials needed.

**Do not start Phase 5 until the above is confirmed and the project owner has explicitly approved moving on.**
