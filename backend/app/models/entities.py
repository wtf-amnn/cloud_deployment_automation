"""Database models for deployments, audit events, firewall rules, connections, and Lambda invocations.

All primary keys are UUID strings. All timestamps are stored in UTC.
No user/account/credential models exist because this is a local-only tool with no authentication.
"""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid4())


class Connection(Base):
    """Non-secret metadata describing a deployment target connection."""

    __tablename__ = "connections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    target: Mapped[str] = mapped_column(String(20), nullable=False)  # private | aws
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="unconfigured")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    deployments: Mapped[list["Deployment"]] = relationship(back_populates="connection")


class Deployment(Base):
    """A deployment record targeting either the private hypervisor or AWS EC2."""

    __tablename__ = "deployments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    app_name: Mapped[str] = mapped_column(String(120), nullable=False)
    repo_url: Mapped[str] = mapped_column(String(500), nullable=False)
    repo_ref: Mapped[str] = mapped_column(String(120), nullable=False, default="main")
    target: Mapped[str] = mapped_column(String(20), nullable=False)  # private | aws
    connection_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("connections.id", ondelete="SET NULL"), nullable=True
    )
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    jenkins_build_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    jenkins_build_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    resource_endpoint: Mapped[str | None] = mapped_column(String(500), nullable=True)
    logs: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    connection: Mapped[Connection | None] = relationship(back_populates="deployments")
    events: Mapped[list["DeploymentEvent"]] = relationship(
        back_populates="deployment",
        cascade="all, delete-orphan",
        order_by="DeploymentEvent.created_at",
    )
    firewall_rules: Mapped[list["FirewallRule"]] = relationship(
        back_populates="deployment",
        cascade="all, delete-orphan",
        order_by="FirewallRule.created_at",
    )
    lambda_invocations: Mapped[list["LambdaInvocation"]] = relationship(back_populates="deployment")


class DeploymentEvent(Base):
    """Append-only audit trail event for a deployment."""

    __tablename__ = "deployment_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    deployment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    deployment: Mapped[Deployment] = relationship(back_populates="events")


class FirewallRule(Base):
    """Desired firewall rule record linked to a deployment (applied in Phases 4-5)."""

    __tablename__ = "firewall_rules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    deployment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    direction: Mapped[str] = mapped_column(String(16), nullable=False, default="inbound")  # inbound | outbound
    protocol: Mapped[str] = mapped_column(String(10), nullable=False)  # tcp | udp | icmp
    port_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    port_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_cidr: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(10), nullable=False, default="allow")  # allow | deny
    description: Mapped[str | None] = mapped_column(String(300), nullable=True)
    applied_state: Mapped[str] = mapped_column(String(30), nullable=False, default="pending_apply")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    deployment: Mapped[Deployment] = relationship(back_populates="firewall_rules")


class LambdaInvocation(Base):
    """Record of an AWS Lambda notifier invocation (populated from Phase 5)."""

    __tablename__ = "lambda_invocations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    deployment_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("deployments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    function_name: Mapped[str] = mapped_column(String(120), nullable=False, default="deployment-notifier")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    response_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    invoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    deployment: Mapped[Deployment | None] = relationship(back_populates="lambda_invocations")
