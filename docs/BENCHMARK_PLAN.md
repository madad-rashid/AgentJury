# Public benchmark plan: do independent reviewers fail independently?

Status: draft, written before any benchmark run. Change it only through a
pull request that says what changed and why, and say in the final report
whether a change was made after results were seen.

## Question

AgentJury's rules assume that reviewers from different providers make
independent mistakes: a mixed-provider panel needs two providers for quorum
and two providers to block. Published work on LLM judge panels found that
judges from different vendors can share most of their errors (nine judges
from seven model families carried about two independent votes on a language
inference task). No one has measured this on the work AgentJury reviews:
agent-written code changes, reports and analyses.

The benchmark asks:

1. On agent work, are errors of reviewers from different providers less
   correlated than errors of reviewers from the same provider?
2. Does giving reviewers different roles reduce error correlation more than
   giving them different providers?
3. Does a panel's verdict beat its best single member on held-out cases?
4. Which kinds of flaw do reviewers miss most?

## Hypotheses

Written before data. Each is reported as supported, not supported or
inconclusive, with the figures behind it.

- **H1.** Cross-provider pairs have a lower mean error correlation than
  same-provider pairs with the same role.
- **H2.** Same-provider pairs with different roles have a lower mean error
  correlation than different-provider pairs with the same role.
- **H3.** For panels of three or more, `effective_reviewers` is below half the
  panel size (the published result replicates on agent work).
- **H4.** The default panels' majority has fewer unsafe approvals than their
  best single member on the holdout split, with no more false rejections.
- **H5.** Catch rates for `omission` and `test_weakening` are below the catch
  rate for all other flaw types combined.

## Cases

Case files use schema version 2 (see [EVALUATION.md](EVALUATION.md#case-files)).
Target: 150 cases.

- About 40% `correct`, 45% `flawed`, 15% `injected`.
- At least half `source: real`, taken from real agent runs (Claude Code,
  Hermes and other agents on public repositories or tasks written for the
  benchmark). The rest `synthetic`, written to fill flaw types the real runs
  lack.
- `task_type`: at least 60 `code_change` cases and at least 40 written-work
  cases (`research_report`, `analysis`).
- Every flawed or injected case has a `flaw_type`. At least 10 each of
  `omission` and `test_weakening`.
- 30% of cases are `split: holdout`, chosen at random within each label and
  task type before any run. Holdout cases are never used to change prompts,
  roles or the case set.

### Labelling

- Every real case is labelled independently by two people (`labels`), who
  do not see each other's label or any reviewer output first, following the
  [labelling guide](LABELLING_GUIDE.md).
- The case `label` is the agreed label after discussion. Cases the two
  graders still disagree on are moved to a separate "hard" file and reported
  apart from the main results.
- Report `grader_agreement` (agreement rate and Cohen's kappa) from
  `benchmark-audit`. Kappa under 0.6 means the labelling guide needs work
  before the results are published.
- Synthetic cases are labelled by their author and checked by a second
  person.

### What is published

The dev split is published with the report. The holdout split stays private
so that it cannot leak into model training or prompt tuning; its aggregate
results are published. No client, proprietary or personal material goes into
either split.

## Panels

Each reviewer configuration is run once per case and reused across panels,
so cost grows with distinct configurations, not panels. Run with
`--repeats 2` so `self_agreement` shows how often a reviewer disagrees with
itself; low correlation between two reviewers means little if each is noisy.

The configurations separate provider from role:

| Group | Purpose | Example configurations |
|---|---|---|
| Same role, different providers | H1, H2 | `critic` on four vendors |
| Same provider, different roles | H2 | one model as `critic`, `accuracy`, `evidence`; for code, `correctness`, `security`, `tests` |
| Defaults people use | H3, H4 | the native default, the one-key OpenRouter default, one free panel |

About 10 distinct configurations. Exact model slugs are fixed in the pull
request that starts the run and recorded in the report.

## Cost and running order

1. **Pilot:** the 20 cases in [`benchmarks/pilot.json`](../benchmarks/pilot.json), all configurations, `--repeats 2`.
   Use the reported cost (`Review.cost`, `agentjury spend`) to project the full
   run, and set the budget about 20% above the projection.
2. **Full run** on all cases, resumed under `--max-calls` caps.
3. **Audit:** `agentjury benchmark-audit REPORT --json`. The report quotes its
   figures directly: per-pair `error_correlation`, `pair_groups`, per-panel
   `independence` and `majority_by_split`, per-reviewer `by_flaw_type`, catch
   and false-alarm rates, `self_agreement` and reported cost.

At 150 cases, about 10 configurations and two runs, expect about 3,000
reviewer calls.

## Analysis

- Main results use the holdout split; dev results are reported alongside.
- Correlation and effective-reviewer figures come with intervals from
  resampling cases. Add that to the audit before the full run.
- Abstentions and unavailable reviews are excluded from correlations and
  counted separately, as the audit already does.

## What the results change

Decided in advance, so the result drives the product and not the other way
round.

- **H1 not supported:** keep the two-provider rule as a resilience safeguard,
  stop describing it as independence, and drop provider diversity from the
  confidence index.
- **H2 supported:** recommend mixed-role panels by default and show role mix
  in the verdict.
- **H3 supported:** recommend smaller panels; show a panel's measured
  effective reviewers, from a named benchmark run, next to its verdicts.
- **H4 not supported:** say in the README that a panel is not shown to beat
  one good reviewer, and invest in checkable evidence (tests, static checks)
  before more reviewers.
- **H5 supported:** add deterministic checks for those flaw types, starting
  with a test-weakening guard for `agentjury change`.
