"""Reported review cost: totals from saved verdicts and a monthly budget check.

Cost is whatever a provider reports with its reply. OpenRouter reports the
amount charged in credits, which it prices in US dollars. Native OpenAI and
Anthropic replies carry token counts but no cost, so their reviews are counted
as unreported rather than estimated from a price list that would go stale.

Limits of the budget check, stated wherever it is used:
  - it counts only verdicts saved in the directory it is given;
  - a reviewer that failed, or a provider that reports no cost, adds nothing;
  - it is checked before a review starts, so one review can go past it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .protocol import Verdict


def valid_cost(value: object) -> float | None:
    """A provider-reported cost, or None when absent or not a sane number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    cost = float(value)
    return cost if math.isfinite(cost) and cost >= 0 else None


@dataclass
class Spend:
    cost: float = 0.0
    reviews: int = 0
    reported: int = 0
    runs: int = 0
    by_model: dict[str, float] = field(default_factory=dict)
    by_day: dict[str, float] = field(default_factory=dict)
    unreadable: int = 0


def verdict_cost(verdict: Verdict) -> tuple[float, int]:
    """Total reported cost of a verdict's reviews and how many reported one."""
    costs = [r.cost for r in verdict.reviews if r.cost is not None]
    return sum(costs), len(costs)


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return now.astimezone(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def collect(directories: list[Path], since: datetime | None = None) -> Spend:
    """Sum reported cost over saved verdicts created at or after ``since``."""
    spend = Spend()
    for directory in directories:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.json")):
            try:
                verdict = Verdict.model_validate_json(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                spend.unreadable += 1
                continue
            created = verdict.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if since is not None and created < since:
                continue
            spend.runs += 1
            day = created.astimezone(timezone.utc).strftime("%Y-%m-%d")
            for review in verdict.reviews:
                spend.reviews += 1
                if review.cost is None:
                    continue
                spend.reported += 1
                spend.cost += review.cost
                spend.by_model[review.model] = spend.by_model.get(review.model, 0.0) + review.cost
                spend.by_day[day] = spend.by_day.get(day, 0.0) + review.cost
    return spend


def money(value: float) -> str:
    return f"${value:.4f}" if value < 1 else f"${value:.2f}"


def cost_line(verdict: Verdict) -> str | None:
    """One display line for a verdict, or None when no reviewer reported a cost."""
    total, reported = verdict_cost(verdict)
    if not reported:
        return None
    line = f"cost {money(total)} reported by {reported} of {len(verdict.reviews)} reviewers"
    if verdict.errors:
        line += "; reviewers that returned no review are not included"
    return line


def parse_budget(raw: str | None) -> float | None:
    if raw is None or not str(raw).strip():
        return None
    try:
        budget = float(raw)
    except ValueError:
        raise ValueError("The budget must be a number of US dollars, for example 5 or 2.50.") from None
    if not math.isfinite(budget) or budget <= 0:
        raise ValueError("The budget must be greater than zero.")
    return budget


def over_budget(budget: float | None, directory: Path, now: datetime | None = None) -> str | None:
    """A refusal message when this month's recorded cost has reached the budget."""
    if budget is None:
        return None
    spent = collect([directory], since=month_start(now)).cost
    if spent < budget:
        return None
    return (f"Monthly budget reached: {money(spent)} of reported cost is recorded in {directory} "
            f"since {month_start(now):%Y-%m-%d} UTC, and the budget is {money(budget)}. Nothing was sent. "
            "Raise --budget or AGENTJURY_BUDGET_USD to continue.")
