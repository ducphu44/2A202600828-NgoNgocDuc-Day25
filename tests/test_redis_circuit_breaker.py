from __future__ import annotations

import time

import pytest

from reliability_lab.circuit_breaker import CircuitState, SharedRedisCircuitBreaker


def _redis_available() -> bool:
    breaker: SharedRedisCircuitBreaker | None = None
    try:
        breaker = SharedRedisCircuitBreaker("availability-check", 1, 1)
        breaker.flush()
        return True
    except Exception:
        return False
    finally:
        if breaker is not None:
            breaker.close()


pytestmark = pytest.mark.skipif(not _redis_available(), reason="Redis not running")


@pytest.fixture
def breakers() -> tuple[SharedRedisCircuitBreaker, SharedRedisCircuitBreaker]:
    first = SharedRedisCircuitBreaker("shared-test", 2, 0.05, state_ttl_seconds=30)
    second = SharedRedisCircuitBreaker("shared-test", 2, 0.05, state_ttl_seconds=30)
    first.flush()
    first.close()
    first = SharedRedisCircuitBreaker("shared-test", 2, 0.05, state_ttl_seconds=30)
    yield first, second
    first.flush()
    first.close()
    second.close()


def test_failures_and_open_state_are_shared(
    breakers: tuple[SharedRedisCircuitBreaker, SharedRedisCircuitBreaker],
) -> None:
    first, second = breakers
    first.record_failure()
    first.record_failure()
    assert second.failure_count == 2
    assert second.state == CircuitState.OPEN
    assert not second.allow_request()


def test_only_one_instance_gets_half_open_probe(
    breakers: tuple[SharedRedisCircuitBreaker, SharedRedisCircuitBreaker],
) -> None:
    first, second = breakers
    first.record_failure()
    first.record_failure()
    time.sleep(0.06)
    assert second.allow_request()
    assert second.state == CircuitState.HALF_OPEN
    assert not first.allow_request()


def test_recovery_is_visible_to_other_instances(
    breakers: tuple[SharedRedisCircuitBreaker, SharedRedisCircuitBreaker],
) -> None:
    first, second = breakers
    first.record_failure()
    first.record_failure()
    time.sleep(0.06)
    assert second.allow_request()
    second.record_success()
    assert first.state == CircuitState.CLOSED
