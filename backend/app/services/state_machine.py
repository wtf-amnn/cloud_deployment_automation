"""Deployment status state machine.

Enforces the forward lifecycle:
    pending -> planning -> awaiting_approval -> provisioning
            -> configuring -> health_checking -> succeeded | failed

Any non-terminal state may also transition to `failed`.
"""

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"planning", "failed"},
    "planning": {"awaiting_approval", "provisioning", "failed"},
    "awaiting_approval": {"provisioning", "failed"},
    "provisioning": {"configuring", "failed"},
    "configuring": {"health_checking", "failed"},
    "health_checking": {"succeeded", "failed"},
    "succeeded": set(),
    "failed": set(),
}


class InvalidStatusTransitionError(ValueError):
    """Raised when a requested deployment status change is not permitted."""


def validate_transition(from_status: str, to_status: str) -> None:
    """Validate that `from_status -> to_status` is a legal transition."""
    if from_status not in ALLOWED_TRANSITIONS:
        raise InvalidStatusTransitionError(f"Unknown current status '{from_status}'.")
    allowed = ALLOWED_TRANSITIONS[from_status]
    if to_status not in allowed:
        allowed_list = ", ".join(sorted(allowed)) if allowed else "none (terminal state)"
        raise InvalidStatusTransitionError(
            f"Cannot transition deployment from '{from_status}' to '{to_status}'. "
            f"Allowed next states: {allowed_list}."
        )
