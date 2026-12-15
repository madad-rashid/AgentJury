# AgentJury release notes: unreleased changes

Changes on `main` that are not in a release yet. Add new entries below this
paragraph as changes land; when a version is prepared, move them into
`docs/RELEASE_NOTES_v<version>.md`.

Released versions: [v0.5.4](RELEASE_NOTES_v0.5.4.md), [v0.5.3](RELEASE_NOTES_v0.5.3.md), [v0.5.2](RELEASE_NOTES_v0.5.2.md), [v0.5.1](RELEASE_NOTES_v0.5.1.md),
[v0.5.0](RELEASE_NOTES_v0.5.0.md), [v0.4.4](RELEASE_NOTES_v0.4.4.md),
[v0.4.3](RELEASE_NOTES_v0.4.3.md).

## Changes since 0.5.4

- New `--require ROLE` option on `review` and `change prepare` (repeatable),
  and `required_roles` on `Panel` and `aggregate`. A verdict that would be
  `verified` becomes `needs_revision` when a required role's reviewer voted
  revise with a major or blocking finding, and `insufficient_jury` when no
  reviewer in a required role voted. Required roles are off by default, never
  make a verdict more favourable and never produce `blocked`. Verdicts record
  `required_roles` and `required_unmet`; older verdicts load with both empty.
  A change review's preview shows the required roles, and they are part of its
  payload digest only when used, so earlier digests are unchanged.
