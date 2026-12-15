"""Render a saved verdict as a Markdown pull-request comment.

    python -m agentjury.ci_comment verdict.json > comment.md

Reviewer names, reasons, findings and errors are model or endpoint text
written about untrusted code. They are escaped so they cannot add Markdown
structure, HTML, links or @mentions to the comment.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from .protocol import Verdict
from .reviewer_guard import escape_controls
from .spend import cost_line

MARKER = "<!-- agentjury-verdict -->"
HEADLINE = {
    "verified": "Verified",
    "needs_revision": "Needs revision",
    "blocked": "Blocked",
    "insufficient_jury": "No verdict (insufficient jury)",
}
VOTE = {"approve": "approve", "revise": "revise", "abstain": "abstain"}
MAX_TEXT = 600
MAX_FINDINGS = 20
_SPECIAL = re.compile(r"([\\`*_{}\[\]()<>#|~!])")


def safe(text: object, limit: int = MAX_TEXT) -> str:
    """One line of inert text: no Markdown, HTML, links or mentions."""
    value = escape_controls(" ".join(str(text).split()))
    if len(value) > limit:
        value = value[: limit - 1] + "…"
    value = value.replace("&", "&amp;")
    value = _SPECIAL.sub(r"\\\1", value)
    # Break mentions and autolinks with a zero-width space.
    zwsp = "\u200b"
    return value.replace("@", "@" + zwsp).replace("://", ":" + zwsp + "//").replace("www.", "www" + zwsp + ".")


def verdict_markdown(verdict: Verdict) -> str:
    lines = [
        MARKER,
        f"### AgentJury: {HEADLINE[verdict.status]}",
        "",
        f"{verdict.up} approve, {verdict.down} revise · score {verdict.score:.1f} · "
        f"consensus {verdict.consensus:.0%} · {verdict.responded} of {verdict.requested} reviewers responded",
        "",
    ]
    cost = cost_line(verdict)
    if cost:
        lines += [cost[0].upper() + cost[1:] + ".", ""]
    if verdict.status == "insufficient_jury":
        lines += [f"Fewer than {verdict.quorum} reviewers voted, so there is no verdict. "
                  "This is not an approval.", ""]
    if verdict.required_unmet:
        lines += ["Required reviewer not satisfied: "
                  + "; ".join(safe(item, 120) for item in verdict.required_unmet)
                  + ". The result cannot be verified.", ""]
    if verdict.reviews:
        lines += ["| Reviewer | Vote | Score | Findings |", "| --- | --- | --- | --- |"]
        for review in verdict.reviews:
            lines.append(f"| {safe(review.judge, 120)} | {VOTE[review.vote]} | {review.score:.0f} | "
                         f"{len(review.findings)} |")
        lines.append("")
    shown = 0
    hidden = 0
    for review in verdict.reviews:
        if not review.findings:
            continue
        lines.append(f"**{safe(review.judge, 120)}**")
        lines.append("")
        for finding in review.findings:
            if shown >= MAX_FINDINGS:
                hidden += 1
                continue
            shown += 1
            lines.append(f"- **{finding.severity}**: {safe(finding.text)}")
        if review.dropped_findings:
            lines.append(f"- {review.dropped_findings} finding(s) dropped because their excerpts failed validation.")
        lines.append("")
    if hidden:
        lines += [f"{hidden} more finding(s) are in the saved verdict.", ""]
    if verdict.errors:
        lines.append("**Reviewers that returned no review**")
        lines.append("")
        lines += [f"- {safe(error)}" for error in verdict.errors]
        lines.append("")
    lines.append("<sub>Independent AI reviewers checked this change. Findings cite checked excerpts, "
                 "but a checked excerpt does not prove a finding is right. "
                 "[AgentJury](https://github.com/madad-rashid/AgentJury)</sub>")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m agentjury.ci_comment VERDICT.json", file=sys.stderr)
        return 2
    try:
        verdict = Verdict.model_validate_json(Path(args[0]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("Could not read a verdict from that file.", file=sys.stderr)
        return 2
    sys.stdout.write(verdict_markdown(verdict))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
