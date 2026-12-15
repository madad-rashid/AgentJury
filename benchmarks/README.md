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

Run the pilot with explicit panels and repeats, then audit it:

```bash
agentjury benchmark --cases benchmarks/pilot.json --repeats 2 --max-calls 50 \
  --panel 'critic:openrouter:openai/gpt-6.1-sol,critic:openrouter:anthropic/claude-sonnet-5.5'
agentjury benchmark-audit .agentjury/benchmarks/REPORT.json
```

Resume with `--resume REPORT.json` until the run is complete. The held-back
split is kept out of this repository.
