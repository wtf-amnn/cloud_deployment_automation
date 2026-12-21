"""Private hypervisor provider package (Proxmox VE/libvirt preferred, or VirtualBox)."""

from app.core.config import get_private_provider_kind, get_vbox_ssh_settings
from app.providers.private.adapter import (
    PrivateHypervisorNotConfiguredError,
    PrivateHypervisorProvider,
    PrivateHypervisorTransport,
)
from app.providers.private.vbox_ssh import (
    VirtualBoxSshConfig,
    VirtualBoxSshError,
    VirtualBoxSshTransport,
    build_ufw_command,
    parse_ufw_status,
)


def build_private_provider() -> PrivateHypervisorProvider:
    """Construct the configured PrivateHypervisorProvider from environment variables."""
    kind = get_private_provider_kind()
    if kind == "virtualbox":
        settings = get_vbox_ssh_settings()
        cfg = VirtualBoxSshConfig(
            vm_name=str(settings["vm_name"]),
            ssh_host=str(settings["ssh_host"]),
            ssh_port=int(settings["ssh_port"]),
            ssh_user=str(settings["ssh_user"]),
            ssh_key_path=str(settings["ssh_key_path"]),
            app_port=int(settings["app_port"]),
        )
        return PrivateHypervisorProvider(
            transport=VirtualBoxSshTransport(cfg),
            provider_kind="virtualbox",
        )
    return PrivateHypervisorProvider(transport=None, provider_kind=kind)


__all__ = [
    "PrivateHypervisorNotConfiguredError",
    "PrivateHypervisorProvider",
    "PrivateHypervisorTransport",
    "VirtualBoxSshConfig",
    "VirtualBoxSshError",
    "VirtualBoxSshTransport",
    "build_private_provider",
    "build_ufw_command",
    "parse_ufw_status",
]
