from __future__ import annotations

import csv
import json
from pathlib import Path
from statistics import median
from typing import Iterable

from pydantic import BaseModel, Field


class RunMetrics(BaseModel):
    total_requests: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    fallback_successes: int = 0
    static_fallbacks: int = 0
    cost_optimized_requests: int = 0
    budget_exhausted_requests: int = 0
    cache_hits: int = 0
    circuit_open_count: int = 0
    recovery_time_ms: float | None = None
    estimated_cost: float = 0.0
    estimated_cost_saved: float = 0.0
    duration_ms: float = 0.0
    latencies_ms: list[float] = Field(default_factory=list)
    scenarios: dict[str, str] = Field(default_factory=dict)
    slos: dict[str, str] = Field(default_factory=dict)

    @property
    def availability(self) -> float:
        return self.successful_requests / self.total_requests if self.total_requests else 0.0

    @property
    def error_rate(self) -> float:
        return self.failed_requests / self.total_requests if self.total_requests else 0.0

    @property
    def cache_hit_rate(self) -> float:
        return self.cache_hits / self.total_requests if self.total_requests else 0.0

    @property
    def fallback_success_rate(self) -> float:
        denom = self.fallback_successes + self.static_fallbacks
        return self.fallback_successes / denom if denom else 0.0

    @property
    def throughput_rps(self) -> float:
        duration_seconds = self.duration_ms / 1000
        return self.total_requests / duration_seconds if duration_seconds else 0.0

    def percentile(self, q: float) -> float:
        return percentile(self.latencies_ms, q)

    def evaluate_slos(
        self,
        *,
        availability_min: float,
        latency_p95_max_ms: float,
        fallback_success_rate_min: float,
        cache_hit_rate_min: float,
        recovery_time_max_ms: float,
    ) -> dict[str, str]:
        self.slos = {
            "availability": "pass" if self.availability >= availability_min else "fail",
            "latency_p95": (
                "pass" if self.percentile(95) < latency_p95_max_ms else "fail"
            ),
            "fallback_success_rate": (
                "pass"
                if self.fallback_success_rate >= fallback_success_rate_min
                else "fail"
            ),
            "cache_hit_rate": (
                "pass" if self.cache_hit_rate >= cache_hit_rate_min else "fail"
            ),
            "recovery_time": (
                "inconclusive"
                if self.recovery_time_ms is None
                else "pass"
                if self.recovery_time_ms < recovery_time_max_ms
                else "fail"
            ),
        }
        return self.slos

    def to_report_dict(self) -> dict[str, object]:
        return {
            "total_requests": self.total_requests,
            "availability": round(self.availability, 4),
            "error_rate": round(self.error_rate, 4),
            "latency_p50_ms": round(self.percentile(50), 2),
            "latency_p95_ms": round(self.percentile(95), 2),
            "latency_p99_ms": round(self.percentile(99), 2),
            "fallback_success_rate": round(self.fallback_success_rate, 4),
            "cost_optimized_requests": self.cost_optimized_requests,
            "budget_exhausted_requests": self.budget_exhausted_requests,
            "cache_hit_rate": round(self.cache_hit_rate, 4),
            "circuit_open_count": self.circuit_open_count,
            "recovery_time_ms": self.recovery_time_ms,
            "estimated_cost": round(self.estimated_cost, 6),
            "estimated_cost_saved": round(self.estimated_cost_saved, 6),
            "duration_ms": round(self.duration_ms, 2),
            "throughput_rps": round(self.throughput_rps, 2),
            "scenarios": self.scenarios,
            "slos": self.slos,
        }

    def write_json(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(self.to_report_dict(), indent=2, ensure_ascii=False))

    def write_csv(self, path: str | Path) -> None:
        """Export metrics to CSV format.

        CSV export:
        1. Get report dict via self.to_report_dict()
        2. Flatten the "scenarios" dict: each scenario becomes "scenario_{name}" column
        3. Write a single-row CSV with csv.DictWriter (import csv at top of file)
        4. Create parent directories if needed
        """
        report = self.to_report_dict()
        scenarios = report.pop("scenarios")
        slos = report.pop("slos")
        if isinstance(scenarios, dict):
            report.update(
                {f"scenario_{name}": status for name, status in scenarios.items()}
            )
        if isinstance(slos, dict):
            report.update({f"slo_{name}": status for name, status in slos.items()})
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w", newline="") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=report.keys())
            writer.writeheader()
            writer.writerow(report)


def percentile(values: Iterable[float], q: float) -> float:
    values_sorted = sorted(values)
    if not values_sorted:
        return 0.0
    if q == 50:
        return float(median(values_sorted))
    k = (len(values_sorted) - 1) * q / 100
    lower = int(k)
    upper = min(lower + 1, len(values_sorted) - 1)
    weight = k - lower
    return values_sorted[lower] * (1 - weight) + values_sorted[upper] * weight
