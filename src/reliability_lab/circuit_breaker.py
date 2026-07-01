from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, TypeVar

T = TypeVar("T")


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitOpenError(RuntimeError):
    """Raised when a circuit is open and calls should fail fast."""


@dataclass(slots=True)
class CircuitBreaker:
    """Circuit breaker skeleton.

    Production-safe state machine:
    - CLOSED: calls pass through; count failures.
    - OPEN: fail fast until reset timeout elapses.
    - HALF_OPEN: allow a probe; close on success or re-open on failure.
    """

    name: str
    failure_threshold: int
    reset_timeout_seconds: float
    success_threshold: int = 1
    state: CircuitState = CircuitState.CLOSED
    failure_count: int = 0
    success_count: int = 0
    opened_at: float | None = None
    transition_log: list[dict[str, str | float]] = field(default_factory=list)

    def allow_request(self) -> bool:
        """Return whether a request should be attempted.

        State-based logic:
        - CLOSED → always allow
        - HALF_OPEN → allow (probe request)
        - OPEN → check if reset_timeout_seconds has elapsed since opened_at
          - If elapsed: transition to HALF_OPEN (use _transition()) and allow
          - If not elapsed: deny (return False)

        Use time.monotonic() for elapsed time comparison.
        """
        if self.state == CircuitState.CLOSED:
            return True
        if self.state == CircuitState.HALF_OPEN:
            return True
        if (
            self.opened_at is not None
            and time.monotonic() - self.opened_at >= self.reset_timeout_seconds
        ):
            self._transition(CircuitState.HALF_OPEN, "reset_timeout_elapsed")
            return True
        return False

    def call(self, fn: Callable[..., T], *args: object, **kwargs: object) -> T:
        """Call a function through the circuit breaker.

        Behavior:
        1. Check allow_request() — if denied, raise CircuitOpenError
        2. Try calling fn(*args, **kwargs)
        3. On success: call record_success() and return the result
        4. On exception: call record_failure() and re-raise
        """
        if not self.allow_request():
            raise CircuitOpenError(f"Circuit {self.name} is open")
        try:
            result = fn(*args, **kwargs)
        except Exception:
            self.record_failure()
            raise
        self.record_success()
        return result

    def record_success(self) -> None:
        """Record a successful call.

        Behavior:
        1. Reset failure_count to 0
        2. Increment success_count
        3. If in HALF_OPEN and success_count >= success_threshold:
           - Transition to CLOSED with reason "probe_success"
           - Reset success_count to 0
        """
        self.failure_count = 0
        self.success_count += 1
        if (
            self.state == CircuitState.HALF_OPEN
            and self.success_count >= self.success_threshold
        ):
            self._transition(CircuitState.CLOSED, "probe_success")
            self.success_count = 0
            self.opened_at = None

    def record_failure(self) -> None:
        """Record a failed call.

        Behavior:
        1. Increment failure_count, reset success_count to 0
        2. If in HALF_OPEN state:
           - Immediately transition to OPEN with reason "probe_failure"
           - Set opened_at = time.monotonic()
        3. Else if failure_count >= failure_threshold:
           - Transition to OPEN with reason "failure_threshold_reached"
           - Set opened_at = time.monotonic()

        IMPORTANT: HALF_OPEN and threshold cases need DIFFERENT reasons
        and must be handled separately (if/elif, not combined with or).
        """
        self.failure_count += 1
        self.success_count = 0
        if self.state == CircuitState.HALF_OPEN:
            self._transition(CircuitState.OPEN, "probe_failure")
            self.opened_at = time.monotonic()
        elif self.state == CircuitState.CLOSED and self.failure_count >= self.failure_threshold:
            self._transition(CircuitState.OPEN, "failure_threshold_reached")
            self.opened_at = time.monotonic()

    def _transition(self, new_state: CircuitState, reason: str) -> None:
        if self.state == new_state:
            return
        self.transition_log.append(
            {"from": self.state.value, "to": new_state.value, "reason": reason, "ts": time.time()}
        )
        self.state = new_state


