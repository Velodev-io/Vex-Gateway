"""Local Gateway Adapter.

Communicates with local proxies/servers like LM Studio or Ollama (often OpenAI-compatible).
"""

from vexgateway.core.provider_adapters.openai_compatible import (
    OpenAICompatibleAdapter,
)


class LocalGatewayAdapter(OpenAICompatibleAdapter):
    """Adapter translating VexGateway schema to Local Gateway requests (LM Studio / Ollama)."""

    pass
