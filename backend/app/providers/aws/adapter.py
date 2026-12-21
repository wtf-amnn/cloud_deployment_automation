"""AWS EC2, Security Group, and Lambda adapter implementing InfrastructureProvider.

IMPORTANT (per agent.md section 3):
- AWS Security Groups are stateful and ALLOW-ONLY (no explicit deny rules).
  Attempting to add a 'deny' rule raises ValueError directing the caller to
  use a Network ACL if explicit deny is genuinely required.
- Broad inbound rules (0.0.0.0/0, ::/0) on sensitive ports require explicit
  extra confirmation (`extra_confirmed=True`).
- Deleting any EC2 resource requires explicit confirmation (`confirmed=True`).
- Real AWS calls use `boto3` lazily inside `Boto3AwsTransport`. Unit tests
  inject a clearly-labeled mock transport (never fake live results).
"""

from __future__ import annotations

import json
from typing import Any, Protocol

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


class AwsNotConfiguredError(RuntimeError):
    """Raised when a live AWS call is attempted with no AWS credentials/config."""


class AwsTransport(Protocol):
    """Injectable transport contract for EC2, Security Groups, and Lambda."""

    def get_instance_status(self, instance_id: str) -> ResourceStatus: ...
    def start_instance(self, instance_id: str) -> ResourceStatus: ...
    def stop_instance(self, instance_id: str) -> ResourceStatus: ...
    def terminate_instance(self, instance_id: str) -> bool: ...
    def describe_security_group_rules(self, security_group_id: str) -> list[FirewallRuleSpec]: ...
    def apply_security_group_rule(
        self, security_group_id: str, operation: str, rule: FirewallRuleSpec
    ) -> bool: ...
    def invoke_lambda(self, function_name: str, payload: dict[str, Any]) -> dict[str, Any]: ...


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


