"""Reported cost is recorded, totalled and used for a monthly budget; never estimated."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from agentjury import cli, spend
from agentjury.display import verdict_lines
from agentjury.judges.base import Completion, Judge
from agentjury.panel import Panel
from agentjury.protocol import ReviewRequest

REQUEST = ReviewRequest(task="Add two numbers.", output="return a + b")
APPROVE = json.dumps({"vote": "approve", "score": 9, "reason": "ok", "findings": []})


class Priced(Judge):
    def __init__(self, role, provider, replies, model="m"):
        super().__init__(role, model, retries=0)
        self.provider = provider
        self.replies = list(replies)

    def complete(self, system, user):
        text, cost = self.replies.pop(0)
        return Completion(text, cost=cost)


def verdict(costs=(0.01, 0.02)):
    judges = [Priced("accuracy", "a", [(APPROVE, costs[0])], "model-a"),
              Priced("critic", "b", [(APPROVE, costs[1])], "model-b")]
    return Panel(judges).review(REQUEST)


@pytest.mark.parametrize("value,expected", [
    (0.5, 0.5), (0, 0.0), (3, 3.0), (None, None), ("0.5", None), (True, None),
    (-1, None), (float("nan"), None), (float("inf"), None),
])
def test_only_sane_reported_numbers_count_as_cost(value, expected):
    assert spend.valid_cost(value) == expected


def test_review_records_reported_cost_and_display_totals_it():
    result = verdict()
    assert [r.cost for r in result.reviews] == [0.01, 0.02]
    assert "cost $0.0300 reported by 2 of 2 reviewers" in verdict_lines(result)


def test_cost_of_a_json_retry_is_added():
    judge = Priced("accuracy", "a", [("not JSON", 0.01), (APPROVE, 0.02)])
    assert judge.review(REQUEST).cost == pytest.approx(0.03)


def test_missing_cost_is_not_estimated_or_shown():
    result = verdict(costs=(None, None))
    assert [r.cost for r in result.reviews] == [None, None]
    assert not any(line.startswith("cost ") for line in verdict_lines(result))
    partial = verdict(costs=(0.01, None))
    assert "cost $0.0100 reported by 1 of 2 reviewers" in verdict_lines(partial)


def save(directory, result, created=None):
    if created:
        result.created_at = created
    cli.save(result, directory)


def test_collect_totals_by_model_and_day_and_respects_since(tmp_path):
    now = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
    save(tmp_path, verdict(), now)
    save(tmp_path, verdict(costs=(0.10, None)), now - timedelta(days=1))
    save(tmp_path, verdict(costs=(5.0, 5.0)), now - timedelta(days=40))
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    total = spend.collect([tmp_path], since=spend.month_start(now))
    assert total.cost == pytest.approx(0.13) and total.runs == 2
    assert (total.reviews, total.reported, total.unreadable) == (4, 3, 1)
    assert total.by_model == pytest.approx({"model-a": 0.11, "model-b": 0.02})
    assert total.by_day == pytest.approx({"2026-12-15": 0.03, "2026-12-14": 0.10})
    assert spend.collect([tmp_path]).cost == pytest.approx(10.13)
    assert spend.collect([tmp_path / "missing"]).runs == 0


@pytest.mark.parametrize("raw", ["abc", "0", "-2", "nan"])
def test_bad_budgets_are_rejected(raw):
    with pytest.raises(ValueError):
        spend.parse_budget(raw)


def test_budget_refuses_only_once_recorded_cost_reaches_it(tmp_path):
    now = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
    save(tmp_path, verdict(), now)
    assert spend.parse_budget(None) is None and spend.parse_budget(" ") is None
    assert spend.over_budget(None, tmp_path, now) is None
    assert spend.over_budget(0.05, tmp_path, now) is None
    message = spend.over_budget(0.03, tmp_path, now)
    assert "Monthly budget reached" in message and "Nothing was sent" in message
    assert spend.over_budget(0.03, tmp_path, now + timedelta(days=31)) is None


def run_cli(monkeypatch, argv):
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr("sys.argv", ["agentjury", *argv])
    return cli.main()


def test_review_over_budget_sends_nothing(monkeypatch, tmp_path, capsys):
    save(tmp_path, verdict())
    task, output = tmp_path / "t.md", tmp_path / "o.md"
    task.write_text("Task."), output.write_text("Output.")
    monkeypatch.setattr(cli, "build_panel", lambda *a, **k: pytest.fail("a panel was built"))
    code = run_cli(monkeypatch, ["review", str(task), str(output), "--panel", "accuracy:openai",
                                 "--dir", str(tmp_path), "--budget", "0.02"])
    assert code == cli.EXIT_REFUSED and "Monthly budget reached" in capsys.readouterr().err


def test_spend_command_reports_totals(monkeypatch, tmp_path, capsys):
    save(tmp_path, verdict())
    assert run_cli(monkeypatch, ["spend", "--dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "$0.0300" in out and "model-a" in out and "not included" in out
    assert run_cli(monkeypatch, ["spend", "--dir", str(tmp_path), "--days", "7", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["cost"] == pytest.approx(0.03) and data["reviews_with_cost"] == 2
