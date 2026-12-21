output "vm_name" {
  description = "Planned VM name on the private hypervisor."
  value       = var.vm_name
}

output "deployment_id" {
  description = "Deployment UUID associated with this state."
  value       = var.deployment_id
}

output "tags" {
  description = "Resource tags applied when backed by a real Proxmox provider."
  value       = local.vm_tags
}

output "configured" {
  description = "False until a real Proxmox VE provider block and credentials are configured."
  value       = false
}
