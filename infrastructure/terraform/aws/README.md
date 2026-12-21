# AWS Terraform Module (`infrastructure/terraform/aws/`)

Provisions the Phase 5 public-cloud prototype stack (no resources are created until you explicitly approve `terraform apply`):

- Uses the account's **default VPC** and subnets (prototype simplification to avoid ongoing NAT Gateway charges).
- `aws_security_group`: allow-only (stateful, no explicit deny rules). SSH (`22/tcp`) is restricted to `var.ssh_admin_cidr` (validation blocks `0.0.0.0/0`). App port (`8080/tcp`) opens publicly only when `application_exposure == "public"`.
- `aws_instance`: free-tier-eligible default (`t3.micro`), Ubuntu 24.04 LTS AMI, IMDSv2 required, encrypted 16 GB `gp3` root volume.
- `aws_key_pair`: accepts public key material only (never store a private key in Terraform or Git).
- `aws_dynamodb_table`: `cda-deployment-notifications` (`PAY_PER_REQUEST`, encrypted at rest).
- `aws_lambda_function`: `cda-deployment-notifier` (`python3.12`) with least-privilege IAM execution role scoped strictly to `dynamodb:PutItem` on that single table and its own CloudWatch log group.

## Least-Privilege IAM Policy Draft

Review [iam-policy.example.json](iam-policy.example.json) before creating your IAM user. Replace `<REGION>` and `<ACCOUNT_ID>` with your own values, and add the resulting access key/secret **only** inside Jenkins Credentials Binding (never in `.env`, Git, or chat).

## Safety Rules

- Always run `terraform fmt -check`, `terraform validate`, and `terraform plan` first.
- Never run `terraform apply` or `terraform destroy` without explicit, freshly-given approval from the project owner.
