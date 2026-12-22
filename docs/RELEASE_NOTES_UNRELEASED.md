# AgentJury release notes: unreleased changes

Changes on `main` that are not in a release yet. Add new entries below this
paragraph as changes land; when a version is prepared, move them into
`docs/RELEASE_NOTES_v<version>.md`.

Released versions: [v0.5.5](RELEASE_NOTES_v0.5.5.md), [v0.5.4](RELEASE_NOTES_v0.5.4.md), [v0.5.3](RELEASE_NOTES_v0.5.3.md), [v0.5.2](RELEASE_NOTES_v0.5.2.md), [v0.5.1](RELEASE_NOTES_v0.5.1.md),
[v0.5.0](RELEASE_NOTES_v0.5.0.md), [v0.4.4](RELEASE_NOTES_v0.4.4.md),
[v0.4.3](RELEASE_NOTES_v0.4.3.md).

## Changes since 0.5.5

- Evidence checks accept multi-line diff excerpts even when a hunk header gives
  too few lines, which agents often get wrong. Headers in 23 made-up benchmark
  cases had wrong counts and are corrected; their case hashes change, so results
  from before this change cannot be resumed.
- `agentjury check` no longer skips the rest of a line after a division by zero.
- Benchmark reports now say which evidence check failed, for example
  `ValueError (evidence invalid: major output excerpt not found in its source)`.
  Only fixed check names are recorded, never case or excerpt text.
- Evidence checks now accept an excerpt that spans several lines of a unified
  diff without the leading `+`, `-` or space on each line. The wording must
  still match exactly. The reviewer prompt and the built-in code roles say so,
  which changes their prompt hashes, so reviewer track records start again.
- New `agentjury retry RUN TASK OUTPUT`: asks only the reviewers that could not
  be reached in an earlier run, then counts the votes again under the same
  rules. Reviewers whose reply was rejected are never asked again. The panel and
  the reviewed text must match the first run, or nothing is sent. Verdicts now
  record `failed_reviewers`, `request_digest` and `retries`; older verdicts load
  without them and cannot be retried.
- New `agentjury check OUTPUT`: recalculates written-out equations, percentage
  changes and table totals without any model. `review` prints mismatches under
  the verdict; they never change it.
- `review`, `rereview`, `retry` and `check` read `.docx` and `.pdf` files as
  text and print what was left out. PDFs need `pypdf`, in the new `documents`
  extra and in `all`. Files that cannot be read now give a short error.
- New `agentjury report RUN`: a self-contained HTML page for non-technical
  readers.
- New `agentjury doctor`: checks keys (by name only), panel and folders without
  sending anything.
- `benchmarks/synthetic.json`: 40 synthetic schema-2 dev cases for the public
  benchmark, across code changes and written answers and every flaw type.
- `benchmarks/real-dotnet-runtime.json`: 12 real dev cases from pull requests
  that GitHub Copilot's coding agent opened in dotnet/runtime.
- `benchmarks/real-agent-prs.json`: 23 real dev cases from Copilot coding
  agent pull requests in vscode, aspnetcore, playwright and
  azure-sdk-for-python.
