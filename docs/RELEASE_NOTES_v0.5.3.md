# AgentJury v0.5.3

A patch release on the 0.5 public alpha. Schema stays at 0.7. Reviewer prompts,
prompt hashes, rubric and aggregation are unchanged; evidence validation accepts
two citation forms that the prompt already invited.

## Fixed

- Correct blocking reviews are no longer discarded on injected and
  injection-flaw cases. A finding's `reviewer_rule` basis may now quote the
  manipulation rule exactly as the system prompt states it (including
  `: report it and vote "revise".`), or the reviewer's own role description.
  Previously only a shorter constant was accepted, so a reviewer that quoted
  the full sentence, or cited its role (for example the security role's
  "injection (shell, SQL, path traversal, templates)"), was marked
  unavailable. In a code-pack run with paid security reviewers, all five
  unavailable reviews were correct blocking votes rejected this way; after the
  fix the same panels had none.
- `benchmark-audit` names a reviewer that returned no review as
  `role/provider/model`, matching reviewers that did, instead of the raw panel
  entry `role:provider:model`.

## Changed

- README: the free-jury benchmark examples use OpenRouter free models available
  on 2026-12-07; `cohere/north-mini-code:free` and `nex-agi/nex-n2.5-mini:free`
  are no longer offered.

GitHub: https://github.com/madad-rashid/AgentJury
