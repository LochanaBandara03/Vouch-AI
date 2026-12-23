# Vouch AI: what is built, what is not, and what to do next

This file is a plain status note for the project. It separates what is working and tested from what is only designed, estimated or unverified. Percentages are my own estimates, not measurements.

Nothing in this file has been committed.

## 1. Summary

The core audit loop works: deterministic rules find findings, a LangGraph workflow runs them, a human reviews high-risk findings, and the run is saved. The machine-learning part now has a full pipeline in a Jupyter notebook, and the trained models are loaded by the workflow. The learned models do not beat a simple logistic regression on the data we have. No model is active in the app.

## 2. What is implemented

### 2.1 Core system (from earlier phases)

| Area | What exists | Where |
|---|---|---|
| Rules | 13 deterministic rules, including duplicate payment, segregation of duties, approval limit breach, ghost vendor, invoice/PO mismatch, employee/vendor match, bank change, split payment, off-hours, round amount, payment outlier | `backend/app/rules/financial.py` |
| Statistical layer | Isolation Forest on payment features (seeded), Benford test as a population signal | `backend/app/rules/` |
| Workflow | LangGraph: planner, detector, compliance, challenge, request review, review gate (interrupt), reporter | `backend/app/agents/graph.py` |
| Challenge agents | Investigator (at most 4 lookups), skeptic (argues innocent explanation), adjudicator (weighs both). Advice only | `backend/app/agents/investigator.py`, `skeptic.py`, `adjudicator.py` |
| Compliance | Cites the policy clause per finding, using a local Chroma index | `backend/app/agents/compliance.py` |
| Human review | Review gate pauses; one atomic database update prevents a double resume | `backend/app/services/` |
| Access | Supabase JWT verification, roles, org-scoped queries | `backend/app/core/`, `backend/app/api/` |
| Evaluation | Precision and recall of 1.00 on the 13 labelled rules (clean injected data) | `data_gen/evaluate.py` |
| Frontend | Next.js 15, React 19, Tailwind 4: landing, login, audits, runs, review, admin | `frontend/` |

### 2.2 Machine-learning work (this phase)

| Item | What exists | Where |
|---|---|---|
| Dataset | 100,000 generated decisions, time-stamped over one year, with the triage-v1 features | `data_gen/triage_dataset.py` |
| Notebook | 12 sections: load, feature extraction, time split, baseline, tuning, training, evaluation, calibration, importance, gate, conclusions. Executed with outputs saved | `notebooks/triage_model_training.ipynb` |
| Shared GBM code | XGBoost and LightGBM fitting, saving, loading, tree-SHAP contributions, batch scoring. Used by both the notebook and the app | `backend/app/triage/gbm.py` |
| Training | `train()` takes an `engine` parameter: logistic, xgboost or lightgbm. The admin endpoint takes the engine and rejects unknown values | `backend/app/triage/train.py`, `backend/app/api/routes/admin.py` |
| Loading | `load()` dispatches by artifact kind | `backend/app/triage/model.py` |
| Graph integration | The detector loads the org's active model and sets `p_confirm` on each finding. Tested end to end with an XGBoost model | `backend/app/agents/graph.py`, `backend/tests/test_workflow.py` |
| Tests | 9 tests for GBM training, saving, loading, contributions, batch vs row scoring, determinism, bad artifacts; 1 workflow test with an XGBoost model | `backend/tests/test_gbm.py`, `backend/tests/test_workflow.py` |
| Saved artifacts | XGBoost and LightGBM models trained on the 100k dataset, git-ignored | `backend/data/triage/` |
| Dependencies | `xgboost`, `lightgbm` in main; `notebook`, `nbconvert`, `ipykernel`, `matplotlib` in the ml group | `backend/pyproject.toml` |

## 3. Results from the notebook

Held-out test part: 30,000 decisions, about 79% confirmed. Time-based split, so the test part is later than the training part.

| Model | ROC AUC | Average precision | Precision in top 10% |
|---|---|---|---|
| Current queue order (fixed risk score) | 0.647 | 0.862 | 0.897 |
| Logistic regression | 0.689 | 0.881 | 0.915 |
| XGBoost | 0.689 | 0.880 | 0.917 |
| LightGBM | 0.688 | 0.880 | 0.918 |

What this means:

- All three learned models beat the current queue order by about 0.04 ROC AUC.
- XGBoost and LightGBM do **not** beat logistic regression. The three are within 0.001 of each other, which is inside the cross-validation spread.
- The app's own gate needs +0.02 average precision over the queue order. XGBoost reaches +0.019 and LightGBM +0.018, so both fail the gate narrowly. I did not run the logistic model through the gate.
- The notebook and the app produce the same models. Maximum score difference is about 7e-8 for XGBoost and 1e-16 for LightGBM.

## 4. What is not verified or not finished

Be careful with these in the presentation.

