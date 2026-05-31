# VexGateway
**Unified AI provider gateway and execution control plane for Vexon OS.**

## Summary
VexGateway provides Vexon OS with a single, normalized internal gateway for AI model providers and execution backends. It acts as an internal reverse proxy for AI traffic, supporting cloud gateways (like Vercel AI Gateway), local OpenAI-compatible endpoints, retries, automatic fallbacks, health checks, and usage accounting. 

AI gateways are valuable because they centralize security, observability, retry behavior, usage tracking, and provider abstraction. Rather than scattering API keys, retry logic, and provider-specific schemas across multiple services in the Vexon OS ecosystem, VexGateway abstracts these concerns, providing a unified, reliable execution control plane.

## Why VexGateway Exists
* **Inconsistent Provider APIs:** Different AI vendors expose varying endpoints, authentication mechanisms, and response schemas.
* **Unified Local/Cloud Abstraction:** Developers and users need a seamless mechanism to switch between cloud-hosted engines (e.g., Anthropic, OpenAI) and local-first open-weight models (e.g., LM Studio, Ollama).
* **Vendor Decoupling:** Vexon OS must not be hardcoded to any single AI provider's API.
* **Centralized Resilience and Control:** Retry parameters, fallback behaviors, and cost accounting belong at the gateway layer.
* **Gatekeeper for Agent Registry:** Any future internal agent execution or registry layer should sit on top of a centralized gateway rather than implementing custom routing or API connections directly.

## Architecture Overview

```
Vexon OS UI / Command Bar
        │
        ▼
Provider Connector (in Vexon OS)
        │
        ▼
VexGateway Router
  ├── Provider Registry
  ├── Fallback Manager
  ├── Usage Meter
  └── Health Monitor
        │
        ▼
Provider Adapter Layer
  ├── Vercel AI Gateway
  ├── OpenAI-compatible local endpoints
  ├── Anthropic-compatible endpoints
  └── Future custom gateways
```

## Core Subsystems
1. **Provider Registry:** Stores configurations for upstream providers, including model aliases, priority levels, authorization strategies, capabilities (e.g., chat, embeddings, tool-use), and policy metadata.
2. **Adapter Layer:** Encapsulates provider-specific authentication, payload transformation, and response normalization using the *Provider Adapter Pattern*.
3. **Router:** Intercepts outgoing requests and selects the best provider/model pair based on routing policies, task metadata, and real-time availability.
4. **Fallback Manager:** Handles retries, failovers, and provider substitutions automatically. When a primary provider times out or errors, the Fallback Manager executes alternate routing policies to keep Vexon OS responsive.
5. **Usage Meter:** Non-blocking recording of requests, token counts, estimated costs, and latencies per provider/session.
6. **Health Monitor:** Periodically checks provider status, tracking error rates, degraded states, and average latencies.

## Scope and Boundaries
VexGateway is designed to run locally and act as an internal platform service.
* **Internal service only in v1:** It is not exposed to external networks; only local Vexon OS services communicate with it.
* **Not a public marketplace:** It configures upstream connections for the Vexon OS user, not a multi-tenant marketplace.
* **Not a billing platform:** It does token metering and cost estimation, but does not charge users or process payments.
* **Not a hosted SaaS product:** It runs client-side on the user's machine.
* **Not a full policy engine:** V1 provides static prioritization and basic task routing, not dynamic policy execution.

## Supported Provider Categories
* **Hosted Gateways:** Vercel AI Gateway and similar unified endpoints.
* **OpenAI-compatible Endpoints:** Standard SaaS APIs (OpenAI) and local proxy servers.
* **Anthropic-compatible Endpoints:** Direct connections to Anthropic APIs.
* **Local Gateways:** LM Studio, Ollama, Llama.cpp, and other local model servers that serve models locally.

## Tech Stack
* **Python 3.12+**
* **FastAPI** (Web framework)
* **SQLite** via `aiosqlite` (Local configurations and usage storage)
* **Pydantic v2** & **Pydantic Settings** (Validation and settings management)
* **httpx** (Asynchronous HTTP client)
* **uv** (Package management and execution tool)

## Project Structure

