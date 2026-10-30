from app.agents.compliance import POLICY_PATH, citations_for, load_policy, parse_policy, query_text
from app.rules.financial import RULES
from app.services.policy_index import PolicyIndex


class FakeEmbedder:
    def __init__(self, vector):
        self.vector = vector

    def query(self, text):
        return self.vector


class FakeIndex:
    def __init__(self, hits=None):
        self.hits = hits or []
        self.calls = []

    def nearest(self, org_id, rule_id, vector, k):
        self.calls.append((org_id, rule_id, k))
        return self.hits


def finding(rule_id, explanation="x"):
    return {"id": "f1", "rule_id": rule_id, "explanation": explanation}


def test_policy_parses_every_clause_in_order():
    policy = parse_policy(POLICY_PATH.read_text(encoding="utf-8"))
    numbers = [c.clause for c in policy]
    assert len(numbers) == len(set(numbers)) >= 80
    assert numbers[0] == "1.1" and numbers[-1] == "11.6"
    assert next(c for c in policy if c.clause == "2.1").rules == ("ghost_vendor",)
    assert "5 percent" in next(c for c in policy if c.clause == "4.3").text


def test_every_rule_has_a_clause_and_every_clause_names_a_real_rule():
    policy = load_policy()
    cited = {r for c in policy for r in c.rules}
    assert cited == set(RULES)


def test_fallback_cites_the_rules_first_clauses_without_an_index():
    assert citations_for(finding("duplicate_payment"), None, "o1", None, load_policy()) == [
        {"clause": "4.7", "title": "Invoice numbers", "score": None},
        {"clause": "4.8", "title": "Re-keyed invoice numbers", "score": None},
    ]


def test_nearest_clauses_are_used_when_the_index_has_them():
    hits = [{"clause": "5.10", "title": "Creator and approver are different people", "score": 0.81234}]
    index = FakeIndex(hits)
    cites = citations_for(finding("segregation_of_duties"), index, "o1", FakeEmbedder([0.1]), load_policy())
    assert cites == [{"clause": "5.10", "title": "Creator and approver are different people", "score": 0.812}]
    assert index.calls == [("o1", "segregation_of_duties", 2)]


def test_empty_index_or_failing_search_falls_back_to_declared_clauses():
    class Broken(FakeIndex):
        def nearest(self, *args):
            raise RuntimeError("index unavailable")

    empty = citations_for(finding("approval_limit_breach"), FakeIndex(), "o1", FakeEmbedder([0.1]), load_policy())
    broken = citations_for(finding("approval_limit_breach"), Broken(), "o1", FakeEmbedder([0.1]), load_policy())
    assert empty == broken == [
        {"clause": "5.1", "title": "Approval limits", "score": None},
        {"clause": "5.2", "title": "Approval within the limit", "score": None},
    ]


def test_rule_without_clauses_gets_no_citation():
    assert citations_for(finding("made_up_rule"), FakeIndex(), "o1", FakeEmbedder([0.1]), load_policy()) == []


def test_query_text_combines_rule_description_and_explanation():
    text = query_text(finding("ghost_vendor", "Vendor V-0390 has no purchase orders."))
    assert text.startswith(RULES["ghost_vendor"].description)
    assert text.endswith("Vendor V-0390 has no purchase orders.")


def test_policy_index_returns_only_the_rule_and_org_asked_for(tmp_path):
    index = PolicyIndex(str(tmp_path))
    clauses = load_policy()
    vectors = [[1.0, 0.0] if c.clause.startswith("5") else [0.0, 1.0] for c in clauses]
    index.replace("o1", "policy", clauses, vectors)
    index.replace("o2", "policy", clauses, vectors)

    def declared(rule):
        return {c.clause for c in clauses if rule in c.rules}

    hits = index.nearest("o1", "approval_limit_breach", [1.0, 0.0], 50)
    assert {h["clause"] for h in hits} == declared("approval_limit_breach")
    assert hits[0]["score"] > 0.99
    assert {h["clause"] for h in index.nearest("o1", "ghost_vendor", [1.0, 0.0], 50)} == declared("ghost_vendor")
    assert index.nearest("o3", "ghost_vendor", [1.0, 0.0], 5) == []


def test_policy_index_replace_does_not_duplicate_clauses(tmp_path):
    index = PolicyIndex(str(tmp_path))
    clauses = load_policy()
    vectors = [[0.5, 0.5]] * len(clauses)
    index.replace("o1", "policy", clauses, vectors)
    index.replace("o1", "policy", clauses, vectors)
    expected = sum("duplicate_payment" in c.rules for c in clauses)
    assert len(index.nearest("o1", "duplicate_payment", [0.5, 0.5], 20)) == expected
