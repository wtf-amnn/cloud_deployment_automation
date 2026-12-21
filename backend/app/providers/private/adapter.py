"""Private hypervisor adapter implementing InfrastructureProvider.

When no real Proxmox VE or libvirt/KVM host is configured (transport is None),
`is_configured()` returns False and every live infrastructure call raises
`PrivateHypervisorNotConfiguredError`. Unit tests inject a clearly-labeled
mock transport to verify lifecycle logic and firewall plan -> apply -> verify.
"""

from typing import Protocol

from app.providers.base import (
    ConfirmationRequiredError,
    FirewallApplyResult,
    FirewallPlan,
    FirewallRuleSpec,
    InfrastructureProvider,
    ResourceStatus,
    VmSpec,
)

SENSITIVE_PORTS = {22, 3389, 3306, 5432, 6379, 27017, 1433}
BROAD_CIDRS = {"0.0.0.0/0", "::/0"}


class PrivateHypervisorNotConfiguredError(RuntimeError):
    """Raised when a live private hypervisor action is attempted with no backend host."""


class PrivateHypervisorTransport(Protocol):
    """Injectable transport interface for hypervisor API + guest UFW firewall calls."""

    def create_vm(self, spec: VmSpec) -> ResourceStatus: ...
    def fetch_vm_status(self, resource_id: str) -> ResourceStatus: ...
    def start_vm(self, resource_id: str) -> ResourceStatus: ...
    def stop_vm(self, resource_id: str) -> ResourceStatus: ...
    def delete_vm(self, resource_id: str) -> bool: ...
    def fetch_ufw_rules(self, resource_id: str) -> list[FirewallRuleSpec]: ...
    def apply_ufw_rule(
        self, resource_id: str, operation: str, rule: FirewallRuleSpec
    ) -> bool: ...


def _rule_fingerprint(rule: FirewallRuleSpec) -> tuple:
    return (
        rule.direction,
        rule.protocol,
        rule.port_start,
        rule.port_end,
        rule.source_cidr,
        rule.action,
    )


def _rule_touches_sensitive_port(rule: FirewallRuleSpec) -> list[int]:
    if rule.protocol == "icmp" or rule.port_start is None:
        return []
    end = rule.port_end if rule.port_end is not None else rule.port_start
    return sorted(port for port in SENSITIVE_PORTS if rule.port_start <= port <= end)


