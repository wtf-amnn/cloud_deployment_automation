"""Small AWS Lambda deployment-notifier function.

Validates incoming `{deployment_id, status, message}` JSON payloads, writes one
record to the configured DynamoDB table (`NOTIFICATIONS_TABLE`), and returns a
structured JSON acknowledgement.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from typing import Any
from uuid import uuid4

ALLOWED_STATUSES = {
    "pending",
    "planning",
    "awaiting_approval",
    "provisioning",
    "configuring",
    "health_checking",
    "succeeded",
    "failed",
    "test",
}

_FORBIDDEN_KEY_SUBSTRINGS = (
    "secret",
    "token",
    "api_key",
    "apikey",
    "private_key",
    "password",
    "credential",
)


def validate_payload(event: Any) -> dict[str, str]:
    """Validate and normalize the incoming Lambda event payload."""
    if isinstance(event, str):
        event = json.loads(event)
    if not isinstance(event, dict):
        raise ValueError("Payload must be a JSON object.")

    for key in event:
        lowered = str(key).lower()
        if any(bad in lowered for bad in _FORBIDDEN_KEY_SUBSTRINGS):
            raise ValueError(f"Payload key '{key}' looks like a secret and is rejected.")

    deployment_id = str(event.get("deployment_id", "")).strip()
    status = str(event.get("status", "")).strip().lower()
    message = str(event.get("message", "")).strip()

    if not deployment_id or len(deployment_id) > 120:
        raise ValueError("deployment_id is required (max 120 chars).")
    if status not in ALLOWED_STATUSES:
        raise ValueError(
            f"Invalid status '{status}'. Allowed: {sorted(ALLOWED_STATUSES)}."
        )
    if not message or len(message) > 500:
        raise ValueError("message is required (max 500 chars).")

    return {
        "deployment_id": deployment_id,
        "status": status,
        "message": message,
    }


def _get_dynamodb_table(table_name: str):
    """Lazily construct the real boto3 DynamoDB Table resource."""
    import boto3  # type: ignore[import-untyped]

    return boto3.resource("dynamodb").Table(table_name)


def lambda_handler(
    event: Any,
    context: Any = None,
    *,
    table: Any = None,
) -> dict[str, Any]:
    """AWS Lambda entrypoint (accepts injectable `table` for mocked unit tests)."""
    try:
        validated = validate_payload(event)
    except (ValueError, json.JSONDecodeError) as exc:
        return {
            "ok": False,
            "error": str(exc),
        }

    table_name = os.getenv("NOTIFICATIONS_TABLE", "cda-deployment-notifications")
    target_table = table if table is not None else _get_dynamodb_table(table_name)

    notification_id = str(uuid4())
    recorded_at = datetime.now(timezone.utc).isoformat()
    item = {
        "notification_id": notification_id,
        "deployment_id": validated["deployment_id"],
        "status": validated["status"],
        "message": validated["message"],
        "recorded_at": recorded_at,
    }
    target_table.put_item(Item=item)

    return {
        "ok": True,
        "notification_id": notification_id,
        "table": table_name,
        "recorded_at": recorded_at,
        "deployment_id": validated["deployment_id"],
        "status": validated["status"],
    }
