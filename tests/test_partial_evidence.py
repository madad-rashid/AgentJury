"""A finding with failed excerpts is dropped only when that cannot make the review more permissive."""

import json

import pytest

from agentjury.judges.base import Completion, Judge
from agentjury.panel import Panel
from agentjury.protocol import Review, ReviewRequest, Vote

REQUEST = ReviewRequest(
    task="Calculate 17 multiplied by 19 and explain the method.",
    output="The product is 324. I multiplied the numbers.",
    context="The correct product is 323.",
)
GOOD = {"output_quote": "The product is 324.", "basis_source": "context",
        "basis_quote": "The correct product is 323."}
BAD = {"output_quote": "PRIVATE_QUOTE not in output", "basis_source": "task",
       "basis_quote": "Calculate 17 multiplied by 19"}


class Replies(Judge):
    provider = "scripted"

    def __init__(self, replies):
        super().__init__("critic", "test", retries=0)
        self.replies = list(replies)
        self.calls = 0

    def complete(self, system, user):
        self.calls += 1
        return Completion(self.replies.pop(0))


def reply(vote, *findings):
    return json.dumps({
        "vote": vote, "score": 4 if vote == "revise" else 8, "reason": "PRIVATE_REASON",
        "findings": [{"text": text, "severity": severity, "evidence": evidence}
                     for text, severity, evidence in findings],
    })


@pytest.mark.parametrize("vote,good_severity,bad_severity", [
    ("revise", "blocking", "minor"),
    ("revise", "major", "major"),
    ("revise", "minor", "minor"),
    ("approve", "minor", "minor"),
    ("abstain", "minor", "minor"),
])
def test_invalid_nonblocking_finding_is_dropped_and_rest_kept(vote, good_severity, bad_severity):
    judge = Replies([reply(vote, ("Checked concern.", good_severity, GOOD),
                           ("PRIVATE_CLAIM", bad_severity, BAD))])
    review = judge.review(REQUEST)
    assert review.vote == vote
    assert [f.text for f in review.findings] == ["Checked concern."]
    assert review.dropped_findings == 1
    assert "1 finding dropped: excerpts failed validation." in review.reason
    assert review.blocking == (good_severity == "blocking")
    assert "PRIVATE" not in review.model_dump_json()
    assert judge.calls == 1


def test_several_dropped_findings_are_counted():
    judge = Replies([reply("revise", ("PRIVATE_CLAIM", "minor", BAD), ("Checked concern.", "major", GOOD),
                           ("PRIVATE_CLAIM", "major", BAD))])
    review = judge.review(REQUEST)
    assert review.dropped_findings == 2
    assert "2 findings dropped" in review.reason
    assert "1 finding with checked excerpts" in review.reason


@pytest.mark.parametrize("vote", ["revise", "approve", "abstain"])
def test_invalid_blocking_finding_still_makes_review_unavailable(vote):
    judge = Replies([reply(vote, ("Checked concern.", "minor", GOOD), ("PRIVATE_CLAIM", "blocking", BAD)),
                     reply("approve")])
    verdict = Panel([judge]).review(REQUEST)
    assert verdict.status == "insufficient_jury" and verdict.responded == 0
    assert "evidence" in verdict.errors[0] and "initial opinion" in verdict.errors[0]
    assert "PRIVATE" not in verdict.model_dump_json()
    assert judge.calls == 1


@pytest.mark.parametrize("vote", ["approve", "abstain"])
def test_approval_cannot_shed_an_invalid_major_concern(vote):
    judge = Replies([reply(vote, ("Checked concern.", "minor", GOOD), ("PRIVATE_CLAIM", "major", BAD))])
    with pytest.raises(ValueError, match="evidence failed validation"):
        judge.review(REQUEST)


@pytest.mark.parametrize("vote", ["revise", "approve", "abstain"])
def test_review_with_no_checked_finding_left_is_unavailable(vote):
    judge = Replies([reply(vote, ("PRIVATE_CLAIM", "minor", BAD), ("PRIVATE_CLAIM", "minor", None))])
    with pytest.raises(ValueError, match="evidence failed validation"):
        judge.review(REQUEST)


def test_panel_counts_salvaged_review_toward_quorum():
    salvaged = Replies([reply("revise", ("Checked concern.", "major", GOOD), ("PRIVATE_CLAIM", "minor", BAD))])
    other = Replies([reply("approve")])
    other.role = "accuracy"
    verdict = Panel([salvaged, other]).review(REQUEST)
    assert verdict.responded == 2 and verdict.status != "insufficient_jury"
    assert not verdict.errors


def test_older_saved_reviews_load_with_zero_dropped():
    legacy = {"judge": "critic/x", "role": "critic", "provider": "x", "model": "m", "vote": "approve",
              "score": 8, "reason": "Fine.", "rubric_version": "0.7", "prompt_hash": "abc"}
    assert Review.model_validate(legacy).dropped_findings == 0
