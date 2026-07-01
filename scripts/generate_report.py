from __future__ import annotations

import argparse
import json
from pathlib import Path


START_MARKER = "<!-- AUTO_METRICS_START -->"
END_MARKER = "<!-- AUTO_METRICS_END -->"


def render_metrics(metrics: dict[str, object]) -> str:
    lines = [
        START_MARKER,
        "## Latest automated metrics",
        "",
        "| Metric | Value |",
        "|---|---:|",
    ]
    for key, value in metrics.items():
        if key in {"scenarios", "slos"}:
            continue
        lines.append(f"| {key} | {value} |")

    lines += ["", "### Scenario status", "", "| Scenario | Status |", "|---|---|"]
    scenarios = metrics.get("scenarios", {})
    if isinstance(scenarios, dict):
        for key, value in scenarios.items():
            lines.append(f"| {key} | {value} |")

    lines += ["", "### SLO status", "", "| SLO | Status |", "|---|---|"]
    slos = metrics.get("slos", {})
    if isinstance(slos, dict):
        for key, value in slos.items():
            lines.append(f"| {key} | {value} |")
    lines.append(END_MARKER)
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--metrics", default="reports/metrics.json")
    parser.add_argument("--out", default="reports/final_report.md")
    args = parser.parse_args()
    metrics = json.loads(Path(args.metrics).read_text())
    generated = render_metrics(metrics)
    destination = Path(args.out)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        report = destination.read_text()
        if START_MARKER in report and END_MARKER in report:
            before = report.split(START_MARKER, 1)[0].rstrip()
            after = report.split(END_MARKER, 1)[1].lstrip()
            report = f"{before}\n\n{generated}\n\n{after}".rstrip() + "\n"
        else:
            report = f"{report.rstrip()}\n\n{generated}\n"
    else:
        report = f"# Day 10 Reliability Final Report\n\n{generated}\n"
    destination.write_text(report)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
