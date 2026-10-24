---
name: ai-engineer
description: Conventions for the Vouch AI audit rules, LangGraph workflow, LLM use, synthetic data and evaluation. Use when adding or tuning a rule, editing the graph, changing planner or reporter prompts, or measuring precision and recall.
---

# AI engineering conventions

## Principle

Rules find, agents reason. A finding is created only by deterministic code that returns
evidence. LLMs plan the audit and write the summary. Every LLM call has a fallback so tests
and demos work with no API key.

## Adding a rule

1. Write a function in `backend/app/rules/financial.py` that takes the frames and returns
   findings built with `_finding(...)` and `_evidence(...)`. Evidence must be JSON-safe.
2. Register it in `RULES` with an id, description, and severity.
3. Add a template in `app/agents/explain.py` using the evidence keys.
4. Make `data_gen/generate.py` inject it and write labels, then check `evaluate.py`.
5. Update the rule table in `ARCHITECTURE.md` and the landing page copy if the count changes.

The planner, detector, explanations and report pick up registered rules automatically.
`requires_review` is true for high severity. Statistical rules should use confidence below
1.0 and route uncertain findings to review.

## LangGraph rules

Graph: `planner -> detector -> request_review -> review_gate -> reporter`, with
`detector -> reporter` when nothing needs review. One thread per run, `thread_id = run_id`.

- **No side effects before `interrupt()` in a node.** A resumed node re-runs from its first
  line. Status changes and the "Paused" log live in `request_review`; `review_gate` holds only
  `interrupt()` and the post-resume log.
- **Findings stay in the `findings` table, not `AuditState`.** Keeps checkpoints small.
- All DB access goes through the `Store` protocol so the graph runs against `FakeStore` in tests.
- `build_graph(store, checkpointer, llm)` accepts any implementation.

## LLM use

- Load models through `agents/llm.py` (`init_chat_model` string from `LLM_MODEL`). It returns
  `None` when unset or broken. Handle `None`.
- Planner: structured output (`Plan`), filter returned ids to `RULES`, fall back to every rule.
- Reporter: give the model only counts and top findings, tell it to use only those facts, fall
  back to `_template_report`.
- Never pass raw ledger rows to a model, and never let model output become a finding.

## Data and evaluation

`generate.py` is seeded and injects each anomaly into a different clean payment so labels
never overlap. `labels.csv` is the private answer key and is never uploaded. Clean
injections score 1.00 / 1.00, which is a correctness check, not an evaluation result.
`DATASET.md` describes the harder dataset (near-misses, hard negatives) that the roadmap
needs. Report precision and recall per rule, and do not present clean-data scores as accuracy.

## Verify

```
cd backend
uv run pytest
uv run python ../data_gen/evaluate.py
```

If findings count differs from labels count in `test_workflow.py`, a rule or the generator is
wrong. Fix that, do not loosen the test.
