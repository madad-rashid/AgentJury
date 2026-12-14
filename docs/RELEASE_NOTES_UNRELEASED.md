# AgentJury release notes: unreleased changes

Changes on `main` that are not in a release yet. Add new entries below this
paragraph as changes land; when a version is prepared, move them into
`docs/RELEASE_NOTES_v<version>.md`.

Released versions: [v0.5.4](RELEASE_NOTES_v0.5.4.md), [v0.5.3](RELEASE_NOTES_v0.5.3.md), [v0.5.2](RELEASE_NOTES_v0.5.2.md), [v0.5.1](RELEASE_NOTES_v0.5.1.md),
[v0.5.0](RELEASE_NOTES_v0.5.0.md), [v0.4.4](RELEASE_NOTES_v0.4.4.md),
[v0.4.3](RELEASE_NOTES_v0.4.3.md).

## Changes since 0.5.4

- New GitHub Action in `integrations/github-action/`. It prepares and sends a
  change review for a pull request, posts or updates one comment with the
  verdict, writes the job summary, and fails the step according to `fail-on`
  (`never`, `blocked`, `needs_revision` or `no_verdict`; default `blocked`).
  Pull request text reaches the scripts only through the environment.
- `python -m agentjury.ci_comment VERDICT.json` renders a saved verdict as
  Markdown. Reviewer text is escaped so it cannot add links, HTML, headings or
  mentions.
