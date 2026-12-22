"""Phase 4 unit tests (MOCKED transports/HTTP only — NOT real hypervisor tests).

Every mock in this module is explicitly labeled as a mock.
"""

from fastapi.testclient import TestClient
import httpx
import pytest

from app.providers.base import (
    ConfirmationRequiredError,
    FirewallRuleSpec,
    ResourceStatus,
    VmSpec,
)
from app.providers.private import (
    PrivateHypervisorNotConfiguredError,
    PrivateHypervisorProvider,
)
from app.services.jenkins import (
    JenkinsConfig,
    JenkinsNotConfiguredError,
    build_pipeline_parameters,
    trigger_jenkins_build,
)


class MockPrivateTransport:
    """In-memory mock transport for unit testing PrivateHypervisorProvider."""

    def __init__(self) -> None:
        self.vms: dict[str, ResourceStatus] = {}
        self.rules: dict[str, list[FirewallRuleSpec]] = {}

    def create_vm(self, spec: VmSpec) -> ResourceStatus:
        res = ResourceStatus(
            resource_id=f"mock-vm-{spec.deployment_id[:8]}",
            state="running",
            endpoint=f"http://192.0.2.10:{spec.app_port}",
        )
        self.vms[res.resource_id] = res
        self.rules[res.resource_id] = []
        return res

    def fetch_vm_status(self, resource_id: str) -> ResourceStatus:
        return self.vms.get(
            resource_id, ResourceStatus(resource_id=resource_id, state="missing")
        )

    def start_vm(self, resource_id: str) -> ResourceStatus:
        updated = ResourceStatus(resource_id=resource_id, state="running")
        self.vms[resource_id] = updated
        return updated

    def stop_vm(self, resource_id: str) -> ResourceStatus:
        updated = ResourceStatus(resource_id=resource_id, state="stopped")
        self.vms[resource_id] = updated
        return updated

    def delete_vm(self, resource_id: str) -> bool:
        return self.vms.pop(resource_id, None) is not None

    def fetch_ufw_rules(self, resource_id: str) -> list[FirewallRuleSpec]:
        return list(self.rules.get(resource_id, []))

    def apply_ufw_rule(
        self, resource_id: str, operation: str, rule: FirewallRuleSpec
    ) -> bool:
        current = self.rules.setdefault(resource_id, [])
        if operation == "add":
            current.append(rule)
            return True
        if operation == "delete":
            self.rules[resource_id] = [
                r
                for r in current
                if not (
                    r.direction == rule.direction
                    and r.protocol == rule.protocol
                    and r.port_start == rule.port_start
                    and r.source_cidr == rule.source_cidr
                )
            ]
            return True
        if operation == "update":
            current.append(rule)
            return True
        return False


def test_unconfigured_private_provider_refuses_live_calls() -> None:
    provider = PrivateHypervisorProvider(transport=None)
    assert provider.is_configured() is False

    spec = VmSpec(
        deployment_id="11111111-1111-1111-1111-111111111111",
        app_name="sample-app",
        repo_url="https://github.com/example/sample-app.git",
        repo_ref="main",
    )
    with pytest.raises(PrivateHypervisorNotConfiguredError):
        provider.provision_vm(spec)
    with pytest.raises(PrivateHypervisorNotConfiguredError):
        provider.list_rules("vm-1")


def test_mock_private_provider_lifecycle_and_delete_gate() -> None:
    """Unit test using MockPrivateTransport (NOT a real hypervisor test)."""
    provider = PrivateHypervisorProvider(transport=MockPrivateTransport())
    assert provider.is_configured() is True

    spec = VmSpec(
        deployment_id="22222222-2222-2222-2222-222222222222",
        app_name="sample-app",
        repo_url="https://github.com/example/sample-app.git",
        repo_ref="main",
    )
    vm = provider.provision_vm(spec)
    assert vm.state == "running"
    assert provider.get_status(vm.resource_id).state == "running"
    assert provider.stop(vm.resource_id).state == "stopped"
    assert provider.start(vm.resource_id).state == "running"

    with pytest.raises(ConfirmationRequiredError):
        provider.delete(vm.resource_id, confirmed=False)

    assert provider.delete(vm.resource_id, confirmed=True) is True
    assert provider.get_status(vm.resource_id).state == "missing"


