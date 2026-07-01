from __future__ import annotations

from reliability_lab.cache import ResponseCache
from reliability_lab.circuit_breaker import CircuitBreaker
from reliability_lab.gateway import ReliabilityGateway
from reliability_lab.providers import FakeLLMProvider


def _gateway(max_cost: float = 10.0) -> ReliabilityGateway:
    expensive = FakeLLMProvider("expensive", 0.0, 1, 0.02)
    cheap = FakeLLMProvider("cheap", 0.0, 1, 0.001)
    breakers = {
        "expensive": CircuitBreaker("expensive", 3, 1),
        "cheap": CircuitBreaker("cheap", 3, 1),
    }
    return ReliabilityGateway(
        [expensive, cheap],
        breakers,
        ResponseCache(60, 0.9),
        max_cost=max_cost,
        budget_warning_ratio=0.8,
    )


def test_routes_only_to_cheapest_provider_after_warning_threshold() -> None:
    gateway = _gateway()
    gateway.cumulative_cost = 8.0
    result = gateway.complete("cost-aware request")
    assert result.provider == "cheap"
    assert result.route == "cost_optimized"


def test_budget_exhaustion_is_cache_only() -> None:
    gateway = _gateway()
    gateway.cache.set("known request", "cached answer")  # type: ignore[union-attr]
    gateway.cumulative_cost = 10.0

    cached = gateway.complete("known request")
    uncached = gateway.complete("unknown request")

    assert cached.cache_hit
    assert uncached.route == "budget_exhausted"
    assert uncached.estimated_cost == 0.0
    assert uncached.error == "cost_budget_exhausted"


def test_cost_is_accumulated_after_provider_success() -> None:
    gateway = _gateway()
    result = gateway.complete("normal request")
    assert result.route == "primary"
    assert gateway.cumulative_cost == result.estimated_cost
