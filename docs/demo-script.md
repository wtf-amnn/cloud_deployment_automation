# College Presentation Demo Script

Duration: ~8–10 minutes. Covers architecture, both targets (private VirtualBox VM and AWS public cloud), firewall management, safety gates, and honest status reporting.

## Before Presenting

1. Start Docker Desktop and Jenkins: `docker-compose up -d jenkins` (`http://127.0.0.1:8081`).
2. Start the backend in a **fresh terminal** (so it inherits Windows User env var `JENKINS_API_TOKEN`):
   ```powershell
   .\backend\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
   ```
3. Start the frontend in a second terminal:
   ```powershell
   npm --prefix frontend run dev
   ```
4. If demonstrating the live private VM, ensure Oracle VirtualBox VM **`Ubuntu-Dev`** is running.
5. Open `http://127.0.0.1:5173`.

## Part 1 — Overview & Local-Only Security Model (1 min)

- Point out the sidebar footer **`HealthWidget`**: live `GET /api/v1/health` showing `healthy` and `v0.1.0`.
- Explain why there is **no login screen**: local-only loopback tool (`127.0.0.1`), protected instead by explicit confirmation gates, Jenkins approval pauses, strict CORS, and an append-only SQLite audit log.
- Show **Provider & CI/CD Readiness** badges (`Private: VirtualBox (Ubuntu-Dev)`, `Jenkins: configured`, `AWS: configured (us-east-1)` — honestly labeled!).
- Show **Live Target Connection Status**: click **Register Private Target** / **Register AWS Target** if not yet present, then click **Test Connection** to run live `POST /api/v1/connections/{id}/test`.
- Highlight deployment counts: Total, Private, AWS, Succeeded, Failed, Connections.

## Part 2 — Private Target Demo: VirtualBox `Ubuntu-Dev` (3–4 min)

1. Go to **New Deployment**:
   - Select **Private Hypervisor VM** (notice no AWS cost warning and VM CPU/Memory fields appear).
   - Enter app name `sample-app`, repo URL `https://github.com/wtf-amnn/cloud_deployment_automation.git` (or your test repo), ref `main`, exposure `internal`, port `8080`.
   - Click **Validate Plan (Dry Run)** to show server-side validation and estimated steps.
   - Click **Review Deployment**, verify the summary, then click **Confirm & Create Deployment**.
2. On **Deployment Detail**:
   - Show **Pipeline Stages** strip, **Metadata**, **Audit Events**, and **Trigger Jenkins Build**.
   - Click **Trigger Jenkins Build** (requires `JENKINS_API_TOKEN` loaded in backend terminal).
   - Open the linked Jenkins build at `http://127.0.0.1:8081` to show parameterized build stages and the manual **Approval Gate**.
   - Click **Run Health Check** to probe `http://127.0.0.1:8080/health` live from FastAPI.
3. Open **Firewall Manager** for this deployment:
   - Point out **Desired Rules** vs **Live Provider Rules** (click **Refresh Live Rules** to query real `ufw status numbered` over SSH).
   - Click **Preview Plan** for a restricted test rule (e.g., `18080/tcp` from `10.0.2.2/32`), then **Apply to Provider** and **Verify Against Provider**.
   - Show the safety gate: try previewing `22/tcp` from `0.0.0.0/0` — **Apply to Provider** stays disabled until the extra confirmation checkbox is checked.
   - Delete the temporary rule so `Ubuntu-Dev` stays clean.

## Part 3 — Public Target Demo: AWS EC2 + Security Group + Lambda (3 min)

> **Honesty note for presentation:** If the AWS Organizations SCP (`p-1df3r26k`) is still blocking `ec2:Describe*` / `dynamodb:DescribeTable` on the IAM account, narrate this explicitly rather than faking a green status. Show the validated Terraform (`infrastructure/terraform/aws/`), least-privilege IAM policy (`iam-policy.example.json`), Lambda handler (`infrastructure/lambda/deployment_notifier/handler.py`), and mocked unit test results.

1. Go to **New Deployment**:
   - Select **AWS EC2 Instance**. Point out target-specific fields (**AWS Region**, **EC2 Instance Type**) and the prominent **AWS Cost Warning**.
   - Click **Review Deployment** to show the confirmation step before creating the SQLite record.
2. Open **Firewall Manager** for the AWS deployment:
   - Show that **`deny`** is disabled/rejected because AWS Security Groups are stateful, allow-only (explicit deny requires a Network ACL).
   - Preview a Security Group rule change and demonstrate the broad-CIDR confirmation gate.
3. When AWS SCP is lifted and explicitly approved:
   - Trigger Jenkins → inspect Terraform plan (`t3.micro` EC2, SG, Lambda, DynamoDB) → approve the Jenkins **Approval Gate** → verify EC2 `/health` and **Lambda Invocations** table on **Overview** / **Deployment Detail** → perform one live SG rule change & verify → run **Destroy** with checkbox confirmation and Jenkins approval.

## Part 4 — History & Cleanup (1 min)

- Open **History** and filter by **Status** and **Target**, clicking back into **Deployment Detail**.
- Show `docs/security.md` and `progress.md` confirming the secrets scan, automated test counts, and clean teardown status (zero billable AWS resources left running).