def test_mock_firewall_plan_apply_verify_and_sensitive_port_gate() -> None:
    """Unit test using MockPrivateTransport (NOT a real UFW test)."""
    provider = PrivateHypervisorProvider(transport=MockPrivateTransport())
    vm = provider.provision_vm(
        VmSpec(
            deployment_id="33333333-3333-3333-3333-333333333333",
            app_name="sample-app",
            repo_url="https://github.com/example/sample-app.git",
            repo_ref="main",
        )
    )

    ssh_broad = FirewallRuleSpec(
        rule_id=None,
        direction="inbound",
        protocol="tcp",
        port_start=22,
        port_end=22,
        source_cidr="0.0.0.0/0",
        action="allow",
        description="Dangerous broad SSH",
    )
    plan_ssh = provider.plan_rule_change(vm.resource_id, "add", ssh_broad)
    assert plan_ssh.requires_extra_confirmation is True
    assert any("22" in w for w in plan_ssh.warnings)

    with pytest.raises(ConfirmationRequiredError):
        provider.apply_rule_change(vm.resource_id, plan_ssh, extra_confirmed=False)

    app_rule = FirewallRuleSpec(
        rule_id=None,
        direction="inbound",
        protocol="tcp",
        port_start=8080,
        port_end=8080,
        source_cidr="10.0.0.0/24",
        action="allow",
        description="App port",
    )
    plan_app = provider.plan_rule_change(vm.resource_id, "add", app_rule)
    assert plan_app.requires_extra_confirmation is False

    apply_res = provider.apply_rule_change(vm.resource_id, plan_app)
    assert apply_res.applied is True
    assert apply_res.verified is True

    verify_res = provider.verify_rules(vm.resource_id, [app_rule])
    assert verify_res.verified is True

    del_plan = provider.plan_rule_change(vm.resource_id, "delete", app_rule)
    del_res = provider.apply_rule_change(vm.resource_id, del_plan)
    assert del_res.applied is True
    assert del_res.verified is True


def test_jenkins_parameter_construction_and_mocked_trigger() -> None:
    """Unit test using mocked httpx transport (NOT a real Jenkins server)."""
    with pytest.raises(ValueError, match="0.0.0.0/0"):
        build_pipeline_parameters(
            deployment_id="abc",
            target="private",
            repo_url="https://github.com/example/sample-app.git",
            repo_ref="main",
            ssh_admin_cidr="0.0.0.0/0",
        )

    params = build_pipeline_parameters(
        deployment_id="44444444-4444-4444-4444-444444444444",
        target="private",
        repo_url="https://github.com/example/sample-app.git",
        repo_ref="main",
        ssh_admin_cidr="203.0.113.10/32",
    )
    assert params["APPROVAL_REQUIRED"] == "false"
    assert params["DESTROY_MODE"] == "false"
    assert params["DEPLOYMENT_TARGET"] == "private"
    assert params["APP_PORT"] == "8080"

    with pytest.raises(JenkinsNotConfiguredError):
        trigger_jenkins_build(
            params,
            config=JenkinsConfig(base_url=None, job_name="job", username=None, api_token=None),
        )

    captured: dict = {}

    def mock_handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = request.content.decode("utf-8")
        return httpx.Response(201, headers={"Location": "http://127.0.0.1:8081/queue/item/7/"})

    with httpx.Client(transport=httpx.MockTransport(mock_handler)) as mock_client:
        result = trigger_jenkins_build(
            params,
            config=JenkinsConfig(
                base_url="http://127.0.0.1:8081",
                job_name="cloud-deploy-pipeline",
                username="admin",
                api_token="mock-token",
            ),
            http_client=mock_client,
        )

    assert result["triggered"] is True
    assert result["queue_url"] == "http://127.0.0.1:8081/queue/item/7/"
    assert captured["url"] == "http://127.0.0.1:8081/job/cloud-deploy-pipeline/buildWithParameters"
    assert "DEPLOYMENT_ID=44444444-4444-4444-4444-444444444444" in captured["body"]


