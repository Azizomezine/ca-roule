# Credits: agent A3 (live feed and dashboard wireframe)

## Data

| What | Source | Licence | Used in |
|---|---|---|---|
| Velib' station status, live | opendata.paris.fr, dataset `velib-disponibilite-en-temps-reel` (Paris open data republication of the Velib' Metropole feed) | ODbL, per the dataset's catalog metadata | `videplein/live.py`; 4 records in `tests/fixtures/paris_opendata_sample.json` |
| Velib' GBFS feed | velib-metropole-opendata.smovengo.cloud | not used: answered HTTP 403 on 2026-12-05 | first source tried by `live.fetch` |
| Arrondissement outlines | opendata.paris.fr, dataset `arrondissements` | ODbL | `design/paris.js` (every 3rd vertex) |

## Fonts and tools

| What | Source | Used in |
|---|---|---|
| Archivo | Google Fonts (SIL Open Font License) | `design/wireframe.html` |
| impeccable skill | the owner's Claude Code skills | design direction, detector, critique rounds |
| dataviz skill and its palette validator | bundled Claude Code skill | Vide/Plein palette check, chart specs |
| agent-browser | Vercel Labs CLI | screenshots in `design/screens/` |

## Ideas

| Idea | From | How it was used |
|---|---|---|
| Replay scrubber: show the forecast first, reveal the outcome after | CloseWatch, repository `lili1501_Gator-Quant-hacks` (read only, no code copied) | Replay screen layout in `design/wireframe.html` |
