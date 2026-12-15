# AgentJury GitHub Action

Reviews a pull request's changes with independent AI reviewers from different
vendors, posts the verdict as one comment, and can fail the check.

It runs the same `agentjury change prepare` and `agentjury change send`
commands as the CLI. Aggregation, quorum, the secret scan and the default file
exclusions are unchanged.

## Use it

Add an `OPENROUTER_API_KEY` repository secret, then create
`.github/workflows/agentjury.yml`:

```yaml
name: AgentJury
on:
  pull_request:

permissions:
  contents: read
  pull-requests: write

jobs:
  review:
    runs-on: ubuntu-latest
    # Fork pull requests do not receive secrets, so skip them.
    if: github.event.pull_request.head.repo.full_name == github.repository
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - uses: madad-rashid/AgentJury/integrations/github-action@main
        env:
          OPENROUTER_API_KEY: ${{ secrets.OPENROUTER_API_KEY }}
```

With only an OpenRouter key the panel is `openai/gpt-6.1-sol` for correctness
and `anthropic/claude-sonnet-5.5` for security. To use native keys, pass
`OPENAI_API_KEY` and `ANTHROPIC_API_KEY` instead. Pin `@main` to a commit SHA
for a fixed version.

## Inputs

| Input | Default | Meaning |
| --- | --- | --- |
| `task` | pull request title and description | What the change is meant to do. |
| `base` | the pull request's base commit | Commit to compare with. |
| `paths` | every changed file | Files or directories to review, one per line. |
| `panel` | `AGENTJURY_CHANGE_PANEL`, else the built-in default | `role:provider[:model]` entries. |
| `require` | none | Roles that must be satisfied for a verified result, one per line. |
| `fail-on` | `blocked` | `never`, `blocked`, `needs_revision`, or `no_verdict`. |
| `comment` | `true` | Post or update one comment with the verdict. |
| `version` | `agentjury[all]>=0.5.5,<0.6` | pip requirement to install. |
| `github-token` | the workflow token | Used only to post the comment. |

Outputs: `status` (`verified`, `needs_revision`, `blocked`,
`insufficient_jury` or `not_run`) and `verdict-file`.

`fail-on` values: `blocked` fails only when two providers raise blocking
findings; `needs_revision` also fails on a revise majority or tie; `no_verdict`
fails on anything except `verified`, including a review that did not run.

## What is sent, and where

The diff of the reviewed files, the task text and the reviewer prompts go to
the providers in the panel. With the OpenRouter default that is OpenRouter.
Nothing else in the repository is sent. If the local secret scan finds a
possible secret in the diff, nothing is sent and the comment says the review
did not run.

## Limits

- **Do not use `pull_request_target`** with this action. That event gives
  secrets to workflows running against untrusted fork code.
- The action treats the pull request title, description and diff as untrusted.
  They reach the script only through environment variables, and reviewer text
  is escaped before it is posted, so it cannot add links, HTML or mentions.
- Reviewers can be wrong, and injection defenses are experimental (see
  [SECURITY.md](../../docs/SECURITY.md)). Treat the verdict as a second
  opinion, not as proof. A pull request author can write text aimed at the
  reviewers; do not make `verified` the only gate on a protected branch.
- Each run costs a few cents of model usage per pull request update.
