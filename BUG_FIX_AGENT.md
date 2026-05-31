# Bug Fix Agent Instructions — VexGateway

When diagnosing or fixing bugs in VexGateway, pay close attention to these common bug zones and architectural guidelines.

## Common Bug Zones

1. **Provider Normalization:**
   * Watch for inconsistencies when parsing and normalizing incoming requests into provider-specific schemas.
   * Pay attention to streaming format differences (e.g., SSE formatting, chunk size discrepancies, delimiter issues across vendor streams).
   * Ensure that upstream error messages are cleanly translated and caught without breaking downstream loops.

2. **Retry Loops & Timeout Handling:**
   * Watch for endless retry loops. Retries should be bounded by `max_retries` per provider.
   * Make sure async timeouts (`asyncio.TimeoutError`) are explicitly handled and trigger the fallback path when permitted.
   * Avoid blocking the async event loop during connection retries or sleep periods.

3. **Fallback Ordering:**
   * Ensure the next provider selected from the candidate list matches the capability constraints of the request.
   * Confirm that already-attempted providers are skipped to prevent infinite fallback cycles.

4. **Token Accounting & Usage Metering:**
   * Token usage fields (`prompt_tokens`, `completion_tokens`) are often nested differently in responses or missing in streaming modes. Fallback to estimation formulas if missing, but do not crash.
   * Ensure usage logging is non-blocking and exceptions in usage metering do not interrupt the main chat/completions request.

## Core Rules

* **No Provider Logic in the Router:** Never hardcode provider-specific checks (e.g., `if provider == 'openai'`) inside `router.py` or `fallback_manager.py`. All provider quirks must reside strictly in their respective adapter implementations under `core/provider_adapters/`.
* **Preserve Adapter Contracts:** Do not casually change the abstract method signatures in `adapter_base.py`. Any modification to the base interface requires updating all active adapters.
