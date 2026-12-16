from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, field_validator

MAX_ITEMS = 10
MAX_TEXT_CHARS = 20_000


class UrlState(str, Enum):
    OK = "ok"
    NOT_FOUND = "not_found"
    SOFT_404 = "soft_404"
    RESTRICTED = "restricted"  # bestaat waarschijnlijk, maar toegang geweigerd (login/bot-blokkade)
    SERVER_ERROR = "server_error"
    DNS_FAILED = "dns_failed"
    SSL_ERROR = "ssl_error"
    TIMEOUT = "timeout"
    UNREACHABLE = "unreachable"
    BLOCKED = "blocked"  # geweigerd door de SSRF-beveiliging
    INVALID = "invalid"
    TOO_MANY_REDIRECTS = "too_many_redirects"


class Verdict(str, Enum):
    SUPPORTED = "supported"
    PARTIAL = "partial"
    UNSUPPORTED = "unsupported"
    CONTRADICTED = "contradicted"


class Overall(str, Enum):
    CONSISTENT = "consistent"
    PARTIALLY_CONSISTENT = "partially_consistent"
    NOT_SUPPORTED = "not_supported"
    INCONSISTENT = "inconsistent"
    NOT_CHECKABLE = "not_checkable"


class SourceInput(BaseModel):
    url: str = Field(description="Link naar de bron")
    text: str = Field(description="De tekst die jij uit/over de bron hebt geschreven")
    source_text: str | None = Field(
        default=None,
        description="Optioneel: zelf geplakte brontekst, wordt dan gebruikt in plaats van de opgehaalde pagina",
    )

    @field_validator("url", "text")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("mag niet leeg zijn")
        return v

    @field_validator("text")
    @classmethod
    def _max_len(cls, v: str) -> str:
        if len(v) > MAX_TEXT_CHARS:
            raise ValueError(f"tekst is te lang (max {MAX_TEXT_CHARS} tekens)")
        return v

    @field_validator("source_text")
    @classmethod
    def _clean_source_text(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None


class CheckRequest(BaseModel):
    items: list[SourceInput] = Field(min_length=1, max_length=MAX_ITEMS)


class UrlReport(BaseModel):
    input_url: str
    normalized_url: str | None = None
    final_url: str | None = None
    state: UrlState
    exists: bool | None = Field(
        default=None,
        description="True = bestaat, False = bestaat niet, None = onbekend (bijv. timeout)",
    )
    status_code: int | None = None
    content_type: str | None = None
    redirects: list[str] = Field(default_factory=list)
    note: str = ""


class Evidence(BaseModel):
    passage: str
    score: float


class ClaimResult(BaseModel):
    claim: str
    verdict: Verdict
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[Evidence] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class SourceReport(BaseModel):
    url: UrlReport
    title: str | None = None
    text_language: str | None = None
    source_language: str | None = None
    used_pasted_source: bool = False
    claims: list[ClaimResult] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)
    score: float | None = None
    overall: Overall
    overall_note: str = ""
    warnings: list[str] = Field(default_factory=list)


class CheckResponse(BaseModel):
    judge: str
    retriever: str
    judge_note: str = ""
    reports: list[SourceReport]
