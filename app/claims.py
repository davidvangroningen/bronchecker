"""Stap 3: tekst opsplitsen in losse beweringen (zinnen) en bron in passages."""
from __future__ import annotations

import re

_ABBREV = (
    "dr", "drs", "ir", "mr", "prof", "mevr", "dhr", "bv", "nv", "vs", "bijv", "enz", "etc", "ca", "o.a", "m.b.t",
    "d.w.z", "t.o.v", "nr", "blz", "fig", "no", "mr", "mrs", "ms", "st", "inc", "ltd", "e.g", "i.e", "cf",
)
_PLACEHOLDER = "⁣"
_SENT_END = re.compile(r"(?<=[.!?…])\s+(?=[\"'“‘(\[]?[A-ZÀ-ÖØ-Þ0-9])")
MIN_CLAIM_CHARS = 25
MAX_CLAIMS = 25


def _protect(text: str) -> str:
    text = re.sub(r"(\d)\.(\d)", rf"\1{_PLACEHOLDER}\2", text)  # 3.5 en 1.000
    for ab in _ABBREV:
        text = re.sub(rf"(?i)\b({re.escape(ab)})\.", rf"\1{_PLACEHOLDER}", text)
    return text


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s*\n\s*", " ", text.strip())
    text = re.sub(r"\s+", " ", text)
    if not text:
        return []
    parts = _SENT_END.split(_protect(text))
    return [p.replace(_PLACEHOLDER, ".").strip() for p in parts if p.strip()]


def extract_claims(text: str) -> list[str]:
    """Elke zin met genoeg inhoud is een te controleren bewering. Korte zinnen worden aan de vorige gekoppeld."""
    sentences = split_sentences(text)
    claims: list[str] = []
    for s in sentences:
        if claims and len(s) < MIN_CLAIM_CHARS:
            claims[-1] = f"{claims[-1]} {s}"
        else:
            claims.append(s)
    if len(claims) > 1 and len(claims[0]) < MIN_CLAIM_CHARS:
        claims[1] = f"{claims[0]} {claims[1]}"
        claims = claims[1:]
    return claims[:MAX_CLAIMS]


def is_prose(passage: str) -> bool:
    """Alleen echte lopende tekst: geen tabelresten, bronvermeldingen of rijen met vooral symbolen."""
    if passage.count("|") > 3 or "\u2191" in passage or "{{" in passage:
        return False
    letters = sum(c.isalpha() for c in passage)
    return letters / max(len(passage), 1) >= 0.6


def split_passages(text: str, target: int = 450, overlap_sentences: int = 1) -> list[str]:
    """Bron in overlappende stukken van ongeveer `target` tekens, op zingrenzen."""
    sentences: list[str] = []
    for para in re.split(r"\n{2,}", text):
        sentences.extend(split_sentences(para))
    if not sentences:
        return []
    passages: list[str] = []
    i = 0
    while i < len(sentences):
        chunk, length, j = [], 0, i
        while j < len(sentences) and (length < target or not chunk):
            chunk.append(sentences[j])
            length += len(sentences[j]) + 1
            j += 1
        candidate = " ".join(chunk)
        if is_prose(candidate):
            passages.append(candidate)
        if j >= len(sentences):
            break
        i = max(j - overlap_sentences, i + 1)
    return passages