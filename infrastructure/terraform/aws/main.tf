# Simplification for an educational prototype:
# Uses the AWS account's default VPC and subnets instead of creating a custom VPC
# and NAT Gateway (avoids ongoing NAT Gateway charges).

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
}

data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

locals {
  short_id      = substr(var.deployment_id, 0, 8)
  name_prefix   = "cda-${var.app_name}-${local.short_id}"
  app_cidrs     = var.application_exposure == "public" ? ["0.0.0.0/0"] : [var.ssh_admin_cidr]
  lambda_source = "${path.module}/../../lambda/deployment_notifier/handler.py"
}

resource "aws_key_pair" "deployer" {
  key_name   = "${local.name_prefix}-key"
  public_key = var.ssh_public_key
}

# AWS Security Groups are stateful and ALLOW-ONLY (no explicit deny rules).
# Use a Network ACL only if an explicit deny is genuinely required, and keep UFW
# enabled on the guest VM as defense-in-depth (see ansible aws-deploy-and-firewall.yml).
resource "aws_security_group" "app_vm" {
  name        = "${local.name_prefix}-sg"
  description = "CDA allow-only Security Group for ${var.app_name} (${var.deployment_id})"
  vpc_id      = data.aws_vpc.default.id

  ingress {
    description = "Restricted SSH management access"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = [var.ssh_admin_cidr]
  }

  ingress {
    description = "Sample application HTTP port (${var.application_exposure})"
    from_port   = var.app_port
    to_port     = var.app_port
    protocol    = "tcp"
    cidr_blocks = local.app_cidrs
  }

  egress {
    description = "Allow outbound traffic for OS packages and container pulls"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "${local.name_prefix}-sg"
  }
}

resource "aws_instance" "app_vm" {
  ami                         = data.aws_ami.ubuntu.id
  instance_type               = var.instance_type
  subnet_id                   = data.aws_subnets.default.ids[0]
  vpc_security_group_ids      = [aws_security_group.app_vm.id]
  key_name                    = aws_key_pair.deployer.key_name
  associate_public_ip_address = true

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required" # Enforce IMDSv2
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 16
    encrypted   = true
  }

  tags = {
    Name = local.name_prefix
  }
}

# --- Notification Store (DynamoDB) + Lambda Notifier ---

resource "aws_dynamodb_table" "notifications" {
  name         = var.notifications_table_name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "notification_id"

  attribute {
    name = "notification_id"
    type = "S"
  }

  server_side_encryption {
    enabled = true
  }

  tags = {
    Name = var.notifications_table_name
  }
}

data "archive_file" "notifier_zip" {
  type        = "zip"
  source_file = local.lambda_source
  output_path = "${path.module}/.build/deployment_notifier.zip"
}

data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "notifier_exec" {
  name               = "${var.lambda_function_name}-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

data "aws_iam_policy_document" "notifier_least_priv" {
  statement {
    sid       = "WriteSingleNotificationsTable"
    effect    = "Allow"
    actions   = ["dynamodb:PutItem"]
    resources = [aws_dynamodb_table.notifications.arn]
  }

  statement {
    sid    = "WriteOwnCloudWatchLogs"
    effect = "Allow"
    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]
    resources = ["arn:aws:logs:${var.aws_region}:*:log-group:/aws/lambda/${var.lambda_function_name}:*"]
  }
}

resource "aws_iam_role_policy" "notifier_least_priv" {
  name   = "${var.lambda_function_name}-policy"
  role   = aws_iam_role.notifier_exec.id
  policy = data.aws_iam_policy_document.notifier_least_priv.json
}

resource "aws_lambda_function" "deployment_notifier" {
  function_name    = var.lambda_function_name
  role             = aws_iam_role.notifier_exec.arn
  handler          = "handler.lambda_handler"
  runtime          = "python3.12"
  filename         = data.archive_file.notifier_zip.output_path
  source_code_hash = data.archive_file.notifier_zip.output_base64sha256
  timeout          = 10
  memory_size      = 128

  environment {
    variables = {
      NOTIFICATIONS_TABLE = aws_dynamodb_table.notifications.name
    }
  }

  tags = {
    Name = var.lambda_function_name
  }
}
