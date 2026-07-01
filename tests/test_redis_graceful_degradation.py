from __future__ import annotations

from reliability_lab.cache import GracefulRedisCache
from reliability_lab.circuit_breaker import CircuitBreaker
from reliability_lab.gateway import ReliabilityGateway
from reliability_lab.providers import FakeLLMProvider


UNAVAILABLE_REDIS_URL = "redis://localhost:6399/15"


def test_set_and_get_fall_back_when_redis_is_down() -> None:
    cache = GracefulRedisCache(UNAVAILABLE_REDIS_URL, 60, 0.5)
    cache.set("refund policy", "local answer")
    cached, score = cache.get("refund policy")
    assert cached == "local answer"
    assert score == 1.0
    assert cache.degraded
    assert cache.fallback_count >= 2
    assert cache.last_error is not None
    cache.close()


def test_gateway_keeps_serving_when_redis_cache_is_down() -> None:
    cache = GracefulRedisCache(UNAVAILABLE_REDIS_URL, 60, 0.5)
    provider = FakeLLMProvider("primary", 0.0, 1, 0.001)
    breaker = CircuitBreaker("primary", 3, 1)
    gateway = ReliabilityGateway([provider], {"primary": breaker}, cache)

    first = gateway.complete("cached during outage")
    second = gateway.complete("cached during outage")

    assert first.route == "primary"
    assert second.cache_hit
    assert second.route == "cache_hit:1.00"
    assert cache.degraded
    cache.close()


def test_privacy_guard_still_applies_during_outage() -> None:
    cache = GracefulRedisCache(UNAVAILABLE_REDIS_URL, 60, 0.3)
    cache.set("account balance for user 123", "sensitive answer")
    cached, _ = cache.get("account balance for user 123")
    assert cached is None
    cache.close()
