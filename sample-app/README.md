# Sample Application

Minimal containerized Python/Flask service served with Gunicorn. This is the application built, deployed, and health-checked by the Jenkins pipeline in Phases 4 (private hypervisor) and 5 (AWS EC2).

## Endpoints

| Route | Response | Purpose |
|---|---|---|
| `GET /` | `200 text/html` | Displays app name, version, build SHA, and uptime for visual verification |
| `GET /health` | `200 application/json` | Returns `status`, `app`, `version`, `build`, and `uptime_seconds` |

Configuration environment variables (all optional):
- `APP_VERSION` (default `0.1.0`)
- `BUILD_SHA` (default `dev`)
- `PORT` (default `8080`)

## Image Naming & Tagging Convention

- **Local development:** `sample-app:dev`
- **Jenkins pipeline builds (Phases 4–5):** `sample-app:<git-short-sha>`
  - Example: `docker build --build-arg BUILD_SHA=$(git rev-parse --short HEAD) -t sample-app:$(git rev-parse --short HEAD) sample-app/`
  - Using the short Git SHA makes every deployed container traceable to the exact source commit without relying on a mutable `:latest` tag.

## Run Locally (Outside Docker)

```powershell
# Install dev dependencies into sample-app/.venv
uv venv sample-app\.venv --python 3.12
uv pip install --python sample-app\.venv\Scripts\python.exe -r sample-app\requirements-dev.txt

# Run tests
sample-app\.venv\Scripts\pytest sample-app\tests -v

# Run dev server on 127.0.0.1:8080
sample-app\.venv\Scripts\python sample-app\app.py
```

## Build & Verify Docker Image

```powershell
docker build -t sample-app:dev sample-app/
docker run -d --name sample-app-dev -p 8080:8080 sample-app:dev
curl http://localhost:8080/health
docker exec sample-app-dev whoami
docker rm -f sample-app-dev
```

Notes:
- Runs as non-root user `appuser` (UID `10001`).
- Uses a multi-stage `python:3.12-slim` build so only the `/opt/venv` runtime packages and `app.py` enter the final image.
- `.dockerignore` excludes `tests/`, `requirements-dev.txt`, local caches, `.venv/`, `.env*`, docs, and `.git/`.
