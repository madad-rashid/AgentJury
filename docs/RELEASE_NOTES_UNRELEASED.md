# AgentJury release notes: unreleased changes

Changes on `main` that are not in a release yet. Add new entries below this
paragraph as changes land; when a version is prepared, move them into
`docs/RELEASE_NOTES_v<version>.md`.

Released versions: [v0.5.5](RELEASE_NOTES_v0.5.5.md), [v0.5.4](RELEASE_NOTES_v0.5.4.md), [v0.5.3](RELEASE_NOTES_v0.5.3.md), [v0.5.2](RELEASE_NOTES_v0.5.2.md), [v0.5.1](RELEASE_NOTES_v0.5.1.md),
[v0.5.0](RELEASE_NOTES_v0.5.0.md), [v0.4.4](RELEASE_NOTES_v0.4.4.md),
[v0.4.3](RELEASE_NOTES_v0.4.3.md).

## Changes since 0.5.5

- `benchmarks/synthetic.json`: 40 synthetic schema-2 dev cases for the public
  benchmark, across code changes and written answers and every flaw type.
- `benchmarks/real-dotnet-runtime.json`: 12 real dev cases from pull requests
  that GitHub Copilot's coding agent opened in dotnet/runtime.
- `benchmarks/real-agent-prs.json`: 23 real dev cases from Copilot coding
  agent pull requests in vscode, aspnetcore, playwright and
  azure-sdk-for-python.
