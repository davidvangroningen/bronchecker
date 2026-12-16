"""Stap 2: ruwe response omzetten naar schone, leesbare brontekst (HTML, PDF of platte tekst)."""
from __future__ import annotations

import re
from dataclasses import dataclass

from langdetect import DetectorFactory, LangDetectException, detect

from .url_check import RawFetch

DetectorFactory.seed = 0

MIN_USEFUL_CHARS = 200
MAX_PDF_PAGES = 200
_TEXT_TYPES = ("text/plain", "text/markdown", "text/csv", "application/json", "application/xml", "text/xml")


@dataclass
class Document:
    text: str
    title: str | None = None
    language: str | None = None
    kind: str = "html"  # html | pdf | text | unsupported
    thin: bool = False  # weinig tekst: mogelijk JavaScript-pagina of paywall
    note: str = ""


def detect_language(text: str) -> str | None:
    sample = (text or "").strip()[:3000]
    if len(sample) < 20:
        return None
    try:
        return detect(sample)
    except LangDetectException:
        return None


# --- Opschonen van uitgelezen tekst -------------------------------------------------

_END_HEADINGS = {
    "references", "notes", "footnotes", "sources", "bibliography", "external links", "see also", "further reading",
    "referenties", "noten", "voetnoten", "bronnen", "bronvermelding", "literatuur", "bibliografie", "externe links", "zie ook",
    "weblinks", "einzelnachweise", "literatur", "siehe auch", "références", "notes et références", "liens externes", "voir aussi",
}
_FOOTNOTE = re.compile(r"\[(?:\d{1,3}|[a-z]|citation needed|bron\?|nodig|clarification needed)\]", re.IGNORECASE)
_RETRIEVED = re.compile(r"\b(retrieved|geraadpleegd|opgehaald|abgerufen|consulté)\b", re.IGNORECASE)
MIN_PROSE_BEFORE_CUT = 500


def _table_row_to_sentence(line: str) -> str | None:
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    if all(re.fullmatch(r"[-: ]*", c) for c in cells):
        return None  # scheidingsrij van de tabel
    cells = [c for c in cells if c]
    if len(cells) == 2 and len(cells[0]) <= 40:
        return f"{cells[0]}: {cells[1].rstrip('.')}."
    return None


def _is_reference_line(line: str) -> bool:
    return (
        line.count("\u2191") >= 1 and (_RETRIEVED.search(line) or line.count("\u2191") >= 2)
        or "{{" in line or "}}" in line
        or len(_RETRIEVED.findall(line)) >= 2
    )


def clean_text(text: str) -> str:
    """Haalt bronnenlijsten, voetnoot-markeringen en tabelresten weg; infobox-rijen worden zinnen."""
    out: list[str] = []
    prose_chars = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.lower().strip(" :") in _END_HEADINGS and prose_chars >= MIN_PROSE_BEFORE_CUT:
            break  # vanaf hier komen alleen nog bronnen, noten en links
        if line.startswith("|"):
            sentence = _table_row_to_sentence(line)
            if sentence:
                out.append(_FOOTNOTE.sub("", sentence))
            continue
        if _is_reference_line(line):
            continue
        line = _FOOTNOTE.sub("", line)
        line = re.sub(r"^[-*\u2022]\s+", "", line)
        out.append(line)
        prose_chars += len(line)
    return "\n".join(out).strip()


def _decode(body: bytes) -> str:
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return body.decode(enc)
        except UnicodeDecodeError:
            continue
    return body.decode("utf-8", errors="replace")


def _strip_tags(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|nav|footer|header|aside).*?</\1>", " ", html)
    html = re.sub(r"(?s)<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", html).strip()


def _extract_html(body: bytes) -> tuple[str, str | None]:
    import trafilatura

    html = _decode(body)
    title = None
    try:
        meta = trafilatura.extract_metadata(html)
        title = (meta.title if meta else None) or None
    except Exception:
        pass
    text = None
    try:
        text = trafilatura.extract(
            html, include_comments=False, include_tables=True, favor_recall=True, deduplicate=True
        )
    except Exception:
        text = None
    if not text or len(text) < MIN_USEFUL_CHARS:
        fallback = _strip_tags(html)
        if len(fallback) > len(text or ""):
            text = fallback
    if not title:
        m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
        if m:
            title = re.sub(r"\s+", " ", m.group(1)).strip() or None
    return (text or "").strip(), title


def _extract_pdf(body: bytes) -> tuple[str, str | None]:
    import pymupdf

    with pymupdf.open(stream=body, filetype="pdf") as doc:
        title = (doc.metadata or {}).get("title") or None
        pages = [page.get_text("text") for page in doc.pages(0, min(len(doc), MAX_PDF_PAGES))]
    return "\n\n".join(p.strip() for p in pages if p.strip()), title


def extract_document(raw: RawFetch) -> Document:
    ctype = raw.content_type or ""
    body = raw.body
    if not body:
        return Document(text="", kind="unsupported", thin=True, note="De pagina gaf geen inhoud terug.")

    if "pdf" in ctype or body[:5] == b"%PDF-":
        try:
            text, title = _extract_pdf(body)
        except Exception as e:  # beschadigde of versleutelde PDF
            return Document(text="", kind="pdf", thin=True, note=f"De PDF kon niet worden gelezen ({type(e).__name__}).")
        thin = len(text) < MIN_USEFUL_CHARS
        note = "De PDF bevat bijna geen tekst (mogelijk een scan)." if thin else ""
        return Document(text=text, title=title, language=detect_language(text), kind="pdf", thin=thin, note=note)

    if ctype in _TEXT_TYPES:
        text = clean_text(_decode(body))
        return Document(text=text, language=detect_language(text), kind="text", thin=len(text) < MIN_USEFUL_CHARS)

    if ctype and not (ctype.startswith("text/html") or "xhtml" in ctype):
        return Document(text="", kind="unsupported", thin=True,
                        note=f"Bestandstype '{ctype}' wordt niet ondersteund (alleen webpagina's, PDF en tekst).")

    text, title = _extract_html(body)
    text = clean_text(text)
    thin = len(text) < MIN_USEFUL_CHARS
    note = ""
    if thin:
        note = ("Er is weinig tekst gevonden. De pagina laadt de inhoud mogelijk met JavaScript of zit achter een paywall; "
                "plak in dat geval de brontekst zelf in het optionele veld.")
    return Document(text=text, title=title, language=detect_language(text), kind="html", thin=thin, note=note)


def document_from_pasted(text: str) -> Document:
    text = text.strip()
    return Document(text=text, language=detect_language(text), kind="text", thin=len(text) < 40)