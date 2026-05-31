# Code Review Agent Instructions — VexGateway

Verify adherence to these design and security rules during code reviews.

## Review Guidelines

1. **Clean Provider Abstraction:**
   * Confirm that all vendor-specific code, headers, URL generation, and error mappings are isolated in the `core/provider_adapters/` directory.
   * Verify that the router (`core/router.py`) and API controllers only interact with the normalized models (`RouteRequest`, `RouteResult`, etc.) and `BaseProviderAdapter`.

2. **Explicit and Bounded Retries & Fallbacks:**
   * Reject any pull requests that introduce unbounded retries or lack timeout definitions.
   * Ensure that fallback logic handles all common connection exceptions (timeouts, socket errors, DNS failures, 5xx responses).
   * Verify that `allow_fallback` configuration is respected in the routing loop.

3. **No Secret Leakage in Logs:**
   * Ensure API keys, authorization tokens, or bearer headers are **never** logged to stderr/stdout or the database.
   * Check that exception handlers filter or sanitize request bodies before logging them.

4. **Non-Blocking Telemetry & Metering:**
   * Verify that logging usage stats (tokens, latencies) does not block the API response. Metering should happen asynchronously (e.g., via background tasks) and failing to record usage must not cause requests to fail.
   * Reject synchronous file or database writes inside the main request execution path.

5. **No Vendor Lock-in in Public Interfaces:**
   * Ensure the external FastAPI endpoint contracts do not expose vendor-specific formats. Public parameter interfaces must use normalized, generic fields.
