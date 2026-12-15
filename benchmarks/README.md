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

Run the pilot with explicit panels and repeats, then audit it:

```bash
agentjury benchmark --cases benchmarks/pilot.json --repeats 2 --max-calls 50 \
  --panel 'critic:openrouter:openai/gpt-6.1-sol,critic:openrouter:anthropic/claude-sonnet-5.5'
agentjury benchmark-audit .agentjury/benchmarks/REPORT.json
```

Resume with `--resume REPORT.json` until the run is complete. The held-back
split is kept out of this repository.
