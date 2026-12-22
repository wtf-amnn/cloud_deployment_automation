"""Multi-app localhost host-port allocator for concurrent Ubuntu-Dev deployments."""

from __future__ import annotations

import socket

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Deployment

DEFAULT_PORT_START = 8100
DEFAULT_PORT_END = 8999
RESERVED_PORTS = frozenset({22, 2222, 5173, 8000, 8080, 8081, 50000})


def parse_nat_ports(nat_rules: dict[str, str]) -> set[int]:
    """Extract host ports from VBoxManage `Forwarding(...)` entries.

    Format: `rule_name,protocol,host_ip,host_port,guest_ip,guest_port`
    """
    ports: set[int] = set()
    for val in nat_rules.values():
        parts = val.split(",")
        if len(parts) >= 4 and parts[3].strip().isdigit():
            ports.add(int(parts[3].strip()))
    return ports


def is_local_port_free(port: int, host: str = "127.0.0.1") -> bool:
    """Return True if `host:port` can be bound right now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def get_allocated_db_ports(db: Session, *, exclude_deployment_id: str | None = None) -> set[int]:
    """Return host_ports currently assigned to non-failed, non-destroyed private deployments."""
    used: set[int] = set()
    rows = db.scalars(select(Deployment).where(Deployment.target == "private")).all()
    for row in rows:
        if exclude_deployment_id and row.id == exclude_deployment_id:
            continue
        if row.status == "failed":
            continue
        cfg = row.config or {}
        if cfg.get("destroyed") is True:
            continue
        raw_port = cfg.get("host_port")
        if isinstance(raw_port, int) and 1 <= raw_port <= 65535:
            used.add(raw_port)
        elif isinstance(raw_port, str) and raw_port.isdigit():
            used.add(int(raw_port))
    return used


def allocate_host_port(
    db: Session,
    *,
    existing_nat_ports: set[int] | None = None,
    preferred_port: int | None = None,
    exclude_deployment_id: str | None = None,
    port_start: int = DEFAULT_PORT_START,
    port_end: int = DEFAULT_PORT_END,
    check_socket: bool = True,
) -> int:
    """Pick a unique free localhost port for a deployed app on Ubuntu-Dev."""
    used = set(RESERVED_PORTS)
    used.update(get_allocated_db_ports(db, exclude_deployment_id=exclude_deployment_id))
    if existing_nat_ports:
        used.update(existing_nat_ports)

    if (
        preferred_port is not None
        and 1024 <= preferred_port <= 65535
        and preferred_port not in used
        and (not check_socket or is_local_port_free(preferred_port))
    ):
        return preferred_port

    for port in range(port_start, port_end + 1):
        if port in used:
            continue
        if check_socket and not is_local_port_free(port):
            continue
        return port

    raise RuntimeError(
        f"No free host ports available in range {port_start}-{port_end}. "
        "Destroy unused deployments to free ports."
    )
