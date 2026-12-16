"""Stap 1: bestaat de URL? Veilig ophalen met redirect-afhandeling en SSRF-bescherming."""
from __future__ import annotations

import asyncio
import ipaddress
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from .models import UrlState

MAX_REDIRECTS = 5
MAX_BYTES = 5_000_000
TIMEOUT = httpx.Timeout(12.0, connect=6.0)
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0 Safari/537.36 BronChecker/0.1"
    ),
    "Accept": "text/html,application/xhtml+xml,application/pdf,text/plain;q=0.9,*/*;q=0.5",
    "Accept-Language": "nl,en;q=0.8",
}


def _honest_ua() -> str:
    contact = os.environ.get("BRONCHECKER_CONTACT", "lokale-gebruiker")
    return f"BronChecker/0.1 (persoonlijk hulpmiddel voor bronverificatie; contact: {contact}) python-httpx"


def _headers_for(url: str, alt: bool = False) -> dict[str, str]:
    """Wikimedia eist een beschrijvende User-Agent; andere sites krijgen eerst de browser-achtige,
    en bij een 403 proberen we (alt=True) de eerlijke variant."""
    host = (urlsplit(url).hostname or "").lower()
    wikimedia = host.endswith(("wikipedia.org", "wikimedia.org", "wikisource.org", "wiktionary.org", "wikidata.org"))
    if wikimedia != alt:  # wikimedia: eerlijk eerst; overig: eerlijk pas bij tweede poging
        return {**HEADERS, "User-Agent": _honest_ua()}
    return dict(HEADERS)


_REDIRECT_CODES = {301, 302, 303, 307, 308}
_RESTRICTED_CODES = {401, 402, 403, 406, 407, 429, 451, 999}
_DNS_MARKERS = (
    "name or service not known",
    "nodename nor servname",
    "getaddrinfo",
    "temporary failure in name resolution",
    "no address associated",
    "name resolution",
)
_SSL_MARKERS = ("certificate", "ssl", "tls")


@dataclass
class RawFetch:
    input_url: str
    state: UrlState
    normalized_url: str | None = None
    final_url: str | None = None
    status_code: int | None = None
    content_type: str | None = None
    body: bytes = b""
    truncated: bool = False
    redirects: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def exists(self) -> bool | None:
        if self.state in (UrlState.OK, UrlState.RESTRICTED):
            return True
        if self.state in (UrlState.NOT_FOUND, UrlState.SOFT_404, UrlState.DNS_FAILED):
            return False
        return None


def normalize_url(raw: str) -> tuple[str | None, str | None]:
    """Geeft (genormaliseerde_url, foutmelding). Voegt https:// toe als het schema ontbreekt."""
    raw = (raw or "").strip()
    if not raw or re.search(r"\s", raw):
        return None, "De URL is leeg of bevat spaties."
    if "://" not in raw:
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", raw) and not re.match(r"^[^/]+:\d+", raw):
            return None, "Alleen http(s)-links worden ondersteund."
        raw = "https://" + raw
    parts = urlsplit(raw)
    if parts.scheme.lower() not in ("http", "https"):
        return None, "Alleen http(s)-links worden ondersteund."
    host = parts.hostname
    if not host:
        return None, "In de URL ontbreekt een domeinnaam."
    try:
        ascii_host = host.encode("idna").decode("ascii")
    except UnicodeError:
        return None, "De domeinnaam is ongeldig."
    is_ip = _is_ip(ascii_host)
    if not is_ip and "." not in ascii_host and ascii_host != "localhost":
        return None, "De domeinnaam lijkt onvolledig (geen extensie zoals .nl of .com)."
    netloc = ascii_host
    if ":" in ascii_host:  # IPv6
        netloc = f"[{ascii_host}]"
    if parts.port:
        netloc += f":{parts.port}"
    if parts.username:
        return None, "Links met inloggegevens in de URL worden niet ondersteund."
    return urlunsplit((parts.scheme.lower(), netloc, parts.path or "/", parts.query, "")), None


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


async def _resolve(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=0)
    return list({info[4][0] for info in infos})


async def guard(url: str) -> str | None:
    """SSRF-bescherming: weiger interne/private adressen. Geeft een reden of None."""
    if os.environ.get("BRONCHECKER_ALLOW_PRIVATE") == "1":
        return None
    parts = urlsplit(url)
    host = parts.hostname or ""
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if host.lower() == "localhost":
        return "Verzoeken naar localhost zijn niet toegestaan."
    try:
        addrs = [host] if _is_ip(host) else await _resolve(host, port)
    except OSError:
        # Lokaal niet te resolven (bijv. via een proxy): laat het request zelf beslissen.
        return None
    for addr in addrs:
        try:
            ip = ipaddress.ip_address(addr.split("%")[0])
        except ValueError:
            continue
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global:
            return "Het adres wijst naar een intern of privé netwerk en wordt om veiligheidsredenen niet opgehaald."
    return None


async def _read_limited(resp: httpx.Response) -> tuple[bytes, bool]:
    chunks: list[bytes] = []
    total = 0
    async for chunk in resp.aiter_bytes():
        total += len(chunk)
        if total > MAX_BYTES:
            chunks.append(chunk[: MAX_BYTES - (total - len(chunk))])
            return b"".join(chunks), True
        chunks.append(chunk)
    return b"".join(chunks), False


