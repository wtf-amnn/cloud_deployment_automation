"""Infrastructure provider interface contract (plan -> apply -> verify).

Concrete implementations:
- Private hypervisor target (Phase 4): Proxmox VE (preferred) or libvirt/KVM
- Public cloud target (Phase 5): AWS EC2 + Security Groups

All destructive operations (`delete`) require an explicit confirmation flag.
All firewall changes follow plan -> apply -> verify.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


class ConfirmationRequiredError(ValueError):
    """Raised when a destructive or sensitive action lacks explicit confirmation."""


@dataclass(frozen=True)
class VmSpec:
    """Non-secret specification for provisioning a target VM or instance."""

    deployment_id: str
    app_name: str
    repo_url: str
    repo_ref: str
    app_port: int = 8080
    cpu_cores: int = 2
    memory_mb: int = 2048
    ssh_admin_cidr: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ResourceStatus:
    """Observed status of a provisioned compute resource."""

    resource_id: str
    state: str  # e.g. running, stopped, missing, unknown
    endpoint: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FirewallRuleSpec:
    """Normalized firewall rule specification shared across providers."""

    rule_id: str | None
    direction: str  # inbound | outbound
    protocol: str  # tcp | udp | icmp
    port_start: int | None
    port_end: int | None
    source_cidr: str
    action: str  # allow | deny
    description: str | None = None


@dataclass(frozen=True)
class FirewallPlan:
    """Dry-run diff describing a proposed firewall change before apply."""

    operation: str  # add | update | delete
    rule: FirewallRuleSpec
    summary: str
    requires_extra_confirmation: bool = False
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class FirewallApplyResult:
    """Outcome of applying a planned firewall change."""

    applied: bool
    verified: bool
    message: str
    observed_rules: list[FirewallRuleSpec] = field(default_factory=list)


class InfrastructureProvider(ABC):
    """Abstract contract for private hypervisor and AWS infrastructure adapters."""

    target_name: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True only if real backing infrastructure is configured."""

    @abstractmethod
    def provision_vm(self, spec: VmSpec) -> ResourceStatus:
        """Provision compute resources for a deployment."""

    @abstractmethod
    def get_status(self, resource_id: str) -> ResourceStatus:
        """Fetch current live status for a provisioned resource."""

    @abstractmethod
    def start(self, resource_id: str) -> ResourceStatus:
        """Start a stopped VM or instance."""

    @abstractmethod
    def stop(self, resource_id: str) -> ResourceStatus:
        """Stop a running VM or instance."""

    @abstractmethod
    def delete(self, resource_id: str, *, confirmed: bool = False) -> bool:
        """Destroy a resource. Must refuse unless `confirmed=True`."""

    @abstractmethod
    def list_rules(self, resource_id: str) -> list[FirewallRuleSpec]:
        """Query the live firewall rules currently active on the target."""

    @abstractmethod
    def plan_rule_change(
        self,
        resource_id: str,
        operation: str,
        rule: FirewallRuleSpec,
    ) -> FirewallPlan:
        """Produce a dry-run plan and warnings for a proposed firewall change."""

    @abstractmethod
    def apply_rule_change(
        self,
        resource_id: str,
        plan: FirewallPlan,
        *,
        extra_confirmed: bool = False,
    ) -> FirewallApplyResult:
        """Apply a previously planned rule change.

        Must refuse if `plan.requires_extra_confirmation` is True and
        `extra_confirmed` is False.
        """

    @abstractmethod
    def verify_rules(
        self,
        resource_id: str,
        expected_rules: list[FirewallRuleSpec],
    ) -> FirewallApplyResult:
        """Re-query the real target firewall and verify expected rules match."""
