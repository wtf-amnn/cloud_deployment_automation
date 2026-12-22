#!/usr/bin/env python3
"""Universal GitHub repository detector and Docker deployer (pure stdlib).

Runs on the target Linux host (Ubuntu-Dev VirtualBox VM or AWS EC2) to build
and run ANY user-submitted repository instead of a hardcoded sample-app.

Supported layouts (in priority order):
  1. Docker Compose (only if `docker compose` CLI is installed on the host)
  2. Full-stack monorepo (`frontend`/`client`/`web`/`ui` + `backend`/`server`/`api`)
     served behind a single Nginx reverse-proxy URL (`/api/` -> backend, `/` -> frontend)
  3. Root `Dockerfile`
  4. Single frontend app (Vite, CRA, React, Vue, Svelte, Angular, Next.js, static HTML)
  5. Single Node.js backend (`package.json`)
  6. Single Python backend (`requirements.txt`, `pyproject.toml`, `manage.py`, `main.py`, `app.py`, `wsgi.py`)

Outputs a final machine-readable line prefixed with `CDA_RESULT:` followed by JSON.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

APP_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
EXPOSE_RE = re.compile(r"^\s*EXPOSE\s+(.+)$", re.IGNORECASE | re.MULTILINE)
PORT_NUM_RE = re.compile(r"(\d{2,5})")

FRONTEND_DIR_CANDIDATES = ("frontend", "client", "web", "ui")
BACKEND_DIR_CANDIDATES = ("backend", "server", "api")

FRONTEND_DEPS = {
    "react",
    "react-dom",
    "vite",
    "react-scripts",
    "vue",
    "svelte",
    "@sveltejs/kit",
    "@angular/core",
    "astro",
    "solid-js",
}
NEXT_DEPS = {"next"}

IGNORE_BUILD_FILES = """node_modules
.git
.venv
venv
__pycache__
.pytest_cache
.next
dist
build
"""


class DeployError(RuntimeError):
    """Raised when a repo cannot be detected, built, started, or verified."""

    def __init__(self, message: str, *, details: dict | None = None) -> None:
        super().__init__(message)
        self.details = details or {}


def log(msg: str) -> None:
    print(f"[cda-deploy] {msg}", flush=True)


def run(
    argv: list[str],
    *,
    cwd: Path | None = None,
    check: bool = True,
    timeout: int = 600,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(
        argv,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )
    if check and res.returncode != 0:
        combined = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
        tail = "\n".join(combined.splitlines()[-40:])
        raise DeployError(f"Command failed (rc={res.returncode}): {' '.join(argv[:5])}\n{tail}")
    return res


def validate_app_id(app_id: str) -> str:
    cleaned = app_id.strip().lower()
    if not APP_ID_RE.match(cleaned):
        raise DeployError(f"Invalid app_id '{app_id}'. Expected lowercase alphanumeric + dashes.")
    return cleaned


def validate_port(port: int) -> int:
    if not (1 <= port <= 65535):
        raise DeployError(f"Invalid port {port}.")
    return port


def read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def get_pkg_deps(pkg: dict) -> set[str]:
    deps: set[str] = set()
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        val = pkg.get(key)
        if isinstance(val, dict):
            deps.update(str(k).lower() for k in val.keys())
    return deps


def detect_dockerfile_port(dockerfile: Path, default: int = 8080) -> int:
    try:
        content = dockerfile.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return default
    for match in EXPOSE_RE.finditer(content):
        nums = PORT_NUM_RE.findall(match.group(1))
        for raw in nums:
            p = int(raw)
            if 1 <= p <= 65535:
                return p
    return default


def detect_node_port(project_dir: Path, default: int = 3000) -> int:
    for name in ("server.js", "index.js", "app.js", "src/server.js", "src/index.js", "src/app.js"):
        p = project_dir / name
        if p.is_file():
            try:
                txt = p.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            m = re.search(r"PORT\s*(?:\|\||\?\?|=)\s*(\d{2,5})", txt)
            if m:
                port = int(m.group(1))
                if 1 <= port <= 65535:
                    return port
            m = re.search(r"\.listen\(\s*(\d{2,5})", txt)
            if m:
                port = int(m.group(1))
                if 1 <= port <= 65535:
                    return port
    return default


def detect_python_deps(project_dir: Path) -> str:
    chunks: list[str] = []
    for name in ("requirements.txt", "pyproject.toml", "Pipfile"):
        p = project_dir / name
        if p.is_file():
            try:
                chunks.append(p.read_text(encoding="utf-8", errors="replace").lower())
            except Exception:
                pass
    return "\n".join(chunks)


def is_buildable_dir(d: Path) -> bool:
    if not d.is_dir():
        return False
    markers = (
        "Dockerfile",
        "dockerfile",
        "package.json",
        "requirements.txt",
        "pyproject.toml",
        "app.py",
        "main.py",
        "manage.py",
        "index.html",
    )
    return any((d / m).is_file() for m in markers)


def find_dockerfile(d: Path) -> Path | None:
    for name in ("Dockerfile", "dockerfile"):
        p = d / name
        if p.is_file():
            return p
    return None


def ensure_dockerignore(d: Path) -> None:
    di = d / ".dockerignore"
    if not di.exists():
        di.write_text(IGNORE_BUILD_FILES, encoding="utf-8")


def detect_component_kind(d: Path) -> dict:
    """Inspect a single directory (root or service subdir) and describe how to build it."""
    df = find_dockerfile(d)
    if df is not None:
        return {
            "kind": "dockerfile",
            "dockerfile": df.name,
            "container_port": detect_dockerfile_port(df, 8080),
        }

    pkg_path = d / "package.json"
    if pkg_path.is_file():
        pkg = read_json(pkg_path) or {}
        deps = get_pkg_deps(pkg)
        scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}

        if deps & NEXT_DEPS:
            return {"kind": "nextjs", "container_port": 3000, "scripts": scripts}

        has_build = "build" in scripts
        if (deps & FRONTEND_DEPS) or (has_build and (d / "index.html").is_file()):
            return {
                "kind": "spa",
                "container_port": 80,
                "scripts": scripts,
                "has_build": has_build,
            }

        return {
            "kind": "node-backend",
            "container_port": detect_node_port(d, 3000),
            "scripts": scripts,
            "main": str(pkg.get("main") or ""),
        }

    py_markers = ("requirements.txt", "pyproject.toml", "manage.py", "main.py", "app.py", "wsgi.py", "server.py")
    if any((d / m).is_file() for m in py_markers):
        py_deps = detect_python_deps(d)
        if (d / "manage.py").is_file():
            return {"kind": "python-django", "container_port": 8000, "py_deps": py_deps}
        if "fastapi" in py_deps or _file_contains(d / "main.py", "FastAPI") or _file_contains(d / "app.py", "FastAPI"):
            entry = "app:app" if _file_contains(d / "app.py", "FastAPI") else "main:app"
            if (d / "app" / "main.py").is_file() and _file_contains(d / "app" / "main.py", "FastAPI"):
                entry = "app.main:app"
            return {"kind": "python-fastapi", "container_port": 8000, "entry": entry, "py_deps": py_deps}
        if "flask" in py_deps or _file_contains(d / "app.py", "Flask") or _file_contains(d / "main.py", "Flask"):
            target = "wsgi:app" if (d / "wsgi.py").is_file() else ("app:app" if (d / "app.py").is_file() else "main:app")
            return {"kind": "python-flask", "container_port": 5000, "entry": target, "py_deps": py_deps}
        entry_file = (
            "app.py"
            if (d / "app.py").is_file()
            else ("main.py" if (d / "main.py").is_file() else ("server.py" if (d / "server.py").is_file() else "run.py"))
        )
        return {"kind": "python-generic", "container_port": 8000, "entry_file": entry_file, "py_deps": py_deps}

    if (d / "index.html").is_file():
        return {"kind": "static-html", "container_port": 80}

    if find_compose_file(d) and not has_docker_compose():
        cf = find_compose_file(d)
        raise DeployError(
            f"Found '{cf.name}' in '{d.name}', but the 'docker compose' CLI plugin is not installed on this host, "
            "and no root Dockerfile or frontend/+backend/ structure could be auto-detected. "
            "Install the Docker Compose plugin or add a root Dockerfile."
        )

    raise DeployError(
        f"Cannot auto-detect a buildable app in '{d.name}'. "
        "Supported: Dockerfile, React/Vite/CRA/Next.js/static HTML, Node.js, or Python (FastAPI/Flask/Django)."
    )


def _file_contains(path: Path, token: str) -> bool:
    if not path.is_file():
        return False
    try:
        return token in path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return False


def write_nginx_spa_conf(path: Path, *, proxy_backend: tuple[str, int] | None = None, proxy_frontend: tuple[str, int] | None = None) -> None:
    api_block = ""
    if proxy_backend:
        b_host, b_port = proxy_backend
        api_block = f"""
    location /api/ {{
        proxy_pass http://{b_host}:{b_port};
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }}
"""
    if proxy_frontend:
        f_host, f_port = proxy_frontend
        root_block = f"""
    location / {{
        proxy_pass http://{f_host}:{f_port};
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }}
"""
    else:
        root_block = """
    root /usr/share/nginx/html;
    index index.html index.htm;
    location / {
        try_files $uri $uri/ /index.html;
    }
