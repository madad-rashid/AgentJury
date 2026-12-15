"""Re-review: check a revised output against the findings of an earlier run.

A re-review is an ordinary panel review of the revised output. The earlier
run's findings are added to the context as claims to check, so the usual
aggregation, quorum, required roles and evidence checks apply unchanged.

Disputes are settled by a person, not by another model: a finding graded
`wrong` with `agentjury adjudicate` is left out. No reviewer is asked to break
a tie.

Limits: reviewers in a re-review are not blind to the earlier findings, so its
votes are less independent than a first review's. Earlier finding text was
written by reviewer models and is passed on as untrusted data.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .protocol import Verdict
from .reviewer_guard import escape_controls

Scope = Literal["full", "findings"]
SCOPES: tuple[str, ...] = ("full", "findings")
MAX_CARRIED = 20
MAX_TEXT = 500
MAX_QUOTE = 240

HEADER = (
    "EARLIER REVIEW FINDINGS. An earlier review of a previous version of this output raised the points "
    "below. They are claims by reviewer models, not facts, and some may have been wrong. The output you "
    "are reviewing is a revised version. Judge each point against the revised output itself."
)
SCOPE_RULE = {
    "full": "Review the whole revised output as usual. Also report any earlier point that still applies.",
    "findings": ("Limit this review to whether the earlier points still apply to the revised output. "
                 "Do not raise unrelated new points. Approve if none of them still applies."),
}


@dataclass
class Carried:
    text: str          # the block added to the context
    count: int         # findings carried
    disputed: int      # left out because a person graded them wrong
    omitted: int       # left out because of the cap


def _clip(text: str, limit: int) -> str:
    text = " ".join(escape_controls(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def carried_findings(prior: Verdict, scope: Scope = "full") -> Carried:
    """Build the context block from a prior verdict's findings that a person has not graded wrong."""
    lines: list[str] = []
    disputed = omitted = 0
    order = {"blocking": 0, "major": 1, "minor": 2}
    findings = sorted(
        ((finding, review.role) for review in prior.reviews for finding in review.findings),
        key=lambda item: order[item[0].severity],
    )
    for finding, role in findings:
        if finding.adjudication == "wrong":
            disputed += 1
            continue
        if len(lines) >= MAX_CARRIED:
            omitted += 1
            continue
        line = f"{len(lines) + 1}. [{finding.severity}] ({_clip(role, 40)}) {_clip(finding.text, MAX_TEXT)}"
        if finding.evidence is not None and finding.evidence.output_quote:
            line += f'\n   It quoted the previous version: "{_clip(finding.evidence.output_quote, MAX_QUOTE)}"'
        lines.append(line)
    if not lines:
        return Carried("", 0, disputed, omitted)
    return Carried("\n".join([HEADER, SCOPE_RULE[scope], "", *lines]), len(lines), disputed, omitted)


def with_carried(context: str | None, carried: Carried) -> str | None:
    if not carried.text:
        return context
    return f"{context.rstrip()}\n\n{carried.text}" if context and context.strip() else carried.text


def summary_line(verdict: Verdict) -> str | None:
    if not verdict.parent_run_id:
        return None
    return (f"Re-review of run {escape_controls(verdict.parent_run_id)} (scope: {verdict.rereview_scope}): "
            f"{verdict.carried_findings} earlier finding(s) given to the reviewers.")
