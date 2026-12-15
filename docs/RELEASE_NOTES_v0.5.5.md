# AgentJury v0.5.5

A feature release on the 0.5 public alpha. Schema stays at 0.7; the new verdict
and review fields are optional, so older verdicts load unchanged. Reviewer
prompts, prompt hashes, rubric and default aggregation are unchanged.

Version 0.5.4 was prepared in the repository but not published to PyPI. This
release includes everything in the [0.5.4 notes](RELEASE_NOTES_v0.5.4.md).

Nothing in this release has been measured against live reviewer models for
accuracy. The GitHub Action and the MCP server were tested with local fake
endpoints and test clients, not on a GitHub runner or inside host applications.

## Added

- New GitHub Action in `integrations/github-action/`. It prepares and sends a
  change review for a pull request, posts or updates one comment with the
  verdict, writes the job summary, and fails the step according to `fail-on`
  (`never`, `blocked`, `needs_revision` or `no_verdict`; default `blocked`).
  Pull request text reaches the scripts only through the environment.
- `python -m agentjury.ci_comment VERDICT.json` renders a saved verdict as
  Markdown. Reviewer text is escaped so it cannot add links, HTML, headings or
  mentions.
- New `--require ROLE` option on `review` and `change prepare` (repeatable),
  and `required_roles` on `Panel` and `aggregate`. A verdict that would be
  `verified` becomes `needs_revision` when a required role's reviewer voted
  revise with a major or blocking finding, and `insufficient_jury` when no
  reviewer in a required role voted. Required roles are off by default, never
  make a verdict more favourable and never produce `blocked`. Verdicts record
  `required_roles` and `required_unmet`; older verdicts load with both empty.
  A change review's preview shows the required roles, and they are part of its
  payload digest only when used, so earlier digests are unchanged.
  The GitHub Action takes the same roles in its `require` input, and the pull
  request comment names any required reviewer that was not satisfied.
- Reported cost. A review records the cost its provider reported (`cost` on
  each review; OpenRouter reports it, native OpenAI, Anthropic and local
  routes do not, and nothing is estimated). The verdict display and the pull
  request comment show the total and how many reviewers reported one. Older
  verdicts load with no cost.
- New `agentjury spend` command: reported cost from saved verdicts for the
  current calendar month or `--days N`, by model and by day, with `--json`.
- New `--budget USD` option on `review` and `change send` (default
  `AGENTJURY_BUDGET_USD`). When the reported cost recorded this month in the
  verdict directory has reached the budget, nothing is sent and the exit code
  is 6. It counts only saved verdicts in that directory, ignores failed
  reviewers and providers that report no cost, and is checked before sending,
  so one review can go past it.
- `benchmark-audit` now reports reviewer independence, offline and without
  changing any verdict: each reviewer's catch rate and false-alarm rate; the
  error correlation of each reviewer pair, also averaged for same- and
  cross-provider and same- and cross-role pairs; and for each panel the
  effective number of independent reviewers, majority accuracy against what
  independent errors would give, the cases every member got wrong, and a
  small-sample flag under 30 common cases. See
  [EVALUATION.md](EVALUATION.md#benchmark-gates-and-metrics).
- New `agentjury mcp` command: a local MCP server on stdio, in the optional
  `agentjury[mcp]` extra. Tools: `list_changed_files`,
  `prepare_change_review`, `send_change_review`, `change_review_status`,
  `review_output` and `review_spend`. Each runs the ordinary command in a
  child process. Sending is off unless the server is started with
  `--allow-send` or `AGENTJURY_MCP_ALLOW_SEND=1`; otherwise the sending tools
  return the command for the person to run. Tools refuse directories outside
  `--root`. See `integrations/mcp/README.md`.
- New `agentjury rereview RUN TASK OUTPUT` command. It reviews a revised
  output with the earlier run's findings added to the context as untrusted
  claims, most severe first, at most 20. `--scope full` (default) reviews the
  whole output; `--scope findings` only asks whether the earlier findings
  still apply. Findings a person graded `wrong` are left out, and no model is
  asked to break a tie. The new verdict records `parent_run_id`,
  `rereview_scope` and `carried_findings`; older verdicts load without them.
  Reviewers in a re-review are not blind to the earlier findings.
- Benchmark case files may use `schema_version` `2`, which adds optional
  `source`, `task_type`, `flaw_type`, `split` and per-grader `labels`. These
  fields do not change the case hash. Version 1 files load as before.
- `agentjury benchmark --repeats N` runs every job N times (1 to 5) to measure
  how consistent each reviewer is; reports without repeats keep their shape.
- `benchmark-audit` adds catch rates by flaw type, panel results by split,
  each reviewer's agreement with its own first run, reported cost per
  reviewer and per panel, and grader agreement with Cohen's kappa.
- New [benchmark plan](BENCHMARK_PLAN.md): the questions, hypotheses, case
  mix, labelling rules and decisions for the public benchmark, written before
  any run.
- [Labelling guide](LABELLING_GUIDE.md) for benchmark graders, and
  `benchmarks/pilot.json`: 20 synthetic schema-2 cases for the pilot run.
