"""Tiny dependency-free TF-IDF retriever over the policy wording (the 'RAG' step of coverage verification).

Production would swap this for hybrid BM25 + vector search (pgvector) behind the same interface."""

from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache

from ..rules import knowledge

_STOP = set(
    "a an and are as at be by for from has have in is it its of on or shall that the their this to was were will with "
    "any not than which who whom".split()
)


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOP and len(t) > 1]


@lru_cache
def _index():
    clauses = knowledge("policy_wording")["clauses"]
    docs = [Counter(_tokens(f"{c['title']} {c['title']} {c['text']}")) for c in clauses]
    df: Counter[str] = Counter()
    for d in docs:
        df.update(d.keys())
    n = len(docs)
    idf = {t: math.log((n + 1) / (df[t] + 0.5)) + 1 for t in df}
    return clauses, docs, idf


def search(query: str, k: int = 3, min_score: float = 0.5) -> list[dict]:
    clauses, docs, idf = _index()
    q = Counter(_tokens(query))
    scored = []
    for c, d in zip(clauses, docs, strict=True):
        length = sum(d.values()) or 1
        score = sum((d[t] / length) * idf.get(t, 0) * qc for t, qc in q.items() if t in d) * 10
        if score >= min_score:
            scored.append((score, c))
    scored.sort(key=lambda x: -x[0])
    return [
        {"clause_id": c["id"], "page": c["page"], "title": c["title"], "excerpt": c["text"], "score": round(s, 3)}
        for s, c in scored[:k]
    ]


def clause(clause_id: str) -> dict:
    for c in knowledge("policy_wording")["clauses"]:
        if c["id"] == clause_id:
            return {"clause_id": c["id"], "page": c["page"], "title": c["title"], "excerpt": c["text"]}
    raise KeyError(clause_id)
