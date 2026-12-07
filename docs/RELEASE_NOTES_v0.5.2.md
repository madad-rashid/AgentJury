# AgentJury v0.5.2

A patch release on the 0.5 public alpha. Schema and review policy stay at 0.7;
no verdict, rubric, aggregation or reviewer-configuration change.

## Fixed

- The CLI now reads the `.env` file of the working directory or a parent
  directory. An installed package previously searched from its own location in
  site-packages, so a project's `.env` was read only when running from a
  checkout. Keys for `agentjury change` can now live in the reviewed
  repository's ignored `.env` instead of the shell that starts an agent.
  Variables already set in the environment still take precedence.

## Changed

- The Claude Code plugin README recommends a repository `.env` for provider
  keys, which avoids Claude Code's warning about an `ANTHROPIC_API_KEY` in its
  own environment.

GitHub: https://github.com/madad-rashid/AgentJury
