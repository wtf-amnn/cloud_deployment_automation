"""Deployment CRUD, state transitions, audit events, and stubbed plan/destroy endpoints."""

from datetime import datetime, timezone
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, status
import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import (
    get_aws_instance_type,
    get_aws_region,
    get_aws_ssh_public_key,
    get_lambda_function_name,
    get_private_provider_kind,
    get_ssh_admin_cidr,
    get_vbox_ssh_settings,
    is_aws_configured,
    is_private_hypervisor_configured,
)
from app.core.database import get_db
from app.models import Connection, Deployment, DeploymentEvent
from app.schemas.api import (
    DeploymentCallbackPayload,
    DeploymentCreate,
    DeploymentEventResponse,
    DeploymentHealthCheckResponse,
    DeploymentLogsResponse,
    DeploymentPlanResponse,
    DeploymentResponse,
    DeploymentStatus,
    DeploymentStatusUpdate,
    DestroyRequest,
    TargetType,
    TriggerDeploymentRequest,
)
from app.providers.private.vbox_ssh import VirtualBoxSshConfig, VirtualBoxSshTransport
from app.services.audit import record_event
from app.services.jenkins import (
    JenkinsNotConfiguredError,
    JenkinsTriggerError,
    build_pipeline_parameters,
    fetch_jenkins_build_logs,
    load_jenkins_config,
    trigger_jenkins_build,
)
from app.services.private_deployer import start_private_deployment_thread
from app.services.repo_fetcher import build_app_id
from app.services.state_machine import (
    InvalidStatusTransitionError,
    validate_transition,
)

router = APIRouter(prefix="/deployments", tags=["deployments"])


@router.post("/plan", response_model=DeploymentPlanResponse)
def plan_deployment(payload: DeploymentCreate) -> DeploymentPlanResponse:
    """Dry-run validation endpoint: validates configuration without provisioning."""
    is_vbox = payload.target == "private" and get_private_provider_kind() == "virtualbox"
    steps = [
        f"Download/clone repository {payload.repo_url}@{payload.repo_ref} (public or private via optional token)",
        "Auto-detect repo layout (Dockerfile, docker-compose, full-stack frontend/+backend/, React/Vite/SPA, Node.js, or Python)",
        (
            "Allocate a free localhost port (8100-8999) so multiple apps run concurrently on Ubuntu-Dev"
            if is_vbox
            else (
                "Run Terraform plan for private hypervisor VM"
                if payload.target == "private"
                else "Run Terraform plan for AWS EC2 & Security Group (no Jenkins approval prompt on build & deploy)"
            )
        ),
        "Build and launch Docker container(s) on target host and configure UFW firewall rules",
        "Probe HTTP readiness (/health -> /api/health -> /) and publish clickable resource_endpoint URL",
    ]
    return DeploymentPlanResponse(
        implemented=is_vbox,
        message=(
            "Dry-run validation only. Ready to build and deploy this repository automatically on Ubuntu-Dev (multiple concurrent apps supported)."
            if is_vbox
            else f"Dry-run validation only for '{payload.target}'. Trigger build & deploy from the deployment detail page."
        ),
        validated_request=payload,
        estimated_steps=steps,
    )


@router.get("", response_model=list[DeploymentResponse])
def list_deployments(
    deployment_status: DeploymentStatus | None = Query(default=None, alias="status"),
    target: TargetType | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[Deployment]:
    stmt = select(Deployment).order_by(Deployment.created_at.desc())
    if deployment_status is not None:
        stmt = stmt.where(Deployment.status == deployment_status)
    if target is not None:
        stmt = stmt.where(Deployment.target == target)
    return list(db.scalars(stmt).all())


@router.post("", response_model=DeploymentResponse, status_code=status.HTTP_201_CREATED)
def create_deployment(
    payload: DeploymentCreate,
    db: Session = Depends(get_db),
) -> Deployment:
    if payload.connection_id is not None:
        conn = db.get(Connection, payload.connection_id)
        if not conn:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Connection '{payload.connection_id}' not found.",
            )
        if conn.target != payload.target:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Connection target '{conn.target}' does not match deployment target "
                    f"'{payload.target}'."
                ),
            )

    deployment = Deployment(
        app_name=payload.app_name,
        repo_url=payload.repo_url,
        repo_ref=payload.repo_ref,
        target=payload.target,
        connection_id=payload.connection_id,
        config=payload.config,
        status="pending",
    )
    db.add(deployment)
    db.flush()

    record_event(
        db,
        deployment.id,
        "created",
        f"Deployment created for '{deployment.app_name}' targeting '{deployment.target}'.",
        to_status="pending",
        details={"repo_url": deployment.repo_url, "repo_ref": deployment.repo_ref},
    )
    db.commit()
    db.refresh(deployment)
    return deployment


