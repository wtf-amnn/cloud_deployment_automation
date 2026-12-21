"""Provider and CI/CD configuration status endpoint."""

from fastapi import APIRouter

from app.core.config import (
    get_aws_region,
    get_lambda_function_name,
    get_private_provider_kind,
    get_vbox_ssh_settings,
    is_aws_configured,
    is_private_hypervisor_configured,
)
from app.services.jenkins import load_jenkins_config

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get("/status")
def get_providers_status() -> dict:
    """Report honest readiness of private hypervisor, AWS, and Jenkins."""
    private_kind = get_private_provider_kind()
    private_ok = is_private_hypervisor_configured()
    jenkins_cfg = load_jenkins_config()

    if private_kind == "virtualbox":
        vbox = get_vbox_ssh_settings()
        private_label = f"Private: VirtualBox ({vbox['vm_name']})"
        private_reason = (
            f"Connected via localhost-only SSH NAT forwarding to existing VirtualBox VM "
            f"'{vbox['vm_name']}' ({vbox['ssh_host']}:{vbox['ssh_port']}). "
            "Note: agent.md prefers Proxmox VE or libvirt/KVM; this target is honestly "
            "labeled as VirtualBox."
        )
    elif private_ok:
        private_label = f"Private: configured ({private_kind})"
        private_reason = "Private hypervisor host endpoint is set."
    else:
        private_label = "Private: not configured"
        private_reason = (
            "No Proxmox VE or libvirt/KVM host is configured. "
            "See docs/setup-private-hypervisor.md."
        )

    aws_ok = is_aws_configured()
    aws_region = get_aws_region()
    return {
        "private": {
            "configured": private_ok,
            "kind": private_kind,
            "label": private_label,
            "reason": private_reason,
        },
        "aws": {
            "configured": aws_ok,
            "region": aws_region,
            "lambda_function_name": get_lambda_function_name(),
            "label": f"AWS: configured ({aws_region})" if aws_ok else "AWS: not configured",
            "reason": (
                f"AWS credentials/profile detected for region '{aws_region}'."
                if aws_ok
                else (
                    "No AWS IAM credentials or profile configured. "
                    "See docs/setup-aws.md (never use root/admin keys)."
                )
            ),
        },
        "jenkins": {
            "configured": jenkins_cfg.is_configured,
            "label": (
                "Jenkins: configured" if jenkins_cfg.is_configured else "Jenkins: not configured"
            ),
            "url": jenkins_cfg.base_url,
            "job_name": jenkins_cfg.job_name,
        },
    }
