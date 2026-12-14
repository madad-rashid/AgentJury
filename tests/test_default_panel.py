"""Without --panel, the default depends only on which keys are set."""

import pytest

from agentjury import cli
from agentjury.panel_config import OPENROUTER_MODELS, default_panel

NATIVE = "accuracy:openai,critic:anthropic"
KEYS = ("AGENTJURY_PANEL", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in KEYS:
        monkeypatch.delenv(name, raising=False)


def choose():
    return default_panel("AGENTJURY_PANEL", NATIVE, ("accuracy", "critic"))


def test_configured_panel_wins_over_any_key(monkeypatch):
    monkeypatch.setenv("AGENTJURY_PANEL", "critic:ollama:qwen3:8b")
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    assert choose() == ("critic:ollama:qwen3:8b", "env")


def test_both_native_keys_keep_the_native_default_even_with_openrouter(monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.setenv(name, "k")
    assert choose() == (NATIVE, "native")


@pytest.mark.parametrize("extra", [None, "OPENAI_API_KEY", "ANTHROPIC_API_KEY"])
def test_openrouter_key_without_both_native_keys_gives_two_vendors(monkeypatch, extra):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    if extra:
        monkeypatch.setenv(extra, "k")
    spec, source = choose()
    assert source == "openrouter"
    assert spec == f"accuracy:openrouter:{OPENROUTER_MODELS[0]},critic:openrouter:{OPENROUTER_MODELS[1]}"
    vendors = {model.split("/")[0] for model in OPENROUTER_MODELS}
    assert len(vendors) == 2


def test_no_keys_falls_back_to_native_default(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "   ")
    assert choose() == (NATIVE, "native")


def test_review_says_where_material_goes_when_openrouter_is_chosen(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    seen = {}

    class Stop(Exception):
        pass

    def fake_build(spec, quorum=None):
        seen["spec"] = spec
        raise Stop

    monkeypatch.setattr(cli, "build_panel", fake_build)
    task, output = tmp_path / "t.md", tmp_path / "o.md"
    task.write_text("Task."), output.write_text("Output.")
    monkeypatch.setattr("sys.argv", ["agentjury", "review", str(task), str(output)])
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    with pytest.raises(Stop):
        cli.main()
    assert seen["spec"].startswith("accuracy:openrouter:")
    assert "sent to OpenRouter" in capsys.readouterr().err


def test_explicit_panel_is_used_unchanged(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    seen = {}

    class Stop(Exception):
        pass

    def fake_build(spec, quorum=None):
        seen["spec"] = spec
        raise Stop

    monkeypatch.setattr(cli, "build_panel", fake_build)
    task, output = tmp_path / "t.md", tmp_path / "o.md"
    task.write_text("Task."), output.write_text("Output.")
    monkeypatch.setattr("sys.argv", ["agentjury", "review", str(task), str(output), "--panel", NATIVE])
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    with pytest.raises(Stop):
        cli.main()
    assert seen["spec"] == NATIVE
    assert capsys.readouterr().err == ""
