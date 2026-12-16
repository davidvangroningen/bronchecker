"""Stap 4: per claim de meest relevante passages in de bron zoeken.

Twee varianten achter dezelfde interface:
- LexicalRetriever: BM25-achtig, geen modellen nodig (werkt alleen binnen dezelfde taal)
- EmbeddingRetriever: meertalige sentence-embeddings (werkt ook NL <-> EN)
"""
from __future__ import annotations

import math
from collections import Counter
from typing import Protocol

from .textutil import tokens


class Retriever(Protocol):
    name: str

    def top_passages(self, claim: str, passages: list[str], k: int = 3) -> list[tuple[str, float]]: ...


class LexicalRetriever:
    name = "lexical (BM25)"

    def top_passages(self, claim: str, passages: list[str], k: int = 3) -> list[tuple[str, float]]:
        if not passages:
            return []
        q = tokens(claim)
        if not q:
            return []
        docs = [Counter(tokens(p)) for p in passages]
        lens = [sum(d.values()) or 1 for d in docs]
        avg = sum(lens) / len(lens)
        n = len(docs)
        df: Counter[str] = Counter()
        for d in docs:
            df.update(d.keys())
        k1, b = 1.5, 0.75
        scored: list[tuple[float, int]] = []
        for i, d in enumerate(docs):
            s = 0.0
            for term in set(q):
                f = d.get(term, 0)
                if not f:
                    continue
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                s += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * lens[i] / avg))
            scored.append((s, i))
        scored.sort(reverse=True)
        best = scored[0][0] or 1.0
        return [(passages[i], round(s / best, 3)) for s, i in scored[:k] if s > 0]


class EmbeddingRetriever:
    name = "embeddings (multilingual MiniLM)"
    MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

    def __init__(self) -> None:
        from sentence_transformers import SentenceTransformer  # zware import, pas bij gebruik

        self._model = SentenceTransformer(self.MODEL)

    def top_passages(self, claim: str, passages: list[str], k: int = 3) -> list[tuple[str, float]]:
        if not passages:
            return []
        from sentence_transformers import util

        emb_c = self._model.encode(claim, convert_to_tensor=True, normalize_embeddings=True)
        emb_p = self._model.encode(passages, convert_to_tensor=True, normalize_embeddings=True, batch_size=32)
        sims = util.cos_sim(emb_c, emb_p)[0].tolist()
        order = sorted(range(len(passages)), key=lambda i: sims[i], reverse=True)[:k]
        return [(passages[i], round(max(0.0, sims[i]), 3)) for i in order]
