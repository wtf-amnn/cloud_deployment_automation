"""Connection metadata endpoints (no secrets stored)."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import (
    get_aws_region,
    get_private_provider_kind,
    get_vbox_ssh_settings,
    is_aws_configured,
    is_private_hypervisor_configured,
)
from app.core.database import get_db
from app.models import Connection
from app.providers.private import build_private_provider
from app.schemas.api import (
    ConnectionCreate,
    ConnectionResponse,
    ConnectionTestResponse,
)

router = APIRouter(prefix="/connections", tags=["connections"])


@router.get("", response_model=list[ConnectionResponse])
def list_connections(db: Session = Depends(get_db)) -> list[Connection]:
    stmt = select(Connection).order_by(Connection.created_at.desc())
    return list(db.scalars(stmt).all())


@router.post("", response_model=ConnectionResponse, status_code=status.HTTP_201_CREATED)
def create_connection(
    payload: ConnectionCreate,
    db: Session = Depends(get_db),
) -> Connection:
    connection = Connection(
        name=payload.name,
        target=payload.target,
        description=payload.description,
        config=payload.config,
        status="unconfigured",
    )
    db.add(connection)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Connection '{payload.name}' already exists.",
        ) from exc
    db.refresh(connection)
    return connection


@router.get("/{connection_id}", response_model=ConnectionResponse)
def get_connection(
    connection_id: str,
    db: Session = Depends(get_db),
) -> Connection:
    connection = db.get(Connection, connection_id)
    if not connection:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found.")
    return connection


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_connection(
    connection_id: str,
    db: Session = Depends(get_db),
) -> None:
    connection = db.get(Connection, connection_id)
    if not connection:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found.")
    db.delete(connection)
    db.commit()


@router.post("/{connection_id}/test", response_model=ConnectionTestResponse)
def test_connection(
    connection_id: str,
    db: Session = Depends(get_db),
) -> ConnectionTestResponse:
    connection = db.get(Connection, connection_id)
    if not connection:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found.")

    now = datetime.now(timezone.utc)
    if connection.target == "private":
        if not is_private_hypervisor_configured():
            connection.status = "unconfigured"
            connection.last_checked_at = now
            db.commit()
            return ConnectionTestResponse(
                id=connection.id,
                status="unconfigured",
                implemented=True,
                message=(
                    "Private: not configured (no Proxmox VE, libvirt/KVM, or VirtualBox SSH target set). "
                    "See docs/setup-private-hypervisor.md."
                ),
            )
        kind = get_private_provider_kind()
        try:
            provider = build_private_provider()
            resource_id = (
                f"vbox:{get_vbox_ssh_settings()['vm_name']}"
                if kind == "virtualbox"
                else connection.name
            )
            vm_status = provider.get_status(resource_id)
            ok = vm_status.state == "running"
            connection.status = "connected" if ok else "error"
            connection.last_checked_at = now
            db.commit()
            return ConnectionTestResponse(
                id=connection.id,
                status=connection.status,
                implemented=True,
                message=(
                    f"Private target ({kind}) is reachable: state={vm_status.state}"
                    + (f", endpoint={vm_status.endpoint}." if vm_status.endpoint else ".")
                ),
            )
        except Exception as exc:
            connection.status = "error"
            connection.last_checked_at = now
            db.commit()
            return ConnectionTestResponse(
                id=connection.id,
                status="error",
                implemented=True,
                message=f"Private target ({kind}) check failed: {exc}",
            )

    # AWS target
    if not is_aws_configured():
        connection.status = "unconfigured"
        connection.last_checked_at = now
        db.commit()
        return ConnectionTestResponse(
            id=connection.id,
            status="unconfigured",
            implemented=True,
            message=(
                "AWS: not configured (no IAM credentials or AWS_PROFILE set). "
                "See docs/setup-aws.md."
            ),
        )

    try:
        import boto3

        region = get_aws_region()
        sts = boto3.client("sts", region_name=region)
        ident = sts.get_caller_identity()
        arn = ident.get("Arn", "unknown")
        connection.status = "connected"
        connection.last_checked_at = now
        db.commit()
        return ConnectionTestResponse(
            id=connection.id,
            status="connected",
            implemented=True,
            message=f"AWS STS reachable in {region} as {arn}.",
        )
    except Exception as exc:
        connection.status = "error"
        connection.last_checked_at = now
        db.commit()
        return ConnectionTestResponse(
            id=connection.id,
            status="error",
            implemented=True,
            message=f"AWS connectivity check failed: {exc}",
        )
