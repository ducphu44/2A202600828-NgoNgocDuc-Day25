from __future__ import annotations

import threading
from dataclasses import dataclass

from reliability_lab.cache import GracefulRedisCache, ResponseCache, SharedRedisCache
from reliability_lab.circuit_breaker import (
    CircuitBreaker,
    CircuitOpenError,
    SharedRedisCircuitBreaker,
)
from reliability_lab.providers import FakeLLMProvider, ProviderError


@dataclass(slots=True)
class GatewayResponse:
    text: str
    route: str
    provider: str | None
    cache_hit: bool
    latency_ms: float
    estimated_cost: float
    error: str | None = None


class ReliabilityGateway:
    """Routes requests through cache, circuit breakers, and fallback providers."""

    def __init__(
        self,
        providers: list[FakeLLMProvider],
        breakers: dict[str, CircuitBreaker | SharedRedisCircuitBreaker],
        cache: ResponseCache | SharedRedisCache | GracefulRedisCache | None = None,
        max_cost: float | None = None,
        budget_warning_ratio: float = 0.8,
    ):
        self.providers = providers
        self.breakers = breakers
        self.cache = cache
        self.max_cost = max_cost
        self.budget_warning_ratio = budget_warning_ratio
        self.cumulative_cost = 0.0
        self._cost_lock = threading.Lock()

    def complete(self, prompt: str) -> GatewayResponse:
        """Return a reliable response or a static fallback.

        Request routing pipeline:

        1. CACHE CHECK — if self.cache is not None:
           - Call self.cache.get(prompt) → (cached_text, score)
           - If cached_text is not None, return GatewayResponse with:
             route=f"cache_hit:{score:.2f}", cache_hit=True, latency=0, cost=0

        2. PROVIDER FALLBACK CHAIN — iterate self.providers in order:
           - Get the circuit breaker: self.breakers[provider.name]
           - Try breaker.call(provider.complete, prompt)
           - On success:
             a. Store in cache: self.cache.set(prompt, response.text, {"provider": provider.name})
             b. Determine route: "primary" if first provider, else "fallback"
             c. Return GatewayResponse with provider info, latency, cost
           - On ProviderError or CircuitOpenError: save error, continue to next provider

        3. STATIC FALLBACK — if all providers fail:
           - Return GatewayResponse with:
             text="The service is temporarily degraded. Please try again soon."
             route="static_fallback", error=last_error

        BONUS TODO: Add cost budget tracking — if cumulative cost exceeds a threshold,
        skip expensive providers and route to cache or cheaper fallback.
        """
        if self.cache is not None:
            cached_text, score = self.cache.get(prompt)
            if cached_text is not None:
                return GatewayResponse(
                    text=cached_text,
                    route=f"cache_hit:{score:.2f}",
                    provider=None,
                    cache_hit=True,
                    latency_ms=0.0,
                    estimated_cost=0.0,
                )

        with self._cost_lock:
            budget_ratio = (
                self.cumulative_cost / self.max_cost
                if self.max_cost is not None
                else 0.0
            )
        if self.max_cost is not None and budget_ratio >= 1.0:
            return GatewayResponse(
                text="The cost budget is exhausted. Please try again later.",
                route="budget_exhausted",
                provider=None,
                cache_hit=False,
                latency_ms=0.0,
                estimated_cost=0.0,
                error="cost_budget_exhausted",
            )

        cost_optimized = (
            self.max_cost is not None
            and budget_ratio >= self.budget_warning_ratio
        )
        providers = self.providers
        if cost_optimized and providers:
            providers = [min(providers, key=lambda provider: provider.cost_per_1k_tokens)]

        last_error: str | None = None
        for provider in providers:
            breaker = self.breakers[provider.name]
            try:
                response = breaker.call(provider.complete, prompt)
            except (ProviderError, CircuitOpenError) as exc:
                last_error = str(exc)
                continue

            if self.cache is not None:
                self.cache.set(prompt, response.text, {"provider": provider.name})
            with self._cost_lock:
                self.cumulative_cost += response.estimated_cost
            return GatewayResponse(
                text=response.text,
                route=(
                    "cost_optimized"
                    if cost_optimized
                    else "primary"
                    if provider is self.providers[0]
                    else "fallback"
                ),
                provider=response.provider,
                cache_hit=False,
                latency_ms=response.latency_ms,
                estimated_cost=response.estimated_cost,
            )

        return GatewayResponse(
            text="The service is temporarily degraded. Please try again soon.",
            route="static_fallback",
            provider=None,
            cache_hit=False,
            latency_ms=0.0,
            estimated_cost=0.0,
            error=last_error,
        )
