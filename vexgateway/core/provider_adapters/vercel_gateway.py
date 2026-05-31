"""Vercel AI Gateway Adapter.

Implements communication, payload formatting, and response parsing for Vercel AI Gateway.
"""

from vexgateway.core.provider_adapters.openai_compatible import (
    OpenAICompatibleAdapter,
)


class VercelGatewayAdapter(OpenAICompatibleAdapter):
    """Adapter translating VexGateway schema to Vercel AI Gateway requests."""

    pass