class SharedRedisCircuitBreaker:
    """Redis-backed circuit breaker shared by multiple gateway instances."""

    def __init__(
        self,
        name: str,
        failure_threshold: int,
        reset_timeout_seconds: float,
        success_threshold: int = 1,
        redis_url: str = "redis://localhost:6379/0",
        state_ttl_seconds: int = 60,
        prefix: str = "rl:circuit:",
    ):
        import redis as redis_lib

        self.name = name
        self.failure_threshold = failure_threshold
        self.reset_timeout_seconds = reset_timeout_seconds
        self.success_threshold = success_threshold
        self.state_ttl_seconds = state_ttl_seconds
        self.key = f"{prefix}{name}"
        self.probe_key = f"{self.key}:probe"
        self.instance_id = uuid.uuid4().hex
        self.transition_log: list[dict[str, str | float]] = []
        self._owns_probe = False
        self._redis: Any = redis_lib.Redis.from_url(redis_url, decode_responses=True)
        self._redis.hsetnx(self.key, "state", CircuitState.CLOSED.value)
        self._redis.expire(self.key, self.state_ttl_seconds)

    @property
    def state(self) -> CircuitState:
        value = self._redis.hget(self.key, "state")
        return CircuitState(value or CircuitState.CLOSED.value)

    @property
    def failure_count(self) -> int:
        return int(self._redis.hget(self.key, "failure_count") or 0)

    @property
    def success_count(self) -> int:
        return int(self._redis.hget(self.key, "success_count") or 0)

    @property
    def opened_at(self) -> float | None:
        value = self._redis.hget(self.key, "opened_at")
        return float(value) if value is not None else None

    def allow_request(self) -> bool:
        state = self.state
        if state == CircuitState.CLOSED:
            return True
        if state == CircuitState.HALF_OPEN:
            return self._owns_probe

        opened_at = self.opened_at
        if opened_at is None or time.time() - opened_at < self.reset_timeout_seconds:
            return False
        acquired = self._redis.set(
            self.probe_key,
            self.instance_id,
            nx=True,
            ex=max(1, int(self.reset_timeout_seconds) + 1),
        )
        if not acquired:
            return False
        self._owns_probe = True
        self._transition(CircuitState.HALF_OPEN, "reset_timeout_elapsed")
        return True

    def call(self, fn: Callable[..., T], *args: object, **kwargs: object) -> T:
        if not self.allow_request():
            raise CircuitOpenError(f"Circuit {self.name} is open")
        try:
            result = fn(*args, **kwargs)
        except Exception:
            self.record_failure()
            raise
        self.record_success()
        return result

    def record_success(self) -> None:
        pipeline = self._redis.pipeline()
        pipeline.hset(self.key, "failure_count", 0)
        pipeline.hincrby(self.key, "success_count", 1)
        pipeline.expire(self.key, self.state_ttl_seconds)
        _, success_count, _ = pipeline.execute()
        if self.state == CircuitState.HALF_OPEN and int(success_count) >= self.success_threshold:
            self._transition(CircuitState.CLOSED, "probe_success")
            self._redis.hset(
                self.key,
                mapping={"success_count": 0, "failure_count": 0},
            )
            self._release_probe()

    def record_failure(self) -> None:
        pipeline = self._redis.pipeline()
        pipeline.hincrby(self.key, "failure_count", 1)
        pipeline.hset(self.key, "success_count", 0)
        pipeline.expire(self.key, self.state_ttl_seconds)
        failure_count, _, _ = pipeline.execute()
        if self.state == CircuitState.HALF_OPEN:
            self._open("probe_failure")
            self._release_probe()
        elif self.state == CircuitState.CLOSED and int(failure_count) >= self.failure_threshold:
            self._open("failure_threshold_reached")

    def flush(self) -> None:
        self._redis.delete(self.key, self.probe_key)

    def close(self) -> None:
        self._redis.close()

    def _open(self, reason: str) -> None:
        self._transition(CircuitState.OPEN, reason)
        self._redis.hset(self.key, "opened_at", time.time())
        self._redis.expire(self.key, self.state_ttl_seconds)

    def _release_probe(self) -> None:
        if self._redis.get(self.probe_key) == self.instance_id:
            self._redis.delete(self.probe_key)
        self._owns_probe = False

    def _transition(self, new_state: CircuitState, reason: str) -> None:
        old_state = self.state
        if old_state == new_state:
            return
        now = time.time()
        self._redis.hset(self.key, "state", new_state.value)
        self._redis.expire(self.key, self.state_ttl_seconds)
        self.transition_log.append(
            {"from": old_state.value, "to": new_state.value, "reason": reason, "ts": now}
        )
