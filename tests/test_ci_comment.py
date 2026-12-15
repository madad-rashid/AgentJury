"""The pull-request comment shows the verdict and keeps reviewer text inert."""

from pathlib import Path

import pytest

from agentjury.ci_comment import MARKER, main, safe, verdict_markdown
from agentjury.judges.fake import FakeJudge
from agentjury.panel import Panel
from agentjury.protocol import Finding, ReviewRequest

ACTION = Path(__file__).parents[1] / "integrations" / "github-action"
REQUEST = ReviewRequest(task="Add two numbers.", output="return a - b")


def verdict(**kwargs):
    return Panel([FakeJudge("accuracy", provider="one", **kwargs),
                  FakeJudge("critic", provider="two", **kwargs)]).review(REQUEST)


def test_comment_starts_with_marker_and_states_the_result():
    text = verdict_markdown(verdict())
    assert text.startswith(MARKER + "\n### AgentJury: Verified")
    assert "2 approve, 0 revise" in text and "2 of 2 reviewers responded" in text
    assert "| accuracy/one | approve |" in text


def test_reviewer_text_cannot_add_markdown_html_links_or_mentions():
    result = verdict()
    result.reviews[0].findings = [Finding(
        text="See @octocat <img src=x> [click](https://evil.example) `code`\n# Heading | cell www.evil.example",
        severity="major")]
    text = verdict_markdown(result)
    line = next(l for l in text.splitlines() if l.startswith("- **major**"))
    zwsp = "\u200b"
    assert "@" + zwsp + "octocat" in line and "@octocat" not in line
    assert "\\<img" in line and " <img" not in line
    assert "\\]\\(" in line and "](" not in line
    assert "https:" + zwsp + "//" in line and "https://" not in line
    assert "www" + zwsp + ".evil" in line
    assert "\\#" in line and "\\|" in line and "\\`" in line
    assert text.count("\n### ") == 1


def test_errors_and_long_text_are_escaped_and_cut():
    result = verdict()
    result.errors = ["critic/x: ValueError: <script>alert(1)</script> " + "y" * 2000]
    text = verdict_markdown(result)
    assert "<script>" not in text and "Reviewers that returned no review" in text
    assert len(safe("y" * 2000)) <= 600


def test_insufficient_jury_is_never_presented_as_approval():
    result = verdict()
    result.status = "insufficient_jury"
    text = verdict_markdown(result)
    assert "No verdict" in text and "This is not an approval." in text


def test_unmet_required_reviewer_is_named():
    result = verdict()
    result.status = "needs_revision"
    result.required_unmet = ["security: unresolved major finding"]
    text = verdict_markdown(result)
    assert "Required reviewer not satisfied: security: unresolved major finding." in text


def test_many_findings_are_capped():
    result = verdict()
    result.reviews[0].findings = [Finding(text=f"Problem {n}", severity="minor") for n in range(30)]
    text = verdict_markdown(result)
    assert text.count("- **minor**") == 20 and "10 more finding(s)" in text


def test_main_reads_a_saved_verdict(tmp_path, capsys):
    path = tmp_path / "v.json"
    path.write_text(verdict().model_dump_json(), encoding="utf-8")
    assert main([str(path)]) == 0
    assert capsys.readouterr().out.startswith(MARKER)
    assert main([str(tmp_path / "missing.json")]) == 2
    assert main([]) == 2


def test_action_passes_pull_request_text_only_through_the_environment():
    lines = (ACTION / "action.yml").read_text(encoding="utf-8").splitlines()
    assert "  using: composite" in lines
    in_script = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("run:"):
            in_script = stripped == "run: |"
            assert "${{" not in stripped, "a run line interpolates an expression"
            continue
        if in_script:
            if stripped.startswith("- name:"):
                in_script = False
            else:
                assert "${{" not in line, "a script body interpolates an expression"
    text = "\n".join(lines)
    for name in ("task", "base", "paths", "panel", "require", "fail-on", "comment", "version"):
        assert f"\n  {name}:\n" in text
    assert "default: blocked" in text


@pytest.mark.parametrize("name", ["review.sh", "comment.sh"])
def test_action_scripts_have_no_workflow_expressions(name):
    assert "${{" not in (ACTION / name).read_text(encoding="utf-8")
