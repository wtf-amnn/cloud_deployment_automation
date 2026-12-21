"""Phase 5 unit tests (MOCKED AWS transports/DynamoDB/Jenkins HTTP ONLY).

Every mock in this file is explicitly labeled as a mock. Zero real AWS calls or
billable resources are created here.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.providers.aws import AwsNotConfiguredError, AwsProvider
from app.providers.base import ConfirmationRequiredError, FirewallRuleSpec, ResourceStatus
from app.services.jenkins import (
    JenkinsConfig,
    build_pipeline_parameters,
    trigger_jenkins_build,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
LAMBDA_HANDLER_PATH = REPO_ROOT / "infrastructure" / "lambda" / "deployment_notifier" / "handler.py"


def _load_lambda_handler():
    spec = importlib.util.spec_from_file_location("deployment_notifier_handler", LAMBDA_HANDLER_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MockAwsTransport:
    """In-memory mock AWS transport for unit tests (NOT real EC2/SG/Lambda)."""

    def __init__(self) -> None:
        self.instances: dict[str, ResourceStatus] = {
            "i-mock1234": ResourceStatus(resource_id="i-mock1234", state="running", endpoint="http://198.51.100.10:8080")
        }
        self.sg_rules: dict[str, list[FirewallRuleSpec]] = {"sg-mock1234": []}
        self.lambda_calls: list[tuple[str, dict[str, Any]]] = []

    def get_instance_status(self, instance_id: str) -> ResourceStatus:
        return self.instances.get(instance_id, ResourceStatus(resource_id=instance_id, state="missing"))

    def start_instance(self, instance_id: str) -> ResourceStatus:
        st = ResourceStatus(resource_id=instance_id, state="running")
        self.instances[instance_id] = st
        return st

    def stop_instance(self, instance_id: str) -> ResourceStatus:
        st = ResourceStatus(resource_id=instance_id, state="stopped")
        self.instances[instance_id] = st
        return st

    def terminate_instance(self, instance_id: str) -> bool:
        return self.instances.pop(instance_id, None) is not None

    def describe_security_group_rules(self, security_group_id: str) -> list[FirewallRuleSpec]:
        return list(self.sg_rules.get(security_group_id, []))

    def apply_security_group_rule(
        self, security_group_id: str, operation: str, rule: FirewallRuleSpec
    ) -> bool:
        rules = self.sg_rules.setdefault(security_group_id, [])
        if operation == "add":
            rules.append(rule)
            return True
        if operation == "delete":
            self.sg_rules[security_group_id] = [
                r
                for r in rules
                if not (
                    r.direction == rule.direction
                    and r.protocol == rule.protocol
                    and r.port_start == rule.port_start
                    and r.source_cidr == rule.source_cidr
                )
            ]
            return True
        return False

    def invoke_lambda(self, function_name: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.lambda_calls.append((function_name, payload))
        return {
            "ok": True,
            "notification_id": "mock-notif-001",
            "table": "cda-deployment-notifications",
            "deployment_id": payload["deployment_id"],
            "status": payload["status"],
        }


class MockDynamoTable:
    """In-memory mock DynamoDB table for Lambda unit tests (NOT real AWS)."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def put_item(self, *, Item: dict[str, Any]) -> None:
        self.items.append(Item)


def test_unconfigured_aws_provider_refuses_live_calls() -> None:
    provider = AwsProvider(transport=None)
    assert provider.is_configured() is False
    with pytest.raises(AwsNotConfiguredError):
        provider.list_rules("sg-123")
    with pytest.raises(AwsNotConfiguredError):
        provider.invoke_notifier("fn", {"deployment_id": "d1", "status": "test", "message": "hi"})


def test_mock_aws_security_group_allow_only_and_gates() -> None:
    """Unit test using MockAwsTransport (NOT real AWS EC2/Security Group)."""
    provider = AwsProvider(transport=MockAwsTransport())
    assert provider.get_status("i-mock1234").state == "running"

    with pytest.raises(ConfirmationRequiredError):
        provider.delete("i-mock1234", confirmed=False)
    assert provider.delete("i-mock1234", confirmed=True) is True

    deny_rule = FirewallRuleSpec(
        rule_id=None,
        direction="inbound",
        protocol="tcp",
        port_start=22,
        port_end=22,
        source_cidr="10.0.0.0/8",
        action="deny",
    )
    with pytest.raises(ValueError, match="allow-only"):
        provider.plan_rule_change("sg-mock1234", "add", deny_rule)

    broad_ssh = FirewallRuleSpec(
        rule_id=None,
        direction="inbound",
        protocol="tcp",
        port_start=22,
        port_end=22,
        source_cidr="0.0.0.0/0",
        action="allow",
    )
    plan_ssh = provider.plan_rule_change("sg-mock1234", "add", broad_ssh)
    assert plan_ssh.requires_extra_confirmation is True
    with pytest.raises(ConfirmationRequiredError):
        provider.apply_rule_change("sg-mock1234", plan_ssh, extra_confirmed=False)

    app_rule = FirewallRuleSpec(
        rule_id=None,
        direction="inbound",
        protocol="tcp",
        port_start=8080,
        port_end=8080,
        source_cidr="203.0.113.10/32",
        action="allow",
    )
    add_plan = provider.plan_rule_change("sg-mock1234", "add", app_rule)
    res = provider.apply_rule_change("sg-mock1234", add_plan)
    assert res.applied is True
    assert res.verified is True

    del_plan = provider.plan_rule_change("sg-mock1234", "delete", app_rule)
    del_res = provider.apply_rule_change("sg-mock1234", del_plan)
    assert del_res.applied is True
    assert del_res.verified is True


