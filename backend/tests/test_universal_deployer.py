"""Unit tests for universal repo deployment, multi-app port allocation, and private repo support."""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import Deployment
from app.services.port_allocator import allocate_host_port, parse_nat_ports
from app.services.private_deployer import execute_private_repo_deployment
from app.services.repo_fetcher import (
    RepoFetchError,
    build_app_id,
    fetch_repo_archive,
    parse_github_url,
    redact_secret,
    strip_tarball_root,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_SCRIPT = REPO_ROOT / "infrastructure" / "scripts" / "deploy_repo.py"


def _load_deploy_repo_module():
    spec = importlib.util.spec_from_file_location("deploy_repo", DEPLOY_SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["deploy_repo"] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_tarball(files: dict[str, str], wrapper: str = "owner-repo-abc123") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for rel, content in files.items():
            raw = content.encode("utf-8")
            name = f"{wrapper}/{rel}" if wrapper else rel
            info = tarfile.TarInfo(name=name)
            info.size = len(raw)
            tf.addfile(info, io.BytesIO(raw))
    return buf.getvalue()


def test_parse_github_url_and_app_id() -> None:
    assert parse_github_url("https://github.com/wtf-amnn/Test_1") == ("wtf-amnn", "Test_1")
    assert parse_github_url("https://github.com/org/my-app.git") == ("org", "my-app")
    assert parse_github_url("git@github.com:org/private-repo.git") == ("org", "private-repo")
    assert parse_github_url("https://gitlab.com/org/repo") is None

    app_id = build_app_id("My Cool React App!!", "12345678-abcd-ef01-2345-678901234567")
    assert app_id.endswith("-12345678")
    assert len(app_id) <= 32
    assert redact_secret("err token=ghp_secret123 ok", "ghp_secret123") == "err token=[REDACTED] ok"


def test_strip_tarball_root_and_reject_traversal() -> None:
    raw = _make_tarball({"package.json": "{}", "src/index.js": "console.log(1)"})
    cleaned = strip_tarball_root(raw)
    with tarfile.open(fileobj=io.BytesIO(cleaned), mode="r:gz") as tf:
        names = set(tf.getnames())
    assert "package.json" in names
    assert "src/index.js" in names

    bad_buf = io.BytesIO()
    with tarfile.open(fileobj=bad_buf, mode="w:gz") as tf:
        data = b"nope"
        info = tarfile.TarInfo(name="wrap/../../etc/passwd")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    with pytest.raises(RepoFetchError, match="Unsafe archive path"):
        strip_tarball_root(bad_buf.getvalue())


def test_fetch_repo_archive_sends_bearer_token_and_handles_private_404() -> None:
    captured_auth: list[str] = []
    sample_tar = _make_tarball({"index.html": "<h1>ok</h1>"})

    def handler_ok(req: httpx.Request) -> httpx.Response:
        captured_auth.append(req.headers.get("Authorization", ""))
        return httpx.Response(200, content=sample_tar)

    with httpx.Client(transport=httpx.MockTransport(handler_ok)) as client:
        data, method = fetch_repo_archive(
            "https://github.com/org/private-app",
            "main",
            github_token="ghp_unit_test_tok",
            http_client=client,
        )
    assert method == "github-tarball"
    assert captured_auth == ["Bearer ghp_unit_test_tok"]
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        assert "index.html" in tf.getnames()

    def handler_404(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler_404)) as client:
        with pytest.raises(RepoFetchError, match="PRIVATE"):
            fetch_repo_archive("https://github.com/org/secret-repo", "main", http_client=client)


def test_port_allocator_supports_multiple_concurrent_apps() -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(
            Deployment(
                app_name="app-a",
                repo_url="https://github.com/org/a",
                repo_ref="main",
                target="private",
                status="succeeded",
                config={"host_port": 8100},
            )
        )
        db.add(
            Deployment(
                app_name="app-destroyed",
                repo_url="https://github.com/org/old",
                repo_ref="main",
                target="private",
                status="succeeded",
                config={"host_port": 8101, "destroyed": True},
            )
        )
        db.commit()

        nat_ports = parse_nat_ports(
            {
                "sample-app": "sample-app,tcp,127.0.0.1,8080,,8080",
                "cda-other": "cda-other,tcp,127.0.0.1,8102,,8102",
            }
        )
        assert nat_ports == {8080, 8102}

        # Default 8080 is reserved, 8100 is in DB, 8102 is in NAT -> picks 8101 (destroyed app freed it)
        picked = allocate_host_port(
            db, existing_nat_ports=nat_ports, preferred_port=8080, check_socket=False
        )
        assert picked == 8101


def test_deploy_repo_detects_all_supported_layouts(tmp_path: Path) -> None:
    dr = _load_deploy_repo_module()

    # 1) Dockerfile
    d_df = tmp_path / "df_app"
    d_df.mkdir()
    (d_df / "Dockerfile").write_text("FROM python:3.12\nEXPOSE 9001\n", encoding="utf-8")
    assert dr.detect_component_kind(d_df) == {
        "kind": "dockerfile",
        "dockerfile": "Dockerfile",
        "container_port": 9001,
    }

    # 2) React/Vite SPA
    d_spa = tmp_path / "spa_app"
    d_spa.mkdir()
    (d_spa / "package.json").write_text(
        json.dumps({"dependencies": {"react": "^18.0.0"}, "devDependencies": {"vite": "^5.0.0"}, "scripts": {"build": "vite build"}}),
        encoding="utf-8",
    )
    info_spa = dr.detect_component_kind(d_spa)
    assert info_spa["kind"] == "spa"
    df_name, port = dr.generate_dockerfile(d_spa, info_spa)
    assert port == 80
    assert "node_modules" in (d_spa / df_name).read_text(encoding="utf-8")

    # 3) Node backend (with TypeScript build script)
    d_node = tmp_path / "node_app"
    d_node.mkdir()
    (d_node / "package.json").write_text(
        json.dumps({"dependencies": {"express": "^4.19.0"}, "scripts": {"build": "tsc", "start": "node dist/server.js"}}),
        encoding="utf-8",
    )
    (d_node / "server.js").write_text("app.listen(4000)\n", encoding="utf-8")
    info_node = dr.detect_component_kind(d_node)
    assert info_node["kind"] == "node-backend"
    assert info_node["container_port"] == 4000
    df_n, _ = dr.generate_dockerfile(d_node, info_node)
    assert "RUN npm run build" in (d_node / df_n).read_text(encoding="utf-8")

    # 4) Python FastAPI
    d_py = tmp_path / "py_app"
    d_py.mkdir()
    (d_py / "requirements.txt").write_text("fastapi\nuvicorn\n", encoding="utf-8")
    (d_py / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")
    info_py = dr.detect_component_kind(d_py)
    assert info_py["kind"] == "python-fastapi"
    assert info_py["entry"] == "main:app"

    # 5) Full-stack frontend + backend
    d_fs = tmp_path / "fs_app"
    (d_fs / "frontend").mkdir(parents=True)
    (d_fs / "backend").mkdir(parents=True)
    (d_fs / "frontend" / "package.json").write_text(json.dumps({"dependencies": {"react": "^18.0.0"}}), encoding="utf-8")
    (d_fs / "backend" / "app.py").write_text("from flask import Flask\napp = Flask(__name__)\n", encoding="utf-8")
    found = dr.find_fullstack_dirs(d_fs)
    assert found == (d_fs / "frontend", d_fs / "backend")

    # 6) Static HTML
    d_html = tmp_path / "html_app"
    d_html.mkdir()
    (d_html / "index.html").write_text("<h1>Hello</h1>", encoding="utf-8")
    assert dr.detect_component_kind(d_html)["kind"] == "static-html"

    # 7) Clear error when unbuildable
    d_empty = tmp_path / "empty_app"
    d_empty.mkdir()
    with pytest.raises(dr.DeployError, match="Cannot auto-detect"):
        dr.detect_component_kind(d_empty)


def test_private_deployer_runs_end_to_end_without_persisting_token() -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        dep = Deployment(
            app_name="demo-site",
            repo_url="https://github.com/org/demo-site",
            repo_ref="main",
            target="private",
            status="pending",
            config={"app_port": 8080},
        )
        db.add(dep)
        db.commit()
        dep_id = dep.id

    fake_transport = MagicMock()
    fake_transport.config.ssh_host = "127.0.0.1"
    fake_transport.config.vm_name = "Ubuntu-Dev"
    fake_transport._list_nat_rules.return_value = {"sample-app": "sample-app,tcp,127.0.0.1,8080,,8080"}
    fake_transport.deploy_repo_archive.return_value = {
        "ok": True,
        "detected_stack": "spa",
        "containers": ["cda-demo-site-12345678"],
        "host_port": 8100,
        "nat_rule": "cda-demo-site-12345678",
        "resource_id": "vbox:Ubuntu-Dev:demo-site-12345678",
        "resource_endpoint": "http://127.0.0.1:8100",
        "logs": "Built SPA image OK",
    }

    secret_token = "ghp_super_secret_should_never_persist"
    with (
        patch("app.services.private_deployer.fetch_repo_archive", return_value=(b"tgz", "github-tarball")),
        patch("app.services.private_deployer._probe_forwarded_url", return_value=(True, 200, "http://127.0.0.1:8100/")),
    ):
        execute_private_repo_deployment(
            dep_id,
            github_token=secret_token,
            transport_factory=lambda: fake_transport,
            session_factory=Session,
        )

    with Session() as db:
        saved = db.get(Deployment, dep_id)
        assert saved is not None
        assert saved.status == "succeeded"
        assert saved.resource_endpoint == "http://127.0.0.1:8100"
        assert saved.config["detected_stack"] == "spa"
        assert saved.config["host_port"] == 8100
        assert secret_token not in json.dumps(saved.config)
        assert secret_token not in (saved.logs or "")


def test_health_check_falls_back_from_health_404_to_root(client: TestClient) -> None:
    dep = client.post(
        "/api/v1/deployments",
        json={
            "app_name": "spa-app",
            "repo_url": "https://github.com/org/spa",
            "repo_ref": "main",
            "target": "private",
            "config": {"app_port": 8100},
        },
    ).json()
    client.post(
        f"/api/v1/deployments/{dep['id']}/callback",
        json={"message": "live", "resource_endpoint": "http://127.0.0.1:8100"},
    )

    resp_404 = MagicMock(status_code=404, text="Not Found")
    resp_404.json.side_effect = ValueError()
    resp_200 = MagicMock(status_code=200, text="<html>SPA</html>")
    resp_200.json.side_effect = ValueError()

    fake_client = MagicMock()
    fake_client.__enter__.return_value.get.side_effect = [resp_404, resp_404, resp_200]

    with patch("app.api.deployments.httpx.Client", return_value=fake_client):
        hc = client.post(f"/api/v1/deployments/{dep['id']}/health-check")

    assert hc.status_code == 200
    assert hc.json()["reachable"] is True
    assert hc.json()["endpoint"] == "http://127.0.0.1:8100/"


def test_private_virtualbox_destroy_calls_per_app_cleanup(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VBOX_SSH_HOST", "127.0.0.1")
    monkeypatch.setenv("VBOX_SSH_USER", "tester")
    monkeypatch.setenv("VBOX_SSH_KEY_PATH", "C:/nonexistent/key")

    dep = client.post(
        "/api/v1/deployments",
        json={
            "app_name": "multi-a",
            "repo_url": "https://github.com/org/multi-a",
            "repo_ref": "main",
            "target": "private",
            "config": {"host_port": 8105, "app_id": "multi-a-12345678"},
        },
    ).json()

    fake_transport = MagicMock()
    fake_transport.config.ssh_host = "127.0.0.1"
    fake_transport.destroy_repo_app.return_value = {"ok": True, "destroyed": True, "app_id": "multi-a-12345678"}

    with patch("app.api.deployments.VirtualBoxSshTransport", return_value=fake_transport):
        res = client.post(
            f"/api/v1/deployments/{dep['id']}/destroy",
            json={"confirmed": True},
        )

    assert res.status_code == 202
    assert res.json()["destroyed"] is True
    assert res.json()["freed_port"] == 8105
    fake_transport.destroy_repo_app.assert_called_once()
