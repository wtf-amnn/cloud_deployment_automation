"""Phase 3 tests: CRUD, validation (422), state machine, stubs, and no-auth verification."""

from fastapi.testclient import TestClient
import pytest

from app.services.state_machine import (
    InvalidStatusTransitionError,
    validate_transition,
)


def _create_sample_deployment(client: TestClient, target: str = "private") -> dict:
    resp = client.post(
        "/api/v1/deployments",
        json={
            "app_name": "sample-app",
            "repo_url": "https://github.com/example/sample-app.git",
            "repo_ref": "main",
            "target": target,
            "config": {"app_port": 8080},
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# --- No-authentication design guarantee ---


def test_all_routers_reachable_without_credentials(client: TestClient) -> None:
    """Every /api/v1 route must respond without credentials (never 401/403)."""
    dep = _create_sample_deployment(client)
    dep_id = dep["id"]

    conn_resp = client.post(
        "/api/v1/connections",
        json={"name": "local-proxmox", "target": "private", "config": {"node": "pve1"}},
    )
    assert conn_resp.status_code == 201
    conn_id = conn_resp.json()["id"]

    checks = [
        ("GET", "/api/v1/health", None),
        ("GET", "/api/v1/connections", None),
        ("GET", f"/api/v1/connections/{conn_id}", None),
        ("POST", f"/api/v1/connections/{conn_id}/test", None),
        ("GET", "/api/v1/deployments", None),
        ("GET", f"/api/v1/deployments/{dep_id}", None),
        ("GET", f"/api/v1/deployments/{dep_id}/logs", None),
        ("GET", f"/api/v1/deployments/{dep_id}/events", None),
        ("POST", f"/api/v1/deployments/{dep_id}/destroy", None),
        (
            "POST",
            "/api/v1/deployments/plan",
            {
                "app_name": "sample-app",
                "repo_url": "https://github.com/example/sample-app.git",
                "repo_ref": "main",
                "target": "private",
                "config": {},
            },
        ),
        ("GET", f"/api/v1/deployments/{dep_id}/firewall-rules", None),
        ("GET", "/api/v1/lambda/invocations", None),
        ("POST", "/api/v1/lambda/invoke", {"payload": {"event": "test"}}),
    ]

    for method, path, body in checks:
        resp = client.request(method, path, json=body)
        assert resp.status_code not in (401, 403), (
            f"Endpoint {method} {path} unexpectedly returned {resp.status_code}"
        )


# --- Connections ---


def test_connection_crud_and_stub_test(client: TestClient) -> None:
    created = client.post(
        "/api/v1/connections",
        json={
            "name": "pve-lab",
            "target": "private",
            "description": "Lab hypervisor metadata",
            "config": {"endpoint": "https://pve.local:8006", "pool": "college-proj"},
        },
    )
    assert created.status_code == 201
    conn_id = created.json()["id"]
    assert created.json()["status"] == "unconfigured"

    # Duplicate name -> 409
    dup = client.post(
        "/api/v1/connections",
        json={"name": "pve-lab", "target": "private", "config": {}},
    )
    assert dup.status_code == 409

    # Test endpoint is implemented and honestly reports unconfigured when unset
    test_resp = client.post(f"/api/v1/connections/{conn_id}/test")
    assert test_resp.status_code == 200
    assert test_resp.json()["implemented"] is True
    assert test_resp.json()["status"] == "unconfigured"

    # Reject secret-like key in config
    bad = client.post(
        "/api/v1/connections",
        json={"name": "bad-conn", "target": "aws", "config": {"api_token": "oops"}},
    )
    assert bad.status_code == 422

    deleted = client.delete(f"/api/v1/connections/{conn_id}")
    assert deleted.status_code == 204


# --- Deployments & validation ---


def test_deployment_validation_errors_return_422(client: TestClient) -> None:
    # Missing required field (repo_url)
    r1 = client.post(
        "/api/v1/deployments",
        json={"app_name": "demo", "target": "private"},
    )
    assert r1.status_code == 422

    # Bad target enum
    r2 = client.post(
        "/api/v1/deployments",
        json={
            "app_name": "demo",
            "repo_url": "https://github.com/example/demo.git",
            "target": "gcp",
        },
    )
    assert r2.status_code == 422

    # Bad repo_url scheme
    r3 = client.post(
        "/api/v1/deployments",
        json={
            "app_name": "demo",
            "repo_url": "ftp://example.com/demo",
            "target": "private",
        },
    )
    assert r3.status_code == 422

    # Secret-like config key
    r4 = client.post(
        "/api/v1/deployments",
        json={
            "app_name": "demo",
            "repo_url": "https://github.com/example/demo.git",
            "target": "aws",
            "config": {"aws_secret_key": "never-store-this"},
        },
    )
    assert r4.status_code == 422


def test_deployment_filters_and_stubs(client: TestClient) -> None:
    priv = _create_sample_deployment(client, target="private")
    aws = _create_sample_deployment(client, target="aws")

    assert len(client.get("/api/v1/deployments").json()) == 2
    only_aws = client.get("/api/v1/deployments", params={"target": "aws"}).json()
    assert [d["id"] for d in only_aws] == [aws["id"]]

    logs = client.get(f"/api/v1/deployments/{priv['id']}/logs")
    assert logs.status_code == 200
    assert logs.json()["logs"] == ""
    assert "No Jenkins logs yet" in logs.json()["message"]

    plan = client.post(
        "/api/v1/deployments/plan",
        json={
            "app_name": "sample-app",
            "repo_url": "https://github.com/example/sample-app.git",
            "repo_ref": "main",
            "target": "aws",
            "config": {"instance_type": "t3.micro"},
        },
    )
    assert plan.status_code == 200
    assert plan.json()["implemented"] is False

    destroy_unconfirmed = client.post(f"/api/v1/deployments/{priv['id']}/destroy")
    assert destroy_unconfirmed.status_code == 400

    destroy_confirmed = client.post(
        f"/api/v1/deployments/{priv['id']}/destroy",
        json={"confirmed": True},
    )
    assert destroy_confirmed.status_code == 503

    events = client.get(f"/api/v1/deployments/{priv['id']}/events").json()
    event_types = {e["event_type"] for e in events}
    assert "created" in event_types
    assert "destroy_requested" in event_types


# --- State Machine ---


def test_state_machine_unit_transitions() -> None:
    chain = [
        "pending",
        "planning",
        "awaiting_approval",
        "provisioning",
        "configuring",
        "health_checking",
        "succeeded",
    ]
    for src, dst in zip(chain, chain[1:]):
        validate_transition(src, dst)

    for state in chain[:-1]:
        validate_transition(state, "failed")

    with pytest.raises(InvalidStatusTransitionError):
        validate_transition("pending", "provisioning")
    with pytest.raises(InvalidStatusTransitionError):
        validate_transition("succeeded", "failed")
    with pytest.raises(InvalidStatusTransitionError):
        validate_transition("failed", "pending")


def test_deployment_status_transitions_via_api(client: TestClient) -> None:
    dep = _create_sample_deployment(client)
    dep_id = dep["id"]

    # Illegal jump: pending -> succeeded
    bad = client.patch(f"/api/v1/deployments/{dep_id}/status", json={"status": "succeeded"})
    assert bad.status_code == 409

    for nxt in (
        "planning",
        "awaiting_approval",
        "provisioning",
        "configuring",
        "health_checking",
        "succeeded",
    ):
        ok = client.patch(f"/api/v1/deployments/{dep_id}/status", json={"status": nxt})
        assert ok.status_code == 200, ok.text
        assert ok.json()["status"] == nxt

    # Terminal state rejects further transitions
    after = client.patch(f"/api/v1/deployments/{dep_id}/status", json={"status": "failed"})
    assert after.status_code == 409


# --- Firewall Rules ---


def test_firewall_rule_crud_and_validation(client: TestClient) -> None:
    priv = _create_sample_deployment(client, target="private")
    aws = _create_sample_deployment(client, target="aws")

    # Invalid CIDR -> 422
    bad_cidr = client.post(
        f"/api/v1/deployments/{priv['id']}/firewall-rules",
        json={
            "direction": "inbound",
            "protocol": "tcp",
            "port_start": 8080,
            "source_cidr": "999.999.999.999/32",
            "action": "allow",
        },
    )
    assert bad_cidr.status_code == 422
    assert "CIDR" in bad_cidr.text

    # Reversed port range -> 422
    bad_ports = client.post(
        f"/api/v1/deployments/{priv['id']}/firewall-rules",
        json={
            "direction": "inbound",
            "protocol": "tcp",
            "port_start": 9000,
            "port_end": 8000,
            "source_cidr": "10.0.0.0/24",
            "action": "allow",
        },
    )
    assert bad_ports.status_code == 422

    # ICMP with ports -> 422
    bad_icmp = client.post(
        f"/api/v1/deployments/{priv['id']}/firewall-rules",
        json={
            "direction": "inbound",
            "protocol": "icmp",
            "port_start": 80,
            "source_cidr": "10.0.0.0/24",
            "action": "allow",
        },
    )
    assert bad_icmp.status_code == 422

    # AWS Security Groups are allow-only -> reject deny
    aws_deny = client.post(
        f"/api/v1/deployments/{aws['id']}/firewall-rules",
        json={
            "direction": "inbound",
            "protocol": "tcp",
            "port_start": 22,
            "source_cidr": "10.0.0.0/8",
            "action": "deny",
        },
    )
    assert aws_deny.status_code == 422
    assert "allow-only" in aws_deny.text

    # Private target allows deny rule and CRUD lifecycle works
    created = client.post(
        f"/api/v1/deployments/{priv['id']}/firewall-rules",
        json={
            "direction": "inbound",
            "protocol": "tcp",
            "port_start": 8080,
            "source_cidr": "10.0.0.5/32",
            "action": "allow",
            "description": "Allow app traffic",
        },
    )
    assert created.status_code == 201
    rule = created.json()
    assert rule["applied_state"] == "pending_apply"
    assert rule["port_end"] == 8080

    updated = client.patch(
        f"/api/v1/deployments/{priv['id']}/firewall-rules/{rule['id']}",
        json={"description": "Updated", "action": "deny"},
    )
    assert updated.status_code == 200
    assert updated.json()["action"] == "deny"

    deleted = client.delete(
        f"/api/v1/deployments/{priv['id']}/firewall-rules/{rule['id']}"
    )
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/deployments/{priv['id']}/firewall-rules").json() == []

    # Verify audit trail recorded add/update/delete
    events = client.get(f"/api/v1/deployments/{priv['id']}/events").json()
    types = {e["event_type"] for e in events}
    assert {"firewall_rule_added", "firewall_rule_updated", "firewall_rule_deleted"} <= types


# --- Lambda Stub ---


def test_lambda_endpoints_honestly_stubbed(client: TestClient) -> None:
    """When AWS credentials are unconfigured, /lambda/invoke refuses honestly with 503."""
    inv = client.post("/api/v1/lambda/invoke", json={"payload": {"hello": "world"}})
    assert inv.status_code == 503
    assert "not configured" in inv.text

    listing = client.get("/api/v1/lambda/invocations")
    assert listing.status_code == 200
    assert listing.json() == []
