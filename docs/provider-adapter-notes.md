# Provider Adapters and the Adapter Pattern

## The problem

`AgentRuntime` needs to use different LLM providers, but every provider has its own API, request format, response format, authentication, and capabilities.

If `AgentRuntime` knows those provider details, it becomes tightly coupled to every provider.

## The target interface

`ModelAdapter` is the interface that `AgentRuntime` expects. In this project it is a Python `Protocol`:

```python
class ModelAdapter(Protocol):
    def generate(...): ...
    def generate_structured(...): ...
    def estimate_prompt(...): ...
    def preflight(...): ...
```

The protocol is not a provider and does not call an API. It only defines the operations available to the runtime.

## The client

The client in the Adapter pattern is the code that consumes the target interface.

Here, the client is `AgentRuntime`:

```python
class AgentRuntime:
    def __init__(self, adapter: ModelAdapter):
        self.adapter = adapter
```

`AgentRuntime` should depend only on `ModelAdapter`. It should not import or branch on `DeepSeekAdapter`, `GroqAdapter`, or provider-specific SDKs.

## The concrete adapters

Each provider gets one concrete adapter:

```text
ModelAdapter
├── DeepSeekAdapter
├── OpenRouterAdapter
├── GroqAdapter
└── OllamaAdapter
```

Each concrete adapter implements the same `ModelAdapter` operations and translates between the runtime's neutral types and the provider's API:

```text
AgentRuntime
    -> ModelAdapter.generate(...)
        -> DeepSeekAdapter
            -> DeepSeek API
```

The adapter translates:

- runtime messages into provider requests
- provider responses into runtime messages
- provider errors into the project's error behavior
- provider-specific capabilities into the common capability model

## Adapter pattern vocabulary

| Pattern term | This project |
|---|---|
| Client | `AgentRuntime` |
| Target interface | `ModelAdapter` |
| Concrete adapter | `DeepSeekAdapter`, `GroqAdapter`, etc. |
| Adaptee | Provider SDK or HTTP API |
| Adaptation | Request/response and behavior translation inside the concrete adapter |

The provider adapter does not expose a new interface to the runtime. The runtime consumes the `ModelAdapter` interface; the adapter implements it.

## Is this also the Strategy pattern?

Yes, there is a small overlap:

- **Adapter pattern:** converts each incompatible provider API into the `ModelAdapter` interface.
- **Strategy pattern:** lets `AgentRuntime` use any `ModelAdapter` implementation interchangeably.

The same concrete class can be both a concrete adapter and a runtime strategy. These patterns are compatible, not contradictory.

## Why the shared transport exists

The provider adapters currently share OpenAI-compatible HTTP behavior through a private transport helper. That helper is implementation reuse, not the interface consumed by `AgentRuntime`.

The important boundary is:

```text
AgentRuntime -> ModelAdapter -> concrete provider adapter -> provider API
```

Provider-specific transport details must stay on the right side of that boundary.

## Audit checklist

When reviewing this code, ask:

1. Does `AgentRuntime` depend only on `ModelAdapter`?
2. Does each provider adapter implement the same runtime-facing operations?
3. Are provider-specific request and response details contained inside the adapter?
4. Are capability checks represented consistently instead of through separate protocols?
5. Is shared transport logic genuinely shared, or is it hiding provider differences?
6. Are any compatibility aliases or duplicate abstractions still necessary?
7. Can a new provider be added without changing `AgentRuntime`?

## One-sentence summary

`ModelAdapter` is the target protocol that `AgentRuntime` consumes, and each provider adapter implements that protocol by translating the provider-specific API into the neutral interface the runtime understands.
