import pytest

from app.models import CheckRequest, Overall, SourceInput, UrlState, Verdict
from app.pipeline import Engine, check_all, check_one


@pytest.fixture(scope="module")
def engine():
    return Engine.load("lite")


@pytest.mark.parametrize("path,state,exists", [
    ("/artikel", UrlState.OK, True),
    ("/weg", UrlState.NOT_FOUND, False),
    ("/verboden", UrlState.RESTRICTED, True),
    ("/kapot", UrlState.SERVER_ERROR, None),
    ("/oud", UrlState.OK, True),
    ("/lus", UrlState.TOO_MANY_REDIRECTS, None),
])
async def test_url_states(engine, server, path, state, exists):
    rep = await check_one(engine, SourceInput(url=server + path, text="Amsterdam is een grote stad in Nederland."))
    assert rep.url.state == state
    assert rep.url.exists is exists


async def test_redirect_is_followed_and_recorded(engine, server):
    rep = await check_one(engine, SourceInput(url=server + "/oud", text="Amsterdam telt ongeveer 880.000 inwoners."))
    assert rep.url.redirects and rep.url.final_url.endswith("/artikel")


async def test_soft_404_detected(engine, server):
    rep = await check_one(engine, SourceInput(url=server + "/soft", text="Iets over een pagina die er niet is."))
    assert rep.url.state == UrlState.SOFT_404 and rep.url.exists is False


async def test_thin_page_warns(engine, server):
    rep = await check_one(engine, SourceInput(url=server + "/dun", text="Iets over een lege pagina met script."))
    assert rep.overall == Overall.NOT_CHECKABLE and rep.warnings


async def test_redirect_to_homepage_warns(engine, server):
    rep = await check_one(engine, SourceInput(url=server + "/naar-home", text="Een bewering over een verdwenen pagina."))
    assert any("homepage" in w for w in rep.warnings)


async def test_dns_failure():
    eng = Engine.load("lite")
    rep = await check_one(eng, SourceInput(url="https://dit-domein-bestaat-echt-niet-12345.invalid/", text="Een bewering over een bron."))
    assert rep.url.exists in (False, None) and rep.overall == Overall.NOT_CHECKABLE


async def test_ssrf_blocked(engine, server, monkeypatch):
    monkeypatch.delenv("BRONCHECKER_ALLOW_PRIVATE", raising=False)
    rep = await check_one(engine, SourceInput(url=server + "/artikel", text="Amsterdam telt ongeveer 880.000 inwoners."))
    assert rep.url.state == UrlState.BLOCKED


async def test_matching_text_is_consistent(engine, server):
    text = ("Amsterdam telt ongeveer 880.000 inwoners en staat bekend als fietsstad. "
            "Het Vondelpark werd geopend in 1865 en ligt dicht bij het centrum.")
    rep = await check_one(engine, SourceInput(url=server + "/artikel", text=text))
    assert rep.overall == Overall.CONSISTENT, rep.model_dump()
    assert all(c.evidence for c in rep.claims)


async def test_wrong_facts_are_flagged(engine, server):
    text = ("Amsterdam telt ongeveer 3.000.000 inwoners en staat bekend als fietsstad. "
            "Het Vondelpark werd geopend in 1920 en ligt dicht bij het centrum. "
            "De Eiffeltoren in Parijs is driehonderd meter hoog.")
    rep = await check_one(engine, SourceInput(url=server + "/artikel", text=text))
    assert rep.counts["supported"] == 0
    assert rep.claims[2].verdict == Verdict.UNSUPPORTED
    assert rep.overall in (Overall.NOT_SUPPORTED, Overall.PARTIALLY_CONSISTENT)


async def test_pasted_source_overrides_unreachable_link(engine, server):
    item = SourceInput(
        url=server + "/verboden",
        text="Het Vondelpark werd geopend in 1865 en ligt dicht bij het centrum.",
        source_text="Het park werd geopend in 1865. Het Vondelpark ligt dicht bij het centrum van Amsterdam. " * 3,
    )
    rep = await check_one(engine, item)
    assert rep.used_pasted_source and rep.overall in (Overall.CONSISTENT, Overall.PARTIALLY_CONSISTENT)


async def test_cross_language_not_checkable_in_lite(engine, server):
    rep = await check_one(engine, SourceInput(
        url=server + "/artikel",
        text="Amsterdam has about 880,000 inhabitants and is known as a cycling city in the Netherlands today.",
    ))
    assert rep.overall == Overall.NOT_CHECKABLE and "taal" in rep.overall_note.lower()


async def test_multiple_sources_independent(engine, server):
    req = CheckRequest(items=[
        SourceInput(url=server + "/artikel", text="Amsterdam telt ongeveer 880.000 inwoners en staat bekend als fietsstad."),
        SourceInput(url=server + "/weg", text="Een bewering over een pagina die niet bestaat in dit systeem."),
    ])
    resp = await check_all(engine, req)
    assert [r.url.state for r in resp.reports] == [UrlState.OK, UrlState.NOT_FOUND]


def test_api_end_to_end(server):
    from fastapi.testclient import TestClient

    from app.main import app

    import os
    os.environ["BRONCHECKER_MODE"] = "lite"
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/api/health").json()["status"] == "ok"
        r = client.post("/api/check", json={"items": [{"url": server + "/artikel",
                        "text": "Amsterdam telt ongeveer 880.000 inwoners en staat bekend als fietsstad."}]})
        assert r.status_code == 200 and r.json()["reports"][0]["overall"] == "consistent"
        assert client.post("/api/check", json={"items": []}).status_code == 422
        assert client.post("/api/check", json={"items": [{"url": "", "text": "x"}]}).status_code == 422