@router.get("/{deployment_id}", response_model=DeploymentResponse)
def get_deployment(
    deployment_id: str,
    db: Session = Depends(get_db),
) -> Deployment:
    deployment = db.get(Deployment, deployment_id)
    if not deployment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")
    return deployment


@router.patch("/{deployment_id}/status", response_model=DeploymentResponse)
def update_deployment_status(
    deployment_id: str,
    payload: DeploymentStatusUpdate,
    db: Session = Depends(get_db),
) -> Deployment:
    deployment = db.get(Deployment, deployment_id)
    if not deployment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")

    old_status = deployment.status
    try:
        validate_transition(old_status, payload.status)
    except InvalidStatusTransitionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    deployment.status = payload.status
    message = payload.message or f"Status transitioned from '{old_status}' to '{payload.status}'."
    record_event(
        db,
        deployment.id,
        "status_changed",
        message,
        from_status=old_status,
        to_status=payload.status,
    )
    db.commit()
    db.refresh(deployment)
    return deployment


@router.get("/{deployment_id}/logs", response_model=DeploymentLogsResponse)
def get_deployment_logs(
    deployment_id: str,
    db: Session = Depends(get_db),
) -> DeploymentLogsResponse:
    deployment = db.get(Deployment, deployment_id)
    if not deployment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")

    if deployment.jenkins_build_number is not None and load_jenkins_config().is_configured:
        try:
            live_logs = fetch_jenkins_build_logs(deployment.jenkins_build_number)
            return DeploymentLogsResponse(
                deployment_id=deployment.id,
                jenkins_build_number=deployment.jenkins_build_number,
                logs=live_logs,
                message=f"Live Jenkins console log for build #{deployment.jenkins_build_number}.",
            )
        except Exception as exc:
            stored = deployment.logs or ""
            note = (
                f"Stored callback logs (live Jenkins fetch failed: {str(exc)[:120]})."
                if stored
                else f"No stored logs; live Jenkins fetch failed: {str(exc)[:120]}."
            )
            return DeploymentLogsResponse(
                deployment_id=deployment.id,
                jenkins_build_number=deployment.jenkins_build_number,
                logs=stored,
                message=note,
            )

    has_logs = bool(deployment.logs)
    return DeploymentLogsResponse(
        deployment_id=deployment.id,
        jenkins_build_number=deployment.jenkins_build_number,
        logs=deployment.logs or "",
        message=(
            "Jenkins build logs (from pipeline callbacks)."
            if has_logs
            else "No Jenkins logs yet — trigger a build to capture console output."
        ),
    )


@router.get("/{deployment_id}/events", response_model=list[DeploymentEventResponse])
def get_deployment_events(
    deployment_id: str,
    db: Session = Depends(get_db),
) -> list[DeploymentEvent]:
    deployment = db.get(Deployment, deployment_id)
    if not deployment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")
    stmt = (
        select(DeploymentEvent)
        .where(DeploymentEvent.deployment_id == deployment_id)
        .order_by(DeploymentEvent.created_at.desc())
    )
    return list(db.scalars(stmt).all())


