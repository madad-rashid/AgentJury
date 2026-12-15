"""The HTML report is inert and plain; the setup check never prints key values or contacts a provider."""

import pytest

from agentjury import Panel, ReviewRequest, cli
from agentjury.judges import FakeJudge
from agentjury.protocol import Finding
from agentjury.report import render


def verdict(**kwargs):
    return Panel([FakeJudge("accuracy", provider="a"), FakeJudge("critic", provider="b", **kwargs)]).review(
        ReviewRequest(task="t", output="o"))


def test_report_escapes_reviewer_text_and_has_no_active_content():
    result = verdict(vote="revise")
    result.reviews[1].findings = [Finding(text='<script>alert(1)</script> <img src="http://x">', severity="major",
                                          adjudication="wrong")]
    page = render(result, title="<b>Brief</b>")
    assert "<script" not in page and "<img" not in page and "<b>" not in page and "href" not in page
    assert "&lt;script&gt;" in page and "default-src 'none'" in page
    assert "Needs changes" in page and "A person graded this wrong" in page


def test_report_never_presents_a_missing_jury_as_approval():
    page = render(verdict(fail_times=5))
    assert "No result" in page and "This is not an approval" in page and "returned no usable review" in page


def test_report_command_writes_a_page_and_protects_existing_files(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    saved = cli.save(verdict(), tmp_path / "v")
    assert cli.main(["report", str(saved)]) == 0
    assert len(list((tmp_path / ".agentjury" / "reports").glob("*.html"))) == 1
    target = tmp_path / "out.html"
    target.write_text("mine", encoding="utf-8")
    with pytest.raises(SystemExit, match="already exists"):
        cli.main(["report", str(saved), "--out", str(target)])
    assert target.read_text(encoding="utf-8") == "mine"
    assert cli.main(["report", str(saved), "--out", str(target), "--force"]) == 0


@pytest.fixture
def clean(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    for name in ("OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "AGENTJURY_PANEL",
                 "AGENTJURY_BUDGET_USD", "AGENTJURY_VERDICT_DIR"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_doctor_names_keys_but_never_prints_them(clean, capsys):
    clean.setenv("OPENROUTER_API_KEY", "sk-secret-value")
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "OPENROUTER_API_KEY" in out and "secret" not in out and "Nothing was sent" in out
    assert "default for an OpenRouter key" in out


def test_doctor_fails_for_an_unusable_panel(clean, capsys):
    assert cli.main(["doctor", "--panel", "accuracy:nobody"]) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and "Unknown provider" in out and "No provider key is set" in out