def test_api_blocks_unconfigured_private_trigger_and_fake_success(client: TestClient) -> None:
    status_resp = client.get("/api/v1/providers/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["private"]["configured"] is False
    assert status_resp.json()["private"]["label"] == "Private: not configured"

    dep = client.post(
        "/api/v1/deployments",
        json={
            "app_name": "sample-app",
            "repo_url": "https://github.com/example/sample-app.git",
            "repo_ref": "main",
            "target": "private",
            "config": {"app_port": 8080},
        },
    ).json()

    trigger = client.post(f"/api/v1/deployments/{dep['id']}/trigger")
    assert trigger.status_code == 503
    assert "not configured" in trigger.text

    # Walk through states up to health_checking; callback must refuse marking unconfigured private as succeeded
    for nxt in ("planning", "awaiting_approval", "provisioning", "configuring", "health_checking"):
        r = client.patch(f"/api/v1/deployments/{dep['id']}/status", json={"status": nxt})
        assert r.status_code == 200

    fake_ok = client.post(
        f"/api/v1/deployments/{dep['id']}/callback",
        json={"status": "succeeded", "message": "Should be rejected"},
    )
    assert fake_ok.status_code == 409

    # Firewall plan endpoint works locally and flags broad SSH port 22
    fw_plan = client.post(
        f"/api/v1/deployments/{dep['id']}/firewall-rules/plan",
        json={
            "operation": "add",
            "direction": "inbound",
            "protocol": "tcp",
            "port_start": 22,
            "source_cidr": "0.0.0.0/0",
            "action": "allow",
        },
    )
    assert fw_plan.status_code == 200
    assert fw_plan.json()["requires_extra_confirmation"] is True
    assert fw_plan.json()["provider_configured"] is False


def test_parse_ufw_status_and_build_ufw_command() -> None:
    """Unit test for real Ubuntu `ufw status numbered` parsing & safe argv building."""
    from app.providers.private import build_ufw_command, parse_ufw_status

    sample_output = """
Status: active

     To                         Action      From
     --                         ------      ----
[ 1] 22/tcp                     ALLOW IN    10.0.2.2                   # CDA NAT SSH
[ 2] 8080/tcp                   ALLOW IN    Anywhere                   # CDA sample-app
[ 3] 8000:8005/tcp              ALLOW IN    10.0.0.0/24
[ 4] 5432/tcp                   DENY IN     0.0.0.0/0
[ 5] 443/tcp                    ALLOW OUT   Anywhere
[ 6] 22/tcp (v6)                ALLOW IN    Anywhere (v6)
"""
    parsed = parse_ufw_status(sample_output)
    assert len(parsed) == 6
    assert parsed[0] == FirewallRuleSpec(
        rule_id="1",
        direction="inbound",
        protocol="tcp",
        port_start=22,
        port_end=22,
        source_cidr="10.0.2.2/32",
        action="allow",
        description="CDA NAT SSH",
    )
    assert parsed[1].source_cidr == "0.0.0.0/0"
    assert parsed[2].port_start == 8000 and parsed[2].port_end == 8005
    assert parsed[3].action == "deny" and parsed[3].direction == "inbound"
    assert parsed[4].direction == "outbound" and parsed[4].port_start == 443
    assert parsed[5].source_cidr == "::/0"

    add_cmd = build_ufw_command("add", parsed[2])
    assert add_cmd == [
        "sudo",
        "-n",
        "ufw",
        "allow",
        "in",
        "from",
        "10.0.0.0/24",
        "to",
        "any",
        "port",
        "8000:8005",
        "proto",
        "tcp",
    ]
    del_cmd = build_ufw_command("delete", parsed[0])
    assert del_cmd[:4] == ["sudo", "-n", "ufw", "delete"]

    icmp_rule = FirewallRuleSpec(
        rule_id=None,
        direction="inbound",
        protocol="icmp",
        port_start=None,
        port_end=None,
        source_cidr="10.0.0.0/24",
        action="allow",
    )
    with pytest.raises(ValueError, match="ICMP"):
        build_ufw_command("add", icmp_rule)


def test_virtualbox_ssh_transport_mocked_runner() -> None:
    """Unit test using a mocked subprocess runner (NOT a real VirtualBox SSH test)."""
    import subprocess

    from app.providers.private import (
        PrivateHypervisorProvider,
        VirtualBoxSshConfig,
        VirtualBoxSshTransport,
    )

    ufw_state = [
        "[ 1] 22/tcp                     ALLOW IN    10.0.2.2                   # CDA NAT SSH"
    ]
    calls: list[list[str]] = []

    def mock_runner(argv: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        joined = " ".join(argv)
        if "showvminfo" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout='VMState="running"\n', stderr="")
        if "docker inspect" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout="running\n", stderr="")
        if "ufw status numbered" in joined:
            body = "Status: active\n\n" + "\n".join(ufw_state) + "\n"
            return subprocess.CompletedProcess(argv, 0, stdout=body, stderr="")
        if "ufw allow in from 10.0.0.0/24 to any port 8080 proto tcp" in joined:
            ufw_state.append("[ 2] 8080/tcp                   ALLOW IN    10.0.0.0/24")
            return subprocess.CompletedProcess(argv, 0, stdout="Rule added\n", stderr="")
        if "ufw delete allow in from 10.0.0.0/24 to any port 8080 proto tcp" in joined:
            ufw_state[:] = [line for line in ufw_state if "8080/tcp" not in line]
            return subprocess.CompletedProcess(argv, 0, stdout="Rule deleted\n", stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    transport = VirtualBoxSshTransport(
        VirtualBoxSshConfig(
            vm_name="Ubuntu-Dev",
            ssh_host="127.0.0.1",
            ssh_port=2222,
            ssh_user="mockuser",
            ssh_key_path="mock_key_path",
            app_port=8080,
        ),
        runner=mock_runner,
    )
    provider = PrivateHypervisorProvider(transport=transport, provider_kind="virtualbox")
    status = provider.get_status("vbox:Ubuntu-Dev")
    assert status.state == "running"
    assert status.details["provider"] == "virtualbox"
    assert status.endpoint == "http://127.0.0.1:8080"

    rule = FirewallRuleSpec(
        rule_id=None,
        direction="inbound",
        protocol="tcp",
        port_start=8080,
        port_end=8080,
        source_cidr="10.0.0.0/24",
        action="allow",
    )
    plan = provider.plan_rule_change("vbox:Ubuntu-Dev", "add", rule)
    res = provider.apply_rule_change("vbox:Ubuntu-Dev", plan)
    assert res.applied is True
    assert res.verified is True

    del_plan = provider.plan_rule_change("vbox:Ubuntu-Dev", "delete", rule)
    del_res = provider.apply_rule_change("vbox:Ubuntu-Dev", del_plan)
    assert del_res.applied is True
    assert del_res.verified is True


def test_api_reports_virtualbox_label_and_live_firewall_endpoints(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """API test with mocked VirtualBox provider (NOT a real VM test)."""
    monkeypatch.setenv("VBOX_VM_NAME", "Ubuntu-Dev")
    monkeypatch.setenv("VBOX_SSH_HOST", "127.0.0.1")
    monkeypatch.setenv("VBOX_SSH_PORT", "2222")
    monkeypatch.setenv("VBOX_SSH_USER", "mockuser")
    monkeypatch.setenv("VBOX_SSH_KEY_PATH", "mock_key_path")

    status_resp = client.get("/api/v1/providers/status")
    assert status_resp.status_code == 200
    private = status_resp.json()["private"]
    assert private["configured"] is True
    assert private["kind"] == "virtualbox"
    assert "VirtualBox" in private["label"]
    assert "Proxmox" in private["reason"]

    dep = client.post(
        "/api/v1/deployments",
        json={
            "app_name": "sample-app",
            "repo_url": "https://github.com/example/sample-app.git",
            "repo_ref": "main",
            "target": "private",
            "config": {"app_port": 8080},
        },
    ).json()

    rule = client.post(
        f"/api/v1/deployments/{dep['id']}/firewall-rules",
        json={
            "direction": "inbound",
            "protocol": "tcp",
            "port_start": 22,
            "source_cidr": "0.0.0.0/0",
            "action": "allow",
        },
    ).json()

    # Broad SSH apply must be refused without extra_confirmed=true
    blocked = client.post(
        f"/api/v1/deployments/{dep['id']}/firewall-rules/apply",
        json={
            "operation": "add",
            "rule_id": rule["id"],
            "direction": "inbound",
            "protocol": "tcp",
            "port_start": 22,
            "source_cidr": "0.0.0.0/0",
            "action": "allow",
            "extra_confirmed": False,
        },
    )
    assert blocked.status_code == 400
    assert "extra confirmation" in blocked.text.lower()

    # Mock build_private_provider to test /live, /apply, and /verify end-to-end
    mock_provider = PrivateHypervisorProvider(
        transport=MockPrivateTransport(), provider_kind="virtualbox"
    )
    monkeypatch.setattr("app.api.firewall.build_private_provider", lambda: mock_provider)

    app_rule = client.post(
        f"/api/v1/deployments/{dep['id']}/firewall-rules",
        json={
            "direction": "inbound",
            "protocol": "tcp",
            "port_start": 8080,
            "source_cidr": "10.0.0.0/24",
            "action": "allow",
        },
    ).json()

    applied = client.post(
        f"/api/v1/deployments/{dep['id']}/firewall-rules/apply",
        json={
            "operation": "add",
            "rule_id": app_rule["id"],
            "direction": "inbound",
            "protocol": "tcp",
            "port_start": 8080,
            "source_cidr": "10.0.0.0/24",
            "action": "allow",
        },
    )
    assert applied.status_code == 200
    assert applied.json()["applied"] is True
    assert applied.json()["verified"] is True
    assert applied.json()["provider_kind"] == "virtualbox"

    live = client.get(f"/api/v1/deployments/{dep['id']}/firewall-rules/live")
    assert live.status_code == 200
    assert len(live.json()) == 1

    verified = client.post(f"/api/v1/deployments/{dep['id']}/firewall-rules/verify")
    assert verified.status_code == 200
    assert verified.json()["provider_kind"] == "virtualbox"
