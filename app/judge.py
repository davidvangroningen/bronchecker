"""Stap 5: beoordelen of een claim door de gevonden passages wordt ondersteund.

- LiteJudge: heuristiek (woordoverlap, getallen, jaartallen, eigennamen, ontkenningen). Geen modellen.
- NLIJudge: meertalig NLI-model (mDeBERTa-xnli) dat per passage entailment/neutral/contradiction voorspelt.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from .claims import split_sentences
from .models import Evidence, Verdict
from .textutil import capitalized_terms, has_negation, numbers, tokens, years


@dataclass
class Judgement:
    verdict: Verdict
    confidence: float
    evidence: list[Evidence] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class Judge(Protocol):
    name: str
    cross_language: bool  # kan dit model claims in taal A tegen bron in taal B toetsen?

    def judge(self, claim: str, candidates: list[tuple[str, float]]) -> Judgement: ...


def _ev(candidates: list[tuple[str, float]], n: int = 2) -> list[Evidence]:
    return [Evidence(passage=p, score=s) for p, s in candidates[:n]]


def _best_sentence(claim_tokens: set[str], passage: str) -> tuple[str, float]:
    """De zin in de passage met de grootste woordoverlap met de claim, plus die overlap (0-1)."""
    best, best_cov = passage, 0.0
    for s in split_sentences(passage):
        cov = len(claim_tokens & set(tokens(s))) / len(claim_tokens)
        if cov > best_cov:
            best, best_cov = s, cov
    return best, best_cov


class LiteJudge:
    name = "lite (heuristiek)"
    cross_language = False

    def judge(self, claim: str, candidates: list[tuple[str, float]]) -> Judgement:
        if not candidates:
            return Judgement(Verdict.UNSUPPORTED, 0.7, [], ["Geen vergelijkbare passage in de bron gevonden."])

        claim_tokens = set(tokens(claim))
        if not claim_tokens:
            return Judgement(Verdict.UNSUPPORTED, 0.3, _ev(candidates), ["Te weinig inhoud om te toetsen."])

        best_cov, best_idx = -1.0, 0
        for i, (passage, _) in enumerate(candidates):
            cov = len(claim_tokens & set(tokens(passage))) / len(claim_tokens)
            if cov > best_cov:
                best_cov, best_idx = cov, i
        passage = candidates[best_idx][0]
        ordered = [candidates[best_idx]] + [c for i, c in enumerate(candidates) if i != best_idx]

        notes: list[str] = []
        pen = 0.0

        claim_nums, src_nums = numbers(claim), numbers(passage)
        if claim_nums:
            missing = claim_nums - src_nums
            if missing and src_nums:
                notes.append(f"Getal(len) {', '.join(sorted(missing))} komen niet voor in de best passende passage.")
                pen += 0.35
            elif missing:
                notes.append(f"Getal(len) {', '.join(sorted(missing))} niet teruggevonden in de bron.")
                pen += 0.2

        claim_years = years(claim)
        if claim_years and not claim_years <= years(passage):
            notes.append(f"Jaartal {', '.join(sorted(claim_years - years(passage)))} staat niet in de passage.")
            pen += 0.25

        ents = capitalized_terms(claim)
        if ents:
            src_fold = " ".join(tokens(passage, keep_stopwords=True))
            gone = [e for e in ents if e not in src_fold]
            if gone and len(gone) / len(ents) > 0.4:
                notes.append(f"Namen niet teruggevonden: {', '.join(sorted(gone)[:4])}.")
                pen += 0.15

        # Ontkenning alleen vergelijken met de best passende ZIN, niet met de hele passage:
        # een 'niet' elders in dezelfde passage zegt niets over deze claim.
        match_sentence, sent_cov = _best_sentence(claim_tokens, passage)
        neg_flip = has_negation(claim) != has_negation(match_sentence)
        if neg_flip and sent_cov >= 0.6:
            notes.append("Claim en bron verschillen in ontkenning ('niet'/'geen'/'not') in de best passende zin: mogelijk tegengesteld.")

        score = max(0.0, best_cov - pen)
        if neg_flip and sent_cov >= 0.6 and best_cov >= 0.6 and score >= 0.35:
            return Judgement(Verdict.CONTRADICTED, 0.45, _ev(ordered), notes + ["Let op: lite-modus kan tegenspraak niet betrouwbaar vaststellen."])
        if score >= 0.7:
            return Judgement(Verdict.SUPPORTED, round(min(0.75, 0.4 + score * 0.4), 2), _ev(ordered), notes)
        if score >= 0.4:
            return Judgement(Verdict.PARTIAL, round(0.4 + score * 0.2, 2), _ev(ordered), notes)
        return Judgement(Verdict.UNSUPPORTED, round(0.5 + (0.4 - score) * 0.5, 2), _ev(ordered), notes)


CONTRADICTION_THRESHOLD = 0.9  # eronder: oranje (onduidelijk) in plaats van rood


class NLIJudge:
    name = "NLI (mDeBERTa xnli, lokaal)"
    cross_language = True
    MODEL = "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7"

    def __init__(self) -> None:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self._torch = torch
        self._tok = AutoTokenizer.from_pretrained(self.MODEL)
        self._model = AutoModelForSequenceClassification.from_pretrained(self.MODEL)
        self._model.eval()
        labels = {int(k): v.lower() for k, v in self._model.config.id2label.items()}
        self._idx = {v: k for k, v in labels.items()}

    def _probs(self, premise: str, hypothesis: str) -> dict[str, float]:
        enc = self._tok(premise, hypothesis, truncation=True, max_length=512, return_tensors="pt")
        with self._torch.no_grad():
            logits = self._model(**enc).logits[0]
        p = self._torch.softmax(logits, dim=-1).tolist()
        return {
            "entailment": p[self._idx["entailment"]],
            "neutral": p[self._idx["neutral"]],
            "contradiction": p[self._idx["contradiction"]],
        }

    def judge(self, claim: str, candidates: list[tuple[str, float]]) -> Judgement:
        if not candidates:
            return Judgement(Verdict.UNSUPPORTED, 0.7, [], ["Geen vergelijkbare passage in de bron gevonden."])
        results = [(c, self._probs(c[0], claim)) for c in candidates]
        best_e = max(results, key=lambda r: r[1]["entailment"])
        e = best_e[1]["entailment"]
        # Tegenspraak telt alleen mee als de best passende passage (eerste kandidaat) het zegt;
        # een tegenspraak uit een bijpassage over iets anders is vrijwel altijd een vals alarm.
        c = results[0][1]["contradiction"]
        ordered = [r[0] for r in sorted(results, key=lambda r: r[1]["entailment"], reverse=True)]

        notes: list[str] = []
        claim_nums = numbers(claim)
        if claim_nums:
            src_nums = set().union(*(numbers(p) for p, _ in candidates))
            miss = claim_nums - src_nums
            if miss:
                notes.append(f"Getal(len) {', '.join(sorted(miss))} niet letterlijk teruggevonden in de bron.")

        if e >= 0.6:
            verdict, conf = (Verdict.PARTIAL, e * 0.8) if notes and e < 0.9 else (Verdict.SUPPORTED, e)
        elif c >= CONTRADICTION_THRESHOLD:
            verdict, conf = Verdict.CONTRADICTED, c
        elif e >= 0.3:
            verdict, conf = Verdict.PARTIAL, 0.5 + e / 2
        else:
            verdict, conf = Verdict.UNSUPPORTED, max(0.5, 1 - e)
        return Judgement(verdict, round(min(conf, 0.99), 2), _ev(ordered), notes)