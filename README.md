# BronChecker

Controleert of een bronlink bestaat én of jouw tekst klopt met wat de bron zegt. Draait volledig lokaal, zonder betaalde API.

## Windows: dubbelklikken

1. Dubbelklik eenmalig op `setup.bat` (maakt de omgeving, installeert alles en downloadt de modellen).
2. Dubbelklik daarna op `start.bat`. De browser opent vanzelf. Sluit het zwarte venster om de app te stoppen.

## Installeren (handmatig)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m scripts.download_models                       # eenmalig, ~1,5 GB
cp .env.example .env
```

## Starten

**Windows, met een dubbelklik:** dubbelklik op `start.bat`. De server start en de browser opent vanzelf op http://127.0.0.1:8000. Sluit het zwarte venster om te stoppen.

**Of handmatig:**

```bash
uvicorn app.main:app --reload
```

Open daarna http://127.0.0.1:8000. De API-documentatie staat op `/docs`.

## Modi (`BRONCHECKER_MODE`)

| Modus | Wat | Wanneer |
|---|---|---|
| `auto` (standaard) | AI-model als dat beschikbaar is, anders lite | normaal gebruik |
| `nli` | alleen AI-model (foutmelding als het niet laadt) | als je geen terugval wilt |
| `lite` | woord-/getal-/ontkenningsvergelijking, geen modellen | snel testen; alleen binnen één taal |

Kleurcode in de interface: groen = ondersteund, oranje = deels of niet terug te vinden, rood = tegengesproken.

AI-modus gebruikt `paraphrase-multilingual-MiniLM-L12-v2` (passages zoeken) en `mDeBERTa-v3-base-xnli` (oordeel). Beide zijn meertalig, dus Nederlandse tekst tegen een Engelse bron werkt.

## Hoe het werkt

1. **URL-check**: syntaxis, DNS, HTTP-status, redirects, soft-404, homepage-redirect, SSRF-bescherming.
2. **Ophalen**: HTML (trafilatura), PDF (pymupdf) of platte tekst.
3. **Claims**: jouw tekst wordt in zinnen (beweringen) gesplitst.
4. **Zoeken**: per claim de beste passages in de bron.
5. **Oordeel**: ondersteund / deels / niet gevonden / tegenstrijdig, met het bewijs erbij.

## API

`POST /api/check` met `{"items": [{"url": "...", "text": "...", "source_text": "(optioneel)"}]}` (1 tot 10 bronnen).

## Beperkingen

- Een 403 of paywall betekent "bestaat waarschijnlijk, maar niet leesbaar". Plak dan de brontekst in het optionele veld.
- Pagina's die hun inhoud met JavaScript laden worden niet uitgevoerd; plak ook dan de brontekst.
- Het oordeel is een hulpmiddel: lees altijd het getoonde bewijs. De lite-modus is vooral bedoeld om getallen, jaartallen en namen te vangen.

## Tests

```bash
pytest
```