from __future__ import annotations

from reliability_lab.metrics import RunMetrics


TARGETS = {
    "availability_min": 0.99,
    "latency_p95_max_ms": 2500.0,
    "fallback_success_rate_min": 0.95,
    "cache_hit_rate_min": 0.1,
    "recovery_time_max_ms": 5000.0,
}


def test_slos_pass_when_targets_are_met() -> None:
    metrics = RunMetrics(
        total_requests=100,
        successful_requests=99,
        failed_requests=1,
        fallback_successes=19,
        static_fallbacks=1,
        cache_hits=10,
        recovery_time_ms=4000,
        latencies_ms=[100, 200, 300],
    )
    results = metrics.evaluate_slos(**TARGETS)
    assert set(results.values()) == {"pass"}


def test_slos_fail_when_targets_are_missed() -> None:
    metrics = RunMetrics(
        total_requests=100,
        successful_requests=98,
        failed_requests=2,
        fallback_successes=8,
        static_fallbacks=2,
        cache_hits=9,
        recovery_time_ms=6000,
        latencies_ms=[3000],
    )
    results = metrics.evaluate_slos(**TARGETS)
    assert set(results.values()) == {"fail"}


def test_recovery_slo_is_inconclusive_without_recovery_event() -> None:
    metrics = RunMetrics(
        total_requests=1,
        successful_requests=1,
        cache_hits=1,
        latencies_ms=[100],
    )
    results = metrics.evaluate_slos(**TARGETS)
    assert results["recovery_time"] == "inconclusive"