class Boto3AwsTransport:
    """Real AWS SDK (boto3) transport with lazy client creation."""

    def __init__(self, *, region: str) -> None:
        self.region = region

    def _ec2(self):
        import boto3  # type: ignore[import-untyped]

        return boto3.client("ec2", region_name=self.region)

    def _lambda(self):
        import boto3  # type: ignore[import-untyped]

        return boto3.client("lambda", region_name=self.region)

    def get_instance_status(self, instance_id: str) -> ResourceStatus:
        resp = self._ec2().describe_instances(InstanceIds=[instance_id])
        reservations = resp.get("Reservations", [])
        if not reservations or not reservations[0].get("Instances"):
            return ResourceStatus(resource_id=instance_id, state="missing")
        inst = reservations[0]["Instances"][0]
        state = inst.get("State", {}).get("Name", "unknown")
        pub_ip = inst.get("PublicIpAddress")
        return ResourceStatus(
            resource_id=instance_id,
            state=state,
            endpoint=f"http://{pub_ip}:8080" if pub_ip else None,
            details={
                "provider": "aws",
                "region": self.region,
                "instance_type": inst.get("InstanceType"),
                "public_ip": pub_ip,
                "private_ip": inst.get("PrivateIpAddress"),
            },
        )

    def start_instance(self, instance_id: str) -> ResourceStatus:
        self._ec2().start_instances(InstanceIds=[instance_id])
        return self.get_instance_status(instance_id)

    def stop_instance(self, instance_id: str) -> ResourceStatus:
        self._ec2().stop_instances(InstanceIds=[instance_id])
        return self.get_instance_status(instance_id)

    def terminate_instance(self, instance_id: str) -> bool:
        self._ec2().terminate_instances(InstanceIds=[instance_id])
        return True

    def describe_security_group_rules(self, security_group_id: str) -> list[FirewallRuleSpec]:
        resp = self._ec2().describe_security_group_rules(
            Filters=[{"Name": "group-id", "Values": [security_group_id]}]
        )
        rules: list[FirewallRuleSpec] = []
        for raw in resp.get("SecurityGroupRules", []):
            ip_proto = str(raw.get("IpProtocol", "-1")).lower()
            if ip_proto == "icmp":
                proto = "icmp"
                port_start = None
                port_end = None
            elif ip_proto in ("tcp", "udp"):
                proto = ip_proto
                from_p = int(raw.get("FromPort", 0))
                to_p = int(raw.get("ToPort", from_p))
                port_start = from_p if from_p > 0 else None
                port_end = to_p if to_p > 0 else None
            else:
                continue

            cidr = raw.get("CidrIpv4") or raw.get("CidrIpv6") or "0.0.0.0/0"
            rules.append(
                FirewallRuleSpec(
                    rule_id=raw.get("SecurityGroupRuleId"),
                    direction="outbound" if raw.get("IsEgress") else "inbound",
                    protocol=proto,
                    port_start=port_start,
                    port_end=port_end,
                    source_cidr=str(cidr),
                    action="allow",  # AWS Security Groups are strictly allow-only
                    description=raw.get("Description"),
                )
            )
        return rules

    def _to_ip_permission(self, rule: FirewallRuleSpec) -> dict[str, Any]:
        perm: dict[str, Any] = {"IpProtocol": rule.protocol}
        if rule.protocol in ("tcp", "udp"):
            perm["FromPort"] = rule.port_start
            perm["ToPort"] = rule.port_end if rule.port_end is not None else rule.port_start
        if ":" in rule.source_cidr:
            perm["Ipv6Ranges"] = [
                {"CidrIpv6": rule.source_cidr, **({"Description": rule.description} if rule.description else {})}
            ]
        else:
            perm["IpRanges"] = [
                {"CidrIp": rule.source_cidr, **({"Description": rule.description} if rule.description else {})}
            ]
        return perm

    def apply_security_group_rule(
        self, security_group_id: str, operation: str, rule: FirewallRuleSpec
    ) -> bool:
        if rule.action == "deny":
            raise ValueError(
                "AWS Security Groups are allow-only (no explicit deny rules). "
                "Use a Network ACL if explicit deny is required."
            )
        perm = self._to_ip_permission(rule)
        ec2 = self._ec2()
        if operation == "add":
            if rule.direction == "inbound":
                ec2.authorize_security_group_ingress(GroupId=security_group_id, IpPermissions=[perm])
            else:
                ec2.authorize_security_group_egress(GroupId=security_group_id, IpPermissions=[perm])
            return True
        if operation == "delete":
            if rule.direction == "inbound":
                ec2.revoke_security_group_ingress(GroupId=security_group_id, IpPermissions=[perm])
            else:
                ec2.revoke_security_group_egress(GroupId=security_group_id, IpPermissions=[perm])
            return True
        if operation == "update":
            if not rule.rule_id or not rule.rule_id.startswith("sgr-"):
                raise ValueError(
                    "Updating an existing AWS Security Group rule requires its AWS "
                    "SecurityGroupRuleId (starting with 'sgr-')."
                )
            sg_rule_payload: dict[str, Any] = {
                "IpProtocol": rule.protocol,
            }
            if rule.protocol in ("tcp", "udp"):
                sg_rule_payload["FromPort"] = rule.port_start
                sg_rule_payload["ToPort"] = (
                    rule.port_end if rule.port_end is not None else rule.port_start
                )
            if ":" in rule.source_cidr:
                sg_rule_payload["CidrIpv6"] = rule.source_cidr
            else:
                sg_rule_payload["CidrIpv4"] = rule.source_cidr
            if rule.description:
                sg_rule_payload["Description"] = rule.description
            ec2.modify_security_group_rules(
                GroupId=security_group_id,
                SecurityGroupRules=[
                    {
                        "SecurityGroupRuleId": rule.rule_id,
                        "SecurityGroupRule": sg_rule_payload,
                    }
                ],
            )
            return True
        raise ValueError(f"Unsupported Security Group operation '{operation}'.")

    def invoke_lambda(self, function_name: str, payload: dict[str, Any]) -> dict[str, Any]:
        resp = self._lambda().invoke(
            FunctionName=function_name,
            InvocationType="RequestResponse",
            Payload=json.dumps(payload).encode("utf-8"),
        )
        raw_body = resp["Payload"].read().decode("utf-8")
        return json.loads(raw_body) if raw_body else {}


