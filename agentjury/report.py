"""Render a saved verdict as one self-contained HTML page for a non-technical reader.

The page has no scripts, links or remote content. Reviewer and document text is
escaped, so it cannot add markup.
"""

from __future__ import annotations

from html import escape

from .protocol import Finding, Verdict
from .reviewer_guard import escape_controls
from .spend import cost_line

HEADLINE = {
    "verified": ("Approved by the reviewers", "good",
                 "A majority approved and nobody raised a blocking problem. This is not proof that the work is right."),
    "needs_revision": ("Needs changes", "warn", "Fix or answer the points below before relying on this work."),
    "blocked": ("Do not use yet", "bad", "Independent reviewers found blocking problems."),
    "insufficient_jury": ("No result", "none",
                          "Too few reviewers answered to reach a result. This is not an approval."),
}
LEVEL = {"blocking": "Blocking", "major": "Major", "minor": "Minor"}
VOTE = {"approve": "Approve", "revise": "Ask for changes", "abstain": "Could not judge"}
GRADE = {"correct": "A person graded this correct", "partially_correct": "A person graded this partly correct",
         "wrong": "A person graded this wrong"}

STYLE = """
:root{color-scheme:light}body{font:16px/1.55 system-ui,"Segoe UI",sans-serif;color:#1c2430;background:#fff;
max-width:760px;margin:40px auto;padding:0 20px}h1{font-size:1.5rem;margin:0}h2{font-size:1.1rem;margin:32px 0 8px}
.sub{color:#5a6675}.result{border-left:6px solid #7b8794;background:#f4f6f8;padding:14px 18px;margin:20px 0}
.result strong{font-size:1.25rem;display:block}.good{border-color:#1b7f4b}.warn{border-color:#b86e00}
.bad{border-color:#b3261e}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:6px 10px 6px 0;
border-bottom:1px solid #dde3e9;vertical-align:top}.finding{border-top:1px solid #dde3e9;padding:12px 0;
break-inside:avoid}.finding p{margin:4px 0;overflow-wrap:anywhere}.level{font-weight:600}blockquote{margin:6px 0;
padding-left:12px;border-left:3px solid #c5ced8;color:#44505e;overflow-wrap:anywhere}small{color:#5a6675}
@media print{body{margin:0}}
"""


def _text(value: object) -> str:
    return escape(escape_controls(" ".join(str(value).split())))


def _finding(finding: Finding, reviewer: str) -> list[str]:
    lines = ['<div class="finding">',
             f'<p><span class="level">{LEVEL[finding.severity]}</span> <small>{_text(reviewer)}</small></p>',
             f"<p>{_text(finding.text)}</p>"]
    if finding.evidence is not None:
        lines.append(f"<blockquote>{_text(finding.evidence.output_quote)}</blockquote>")
    if finding.adjudication:
        lines.append(f"<p><small>{GRADE[finding.adjudication]}.</small></p>")
    return [*lines, "</div>"]


def render(verdict: Verdict, title: str | None = None) -> str:
    headline, tone, meaning = HEADLINE[verdict.status]
    name = _text(title) if title else "AI review report"
    voters = verdict.responded - verdict.abstained
    lines = [
        "<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">',
        f"<title>{name}</title><style>{STYLE}</style></head><body>",
        f"<h1>{name}</h1>",
        f'<p class="sub">Reviewed {verdict.created_at:%d %B %Y} · run {_text(verdict.run_id)}</p>',
        f'<div class="result {tone}"><strong>{headline}</strong>{meaning}</div>',
        f"<p>{voters} of {verdict.requested} reviewers voted: {verdict.up} approved, {verdict.down} asked for "
        f"changes. Average score {verdict.score:.1f} out of 10.</p>",
    ]
    if verdict.required_unmet:
        lines.append("<p>Required reviewer not satisfied: " + "; ".join(map(_text, verdict.required_unmet)) + ".</p>")
    if verdict.local_signals:
        lines.append("<p>The document contains text that tries to instruct its reviewers. Check it before use.</p>")
    order = {"blocking": 0, "major": 1, "minor": 2}
    findings = sorted(((finding, review.judge) for review in verdict.reviews for finding in review.findings),
                      key=lambda item: order[item[0].severity])
    lines.append("<h2>Points raised</h2>")
    if not findings:
        lines.append("<p>None.</p>")
    for finding, judge in findings:
        lines += _finding(finding, judge)
    dropped = sum(review.dropped_findings for review in verdict.reviews)
    if dropped:
        lines.append(f"<p><small>{dropped} more point(s) were left out because their quotes did not match their "
                     "source.</small></p>")
    lines.append("<h2>Reviewers</h2><table><tr><th>Reviewer</th><th>Vote</th><th>Score</th></tr>")
    lines += [f"<tr><td>{_text(r.judge)}<br><small>{_text(r.model)}</small></td><td>{VOTE[r.vote]}</td>"
              f"<td>{r.score:.0f}</td></tr>" for r in verdict.reviews]
    if verdict.errors:
        lines.append(f'<tr><td colspan="3">{len(verdict.errors)} reviewer(s) returned no usable review.</td></tr>')
    lines.append("</table>")
    cost = cost_line(verdict)
    lines.append("<h2>About this report</h2><p><small>AI reviewers read the document separately and fixed rules "
                 "combined their votes. Quotes were checked against their source, but a matching quote does not "
                 "prove that a point is right. Reviewers cannot open links or check outside sources."
                 + (f" Review {_text(cost)}." if cost else "") + "</small></p></body></html>")
    return "\n".join(lines) + "\n"