class PrivateHypervisorProvider(InfrastructureProvider):
    """Adapter for a single private target (Proxmox VE/libvirt preferred, or VirtualBox)."""

    target_name = "private"

    def __init__(
        self,
        transport: PrivateHypervisorTransport | None = None,
        *,
        provider_kind: str | None = None,
    ) -> None:
        self._transport = transport
        self.provider_kind = provider_kind

    def is_configured(self) -> bool:
        return self._transport is not None

    def _require_transport(self) -> PrivateHypervisorTransport:
        if self._transport is None:
            raise PrivateHypervisorNotConfiguredError(
                "Private hypervisor is not configured (no Proxmox VE or libvirt/KVM host "
                "is available). See docs/setup-private-hypervisor.md."
            )
        return self._transport

    def provision_vm(self, spec: VmSpec) -> ResourceStatus:
        transport = self._require_transport()
        return transport.create_vm(spec)

    def get_status(self, resource_id: str) -> ResourceStatus:
        transport = self._require_transport()
        return transport.fetch_vm_status(resource_id)

    def start(self, resource_id: str) -> ResourceStatus:
        transport = self._require_transport()
        return transport.start_vm(resource_id)

    def stop(self, resource_id: str) -> ResourceStatus:
        transport = self._require_transport()
        return transport.stop_vm(resource_id)

    def delete(self, resource_id: str, *, confirmed: bool = False) -> bool:
        if not confirmed:
            raise ConfirmationRequiredError(
                "Deleting a private VM requires explicit confirmation (confirmed=True)."
            )
        transport = self._require_transport()
        return transport.delete_vm(resource_id)

    def list_rules(self, resource_id: str) -> list[FirewallRuleSpec]:
        transport = self._require_transport()
        return transport.fetch_ufw_rules(resource_id)

    def plan_rule_change(
        self,
        resource_id: str,
        operation: str,
        rule: FirewallRuleSpec,
    ) -> FirewallPlan:
        if operation not in ("add", "update", "delete"):
            raise ValueError(f"Unsupported firewall operation '{operation}'.")

        warnings: list[str] = []
        requires_extra = False

        sensitive_hits = _rule_touches_sensitive_port(rule)
        if operation in ("add", "update") and rule.direction == "inbound" and rule.action == "allow":
            if rule.source_cidr in BROAD_CIDRS and sensitive_hits:
                requires_extra = True
                warnings.append(
                    f"Broad inbound allow ({rule.source_cidr}) exposes sensitive port(s) "
                    f"{sensitive_hits}. Explicit extra confirmation is required."
                )
            elif rule.source_cidr in BROAD_CIDRS:
                warnings.append(
                    f"Rule allows inbound traffic from {rule.source_cidr} (publicly reachable)."
                )
            elif 22 in sensitive_hits and operation == "delete":
                requires_extra = True

        if operation == "delete" and 22 in sensitive_hits:
            requires_extra = True
            warnings.append(
                "Deleting an SSH (port 22) rule may lock out management access. "
                "Explicit extra confirmation is required."
            )

        port_desc = (
            "all"
            if rule.port_start is None
            else (
                str(rule.port_start)
                if rule.port_end in (None, rule.port_start)
                else f"{rule.port_start}-{rule.port_end}"
            )
        )
        summary = (
            f"{operation.upper()} UFW rule on {resource_id}: "
            f"{rule.direction} {rule.action} {rule.protocol} port {port_desc} "
            f"from {rule.source_cidr}"
        )
        return FirewallPlan(
            operation=operation,
            rule=rule,
            summary=summary,
            requires_extra_confirmation=requires_extra,
            warnings=warnings,
        )

    def apply_rule_change(
        self,
        resource_id: str,
        plan: FirewallPlan,
        *,
        extra_confirmed: bool = False,
    ) -> FirewallApplyResult:
        if plan.requires_extra_confirmation and not extra_confirmed:
            raise ConfirmationRequiredError(
                "This firewall change requires explicit extra confirmation: "
                + " ".join(plan.warnings)
            )
        transport = self._require_transport()
        ok = transport.apply_ufw_rule(resource_id, plan.operation, plan.rule)
        if not ok:
            return FirewallApplyResult(
                applied=False,
                verified=False,
                message=f"Host firewall rejected change: {plan.summary}",
                observed_rules=transport.fetch_ufw_rules(resource_id),
            )

        observed = transport.fetch_ufw_rules(resource_id)
        target_fp = _rule_fingerprint(plan.rule)
        observed_fps = {_rule_fingerprint(r) for r in observed}
        if plan.operation == "delete":
            verified = target_fp not in observed_fps
        else:
            verified = target_fp in observed_fps

        return FirewallApplyResult(
            applied=True,
            verified=verified,
            message=(
                f"Applied and verified: {plan.summary}"
                if verified
                else f"Applied, but verification mismatch on host firewall: {plan.summary}"
            ),
            observed_rules=observed,
        )

    def verify_rules(
        self,
        resource_id: str,
        expected_rules: list[FirewallRuleSpec],
    ) -> FirewallApplyResult:
        transport = self._require_transport()
        observed = transport.fetch_ufw_rules(resource_id)
        expected_fps = {_rule_fingerprint(r) for r in expected_rules}
        observed_fps = {_rule_fingerprint(r) for r in observed}
        missing = expected_fps - observed_fps
        verified = len(missing) == 0
        return FirewallApplyResult(
            applied=True,
            verified=verified,
            message=(
                "All expected UFW rules match the host firewall."
                if verified
                else f"Verification mismatch: {len(missing)} expected rule(s) missing from host."
            ),
            observed_rules=observed,
        )
