"""A retry asks only reviewers that never answered, about the same text, and keeps everything else."""

import json

import pytest

from agentjury import Panel, ReviewRequest, Verdict, cli
from agentjury.judges import FakeJudge
from agentjury.judges.base import Completion, Judge
from agentjury.judges.compatible import _sanitized_error
from agentjury.panel import _replied


class Scripted(Judge):
    """Replies in order; an exception in the script is raised."""

    def __init__(self, role, provider, replies):
        super().__init__(role, "m", retries=0)
        self.provider = provider
        self.replies = list(replies)
        self.calls = 0

    def complete(self, system, user):
        self.calls += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return Completion(reply, cost=0.01)


APPROVE = json.dumps({"vote": "approve", "score": 9, "reason": "ok", "findings": []})
UNSUPPORTED = json.dumps({"vote": "revise", "score": 2, "reason": "bad", "findings": [
    {"text": "Fraud.", "severity": "blocking",
     "evidence": {"output_quote": "not there", "basis_source": "task", "basis_quote": "Summarise"}}]})


@pytest.mark.parametrize("exc,replied", [
    (ConnectionError("x"), False), (TimeoutError("x"), False),
    (_sanitized_error("openrouter", "a/b:free", type("RateLimitError", (Exception,), {"status_code": 429})()), False),
    (_sanitized_error("openrouter", "a/b", type("APIConnectionError", (Exception,), {})()), False),
    (_sanitized_error("openrouter", "a/b", ValueError("incomplete")), True),
    (_sanitized_error("openrouter", "a/b", type("APITimeoutError", (Exception,), {})()), False),
    (_sanitized_error("openrouter", "a/b", type("SomeNewParsingError", (Exception,), {})()), True),
    (RuntimeError("CustomError"), True), (RuntimeError("x: StrangeTimeout"), True),
    (ValueError("evidence failed"), True), (RuntimeError("custom judge text"), True), (Exception("?"), True),
])
def test_only_clear_transport_errors_count_as_unanswered(exc, replied):
    assert _replied(exc) is replied


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("AGENTJURY_BUDGET_USD", raising=False)
    (tmp_path / "task.md").write_text("Summarise the fees.", encoding="utf-8")
    (tmp_path / "output.md").write_text("Fees are 12.", encoding="utf-8")

    def start(first, second):
        judges = [Scripted("accuracy", "a", first), Scripted("critic", "b", second)]
        monkeypatch.setattr(cli, "build_panel", lambda spec, quorum=None: Panel(judges, quorum=quorum))
        return judges

    def run(command, *extra):
        return cli.main([command, *extra, str(tmp_path / "task.md"), str(tmp_path / "output.md"),
                         "--panel", "x", "--dir", str(tmp_path / "v")])

    def saved():
        (path,) = (tmp_path / "v").glob("*.json")
        return path, Verdict.model_validate_json(path.read_text(encoding="utf-8"))
    return tmp_path, start, run, saved


def test_retry_completes_the_run_without_asking_the_other_reviewer_again(setup, capsys):
    _, start, run, saved = setup
    judges = start([APPROVE], [ConnectionError("down"), APPROVE])
    assert run("review", "--task-type", "summary") == 3
    _, before = saved()
    assert f"agentjury retry {before.run_id}" in capsys.readouterr().out
    cli.main(["adjudicate", before.run_id, "--judge", "accuracy", "--verdict", "agree",
              "--dir", str(saved()[0].parent)])

    assert run("retry", before.run_id) == 0
    _, after = saved()
    assert [j.calls for j in judges] == [1, 2]
    assert (after.run_id, after.request_id, after.created_at) == (before.run_id, before.request_id, before.created_at)
    assert after.status == "verified" and after.errors == [] and after.failed_reviewers == []
    assert after.reviews[0].review_id == before.reviews[0].review_id and after.reviews[0].human_review
    assert after.reviews[1].run_id == after.run_id and after.reviews[1].request_id == after.request_id
    assert after.retries[0].previous_status == "insufficient_jury"


def test_retry_that_fails_again_can_be_retried_later(setup):
    _, start, run, saved = setup
    start([APPROVE], [ConnectionError("1"), ConnectionError("2"), APPROVE])
    run("review")
    run_id = saved()[1].run_id
    assert run("retry", run_id) == 3 and len(saved()[1].errors) == 1
    assert run("retry", run_id) == 0 and len(saved()[1].retries) == 2


@pytest.mark.parametrize("script", [
    [UNSUPPORTED],                                # a blocking concern with a bad quote
    ["not JSON", ConnectionError("down")],        # an unreadable reply, then an outage
])
def test_a_reviewer_that_answered_is_never_asked_again(setup, script):
    _, start, run, saved = setup
    judges = start([APPROVE], [*script, APPROVE])
    assert run("review") == 3
    calls = judges[1].calls
    with pytest.raises(SystemExit, match="did answer"):
        run("retry", saved()[1].run_id)
    assert judges[1].calls == calls


def test_changed_text_or_panel_is_refused_before_sending(setup, monkeypatch):
    tmp_path, start, run, saved = setup
    judges = start([APPROVE], [ConnectionError("down"), APPROVE])
    run("review")
    run_id = saved()[1].run_id
    (tmp_path / "output.md").write_text("Fees are 13.", encoding="utf-8")
    with pytest.raises(SystemExit, match="differs from what this run reviewed"):
        run("retry", run_id)
    (tmp_path / "output.md").write_text("Fees are 12.", encoding="utf-8")
    monkeypatch.setattr(cli, "build_panel", lambda spec: Panel([judges[1]]))
    with pytest.raises(SystemExit, match="panel differs"):
        run("retry", run_id)
    assert judges[1].calls == 1


def test_complete_and_older_runs_cannot_be_retried(setup):
    _, start, run, saved = setup
    start([APPROVE], [APPROVE])
    run("review")
    path, verdict = saved()
    with pytest.raises(SystemExit, match="Every reviewer"):
        run("retry", verdict.run_id)
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("failed_reviewers", "request_digest", "retries"):
        data.pop(key)
    data["errors"] = ["critic/b: ConnectionError: down"]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit, match="before retries were supported"):
        run("retry", verdict.run_id)


def test_merge_refuses_a_run_that_was_completed_meanwhile():
    judges = [FakeJudge("accuracy", provider="a"), FakeJudge("critic", provider="b", fail_times=2)]
    panel, request = Panel(judges), ReviewRequest(task="t", output="o")
    verdict = panel.review(request)
    reviews, failed = panel.retry(request, verdict)
    done = panel.merge(request, verdict, reviews, failed)
    with pytest.raises(ValueError, match="changed while"):
        panel.merge(request, done, reviews, failed)