@router.post("/{deployment_id}/health-check", response_model=DeploymentHealthCheckResponse)
def check_deployment_health(
    deployment_id: str,
    db: Session = Depends(get_db),
) -> DeploymentHealthCheckResponse:
    """Probe the deployment's HTTP /health endpoint safely."""
    deployment = db.get(Deployment, deployment_id)
    if not deployment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")

    checked_at = datetime.now(timezone.utc)
    endpoint = (deployment.resource_endpoint or "").strip()
    if (
        not endpoint
        and deployment.target == "private"
        and get_private_provider_kind() == "virtualbox"
    ):
        vbox = get_vbox_ssh_settings()
        if vbox["ssh_host"]:
            endpoint = f"http://{vbox['ssh_host']}:{vbox['app_port']}"

    if not endpoint:
        return DeploymentHealthCheckResponse(
            deployment_id=deployment.id,
            endpoint=None,
            reachable=False,
            checked_at=checked_at,
            message="No provisioned resource endpoint available to health-check yet.",
        )

    parsed = urlparse(endpoint)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported health-check endpoint URL '{endpoint}'.",
        )
    if parsed.hostname == "169.254.169.254":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Metadata IP addresses are blocked from health checks.",
        )

    base = endpoint.rstrip("/")
    probes = ("/health", "/api/health", "/")
    last_url = f"{base}/health"
    last_status: int | None = None
    last_body: dict | str | None = None
    last_err: str | None = None

    with httpx.Client() as client:
        for path in probes:
            url = f"{base}{path}"
            last_url = url
            try:
                resp = client.get(url, timeout=5.0, follow_redirects=True)
            except httpx.RequestError as exc:
                last_err = str(exc)
                if path == "/health":
                    continue
                return DeploymentHealthCheckResponse(
                    deployment_id=deployment.id,
                    endpoint=url,
                    reachable=False,
                    checked_at=checked_at,
                    message=f"Endpoint unreachable at {url}: {exc}",
                )

            try:
                body: dict | str | None = resp.json()
            except ValueError:
                body = resp.text[:300]

            last_status = resp.status_code
            last_body = body

            if 200 <= resp.status_code < 400:
                return DeploymentHealthCheckResponse(
                    deployment_id=deployment.id,
                    endpoint=url,
                    reachable=True,
                    status_code=resp.status_code,
                    body=body,
                    checked_at=checked_at,
                    message=f"Health check passed (HTTP {resp.status_code}) at {url}.",
                )
            if path in ("/health", "/api/health") and resp.status_code in (404, 405):
                continue
            break

    return DeploymentHealthCheckResponse(
        deployment_id=deployment.id,
        endpoint=last_url,
        reachable=False,
        status_code=last_status,
        body=last_body,
        checked_at=checked_at,
        message=(
            f"Health check returned HTTP {last_status} at {last_url}."
            if last_status is not None
            else f"Endpoint unreachable at {last_url}: {last_err or 'no response'}"
        ),
    )


@router.post("/{deployment_id}/trigger")
def trigger_deployment(
    deployment_id: str,
    payload: TriggerDeploymentRequest | None = None,
    db: Session = Depends(get_db),
) -> dict:
    """Build & deploy the submitted repository (no manual Jenkins approval prompt).

    - Private (VirtualBox Ubuntu-Dev): downloads the submitted GitHub repo (public or
      private via optional transient token), assigns a unique free localhost port so
      multiple apps run concurrently, deploys via Docker, configures UFW + NAT forward,
      verifies reachability, and records the clickable `resource_endpoint`.
    - AWS (EC2): triggers the parameterized Jenkins pipeline with
      `APPROVAL_REQUIRED=false` (unless caller explicitly requests approval).
    """
    deployment = db.get(Deployment, deployment_id)
    if not deployment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")

    if deployment.target == "private" and not is_private_hypervisor_configured():
        record_event(
            db,
            deployment.id,
            "trigger_blocked",
            "Blocked pipeline trigger: Private hypervisor is not configured.",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Private: not configured (no Proxmox VE or libvirt/KVM host available). "
                "See docs/setup-private-hypervisor.md."
            ),
        )

    if deployment.target == "private" and get_private_provider_kind() == "virtualbox":
        if deployment.status in ("planning", "awaiting_approval", "provisioning", "configuring", "health_checking"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Deployment is already in progress (status='{deployment.status}').",
            )
        if deployment.status in ("succeeded", "failed"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Deployment is in terminal state '{deployment.status}'. "
                    "Create a new deployment record to redeploy."
                ),
            )
        transient_token = payload.github_token.strip() if payload and payload.github_token else None
        record_event(
            db,
            deployment.id,
            "deploy_triggered",
            "Started automatic multi-app build & deploy on Ubuntu-Dev (no manual approval prompt).",
            details={"mode": "virtualbox_direct", "has_transient_token": bool(transient_token)},
        )
        db.commit()
        start_private_deployment_thread(deployment.id, github_token=transient_token)
        return {
            "triggered": True,
            "mode": "virtualbox_direct",
            "approval_required": False,
            "deployment_id": deployment.id,
            "message": "Build & deploy started on Ubuntu-Dev. Refresh or wait for live status updates.",
        }

    if deployment.target == "aws" and not is_aws_configured():
        record_event(
            db,
            deployment.id,
            "trigger_blocked",
            "Blocked pipeline trigger: AWS credentials/profile are not configured.",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "AWS: not configured (no IAM credentials or AWS_PROFILE set). "
                "See docs/setup-aws.md."
            ),
        )

    approval_required = bool(payload.approval_required) if payload is not None else False
    try:
        raw_port = deployment.config.get("app_port", 8080)
        port_num = int(raw_port) if isinstance(raw_port, (int, str)) and str(raw_port).isdigit() else 8080
        params = build_pipeline_parameters(
            deployment_id=deployment.id,
            target=deployment.target,
            repo_url=deployment.repo_url,
            repo_ref=deployment.repo_ref,
            app_port=port_num,
            exposure=str(deployment.config.get("exposure", "internal")),
            approval_required=approval_required,
            private_vm_name=f"{deployment.app_name}-{deployment.id[:8]}",
            aws_region=str(deployment.config.get("aws_region", get_aws_region())),
            aws_instance_type=str(deployment.config.get("instance_type", get_aws_instance_type())),
            lambda_function_name=get_lambda_function_name(),
            ssh_admin_cidr=get_ssh_admin_cidr(),
            ssh_public_key=get_aws_ssh_public_key(),
        )
    except ValueError as exc:
        record_event(db, deployment.id, "trigger_blocked", str(exc))
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    try:
        result = trigger_jenkins_build(params)
    except JenkinsNotConfiguredError as exc:
        record_event(db, deployment.id, "trigger_blocked", str(exc))
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except JenkinsTriggerError as exc:
        record_event(db, deployment.id, "trigger_failed", str(exc))
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc

    record_event(
        db,
        deployment.id,
        "jenkins_triggered",
        (
            "Triggered parameterized Jenkins build (auto-build & deploy, no approval prompt)."
            if not approval_required
            else "Triggered parameterized Jenkins build (manual approval enabled)."
        ),
        details={"queue_url": result.get("queue_url"), "approval_required": approval_required},
    )
    db.commit()
    return {**result, "mode": "jenkins", "approval_required": approval_required}