def test_lambda_handler_validation_and_mock_dynamodb_write() -> None:
    """Unit test using MockDynamoTable (NOT real AWS Lambda/DynamoDB)."""
    mod = _load_lambda_handler()
    table = MockDynamoTable()

    bad = mod.lambda_handler({"deployment_id": "d1", "status": "bogus", "message": "x"}, table=table)
    assert bad["ok"] is False
    assert table.items == []

    secret_rejected = mod.lambda_handler(
        {"deployment_id": "d1", "status": "succeeded", "message": "ok", "api_key": "nope"},
        table=table,
    )
    assert secret_rejected["ok"] is False
    assert "secret" in secret_rejected["error"].lower()

    ok = mod.lambda_handler(
        {"deployment_id": "dep-1", "status": "succeeded", "message": "Deployed cleanly."},
        table=table,
    )
    assert ok["ok"] is True
    assert len(table.items) == 1
    assert table.items[0]["deployment_id"] == "dep-1"
    assert table.items[0]["status"] == "succeeded"


def test_aws_jenkins_parameter_construction_mocked() -> None:
    """Unit test using mocked httpx transport (NOT a real Jenkins server)."""
    params = build_pipeline_parameters(
        deployment_id="55555555-5555-5555-5555-555555555555",
        target="aws",
        repo_url="https://github.com/example/sample-app.git",
        repo_ref="main",
        exposure="public",
        aws_region="us-east-1",
        aws_instance_type="t3.micro",
        lambda_function_name="cda-deployment-notifier",
        ssh_admin_cidr="203.0.113.10/32",
    )
    assert params["DEPLOYMENT_TARGET"] == "aws"
    assert params["AWS_REGION"] == "us-east-1"
    assert params["AWS_INSTANCE_TYPE"] == "t3.micro"
    assert params["LAMBDA_FUNCTION_NAME"] == "cda-deployment-notifier"

    captured: dict[str, str] = {}

    def mock_handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content.decode("utf-8")
        return httpx.Response(201, headers={"Location": "http://127.0.0.1:8081/queue/item/9/"})

    with httpx.Client(transport=httpx.MockTransport(mock_handler)) as mock_client:
        res = trigger_jenkins_build(
            params,
            config=JenkinsConfig("http://127.0.0.1:8081", "cloud-deploy-pipeline", None, None),
            http_client=mock_client,
        )
    assert res["triggered"] is True
    assert "AWS_INSTANCE_TYPE=t3.micro" in captured["body"]