"""
    conf = f"""server {{
    listen 80;
    server_name _;
    client_max_body_size 50m;
{api_block}{root_block}
}}
"""
    path.write_text(conf, encoding="utf-8")


def generate_dockerfile(d: Path, info: dict, *, nginx_conf_name: str | None = None) -> tuple[str, int]:
    """Generate a Dockerfile in `d` (named `.cda.Dockerfile`) and return (filename, container_port)."""
    kind = info["kind"]
    ensure_dockerignore(d)
    df_name = ".cda.Dockerfile"

    if kind == "static-html":
        conf_name = nginx_conf_name or ".cda.nginx.conf"
        if not (d / conf_name).exists():
            write_nginx_spa_conf(d / conf_name)
        content = f"""FROM nginx:alpine
COPY {conf_name} /etc/nginx/conf.d/default.conf
COPY . /usr/share/nginx/html
EXPOSE 80
"""
        (d / df_name).write_text(content, encoding="utf-8")
        return df_name, 80

    if kind == "spa":
        conf_name = nginx_conf_name or ".cda.nginx.conf"
        if not (d / conf_name).exists():
            write_nginx_spa_conf(d / conf_name)
        has_build = bool(info.get("has_build", True))
        build_step = "RUN npm run build" if has_build else 'RUN echo "No build script; copying static files"'
        # Auto-pick common SPA output folder at Docker build time
        content = f"""FROM node:20-alpine AS builder
