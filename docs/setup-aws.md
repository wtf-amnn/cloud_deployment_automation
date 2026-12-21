# AWS Setup Guide (Phase 5 — Least Privilege & Cost Safety)

## Plain-Language Summary

Phase 5 adds the **AWS public cloud target** (all code, Terraform, Ansible, Lambda, and mocked unit tests are ready locally; **zero billable AWS resources have been created**).

Resources defined in [infrastructure/terraform/aws/](../infrastructure/terraform/aws/):
- Uses the account's **default VPC** and subnets (avoids ongoing NAT Gateway fees).
- **1 EC2 instance** (`t3.micro` default, Ubuntu 24.04 LTS, IMDSv2 required, encrypted 16 GB `gp3` root volume).
- **1 Security Group** (allow-only, stateful — SSH restricted to `SSH_ADMIN_CIDR`, port `8080` open publicly only when `application_exposure == "public"`).
- **1 small AWS Lambda function** (`cda-deployment-notifier`, `python3.12`) with an execution role scoped only to `PutItem` on its single DynamoDB table and its own CloudWatch log group.
- **1 DynamoDB table** (`cda-deployment-notifications`, `PAY_PER_REQUEST`, encrypted at rest).

## Important Rules

- **Never use AWS account root or AdministratorAccess keys.**
- Review [iam-policy.example.json](../infrastructure/terraform/aws/iam-policy.example.json) first, replace `<REGION>` and `<ACCOUNT_ID>`, and attach it to a dedicated least-privilege IAM user.
- **Never paste AWS access keys into chat, `.env`, or any git-tracked file.** Put them only inside **Manage Jenkins → Credentials** (IDs: `aws-access-key-id`, `aws-secret-access-key`) or in your local shell session for one-off CLI checks.
- **Set up AWS Billing Alerts** before creating any resource.
- **AWS Security Groups are allow-only** (no explicit deny rules). Keep UFW enabled inside the EC2 guest via [aws-deploy-and-firewall.yml](../infrastructure/ansible/playbooks/aws-deploy-and-firewall.yml) for defense-in-depth.

## Local Non-Secret Environment Variables

Only set `AWS_PROFILE` (or ephemeral shell env vars) when you are ready for live AWS calls — `AWS_REGION` alone intentionally keeps the backend reporting **`AWS: not configured`**.
