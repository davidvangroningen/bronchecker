"""Koppelt alle stappen aan elkaar: URL -> bron -> claims -> passages -> oordeel -> rapport."""
from __future__ import annotations

import asyncio
import logging
import os

import httpx

from . import claims as claims_mod
from . import fetcher, url_check
from .judge import Judge, LiteJudge
from .models import (
    CheckRequest, CheckResponse, ClaimResult, Overall, SourceInput, SourceReport, UrlReport, UrlState, Verdict,
)
from .retrieval import LexicalRetriever, Retriever

log = logging.getLogger("bronchecker")

_WEIGHT = {Verdict.SUPPORTED: 1.0, Verdict.PARTIAL: 0.5, Verdict.UNSUPPORTED: 0.0, Verdict.CONTRADICTED: 0.0}


class Engine:
    """Houdt de (zware) modellen vast zodat ze maar één keer geladen worden."""

    def __init__(self, judge: Judge, retriever: Retriever, note: str = "") -> None:
        self.judge = judge
        self.retriever = retriever
        self.note = note

    @classmethod
    def load(cls, mode: str | None = None) -> "Engine":
        mode = (mode or os.environ.get("BRONCHECKER_MODE", "auto")).lower()
        if mode == "lite":
            return cls(LiteJudge(), LexicalRetriever(), "Lite-modus: snelle heuristiek, minder betrouwbaar en alleen binnen één taal.")
        try:
            from .judge import NLIJudge
            from .retrieval import EmbeddingRetriever

            return cls(NLIJudge(), EmbeddingRetriever(), "")
        except Exception as e:  # modellen niet geïnstalleerd of niet te downloaden
            if mode == "nli":
                raise
            log.warning("AI-modellen niet beschikbaar (%s: %s); terugval op lite-modus.", type(e).__name__, e)
            return cls(
                LiteJudge(), LexicalRetriever(),
                "AI-modellen niet beschikbaar, daarom lite-modus (heuristiek). Draai `python -m scripts.download_models` en start opnieuw voor betere resultaten.",
            )


def _url_report(raw: url_check.RawFetch, state: UrlState | None = None, note: str | None = None) -> UrlReport:
    st = state or raw.state
    exists = raw.exists if state is None else (False if state == UrlState.SOFT_404 else raw.exists)
    return UrlReport(
        input_url=raw.input_url, normalized_url=raw.normalized_url, final_url=raw.final_url, state=st,
        exists=exists, status_code=raw.status_code, content_type=raw.content_type,
        redirects=raw.redirects, note=note or raw.note,
    )


def _summarize(results: list[ClaimResult]) -> tuple[dict[str, int], float | None, Overall, str]:
    counts = {v.value: 0 for v in Verdict}
    for r in results:
        counts[r.verdict.value] += 1
    n = len(results)
    if not n:
        return counts, None, Overall.NOT_CHECKABLE, "Geen beweringen gevonden om te controleren."
    score = round(sum(_WEIGHT[r.verdict] for r in results) / n, 2)
    if counts["contradicted"]:
        return counts, score, Overall.INCONSISTENT, f"{counts['contradicted']} bewering(en) lijken in strijd met de bron."
    if counts["supported"] == n:
        return counts, score, Overall.CONSISTENT, "Alle beweringen worden door de bron ondersteund."
    if counts["unsupported"] == n:
        return counts, score, Overall.NOT_SUPPORTED, "Geen enkele bewering is terug te vinden in de bron."
    return counts, score, Overall.PARTIALLY_CONSISTENT, (
        f"{counts['supported']} van {n} beweringen ondersteund, {counts['partial']} deels, {counts['unsupported']} niet terug te vinden."
    )


