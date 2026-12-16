"""Gedeelde tekst-hulpjes: tokenisatie, stopwoorden, getallen en ontkenningen."""
from __future__ import annotations

import re
import unicodedata

STOPWORDS = set("""
de het een en van in op te dat die dit deze is was zijn waren wordt worden werd werden voor met als bij aan
om ook er niet naar uit door over maar of dan nog wel zo hij zij ze we wij u je ik hun hem haar ons ben
heeft hebben had hadden kan kunnen zou zouden zal zullen moet moeten tot na al meer ander andere
the a an and of in on to that this these those is was are were be been being for with as at by from it its
or but not have has had do does did will would can could should may might their there which who whom
also than then so such into about over after before more most other some any each both
""".split())

NEGATIONS = {
    "niet", "geen", "nooit", "niemand", "niets", "zonder", "nauwelijks", "no", "not", "never", "none", "without",
    "nobody", "nothing", "cannot", "neither", "nor", "n't",
}

_TOKEN = re.compile(r"[^\W_]+(?:[.,'’-][^\W_]+)*", re.UNICODE)


def _fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))


def stem(word: str) -> str:
    """Zeer lichte, taalonafhankelijke stemmer (NL/EN): knipt gangbare uitgangen."""
    if word.isdigit() or len(word) <= 4:
        return word
    for suf in ("heden", "ingen", "ing", "en", "ies", "ing", "ed", "es", "s", "e", "heid", "lijk", "ly"):
        if word.endswith(suf) and len(word) - len(suf) >= 4:
            return word[: -len(suf)]
    return word


def tokens(text: str, keep_stopwords: bool = False) -> list[str]:
    out = []
    for m in _TOKEN.finditer(_fold(text)):
        w = m.group(0)
        if not keep_stopwords and w in STOPWORDS:
            continue
        out.append(stem(w))
    return out


def has_negation(text: str) -> bool:
    return any(t in NEGATIONS or t.endswith("n't") for t in _TOKEN.findall(_fold(text)))


_NUM = re.compile(r"(?<![\w])(\d{1,3}(?:[.\s]\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)\s*(%|procent|percent|miljoen|miljard|million|billion|duizend|thousand)?", re.I)
_YEAR = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")


def numbers(text: str) -> set[str]:
    """Genormaliseerde getallen uit de tekst ('1.000' en '1,000' -> '1000'; '3,5' en '3.5' -> '3.5')."""
    found: set[str] = set()
    for m in _NUM.finditer(text):
        raw = m.group(1)
        unit = (m.group(2) or "").lower()
        if re.fullmatch(r"\d{1,3}(?:[.\s]\d{3})+(?:,\d+)?", raw):
            raw = raw.replace(".", "").replace(" ", "")
        raw = raw.replace(",", ".")
        try:
            val = float(raw)
        except ValueError:
            continue
        unit = {"procent": "%", "percent": "%", "million": "miljoen", "billion": "miljard", "thousand": "duizend"}.get(unit, unit)
        found.add(f"{val:g}{unit}")
    return found


def years(text: str) -> set[str]:
    return set(_YEAR.findall(text))


def capitalized_terms(text: str) -> set[str]:
    """Eigennamen (hoofdletterwoorden midden in een zin) als grove 'entiteiten'."""
    words = re.findall(r"(?<!^)(?<![.!?]\s)\b[A-ZÀ-Ý][\wÀ-ÿ'-]{2,}", text)
    return {_fold(w) for w in words}