- **Random Forest** from the proposal was never built. It was replaced by XGBoost and LightGBM. That is a change from the proposal and should be stated as one.
- **No model is active** for any organisation. The notebook models were trained on the generated decisions and I deliberately did not activate them.
- **Not run against live Supabase.** Saving, activating and loading a GBM artifact in the `risk_models` table is untested on the real database. The project rules say not to claim Postgres paths work without this.
- **Compliance has not run in a full audit against Supabase.** Still open.
- **Plots not checked by eye.** The notebook charts were generated but I did not look at them closely.
- **Admin UI has no engine picker.** The engine can be set through the API only.
- **Logistic model in the app uses C = 1.** The notebook tuned C = 0.1 and that setting is not passed to the app.
- **Performance at scale not measured.** Per-finding explanations make one booster call per finding. Fine for a few hundred findings; not timed for thousands.
- **Nothing committed.** The new ML work, the notebook, the dataset module and the tests are uncommitted. Untracked folders `.agents/`, `.claude/skills/codebase-design/` and `skills-lock.json` were not created by this work.
- **Test count.** Confirmed by a full run on 2026-11-05: 218 passed, 42 warnings, in about 3.5 minutes.
- **Results are on generated labels.** They show the pipeline works. They say nothing about accuracy on real audit decisions.

## 5. Proposal objectives: honest status

These are my estimates. They were shown on the mid-evaluation deck.

| # | Objective | Estimate | Main gap |
|---|---|---|---|
| 1 | Recursive reasoning | 75% | No external verification (vendor registry, sanctions) |
| 2 | 100% data coverage | 100% | Every rule runs over every uploaded record |
| 3 | Hybrid data vault | 55% | Vector side holds policy text only, not invoice evidence |
| 4 | Automated validation | 20% | Upload only checks that columns exist |
| 5 | Learning from experts | 90% | Models trained on generated labels; no real reviews yet |

Average about 68%. The stricter deliverables view is about 59%.

## 6. What can be implemented next

Ordered by value for the project and effort. The first items close visible gaps the lecturer will ask about.

### Priority 1: close gaps that are easy to defend

1. **Upload validation (objective 4, currently 20%).** Checks for missing values, wrong types and duplicate keys before the audit runs. Small, deterministic, easy to test. Biggest single gain: about +30 points on one objective.
2. **Run the GBM artifacts through Supabase.** Save, activate and load one XGBoost artifact in the `risk_models` table, then run an audit with it. This turns "tested with a fake store" into "verified". Only claim it after it is run.
3. **Engine picker in the admin panel.** Small frontend change in `frontend/components/TriageModelPanel.tsx`, plus an HTTP test for the `engine` parameter. Shows the engine on the admin page.
4. **Re-run the notebook and the test suite, then look at the plots.** Confirms the numbers in this file and the deck.

### Priority 2: stronger evidence for the ML claims

5. **Gate the logistic model too.** Run logistic regression through the app's `beats_baseline` gate, so the comparison is complete.
6. **Use the tuned logistic C in the app,** or record why C = 1 is kept.
7. **Repeat the comparison over several seeds or splits.** Right now there is one split and one seed. Differences of 0.001 are noise, so this would show whether the gap to the queue order is stable.
8. **Check the explanation cost.** Time the per-finding reasons on a queue of a few thousand findings and batch them if it is slow.

### Priority 3: close proposal gaps

9. **External vendor verification (objective 1, currently 0%).** Start with a local registry file that follows the same read-only pattern as the existing evidence lookups, as the deck already says. Then add a real source only if one is available.
10. **Bill and invoice import and evidence embeddings (objective 3, currently 10%).** Follows the research note already in the repository. Largest effort on this list.
11. **Compliance Manager and Read-only Analyst roles (about 60%).** Two roles are missing from the three roles that exist.
12. **Full compliance run against Supabase.** Needed before the compliance step can be called working.
13. **Docker and CI pipeline (0%).** Useful for deployment; not needed for the mid-evaluation.

### Priority 4: measurement

14. **Throughput target.** Measure how fast a real-size audit runs. The proposal names a target; it is not measured yet.
15. **Retrieval quality.** Measure whether the policy index returns the right clause for each rule.

### Not recommended now

- **Building the Random Forest** to match the proposal. The XGBoost and LightGBM models already fill that role, and a third ensemble on the same generated labels would add no evidence.
- **Activating a trained model for an organisation** before it has real reviewer labels. The gate exists for this reason.
- **Claiming an accuracy number** on real audit decisions. There are no real decisions yet.

## 7. Suggested order for the next week

1. Re-run `uv run pytest` and `uv run python ../data_gen/evaluate.py` in `backend/`. Record the test count.
2. Look at the notebook plots and fix any unclear labels.
3. Implement upload validation (item 1), with tests.
4. Save and activate a GBM artifact against Supabase (item 2), then run one audit. Record what happened.
5. Decide whether to commit the ML work, on a branch, after the above.

## 8. Commands

```
cd backend && uv run pytest
cd backend && uv run python ../data_gen/evaluate.py
cd backend && uv run --group ml jupyter nbconvert --to notebook --execute --inplace ../notebooks/triage_model_training.ipynb
```
