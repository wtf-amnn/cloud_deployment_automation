"""Minimal sample application for the Cloud Deployment Automation Platform.

Endpoints:
  GET /        Returns a simple HTML page with app name, version, build SHA, and uptime.
  GET /health  Returns JSON health status and uptime seconds.
"""

from html import escape
import os
import time

from flask import Flask, jsonify

APP_NAME = "Cloud Deploy Sample App"
APP_VERSION = os.getenv("APP_VERSION", "0.1.0")
BUILD_SHA = os.getenv("BUILD_SHA", "dev")
START_TIME = time.monotonic()


def get_uptime_seconds() -> float:
    return round(max(0.0, time.monotonic() - START_TIME), 3)


def create_app() -> Flask:
    application = Flask(__name__)

    @application.get("/health")
    def health():
        return (
            jsonify(
                {
                    "status": "healthy",
                    "app": APP_NAME,
                    "version": APP_VERSION,
                    "build": BUILD_SHA,
                    "uptime_seconds": get_uptime_seconds(),
                }
            ),
            200,
        )

    @application.get("/")
    def index():
        name = escape(APP_NAME)
        version = escape(APP_VERSION)
        build = escape(BUILD_SHA)
        uptime = get_uptime_seconds()
        html = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{name} v{version}</title>
    <style>
      body {{
        font-family: system-ui, -apple-system, sans-serif;
        background: #0f172a;
        color: #f1f5f9;
        display: grid;
        place-items: center;
        min-height: 100vh;
        margin: 0;
      }}
      main {{
        background: #1e293b;
        border: 1px solid #334155;
        border-radius: 10px;
        padding: 2rem 2.5rem;
        max-width: 480px;
        width: 90%;
      }}
      h1 {{ margin: 0 0 0.5rem 0; font-size: 1.5rem; }}
      dl {{ margin: 1rem 0 0 0; display: grid; grid-template-columns: auto 1fr; gap: 0.4rem 1rem; }}
      dt {{ color: #94a3b8; }}
      dd {{ margin: 0; font-family: ui-monospace, monospace; }}
      a {{ color: #38bdf8; }}
    </style>
  </head>
  <body>
    <main>
      <h1>{name}</h1>
      <p>Sample workload deployed by the Cloud Deployment Automation Platform.</p>
      <dl>
        <dt>Version</dt><dd>{version}</dd>
        <dt>Build</dt><dd>{build}</dd>
        <dt>Uptime</dt><dd>{uptime}s</dd>
        <dt>Health</dt><dd><a href="/health">/health</a></dd>
      </dl>
    </main>
  </body>
</html>
"""
        return html, 200, {"Content-Type": "text/html; charset=utf-8"}

    return application


app = create_app()


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    app.run(host="127.0.0.1", port=port)
