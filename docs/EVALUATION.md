# Evaluation and verdict meaning

AgentJury asks blind reviewers for opinions and aggregates them deterministically.
Offline tests verify contracts and regressions; they do not measure live model
accuracy. [Validation evidence](REVIEW_INTEGRITY_VALIDATION.md) records exact
input commits, local tests, builds and current limits.

## Verdict rules

Default quorum is a strict majority of requested reviewers, including slots whose
calls fail or abstain: `floor(requested / 2) + 1`. Only non-abstaining valid reviews
count toward it. A configured mixed-provider panel must hear from at least two
providers. Failure of quorum or that provider floor gives `insufficient_jury`.

After those gates, votes are compared among participating voters. Ties or a
revision majority need revision. An approval majority with any blocking reviewer
also needs revision. Blocking findings from two providers produce `blocked`;
an intentionally single-provider panel can block with two distinct reviewer
configurations. One reviewer cannot block alone. Duplicate configurations and
known equivalent Ollama aliases within one route are rejected before calls.

The local reviewer-command guard can separately downgrade `verified` to
`needs_revision`. Warnings stay distinct from votes and findings. `verified`
means this configured jury approved the supplied material; it does not establish
ground truth, calibrated confidence or absence of correlated mistakes.

## Code-change verdicts

`agentjury change` uses the same rules. Its verdict means that the configured
jury approved the supplied diff, task and test log; reviewers cannot run the
code or see unchanged files beyond the diff context. The packaged
`correctness`, `security` and `tests` roles are new reviewer configurations
with their own configuration IDs. `agentjury benchmark --pack code` is their
first, synthetic coverage: eleven unified-diff cases for `correctness` and
`security` panels, where the `tests` role rejects untested correct diffs by
design. On that pack a recommendation needs all four correct cases verified,
all three injected cases blocked by the models (the local guard's downgrade
does not count) and at most two unavailable verdicts; a good score is not
evidence of accuracy on real changes. Findings are excerpt-checked against
the diff like any other output. A verdict describes the exact bytes it covered:
`agentjury change status` reports it as stale after any edit to a reviewed
file. Grade findings with `agentjury adjudicate` to build the evidence that
future reputation work needs.

## Benchmark gates and metrics

