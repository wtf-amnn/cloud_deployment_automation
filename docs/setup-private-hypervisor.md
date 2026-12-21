# Private Hypervisor Setup (`Ubuntu-Dev` VirtualBox Target & Proxmox/libvirt Note)

## Plain-Language Summary

This project supports two deployment targets:
1. **Private target** — a local Linux VM managed over SSH (Docker + UFW host firewall).
2. **Public target** — an **AWS EC2** instance provisioned in Phase 5.

### Important Accuracy Note (per `agent.md` §3)

`agent.md` prefers **Proxmox VE** or **libvirt/KVM** for the private hypervisor adapter. On this Windows machine, neither Proxmox VE nor libvirt/KVM is installed. However, an existing **Oracle VirtualBox** VM (`Ubuntu-Dev`, Ubuntu 25.04 64-bit, 2 vCPU, 4 GB RAM) is available locally.

Rather than faking a private deployment, the project uses **`Ubuntu-Dev` (VirtualBox)** as a **real, honestly labeled** private deployment target:
- All API status responses and docs clearly identify the provider kind as **`virtualbox`** (not Proxmox VE or libvirt/KVM).
- NAT port forwarding is **localhost-only** (`127.0.0.1` — never exposed to the LAN or internet):
  - `127.0.0.1:2222` → guest `22` (SSH, key-based authentication only)
  - `127.0.0.1:8080` → guest `8080` (`sample-app` HTTP)
- Docker deployment, HTTP `/health` verification, and UFW host-firewall `plan -> apply -> verify` run **for real** over SSH.
- Safety rail: `delete()` removes **only** the managed `sample-app` Docker container inside `Ubuntu-Dev` — it **never** deletes the `Ubuntu-Dev` VirtualBox VM itself.

## One-Time Setup Inside `Ubuntu-Dev`

Open the VirtualBox console window for `Ubuntu-Dev` and run these commands locally (do **not** paste any password into chat or commit any key file):

1. **Authorize the local SSH public key** (from `C:\Users\<you>\.ssh\cda_ubuntu_dev_ed25519.pub`):
   ```bash
   mkdir -p ~/.ssh && chmod 700 ~/.ssh
   echo "<contents-of-cda_ubuntu_dev_ed25519.pub>" >> ~/.ssh/authorized_keys
   chmod 600 ~/.ssh/authorized_keys
   ```
2. **Confirm OpenSSH, Docker, and UFW are installed**:
   ```bash
   which sshd docker ufw python3
   # If docker or ufw is missing:
   sudo apt update && sudo apt install -y docker.io ufw curl ca-certificates
   sudo systemctl enable --now docker
   sudo usermod -aG docker "$USER"
   ```
3. **Allow non-interactive `sudo -n ufw` only** (optional least-privilege sudoers rule so the backend can query/apply UFW over SSH without storing a password):
   ```bash
   echo "$USER ALL=(root) NOPASSWD: /usr/sbin/ufw" | sudo tee /etc/sudoers.d/cda-ufw
   sudo chmod 440 /etc/sudoers.d/cda-ufw
   sudo visudo -cf /etc/sudoers.d/cda-ufw
   ```
4. **Before enabling UFW**, always allow SSH from the VirtualBox NAT gateway IP (check `$SSH_CONNECTION` inside an active SSH session — usually `10.0.2.2`):
   ```bash
   echo "$SSH_CONNECTION"
   sudo ufw default deny incoming
   sudo ufw default allow outgoing
   sudo ufw allow in from 10.0.2.2/32 to any port 22 proto tcp comment "CDA VirtualBox NAT SSH"
   ```

## Local Backend Environment Variables (Non-Secret)

Set these in your local shell (or git-ignored `.env`) when running the backend against `Ubuntu-Dev`:

```powershell
$env:VBOX_VM_NAME = "Ubuntu-Dev"
$env:VBOX_SSH_HOST = "127.0.0.1"
$env:VBOX_SSH_PORT = "2222"
$env:VBOX_SSH_USER = "<your-ubuntu-username>"
$env:VBOX_SSH_KEY_PATH = "$env:USERPROFILE\.ssh\cda_ubuntu_dev_ed25519"
$env:VBOX_APP_PORT = "8080"
```

When these variables are **not** set, the backend still honestly reports **`Private: not configured`** and refuses to fake a succeeded private deployment.

## VirtualBox NAT Port Forwarding Rules

Applied live with `VBoxManage` (bound strictly to `127.0.0.1`):

```powershell
& "C:\Program Files\Oracle\VirtualBox\VBoxManage.exe" controlvm "Ubuntu-Dev" natpf1 "ssh,tcp,127.0.0.1,2222,,22"
& "C:\Program Files\Oracle\VirtualBox\VBoxManage.exe" controlvm "Ubuntu-Dev" natpf1 "sample-app,tcp,127.0.0.1,8080,,8080"
```

## Upgrading to Proxmox VE or libvirt/KVM Later

To switch from VirtualBox to the preferred server hypervisor stack:
1. Provision a Linux host running **Proxmox VE 8.x** (preferred) or **KVM + libvirt** with a cloud-init Ubuntu template (e.g., VMID `9000`).
2. Create a least-privilege Proxmox API token scoped to one resource pool (stored only in Jenkins Credentials Binding).
3. Add the Terraform provider block (`bpg/proxmox` or `telmate/proxmox`) to `infrastructure/terraform/private/main.tf` and implement a Proxmox/libvirt `PrivateHypervisorTransport` alongside `VirtualBoxSshTransport`.
