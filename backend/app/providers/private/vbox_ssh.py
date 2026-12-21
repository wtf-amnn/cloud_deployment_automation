"""VirtualBox + SSH transport for PrivateHypervisorProvider.

IMPORTANT HONESTY NOTE (per agent.md section 3):
agent.md prefers Proxmox VE or libvirt/KVM for the private hypervisor adapter.
Oracle VirtualBox is a local desktop hypervisor, NOT Proxmox VE or libvirt/KVM.
This transport lets the project run real Docker deployments, HTTP health checks,
and real UFW host-firewall plan -> apply -> verify over localhost-only SSH NAT
port forwarding against the owner's existing `Ubuntu-Dev` VM. It never fakes
results and never deletes the VirtualBox VM itself (delete removes only the
managed sample-app Docker container).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import ipaddress
import re
import shlex
import subprocess

from app.providers.base import FirewallRuleSpec, ResourceStatus, VmSpec

CommandRunner = Callable[..., subprocess.CompletedProcess[str]]

DEFAULT_VBOXMANAGE_PATH = r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe"
DEFAULT_CONTAINER_NAME = "sample-app"

_UFW_LINE_RE = re.compile(
    r"^(?:\[\s*(?P<num>\d+)\]\s+)?"
    r"(?P<to>.+?)\s{2,}"
    r"(?P<action>ALLOW|DENY|REJECT)\s+(?P<dir>IN|OUT|FWD)\s+"
    r"(?P<from>[^#]+?)"
    r"(?:\s+#\s*(?P<comment>.*))?$"
)

_PORT_PROTO_RE = re.compile(
    r"^(?P<start>\d+)(?::(?P<end>\d+))?(?:/(?P<proto>tcp|udp))?(?:\s+\(v6\))?$",
    re.IGNORECASE,
)

_SAFE_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")
_SAFE_IMAGE_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,127}$")


class VirtualBoxSshError(RuntimeError):
    """Raised when an SSH, Docker, UFW, or VBoxManage command fails."""


@dataclass(frozen=True)
class VirtualBoxSshConfig:
    """Non-secret connection settings for a local VirtualBox Linux guest over SSH.

    `ssh_key_path` is a filesystem path only — never key material.
    """

    vm_name: str = "Ubuntu-Dev"
    ssh_host: str = "127.0.0.1"
    ssh_port: int = 2222
    ssh_user: str = ""
    ssh_key_path: str = ""
    app_port: int = 8080
    container_name: str = DEFAULT_CONTAINER_NAME
    vboxmanage_path: str = DEFAULT_VBOXMANAGE_PATH
    connect_timeout_sec: int = 10

    @property
    def is_valid(self) -> bool:
        return bool(
            self.vm_name.strip()
            and self.ssh_host.strip()
            and 1 <= self.ssh_port <= 65535
            and self.ssh_user.strip()
            and self.ssh_key_path.strip()
        )


def _normalize_ufw_source(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.lower() == "anywhere":
        return "0.0.0.0/0"
    if cleaned.lower() == "anywhere (v6)":
        return "::/0"
    cleaned = re.sub(r"\s+\(v6\)$", "", cleaned, flags=re.IGNORECASE).strip()
    try:
        net = ipaddress.ip_network(cleaned, strict=False)
        return str(net)
    except ValueError:
        return cleaned


def parse_ufw_status(output: str) -> list[FirewallRuleSpec]:
    """Parse real `ufw status` or `ufw status numbered` output into FirewallRuleSpec items."""
    rules: list[FirewallRuleSpec] = []
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(("Status:", "Logging:", "Default:", "To ", "--")):
            continue

        match = _UFW_LINE_RE.match(line)
        if not match:
            continue

        raw_dir = match.group("dir").upper()
        if raw_dir == "FWD":
            continue
        direction = "inbound" if raw_dir == "IN" else "outbound"
        action = "allow" if match.group("action").upper() == "ALLOW" else "deny"

        to_field = match.group("to").strip()
        port_match = _PORT_PROTO_RE.match(to_field)
        if not port_match:
            # Skip non-port named/application rules we cannot safely normalize.
            continue

        port_start = int(port_match.group("start"))
        port_end = int(port_match.group("end")) if port_match.group("end") else port_start
        protocol = (port_match.group("proto") or "tcp").lower()

        source_cidr = _normalize_ufw_source(match.group("from"))
        comment = match.group("comment")
        rules.append(
            FirewallRuleSpec(
                rule_id=match.group("num"),
                direction=direction,
                protocol=protocol,
                port_start=port_start,
                port_end=port_end,
                source_cidr=source_cidr,
                action=action,
                description=comment.strip() if comment else None,
            )
        )
    return rules


def build_ufw_command(operation: str, rule: FirewallRuleSpec) -> list[str]:
    """Build a strictly validated, shell-injection-safe `sudo -n ufw ...` argv list."""
    if operation not in ("add", "delete"):
        raise ValueError(
            f"UFW command builder supports 'add' and 'delete', got '{operation}'."
        )
    if rule.direction not in ("inbound", "outbound"):
        raise ValueError(f"Unsupported direction '{rule.direction}'.")
    if rule.action not in ("allow", "deny"):
        raise ValueError(f"Unsupported action '{rule.action}'.")
    if rule.protocol not in ("tcp", "udp"):
        raise ValueError(
            "UFW CLI rule management supports tcp and udp rules; "
            "ICMP rules require /etc/ufw/before.rules."
        )
    if rule.port_start is None or not (1 <= rule.port_start <= 65535):
        raise ValueError(f"Invalid port_start '{rule.port_start}'.")
    port_end = rule.port_end if rule.port_end is not None else rule.port_start
    if not (rule.port_start <= port_end <= 65535):
        raise ValueError(f"Invalid port range '{rule.port_start}-{port_end}'.")

    network = ipaddress.ip_network(rule.source_cidr, strict=False)
    direction_token = "in" if rule.direction == "inbound" else "out"
    port_arg = str(rule.port_start) if port_end == rule.port_start else f"{rule.port_start}:{port_end}"

    argv = ["sudo", "-n", "ufw"]
    if operation == "delete":
        argv.append("delete")
    argv.extend(
        [
            rule.action,
            direction_token,
            "from",
            str(network),
            "to",
            "any",
            "port",
            port_arg,
            "proto",
            rule.protocol,
        ]
    )
    if operation == "add" and rule.description:
        # Keep comment short and printable; shlex.quote protects it over SSH.
        safe_comment = rule.description.strip()[:80]
        if safe_comment:
            argv.extend(["comment", safe_comment])
    return argv


class VirtualBoxSshTransport:
    """Real transport talking to an existing VirtualBox VM via VBoxManage + SSH (Docker + UFW)."""

    def __init__(
        self,
        config: VirtualBoxSshConfig,
        *,
        runner: CommandRunner | None = None,
    ) -> None:
        if not config.is_valid:
            raise ValueError(
                "VirtualBoxSshConfig requires vm_name, ssh_host, ssh_port, ssh_user, and ssh_key_path."
            )
        if not _SAFE_NAME_RE.match(config.container_name):
            raise ValueError(f"Invalid container_name '{config.container_name}'.")
        self.config = config
        self._runner = runner or subprocess.run

    def _run_ssh(self, remote_argv: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
        remote_cmd = shlex.join(remote_argv)
        ssh_argv = [
            "ssh",
            "-i",
            self.config.ssh_key_path,
            "-o",
            "BatchMode=yes",
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            f"ConnectTimeout={self.config.connect_timeout_sec}",
            "-p",
            str(self.config.ssh_port),
            f"{self.config.ssh_user}@{self.config.ssh_host}",
            remote_cmd,
        ]
        result = self._runner(
            ssh_argv,
            capture_output=True,
            text=True,
            timeout=max(30, self.config.connect_timeout_sec + 15),
        )
        if check and result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            raise VirtualBoxSshError(f"SSH command failed (rc={result.returncode}): {err}")
        return result

    def _run_vboxmanage(self, args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
        argv = [self.config.vboxmanage_path, *args]
        result = self._runner(argv, capture_output=True, text=True, timeout=30)
        if check and result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            raise VirtualBoxSshError(f"VBoxManage failed (rc={result.returncode}): {err}")
        return result

    def _get_vbox_vm_state(self) -> str:
        res = self._run_vboxmanage(
            ["showvminfo", self.config.vm_name, "--machinereadable"],
            check=False,
        )
        if res.returncode != 0:
            return "unknown"
        for line in res.stdout.splitlines():
            if line.startswith("VMState="):
                return line.split("=", 1)[1].strip().strip('"')
        return "unknown"

    def _get_container_state(self) -> str:
        res = self._run_ssh(
            ["docker", "inspect", "-f", "{{.State.Status}}", self.config.container_name],
            check=False,
        )
        if res.returncode != 0:
            return "missing"
        return res.stdout.strip() or "unknown"

    def create_vm(self, spec: VmSpec) -> ResourceStatus:
        """Deploy or verify the sample-app Docker container on the existing VirtualBox VM."""
        vm_state = self._get_vbox_vm_state()
        if vm_state != "running":
            raise VirtualBoxSshError(
                f"VirtualBox VM '{self.config.vm_name}' is not running (state={vm_state})."
            )

        image = str(spec.extra.get("image", "")).strip()
        if image:
            if not _SAFE_IMAGE_RE.match(image):
                raise ValueError(f"Invalid Docker image tag '{image}'.")
            self._run_ssh(["docker", "rm", "-f", self.config.container_name], check=False)
            self._run_ssh(
                [
                    "docker",
                    "run",
                    "-d",
                    "--name",
                    self.config.container_name,
                    "--restart",
                    "unless-stopped",
                    "-p",
                    f"{spec.app_port}:8080",
                    image,
                ]
            )

        container_state = self._get_container_state()
        endpoint = f"http://{self.config.ssh_host}:{spec.app_port}"
        return ResourceStatus(
            resource_id=f"vbox:{self.config.vm_name}",
            state="running" if container_state == "running" else vm_state,
            endpoint=endpoint if container_state == "running" else None,
            details={
                "provider": "virtualbox",
                "vm_name": self.config.vm_name,
                "vm_state": vm_state,
                "container_name": self.config.container_name,
                "container_state": container_state,
                "note": "Existing VirtualBox VM (not Proxmox VE or libvirt/KVM).",
            },
        )

    def fetch_vm_status(self, resource_id: str) -> ResourceStatus:
        vm_state = self._get_vbox_vm_state()
        container_state = "unknown"
        if vm_state == "running":
            container_state = self._get_container_state()
        return ResourceStatus(
            resource_id=resource_id or f"vbox:{self.config.vm_name}",
            state=vm_state,
            endpoint=(
                f"http://{self.config.ssh_host}:{self.config.app_port}"
                if container_state == "running"
                else None
            ),
            details={
                "provider": "virtualbox",
                "vm_name": self.config.vm_name,
                "vm_state": vm_state,
                "container_name": self.config.container_name,
                "container_state": container_state,
                "note": "Existing VirtualBox VM (not Proxmox VE or libvirt/KVM).",
            },
        )

    def start_vm(self, resource_id: str) -> ResourceStatus:
        state = self._get_vbox_vm_state()
        if state != "running":
            self._run_vboxmanage(["startvm", self.config.vm_name, "--type", "headless"])
        return self.fetch_vm_status(resource_id)

    def stop_vm(self, resource_id: str) -> ResourceStatus:
        state = self._get_vbox_vm_state()
        if state == "running":
            self._run_vboxmanage(["controlvm", self.config.vm_name, "acpipowerbutton"])
        return self.fetch_vm_status(resource_id)

    def delete_vm(self, resource_id: str) -> bool:
        """Safety: removes only the managed Docker container, NEVER the VirtualBox VM itself."""
        res = self._run_ssh(["docker", "rm", "-f", self.config.container_name], check=False)
        return res.returncode == 0

    def fetch_ufw_rules(self, resource_id: str) -> list[FirewallRuleSpec]:
        res = self._run_ssh(["sudo", "-n", "ufw", "status", "numbered"])
        return parse_ufw_status(res.stdout)

    def apply_ufw_rule(
        self, resource_id: str, operation: str, rule: FirewallRuleSpec
    ) -> bool:
        cmd = build_ufw_command(operation, rule)
        res = self._run_ssh(cmd, check=False)
        return res.returncode == 0
