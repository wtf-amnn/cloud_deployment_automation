"""Firewall rule CRUD + plan/apply/verify endpoints under /api/v1/deployments/{id}/firewall-rules.

Private target supports live UFW rule list/plan/apply/verify over SSH when configured
(e.g., VirtualBox Ubuntu-Dev, honestly labeled as VirtualBox rather than Proxmox/libvirt).
AWS Security Groups arrive in Phase 5.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import (
    get_private_provider_kind,
    is_aws_configured,
    is_private_hypervisor_configured,
)
from app.core.database import get_db
from app.models import Deployment, FirewallRule
from app.providers.aws import AwsNotConfiguredError, build_aws_provider
from app.providers.base import ConfirmationRequiredError, FirewallRuleSpec
from app.providers.private import (
    PrivateHypervisorNotConfiguredError,
    PrivateHypervisorProvider,
    VirtualBoxSshError,
    build_private_provider,
)
from app.schemas.api import (
    FirewallApplyRequest,
    FirewallApplyResponse,
    FirewallPlanRequest,
    FirewallPlanResponse,
    FirewallRuleCreate,
    FirewallRuleResponse,
    FirewallRuleUpdate,
    FirewallVerifyResponse,
    ObservedFirewallRule,
)
from app.services.audit import record_event

router = APIRouter(prefix="/deployments/{deployment_id}/firewall-rules", tags=["firewall"])


def _get_deployment_or_404(db: Session, deployment_id: str) -> Deployment:
    deployment = db.get(Deployment, deployment_id)
    if not deployment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")
    return deployment


def _check_aws_allow_only(target: str, action: str) -> None:
    if target == "aws" and action == "deny":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "AWS Security Groups are allow-only (stateful, no explicit deny rules). "
                "Use 'allow' rules here; explicit deny requires a Network ACL."
            ),
        )


def _to_observed_model(rule: FirewallRuleSpec) -> ObservedFirewallRule:
    return ObservedFirewallRule(
        rule_id=rule.rule_id,
        direction=rule.direction,
        protocol=rule.protocol,
        port_start=rule.port_start,
        port_end=rule.port_end,
        source_cidr=rule.source_cidr,
        action=rule.action,
        description=rule.description,
    )


@router.post("/plan", response_model=FirewallPlanResponse)
def plan_firewall_rule_change(
    deployment_id: str,
    payload: FirewallPlanRequest,
    db: Session = Depends(get_db),
) -> FirewallPlanResponse:
    """Produce a dry-run plan and sensitive-port warnings before any apply."""
    deployment = _get_deployment_or_404(db, deployment_id)
    _check_aws_allow_only(deployment.target, payload.action)

    rule_spec = FirewallRuleSpec(
        rule_id=payload.rule_id,
        direction=payload.direction,
        protocol=payload.protocol,
        port_start=payload.port_start,
        port_end=payload.port_end if payload.port_end is not None else payload.port_start,
        source_cidr=payload.source_cidr,
        action=payload.action,
        description=payload.description,
    )
    if deployment.target == "aws":
        aws_provider = build_aws_provider()
        try:
            plan = aws_provider.plan_rule_change(
                deployment.resource_id or f"sg-{deployment.id[:8]}",
                payload.operation,
                rule_spec,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc
        aws_ok = is_aws_configured()
        return FirewallPlanResponse(
            operation=plan.operation,
            summary=plan.summary,
            requires_extra_confirmation=plan.requires_extra_confirmation,
            warnings=plan.warnings,
            provider_configured=aws_ok,
            provider_kind="aws",
            note=(
                "Plan ready — AWS Security Group apply/verify is enabled (allow-only; stateful)."
                if aws_ok
                else (
                    "Plan only — AWS is not configured (no IAM credentials/profile). "
                    "See docs/setup-aws.md."
                )
            ),
        )

    private_kind = get_private_provider_kind()
    provider = PrivateHypervisorProvider(transport=None, provider_kind=private_kind)
    plan = provider.plan_rule_change(
        deployment.resource_id or f"deployment-{deployment.id[:8]}",
        payload.operation,
        rule_spec,
    )
    configured = is_private_hypervisor_configured()
    if not configured:
        note = (
            "Plan only — private hypervisor is not configured, so apply/verify cannot "
            "run against a real guest."
        )
    elif private_kind == "virtualbox":
        note = (
            "Plan ready — VirtualBox host firewall (UFW) apply/verify is enabled over SSH "
            "(honestly labeled as VirtualBox, not Proxmox/libvirt)."
        )
    else:
        note = "Plan ready — private target apply/verify is enabled."
    return FirewallPlanResponse(
        operation=plan.operation,
        summary=plan.summary,
        requires_extra_confirmation=plan.requires_extra_confirmation,
        warnings=plan.warnings,
        provider_configured=configured,
        provider_kind=private_kind,
        note=note,
    )


def _select_provider_for_deployment(deployment: Deployment):
    if deployment.target == "aws":
        return build_aws_provider(), "aws"
    provider = build_private_provider()
    return provider, provider.provider_kind


@router.get("/live", response_model=list[ObservedFirewallRule])
def list_live_firewall_rules(
    deployment_id: str,
    db: Session = Depends(get_db),
) -> list[ObservedFirewallRule]:
    """Query live firewall rules directly from the configured private host or AWS Security Group."""
    deployment = _get_deployment_or_404(db, deployment_id)
    provider, _kind = _select_provider_for_deployment(deployment)
    resource_id = deployment.resource_id or f"deployment-{deployment.id[:8]}"
    try:
        observed = provider.list_rules(resource_id)
    except (PrivateHypervisorNotConfiguredError, AwsNotConfiguredError) as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except (VirtualBoxSshError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    return [_to_observed_model(r) for r in observed]


@router.post("/apply", response_model=FirewallApplyResponse)
def apply_firewall_rule_change(
    deployment_id: str,
    payload: FirewallApplyRequest,
    db: Session = Depends(get_db),
) -> FirewallApplyResponse:
    """Run plan -> apply -> verify against the real host firewall or AWS Security Group."""
    deployment = _get_deployment_or_404(db, deployment_id)
    _check_aws_allow_only(deployment.target, payload.action)

    rule_spec = FirewallRuleSpec(
        rule_id=payload.rule_id,
        direction=payload.direction,
        protocol=payload.protocol,
        port_start=payload.port_start,
        port_end=payload.port_end if payload.port_end is not None else payload.port_start,
        source_cidr=payload.source_cidr,
        action=payload.action,
        description=payload.description,
    )
    provider, provider_kind = _select_provider_for_deployment(deployment)
    resource_id = deployment.resource_id or f"deployment-{deployment.id[:8]}"
    try:
        plan = provider.plan_rule_change(resource_id, payload.operation, rule_spec)
        result = provider.apply_rule_change(
            resource_id, plan, extra_confirmed=payload.extra_confirmed
        )
    except ConfirmationRequiredError as exc:
        record_event(
            db,
            deployment.id,
            "firewall_apply_blocked",
            str(exc),
            details={"operation": payload.operation, "source_cidr": payload.source_cidr},
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except (PrivateHypervisorNotConfiguredError, AwsNotConfiguredError) as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except (VirtualBoxSshError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    if payload.rule_id:
        db_rule = db.get(FirewallRule, payload.rule_id)
        if db_rule and db_rule.deployment_id == deployment.id:
            if not result.applied:
                db_rule.applied_state = "failed"
            elif result.verified:
                db_rule.applied_state = "verified"
            else:
                db_rule.applied_state = "applied_mismatch"

    record_event(
        db,
        deployment.id,
        "firewall_rule_applied" if result.applied else "firewall_rule_apply_failed",
        result.message,
        details={
            "operation": payload.operation,
            "provider_kind": provider_kind,
            "verified": result.verified,
            "rule_id": payload.rule_id,
        },
    )
    db.commit()
    return FirewallApplyResponse(
        applied=result.applied,
        verified=result.verified,
        message=result.message,
        requires_extra_confirmation=plan.requires_extra_confirmation,
        warnings=plan.warnings,
        provider_kind=provider_kind,
        observed_rules=[_to_observed_model(r) for r in result.observed_rules],
    )


@router.post("/verify", response_model=FirewallVerifyResponse)
def verify_firewall_rules(
    deployment_id: str,
    db: Session = Depends(get_db),
) -> FirewallVerifyResponse:
    """Re-query live firewall / Security Group rules and verify saved DB rules match reality."""
    deployment = _get_deployment_or_404(db, deployment_id)

    stmt = select(FirewallRule).where(FirewallRule.deployment_id == deployment_id)
    saved = list(db.scalars(stmt).all())
    expected = [
        FirewallRuleSpec(
            rule_id=r.id,
            direction=r.direction,
            protocol=r.protocol,
            port_start=r.port_start,
            port_end=r.port_end,
            source_cidr=r.source_cidr,
            action=r.action,
            description=r.description,
        )
        for r in saved
    ]
    provider, provider_kind = _select_provider_for_deployment(deployment)
    resource_id = deployment.resource_id or f"deployment-{deployment.id[:8]}"
    try:
        result = provider.verify_rules(resource_id, expected)
    except (PrivateHypervisorNotConfiguredError, AwsNotConfiguredError) as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except (VirtualBoxSshError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    observed_fps = {
        (r.direction, r.protocol, r.port_start, r.port_end, r.source_cidr, r.action)
        for r in result.observed_rules
    }
    for db_rule in saved:
        fp = (
            db_rule.direction,
            db_rule.protocol,
            db_rule.port_start,
            db_rule.port_end,
            db_rule.source_cidr,
            db_rule.action,
        )
        db_rule.applied_state = "verified" if fp in observed_fps else "pending_apply"

    record_event(
        db,
        deployment.id,
        "firewall_rules_verified",
        result.message,
        details={"provider_kind": provider_kind, "verified": result.verified},
    )
    db.commit()
    return FirewallVerifyResponse(
        verified=result.verified,
        message=result.message,
        provider_kind=provider_kind,
        observed_rules=[_to_observed_model(r) for r in result.observed_rules],
    )


@router.get("", response_model=list[FirewallRuleResponse])
def list_firewall_rules(
    deployment_id: str,
    db: Session = Depends(get_db),
) -> list[FirewallRule]:
    _get_deployment_or_404(db, deployment_id)
    stmt = (
        select(FirewallRule)
        .where(FirewallRule.deployment_id == deployment_id)
        .order_by(FirewallRule.created_at.asc())
    )
    return list(db.scalars(stmt).all())


@router.post("", response_model=FirewallRuleResponse, status_code=status.HTTP_201_CREATED)
def create_firewall_rule(
    deployment_id: str,
    payload: FirewallRuleCreate,
    db: Session = Depends(get_db),
) -> FirewallRule:
    deployment = _get_deployment_or_404(db, deployment_id)
    _check_aws_allow_only(deployment.target, payload.action)

    rule = FirewallRule(
        deployment_id=deployment.id,
        direction=payload.direction,
        protocol=payload.protocol,
        port_start=payload.port_start,
        port_end=payload.port_end,
        source_cidr=payload.source_cidr,
        action=payload.action,
        description=payload.description,
        applied_state="pending_apply",
    )
    db.add(rule)
    db.flush()

    record_event(
        db,
        deployment.id,
        "firewall_rule_added",
        (
            f"Added {rule.direction} {rule.action} {rule.protocol} "
            f"{rule.port_start or 'all'}-{rule.port_end or 'all'} from {rule.source_cidr} "
            "(not yet applied to any provider)."
        ),
        details={"rule_id": rule.id},
    )
    db.commit()
    db.refresh(rule)
    return rule


@router.patch("/{rule_id}", response_model=FirewallRuleResponse)
def update_firewall_rule(
    deployment_id: str,
    rule_id: str,
    payload: FirewallRuleUpdate,
    db: Session = Depends(get_db),
) -> FirewallRule:
    deployment = _get_deployment_or_404(db, deployment_id)
    rule = db.get(FirewallRule, rule_id)
    if not rule or rule.deployment_id != deployment.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Firewall rule not found.")

    updates = payload.model_dump(exclude_unset=True)
    new_protocol = updates.get("protocol", rule.protocol)
    new_port_start = updates.get("port_start", rule.port_start)
    new_port_end = updates.get("port_end", rule.port_end)
    new_action = updates.get("action", rule.action)

    _check_aws_allow_only(deployment.target, new_action)

    if new_protocol == "icmp":
        if "port_start" in updates and updates["port_start"] is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="ICMP rules must not specify port_start or port_end.",
            )
        if "port_end" in updates and updates["port_end"] is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="ICMP rules must not specify port_start or port_end.",
            )
        new_port_start = None
        new_port_end = None
    else:
        if new_port_start is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"port_start is required for protocol '{new_protocol}'.",
            )
        if new_port_end is None:
            new_port_end = new_port_start
        if new_port_end < new_port_start:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="port_end must be greater than or equal to port_start.",
            )

    for field in ("direction", "protocol", "source_cidr", "action", "description"):
        if field in updates:
            setattr(rule, field, updates[field])
    rule.port_start = new_port_start
    rule.port_end = new_port_end
    rule.applied_state = "pending_apply"

    record_event(
        db,
        deployment.id,
        "firewall_rule_updated",
        f"Updated firewall rule {rule.id} (not yet applied to any provider).",
        details={"rule_id": rule.id, "updated_fields": sorted(updates.keys())},
    )
    db.commit()
    db.refresh(rule)
    return rule


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_firewall_rule(
    deployment_id: str,
    rule_id: str,
    db: Session = Depends(get_db),
) -> None:
    deployment = _get_deployment_or_404(db, deployment_id)
    rule = db.get(FirewallRule, rule_id)
    if not rule or rule.deployment_id != deployment.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Firewall rule not found.")

    rule_summary = f"{rule.direction} {rule.action} {rule.protocol} {rule.source_cidr}"
    db.delete(rule)
    record_event(
        db,
        deployment.id,
        "firewall_rule_deleted",
        f"Deleted firewall rule ({rule_summary}) from database.",
        details={"rule_id": rule_id},
    )
    db.commit()
