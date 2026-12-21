variable "aws_region" {
  description = "AWS region for EC2, Security Group, Lambda, and DynamoDB resources."
  type        = string
  default     = "us-east-1"
}

variable "deployment_id" {
  description = "Deployment UUID from the FastAPI backend (used for tagging and naming)."
  type        = string

  validation {
    condition     = can(regex("^[0-9a-fA-F-]+$", var.deployment_id))
    error_message = "deployment_id must contain only hex characters and hyphens."
  }
}

variable "app_name" {
  description = "Logical application name used in resource tags."
  type        = string
  default     = "sample-app"
}

variable "instance_type" {
  description = "EC2 instance type (free-tier-eligible default)."
  type        = string
  default     = "t3.micro"
}

variable "ssh_admin_cidr" {
  description = "Management IPv4 CIDR allowed to SSH (port 22). Never 0.0.0.0/0."
  type        = string

  validation {
    condition     = can(cidrhost(var.ssh_admin_cidr, 0)) && var.ssh_admin_cidr != "0.0.0.0/0"
    error_message = "ssh_admin_cidr must be a valid IPv4 CIDR and must never be 0.0.0.0/0."
  }
}

variable "ssh_public_key" {
  description = "SSH public key material for EC2 key pair (never paste a private key)."
  type        = string
}

variable "application_exposure" {
  description = "Whether the app port is exposed publicly ('public') or restricted to ssh_admin_cidr ('internal')."
  type        = string
  default     = "internal"

  validation {
    condition     = contains(["internal", "public"], var.application_exposure)
    error_message = "application_exposure must be either 'internal' or 'public'."
  }
}

variable "app_port" {
  description = "TCP port exposed by the sample-app container."
  type        = number
  default     = 8080
}

variable "lambda_function_name" {
  description = "Name of the small deployment-notifier AWS Lambda function."
  type        = string
  default     = "cda-deployment-notifier"
}

variable "notifications_table_name" {
  description = "Name of the DynamoDB table storing deployment notification records."
  type        = string
  default     = "cda-deployment-notifications"
}
