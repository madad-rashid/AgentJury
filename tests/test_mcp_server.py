"""The MCP server exposes the command line's review flow and does not send unless started to."""

import asyncio
import re
import sys

import pytest

pytest.importorskip("mcp")

from mcp import Client  # noqa: E402

from agentjury import mcp_server  # noqa: E402

TASK = "Make add() return the sum of its arguments."


@pytest.fixture
def repo(git_repo, monkeypatch):
    for key in ("AGENTJURY_CHANGE_PANEL", "AGENTJURY_PANEL", "AGENTJURY_BUDGET_USD", "AGENTJURY_VERDICT_DIR"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder-not-a-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-key")
    git_repo.write("app.py", "def add(a, b):\n    return a + b\n")
    git_repo.commit("init")
    git_repo.write("app.py", "def add(a, b):\n    return a - b\n")
    return git_repo


def call(root, tool, arguments, allow_send=False):
    async def run():
        async with Client(mcp_server.build_server(root, allow_send)) as client:
            result = await client.call_tool(tool, arguments)
            return "\n".join(block.text for block in result.content if hasattr(block, "text"))
    return asyncio.run(run())


def test_tools_are_listed_with_send_marked_as_reaching_outside(tmp_path):
    async def run():
        async with Client(mcp_server.build_server(tmp_path)) as client:
            return {tool.name: tool for tool in (await client.list_tools()).tools}
    tools = asyncio.run(run())
    assert set(tools) == {"list_changed_files", "prepare_change_review", "send_change_review",
                          "change_review_status", "review_output", "review_spend"}
    assert tools["send_change_review"].annotations.open_world_hint is True
    assert tools["review_output"].annotations.open_world_hint is True
    assert tools["list_changed_files"].annotations.read_only_hint is True


def test_prepare_previews_and_send_is_off_by_default(repo):
    listed = call(repo.path, "list_changed_files", {})
    assert "app.py" in listed

    preview = call(repo.path, "prepare_change_review", {"task": TASK, "panel": "correctness:openai,security:anthropic"})
    assert "Nothing has been sent" in preview and "app.py" in preview and "(exit code 0)" in preview
    review_id, confirm = re.search(r"agentjury change send (\w+) --confirm (\w+)", preview).groups()

    answer = call(repo.path, "send_change_review", {"review_id": review_id, "confirm": confirm})
    assert "nothing was sent" in answer and f"agentjury change send {review_id} --confirm {confirm}" in answer
    assert (repo.path / ".agentjury/changes/pending" / review_id / "bundle.json").is_file()
    assert not list((repo.path / ".agentjury").glob("verdicts/*.json"))

    answer = call(repo.path, "review_output", {"task": "Add 2 and 2.", "output": "4"})
    assert "nothing was sent" in answer


def test_allowed_send_runs_the_command_line_and_reports_its_refusal(repo):
    answer = call(repo.path, "send_change_review", {"review_id": "0123456789ab", "confirm": "x"}, allow_send=True)
    assert "No prepared review" in answer and "(exit code 6)" in answer


@pytest.mark.parametrize("tool,arguments", [
    ("list_changed_files", {"repo": ".."}),
    ("list_changed_files", {"base": "--output=x"}),
    ("prepare_change_review", {"task": TASK, "paths": ["--allow-secret"]}),
    ("prepare_change_review", {"task": "  "}),
    ("send_change_review", {"review_id": "--dir", "confirm": "x"}),
    ("change_review_status", {"run": "--json"}),
])
def test_arguments_cannot_leave_the_root_or_become_options(repo, tool, arguments):
    assert call(repo.path, tool, arguments, allow_send=True).startswith("Refused:")


def test_spend_reads_saved_verdicts(tmp_path):
    answer = call(tmp_path, "review_spend", {"days": 7})
    assert "Reported cost last 7 days: $0.0000" in answer


def test_child_output_cannot_reach_the_protocol_stream(tmp_path):
    code, text = mcp_server._run(tmp_path, ["--version"])
    assert code == 0 and text.startswith("agentjury ")


def test_mcp_command_explains_a_bad_root(tmp_path):
    from agentjury import cli
    with pytest.raises(SystemExit, match="existing folder"):
        cli.main(["mcp", "--root", str(tmp_path / "missing")])


def test_server_works_over_real_stdio(tmp_path):
    from mcp import StdioServerParameters
    parameters = StdioServerParameters(command=sys.executable,
                                       args=["-m", "agentjury.cli", "mcp", "--root", str(tmp_path)])

    async def run():
        async with Client(parameters) as client:
            tools = [tool.name for tool in (await client.list_tools()).tools]
            result = await client.call_tool("review_spend", {})
            return tools, result.content[0].text
    tools, text = asyncio.run(run())
    assert "prepare_change_review" in tools and "Reported cost since" in text
