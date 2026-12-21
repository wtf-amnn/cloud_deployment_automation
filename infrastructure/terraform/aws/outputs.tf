output "instance_id" {
  description = "Provisioned EC2 instance ID."
  value       = aws_instance.app_vm.id
}

output "public_ip" {
  description = "Public IPv4 address of the EC2 instance."
  value       = aws_instance.app_vm.public_ip
}

output "private_ip" {
  description = "Private IPv4 address of the EC2 instance."
  value       = aws_instance.app_vm.private_ip
}

output "security_group_id" {
  description = "ID of the allow-only EC2 Security Group."
  value       = aws_security_group.app_vm.id
}

output "lambda_function_name" {
  description = "Name of the deployment-notifier Lambda function."
  value       = aws_lambda_function.deployment_notifier.function_name
}

output "lambda_function_arn" {
  description = "ARN of the deployment-notifier Lambda function."
  value       = aws_lambda_function.deployment_notifier.arn
}

output "notifications_table_name" {
  description = "DynamoDB table storing deployment notification records."
  value       = aws_dynamodb_table.notifications.name
}
