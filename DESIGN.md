# VexGateway Design Rationale

This document outlines key design decisions and architectural trade-offs made in VexGateway.

---

## 1. Why Provider Abstraction is Mandatory
Vexon OS is a local-first desktop OS environment that integrates deep AI features (file indexing, command execution, chat interfaces, and code assistance). Direct integration with provider APIs leads to significant issues:
* **Vendor Lock-in:** Code written directly against OpenAI's SDK or Anthropic's SDK cannot easily target local offline endpoints.
* **Complex Configuration:** Every individual component in Vexon OS would need its own credentials, endpoint configs, and custom error boundaries.
* **Inconsistent Behavior:** Changes in upstream formatting or schema shapes would break client components.

By enforcing a provider-agnostic gateway, Vexon OS core applications interact with a single interface. Upstream provider changes are handled in a single service.

---

## 2. Why the Adapter Pattern is Used
Different backends expose distinct protocols. Rather than creating generic, sprawling functions that contain nested `if/else` checks for each provider type, VexGateway uses the **Provider Adapter Pattern**.
* **Clean Separation:** Each adapter implements a well-defined interface (`BaseProviderAdapter`).
* **Easy Extensibility:** Adding a new provider type (e.g., Google Gemini or a custom internal model server) only requires writing a single isolated class file, without modifying the router or API layers.
* **Testability:** Mocking upstream providers is simplified, as test cases can mock the adapter interface directly.

---

## 3. Why Fallback and Retries Belong in the Gateway
Moving resilience mechanisms to the client components (e.g., the terminal command bar, text editor widgets) complicates their codebase:
* **Redundant Logic:** Each UI component would have to implement identical timeout, retry, and fallback logic.
* **No Global State:** A client component lacks visibility into the overall health of providers. It does not know if a provider is failing globally.
* **Gateway-managed Circuit Breakers:** The gateway monitors failures across all clients. It can trigger a global circuit breaker, routing traffic to a local backup model to save compute and keep the OS responsive.

---

## 4. Why SQLite is Acceptable for Local Internal Metadata
VexGateway is designed as an internal helper daemon running locally.
* **Low Overhead:** SQLite requires no separate server setup, daemon, or port configuration, fitting the desktop-first model of Vexon OS.
* **Sufficient Performance:** The registry database holds configuration parameters and writes telemetry metrics. Write traffic is low-volume, easily handled by SQLite, especially using asynchronous operations via `aiosqlite`.
* **Zero Configuration:** Database files are automatically initialized in the user's home directory.

---

## 5. Scope: Why this is Not a Marketplace Yet
Although VexGateway manages multiple provider configurations, it is strictly an **internal gateway** in v1.
* **No Authentication Gateways:** It serves the local system, not external SaaS clients.
* **No Monetization Layer:** There is no user billing or credit-card processing.
* **Simplified Scope:** Focusing on abstraction and resilience ensures a stable developer experience before adding multi-tenant features.

---

## 6. The Roadmap: Internal Registry to Public Marketplace
VexGateway's evolution is structured in phases:

```
┌─────────────────────────────────┐
│     Phase 1: Local Scaffolding  │ (Current)
│     - Provider Abstractions     │
│     - Simple Local / Cloud API  │
└────────────────┬────────────────┘
                 │
                 ▼
┌─────────────────────────────────┐
│  Phase 2: Internal Registry     │
│  - Custom Agent definitions     │
│  - Local capabilities registry  │
└────────────────┬────────────────┘
                 │
                 ▼
┌─────────────────────────────────┐
│  Phase 3: Public Marketplace    │
│  - User-facing SaaS platform    │
│  - Verification and Billing     │
└─────────────────────────────────┘
```

1. **Local Scaffolding (Phase 1):** Stabilizes model abstraction and connection reliability.
2. **Internal Agent Registry (Phase 2):** Exposes customizable local system agents (e.g., Code Indexer, Bug Fixer) via the gateway, letting users map tasks directly to local or cloud models.
3. **Public App / Agent Marketplace (Phase 3):** Introduces multi-tenant hosting, secure cloud runtimes, and developer monetization.
