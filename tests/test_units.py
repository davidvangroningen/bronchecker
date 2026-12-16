import pytest

from app import claims, textutil, url_check
from app.judge import LiteJudge
from app.models import Verdict
from app.retrieval import LexicalRetriever


def test_normalize_adds_scheme_and_idna():
    assert url_check.normalize_url("example.com/pad")[0] == "https://example.com/pad"
    assert url_check.normalize_url("https://bücher.de/")[0] == "https://xn--bcher-kva.de/"


@pytest.mark.parametrize("bad", ["", "   ", "ftp://x.com", "javascript:alert(1)", "https://", "http://localhost2", "a b.com",
                                 "https://user:pw@example.com/"])
def test_normalize_rejects_bad(bad):
    assert url_check.normalize_url(bad)[0] is None


@pytest.mark.parametrize("host", ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "[::1]", "localhost"])
async def test_guard_blocks_private(host, monkeypatch):
    monkeypatch.delenv("BRONCHECKER_ALLOW_PRIVATE", raising=False)
    assert await url_check.guard(f"http://{host}/") is not None


def test_sentences_keep_abbreviations_and_decimals():
    s = claims.split_sentences("Dr. Jansen mat 3.5 meter. Het was bijv. erg groot! Echt waar?")
    assert s == ["Dr. Jansen mat 3.5 meter.", "Het was bijv. erg groot!", "Echt waar?"]


def test_claims_merge_short_sentences():
    cl = claims.extract_claims("Amsterdam heeft 880.000 inwoners en is groot. Ja. Het Vondelpark werd geopend in 1865.")
    assert len(cl) == 2 and cl[0].endswith("Ja.")


def test_numbers_normalisation():
    assert textutil.numbers("880.000 inwoners") == {"880000"}
    assert textutil.numbers("3,5 procent") == textutil.numbers("3.5%")


def test_lite_judge_supported_vs_wrong_number():
    src = ["Amsterdam telt ongeveer 880.000 inwoners en staat bekend als fietsstad."]
    r = LexicalRetriever()
    good = "Amsterdam heeft ongeveer 880.000 inwoners en staat bekend als fietsstad."
    bad = "Amsterdam heeft ongeveer 2.000.000 inwoners en staat bekend als fietsstad."
    j = LiteJudge()
    assert j.judge(good, r.top_passages(good, src)).verdict == Verdict.SUPPORTED
    assert j.judge(bad, r.top_passages(bad, src)).verdict in (Verdict.PARTIAL, Verdict.UNSUPPORTED)


def test_lite_judge_unrelated_is_unsupported():
    src = ["Het Vondelpark werd geopend in 1865 en ligt dicht bij het centrum."]
    claim = "De Eiffeltoren in Parijs is driehonderd meter hoog."
    r = LexicalRetriever()
    assert LiteJudge().judge(claim, r.top_passages(claim, src)).verdict == Verdict.UNSUPPORTED


def test_negation_elsewhere_in_passage_is_not_contradiction():
    passage = ("Het Vondelpark werd geopend in 1865 en ligt dicht bij het centrum. "
               "Auto's zijn in het park niet toegestaan.")
    claim = "Het Vondelpark werd geopend in 1865 en ligt dicht bij het centrum."
    assert LiteJudge().judge(claim, [(passage, 1.0)]).verdict == Verdict.SUPPORTED


def test_real_negation_flip_is_flagged():
    passage = "Het Vondelpark is op zondag niet toegankelijk voor bezoekers van buiten de stad."
    claim = "Het Vondelpark is op zondag toegankelijk voor bezoekers van buiten de stad."
    j = LiteJudge().judge(claim, [(passage, 1.0)])
    assert j.verdict == Verdict.CONTRADICTED
