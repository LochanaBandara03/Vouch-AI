import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "data_gen"))

from create_dataset import Item, SpecRequest, create_dataset, fallback_spec, normalise  # noqa: E402
from evaluate import evaluate, evaluate_negatives  # noqa: E402
from generate import HARD_DEFAULTS, build  # noqa: E402


class FakeLLM:
    def __init__(self, spec=None, error=False):
        self.spec, self.error = spec, error

    def with_structured_output(self, schema):
        return self

    def invoke(self, messages):
        if self.error:
            raise RuntimeError("boom")
        return self.spec


def test_fallback_reads_size_and_difficulty():
    spec = fallback_spec("A realistic dataset with 1,200 purchase orders")
    assert spec["pos"] == 1200 and spec["negatives"] == HARD_DEFAULTS
    assert fallback_spec("") == {"counts": {}, "negatives": {}}


def test_normalise_clamps_and_drops_unknown_names():
    plan, warnings = normalise({"pos": 999_999, "counts": {"duplicate_payment": 500, "made_up": 3},
                                "negatives": {"recurring_rent": 99, "nonsense": 1}})
    assert plan["pos"] == 5000
    assert plan["counts"]["duplicate_payment"] == 50
    assert plan["negatives"]["recurring_rent"] == 12
    assert len([w for w in warnings if "unknown" in w]) == 2


def test_normalise_scales_to_fit_a_small_dataset():
    plan, warnings = normalise({"pos": 100, "negatives": HARD_DEFAULTS})
    pooled = sum(v for k, v in plan["counts"].items() if k not in ("ghost_vendor", "employee_vendor_match"))
    pooled += sum(plan["negatives"][k] for k in ("at_limit_approvals", "within_tolerance_variance", "instalments",
                                                 "repeat_orders", "month_end_weekend_postings",
                                                 "delegated_approvals"))
    assert pooled <= 50
    assert any("scaled" in w for w in warnings)


def test_counts_override_and_labels_match():
    data = build(300, 7, counts={"duplicate_payment": 3, "ghost_vendor": 0})
    assert data.planted["duplicate_payment"] == 3 and data.planted["ghost_vendor"] == 0
    assert (data.labels["rule_id"] == "duplicate_payment").sum() == 3


def test_hard_negatives_behave_as_designed():
    data = build(600, 42, negatives=HARD_DEFAULTS)
    rules = evaluate(data.frames, data.labels)
    assert all(m["recall"] == 1.0 for m in rules.values())
    assert rules["duplicate_payment"]["precision"] < 1.0
    assert rules["off_hours_posting"]["precision"] < 1.0
    for kind, m in evaluate_negatives(data.frames, data.negatives).items():
        assert m["as_expected"] == m["records"], kind


def test_answer_key_leaks_nothing():
    data = build(600, 42, negatives=HARD_DEFAULTS)
    ids = data.labels[data.labels["record_type"] == "payment"]["record_id"].str[3:].astype(int)
    assert ids.min() < len(data.frames["payments"]) * 0.5
    notes = data.labels["note"].tolist() + data.negatives["note"].tolist()
    assert not any("PAY" in n or "INV" in n or "JE" in n for n in notes)


def test_agent_with_llm_writes_verified_files(tmp_path):
    spec = SpecRequest(pos=400, counts=[Item(name="duplicate_payment", count=4), Item(name="bogus", count=9)],
                       negatives=[Item(name="repeat_orders", count=3)])
    state = create_dataset("more repeat orders please", tmp_path, seed=5, llm=FakeLLM(spec))
    assert state["source"] == "llm"
    assert state["plan"]["pos"] == 400 and state["plan"]["seed"] == 5
    assert state["data"].planted["duplicate_payment"] == 4
    assert state["data"].planted["repeat_orders"] == 3
    assert all(c["ok"] for c in state["checks"])
    assert any("bogus" in w for w in state["warnings"])
    for name in ("payments.csv", "labels.csv", "negatives.csv", "spec.json", "evaluation.json"):
        assert (tmp_path / name).exists()


def test_agent_falls_back_without_llm_or_on_error(tmp_path):
    for n, llm in enumerate((None, FakeLLM(error=True))):
        state = create_dataset("hard dataset", tmp_path / str(n), llm=llm)
        assert state["source"] == "fallback"
        assert state["data"].planted["recurring_rent"] == 12
        assert all(c["ok"] for c in state["checks"])
