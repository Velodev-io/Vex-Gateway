"""Usage Meter.

Asynchronously captures token counts, latencies, and computes estimated pricing.
"""

from datetime import datetime, timezone

from vexgateway import db
from vexgateway.config import get_settings
from vexgateway.models import RouteRequest, RouteResult


class UsageMeter:
    """Tracks model usage token counts, latencies, and computes cost estimates."""

    def __init__(self, db_path: str):
        self.db_path = db_path

    async def record_usage(self, request: RouteRequest, result: RouteResult) -> None:
        """Asynchronously write a usage telemetry metric record to the database."""
        prompt_tokens = result.token_usage.get("prompt_tokens", 0)
        completion_tokens = result.token_usage.get("completion_tokens", 0)
        total_tokens = result.token_usage.get(
            "total_tokens", prompt_tokens + completion_tokens
        )

        # Resolve provider type to verify if local (which is free)
        provider = await db.get_provider_by_id(self.db_path, result.provider_id)
        provider_type = (
            provider.provider_type.value if provider else "openai_compatible"
        )

        cost = result.estimated_cost
        if cost is None:
            model_name = (
                result.upstream_model or result.normalized_model or ""
            )
            cost = self._calculate_cost(
                provider_type, model_name, prompt_tokens, completion_tokens
            )
            result.estimated_cost = cost

        metric = {
            "request_id": result.request_id,
            "session_id": request.session_id,
            "provider_id": result.provider_id,
            "normalized_model": result.normalized_model,
            "upstream_model": result.upstream_model,
            "task_type": request.task_type.value,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "latency_ms": result.latency_ms or 0,
            "estimated_cost": cost,
            "fallback_used": 1 if result.fallback_used else 0,
            "timestamp": datetime.now(timezone.utc)
            .replace(tzinfo=None)
            .isoformat(),
        }

        await db.insert_usage_metric(self.db_path, metric)

    def _calculate_cost(
        self,
        provider_type: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> float:
        """Calculate estimated cost based on standard token pricing structures."""
        if provider_type == "local_gateway":
            return 0.0

        model = model.lower()
        # Default rates per 1M tokens
        input_rate = 1.50 / 1_000_000
        output_rate = 2.00 / 1_000_000

        if "gpt-4o-mini" in model:
            input_rate = 0.15 / 1_000_000
            output_rate = 0.60 / 1_000_000
        elif "gpt-4o" in model or "gpt-4" in model:
            input_rate = 5.00 / 1_000_000
            output_rate = 15.00 / 1_000_000
        elif "claude-3-5" in model:
            input_rate = 3.00 / 1_000_000
            output_rate = 15.00 / 1_000_000
        elif "llama" in model or "ollama" in model or "local" in model:
            return 0.0

        return (prompt_tokens * input_rate) + (completion_tokens * output_rate)
