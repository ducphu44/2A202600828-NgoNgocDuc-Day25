from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]
from pydantic import BaseModel, Field


class ProviderConfig(BaseModel):
    name: str
    fail_rate: float = Field(ge=0.0, le=1.0)
    base_latency_ms: int = Field(gt=0)
    cost_per_1k_tokens: float = Field(ge=0.0)


class CircuitBreakerConfig(BaseModel):
    failure_threshold: int = Field(gt=0)
    reset_timeout_seconds: float = Field(gt=0)
    success_threshold: int = Field(gt=0)
    backend: str = "memory"
    redis_url: str = "redis://localhost:6379/0"
    state_ttl_seconds: int = Field(default=60, gt=0)


class CacheConfig(BaseModel):
    enabled: bool = True
    backend: str = "memory"  # "memory" or "redis"
    ttl_seconds: int = Field(gt=0)
    similarity_threshold: float = Field(ge=0.0, le=1.0)
    redis_url: str = "redis://localhost:6379/0"


class LoadTestConfig(BaseModel):
    requests: int = Field(gt=0)
    workers: int = Field(default=1, gt=0)


class CostBudgetConfig(BaseModel):
    enabled: bool = False
    max_cost: float = Field(default=1.0, gt=0)
    warning_ratio: float = Field(default=0.8, gt=0.0, lt=1.0)


class SLOConfig(BaseModel):
    availability_min: float = Field(default=0.99, ge=0.0, le=1.0)
    latency_p95_max_ms: float = Field(default=2500.0, gt=0.0)
    fallback_success_rate_min: float = Field(default=0.95, ge=0.0, le=1.0)
    cache_hit_rate_min: float = Field(default=0.1, ge=0.0, le=1.0)
    recovery_time_max_ms: float = Field(default=5000.0, gt=0.0)


class ScenarioConfig(BaseModel):
    name: str
    description: str = ""
    provider_overrides: dict[str, float] = Field(default_factory=dict)


class LabConfig(BaseModel):
    providers: list[ProviderConfig]
    circuit_breaker: CircuitBreakerConfig
    cache: CacheConfig
    load_test: LoadTestConfig
    cost_budget: CostBudgetConfig = Field(default_factory=CostBudgetConfig)
    slos: SLOConfig = Field(default_factory=SLOConfig)
    scenarios: list[ScenarioConfig] = Field(default_factory=list)


def load_config(path: str | Path) -> LabConfig:
    raw: dict[str, Any] = yaml.safe_load(Path(path).read_text())
    return LabConfig.model_validate(raw)
