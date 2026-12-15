"""A required role can only make a verdict less favourable."""

import pytest

from agentjury.aggregate import aggregate
from agentjury.display import verdict_lines
from agentjury.judges.fake import FakeJudge
from agentjury.panel import Panel
from agentjury.panel_config import build_panel
from agentjury.protocol import Finding, Review, ReviewRequest, Verdict

REQUEST = ReviewRequest(task="Add two numbers.", output="return a + b")


def review(role, provider, vote="approve", severity=None):
    findings = [Finding(text="Concern.", severity=severity)] if severity else []
    return Review(judge=f"{role}/{provider}", role=role, provider=provider, model="m", vote=vote,
                  score=8 if vote == "approve" else 4, reason="r", findings=findings,
                  rubric_version="0.7", prompt_hash="h")


def run(reviews, required=None, requested=None):
    return aggregate(REQUEST, reviews, requested=requested or len(reviews), required_roles=required)


APPROVERS = [review("correctness", "a"), review("tests", "b")]


def test_majority_approval_with_a_major_objection_is_verified_without_required_roles():
    verdict = run(APPROVERS + [review("security", "c", "revise", "major")])
    assert verdict.status == "verified" and verdict.required_unmet == []


@pytest.mark.parametrize("severity", ["major", "blocking"])
def test_required_specialist_with_major_objection_overrides_the_majority(severity):
    verdict = run(APPROVERS + [review("security", "c", "revise", severity)], ["security"])
    assert (verdict.up, verdict.down) == (2, 1)
    assert verdict.status == "needs_revision"
    assert verdict.required_unmet == ["security: unresolved major finding"]
    assert verdict.required_roles == ["security"]


def test_required_specialist_with_only_minor_objection_does_not_override():
    verdict = run(APPROVERS + [review("security", "c", "revise", "minor")], ["security"])
    assert verdict.status == "verified" and verdict.required_unmet == []


def test_approving_required_specialist_leaves_the_verdict_verified():
    verdict = run(APPROVERS + [review("security", "c")], ["security"])
    assert verdict.status == "verified" and verdict.required_unmet == []


@pytest.mark.parametrize("extra", [[], [review("security", "c", "abstain")]])
def test_missing_or_abstaining_required_specialist_means_no_verdict(extra):
    verdict = run(APPROVERS + extra, ["security"], requested=3)
    assert verdict.status == "insufficient_jury"
    assert verdict.required_unmet == ["security: no review"]


def test_required_roles_never_improve_a_verdict():
    reviews = [review("correctness", "a", "revise", "major"), review("tests", "b", "revise", "major"),
               review("security", "c")]
    assert run(reviews, ["security"]).status == run(reviews).status == "needs_revision"
    blocked = [review("correctness", "a", "revise", "blocking"), review("tests", "b", "revise", "blocking")]
    verdict = run(blocked, ["security"], requested=3)
    assert verdict.status == "blocked" and verdict.required_unmet == ["security: no review"]


def test_no_voters_reports_every_required_role_unmet():
    verdict = run([review("security", "c", "abstain")], ["security", "tests"])
    assert verdict.status == "insufficient_jury"
    assert verdict.required_unmet == ["security: no review", "tests: no review"]


def test_panel_rejects_a_required_role_it_does_not_have():
    with pytest.raises(ValueError, match="Required role\\(s\\) not on the panel: security"):
        Panel([FakeJudge("accuracy", provider="a")], required_roles=["security"])


def test_panel_applies_required_roles_and_display_names_them():
    panel = Panel([
        FakeJudge("accuracy", provider="a"), FakeJudge("executive", provider="b"),
        FakeJudge("critic", provider="c", vote="revise", score=4,
                  findings=[{"text": "Unsupported claim.", "severity": "major"}]),
    ], required_roles=["critic", "critic"])
    for judge in panel.judges:
        judge.requires_evidence = False
    verdict = panel.review(REQUEST)
    assert verdict.status == "needs_revision" and verdict.required_roles == ["critic"]
    text = "\n".join(verdict_lines(verdict))
    assert "Required reviewer not satisfied: critic: unresolved major finding" in text


def test_shared_parser_passes_required_roles(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    panel = build_panel("accuracy:openrouter:openai/x,critic:openrouter:anthropic/y", required_roles=["critic"])
    assert panel.required_roles == ["critic"]
    with pytest.raises(ValueError, match="not on the panel"):
        build_panel("accuracy:openrouter:openai/x", required_roles=["critic"])


def test_older_saved_verdicts_load_without_the_new_fields():
    data = run(APPROVERS).model_dump(mode="json")
    del data["required_roles"], data["required_unmet"]
    loaded = Verdict.model_validate(data)
    assert loaded.required_roles == [] and loaded.required_unmet == []
