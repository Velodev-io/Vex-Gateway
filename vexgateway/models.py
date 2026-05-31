"""Core Pydantic data schemas for VexGateway.

Defines schemas such as ProviderConfig, RouteRequest, RouteResult, and ProviderHealth.
"""

from datetime import datetime
from enum import Enum
from typing import Any
from pydantic import BaseModel, Field, field_validator


class ProviderType(str, Enum):
    """Supported upstream provider types."""

    vercel_gateway = "vercel_gateway"
    openai_compatible = "openai_compatible"
    anthropic_compatible = "anthropic_compatible"
    local_gateway = "local_gateway"


class AuthStrategy(str, Enum):
    """Authentication strategy for upstream requests."""

    bearer = "bearer"
    api_key_header = "api_key_header"
    none = "none"


class TaskType(str, Enum):
    """Standard task types in Vexon OS."""

    chat = "chat"
    code = "code"
    command = "command"
    architecture = "architecture"
    artifact = "artifact"
    other = "other"


class ProviderHealthStatus(str, Enum):
    """Provider health states."""

    healthy = "healthy"
    degraded = "degraded"
    unavailable = "unavailable"


class FallbackReason(str, Enum):
    """Reason why provider fallback occurred."""

    timeout = "timeout"
    provider_error = "provider_error"
    unavailable = "unavailable"
    policy_switch = "policy_switch"
    none = "none"


class ProviderConfig(BaseModel):
    """Configuration for an active upstream AI provider."""

    provider_id: str
    provider_type: ProviderType
    base_url: str
    auth_strategy: AuthStrategy
    api_key_ref: str | None = None
    enabled: bool = True
    priority: int = 100
    model_map: dict[str, str] = Field(default_factory=dict)
    capabilities: list[str] = Field(default_factory=list)
    timeout_seconds: int = 30
    max_retries: int = 1
    created_at: datetime
    updated_at: datetime


class RouteRequest(BaseModel):
    """Normalized schema to route a request to a provider."""

    request_id: str
    session_id: str | None = None
    task_type: TaskType
    preferred_model: str | None = None
    allow_fallback: bool = True
    stream: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)


class RouteResult(BaseModel):
    """Normalized response schema returned from a routed execution."""

    request_id: str
    provider_id: str
    upstream_model: str | None = None
    normalized_model: str | None = None
    success: bool
    fallback_used: bool = False
    fallback_reason: FallbackReason = FallbackReason.none
    latency_ms: int | None = None
    token_usage: dict[str, Any] = Field(default_factory=dict)
    estimated_cost: float | None = None
    raw_response_meta: dict[str, Any] = Field(default_factory=dict)


class ProviderHealth(BaseModel):
    """Health information of a specific provider."""

    provider_id: str
    status: ProviderHealthStatus
    last_check_at: datetime
    error_rate: float = 0.0
    avg_latency_ms: float | None = None
    consecutive_failures: int = 0
    history: str = "{}"


class CreateProviderRequest(BaseModel):
    """Request payload to register a new provider."""

    provider_id: str
    provider_type: ProviderType
    base_url: str
    auth_strategy: AuthStrategy
    api_key_ref: str | None = None
    enabled: bool = True
    priority: int = 100
    model_map: dict[str, str] = Field(default_factory=dict)
    capabilities: list[str] = Field(default_factory=list)
    timeout_seconds: int | None = None
    max_retries: int | None = None

    @field_validator("provider_id")
    @classmethod
    def validate_provider_id(cls, v: str) -> str:
        """Validate non-empty provider_id."""
        stripped = v.strip()
        if not stripped:
            raise ValueError("provider_id cannot be empty")
        return stripped

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, v: str) -> str:
        """Validate non-empty base_url."""
        stripped = v.strip()
        if not stripped:
            raise ValueError("base_url cannot be empty")
        return stripped

    @field_validator("timeout_seconds", "max_retries")
    @classmethod
    def validate_non_negative(cls, v: int | None) -> int | None:
        """Validate value is non-negative when provided."""
        if v is not None and v < 0:
            raise ValueError("Value must be non-negative")
        return v


class UpdateProviderRequest(BaseModel):
    """Request payload to update fields of an existing provider."""

    base_url: str | None = None
    auth_strategy: AuthStrategy | None = None
    api_key_ref: str | None = None
    enabled: bool | None = None
    priority: int | None = None
    model_map: dict[str, str] | None = None
    capabilities: list[str] | None = None
    timeout_seconds: int | None = None
    max_retries: int | None = None

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, v: str | None) -> str | None:
        """Validate non-empty base_url when provided."""
        if v is not None:
            stripped = v.strip()
            if not stripped:
                raise ValueError("base_url cannot be empty")
            return stripped
        return v

    @field_validator("timeout_seconds", "max_retries")
    @classmethod
    def validate_non_negative(cls, v: int | None) -> int | None:
        """Validate value is non-negative when provided."""
        if v is not None and v < 0:
            raise ValueError("Value must be non-negative")
        return v
