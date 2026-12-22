"""Shared pytest fixtures using an isolated temporary SQLite database per test."""

from collections.abc import Generator
import os
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, create_db_engine, get_db
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    # Isolate unit tests from local .env and ambient host hypervisor/VirtualBox/AWS env vars.
    monkeypatch.setenv("CDA_DISABLE_DOTENV", "1")
    for var in (
        "PROXMOX_HOST",
        "LIBVIRT_URI",
        "VBOX_SSH_HOST",
        "VBOX_SSH_USER",
        "VBOX_SSH_KEY_PATH",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_PROFILE",
        "AWS_SSH_PUBLIC_KEY",
        "SSH_ADMIN_CIDR",
        "JENKINS_URL",
        "JENKINS_USER",
        "JENKINS_API_TOKEN",
    ):
        monkeypatch.delenv(var, raising=False)

    db_file = tmp_path / "test_cloud_deploy.db"
    test_engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=test_engine)
    TestDbFactory = sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    def override_get_db():
        db = TestDbFactory()
        try:
            yield db
        finally:
            db.close()

    test_app = create_app()
    test_app.dependency_overrides[get_db] = override_get_db

    with TestClient(test_app) as test_client:
        yield test_client

    test_app.dependency_overrides.clear()
    test_engine.dispose()
