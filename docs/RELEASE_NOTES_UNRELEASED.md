# AgentJury release notes: unreleased changes

Add new entries below this paragraph as changes land; when a version is
prepared, move them into `docs/RELEASE_NOTES_v<version>.md`.

Released versions: [v0.5.2](RELEASE_NOTES_v0.5.2.md), [v0.5.1](RELEASE_NOTES_v0.5.1.md),
[v0.5.0](RELEASE_NOTES_v0.5.0.md), [v0.4.4](RELEASE_NOTES_v0.4.4.md),
[v0.4.3](RELEASE_NOTES_v0.4.3.md).

## Changes since 0.5.2

- `benchmark-audit` names a reviewer that returned no review the same way as
  reviewers that did (`role/provider/model`), instead of the raw panel entry
  `role:provider:model`.
- README: the free-jury benchmark examples use OpenRouter free models that were
  available on 2026-12-07. `cohere/north-mini-code:free` and
  `nex-agi/nex-n2.5-mini:free` are no longer offered.
- Evidence checks no longer discard correct blocking reviews on the cases that
  matter most. A `reviewer_rule` basis may quote the whole manipulation rule as
  the system prompt shows it (through `: report it and vote "revise".`), and
  may quote the reviewer's own role description. Previously only the shorter
  constant was accepted, so reviewers that quoted the full sentence, or cited
  their role (for example "injection (shell, SQL, path traversal, templates)"),
  became unavailable. Found in a 2026-12-07 code-pack run where 5 of 5 failed
  paid security reviews were correct blocking votes rejected this way. Prompts
  and prompt hashes are unchanged.
