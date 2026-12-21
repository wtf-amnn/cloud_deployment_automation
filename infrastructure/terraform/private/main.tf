terraform {
  required_version = ">= 1.5.0"

  # Placeholder template for Proxmox VE (requires a real Proxmox server to apply).
  # See docs/setup-private-hypervisor.md for setup requirements.
}

locals {
  vm_tags = [
    "cloud-deployment-automation",
    "deployment-${var.deployment_id}",
    "app-${var.app_name}",
  ]
}
