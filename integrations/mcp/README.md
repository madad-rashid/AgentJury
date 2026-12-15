# AgentJury MCP server

Lets any agent host that speaks the Model Context Protocol (Claude Desktop,
Claude Code, Cursor and others) prepare AgentJury reviews and read verdicts.
The server runs on your machine over stdio and uses the ordinary `agentjury`
commands underneath, so previews, the secret scan, refusals and the budget
guard are the same as on the command line.

## Install

```bash
uv tool install "agentjury[all,mcp]>=0.5.5,<0.6"
# or
pipx install "agentjury[all,mcp]>=0.5.5,<0.6"
```

The server is in 0.5.5 and later. Put provider keys in a `.env` file at
the root of the project, as for the command line.

## Connect a host

Most hosts take a JSON entry like this:

```json
{
  "mcpServers": {
    "agentjury": {
      "command": "agentjury",
      "args": ["mcp", "--root", "/path/to/your/project"]
    }
  }
}
```

In Claude Code: `claude mcp add agentjury -- agentjury mcp`, run in the
project folder.

`--root` is the folder the tools may work in (default: the folder the server
starts in). Tools refuse any directory outside it.

## Tools

| Tool | What it does | Sends anything? |
| --- | --- | --- |
| `list_changed_files` | Changed files a review could cover | No |
| `prepare_change_review` | Builds the preview: reviewers, hosts, files, secret scan | No |
| `send_change_review` | Sends a prepared review and returns the verdict | Only with `--allow-send` |
| `change_review_status` | A sent review and whether the code changed since | No |
| `review_output` | Jury review of a task and an output that is not a code change | Only with `--allow-send` |
| `review_spend` | Reported cost from saved verdicts | No |

## Sending is off by default

Without `--allow-send`, the two sending tools send nothing and return the
command for you to run yourself, for example
`agentjury change send <id> --confirm <code>`. The agent prepares, you send.

Start the server with `agentjury mcp --allow-send` (or set
`AGENTJURY_MCP_ALLOW_SEND=1`) to let the host send. Then the host's own tool
approval prompt is the only step between the agent and the reviewer providers,
so keep that prompt on for these tools. Set `AGENTJURY_BUDGET_USD` to stop
sends once the month's recorded cost reaches an amount; see the main README
for what that guard does and does not count.

## Limits

- The off switch stops this server from sending. It does not stop an agent
  that also has a shell from running the send command itself; the Claude Code
  plugin has a separate hook for that.
- Finding text in a verdict is written by reviewer models and is returned to
  the agent. The server labels it as data, which a model can still ignore.
- Tested with the `mcp` Python package 2.x over stdio, in-process and as a
  subprocess. It has not been tested inside each host application.
