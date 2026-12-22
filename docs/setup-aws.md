# AWS Setup Guide (Least Privilege, Cost Warning & Cleanup)

## Plain-Language Summary

Resources defined in [infrastructure/terraform/aws/](../infrastructure/terraform/aws/):
- Uses the account's **default VPC** and subnets (avoids ongoing NAT Gateway fees).
- **1 EC2 instance** (`t3.micro` default, Ubuntu 24.04 LTS, IMDSv2 required, encrypted 16 GB `gp3` root volume).
- **1 Security Group** (stateful, **allow-only** — SSH restricted to `SSH_ADMIN_CIDR`, port `8080` open publicly only when `application_exposure == "public"`).
- **1 AWS Lambda function** (`cda-deployment-notifier`, `python3.12`) with an execution role scoped only to `PutItem` on its single DynamoDB table and its own CloudWatch log group.
- **1 DynamoDB table** (`cda-deployment-notifications`, `PAY_PER_REQUEST`, encrypted at rest).

> **Current Environment Blocker (2026-12-22):** In the project owner's AWS account (`697741969876`, user `cda-deployment-user`), an AWS Organizations Service Control Policy (`arn:aws:organizations::668668057765:policy/o-b3fwek3eiu/service_control_policy/p-1df3r26k`) explicitly denies `ec2:DescribeInstances`, `ec2:DescribeVpcs`, and `dynamodb:DescribeTable` across tested regions. Because of that SCP, **zero billable AWS resources have been created** and live AWS demos/teardown cannot execute until the organization admin relaxes the SCP or a personal unrestricted AWS account is used.

## Cost Warning

- **Creating a deployment record in the dashboard is free** (SQLite only).
- **Running `terraform apply` after approving Jenkins creates potentially billable AWS resources:**
  - `t3.micro` EC2 (Free Tier eligible up to 750 hrs/month for eligible accounts, otherwise hourly on-demand rate)
  - 16 GB `gp3` EBS volume (billed per GB-month even while stopped)
  - Lambda invocations & DynamoDB `PAY_PER_REQUEST` writes (minimal for a college demo)
- Always set **AWS Billing Alerts / Budgets** before applying, and destroy test resources immediately after your demo.

## Least-Privilege IAM Permissions Actually Used

Never use AWS root or `AdministratorAccess`. Review [iam-policy.example.json](../infrastructure/terraform/aws/iam-policy.example.json), replace `<REGION>` and `<ACCOUNT_ID>`, and attach it to a dedicated IAM user:

| Statement Sid | Actions | Scope |
|---|---|---|
| `EC2DescribeReadOnly` | `DescribeVpcs`, `DescribeSubnets`, `DescribeImages`, `DescribeInstances`, `DescribeInstanceAttribute`, `DescribeInstanceCreditSpecifications`, `DescribeVolumes`, `DescribeNetworkInterfaces`, `DescribeKeyPairs`, `DescribeSecurityGroups`, `DescribeSecurityGroupRules`, `DescribeTags` | `*` (AWS Describe APIs require `*`) |
| `EC2ProjectLifecycleScoped` | `RunInstances`, `StartInstances`, `StopInstances`, `TerminateInstances`, `CreateTags` | Region/account `instance/*`, `volume/*`, `network-interface/*`, `subnet/*`, `security-group/*`, `key-pair/*`, `image/*` |
| `SecurityGroupAndKeyPairProjectScoped` | `CreateSecurityGroup`, `DeleteSecurityGroup`, `AuthorizeSecurityGroupIngress`, `RevokeSecurityGroupIngress`, `AuthorizeSecurityGroupEgress`, `RevokeSecurityGroupEgress`, `ModifySecurityGroupRules`, `ImportKeyPair`, `DeleteKeyPair` | Region/account `vpc/*`, `security-group/*`, `key-pair/*` |
| `LambdaNotifierScoped` | `CreateFunction`, `DeleteFunction`, `GetFunction`, `GetFunctionConfiguration`, `GetFunctionCodeSigningConfig`, `ListVersionsByFunction`, `UpdateFunctionCode`, `UpdateFunctionConfiguration`, `InvokeFunction`, `TagResource`, `UntagResource`, `ListTags` | `function:cda-deployment-notifier` only |
| `LambdaExecRoleScoped` | `CreateRole`, `DeleteRole`, `GetRole`, `PassRole` (`iam:PassedToService: lambda.amazonaws.com`), `PutRolePolicy`, `GetRolePolicy`, `DeleteRolePolicy`, `ListRolePolicies`, `ListAttachedRolePolicies`, `ListInstanceProfilesForRole`, `TagRole`, `UntagRole` | `role/cda-deployment-notifier-role` only |
| `DynamoDBNotificationsTableScoped` | `CreateTable`, `DeleteTable`, `DescribeTable`, `DescribeContinuousBackups`, `DescribeTimeToLive`, `ListTagsOfResource`, `TagResource`, `UntagResource`, `PutItem`, `Scan` | `table/cda-deployment-notifications` only |

## Credentials Placement

- Store `aws-access-key-id`, `aws-secret-access-key`, and `aws-ec2-ssh-key` **only** in **Manage Jenkins → Credentials**.
- For local backend `STS` / `Security Group` / `Lambda` calls, use a named AWS CLI profile (`AWS_PROFILE=cda` + `AWS_REGION=us-east-1`).
- Never place AWS secret keys or SSH private keys in `.env`, Git, chat, or logs.

## Cleanup / Teardown Steps

1. **Via Dashboard + Jenkins (preferred):** Open **Deployment Detail**, click **Destroy**, check the confirmation box, click **Confirm Destroy**, and approve the `DESTROY_MODE` `input` gate inside Jenkins. This runs `terraform apply -destroy` against the deployment's per-deployment state file.
2. **Manual verification checklist in AWS Console:**
   - **EC2 → Instances:** confirm no `running`/`stopped` instance tagged for `cloud-deployment-automation`.
   - **EC2 → Volumes:** confirm no leftover `16 GB gp3` EBS volumes.
   - **EC2 → Security Groups / Key Pairs:** confirm project SG and imported key pair are removed.
   - **Lambda → Functions:** confirm `cda-deployment-notifier` is deleted.
   - **DynamoDB → Tables:** confirm `cda-deployment-notifications` is deleted.
   - **Billing → Bills / Cost Explorer:** re-check 24 hours after teardown to confirm no unexpected charges.
