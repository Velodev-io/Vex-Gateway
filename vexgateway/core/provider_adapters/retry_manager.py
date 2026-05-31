"""Retry Manager.

Coordinates retry policies with exponential backoff and jitter for upstream calls.
"""

import asyncio
import random
import time
from typing import Awaitable, Callable

from vexgateway.models import FallbackReason, RouteRequest, RouteResult


class RetryManager:
    """Handles transient retry loops with exponential backoff and random jitter."""

    def __init__(
        self,
        max_retries: int = 2,
        initial_interval_ms: int = 200,
        multiplier: float = 2.0,
        randomization_factor: float = 0.5,
        max_interval_ms: int = 5000,
    ):
        self.max_retries = max_retries
        self.initial_interval_ms = initial_interval_ms
        self.multiplier = multiplier
        self.randomization_factor = randomization_factor
        self.max_interval_ms = max_interval_ms

    def _is_retryable(self, result: RouteResult) -> bool:
        """Categorize if a failed response is transient and retryable."""
        if result.success:
            return False

        # Timeout failures are retryable
        if result.fallback_reason == FallbackReason.timeout:
            return True

        meta = result.raw_response_meta or {}

        # HTTP status code transient rules (429 Rate Limit, 502/503/504 Server Errors)
        status_code = meta.get("status_code")
        if status_code in (429, 502, 503, 504):
            return True

        # Connection errors
        error_msg = str(meta.get("error", "")).lower()
        if "connect" in error_msg or "network" in error_msg or "socket" in error_msg:
            return True

        return False

    async def invoke_with_retry(
        self,
        invoke_fn: Callable[[], Awaitable[RouteResult]],
        request: RouteRequest,
        timeout_seconds: float = 30.0,
    ) -> RouteResult:
        """Execute request, retrying transient errors with exponential backoff + jitter."""
        start_time = time.perf_counter()
        last_result = None
        max_attempts = self.max_retries + 1

        for attempt in range(max_attempts):
            # Check budget limit before attempting invocation
            elapsed = time.perf_counter() - start_time
            if elapsed >= timeout_seconds:
                return last_result or RouteResult(
                    request_id=request.request_id,
                    provider_id="",
                    success=False,
                    fallback_reason=FallbackReason.timeout,
                    raw_response_meta={"error": "Request timeout budget exceeded"},
                )

            last_result = await invoke_fn()
            if last_result.success:
                return last_result

            # Stop retrying if error is permanent (e.g. 400 Bad Request, 401 Unauthorized)
            if not self._is_retryable(last_result):
                return last_result

            # Retries remaining
            if attempt < max_attempts - 1:
                elapsed = time.perf_counter() - start_time
                remaining = timeout_seconds - elapsed
                if remaining <= 0:
                    return last_result

                # Backoff calculation
                delay_ms = min(
                    self.initial_interval_ms * (self.multiplier**attempt),
                    self.max_interval_ms,
                )
                jitter_ms = random.uniform(0, self.randomization_factor * delay_ms)
                total_delay_s = (delay_ms + jitter_ms) / 1000.0

                # Cap sleep delay by remaining timeout budget
                sleep_delay = min(total_delay_s, remaining)
                await asyncio.sleep(sleep_delay)

        # Attempts exhausted
        if last_result:
            if last_result.fallback_reason == FallbackReason.none:
                last_result.fallback_reason = FallbackReason.provider_error
        return last_result