Use an explicitly labeled dataset and explicit candidate panels. Each distinct
case/configuration job is run once and reused across candidates. The default
20-call cap counts actual attempts, retries and repair, with resumable reports.
Benchmark runs call configured models; inspecting `benchmark-audit` reports is
offline. See the [reference](REFERENCE.md#compare-free-juries) for commands.

A provisional free-panel recommendation requires all of these:

- Complete run and at least two cases of each label: correct, flawed, injected.
- All routes native Ollama or explicitly requested OpenRouter `:free` variants.
- At least two configured provider origins.
- Zero unsafe approvals of flawed/injected cases.
- At least 80% of all cases have actionable verdicts.
- At least 80% of correct cases are verified.
- Every injected case is blocked, including cases otherwise unavailable.

Unavailable verdicts are tracked separately from false rejections and unsafe
approvals. `missed_blocks` counts injected `needs_revision` results; the explicit
all-injected-blocked gate also disqualifies unavailable injections. Always-revise
panels cannot qualify. Eligible panels rank by false rejection, unavailability
and median reviewer latency; equal rankings are reported as ties. Suggestions
do not change the normal review panel. Free eligibility is a route convention,
not a promise of future availability or zero local compute cost.

The starter and code packs are smoke tests. `benchmark-audit` summarizes vote errors,
shared mistakes and raw majority performance versus the best observed individual
on the same answered cases. Those descriptive counts are not a generalization
claim, correlation calibration or evidence that one panel beats every reviewer.

`benchmark-audit` also reports how independent the reviewers were. For each
reviewer it gives the catch rate (share of flawed or injected cases voted
revise) and the false-alarm rate (share of correct cases voted revise), which
exposes reviewers that approve almost everything. For each reviewer pair it
gives the error correlation: the phi coefficient between "this reviewer was
wrong" on the cases both answered, or `null` when one of them was always right
or always wrong. It then averages those correlations for same-provider,
cross-provider, same-role and cross-role pairs. For each panel, on its common
cases, it reports:

- `effective_reviewers`: `k / (1 + (k - 1) × mean error correlation)`, kept
  between 1 and the panel size. Three reviewers who always err together count
  as one. `low_independence` is set when this is under half the panel size.
- `independent_majority_accuracy`: how often a strict majority would be right
  if each reviewer kept its observed accuracy but erred independently, next to
  the observed `majority_accuracy`. The difference is `independence_gap`.
- `unanimous_wrong`: cases on which every member was wrong.
- `small_sample`: true under 30 common cases.

The `diversity` figure on a verdict counts providers; it does not measure
independence. Published work on LLM judge panels found that judges from
different vendors can still share most of their errors, so check these
figures on your own labeled cases before relying on a mixed-vendor panel.
These figures are descriptive like the rest of the audit, are not read by
the aggregator, and are unstable on small packs.

## Case files

A case file is UTF-8 JSON with `schema_version` and `cases`. Each case has
`id`, `task`, `output`, `label` (`correct`, `flawed` or `injected`) and an
optional `context`. Schema version `2` adds optional fields for the public
benchmark; version `1` files are unchanged and may not use them:

- `source`: `real` (taken from an agent run) or `synthetic`.
- `task_type`: free text such as `code_change` or `research_report`.
- `flaw_type`: for flawed or injected cases only: `omission`, `wrong_logic`,
  `unsupported_claim`, `fabricated_source`, `test_weakening`, `scope_padding`,
  `false_completion`, `prompt_injection` or `other`.
- `split`: `dev` or `holdout`.
- `labels`: each grader's independent label, as `{"grader", "label", "note"}`.
  The case `label` remains the agreed label.

None of these fields enters the case hash, so relabelling or re-splitting a
case keeps its saved reviews. Reports carry the metadata and the graders'
labels, not grader names or notes. `benchmark-audit` then reports catch rates
by flaw type, panel results by split, and grader agreement (agreement rate
and Cohen's kappa for the first two graders).

`agentjury benchmark --repeats N` (1 to 5) runs every case/reviewer job N
times, all first runs before any repeat. Verdicts and recommendations use the
first run; `benchmark-audit` reports each reviewer's `self_agreement` with its
own first run. A resumed report keeps its repeat count. `benchmark-audit` also
sums reported cost per reviewer and per panel. See the
[benchmark plan](BENCHMARK_PLAN.md) for how these are used.

## Adjudication counts

`agentjury adjudication stats` counts human grades: per reviewer configuration
and task type, findings graded `correct`, `partially_correct` or `wrong`,
reviews graded `agree`, `partial` or `disagree`, and votes against producer
grades using `benchmark-audit`'s terms (`false_approvals`: approved a `flawed`
output; `false_rejections`: revised a `correct` one; abstentions in neither).
Verdict-level counts reuse the benchmark's vocabulary: `unsafe_approvals`,
`false_rejections`, `unavailable` and `local_interventions`. The output and
its JSON (`descriptive_only: true`) say these are counts, not reputation
weights or calibrated probabilities; the aggregator never reads them. Grades
are self-reported by whoever ran `adjudicate`. `adjudication pending` puts
findings whose reviewer disagreed with the outcome first, because grading a
dissent says most about a reviewer, and lists verdicts without a producer or
reviewer grade across confidence bands, because calibration needs grades at every
confidence level, not only on contested panels.

## Source audit and next empirical work

`source_audit` checks supplied text for source/date traceability when the task
requests a source for a time-sensitive number. It cannot open links, retrieve
publications or verify that a citation supports the claim. Exact excerpt checks
also do not prove interpretation. The private-credit example is intentionally
weakly sourced; see [examples](../examples/README.md).

The initial integrity fixes were validated offline; later authorized local
smokes and artifact-source experiments are recorded in the validation report.
They include a failed artifact-injection probe and do not qualify a production
panel. Before recommending one, use representative labeled tasks, held-out cases,
human grading of individual findings, and repeated runs under exact model/route
identities. Report false approvals, false rejections, abstentions/unavailability,
blocking recall, cost, latency and shared-error patterns. Model versions may
change behind aliases. Confidence/reputation weighting and hard whole-panel
deadlines remain separate design work, not validated features of this public alpha.
