"""Connection metadata endpoints (no secrets stored, test endpoint stubbed until Phase 4+)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import Connection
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
    phase_note = "Phase 4" if connection.target == "private" else "Phase 5"
    return ConnectionTestResponse(
        id=connection.id,
        status="unconfigured",
        implemented=False,
        message=(
            f"Provider connectivity testing for '{connection.target}' is not yet implemented "
            f"(scheduled for {phase_note})."
        ),
    )
