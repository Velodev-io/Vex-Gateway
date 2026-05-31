"""Health Monitor.

Tracks latency, health metrics, and handles background verification of providers.
"""

import json
from datetime import datetime, timezone

from vexgateway import db
from vexgateway.models import ProviderHealth, ProviderHealthStatus


class HealthMonitor:
    """Monitors transactions telemetry and calculates rolling health metrics for providers."""

    def __init__(self, db_path: str):
        self.db_path = db_path

    async def record_attempt(
        self,
        provider_id: str,
        success: bool,
        latency_ms: float,
    ) -> None:
        """Log transaction success/failure and latency, updating provider health state."""
        # Enforce foreign key constraints: verify provider exists in SQLite
        provider_config = await db.get_provider_by_id(self.db_path, provider_id)
        if not provider_config:
            return

        now = datetime.now(timezone.utc).replace(tzinfo=None)

        # Retrieve existing health record or instantiate a clean default
        health = await db.get_provider_health(self.db_path, provider_id)
        if not health:
            health = ProviderHealth(
                provider_id=provider_id,
                status=ProviderHealthStatus.healthy,
                last_check_at=now,
                error_rate=0.0,
                avg_latency_ms=0.0,
                consecutive_failures=0,
                history="{}",
            )

        # Parse history
        try:
            history_dict = json.loads(health.history)
        except json.JSONDecodeError:
            history_dict = {}

        attempts = history_dict.get("attempts", [])
        latencies = history_dict.get("latencies", [])

        # Append new metrics and limit to recent 20
        attempts.append(success)
        latencies.append(latency_ms)
        attempts = attempts[-20:]
        latencies = latencies[-20:]

        health.history = json.dumps({"attempts": attempts, "latencies": latencies})

        # Calculate rolling failure error rate
        failures = attempts.count(False)
        health.error_rate = failures / len(attempts) if attempts else 0.0

        # Calculate rolling average latency
        health.avg_latency_ms = sum(latencies) / len(latencies) if latencies else 0.0

        # Update consecutiveness counter
        if success:
            health.consecutive_failures = 0
        else:
            health.consecutive_failures += 1

        # Evaluate threshold status levels
        if health.consecutive_failures >= 5:
            health.status = ProviderHealthStatus.unavailable
        elif health.error_rate >= 0.1 or health.consecutive_failures >= 3:
            health.status = ProviderHealthStatus.degraded
        else:
            health.status = ProviderHealthStatus.healthy

        health.last_check_at = now

        # Commit updates
        await db.upsert_provider_health(self.db_path, health)

    async def get_provider_status(self, provider_id: str) -> ProviderHealthStatus:
        """Fetch the current health status of a provider."""
        health = await db.get_provider_health(self.db_path, provider_id)
        if health:
            return health.status
        return ProviderHealthStatus.healthy

    async def is_provider_available(self, provider_id: str) -> bool:
        """Check if a provider is currently available to serve requests."""
        status = await self.get_provider_status(provider_id)
        return status != ProviderHealthStatus.unavailable