@router.post("/{deployment_id}/callback", response_model=DeploymentResponse)
def deployment_callback(
    deployment_id: str,
    payload: DeploymentCallbackPayload,
    db: Session = Depends(get_db),
) -> Deployment:
    """Receive build status, resource info, and safe log lines from Jenkins."""
    deployment = db.get(Deployment, deployment_id)
    if not deployment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")

    if payload.jenkins_build_number is not None:
        deployment.jenkins_build_number = payload.jenkins_build_number
    if payload.jenkins_build_url is not None:
        deployment.jenkins_build_url = payload.jenkins_build_url
    if payload.resource_id is not None:
        deployment.resource_id = payload.resource_id
    if payload.resource_endpoint is not None:
        deployment.resource_endpoint = payload.resource_endpoint
    if payload.logs_append:
        existing = deployment.logs or ""
        deployment.logs = f"{existing}{payload.logs_append}\n" if existing else f"{payload.logs_append}\n"

    from_status = deployment.status
    to_status = from_status
    if payload.status is not None and payload.status != from_status:
        # Never mark an unconfigured private deployment as succeeded
        if (
            deployment.target == "private"
            and payload.status == "succeeded"
            and not is_private_hypervisor_configured()
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot mark unconfigured private deployment as succeeded.",
            )
        try:
            validate_transition(from_status, payload.status)
            deployment.status = payload.status
            to_status = payload.status
        except InvalidStatusTransitionError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc

    record_event(
        db,
        deployment.id,
        "jenkins_callback",
        payload.message,
        from_status=from_status,
        to_status=to_status,
        details={"jenkins_build_number": payload.jenkins_build_number},
    )
    db.commit()
    db.refresh(deployment)
    return deployment