def _analyse(engine: Engine, item: SourceInput, doc: fetcher.Document, report: SourceReport) -> None:
    text_lang = fetcher.detect_language(item.text)
    report.text_language, report.source_language, report.title = text_lang, doc.language, doc.title

    if not engine.judge.cross_language and text_lang and doc.language and text_lang != doc.language:
        report.overall = Overall.NOT_CHECKABLE
        report.overall_note = (
            f"Jouw tekst is in '{text_lang}' maar de bron in '{doc.language}'. De lite-modus kan alleen binnen "
            "één taal toetsen. Download de AI-modellen (`python -m scripts.download_models`) voor taaloverschrijdende controle."
        )
        return

    passages = claims_mod.split_passages(doc.text)
    claim_list = claims_mod.extract_claims(item.text)
    results: list[ClaimResult] = []
    for claim in claim_list:
        cands = engine.retriever.top_passages(claim, passages, k=3)
        j = engine.judge.judge(claim, cands)
        results.append(ClaimResult(claim=claim, verdict=j.verdict, confidence=j.confidence, evidence=j.evidence, notes=j.notes))
    report.claims = results
    report.counts, report.score, report.overall, report.overall_note = _summarize(results)


async def check_one(engine: Engine, item: SourceInput, client: httpx.AsyncClient | None = None) -> SourceReport:
    raw = await url_check.fetch(item.url, client)
    report = SourceReport(url=_url_report(raw), overall=Overall.NOT_CHECKABLE)
    report.used_pasted_source = bool(item.source_text)

    if item.source_text:
        doc = fetcher.document_from_pasted(item.source_text)
        if raw.state not in (UrlState.OK, UrlState.RESTRICTED):
            report.warnings.append("De link zelf is niet bereikbaar; de beoordeling gebruikt alleen de door jou geplakte brontekst.")
    elif raw.state == UrlState.OK:
        doc = await asyncio.to_thread(fetcher.extract_document, raw)
        soft = url_check.detect_soft_404(doc.title, doc.text)
        if soft:
            report.url = _url_report(raw, UrlState.SOFT_404, soft)
            report.overall_note = "De link wijst naar een pagina die niet (meer) bestaat."
            return report
        if url_check.redirected_to_homepage(raw.normalized_url or "", raw.final_url):
            report.warnings.append("De link stuurt door naar de homepage: de oorspronkelijke pagina bestaat waarschijnlijk niet meer.")
        if raw.truncated:
            report.warnings.append("De bron is erg groot; alleen het eerste deel is gecontroleerd.")
        if doc.note:
            report.warnings.append(doc.note)
        if doc.thin or not doc.text:
            report.overall_note = "De link bestaat, maar er is te weinig leesbare tekst om je beweringen mee te vergelijken."
            return report
    else:
        report.overall_note = {
            UrlState.NOT_FOUND: "De bron bestaat niet.",
            UrlState.DNS_FAILED: "De domeinnaam bestaat niet.",
            UrlState.RESTRICTED: "De bron bestaat waarschijnlijk, maar is niet leesbaar (login/paywall/blokkade). Plak de brontekst om toch te toetsen.",
        }.get(raw.state, raw.note or "De bron kon niet worden gecontroleerd.")
        return report

    try:
        await asyncio.to_thread(_analyse, engine, item, doc, report)
    except Exception as e:  # een fout in één bron mag de rest niet breken
        log.exception("analyse mislukt")
        report.overall = Overall.NOT_CHECKABLE
        report.overall_note = f"De analyse is mislukt ({type(e).__name__})."
    return report


async def check_all(engine: Engine, req: CheckRequest) -> CheckResponse:
    sem = asyncio.Semaphore(4)

    async with httpx.AsyncClient(follow_redirects=False, timeout=url_check.TIMEOUT, headers=url_check.HEADERS) as client:
        async def run(it: SourceInput) -> SourceReport:
            async with sem:
                return await check_one(engine, it, client)

        reports = await asyncio.gather(*(run(i) for i in req.items))
    return CheckResponse(judge=engine.judge.name, retriever=engine.retriever.name, judge_note=engine.note, reports=list(reports))
