"""Pydantic v2 validation schemas for all /api/v1 endpoints."""

from datetime import datetime
import ipaddress
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TargetType = Literal["private", "aws"]
ConnectionStatus = Literal["unconfigured", "unknown", "connected", "error"]
DeploymentStatus = Literal[
    "pending",
    "planning",
    "awaiting_approval",
    "provisioning",
    "configuring",
    "health_checking",
    "succeeded",
    "failed",
]
FirewallDirection = Literal["inbound", "outbound"]
FirewallProtocol = Literal["tcp", "udp", "icmp"]
FirewallAction = Literal["allow", "deny"]

_FORBIDDEN_CONFIG_SUBSTRINGS = (
    "secret",
    "token",
    "api_key",
    "apikey",
    "private_key",
    "credential",
    "passwd",
    "pwd",
)


def _reject_secret_keys(value: dict[str, Any]) -> dict[str, Any]:
    for key in value:
        lowered = key.lower()
        for bad in _FORBIDDEN_CONFIG_SUBSTRINGS:
            if bad in lowered:
                raise ValueError(
                    f"Configuration key '{key}' looks like a secret. "
                    "Secrets must never be stored in the backend database."
                )
    return value


def _validate_cidr(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("CIDR must not be empty.")
    try:
        network = ipaddress.ip_network(cleaned, strict=False)
    except ValueError as exc:
        raise ValueError(f"Invalid CIDR '{value}': {exc}") from exc
    return str(network)


# --- Connections ---


class ConnectionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    target: TargetType
    description: str | None = Field(default=None, max_length=500)
    config: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Connection name must not be blank.")
        return cleaned

    @field_validator("config")
    @classmethod
    def check_no_secrets(cls, v: dict[str, Any]) -> dict[str, Any]:
        return _reject_secret_keys(v)


class ConnectionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    target: TargetType
    description: str | None
    config: dict[str, Any]
    status: ConnectionStatus
    last_checked_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ConnectionTestResponse(BaseModel):
    id: str
    status: str
    implemented: bool
    message: str


# --- Deployments ---


class DeploymentCreate(BaseModel):
    app_name: str = Field(..., min_length=1, max_length=120)
    repo_url: str = Field(..., min_length=1, max_length=500)
    repo_ref: str = Field(default="main", min_length=1, max_length=120)
    target: TargetType
    connection_id: str | None = Field(default=None, max_length=36)
    config: dict[str, Any] = Field(default_factory=dict)

    @field_validator("app_name", "repo_ref")
    @classmethod
    def strip_non_empty(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field must not be blank.")
        return cleaned

    @field_validator("repo_url")
    @classmethod
    def validate_repo_url(cls, v: str) -> str:
        cleaned = v.strip()
        if any(ch.isspace() for ch in cleaned):
            raise ValueError("repo_url must not contain whitespace.")
        if not (
            cleaned.startswith("https://")
            or cleaned.startswith("http://")
            or cleaned.startswith("git@")
        ):
            raise ValueError("repo_url must start with https://, http://, or git@.")
        return cleaned

    @field_validator("config")
    @classmethod
    def check_no_secrets(cls, v: dict[str, Any]) -> dict[str, Any]:
        return _reject_secret_keys(v)


class DeploymentStatusUpdate(BaseModel):
    status: DeploymentStatus
    message: str | None = Field(default=None, max_length=500)


class DeploymentCallbackPayload(BaseModel):
    status: DeploymentStatus | None = None
    message: str = Field(..., min_length=1, max_length=500)
    jenkins_build_number: int | None = Field(default=None, ge=1)
    jenkins_build_url: str | None = Field(default=None, max_length=500)
    resource_id: str | None = Field(default=None, max_length=200)
    resource_endpoint: str | None = Field(default=None, max_length=500)
    logs_append: str | None = None


class DestroyRequest(BaseModel):
    confirmed: bool = False


class TriggerDeploymentRequest(BaseModel):
    """Optional transient trigger parameters (never persisted in SQLite)."""

    github_token: str | None = Field(default=None, max_length=300)
    approval_required: bool = False


class FirewallPlanRequest(BaseModel):
    operation: Literal["add", "update", "delete"] = "add"
    rule_id: str | None = None
    direction: FirewallDirection = "inbound"
    protocol: FirewallProtocol
    port_start: int | None = Field(default=None, ge=1, le=65535)
    port_end: int | None = Field(default=None, ge=1, le=65535)
    source_cidr: str = Field(..., min_length=1, max_length=64)
    action: FirewallAction = "allow"
    description: str | None = Field(default=None, max_length=300)

    @field_validator("source_cidr")
    @classmethod
    def check_plan_cidr(cls, v: str) -> str:
        return _validate_cidr(v)


class FirewallPlanResponse(BaseModel):
    operation: str
    summary: str
    requires_extra_confirmation: bool
    warnings: list[str]
    provider_configured: bool
    provider_kind: str | None = None
    note: str


class ObservedFirewallRule(BaseModel):
    rule_id: str | None = None
    direction: FirewallDirection
    protocol: FirewallProtocol
    port_start: int | None = None
    port_end: int | None = None
    source_cidr: str
    action: FirewallAction
    description: str | None = None


class FirewallApplyRequest(BaseModel):
    operation: Literal["add", "update", "delete"] = "add"
    rule_id: str | None = None
    direction: FirewallDirection = "inbound"
    protocol: FirewallProtocol
    port_start: int | None = Field(default=None, ge=1, le=65535)
    port_end: int | None = Field(default=None, ge=1, le=65535)
    source_cidr: str = Field(..., min_length=1, max_length=64)
    action: FirewallAction = "allow"
    description: str | None = Field(default=None, max_length=300)
    extra_confirmed: bool = False

    @field_validator("source_cidr")
    @classmethod
    def check_apply_cidr(cls, v: str) -> str:
        return _validate_cidr(v)


class FirewallApplyResponse(BaseModel):
    applied: bool
    verified: bool
    message: str
    requires_extra_confirmation: bool
    warnings: list[str]
    provider_kind: str | None = None
    observed_rules: list[ObservedFirewallRule] = Field(default_factory=list)


class FirewallVerifyResponse(BaseModel):
    verified: bool
    message: str
    provider_kind: str | None = None
    observed_rules: list[ObservedFirewallRule] = Field(default_factory=list)


class DeploymentPlanResponse(BaseModel):
    implemented: bool
    message: str
    validated_request: DeploymentCreate
    estimated_steps: list[str]


class DeploymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    app_name: str
    repo_url: str
    repo_ref: str
    target: TargetType
    connection_id: str | None
    config: dict[str, Any]
    status: DeploymentStatus
    jenkins_build_number: int | None
    jenkins_build_url: str | None
    resource_id: str | None
    resource_endpoint: str | None
    created_at: datetime
    updated_at: datetime


class DeploymentLogsResponse(BaseModel):
    deployment_id: str
    jenkins_build_number: int | None
    logs: str
    message: str


class DeploymentHealthCheckResponse(BaseModel):
    deployment_id: str
    endpoint: str | None
    reachable: bool
    status_code: int | None = None
    body: dict[str, Any] | str | None = None
    checked_at: datetime
    message: str


class DeploymentEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    deployment_id: str
    event_type: str
    from_status: str | None
    to_status: str | None
    message: str
    details: dict[str, Any]
    created_at: datetime


# --- Firewall Rules ---


class FirewallRuleCreate(BaseModel):
    direction: FirewallDirection = "inbound"
    protocol: FirewallProtocol
    port_start: int | None = Field(default=None, ge=1, le=65535)
    port_end: int | None = Field(default=None, ge=1, le=65535)
    source_cidr: str = Field(..., min_length=1, max_length=64)
    action: FirewallAction = "allow"
    description: str | None = Field(default=None, max_length=300)

    @field_validator("source_cidr")
    @classmethod
    def check_cidr(cls, v: str) -> str:
        return _validate_cidr(v)

    @model_validator(mode="after")
    def check_ports(self) -> "FirewallRuleCreate":
        if self.protocol == "icmp":
            if self.port_start is not None or self.port_end is not None:
                raise ValueError("ICMP rules must not specify port_start or port_end.")
            return self

        if self.port_start is None:
            raise ValueError(f"port_start is required for protocol '{self.protocol}'.")
        if self.port_end is None:
            self.port_end = self.port_start
        if self.port_end < self.port_start:
            raise ValueError("port_end must be greater than or equal to port_start.")
        return self


class FirewallRuleUpdate(BaseModel):
    direction: FirewallDirection | None = None
    protocol: FirewallProtocol | None = None
    port_start: int | None = Field(default=None, ge=1, le=65535)
    port_end: int | None = Field(default=None, ge=1, le=65535)
    source_cidr: str | None = Field(default=None, min_length=1, max_length=64)
    action: FirewallAction | None = None
    description: str | None = Field(default=None, max_length=300)

    @field_validator("source_cidr")
    @classmethod
    def check_cidr(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_cidr(v)


class FirewallRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    deployment_id: str
    direction: FirewallDirection
    protocol: FirewallProtocol
    port_start: int | None
    port_end: int | None
    source_cidr: str
    action: FirewallAction
    description: str | None
    applied_state: str
    created_at: datetime
    updated_at: datetime


# --- Lambda ---


class LambdaInvokeRequest(BaseModel):
    deployment_id: str | None = Field(default=None, max_length=36)
    function_name: str | None = Field(default=None, min_length=1, max_length=120)
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("payload")
    @classmethod
    def check_no_secrets(cls, v: dict[str, Any]) -> dict[str, Any]:
        return _reject_secret_keys(v)


class LambdaInvocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    deployment_id: str | None
    function_name: str
    payload: dict[str, Any]
    response_payload: dict[str, Any] | None
    status: str
    error_message: str | None
    invoked_at: datetime


# --- Generic stub response ---


class StubActionResponse(BaseModel):
    implemented: bool = False
    status: str
    message: str