class AwsProvider(InfrastructureProvider):
    """Adapter for AWS EC2, allow-only Security Groups, and Lambda notifier."""

    target_name = "aws"

    def __init__(
        self,
        transport: AwsTransport | None = None,
        *,
        region: str = "us-east-1",
    ) -> None:
        self._transport = transport
        self.region = region

    def is_configured(self) -> bool:
        return self._transport is not None

    def _require_transport(self) -> AwsTransport:
        if self._transport is None:
            raise AwsNotConfiguredError(
                "AWS is not configured (no IAM credentials/profile set). "
                "See docs/setup-aws.md."
            )
        return self._transport

    def provision_vm(self, spec: VmSpec) -> ResourceStatus:
        """Provisioning runs asynchronously through Terraform in Jenkins (never directly here)."""
        raise NotImplementedError(
            "AWS EC2 provisioning runs via Terraform in Jenkins (see jenkins/Jenkinsfile)."
        )

    def get_status(self, resource_id: str) -> ResourceStatus:
        return self._require_transport().get_instance_status(resource_id)

    def start(self, resource_id: str) -> ResourceStatus:
        return self._require_transport().start_instance(resource_id)

    def stop(self, resource_id: str) -> ResourceStatus:
        return self._require_transport().stop_instance(resource_id)

    def delete(self, resource_id: str, *, confirmed: bool = False) -> bool:
        if not confirmed:
            raise ConfirmationRequiredError(
                "Terminating an AWS EC2 instance requires explicit confirmation (confirmed=True)."
            )
        return self._require_transport().terminate_instance(resource_id)

    def list_rules(self, resource_id: str) -> list[FirewallRuleSpec]:
        return self._require_transport().describe_security_group_rules(resource_id)

    def plan_rule_change(
        self,
        resource_id: str,
        operation: str,
        rule: FirewallRuleSpec,
    ) -> FirewallPlan:
        if operation not in ("add", "update", "delete"):
            raise ValueError(f"Unsupported Security Group operation '{operation}'.")
        if rule.action == "deny":
            raise ValueError(
                "AWS Security Groups are allow-only (stateful, no explicit deny rules). "
                "Use 'allow' rules here; explicit deny requires a Network ACL."
            )

        warnings: list[str] = []
        requires_extra = False
        sensitive_hits = _rule_touches_sensitive_port(rule)

        if operation in ("add", "update") and rule.direction == "inbound":
            if rule.source_cidr in BROAD_CIDRS and sensitive_hits:
                requires_extra = True
                warnings.append(
                    f"Broad inbound allow ({rule.source_cidr}) exposes sensitive port(s) "
                    f"{sensitive_hits} on AWS Security Group. Explicit extra confirmation is required."
                )
            elif rule.source_cidr in BROAD_CIDRS:
                warnings.append(
                    f"Rule exposes inbound traffic publicly from {rule.source_cidr}."
                )

        if operation == "delete" and 22 in sensitive_hits:
            requires_extra = True
            warnings.append(
                "Removing SSH (port 22) ingress rule may lock out management access. "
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
            f"{operation.upper()} AWS Security Group allow rule on {resource_id}: "
            f"{rule.direction} allow {rule.protocol} port {port_desc} from {rule.source_cidr}"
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
        if plan.rule.action == "deny":
            raise ValueError(
                "AWS Security Groups are allow-only (stateful, no explicit deny rules)."
            )
        if plan.requires_extra_confirmation and not extra_confirmed:
            raise ConfirmationRequiredError(
                "This Security Group change requires explicit extra confirmation: "
                + " ".join(plan.warnings)
            )
        transport = self._require_transport()
        ok = transport.apply_security_group_rule(resource_id, plan.operation, plan.rule)
        observed = transport.describe_security_group_rules(resource_id)
        if not ok:
            return FirewallApplyResult(
                applied=False,
                verified=False,
                message=f"AWS Security Group rejected change: {plan.summary}",
                observed_rules=observed,
            )

        target_fp = _rule_fingerprint(plan.rule)
        observed_fps = {_rule_fingerprint(r) for r in observed}
        verified = (target_fp not in observed_fps) if plan.operation == "delete" else (target_fp in observed_fps)
        return FirewallApplyResult(
            applied=True,
            verified=verified,
            message=(
                f"Applied and verified on AWS Security Group: {plan.summary}"
                if verified
                else f"Applied, but Security Group verification mismatch: {plan.summary}"
            ),
            observed_rules=observed,
        )

    def verify_rules(
        self,
        resource_id: str,
        expected_rules: list[FirewallRuleSpec],
    ) -> FirewallApplyResult:
        observed = self._require_transport().describe_security_group_rules(resource_id)
        expected_fps = {_rule_fingerprint(r) for r in expected_rules}
        observed_fps = {_rule_fingerprint(r) for r in observed}
        missing = expected_fps - observed_fps
        verified = len(missing) == 0
        return FirewallApplyResult(
            applied=True,
            verified=verified,
            message=(
                "All expected Security Group rules match AWS."
                if verified
                else f"Verification mismatch: {len(missing)} expected rule(s) missing from Security Group."
            ),
            observed_rules=observed,
        )

    def invoke_notifier(self, function_name: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._require_transport().invoke_lambda(function_name, payload)
