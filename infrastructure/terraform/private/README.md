# Private Hypervisor Terraform Module (Template Only)

**Status:** Not configured for live provisioning (no Proxmox VE or libvirt/KVM host is available in this environment).

These files pass `terraform fmt -check` and `terraform validate` cleanly without pulling external provider plugins or touching any hypervisor. Once a real Proxmox VE server is available, follow [docs/setup-private-hypervisor.md](../../../docs/setup-private-hypervisor.md) to add the scoped Proxmox provider block and VM resource, then store the API token exclusively in Jenkins Credentials Binding.
