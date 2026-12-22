"""Background deployer for real multi-app deployments on Ubuntu-Dev (VirtualBox SSH).

Clones/downloads the user's submitted GitHub repository (public or private),
allocates a unique localhost port so multiple apps run concurrently, deploys via
`infrastructure/scripts/deploy_repo.py`, binds VirtualBox localhost-only NAT
forwarding, probes the live URL from the host, and persists status/logs/endpoint.
Never stores or logs GitHub tokens.
"""

from __future__ import annotations

from pathlib import Path
import threading
import time

import httpx
from sqlalchemy.orm import Session

from app.core.config import (
    REPO_ROOT,
    get_github_token,
    get_ssh_admin_cidr,
    get_vbox_ssh_settings,
)
from app.core.database import DbSessionFactory
from app.models import Deployment
from app.providers.private.vbox_ssh import VirtualBoxSshConfig, VirtualBoxSshTransport
from app.services.audit import record_event
from app.services.port_allocator import allocate_host_port, parse_nat_ports
from app.services.repo_fetcher import (
    build_app_id,
    fetch_repo_archive,
    redact_secret,
)
from app.services.state_machine import validate_transition

DEPLOY_SCRIPT_PATH: Path = REPO_ROOT / "infrastructure" / "scripts" / "deploy_repo.py"


def _append_log(deployment: Deployment, line: str, token: str | None = None) -> None:
    safe_line = redact_secret(line, token)
    existing = deployment.logs or ""
    deployment.logs = f"{existing}{safe_line}\n" if existing else f"{safe_line}\n"


def _advance_status(
    db: Session,
    deployment: Deployment,
    to_status: str,
    event_type: str,
    message: str,
    *,
    details: dict | None = None,
    token: str | None = None,
) -> None:
    from_status = deployment.status
    safe_msg = redact_secret(message, token)[:500]
    if from_status != to_status:
        validate_transition(from_status, to_status)
        deployment.status = to_status
    _append_log(deployment, f"[{to_status}] {safe_msg}", token=token)
    record_event(
        db,
        deployment.id,
        event_type,
        safe_msg,
        from_status=from_status,
        to_status=to_status,
        details=details or {},
    )
    db.commit()
    db.refresh(deployment)


def _probe_forwarded_url(base_url: str, timeout_sec: int = 20) -> tuple[bool, int | None, str]:
    deadline = time.time() + timeout_sec
    last_err = ""
    probes = ("/health", "/api/health", "/", "/docs")
    while time.time() < deadline:
        for path in probes:
            url = f"{base_url.rstrip('/')}{path}"
            try:
                with httpx.Client() as client:
                    resp = client.get(url, timeout=4.0, follow_redirects=True)
                if 200 <= resp.status_code < 400:
                    return True, resp.status_code, url
                if path in ("/health", "/api/health", "/docs") and resp.status_code in (404, 405):
                    continue
                last_err = f"HTTP {resp.status_code} from {url}"
            except httpx.RequestError as exc:
                last_err = str(exc)
        time.sleep(1.5)
    return False, None, last_err


def _build_vbox_transport() -> VirtualBoxSshTransport:
    settings = get_vbox_ssh_settings()
    cfg = VirtualBoxSshConfig(
        vm_name=str(settings["vm_name"]),
        ssh_host=str(settings["ssh_host"]),
        ssh_port=int(settings["ssh_port"]),
        ssh_user=str(settings["ssh_user"]),
        ssh_key_path=str(settings["ssh_key_path"]),
        app_port=int(settings["app_port"]),
    )
    return VirtualBoxSshTransport(cfg)


