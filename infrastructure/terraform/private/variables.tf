variable "deployment_id" {
  type        = string
  description = "UUID of the deployment record in FastAPI."
}

variable "app_name" {
  type        = string
  description = "Logical name of the deployed application."
}

variable "vm_name" {
  type        = string
  description = "Target VM name on the private hypervisor."
}

variable "proxmox_node" {
  type        = string
  description = "Proxmox VE node name hosting the VM."
  default     = "pve"
}

variable "vm_template_id" {
  type        = number
  description = "Numeric template VMID to clone from on Proxmox VE."
  default     = 9000
}

variable "cpu_cores" {
  type        = number
  description = "Number of vCPU cores."
  default     = 2
}

variable "memory_mb" {
  type        = number
  description = "RAM allocated to the VM in megabytes."
  default     = 2048
}

variable "network_bridge" {
  type        = string
  description = "Hypervisor bridge interface attached to the VM."
  default     = "vmbr0"
}

variable "ssh_admin_cidr" {
  type        = string
  description = "Restricted /32 CIDR allowed for SSH management (never 0.0.0.0/0)."

  validation {
    condition     = var.ssh_admin_cidr != "0.0.0.0/0"
    error_message = "ssh_admin_cidr must never be 0.0.0.0/0."
  }
}