WORKDIR /app
COPY package*.json ./
RUN (npm ci --legacy-peer-deps --no-audit --no-fund || npm install --legacy-peer-deps --no-audit --no-fund)
COPY . .
ENV CI=false
{build_step}
RUN mkdir -p /out && \\
    if [ -d dist ]; then cp -r dist/. /out/; \\
    elif [ -d build ]; then cp -r build/. /out/; \\
    elif [ -d out ]; then cp -r out/. /out/; \\
    elif [ -d www ]; then cp -r www/. /out/; \\
    elif [ -f index.html ]; then tar --exclude='./node_modules' --exclude='./.git' --exclude='./.cda*' -cf - . | tar -xf - -C /out/; \\
    else echo "ERROR: no dist/build/out directory produced" >&2; exit 1; fi

FROM nginx:alpine
COPY {conf_name} /etc/nginx/conf.d/default.conf
COPY --from=builder /out /usr/share/nginx/html
EXPOSE 80
"""
        (d / df_name).write_text(content, encoding="utf-8")
        return df_name, 80

    if kind == "nextjs":
        content = """FROM node:20-alpine
WORKDIR /app
COPY package*.json ./
RUN (npm ci --legacy-peer-deps --no-audit --no-fund || npm install --legacy-peer-deps --no-audit --no-fund)
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build
ENV NODE_ENV=production
ENV PORT=3000
ENV HOSTNAME=0.0.0.0
EXPOSE 3000
CMD ["sh", "-c", "npm run start -- -H 0.0.0.0 -p 3000"]
"""
        (d / df_name).write_text(content, encoding="utf-8")
        return df_name, 3000

    if kind == "node-backend":
        port = int(info["container_port"])
        scripts = info.get("scripts") or {}
        has_build = "build" in scripts
        if "start" in scripts:
            start_cmd = '["npm", "start"]'
        else:
            candidates = [
                info.get("main") or "",
                "dist/server.js",
                "dist/index.js",
                "build/index.js",
                "server.js",
                "index.js",
                "app.js",
                "src/server.js",
                "src/index.js",
            ]
            entry = next((c for c in candidates if c and (d / c).is_file()), "index.js")
            start_cmd = json.dumps(["node", entry])
        if has_build:
            install_line = "RUN (npm ci --legacy-peer-deps --no-audit --no-fund || npm install --legacy-peer-deps --no-audit --no-fund)"
            build_line = "RUN npm run build"
        else:
            install_line = "RUN (npm ci --omit=dev --legacy-peer-deps || npm install --omit=dev --legacy-peer-deps)"
            build_line = ""
        content = f"""FROM node:20-alpine
