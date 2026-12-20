# Camper-auto zoeker

Zoekt elk uur hoge personen-MPV's (Berlingo, Partner, Kangoo, Doblò, Combo, Caddy, Nemo, Tourneo Connect)
op Marktplaats en AutoScout24 en toont ze op één pagina (`docs/index.html`, via GitHub Pages).
Instellingen (modellen, maximumprijs) staan in `config.json`. Handmatig draaien: `python3 zoek.py`.

## Alle elektrische auto's

Naast de camper-modellen zoekt de zoeker ook **alle elektrische personenauto's en busjes** (klein en groot) op
Marktplaats en AutoScout24, goedkoopste eerst. Instellingen in `config.json` → `elektrisch_alle`:
`min_prijs`/`max_prijs`, `max_per_bron` (zoveel advertenties per site), `nieuwe_details_per_run`
(zoveel nieuwe advertentiepagina's per run; de rest volgt in de volgende run) en `bewaar_dagen_offline`.

Per elektrische auto toont de pagina accu (kWh), max. laadvermogen (kW), actieradius (fabriek en snelweg), en:
- **km per 5 minuten snelladen** in het snelle deel: gemiddeld vermogen van 10 tot 50% accu × 5/60 ÷ snelwegverbruik;
- **minuten voor 120 km erbij** vanaf 10%, langs de laadcurve; past dat niet onder 80%, dan wat er wel bij past;
- **km per 5 minuten gewoon laden (AC)**: max. AC-vermogen × 0,9 × 5/60 ÷ snelwegverbruik.

Snelwegverbruik = WLTP-verbruik + 25% (aanname). Zonder echte laadcurve geldt `CURVE_STD` in `zoek.py` (schatting).
Alleen de afgeleide gegevens opnieuw uitrekenen, zonder iets op te halen: `python3 zoek.py --herbereken`.

- Actieradius en WLTP-verbruik: RDW open data per kenteken (dataset 8ys7-d773).
- Accu en laadvermogen: `ev_specs.json`, gemaakt met `tools/ev_specs_maken.py` uit
  **Open EV Data** (https://github.com/KilowattApp/open-ev-data, MIT-licentie met naamsvermelding,
  © Tijs Teulings / Kilowatt), opgeschoond en met een paar handmatige correcties en aanvullingen.
  Het bronproject is in 2025 gearchiveerd; de tabel staat lokaal in de repo en wordt niet elke run opgehaald.

## Accuwaarschuwing

`accu_oordeel()` in `zoek.py` markeert elektrische auto's die opvallend goedkoop zijn: onder `goedkoop_onder` euro, of onder
`goedkoop_deel_van_mediaan` × de mediaan van hetzelfde model met dezelfde accu. De volledige advertentietekst wordt doorzocht
op huur-/koopaccu, SOH en gemelde problemen (`accu_uit_tekst()`); per run worden `accu_teksten_per_run` oudere advertenties
alsnog gelezen. Het blijft tekstherkenning: de advertentie zelf is leidend.

## Rapportcijfers duikauto en campeerauto

`geschiktheid.json` bevat per model en bouwjaar de gegevens (`v` = waarde, `b` = bron, `t` = toelichting; zonder `b` is het een
schatting). `geschiktheid.py` koppelt advertenties aan een modelrij (eerste passende rij wint) en rekent de cijfers uit; de uitleg op
de site (`gUitleg()` in `docs/index.html`) beschrijft dezelfde regels, dus pas ze samen aan. Harde eis: geen slaapplek van
185 x 100 cm = campeercijfer hooguit 3. Minder dan 60% bekend of slaapplek onbekend = geen cijfer.
Bronnen: Parkers (laadruimtematen), QUQUQ (passend bed), EV Database (230 V-uitgang), ClimAir (windgeleiders).
