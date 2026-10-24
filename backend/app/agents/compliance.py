"""Compliance agent: cites the policy clauses each finding breaks.

Rules decide what is a finding. This agent only says which policy clause applies. Each rule is
tied to clauses in policies/company_policies.md. When a finding is cited, the clauses for its rule
are ranked by vector similarity to the finding, using a local embedding model. Without the model
or the database index, the first clauses declared for the rule are cited instead.

    cd backend
    uv run python -m app.agents.compliance      # embed the policy into the Chroma index
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.rules.financial import RULES

log = logging.getLogger(__name__)

POLICY_PATH = Path(__file__).resolve().parents[3] / "policies" / "company_policies.md"
MODEL = "BAAI/bge-small-en-v1.5"
CITES = 2

_CLAUSE = re.compile(r"^### (\d+\.\d+) (.+)$")
_RULES = re.compile(r"^Rules: (.+)$")


@dataclass(frozen=True)
class Clause:
    clause: str
    title: str
    text: str
    rules: tuple[str, ...]


def parse_policy(markdown: str) -> list[Clause]:
    clauses: list[Clause] = []
    current: list | None = None  # [number, title, body lines, rules]

    def close():
        if current is not None:
            clauses.append(Clause(current[0], current[1], " ".join(current[2]), tuple(current[3])))

    for line in markdown.splitlines():
        section = _CLAUSE.match(line)
        if section or line.startswith("## "):
            close()
            current = [section.group(1), section.group(2).strip(), [], []] if section else None
            continue
        if current is None:
            continue
        rules = _RULES.match(line.strip())
        if rules:
            current[3] = [r.strip() for r in rules.group(1).split(",")]
        elif line.strip():
            current[2].append(line.strip())
    close()
    return clauses


@lru_cache(maxsize=1)
def load_policy() -> tuple[Clause, ...]:
    return tuple(parse_policy(POLICY_PATH.read_text(encoding="utf-8")))


def query_text(finding: dict) -> str:
    return f"{RULES[finding['rule_id']].description}. {finding.get('explanation') or ''}".strip()


class Embedder:
    """Local embeddings through FastEmbed (ONNX, CPU). The model loads on first use."""

    def __init__(self):
        self._model = None

    def _load(self):
        if self._model is None:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=MODEL)
        return self._model

    def passages(self, texts: list[str]) -> list[list[float]]:
        return [[float(x) for x in v] for v in self._load().passage_embed(texts)]

    def query(self, text: str) -> list[float]:
        return [float(x) for x in next(iter(self._load().query_embed([text])))]


def citations_for(finding: dict, index, org_id: str, embedder, policy: tuple[Clause, ...]) -> list[dict]:
    mapped = [c for c in policy if finding["rule_id"] in c.rules]
    if not mapped:
        return []
    if index is not None and embedder is not None:
        try:
            hits = index.nearest(org_id, finding["rule_id"], embedder.query(query_text(finding)), CITES)
            if hits:
                return [{"clause": h["clause"], "title": h["title"], "score": round(float(h["score"]), 3)}
                        for h in hits]
            log.warning("No indexed clauses for %s in org %s; citing the rule's first clauses",
                        finding["rule_id"], org_id)
        except Exception:
            log.exception("Policy index search failed; citing the rule's first clauses")
    return [{"clause": c.clause, "title": c.title, "score": None} for c in mapped[:CITES]]


def ingest_policy(index, org_id: str, embedder: Embedder, policy: tuple[Clause, ...] | None = None) -> int:
    policy = policy or load_policy()
    vectors = embedder.passages([f"{c.title}. {c.text}" for c in policy])
    index.replace(org_id, POLICY_PATH.name, policy, vectors)
    return len(policy)


def main() -> None:
    from app.core.config import get_settings
    from app.core.db import make_pool
    from app.services.policy_index import PolicyIndex

    settings = get_settings()
    pool = make_pool(settings.database_url)
    pool.open()
    try:
        with pool.connection() as conn:
            org = conn.execute("select id from organizations order by created_at limit 1").fetchone()
    finally:
        pool.close()
    if org is None:
        raise SystemExit("No organisation yet. Sign up once before ingesting the policy.")
    count = ingest_policy(PolicyIndex(settings.chroma_path), str(org["id"]), Embedder())
    print(f"Ingested {count} policy clauses from {POLICY_PATH.name} into {settings.chroma_path}.")


if __name__ == "__main__":
    main()
