"""FastAPI entrypoint for the Cloud Deployment Automation Platform.

INTENTIONALLY NO AUTHENTICATION:
This dashboard is a local-only educational prototype that binds strictly to
127.0.0.1 and is never exposed to the public internet (see agent.md section 3).
Every endpoint is intentionally reachable without credentials. Safety for
billable or destructive actions relies on explicit owner confirmation gates.
Do not bolt on user accounts or token middleware unless project scope changes.

Run locally bound to 127.0.0.1:
    uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
"""

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import connections, deployments, firewall, lambda_routes, providers
from app.core.config import get_allowed_origins, load_local_env

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000


def create_app() -> FastAPI:
    load_local_env()
    application = FastAPI(
        title="Cloud Deployment Automation Platform API",
        version=__version__,
        description=(
            "Local-only backend API for orchestrating deployments via Jenkins. "
            "Binds to 127.0.0.1 only and intentionally has no authentication."
        ),
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=get_allowed_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept"],
    )

    @application.get("/api/v1/health", tags=["health"])
    def health_check() -> dict[str, str]:
        """Return service health status, UTC timestamp, and API version."""
        return {
            "status": "healthy",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "version": __version__,
        }

    api_prefix = "/api/v1"
    application.include_router(providers.router, prefix=api_prefix)
    application.include_router(connections.router, prefix=api_prefix)
    application.include_router(deployments.router, prefix=api_prefix)
    application.include_router(firewall.router, prefix=api_prefix)
    application.include_router(lambda_routes.router, prefix=api_prefix)

    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host=DEFAULT_HOST, port=DEFAULT_PORT, reload=True)
