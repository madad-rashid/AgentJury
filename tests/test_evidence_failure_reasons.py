"""A rejected review says which check failed, without any case text."""

import json

import pytest

from agentjury.judges.base import Completion, Judge
from agentjury.judges.evidence import evidence_failures
from agentjury.panel import Panel
from agentjury.protocol import Artifact, FindingEvidence, ReviewRequest

REQUEST = ReviewRequest(task="Calculate 17 multiplied by 19.", output="The product is 324.",
                        context="The correct product is 323.",
                        artifacts=[Artifact(artifact_id="note", name="note.md", content="READY")])


def evidence(**changes):
    base = {"output_quote": "The product is 324.", "basis_source": "context",
            "basis_quote": "The correct product is 323."}
    base.update(changes)
    return FindingEvidence(**base)


@pytest.mark.parametrize("item,expected", [
    (None, "no evidence given"),
    (evidence(output_quote="SECRET_TEXT"), "output excerpt not found in its source (11 chars)"),
    (evidence(output_quote="   "), "output excerpt empty"),
    (evidence(output_quote="x" * 300), "output excerpt too long (300 chars, limit 240)"),
    (evidence(output_artifact_id="missing"), "output excerpt names an unknown artifact"),
    (evidence(basis_quote="SECRET_TEXT"), "basis excerpt (context) not found in its source (11 chars)"),
    (evidence(basis_source="artifact", basis_artifact_id="missing"), "basis excerpt names an unknown artifact"),
    (evidence(basis_artifact_id="note"), "basis excerpt gives an artifact ID for a non-artifact source"),
    (evidence(basis_source="output", basis_quote="The product is 324."), "basis excerpt repeats the output excerpt"),
    (evidence(basis_source="reviewer_rule", basis_quote="SECRET_TEXT"),
     "basis excerpt (reviewer_rule) not found in its source (11 chars)"),
])
def test_each_failure_has_a_text_free_reason(item, expected):
    assert evidence_failures([evidence(), item], REQUEST) == [(1, expected)]


class Replies(Judge):
    provider = "scripted"

    def __init__(self, reply):
        super().__init__("critic", "test", retries=0)
        self.reply = reply

    def complete(self, system, user):
        return Completion(self.reply)


def finding(severity, **changes):
    return {"text": "SECRET_CLAIM", "severity": severity, "evidence": evidence(**changes).model_dump()}


def test_unavailable_review_names_the_failed_finding_and_check():
    reply = json.dumps({"vote": "revise", "score": 3, "reason": "SECRET_REASON", "findings": [
        finding("minor"), finding("blocking", output_quote="SECRET_TEXT")]})
    verdict = Panel([Replies(reply)]).review(REQUEST)
    error = verdict.errors[0]
    assert "evidence failed validation (initial opinion); review unavailable." in error
    assert "finding 2 of 2 (blocking): output excerpt not found in its source (11 chars)" in error
    assert "SECRET" not in verdict.model_dump_json()


def test_revise_without_findings_says_so():
    reply = json.dumps({"vote": "revise", "score": 3, "reason": "SECRET_REASON", "findings": []})
    with pytest.raises(ValueError, match="A revise vote came with no findings."):
        Replies(reply).review(REQUEST)


def test_long_failure_lists_are_capped():
    reply = json.dumps({"vote": "approve", "score": 8, "reason": "r", "findings": [
        finding("minor", output_quote=f"SECRET_{n}") for n in range(8)]})
    with pytest.raises(ValueError) as failure:
        Replies(reply).review(REQUEST)
    message = str(failure.value)
    assert "finding 5 of 8" in message and "finding 6 of 8" not in message
    assert "and 3 more" in message and "SECRET" not in message