def test_api_aws_unconfigured_and_mocked_lambda_and_sg_flows(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """API test using mocked AwsProvider (NOT real AWS)."""
    ps = client.get("/api/v1/providers/status").json()
    assert ps["aws"]["configured"] is False
    assert ps["aws"]["label"] == "AWS: not configured"

    dep = client.post(
        "/api/v1/deployments",
        json={
            "app_name": "sample-app",
            "repo_url": "https://github.com/example/sample-app.git",
            "repo_ref": "main",
            "target": "aws",
            "config": {"app_port": 8080, "exposure": "internal"},
        },
    ).json()

    assert client.post(f"/api/v1/deployments/{dep['id']}/trigger").status_code == 503
    assert (
        client.post(f"/api/v1/deployments/{dep['id']}/destroy", json={"confirmed": True}).status_code
        == 503
    )

    # AWS deny rule rejected on /plan as well as POST
    deny_plan = client.post(
        f"/api/v1/deployments/{dep['id']}/firewall-rules/plan",
        json={
            "operation": "add",
            "direction": "inbound",
            "protocol": "tcp",
            "port_start": 22,
            "source_cidr": "10.0.0.0/8",
            "action": "deny",
        },
    )
    assert deny_plan.status_code == 422
    assert "allow-only" in deny_plan.text

    # Swap in mocked AwsProvider to verify /lambda/invoke, /invocations, and SG /apply + /verify
    mock_aws = AwsProvider(transport=MockAwsTransport(), region="us-east-1")
    monkeypatch.setattr("app.api.lambda_routes.build_aws_provider", lambda: mock_aws)
    monkeypatch.setattr("app.api.firewall.build_aws_provider", lambda: mock_aws)

    inv = client.post(
        "/api/v1/lambda/invoke",
        json={
            "deployment_id": dep["id"],
            "function_name": "cda-deployment-notifier",
            "payload": {"status": "test", "message": "Mocked test invocation"},
        },
    )
    assert inv.status_code == 201
    assert inv.json()["status"] == "succeeded"

    inv_list = client.get(f"/api/v1/lambda/invocations?deployment_id={dep['id']}").json()
    assert len(inv_list) == 1

    sg_rule = client.post(
        f"/api/v1/deployments/{dep['id']}/firewall-rules",
        json={
            "direction": "inbound",
            "protocol": "tcp",
            "port_start": 8080,
            "source_cidr": "203.0.113.10/32",
            "action": "allow",
        },
    ).json()
    sg_apply = client.post(
        f"/api/v1/deployments/{dep['id']}/firewall-rules/apply",
        json={
            "operation": "add",
            "rule_id": sg_rule["id"],
            "direction": "inbound",
            "protocol": "tcp",
            "port_start": 8080,
            "source_cidr": "203.0.113.10/32",
            "action": "allow",
        },
    )
    assert sg_apply.status_code == 200
    assert sg_apply.json()["applied"] is True
    assert sg_apply.json()["verified"] is True
    assert sg_apply.json()["provider_kind"] == "aws"

    # Broad SSH must be blocked without extra confirmation
    ssh_block = client.post(
        f"/api/v1/deployments/{dep['id']}/firewall-rules/apply",
        json={
            "operation": "add",
            "direction": "inbound",
            "protocol": "tcp",
            "port_start": 22,
            "source_cidr": "0.0.0.0/0",
            "action": "allow",
            "extra_confirmed": False,
        },
    )
    assert ssh_block.status_code == 400

    # Omitting function_name must fall back to configured default cda-deployment-notifier
    inv_default = client.post(
        "/api/v1/lambda/invoke",
        json={
            "deployment_id": dep["id"],
            "payload": {"status": "test", "message": "Default fn test"},
        },
    )
    assert inv_default.status_code == 201
    assert inv_default.json()["function_name"] == "cda-deployment-notifier"


def test_boto3_aws_transport_unit_mocked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unit test Boto3AwsTransport against a mocked boto3.client (NOT real AWS)."""
    import io
    import json
    import sys
    import types

    from app.providers.aws.adapter import Boto3AwsTransport

    calls: list[tuple[str, dict[str, Any]]] = []

    class FakeEc2Client:
        def describe_security_group_rules(self, **kwargs):
            calls.append(("describe_security_group_rules", kwargs))
            return {
                "SecurityGroupRules": [
                    {
                        "SecurityGroupRuleId": "sgr-mock001",
                        "IsEgress": False,
                        "IpProtocol": "tcp",
                        "FromPort": 8080,
                        "ToPort": 8080,
                        "CidrIpv4": "203.0.113.10/32",
                        "Description": "app",
                    }
                ]
            }

        def authorize_security_group_ingress(self, **kwargs):
            calls.append(("authorize_security_group_ingress", kwargs))

        def revoke_security_group_ingress(self, **kwargs):
            calls.append(("revoke_security_group_ingress", kwargs))

        def modify_security_group_rules(self, **kwargs):
            calls.append(("modify_security_group_rules", kwargs))

    class FakeLambdaClient:
        def invoke(self, **kwargs):
            calls.append(("lambda_invoke", kwargs))
            body = json.dumps({"ok": True, "notification_id": "mock-n1"}).encode("utf-8")
            return {"Payload": io.BytesIO(body)}

    fake_boto3 = types.ModuleType("boto3")

    def fake_client(service_name: str, region_name: str | None = None):
        assert region_name == "us-east-1"
        if service_name == "ec2":
            return FakeEc2Client()
        if service_name == "lambda":
            return FakeLambdaClient()
        raise AssertionError(f"Unexpected service {service_name}")

    fake_boto3.client = fake_client  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)

    transport = Boto3AwsTransport(region="us-east-1")
    rules = transport.describe_security_group_rules("sg-mock001")
    assert len(rules) == 1
    assert rules[0].rule_id == "sgr-mock001"
    assert rules[0].action == "allow"

    spec = FirewallRuleSpec(
        rule_id="sgr-mock001",
        direction="inbound",
        protocol="tcp",
        port_start=8080,
        port_end=8080,
        source_cidr="203.0.113.10/32",
        action="allow",
        description="app",
    )
    assert transport.apply_security_group_rule("sg-mock001", "add", spec) is True
    assert transport.apply_security_group_rule("sg-mock001", "update", spec) is True
    assert transport.apply_security_group_rule("sg-mock001", "delete", spec) is True

    resp = transport.invoke_lambda(
        "cda-deployment-notifier",
        {"deployment_id": "d1", "status": "test", "message": "hi"},
    )
    assert resp["ok"] is True
    names = [c[0] for c in calls]
    assert names == [
        "describe_security_group_rules",
        "authorize_security_group_ingress",
        "modify_security_group_rules",
        "revoke_security_group_ingress",
        "lambda_invoke",
    ]


def test_jenkins_params_rejects_private_key_material() -> None:
    with pytest.raises(ValueError, match="public key"):
        build_pipeline_parameters(
            deployment_id="55555555-5555-5555-5555-555555555555",
            target="aws",
            repo_url="https://github.com/example/sample-app.git",
            repo_ref="main",
            ssh_public_key="-----BEGIN OPENSSH PRIVATE KEY-----",
        )
