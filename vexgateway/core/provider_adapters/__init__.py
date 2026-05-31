"""Provider adapters package.

Contains adapter implementations for Vercel, OpenAI, Anthropic, and local gateway backends.
"""

from vexgateway.core.provider_adapters.anthropic_compatible import (
    AnthropicCompatibleAdapter,
)
from vexgateway.core.provider_adapters.local_gateway import LocalGatewayAdapter
from vexgateway.core.provider_adapters.openai_compatible import (
    OpenAICompatibleAdapter,
)
from vexgateway.core.provider_adapters.vercel_gateway import (
    VercelGatewayAdapter,
)

__all__ = [
    "AnthropicCompatibleAdapter",
    "LocalGatewayAdapter",
    "OpenAICompatibleAdapter",
    "VercelGatewayAdapter",
]
