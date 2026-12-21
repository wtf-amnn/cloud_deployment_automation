"""Audit event recording helper."""

from typing import Any

from sqlalchemy.orm import Session

from app.models import DeploymentEvent


def record_event(
    db: Session,
    deployment_id: str,
    event_type: str,
    message: str,
    *,
    from_status: str | None = None,
    to_status: str | None = None,
    details: dict[str, Any] | None = None,
) -> DeploymentEvent:
    """Stage a DeploymentEvent audit record on the current database handle."""
    event_row = DeploymentEvent(
        deployment_id=deployment_id,
        event_type=event_type,
        from_status=from_status,
        to_status=to_status,
        message=message,
        details=details or {},
    )
    db.add(event_row)
    return event_row
