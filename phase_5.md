# Phase 5 — AWS Public Cloud Deployment, Lambda & Security Groups

Depends on: Phase 4 complete and approved. This is the first phase that touches real AWS infrastructure and real money — read it fully before starting, and expect to pause mid-phase for the manual actions below before any `terraform apply` runs for real.

## Goal

Extend the pipeline to provision an AWS EC2 instance + Security Group with Terraform, configure it with Ansible, deploy the sample app container, invoke a small AWS Lambda function after deployment, and make the Firewall Manager dashboard page actually list/add/edit/delete Security Group rules for the AWS target, with a plan → apply → verify flow — reusing the same Jenkins pipeline, backend endpoints, state machine, and UI built in Phase 4 for the private target.

## Scope

In scope: `infrastructure/terraform/aws/`, the AWS branch of `jenkins/Jenkinsfile`, the Ansible host-config playbook for the AWS VM, real backend-to-Jenkins triggering for the AWS target, the `deployment-notifier` Lambda function and its Terraform, a Jenkins stage that invokes it, backend endpoints that record and expose invocations, and live Security Group rule management.
Out of scope: anything already done for the private target in Phase 4.

## Implementation Tasks

1. Write the `infrastructure/terraform/aws/` module: a dedicated VPC/subnet (or use the account default VPC if that's a reasonable simplification for a prototype — document the choice), a Security Group (SSH restricted to `SSH_ADMIN_CIDR`, app port open only if exposure is "public"), an EC2 instance (configurable region/instance type/AMI, free-tier-eligible type as the default, e.g. `t3.micro` or `t2.micro`), an SSH key pair resource, resource tags (app name + deployment id), and outputs (instance id, public/private IP).
2. Extend `jenkins/Jenkinsfile` with the AWS branch: parameters adapted to AWS naming (`AWS_REGION`, `AWS_INSTANCE_TYPE` alongside the shared `DEPLOYMENT_ID`, `DEPLOYMENT_TARGET`, `APPLICATION_EXPOSURE`, `SOURCE_REPOSITORY`, `SOURCE_REF`, `DOCKER_IMAGE`, `APPROVAL_REQUIRED` from Phase 4), reusing the same stage shape: validate → checkout → build/test → `docker build` → `terraform fmt`/`validate` → `terraform plan` → approval gate → `terraform apply` → Ansible host configuration → HTTP health check → invoke the Lambda with the deployment result (via its invoke URL/ARN or the AWS CLI) → report status/resource info/safe logs back to FastAPI, including on failure.
3. Configure Jenkins credentials (in the Jenkins UI, never in the repo): an AWS access key/secret for a least-privilege IAM user or role scoped to this project's resources (EC2, the one Security Group, the one Lambda function, its one DynamoDB table or S3 bucket) — never account-root or admin-level credentials.
4. Write a small `deployment-notifier` AWS Lambda function (Python or Node): accepts `{deployment_id, status, message}`, validates the input, writes a record to one small, purpose-built store (a DynamoDB table or an S3 object), and returns a structured JSON acknowledgement. Keep it small; this demonstrates serverless compute, not an event-processing system.
5. Extend Terraform: add the Lambda function, its execution role (least-privilege, scoped only to that one table/bucket), and the DynamoDB table or S3 bucket it writes to.
6. Backend: implement the real `POST /api/v1/deployments` trigger for the AWS target, real `/destroy` for AWS (triggers a destroy pipeline, itself requiring a separate confirmation step), real log/event retrieval from Jenkins, `POST /api/v1/lambda/invoke` for a manual "test invocation" control on the Overview page, and `GET /api/v1/lambda/invocations` recording every invocation (manual or pipeline-triggered).
7. Ansible playbook for the AWS VM: install Docker if absent, pull and run the container with a restart policy, and apply a baseline UFW config (deny-by-default, allow the app port, SSH only from the admin CIDR) as defense-in-depth alongside the Security Group — note in code comments that an AWS Security Group is allow-only (no explicit deny rules), which is exactly why the host firewall layer is still worth keeping as a second line of defense.
8. Firewall Manager, for real on the AWS target: implement provider methods (via the AWS SDK) to list current Security Group rules, and to plan/apply/delete a rule change, then re-fetch the Security Group afterward to verify the change actually took effect. Surface plan → applied/failed → verified status per rule in the UI, matching the pattern built for the private target in Phase 4. Require the same explicit extra confirmation flag before opening a sensitive port (22, 3389, common DB ports) to `0.0.0.0/0`. Record every rule change as a deployment event.
9. Tests: backend unit tests for correct Jenkins parameter construction for the AWS branch (mocked HTTP call), `terraform fmt`/`validate`, AWS provider adapter unit tests against mocked `boto3` calls, Lambda input-validation unit tests (mocked invocation), Security Group plan/apply/verify flow tests against mocked AWS calls — all clearly labeled as mocks.

## Deliverables

- `infrastructure/terraform/aws/` module, the AWS branch of `jenkins/Jenkinsfile`, Ansible playbook for the AWS VM.
- Deployed Lambda function + its Terraform.
- Backend fully wired to trigger, monitor, and report on real Jenkins builds for the AWS target.
- Live `/lambda/invoke` and `/lambda/invocations` endpoints.
- A fully live Firewall Manager page for the AWS target.
- One full, real AWS EC2 deployment demonstrated end to end (including the Lambda invocation and one live Security Group rule change) and then torn down.

## Verification Criteria

- Starting a deployment from the dashboard against the AWS target produces a real Jenkins build that proceeds through every stage above, pausing at the approval gate before `apply`.
- After approval, the instance exists in the AWS Console with the expected tags; the sample app answers on its reported public IP; the health check passes; the dashboard shows `succeeded` with the real IP and Jenkins build link.
- The Overview page's manual "test invocation" control successfully invokes the Lambda and shows the result, with a recorded invocation visible via `GET /api/v1/lambda/invocations`.
- Adding a Security Group rule through the dashboard is confirmed to match reality via the AWS Console or CLI.
- Attempting to open SSH to `0.0.0.0/0` without the extra confirmation flag is blocked by default.
- Running `/destroy` removes the EC2 instance, its Security Group, and associated networking; confirmed empty in the AWS Console afterward.
- No AWS credential ever appears in a git-tracked file, a log line, or a chat message.

## Manual Actions Required From Project Owner

- Create or use an existing AWS account, and set up billing alerts before doing anything billable.
- Create an IAM user (or role) scoped to least privilege for this project's resources only (EC2, one Security Group, one Lambda, one DynamoDB table/S3 bucket) — the agent will draft the exact IAM policy JSON for your review before you create it, and will never ask you to use root/admin credentials.
- Add that IAM user's access key/secret to Jenkins' credential store yourself (Manage Jenkins → Credentials) — do not paste them into chat, `.env`, or any file in the repo.
- Generate (or let Terraform generate) an SSH key pair for EC2 access; keep the private key outside the repo.
- Decide the AWS region and instance type (suggested default: a free-tier-eligible type such as `t2.micro`/`t3.micro`) and confirm you understand usage may incur charges beyond the free tier.
- Provide `SSH_ADMIN_CIDR` — the IP range (commonly your current public IP `/32`) allowed to SSH into the instance.
- Give an explicit, separate confirmation immediately before the first real `terraform apply` ("I approve creating a billable AWS EC2 instance in `<region>`") and again before the first real `terraform destroy`.
- Confirm creation of the one small Lambda + DynamoDB/S3 resource set, and give an explicit confirmation before destroying it at the end of testing.

**Do not start Phase 6 until the above is confirmed and the project owner has explicitly approved moving on.**