@router.post("/{deployment_id}/destroy", status_code=status.HTTP_202_ACCEPTED)
def destroy_deployment(
    deployment_id: str,
    payload: DestroyRequest | None = None,
    db: Session = Depends(get_db),
) -> dict:
    deployment = db.get(Deployment, deployment_id)
    if not deployment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")

    if payload is None or not payload.confirmed:
        record_event(
            db,
            deployment.id,
            "destroy_rejected",
            "Destroy rejected: explicit confirmation (confirmed=true) is required.",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Destroy requires explicit confirmation: send {\"confirmed\": true}.",
        )

    if deployment.target == "private" and not is_private_hypervisor_configured():
        record_event(
            db,
            deployment.id,
            "destroy_requested",
            "Destroy requested, but private hypervisor is not configured.",
            details={"configured": False},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Private: not configured. No hypervisor VM exists to destroy.",
        )

    if deployment.target == "aws":
        if not is_aws_configured():
            record_event(
                db,
                deployment.id,
                "destroy_requested",
                "Destroy requested, but AWS is not configured.",
                details={"configured": False},
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AWS: not configured. No AWS EC2 instance is configured to destroy.",
            )

        try:
            params = build_pipeline_parameters(
                deployment_id=deployment.id,
                target="aws",
                repo_url=deployment.repo_url,
                repo_ref=deployment.repo_ref,
                exposure=str(deployment.config.get("exposure", "internal")),
                destroy_mode=True,
                approval_required=True,
                aws_region=str(deployment.config.get("aws_region", get_aws_region())),
                aws_instance_type=str(deployment.config.get("instance_type", get_aws_instance_type())),
                lambda_function_name=get_lambda_function_name(),
                ssh_admin_cidr=get_ssh_admin_cidr(),
            )
        except ValueError as exc:
            record_event(db, deployment.id, "destroy_blocked", str(exc))
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc
        try:
            result = trigger_jenkins_build(params)
        except JenkinsNotConfiguredError as exc:
            record_event(db, deployment.id, "destroy_blocked", str(exc))
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc
        except JenkinsTriggerError as exc:
            record_event(db, deployment.id, "destroy_failed", str(exc))
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
            ) from exc

        record_event(
            db,
            deployment.id,
            "destroy_triggered",
            "Triggered Jenkins destroy pipeline for AWS deployment (requires Jenkins approval gate).",
            details={"queue_url": result.get("queue_url"), "destroy_mode": True},
        )
        db.commit()
        return {
            **result,
            "destroy_mode": True,
            "deployment_id": deployment.id,
            "target": deployment.target,
        }

    if deployment.target == "private" and get_private_provider_kind() == "virtualbox":
        cfg = dict(deployment.config or {})
        app_id = str(cfg.get("app_id") or build_app_id(deployment.app_name, deployment.id))
        raw_port = cfg.get("host_port")
        host_port = int(raw_port) if isinstance(raw_port, (int, str)) and str(raw_port).isdigit() else None
        rule_name = str(cfg.get("nat_rule") or f"cda-{app_id}")
        vbox = get_vbox_ssh_settings()
        try:
            transport = VirtualBoxSshTransport(
                VirtualBoxSshConfig(
                    vm_name=str(vbox["vm_name"]),
                    ssh_host=str(vbox["ssh_host"]),
                    ssh_port=int(vbox["ssh_port"]),
                    ssh_user=str(vbox["ssh_user"]),
                    ssh_key_path=str(vbox["ssh_key_path"]),
                    app_port=int(vbox["app_port"]),
                )
            )
            ufw_from = "10.0.2.2/32" if transport.config.ssh_host in ("127.0.0.1", "localhost") else (get_ssh_admin_cidr() or "10.0.2.2/32")
            res = transport.destroy_repo_app(
                app_id=app_id,
                host_port=host_port,
                rule_name=rule_name,
                ufw_from=ufw_from,
            )
        except Exception as exc:
            record_event(db, deployment.id, "destroy_failed", f"Destroy failed on Ubuntu-Dev: {str(exc)[:400]}")
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to destroy app '{app_id}' on Ubuntu-Dev: {exc}",
            ) from exc

        cfg["destroyed"] = True
        deployment.config = cfg
        deployment.resource_endpoint = None
        record_event(
            db,
            deployment.id,
            "destroyed",
            f"Destroyed app '{app_id}' (container(s), image(s), network, UFW rule, NAT forward) on Ubuntu-Dev. Other apps untouched.",
            details={"app_id": app_id, "freed_port": host_port},
        )
        db.commit()
        return {
            "triggered": True,
            "destroyed": True,
            "destroy_mode": True,
            "deployment_id": deployment.id,
            "target": deployment.target,
            "app_id": app_id,
            "freed_port": host_port,
            **res,
        }

    record_event(
        db,
        deployment.id,
        "destroy_requested",
        "Destroy requested, but destructive execution is disabled for private targets via Jenkins.",
        details={"implemented": False},
    )
    db.commit()
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=(
            "Destroy via Jenkins is not yet implemented for 'private'. "
            "No resources were touched."
        ),
    )
