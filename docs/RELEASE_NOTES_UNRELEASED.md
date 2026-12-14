# AgentJury release notes: unreleased changes

Changes on `main` that are not in a release yet. Add new entries below this
paragraph as changes land; when a version is prepared, move them into
`docs/RELEASE_NOTES_v<version>.md`.

Released versions: [v0.5.3](RELEASE_NOTES_v0.5.3.md), [v0.5.2](RELEASE_NOTES_v0.5.2.md), [v0.5.1](RELEASE_NOTES_v0.5.1.md),
[v0.5.0](RELEASE_NOTES_v0.5.0.md), [v0.4.4](RELEASE_NOTES_v0.4.4.md),
[v0.4.3](RELEASE_NOTES_v0.4.3.md).

## Changes since 0.5.3

- Benchmark reports record a short reason with each failed judge job when the
  error is one AgentJury raises itself, for example
  `ValueError (evidence invalid)`, `ValueError (unreadable JSON)` or
  `RuntimeError (timeout)`. Reasons come from a fixed list; the exception text
  is never stored, so case text, model output and keys stay out of the report.
  Any other error is recorded as its type, HTTP status if known, and `(other)`,
  for example `RuntimeError HTTP 429 (other)`.
- One finding with an unmatched excerpt no longer discards a reviewer's whole
  review. The finding is dropped and the rest of the review counts, provided
  the dropped finding is not blocking, an approval or abstention would not lose
  a major concern, and at least one checked finding remains. Otherwise the
  review is unavailable as before. The reason line says how many findings were
  dropped, and saved reviews carry a new `dropped_findings` count (older
  verdicts load with 0). Prompts and prompt hashes are unchanged.
