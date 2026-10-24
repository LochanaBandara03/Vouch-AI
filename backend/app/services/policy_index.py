"""Policy clause index in Chroma, stored on local disk.

One entry per (clause, rule) pair, so a rule's clauses are searched with a metadata filter.
Every entry carries org_id, which every query filters on.
"""
from __future__ import annotations

from pathlib import Path

import chromadb

COLLECTION = "policy_clauses"


class PolicyIndex:
    def __init__(self, path: str):
        Path(path).mkdir(parents=True, exist_ok=True)
        client = chromadb.PersistentClient(path=path)
        self._collection = client.get_or_create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})

    def replace(self, org_id: str, source: str, clauses, vectors: list[list[float]]) -> None:
        self._collection.delete(where={"$and": [{"org_id": org_id}, {"source": source}]})
        ids, embeddings, metadatas, documents = [], [], [], []
        for clause, vector in zip(clauses, vectors):
            for rule in clause.rules:
                ids.append(f"{org_id}:{source}:{clause.clause}:{rule}")
                embeddings.append(vector)
                metadatas.append({"org_id": org_id, "source": source, "rule": rule,
                                  "clause": clause.clause, "title": clause.title})
                documents.append(clause.text)
        if ids:
            self._collection.add(ids=ids, embeddings=embeddings, metadatas=metadatas, documents=documents)

    def nearest(self, org_id: str, rule_id: str, vector: list[float], k: int) -> list[dict]:
        result = self._collection.query(
            query_embeddings=[vector],
            n_results=k,
            where={"$and": [{"org_id": org_id}, {"rule": rule_id}]},
        )
        return [
            {"clause": meta["clause"], "title": meta["title"], "score": 1 - distance}
            for meta, distance in zip(result["metadatas"][0], result["distances"][0])
        ]
