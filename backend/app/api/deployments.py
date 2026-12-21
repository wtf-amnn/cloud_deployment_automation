"""Deployment CRUD, state transitions, audit events, and stubbed plan/destroy endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import (
    get_aws_instance_type,
    get_aws_region,
    get_aws_ssh_public_key,
    get_lambda_function_name,
    get_ssh_admin_cidr,
    is_aws_configured,
    is_private_hypervisor_configured,
)
from app.core.database import get_db
from app.models import Connection, Deployment, DeploymentEvent
from app.schemas.api import (
    DeploymentCallbackPayload,
    DeploymentCreate,
    DeploymentEventResponse,
    DeploymentLogsResponse,
    DeploymentPlanResponse,
    DeploymentResponse,
    DeploymentStatus,
    DeploymentStatusUpdate,
    DestroyRequest,
    TargetType,
)
from app.services.audit import record_event
from app.services.jenkins import (
    JenkinsNotConfiguredError,
    build_pipeline_parameters,
    fetch_jenkins_build_logs,
    load_jenkins_config,
    trigger_jenkins_build,
)
from app.services.state_machine import (
    InvalidStatusTransitionError,
    validate_transition,
)

router = APIRouter(prefix="/deployments", tags=["deployments"])


@router.post("/plan", response_model=DeploymentPlanResponse)
def plan_deployment(payload: DeploymentCreate) -> DeploymentPlanResponse:
    """Stubbed plan endpoint: validates configuration without calling Terraform or Jenkins."""
    phase_note = "Phase 4" if payload.target == "private" else "Phase 5"
    steps = [
        f"Clone repository {payload.repo_url}@{payload.repo_ref}",
        "Build sample application container with Docker",
        (
            "Run Terraform plan for private hypervisor VM"
            if payload.target == "private"
            else "Run Terraform plan for AWS EC2 & Security Group"
        ),
        "Configure Linux host and firewall via Ansible",
        "Run health check and record result",
    ]
    return DeploymentPlanResponse(
        implemented=False,
        message=(
            f"Dry-run validation only. Real Terraform/Jenkins planning for '{payload.target}' "
            f"is not yet implemented (scheduled for {phase_note})."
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


@router.post("/{deployment_id}/trigger")
def trigger_deployment(
    deployment_id: str,
    db: Session = Depends(get_db),
) -> dict:
    """Trigger a parameterized Jenkins pipeline build for this deployment.

    Refuses honestly when the target provider or Jenkins is not configured.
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

    params = build_pipeline_parameters(
        deployment_id=deployment.id,
        target=deployment.target,
        repo_url=deployment.repo_url,
        repo_ref=deployment.repo_ref,
        exposure=str(deployment.config.get("exposure", "internal")),
        private_vm_name=f"{deployment.app_name}-{deployment.id[:8]}",
        aws_region=str(deployment.config.get("aws_region", get_aws_region())),
        aws_instance_type=str(deployment.config.get("instance_type", get_aws_instance_type())),
        lambda_function_name=get_lambda_function_name(),
        ssh_admin_cidr=get_ssh_admin_cidr(),
        ssh_public_key=get_aws_ssh_public_key(),
    )

    try:
        result = trigger_jenkins_build(params)
    except JenkinsNotConfiguredError as exc:
        record_event(db, deployment.id, "trigger_blocked", str(exc))
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc

    record_event(
        db,
        deployment.id,
        "jenkins_triggered",
        "Triggered parameterized Jenkins build.",
        details={"queue_url": result.get("queue_url")},
    )
    db.commit()
    return result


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
        try:
            result = trigger_jenkins_build(params)
        except JenkinsNotConfiguredError as exc:
            record_event(db, deployment.id, "destroy_blocked", str(exc))
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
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
