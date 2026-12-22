"""Application configuration loaded from environment variables.

Local-only prototype with no user accounts or authentication.
"""

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent
DEFAULT_DB_PATH = BACKEND_DIR / "cloud_deploy.db"
DEFAULT_DATABASE_URL = f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"


def load_local_env() -> None:
    """Load non-secret local development values from <repo-root>/.env if present.

    Real shell/OS environment variables always take precedence (override=False).
    Skipped during unit tests when CDA_DISABLE_DOTENV=1.
    """
    if os.getenv("CDA_DISABLE_DOTENV", "").strip() == "1":
        return
    env_path = REPO_ROOT / ".env"
    if not env_path.is_file():
        return
    from dotenv import load_dotenv

    load_dotenv(dotenv_path=env_path, override=False)


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL).strip()
    if url.startswith("sqlite:///./"):
        rel_path = url[len("sqlite:///./") :]
        return f"sqlite:///{(BACKEND_DIR / rel_path).as_posix()}"
    return url


def get_allowed_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGIN", "http://127.0.0.1:5173")
    origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
    return origins or ["http://127.0.0.1:5173"]


def get_ssh_admin_cidr() -> str:
    return os.getenv("SSH_ADMIN_CIDR", "").strip()


def get_private_provider_kind() -> str | None:
    """Return the configured private backend kind: 'proxmox', 'libvirt', 'virtualbox', or None."""
    if os.getenv("PROXMOX_HOST", "").strip():
        return "proxmox"
    if os.getenv("LIBVIRT_URI", "").strip():
        return "libvirt"
    if (
        os.getenv("VBOX_SSH_HOST", "").strip()
        and os.getenv("VBOX_SSH_USER", "").strip()
        and os.getenv("VBOX_SSH_KEY_PATH", "").strip()
    ):
        return "virtualbox"
    return None


def get_vbox_ssh_settings() -> dict[str, str | int]:
    """Return non-secret VirtualBox SSH connection settings from environment variables."""
    port_raw = os.getenv("VBOX_SSH_PORT", "2222").strip() or "2222"
    app_port_raw = os.getenv("VBOX_APP_PORT", "8080").strip() or "8080"
    return {
        "vm_name": os.getenv("VBOX_VM_NAME", "Ubuntu-Dev").strip() or "Ubuntu-Dev",
        "ssh_host": os.getenv("VBOX_SSH_HOST", "").strip(),
        "ssh_port": int(port_raw),
        "ssh_user": os.getenv("VBOX_SSH_USER", "").strip(),
        "ssh_key_path": os.getenv("VBOX_SSH_KEY_PATH", "").strip(),
        "app_port": int(app_port_raw),
    }


def is_private_hypervisor_configured() -> bool:
    """True only when a real private target host is configured (Proxmox, libvirt, or VirtualBox)."""
    return get_private_provider_kind() is not None


def get_aws_region() -> str:
    return os.getenv("AWS_REGION", "us-east-1").strip() or "us-east-1"


def get_aws_instance_type() -> str:
    return os.getenv("AWS_INSTANCE_TYPE", "t3.micro").strip() or "t3.micro"


def get_lambda_function_name() -> str:
    return (
        os.getenv("LAMBDA_FUNCTION_NAME", "cda-deployment-notifier").strip()
        or "cda-deployment-notifier"
    )


def get_aws_ssh_public_key() -> str:
    """Return non-secret EC2 SSH public key material if provided via env var."""
    key = os.getenv("AWS_SSH_PUBLIC_KEY", "").strip()
    if "PRIVATE KEY" in key:
        raise ValueError("AWS_SSH_PUBLIC_KEY must contain a public key, never a private key.")
    return key


def get_github_token() -> str:
    """Return optional GitHub PAT from environment (never persisted in DB)."""
    return os.getenv("GITHUB_TOKEN", "").strip()


def is_aws_configured() -> bool:
    """True only when explicit AWS credentials or a named AWS_PROFILE are configured.

    Having AWS_REGION alone does NOT mean AWS is configured.
    """
    return bool(
        (os.getenv("AWS_ACCESS_KEY_ID", "").strip() and os.getenv("AWS_SECRET_ACCESS_KEY", "").strip())
        or os.getenv("AWS_PROFILE", "").strip()
    )