```
VexGateway/
├── README.md
├── ARCHITECTURE.md
├── DESIGN.md
├── AGENTS.md
├── BUG_FIX_AGENT.md
├── CODE_REVIEW_AGENT.md
├── pyproject.toml
├── .env.example
├── tests/
│   ├── __init__.py
│   ├── test_provider_registry.py
│   ├── test_router.py
│   ├── test_fallbacks.py
│   ├── test_usage_metering.py
│   ├── test_health.py
│   └── test_api.py
└── vexgateway/
    ├── __init__.py
    ├── main.py
    ├── config.py
    ├── models.py
    ├── db.py
    ├── api/
    │   ├── __init__.py
    │   ├── providers.py
    │   ├── route.py
    │   ├── usage.py
    │   └── health.py
    └── core/
        ├── __init__.py
        ├── provider_registry.py
        ├── adapter_base.py
        ├── router.py
        ├── fallback_manager.py
        ├── usage_meter.py
        ├── health_monitor.py
        └── provider_adapters/
            ├── __init__.py
            ├── vercel_gateway.py
            ├── openai_compatible.py
            ├── anthropic_compatible.py
            └── local_gateway.py
```

### Module Guide

| Module/Directory | Description |
| :--- | :--- |
| `vexgateway/main.py` | FastAPI application entrypoint and middleware definition. |
| `vexgateway/config.py` | Environment configuration settings using Pydantic Settings. |
| `vexgateway/models.py` | Core data models (Pydantic) for requests, responses, and configurations. |
| `vexgateway/db.py` | SQLite database connection, initialization, and core tables setup. |
| `vexgateway/api/` | FastAPI routers exposing HTTP endpoints. |
| `vexgateway/api/providers.py` | Endpoints to register, read, update, or delete AI provider configurations. |
| `vexgateway/api/route.py` | The main execution endpoint `/route` for unified model calls. |
| `vexgateway/api/usage.py` | Observability endpoints listing token use, costs, and latencies. |
| `vexgateway/api/health.py` | Health endpoints reporting service readiness and individual provider states. |
| `vexgateway/core/` | Gateway core business logic modules. |
| `vexgateway/core/provider_registry.py`| Registry backend keeping track of active adapters and configurations. |
| `vexgateway/core/adapter_base.py` | Abstract Base Class `BaseProviderAdapter` that all adapters implement. |
| `vexgateway/core/router.py` | Selects a provider/model target for a request based on capability and health. |
| `vexgateway/core/fallback_manager.py`| Handles retry behavior and switches requests to alternate providers on failure. |
| `vexgateway/core/usage_meter.py` | Asynchronously logs token usage, latency metrics, and updates local database. |
| `vexgateway/core/health_monitor.py` | Runs background health verification checks against registered endpoints. |
| `vexgateway/core/provider_adapters/` | Adapters matching the `BaseProviderAdapter` interface for specific services. |

## Internal API Overview

All API endpoints are intended for internal loopback communication only.

| Method | Endpoint | Description | Auth |
| :--- | :--- | :--- | :--- |
| **GET** | `/health` | Service health status and upstream provider status | Internal |
| **GET** | `/providers` | List all configured providers | Internal |
| **POST** | `/route` | Route a normalized request to an AI provider | Internal |
| **GET** | `/usage` | Retrieve usage statistics and cost estimations | Internal |

## Getting Started

To initialize the project:
```bash
cd VexGateway
uv sync
cp .env.example .env
uv run python -m vexgateway.main
```

The service will run locally on:
`http://127.0.0.1:8768`

## Roadmap
* **v0.1 (Implemented):** Provider registry configuration schema, SQLite storage layer, normalized gateway schemas, liveness/readiness API.
* **v0.2 (Implemented):** OpenAI-compatible adapter implementation, completions /route endpoint, streaming (text/event-stream) and non-streaming support.
* **v0.3 (Implemented):** RetryManager (backoff + jitter), FallbackManager (failovers), and HealthMonitor (attempts metrics, provider status states).
* **v0.4:** Usage Metering & cost tracking.
* **v0.5:** Vexon OS Provider Connector integration.
* **v0.6:** Internal Agent Registry sitting on top of VexGateway.
* **v1.0:** Stable internal gateway release for Vexon OS.

## Relationship to Other Vexon Services
* **VexCTX** $\rightarrow$ Optional persistence for session history and usage tracking.
* **VexIndex** $\rightarrow$ Codebase retrieval and code context enrichment for prompt generation.
* **VexIQ** $\rightarrow$ Routing feedback; learns which provider yields better results for specific tasks.
* **VexGateway** $\rightarrow$ Provider abstraction and execution gateway.
