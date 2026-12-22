"""Jenkins remote API client for triggering parameterized builds.

Never sends raw shell scripts, Terraform, or Ansible content from the browser.
Reads Jenkins URL/credentials strictly from environment variables.
"""

from dataclasses import dataclass
import os
from typing import Any

import httpx


class JenkinsNotConfiguredError(RuntimeError):
    """Raised when Jenkins URL or job name is not configured in environment variables."""


class JenkinsTriggerError(RuntimeError):
    """Raised when a remote Jenkins API request fails (HTTP error or connection failure)."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class JenkinsConfig:
    base_url: str | None
    job_name: str
    username: str | None
    api_token: str | None

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url and self.job_name)

    @property
    def has_auth(self) -> bool:
        return bool(self.username and self.api_token)


def load_jenkins_config() -> JenkinsConfig:
    base_url = os.getenv("JENKINS_URL", "").strip().rstrip("/") or None
    job_name = os.getenv("JENKINS_JOB_NAME", "cloud-deploy-pipeline").strip()
    username = os.getenv("JENKINS_USER", "").strip() or None
    api_token = os.getenv("JENKINS_API_TOKEN", "").strip() or None
    return JenkinsConfig(
        base_url=base_url,
        job_name=job_name,
        username=username,
        api_token=api_token,
    )


def build_pipeline_parameters(
    *,
    deployment_id: str,
    target: str,
    repo_url: str,
    repo_ref: str,
    docker_image: str = "user-app",
    app_port: int = 8080,
    exposure: str = "internal",
    approval_required: bool = False,
    destroy_mode: bool = False,
    private_vm_name: str = "",
    aws_region: str = "us-east-1",
    aws_instance_type: str = "t3.micro",
    lambda_function_name: str = "cda-deployment-notifier",
    ssh_admin_cidr: str = "",
    ssh_public_key: str = "",
    callback_base_url: str = "http://host.docker.internal:8000",
) -> dict[str, str]:
    """Construct validated, fixed parameter names matching jenkins/Jenkinsfile."""
    if ssh_admin_cidr in ("0.0.0.0/0", "::/0"):
        raise ValueError("SSH_ADMIN_CIDR must never be 0.0.0.0/0 or ::/0.")

    if "PRIVATE KEY" in ssh_public_key:
        raise ValueError("SSH_PUBLIC_KEY must contain a public key, never a private key.")

    if target not in ("private", "aws"):
        raise ValueError(f"Unsupported deployment target '{target}'.")

    if exposure not in ("internal", "public"):
        raise ValueError(f"Unsupported application exposure '{exposure}'.")

    return {
        "DEPLOYMENT_ID": deployment_id,
        "DEPLOYMENT_TARGET": target,
        "APPLICATION_EXPOSURE": exposure,
        "SOURCE_REPOSITORY": repo_url,
        "SOURCE_REF": repo_ref,
        "DOCKER_IMAGE": docker_image,
        "APP_PORT": str(app_port),
        "APPROVAL_REQUIRED": "true" if approval_required else "false",
        "DESTROY_MODE": "true" if destroy_mode else "false",
        "PRIVATE_VM_NAME": private_vm_name,
        "AWS_REGION": aws_region,
        "AWS_INSTANCE_TYPE": aws_instance_type,
        "LAMBDA_FUNCTION_NAME": lambda_function_name,
        "SSH_ADMIN_CIDR": ssh_admin_cidr,
        "SSH_PUBLIC_KEY": ssh_public_key,
        "CALLBACK_BASE_URL": callback_base_url,
    }


def trigger_jenkins_build(
    params: dict[str, str],
    *,
    config: JenkinsConfig | None = None,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Trigger the parameterized Jenkins job via /buildWithParameters."""
    cfg = config or load_jenkins_config()
    if not cfg.is_configured or not cfg.base_url:
        raise JenkinsNotConfiguredError(
            "Jenkins trigger is not configured (set JENKINS_URL and JENKINS_JOB_NAME)."
        )

    trigger_url = f"{cfg.base_url}/job/{cfg.job_name}/buildWithParameters"
    auth = (cfg.username, cfg.api_token) if cfg.username and cfg.api_token else None

    try:
        if http_client is not None:
            resp = http_client.post(trigger_url, data=params, auth=auth, timeout=15.0)
        else:
            with httpx.Client() as client:
                resp = client.post(trigger_url, data=params, auth=auth, timeout=15.0)
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code in (401, 403):
            hint = (
                "JENKINS_API_TOKEN is missing in the backend process environment "
                "(restart the backend in a shell where JENKINS_API_TOKEN is set)."
                if not cfg.has_auth
                else "Verify JENKINS_USER and JENKINS_API_TOKEN are valid and have build permission."
            )
            raise JenkinsTriggerError(
                f"Jenkins rejected build trigger with HTTP {code}: {hint}",
                status_code=code,
            ) from exc
        if code == 404:
            raise JenkinsTriggerError(
                f"Jenkins job '{cfg.job_name}' was not found at {trigger_url} (HTTP 404).",
                status_code=code,
            ) from exc
        raise JenkinsTriggerError(
            f"Jenkins returned HTTP {code} when triggering '{cfg.job_name}'.",
            status_code=code,
        ) from exc
    except httpx.RequestError as exc:
        raise JenkinsTriggerError(
            f"Could not reach Jenkins at {cfg.base_url}: {exc}"
        ) from exc

    return {
        "triggered": True,
        "status_code": resp.status_code,
        "queue_url": resp.headers.get("Location"),
        "trigger_url": trigger_url,
    }


def fetch_jenkins_build_logs(
    build_number: int,
    *,
    config: JenkinsConfig | None = None,
    http_client: httpx.Client | None = None,
) -> str:
    """Fetch consoleText logs for a specific Jenkins build number."""
    cfg = config or load_jenkins_config()
    if not cfg.is_configured or not cfg.base_url:
        raise JenkinsNotConfiguredError(
            "Jenkins log retrieval is not configured (set JENKINS_URL and JENKINS_JOB_NAME)."
        )

    logs_url = f"{cfg.base_url}/job/{cfg.job_name}/{build_number}/consoleText"
    auth = (cfg.username, cfg.api_token) if cfg.username and cfg.api_token else None

    try:
        if http_client is not None:
            resp = http_client.get(logs_url, auth=auth, timeout=15.0)
        else:
            with httpx.Client() as client:
                resp = client.get(logs_url, auth=auth, timeout=15.0)
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise JenkinsTriggerError(
            f"Jenkins returned HTTP {exc.response.status_code} fetching logs for build #{build_number}.",
            status_code=exc.response.status_code,
        ) from exc
    except httpx.RequestError as exc:
        raise JenkinsTriggerError(
            f"Could not reach Jenkins at {cfg.base_url}: {exc}"
        ) from exc
    return resp.text
