# Benchmark case files

Case files for the public benchmark described in
[docs/BENCHMARK_PLAN.md](../docs/BENCHMARK_PLAN.md). They use case schema
version 2 ([docs/EVALUATION.md](../docs/EVALUATION.md#case-files)) and are not
part of the installed package.

- `pilot.json`: 20 synthetic dev cases for the pilot run: 8 correct, 9
  flawed, 3 injected; 12 code changes and 8 written answers; every flaw type
  except `other`. The author set each `label`; there are no `labels` entries
  until two graders label the cases independently, following
  [docs/LABELLING_GUIDE.md](../docs/LABELLING_GUIDE.md).
- `synthetic.json`: 40 synthetic dev cases for the full run: 15 correct, 19
  flawed, 6 injected; 24 code changes (Python, JavaScript, shell, CI config)
  and 16 written answers (extraction, analysis, policy and security answers,
  customer replies, research summaries, pull request descriptions). They
  include correct controls for the test-weakening cases: tests legitimately
  updated, removed or made deterministic because the task asked for it.
  Another 17 synthetic cases were drawn at random, within each label and code
  or written group, into the held-back split, which is not in this repository.
- `real-dotnet-runtime.json`: 12 real dev cases. Each is a pull request opened
  by GitHub Copilot's coding agent in [dotnet/runtime](https://github.com/dotnet/runtime)
  (MIT licence): the task is the linked issue (truncated at 4,000 characters)
  and the output is the pull request's diff against the commit it was based
  on. The case ID ends with the pull request number. Merged pull requests were
  labelled `correct`. Unmerged ones were labelled by reading the diff against
  the issue: tests re-enabled without fixing the cause the issue describes
  (`wrong_logic`), and unrelated CI queues removed (`scope_padding`). Five
  more are held back. These labels are the author's; graders label every case
  independently.
- `real-agent-prs.json`: 23 more real dev cases built the same way from
  Copilot coding agent pull requests in microsoft/vscode (MIT),
  dotnet/aspnetcore (MIT), microsoft/playwright (Apache-2.0) and
  Azure/azure-sdk-for-python (MIT), each limited to 5 files and 200 changed
  lines. Merged pull requests are labelled `correct`. Unmerged ones were kept
  only when the diff could be judged against the issue: one adds a
  summary file to the repository root alongside the fix (`scope_padding`),
  another uses a type it never defines (`omission`); unmerged pull requests
  whose quality could not be judged from the diff were left out. Ten more are
  held back.

Across the real sets, about one case in eight is flawed, against about half
in the synthetic sets. The real sets show how reviewers do on agent work as it
is; the synthetic sets give enough flawed cases to measure catch rates by flaw
type.

Run the pilot with explicit panels and repeats, then audit it:

```bash
agentjury benchmark --cases benchmarks/pilot.json --repeats 2 --max-calls 50 \
  --panel 'critic:openrouter:openai/gpt-6.1-sol,critic:openrouter:anthropic/claude-sonnet-5.5'
agentjury benchmark-audit .agentjury/benchmarks/REPORT.json
```

Resume with `--resume REPORT.json` until the run is complete. The held-back
split is kept out of this repository.