def execute_private_repo_deployment(
    deployment_id: str,
    *,
    github_token: str | None = None,
    transport_factory=_build_vbox_transport,
    session_factory=DbSessionFactory,
) -> None:
    """Run the full clone -> allocate port -> build -> deploy -> NAT -> verify pipeline."""
    effective_token = (github_token or "").strip() or get_github_token() or None
    db = session_factory()
    try:
        deployment = db.get(Deployment, deployment_id)
        if not deployment:
            return

        app_id = build_app_id(deployment.app_name, deployment.id)
        repo_url = deployment.repo_url
        repo_ref = deployment.repo_ref

        _advance_status(
            db,
            deployment,
            "planning",
            "repo_fetch_started",
            f"Fetching repository {repo_url}@{repo_ref} (no manual approval prompt).",
            token=effective_token,
        )

        # 1) Fetch repository archive (public or private)
        archive_bytes, fetch_method = fetch_repo_archive(
            repo_url,
            repo_ref,
            github_token=effective_token,
        )
        _append_log(
            deployment,
            f"[planning] Downloaded repository archive via {fetch_method} ({len(archive_bytes)} bytes).",
            token=effective_token,
        )

        # 2) Build SSH transport & allocate unique free port for multi-app support
        transport = transport_factory()
        existing_nat_ports = parse_nat_ports(transport._list_nat_rules())
        cfg = dict(deployment.config or {})
        raw_pref = cfg.get("app_port")
        preferred_app_port = int(raw_pref) if isinstance(raw_pref, (int, str)) and str(raw_pref).isdigit() else None
        # Note: if user left default 8080, allocate_host_port skips reserved 8080 and picks 8100+
        host_port = allocate_host_port(
            db,
            existing_nat_ports=existing_nat_ports,
            preferred_port=preferred_app_port,
            exclude_deployment_id=deployment.id,
        )
        cfg["app_id"] = app_id
        cfg["host_port"] = host_port
        cfg["nat_rule"] = f"cda-{app_id}"
        cfg["fetch_method"] = fetch_method
        cfg["destroyed"] = False
        deployment.config = cfg
        db.commit()
        db.refresh(deployment)

        _advance_status(
            db,
            deployment,
            "provisioning",
            "build_started",
            f"Building & deploying '{app_id}' on Ubuntu-Dev at port {host_port} (other running apps stay untouched).",
            details={"app_id": app_id, "host_port": host_port},
            token=effective_token,
        )

        if not DEPLOY_SCRIPT_PATH.is_file():
            raise RuntimeError(f"Deploy script missing at {DEPLOY_SCRIPT_PATH}.")
        deploy_script_bytes = DEPLOY_SCRIPT_PATH.read_bytes()

        ufw_from = get_ssh_admin_cidr() or "10.0.2.2/32"
        # VirtualBox NAT presents host traffic to the guest as 10.0.2.2
        if transport.config.ssh_host in ("127.0.0.1", "localhost"):
            ufw_from = "10.0.2.2/32"

        result = transport.deploy_repo_archive(
            app_id=app_id,
            archive_bytes=archive_bytes,
            deploy_script_bytes=deploy_script_bytes,
            host_port=host_port,
            preferred_app_port=preferred_app_port,
            ufw_from=ufw_from,
        )

        remote_logs = str(result.get("logs") or "").strip()
        if remote_logs:
            _append_log(deployment, remote_logs, token=effective_token)

        detected_stack = str(result.get("detected_stack") or "unknown")
        endpoint = str(result.get("resource_endpoint") or f"http://127.0.0.1:{host_port}")
        resource_id = str(result.get("resource_id") or f"vbox:{transport.config.vm_name}:{app_id}")

        cfg = dict(deployment.config or {})
        cfg["detected_stack"] = detected_stack
        cfg["containers"] = result.get("containers") or []
        cfg["host_port"] = int(result.get("host_port") or host_port)
        cfg["nat_rule"] = str(result.get("nat_rule") or f"cda-{app_id}")
        deployment.config = cfg
        deployment.resource_id = resource_id
        deployment.resource_endpoint = endpoint

        _advance_status(
            db,
            deployment,
            "configuring",
            "nat_configured",
            f"Container(s) running ({detected_stack}) with NAT forward {endpoint}.",
            details={"detected_stack": detected_stack, "endpoint": endpoint},
            token=effective_token,
        )

        _advance_status(
            db,
            deployment,
            "health_checking",
            "host_health_check_started",
            f"Verifying live endpoint from host: {endpoint}",
            token=effective_token,
        )

        ok, status_code, detail = _probe_forwarded_url(endpoint, timeout_sec=20)
        if not ok:
            raise RuntimeError(
                f"App started inside Ubuntu-Dev, but host-forwarded URL {endpoint} was not reachable: {detail}"
            )

        cfg = dict(deployment.config or {})
        cfg["health_url"] = detail
        cfg["health_status_code"] = status_code
        deployment.config = cfg

        _advance_status(
            db,
            deployment,
            "succeeded",
            "deploy_succeeded",
            f"Deployed {detected_stack} live at {endpoint} (HTTP {status_code} via {detail}).",
            details={
                "resource_id": resource_id,
                "resource_endpoint": endpoint,
                "detected_stack": detected_stack,
                "host_port": cfg["host_port"],
            },
            token=effective_token,
        )
    except Exception as exc:
        safe_err = redact_secret(str(exc), effective_token)
        try:
            deployment = db.get(Deployment, deployment_id)
            if deployment and deployment.status not in ("succeeded", "failed"):
                _append_log(deployment, f"[failed-detail]\n{safe_err[:4000]}", token=effective_token)
                _advance_status(
                    db,
                    deployment,
                    "failed",
                    "deploy_failed",
                    safe_err[:500],
                    details={"error": safe_err[:1500]},
                    token=effective_token,
                )
        except Exception:
            db.rollback()
    finally:
        db.close()


def start_private_deployment_thread(
    deployment_id: str,
    *,
    github_token: str | None = None,
) -> threading.Thread:
    """Spawn a daemon thread to execute the real Ubuntu-Dev repo deployment."""
    thread = threading.Thread(
        target=execute_private_repo_deployment,
        kwargs={"deployment_id": deployment_id, "github_token": github_token},
        name=f"cda-deploy-{deployment_id[:8]}",
        daemon=True,
    )
    thread.start()
    return thread