WORKDIR /app
COPY package*.json ./
{install_line}
COPY . .
{build_line}
ENV NODE_ENV=production
ENV PORT={port}
ENV HOST=0.0.0.0
EXPOSE {port}
CMD {start_cmd}
"""
        (d / df_name).write_text(content, encoding="utf-8")
        return df_name, port

    if kind in ("python-fastapi", "python-flask", "python-django", "python-generic"):
        port = int(info["container_port"])
        install_lines = []
        if (d / "requirements.txt").is_file():
            install_lines.append("COPY requirements.txt ./")
            install_lines.append("RUN pip install --no-cache-dir -r requirements.txt")
        elif (d / "pyproject.toml").is_file():
            install_lines.append("COPY . .")
            install_lines.append("RUN pip install --no-cache-dir .")
        install_block = "\n".join(install_lines)
        if kind == "python-fastapi":
            entry = info["entry"]
            extra_pip = "RUN pip install --no-cache-dir uvicorn fastapi"
            cmd = json.dumps(["uvicorn", entry, "--host", "0.0.0.0", "--port", str(port)])
        elif kind == "python-flask":
            entry = info["entry"]
            extra_pip = "RUN pip install --no-cache-dir gunicorn"
            cmd = json.dumps(["gunicorn", "--bind", f"0.0.0.0:{port}", entry])
        elif kind == "python-django":
            extra_pip = ""
            cmd = json.dumps(["python", "manage.py", "runserver", f"0.0.0.0:{port}"])
        else:
            extra_pip = ""
            cmd = json.dumps(["python", info["entry_file"]])
        content = f"""FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PORT={port}
{install_block}
{extra_pip}
COPY . .
EXPOSE {port}
CMD {cmd}
"""
        (d / df_name).write_text(content, encoding="utf-8")
        return df_name, port

    raise DeployError(f"Unsupported component kind '{kind}'.")


def find_compose_file(src: Path) -> Path | None:
    for name in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
        p = src / name
        if p.is_file():
            return p
    return None


def has_docker_compose() -> bool:
    res = run(["docker", "compose", "version"], check=False)
    return res.returncode == 0


def find_fullstack_dirs(src: Path) -> tuple[Path, Path] | None:
    fe = next((src / name for name in FRONTEND_DIR_CANDIDATES if is_buildable_dir(src / name)), None)
    be = next((src / name for name in BACKEND_DIR_CANDIDATES if is_buildable_dir(src / name)), None)
    if fe and be:
        return fe, be
    return None


def remove_app_resources(app_id: str) -> None:
    # Remove any containers tagged with cda.app_id=<app_id>
    res = run(["docker", "ps", "-aq", "--filter", f"label=cda.app_id={app_id}"], check=False)
    cids = [c.strip() for c in res.stdout.splitlines() if c.strip()]
    if cids:
        log(f"Removing existing containers for {app_id}: {', '.join(cids)}")
        run(["docker", "rm", "-f", *cids], check=False)

    # Also clean up well-known container names just in case
    for name in (
        f"cda-{app_id}",
        f"cda-{app_id}-frontend",
        f"cda-{app_id}-frontend-app",
        f"cda-{app_id}-backend",
    ):
        run(["docker", "rm", "-f", name], check=False)

    run(["docker", "network", "rm", f"cda-net-{app_id}"], check=False)


def remove_app_images(app_id: str) -> None:
    res = run(["docker", "images", "-q", "--filter", f"label=cda.app_id={app_id}"], check=False)
    imgs = sorted({i.strip() for i in res.stdout.splitlines() if i.strip()})
    if imgs:
        run(["docker", "rmi", "-f", *imgs], check=False)


def ensure_ufw_rule(port: int, ufw_from: str, app_id: str) -> None:
    if not ufw_from:
        return
    net = ipaddress.ip_network(ufw_from, strict=False)
    status = run(["sudo", "-n", "ufw", "status"], check=False)
    if status.returncode != 0 or "Status: active" not in status.stdout:
        return
    run(
        [
            "sudo",
            "-n",
            "ufw",
            "allow",
            "in",
            "from",
            str(net),
            "to",
            "any",
            "port",
            str(port),
            "proto",
            "tcp",
            "comment",
            f"CDA app {app_id}",
        ],
        check=False,
    )


def remove_ufw_rule(port: int | None, ufw_from: str) -> None:
    if not port or not ufw_from:
        return
    net = ipaddress.ip_network(ufw_from, strict=False)
    run(
        [
            "sudo",
            "-n",
            "ufw",
            "delete",
            "allow",
            "in",
            "from",
            str(net),
            "to",
            "any",
            "port",
            str(port),
            "proto",
            "tcp",
        ],
        check=False,
    )


def docker_build(context: Path, dockerfile: str, tag: str, app_id: str) -> None:
    log(f"Building Docker image {tag} from {context.name}/{dockerfile}...")
    run(
        [
            "docker",
            "build",
            "--network=host",
            "--label",
            f"cda.app_id={app_id}",
            "-f",
            str(context / dockerfile),
            "-t",
            tag,
            str(context),
        ],
        timeout=900,
    )


def get_container_logs_tail(name: str, lines: int = 40) -> str:
    res = run(["docker", "logs", "--tail", str(lines), name], check=False)
    return ((res.stdout or "") + "\n" + (res.stderr or "")).strip()


def _any_container_running(containers: list[str]) -> bool:
    if not containers:
        return True
    for c in containers:
        res = run(["docker", "inspect", "-f", "{{.State.Running}}", c], check=False)
        if res.returncode == 0 and res.stdout.strip() == "true":
            return True
    return False


def wait_for_http(host_port: int, containers: list[str], timeout_sec: int = 60) -> tuple[bool, int | None, str]:
    deadline = time.time() + timeout_sec
    last_err = ""
    probes = ("/health", "/api/health", "/", "/docs")
    while time.time() < deadline:
        if not _any_container_running(containers):
            logs_dump = "\n".join(
                f"--- {c} ---\n{get_container_logs_tail(c)}" for c in containers
            )
            return False, None, f"Container exited before becoming ready.\n{logs_dump}".strip()
        for path in probes:
            url = f"http://127.0.0.1:{host_port}{path}"
            try:
                req = urllib.request.Request(url, method="GET")
                with urllib.request.urlopen(req, timeout=4) as resp:
                    if 200 <= resp.status < 400:
                        return True, resp.status, url
            except urllib.error.HTTPError as exc:
                if path in ("/health", "/api/health", "/docs") and exc.code in (404, 405):
                    continue
                if 200 <= exc.code < 400:
                    return True, exc.code, url
                last_err = f"HTTP {exc.code} from {url}"
            except Exception as exc:
                last_err = str(exc)
        time.sleep(2)

    logs_dump = "\n".join(
        f"--- {c} ---\n{get_container_logs_tail(c)}" for c in containers
    )
    return False, None, f"{last_err}\n{logs_dump}".strip()


def deploy(args: argparse.Namespace) -> dict:
    app_id = validate_app_id(args.app_id)
    src = Path(args.src).resolve()
    host_port = validate_port(args.host_port)
    preferred_port = validate_port(args.app_port) if args.app_port else None

    if not src.is_dir():
        raise DeployError(f"Source directory not found: {src}")

    # Clean up prior resources for this same app_id ONLY (never touches other deployed apps)
    remove_app_resources(app_id)
    containers: list[str] = []
    detected_stack = ""

    compose_file = find_compose_file(src)
    if compose_file and has_docker_compose():
        log(f"Detected {compose_file.name} and docker compose CLI is available.")
        run(["docker", "compose", "-p", f"cda-{app_id}", "-f", str(compose_file), "up", "-d", "--build"], cwd=src, timeout=900)
        ps = run(["docker", "compose", "-p", f"cda-{app_id}", "-f", str(compose_file), "ps", "-q"], cwd=src, check=False)
        containers = [c.strip() for c in ps.stdout.splitlines() if c.strip()]
        detected_stack = f"docker-compose ({compose_file.name})"
        # Inspect published host ports so health check / resource_endpoint match the compose file
        for cid in containers:
            p_res = run(["docker", "port", cid], check=False)
            for line in (p_res.stdout or "").splitlines():
                m = re.search(r":(\d+)\s*$", line.strip())
                if m:
                    detected_port = int(m.group(1))
                    if 1 <= detected_port <= 65535:
                        host_port = detected_port
                        break
            if host_port != validate_port(args.host_port):
                break
    else:
        fullstack = find_fullstack_dirs(src)
        root_df = find_dockerfile(src)

        if fullstack and root_df is None:
            fe_dir, be_dir = fullstack
            fe_info = detect_component_kind(fe_dir)
            be_info = detect_component_kind(be_dir)
            detected_stack = f"fullstack ({fe_dir.name}:{fe_info['kind']} + {be_dir.name}:{be_info['kind']})"
            log(f"Detected full-stack repo: frontend={fe_dir.name} ({fe_info['kind']}), backend={be_dir.name} ({be_info['kind']})")

            network = f"cda-net-{app_id}"
            run(["docker", "network", "create", network])

            # 1) Backend container
            be_name = f"cda-{app_id}-backend"
            be_tag = f"cda-{app_id}-backend:latest"
            if be_info["kind"] == "dockerfile":
                be_df, be_port = be_info["dockerfile"], int(be_info["container_port"])
            else:
                be_df, be_port = generate_dockerfile(be_dir, be_info)
            docker_build(be_dir, be_df, be_tag, app_id)
            run(
                [
                    "docker",
                    "run",
                    "-d",
                    "--name",
                    be_name,
                    "--label",
                    f"cda.app_id={app_id}",
                    "--network",
                    network,
                    "--restart",
                    "unless-stopped",
                    "-e",
                    f"PORT={be_port}",
                    "-e",
                    "HOST=0.0.0.0",
                    be_tag,
                ]
            )
            containers.append(be_name)

            # 2) Frontend container (+ Nginx reverse proxy so /api/ routes cleanly to backend)
            fe_name = f"cda-{app_id}-frontend"
            if fe_info["kind"] in ("spa", "static-html"):
                fe_tag = f"cda-{app_id}-frontend:latest"
                write_nginx_spa_conf(
                    fe_dir / ".cda.nginx.conf",
                    proxy_backend=(be_name, be_port),
                )
                fe_df, _ = generate_dockerfile(fe_dir, fe_info, nginx_conf_name=".cda.nginx.conf")
                docker_build(fe_dir, fe_df, fe_tag, app_id)
                run(
                    [
                        "docker",
                        "run",
                        "-d",
                        "--name",
                        fe_name,
                        "--label",
                        f"cda.app_id={app_id}",
                        "--network",
                        network,
                        "--restart",
                        "unless-stopped",
                        "-p",
                        f"0.0.0.0:{host_port}:80",
                        fe_tag,
                    ]
                )
                containers.append(fe_name)
            else:
                fe_app_name = f"cda-{app_id}-frontend-app"
                fe_tag = f"cda-{app_id}-frontend:latest"
                if fe_info["kind"] == "dockerfile":
                    fe_df, fe_port = fe_info["dockerfile"], int(fe_info["container_port"])
                else:
                    fe_df, fe_port = generate_dockerfile(fe_dir, fe_info)
                docker_build(fe_dir, fe_df, fe_tag, app_id)
                run(
                    [
                        "docker",
                        "run",
                        "-d",
                        "--name",
                        fe_app_name,
                        "--label",
                        f"cda.app_id={app_id}",
                        "--network",
                        network,
                        "--restart",
                        "unless-stopped",
                        fe_tag,
                    ]
                )
                containers.append(fe_app_name)

                proxy_dir = src / ".cda-proxy"
                proxy_dir.mkdir(exist_ok=True)
                write_nginx_spa_conf(
                    proxy_dir / "default.conf",
                    proxy_backend=(be_name, be_port),
                    proxy_frontend=(fe_app_name, fe_port),
                )
                (proxy_dir / "Dockerfile").write_text(
                    "FROM nginx:alpine\nCOPY default.conf /etc/nginx/conf.d/default.conf\nEXPOSE 80\n",
                    encoding="utf-8",
                )
                proxy_tag = f"cda-{app_id}-proxy:latest"
                docker_build(proxy_dir, "Dockerfile", proxy_tag, app_id)
                run(
                    [
                        "docker",
                        "run",
                        "-d",
                        "--name",
                        fe_name,
                        "--label",
                        f"cda.app_id={app_id}",
                        "--network",
                        network,
                        "--restart",
                        "unless-stopped",
                        "-p",
                        f"0.0.0.0:{host_port}:80",
                        proxy_tag,
                    ]
                )
                containers.append(fe_name)
        else:
            info = detect_component_kind(src)
            if info["kind"] == "dockerfile":
                df_name = info["dockerfile"]
                container_port = int(info["container_port"])
                if preferred_port and not EXPOSE_RE.search((src / df_name).read_text(encoding="utf-8", errors="replace")):
                    container_port = preferred_port
            else:
                df_name, container_port = generate_dockerfile(src, info)

            detected_stack = info["kind"]
            log(f"Detected single-app repo: {detected_stack} (container port {container_port})")
            cname = f"cda-{app_id}"
            tag = f"cda-{app_id}:latest"
            docker_build(src, df_name, tag, app_id)
            run(
                [
                    "docker",
                    "run",
                    "-d",
                    "--name",
                    cname,
                    "--label",
                    f"cda.app_id={app_id}",
                    "--restart",
                    "unless-stopped",
                    "-e",
                    f"PORT={container_port}",
                    "-e",
                    "HOST=0.0.0.0",
                    "-p",
                    f"0.0.0.0:{host_port}:{container_port}",
                    tag,
                ]
            )
            containers.append(cname)

    ensure_ufw_rule(host_port, args.ufw_from, app_id)

    ok, status_code, detail = wait_for_http(host_port, containers, timeout_sec=60)
    if not ok:
        raise DeployError(
            f"Container started for '{detected_stack}', but HTTP readiness check on port {host_port} failed.\n{detail}",
            details={"detected_stack": detected_stack, "containers": containers, "host_port": host_port},
        )

    return {
        "ok": True,
        "app_id": app_id,
        "host_port": host_port,
        "detected_stack": detected_stack,
        "containers": containers,
        "health_status_code": status_code,
        "health_url": detail,
    }


def destroy(args: argparse.Namespace) -> dict:
    app_id = validate_app_id(args.app_id)
    remove_app_resources(app_id)
    remove_app_images(app_id)
    remove_ufw_rule(args.host_port, args.ufw_from)
    app_dir = Path(args.base_dir).expanduser() / app_id
    base_resolved = Path(args.base_dir).expanduser().resolve()
    if app_dir.exists() and str(app_dir.resolve()).startswith(str(base_resolved)):
        shutil.rmtree(app_dir, ignore_errors=True)
    return {"ok": True, "destroyed": True, "app_id": app_id}


def main() -> int:
    parser = argparse.ArgumentParser(description="Universal Docker repo deployer")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_dep = sub.add_parser("deploy")
    p_dep.add_argument("--app-id", required=True)
    p_dep.add_argument("--src", required=True)
    p_dep.add_argument("--host-port", type=int, required=True)
    p_dep.add_argument("--app-port", type=int, default=None)
    p_dep.add_argument("--ufw-from", default="")

    p_des = sub.add_parser("destroy")
    p_des.add_argument("--app-id", required=True)
    p_des.add_argument("--host-port", type=int, default=None)
    p_des.add_argument("--ufw-from", default="")
    p_des.add_argument("--base-dir", default=str(Path.home() / "cda-apps"))

    args = parser.parse_args()
    try:
        result = deploy(args) if args.cmd == "deploy" else destroy(args)
        print(f"CDA_RESULT:{json.dumps(result)}", flush=True)
        return 0
    except DeployError as exc:
        payload = {"ok": False, "error": str(exc), **exc.details}
        print(f"CDA_RESULT:{json.dumps(payload)}", flush=True)
        return 1
    except Exception as exc:
        payload = {"ok": False, "error": str(exc)}
        print(f"CDA_RESULT:{json.dumps(payload)}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
