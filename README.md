# Camper-auto zoeker

Zoekt elk uur hoge personen-MPV's (Berlingo, Partner, Kangoo, Doblò, Combo, Caddy, Nemo, Tourneo Connect)
op Marktplaats en AutoScout24 en toont ze op één pagina (`docs/index.html`, via GitHub Pages).
Instellingen (modellen, maximumprijs) staan in `config.json`. Handmatig draaien: `python3 zoek.py`.

## Alle elektrische auto's

Naast de camper-modellen zoekt de zoeker ook **alle elektrische personenauto's en busjes** (klein en groot) op
Marktplaats en AutoScout24, goedkoopste eerst. Instellingen in `config.json` → `elektrisch_alle`:
`min_prijs`/`max_prijs`, `max_per_bron` (zoveel advertenties per site), `nieuwe_details_per_run`
(zoveel nieuwe advertentiepagina's per run; de rest volgt in de volgende run) en `bewaar_dagen_offline`.

Per elektrische auto toont de pagina accu (kWh), max. DC-laadvermogen (kW), actieradius en een schatting van
het aantal km dat je in 5 minuten snelladen bijlaadt:
gemiddeld laadvermogen 10–80% × 5/60 uur ÷ (WLTP-verbruik + 25%).

- Actieradius en WLTP-verbruik: RDW open data per kenteken (dataset 8ys7-d773).
- Accu en laadvermogen: `ev_specs.json`, gemaakt met `tools/ev_specs_maken.py` uit
  **Open EV Data** (https://github.com/KilowattApp/open-ev-data, MIT-licentie met naamsvermelding,
  © Tijs Teulings / Kilowatt), opgeschoond en met een paar handmatige correcties en aanvullingen.
  Het bronproject is in 2025 gearchiveerd; de tabel staat lokaal in de repo en wordt niet elke run opgehaald.
