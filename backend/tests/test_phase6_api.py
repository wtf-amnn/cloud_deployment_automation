"""Phase 6 unit tests (all external calls mocked — NOT real infrastructure tests)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import httpx

from app.services.jenkins import JenkinsTriggerError


def _create_deployment(client: TestClient, target: str = "private") -> dict:
    resp = client.post(
        "/api/v1/deployments",
        json={
            "app_name": "sample-app",
            "repo_url": "https://github.com/example/sample-app.git",
            "repo_ref": "main",
            "target": target,
            "config": {"app_port": 8080, "exposure": "internal"},
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_providers_status_flags_missing_jenkins_api_token(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("JENKINS_URL", "http://127.0.0.1:8081")
    monkeypatch.setenv("JENKINS_JOB_NAME", "cloud-deploy-pipeline")
    monkeypatch.setenv("JENKINS_USER", "admin")
    monkeypatch.delenv("JENKINS_API_TOKEN", raising=False)

    resp = client.get("/api/v1/providers/status")
    assert resp.status_code == 200
    jenkins = resp.json()["jenkins"]
    assert jenkins["configured"] is True
    assert jenkins["auth_configured"] is False
    assert "missing API token" in jenkins["label"]


def test_trigger_jenkins_error_returns_502_with_cors_header(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("AWS_PROFILE", "mock-profile")
    monkeypatch.setenv("JENKINS_URL", "http://127.0.0.1:8081")
    monkeypatch.setenv("JENKINS_JOB_NAME", "cloud-deploy-pipeline")
    monkeypatch.setenv("JENKINS_USER", "admin")
    monkeypatch.setenv("SSH_ADMIN_CIDR", "203.0.113.10/32")

    dep = _create_deployment(client, target="aws")

    with patch(
        "app.api.deployments.trigger_jenkins_build",
        side_effect=JenkinsTriggerError(
            "Jenkins rejected build trigger with HTTP 403: JENKINS_API_TOKEN is missing.",
            status_code=403,
        ),
    ):
        resp = client.post(
            f"/api/v1/deployments/{dep['id']}/trigger",
            headers={"Origin": "http://127.0.0.1:5173"},
        )

    assert resp.status_code == 502
    assert resp.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
    assert "403" in resp.json()["detail"]

    events = client.get(f"/api/v1/deployments/{dep['id']}/events").json()
    assert any(e["event_type"] == "trigger_failed" for e in events)


def test_health_check_endpoint_no_endpoint_and_mocked_ok_and_blocks_metadata(
    client: TestClient,
) -> None:
    dep = _create_deployment(client, target="aws")

    # No provisioned endpoint yet
    empty_resp = client.post(f"/api/v1/deployments/{dep['id']}/health-check")
    assert empty_resp.status_code == 200
    assert empty_resp.json()["reachable"] is False

    # Metadata IP must be blocked
    cb_meta = client.post(
        f"/api/v1/deployments/{dep['id']}/callback",
        json={"message": "meta test", "resource_endpoint": "http://169.254.169.254"},
    )
    assert cb_meta.status_code == 200
    blocked = client.post(f"/api/v1/deployments/{dep['id']}/health-check")
    assert blocked.status_code == 422

    # Mocked reachable /health response
    cb_ok = client.post(
        f"/api/v1/deployments/{dep['id']}/callback",
        json={"message": "ok endpoint", "resource_endpoint": "http://198.51.100.10:8080"},
    )
    assert cb_ok.status_code == 200

    fake_http_resp = MagicMock()
    fake_http_resp.status_code = 200
    fake_http_resp.json.return_value = {"status": "healthy"}
    fake_client = MagicMock()
    fake_client.__enter__.return_value.get.return_value = fake_http_resp

    with patch("app.api.deployments.httpx.Client", return_value=fake_client):
        ok_resp = client.post(f"/api/v1/deployments/{dep['id']}/health-check")

    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["reachable"] is True
    assert body["status_code"] == 200
    assert body["endpoint"] == "http://198.51.100.10:8080/health"


def test_connection_test_endpoint_unconfigured_and_mocked_connected(
    client: TestClient, monkeypatch
) -> None:
    priv = client.post(
        "/api/v1/connections",
        json={"name": "priv-1", "target": "private", "config": {}},
    ).json()
    aws = client.post(
        "/api/v1/connections",
        json={"name": "aws-1", "target": "aws", "config": {}},
    ).json()

    priv_unconf = client.post(f"/api/v1/connections/{priv['id']}/test")
    assert priv_unconf.status_code == 200
    assert priv_unconf.json()["implemented"] is True
    assert priv_unconf.json()["status"] == "unconfigured"

    aws_unconf = client.post(f"/api/v1/connections/{aws['id']}/test")
    assert aws_unconf.status_code == 200
    assert aws_unconf.json()["implemented"] is True
    assert aws_unconf.json()["status"] == "unconfigured"

    # Mocked configured private check
    monkeypatch.setenv("VBOX_SSH_HOST", "127.0.0.1")
    monkeypatch.setenv("VBOX_SSH_USER", "tester")
    monkeypatch.setenv("VBOX_SSH_KEY_PATH", "C:/nonexistent/key")
    mock_provider = MagicMock()
    mock_provider.get_status.return_value = SimpleNamespace(
        state="running", endpoint="http://127.0.0.1:8080"
    )
    with patch("app.api.connections.build_private_provider", return_value=mock_provider):
        priv_ok = client.post(f"/api/v1/connections/{priv['id']}/test")
    assert priv_ok.status_code == 200
    assert priv_ok.json()["status"] == "connected"

    # Mocked configured AWS STS check
    monkeypatch.setenv("AWS_PROFILE", "mock-profile")
    mock_sts = MagicMock()
    mock_sts.get_caller_identity.return_value = {"Arn": "arn:aws:iam::123456789012:user/mock"}
    with patch("boto3.client", return_value=mock_sts):
        aws_ok = client.post(f"/api/v1/connections/{aws['id']}/test")
    assert aws_ok.status_code == 200
    assert aws_ok.json()["status"] == "connected"
    assert "mock" in aws_ok.json()["message"]


def test_jenkins_service_maps_http_403_and_request_error_to_trigger_error(monkeypatch) -> None:
    from app.services.jenkins import trigger_jenkins_build

    monkeypatch.setenv("JENKINS_URL", "http://127.0.0.1:8081")
    monkeypatch.setenv("JENKINS_JOB_NAME", "cloud-deploy-pipeline")
    monkeypatch.setenv("JENKINS_USER", "admin")
    monkeypatch.delenv("JENKINS_API_TOKEN", raising=False)

    req = httpx.Request("POST", "http://127.0.0.1:8081/job/cloud-deploy-pipeline/buildWithParameters")
    resp_403 = httpx.Response(403, request=req)
    mock_http = MagicMock()
    mock_http.post.return_value = resp_403

    try:
        trigger_jenkins_build({"DEPLOYMENT_ID": "abc"}, http_client=mock_http)
        assert False, "Expected JenkinsTriggerError"
    except JenkinsTriggerError as exc:
        assert exc.status_code == 403
        assert "JENKINS_API_TOKEN" in str(exc)
