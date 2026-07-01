from __future__ import annotations

import time

from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
)

from reliability_lab.circuit_breaker import CircuitBreaker, CircuitState


@given(
    failure_threshold=st.integers(min_value=1, max_value=10),
    failures=st.integers(min_value=0, max_value=20),
)
def test_failure_threshold_property(failure_threshold: int, failures: int) -> None:
    breaker = CircuitBreaker("fuzz", failure_threshold, 60)
    for _ in range(failures):
        breaker.record_failure()

    expected = (
        CircuitState.OPEN
        if failures >= failure_threshold
        else CircuitState.CLOSED
    )
    assert breaker.state == expected
    assert breaker.failure_count == failures
    assert breaker.success_count == 0


@given(
    failures_before_success=st.integers(min_value=0, max_value=20),
    successes=st.integers(min_value=1, max_value=20),
)
def test_success_resets_failure_counter_property(
    failures_before_success: int,
    successes: int,
) -> None:
    breaker = CircuitBreaker("fuzz", failure_threshold=100, reset_timeout_seconds=60)
    for _ in range(failures_before_success):
        breaker.record_failure()
    for _ in range(successes):
        breaker.record_success()

    assert breaker.state == CircuitState.CLOSED
    assert breaker.failure_count == 0
    assert breaker.success_count == successes


@given(
    failure_threshold=st.integers(min_value=1, max_value=10),
    success_threshold=st.integers(min_value=1, max_value=10),
)
def test_half_open_probe_properties(
    failure_threshold: int,
    success_threshold: int,
) -> None:
    failed_probe = CircuitBreaker(
        "failed-probe",
        failure_threshold,
        60,
        success_threshold,
        state=CircuitState.HALF_OPEN,
    )
    failed_probe.record_failure()
    assert failed_probe.state == CircuitState.OPEN
    assert failed_probe.transition_log[-1]["reason"] == "probe_failure"

    successful_probe = CircuitBreaker(
        "successful-probe",
        failure_threshold,
        60,
        success_threshold,
        state=CircuitState.HALF_OPEN,
    )
    for _ in range(success_threshold):
        successful_probe.record_success()
    assert successful_probe.state == CircuitState.CLOSED
    assert successful_probe.failure_count == 0


class CircuitBreakerStateMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.breaker = CircuitBreaker("stateful", 3, 60, success_threshold=2)

    @precondition(lambda self: self.breaker.state != CircuitState.OPEN)
    @rule()
    def record_failure(self) -> None:
        self.breaker.record_failure()

    @precondition(lambda self: self.breaker.state != CircuitState.OPEN)
    @rule()
    def record_success(self) -> None:
        self.breaker.record_success()

    @precondition(lambda self: self.breaker.state == CircuitState.OPEN)
    @rule()
    def advance_to_half_open(self) -> None:
        assert self.breaker.opened_at is not None
        self.breaker.opened_at = time.monotonic() - 61
        assert self.breaker.allow_request()
        assert self.breaker.state == CircuitState.HALF_OPEN

    @invariant()
    def counters_are_never_negative(self) -> None:
        assert self.breaker.failure_count >= 0
        assert self.breaker.success_count >= 0

    @invariant()
    def open_circuit_has_an_open_timestamp(self) -> None:
        if self.breaker.state == CircuitState.OPEN:
            assert self.breaker.opened_at is not None

    @invariant()
    def transition_log_has_no_noop_transitions(self) -> None:
        assert all(
            transition["from"] != transition["to"]
            for transition in self.breaker.transition_log
        )


TestCircuitBreakerStateMachine = CircuitBreakerStateMachine.TestCase
TestCircuitBreakerStateMachine.settings = settings(
    max_examples=100,
    stateful_step_count=50,
    deadline=None,
)
