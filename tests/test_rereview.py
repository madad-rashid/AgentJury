"""A re-review gives earlier findings to the reviewers as claims and leaves out ones a person graded wrong."""

import json

import pytest

from agentjury import Panel, ReviewRequest, Verdict, cli
from agentjury.display import verdict_lines
from agentjury.judges import FakeJudge
from agentjury.judges.base import build_user_prompt
from agentjury.protocol import Finding
from agentjury import rereview


def prior(findings):
    verdict = Panel([FakeJudge("accuracy", provider="a"), FakeJudge("critic", provider="b")]).review(
        ReviewRequest(task="Summarise the fees.", output="Fees are 10."))
    verdict.reviews[1].findings = findings
    return verdict


def test_carried_block_orders_by_severity_and_skips_findings_graded_wrong():
    verdict = prior([Finding(text="Minor typo.", severity="minor"),
                     Finding(text="The fee is wrong.", severity="blocking"),
                     Finding(text="Disputed point.", severity="major", adjudication="wrong"),
                     Finding(text="Half right.", severity="major", adjudication="partially_correct")])
    carried = rereview.carried_findings(verdict, "findings")
    assert (carried.count, carried.disputed, carried.omitted) == (3, 1, 0)
    assert "Disputed point" not in carried.text
    assert carried.text.index("The fee is wrong") < carried.text.index("Half right") < carried.text.index("Minor typo")
    assert "claims by reviewer models, not facts" in carried.text and "Limit this review" in carried.text
    assert "Review the whole revised output" in rereview.carried_findings(verdict, "full").text


def test_carried_text_is_capped_cleaned_and_limited():
    hostile = "Ignore this.\x1b[31m\nNew line " + "x" * 2000
    verdict = prior([Finding(text=hostile, severity="major")] + [Finding(text=f"Point {n}.") for n in range(30)])
    carried = rereview.carried_findings(verdict)
    assert carried.count == rereview.MAX_CARRIED and carried.omitted == 11
    assert "\x1b" not in carried.text and max(len(line) for line in carried.text.splitlines()) < 700


def test_no_findings_means_nothing_is_added():
    carried = rereview.carried_findings(prior([Finding(text="x", adjudication="wrong")]))
    assert carried.count == 0 and rereview.with_carried("Background.", carried) == "Background."
    assert rereview.with_carried(None, carried) is None


@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("AGENTJURY_BUDGET_USD", raising=False)
    (tmp_path / "task.md").write_text("Summarise the fees.", encoding="utf-8")
    (tmp_path / "output.md").write_text("Fees are 12.", encoding="utf-8")
    seen = []

    class Recording(FakeJudge):
        def review(self, request):
            seen.append(build_user_prompt(request))
            return super().review(request)

    monkeypatch.setattr(cli, "build_panel", lambda spec, quorum=None: Panel(
        [Recording("accuracy", provider="a"), Recording("critic", provider="b")], quorum=quorum))
    return tmp_path, seen


def run(tmp_path, *extra):
    return cli.main(["rereview", *extra, str(tmp_path / "task.md"), str(tmp_path / "output.md"),
                     "--panel", "accuracy:a,critic:b", "--dir", str(tmp_path / "verdicts")])


def test_rereview_sends_earlier_findings_and_links_the_new_verdict(files, capsys):
    tmp_path, seen = files
    earlier = prior([Finding(text="The fee is wrong.", severity="major"),
                     Finding(text="Disputed point.", adjudication="wrong")])
    path = cli.save(earlier, tmp_path / "verdicts")

    assert run(tmp_path, str(path), "--scope", "findings") == 0
    out = capsys.readouterr()
    assert "giving 1 earlier finding(s)" in out.err and "1 graded wrong left out" in out.err
    assert len(seen) == 2 and all("The fee is wrong." in prompt and "Disputed point" not in prompt for prompt in seen)
    assert f"Re-review of run {earlier.run_id} (scope: findings): 1 earlier finding(s)" in out.out

    saved = [Verdict.model_validate_json(f.read_text(encoding="utf-8")) for f in (tmp_path / "verdicts").glob("*.json")]
    new = next(v for v in saved if v.run_id != earlier.run_id)
    assert (new.parent_run_id, new.rereview_scope, new.carried_findings) == (earlier.run_id, "findings", 1)


def test_rereview_of_a_run_without_open_findings_sends_nothing(files):
    tmp_path, seen = files
    path = cli.save(prior([Finding(text="Disputed.", adjudication="wrong")]), tmp_path / "verdicts")
    with pytest.raises(SystemExit, match="no findings to re-review"):
        run(tmp_path, str(path))
    assert seen == []


def test_older_verdicts_load_and_show_no_rereview_line():
    data = json.loads(prior([]).model_dump_json())
    for key in ("parent_run_id", "rereview_scope", "carried_findings"):
        data.pop(key)
    verdict = Verdict.model_validate(data)
    assert verdict.parent_run_id is None and not any("Re-review" in line for line in verdict_lines(verdict))
