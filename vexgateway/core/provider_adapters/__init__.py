"""Provider adapters package.

Contains adapter implementations for Vercel, OpenAI, Anthropic, and local gateway backends.
"""

from vexgateway.core.provider_adapters.openai_compatible import (
    OpenAICompatibleAdapter,
)

__all__ = ["OpenAICompatibleAdapter"]
