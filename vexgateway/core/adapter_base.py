"""Provider Adapter Base Class.

Defines the abstract interface and base validation rules for all model adapters.
"""

from abc import ABC, abstractmethod
from typing import AsyncIterator

from vexgateway.models import ProviderConfig, RouteRequest, RouteResult


class ProviderAdapter(ABC):
    """Abstract interface defining the contract for all provider execution adapters."""

    @abstractmethod
    async def invoke(self, request: RouteRequest, provider: ProviderConfig) -> RouteResult:
        """Invoke the upstream provider with a normalized request and return standard result."""
        pass

    @abstractmethod
    async def invoke_stream(
        self, request: RouteRequest, provider: ProviderConfig
    ) -> AsyncIterator[dict]:
        """Invoke the upstream provider with a normalized request and yield standard chunks."""
        pass