async def fetch(url: str, client: httpx.AsyncClient | None = None) -> RawFetch:
    """Haal een URL veilig op en classificeer het resultaat."""
    norm, err = normalize_url(url)
    if err or not norm:
        return RawFetch(input_url=url, state=UrlState.INVALID, note=err or "Ongeldige URL.")

    own_client = client is None
    if client is None:
        client = httpx.AsyncClient(follow_redirects=False, timeout=TIMEOUT, headers=HEADERS)
    redirects: list[str] = []
    current = norm
    alt_tried: set[str] = set()
    try:
        for _ in range(MAX_REDIRECTS + 3):
            blocked = await guard(current)
            if blocked:
                return RawFetch(
                    input_url=url, normalized_url=norm, final_url=current,
                    state=UrlState.BLOCKED, redirects=redirects, note=blocked,
                )
            async with client.stream("GET", current, headers=_headers_for(current, current in alt_tried)) as resp:
                if resp.status_code in (403, 406) and current not in alt_tried:
                    alt_tried.add(current)
                    continue  # nog eens proberen met een andere User-Agent
                elif resp.status_code in _REDIRECT_CODES and resp.headers.get("location"):
                    nxt = urljoin(current, resp.headers["location"])
                    nxt_norm, nxt_err = normalize_url(nxt)
                    if nxt_err or not nxt_norm:
                        return RawFetch(
                            input_url=url, normalized_url=norm, final_url=current,
                            status_code=resp.status_code, state=UrlState.UNREACHABLE,
                            redirects=redirects, note="De bron stuurt door naar een ongeldige of niet-ondersteunde link.",
                        )
                    redirects.append(nxt_norm)
                    current = nxt_norm
                    continue
                body, truncated = await _read_limited(resp)
                return _classify(url, norm, current, resp, body, truncated, redirects)
        return RawFetch(
            input_url=url, normalized_url=norm, final_url=current,
            state=UrlState.TOO_MANY_REDIRECTS, redirects=redirects,
            note=f"Meer dan {MAX_REDIRECTS} doorverwijzingen achter elkaar.",
        )
    except httpx.TimeoutException:
        return RawFetch(input_url=url, normalized_url=norm, final_url=current, state=UrlState.TIMEOUT,
                        redirects=redirects, note="De server reageerde niet op tijd.")
    except httpx.ProxyError as e:
        return RawFetch(input_url=url, normalized_url=norm, final_url=current, state=UrlState.UNREACHABLE,
                        redirects=redirects, note=f"Verbinding via de proxy is mislukt ({e}).")
    except httpx.ConnectError as e:
        msg = str(e).lower()
        if any(m in msg for m in _DNS_MARKERS):
            return RawFetch(input_url=url, normalized_url=norm, final_url=current, state=UrlState.DNS_FAILED,
                            redirects=redirects, note="De domeinnaam bestaat niet (DNS-lookup mislukt).")
        if any(m in msg for m in _SSL_MARKERS):
            return RawFetch(input_url=url, normalized_url=norm, final_url=current, state=UrlState.SSL_ERROR,
                            redirects=redirects, note="Het SSL-certificaat van de site is ongeldig of verlopen.")
        return RawFetch(input_url=url, normalized_url=norm, final_url=current, state=UrlState.UNREACHABLE,
                        redirects=redirects, note="Kon geen verbinding maken met de server.")
    except httpx.HTTPError as e:
        return RawFetch(input_url=url, normalized_url=norm, final_url=current, state=UrlState.UNREACHABLE,
                        redirects=redirects, note=f"Ophalen mislukt ({type(e).__name__}).")
    finally:
        if own_client:
            await client.aclose()


def _classify(url, norm, final, resp, body, truncated, redirects) -> RawFetch:
    code = resp.status_code
    ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower() or None
    base = dict(
        input_url=url, normalized_url=norm, final_url=final, status_code=code,
        content_type=ctype, redirects=redirects, body=body, truncated=truncated,
    )
    if 200 <= code < 300:
        note = "Pagina bestaat en is bereikbaar."
        if redirects:
            note += f" (via {len(redirects)} doorverwijzing{'en' if len(redirects) > 1 else ''})"
        return RawFetch(state=UrlState.OK, note=note, **base)
    if code in (404, 410):
        return RawFetch(state=UrlState.NOT_FOUND, note=f"De pagina bestaat niet (HTTP {code}).", **base)
    if code in _RESTRICTED_CODES:
        return RawFetch(
            state=UrlState.RESTRICTED,
            note=(f"De server weigert toegang (HTTP {code}): login, paywall of bot-blokkade. "
                  "De pagina bestaat waarschijnlijk wel, maar de inhoud kon niet worden gelezen."),
            **base,
        )
    if code >= 500:
        return RawFetch(state=UrlState.SERVER_ERROR, note=f"Serverfout bij de bron (HTTP {code}).", **base)
    return RawFetch(state=UrlState.UNREACHABLE, note=f"Onverwachte reactie van de server (HTTP {code}).", **base)


# --- Soft-404 detectie -------------------------------------------------------------

_SOFT_404_PATTERNS = re.compile(
    r"(page not found|404|not found|no longer available|does not exist|doesn'?t exist|"
    r"pagina (is )?niet (gevonden|beschikbaar)|niet gevonden|bestaat niet|niet meer beschikbaar|"
    r"seite nicht gefunden|nicht gefunden|page introuvable|introuvable|página no encontrada)",
    re.IGNORECASE,
)


def detect_soft_404(title: str | None, text: str) -> str | None:
    """Pagina's die status 200 geven maar eigenlijk 'niet gevonden' tonen."""
    if len(text) > 1500:
        return None
    head = f"{title or ''}\n{text[:300]}"
    m = _SOFT_404_PATTERNS.search(head)
    if m:
        return f"De pagina geeft status 200, maar toont '{m.group(0)}' en heeft weinig inhoud (waarschijnlijk een 'niet gevonden'-pagina)."
    return None


def redirected_to_homepage(original: str, final: str | None) -> bool:
    if not final:
        return False
    o, f = urlsplit(original), urlsplit(final)
    return o.path.strip("/") != "" and f.path.strip("/") == "" and not f.query