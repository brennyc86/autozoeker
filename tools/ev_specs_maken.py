#!/usr/bin/env python3
"""Maakt ev_specs.json (compacte accu-/laadtabel) uit Open EV Data.

Bron: Open EV Data, https://github.com/KilowattApp/open-ev-data (MIT-licentie met naamsvermelding).
Het project is in april 2025 gearchiveerd; deze tabel hoeft dus zelden opnieuw gemaakt te worden.
Gebruik:  python3 tools/ev_specs_maken.py pad/naar/ev-data.json
          (download: https://raw.githubusercontent.com/KilowattApp/open-ev-data/master/data/ev-data.json)

Opschoning:
- vermeldingen waarbij het DC-laadvermogen gelijk is aan de accugrootte (bekende importfout) vallen weg;
- auto's die in werkelijkheid niet DC-snelladen maar een standaardcurve kregen, worden gecorrigeerd
  (zie CORRECTIES; gebaseerd op fabrieksgegevens van die modellen)."""
import json, re, sys, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
# Kleine feitelijke reparaties (bouwjaar/accu) waar de bron aantoonbaar afwijkt
FIX = {("Nissan", "e-NV 200", "40 kWh"): {"j": 2018}, ("Renault", "Kangoo ZE", ""): {"k": 22},
       ("BMW", "i3", "120 Ah"): {"j": 2018}, ("BMW", "i3S", "94 Ah"): {"j": 2017}, ("BMW", "i3S", "94 Ah REX"): {"j": 2017}}
# Vermeldingen met de importfout (DC = accugrootte) waarvan accu en verbruik wél kloppen: DC-vermogen hier aanvullen
DC_BEKEND = {("Opel / Vauxhall", "Corsa-e"): (100, "CCS"), ("Opel / Vauxhall", "Mokka-e"): (100, "CCS"),
             ("Opel / Vauxhall", "Ampera-e"): (50, "CCS"), ("Mazda", "MX-30"): (50, "CCS"), ("Honda", "e"): (56, "CCS")}
# Veelvoorkomende modellen die in Open EV Data ontbreken (handmatig, afgeronde fabrieksgegevens; verbruik = schatting)
AANVULLING = [
    {"b": "Renault", "m": "Fluence Z.E.", "j": 2011, "k": 22, "v": 16, "ac": 3.7, "noot": "kan niet DC-snelladen; handmatig aangevuld"},
    {"b": "Renault", "m": "Master Z.E.", "j": 2018, "k": 33, "v": 25, "ac": 7.4, "noot": "kan niet DC-snelladen; handmatig aangevuld"},
    {"b": "Volkswagen", "m": "e-Crafter", "j": 2018, "k": 35.8, "dc": 40, "p": "CCS", "v": 25, "ac": 7.2, "noot": "handmatig aangevuld"},
    {"b": "Volkswagen", "m": "e-Caddy", "j": 2020, "k": 37.3, "dc": 50, "p": "CCS", "v": 21, "ac": 7.2, "noot": "ABT e-Caddy; handmatig aangevuld"},
    {"b": "Ford", "m": "E-Transit", "j": 2022, "k": 68, "dc": 115, "p": "CCS", "v": 30, "ac": 11, "noot": "handmatig aangevuld"},
    {"b": "Mercedes-Benz", "m": "eSprinter", "j": 2019, "k": 47, "dc": 80, "p": "CCS", "v": 28, "ac": 7.4, "noot": "DC-laden was een optie; handmatig aangevuld"},
    {"b": "Mercedes-Benz", "m": "e-Citan", "j": 2022, "k": 44, "dc": 80, "p": "CCS", "v": 20, "ac": 11, "noot": "handmatig aangevuld"},
    {"b": "Fiat", "m": "E-Ducato", "j": 2020, "k": 47, "dc": 50, "p": "CCS", "v": 28, "ac": 11, "noot": "ook met 79 kWh; handmatig aangevuld"},
    {"b": "Fiat", "m": "E-Ducato", "j": 2020, "k": 79, "dc": 50, "p": "CCS", "v": 28, "ac": 11, "noot": "handmatig aangevuld"},
    {"b": "MINI", "m": "Cooper SE", "j": 2020, "k": 28.9, "dc": 50, "p": "CCS", "v": 16.5, "ac": 11, "noot": "handmatig aangevuld"},
]
MERK = {"Opel / Vauxhall": "Opel", "Mercedes": "Mercedes-Benz", "CUPRA": "Cupra", "Citroën": "Citroën"}


def gem_vermogen(dc):
    """Gemiddeld laadvermogen tussen 10 en 80% (tijdgewogen = harmonisch gemiddelde over de laadcurve).
    Zonder curve: 70% van het maximum."""
    if not dc or not dc.get("max_power"):
        return None
    c = sorted((p["percentage"], p["power"]) for p in dc.get("charging_curve") or [])
    if len(c) < 2 or dc.get("is_default_charging_curve"):     # standaardcurve is te rooskleurig
        return round(dc["max_power"] * 0.7, 1)

    def p(s):
        for (s0, p0), (s1, p1) in zip(c, c[1:]):
            if s0 <= s <= s1:
                return p0 + (p1 - p0) * (s - s0) / max(1e-9, s1 - s0)
        return c[-1][1] if s > c[-1][0] else c[0][1]
    tijd = sum(1 / max(1.0, p(s + 0.5)) for s in range(10, 80))
    return round(min(70 / tijd, dc["max_power"]), 1)


def correctie(x):
    """Geeft (dc_kw, poort, notitie) terug of None om de vermelding te laten vallen; anders 'ok'."""
    b, m, var, j = x["brand"], x["model"].lower(), (x.get("variant") or "").lower(), x["release_year"]
    dc = x.get("dc_charger") or {}
    tekst = m + " " + var
    geen = (None, None, None)
    if b == "smart":
        return (None, None, "kan niet DC-snelladen")
    if b == "Renault" and (re.search(r"twingo", m) or ("kangoo" in m and j < 2021)):
        return (None, None, "kan niet DC-snelladen")
    if b == "Renault" and "zoe" in m and "ze50" not in tekst:
        q = " (Q-versie: 43 kW AC-snelladen bij sommige palen)" if re.search(r"\bq ?(90|210)", tekst) else ""
        return (None, None, "kan niet DC-snelladen" + q)
    if b == "Renault" and "zoe" in m:
        return (46, "CCS", "CCS-snellaadoptie: niet elke ZOE ZE50 heeft hem")
    if b == "Mercedes" and (re.match(r"b[ -]", m) or (m == "evito" and x["usable_battery_size"] < 50)):
        return (None, None, "kan niet DC-snelladen")
    if b == "Ford" and "focus" in m and j < 2017:
        return (None, None, "kan niet DC-snelladen")
    if b in ("Peugeot", "Citroën", "Mitsubishi") and re.search(r"i-?on|c-zero|i-?miev", m):
        return (40, "CHAdeMO", "CHAdeMO was een optie")
    if b == "Nissan" and re.search(r"leaf|e-?nv", m) and "chademo" not in (dc.get("ports") or []):
        return None                                   # dubbele vermelding met verkeerde (CCS-)gegevens
    if b == "Volkswagen" and m == "e-up" and dc.get("is_default_charging_curve"):
        return None
    if b == "Citroën" and re.search(r"e-jumpy|e-berlingo", m) and dc.get("max_power") == 150:
        return (100, "CCS", None)
    return "ok"


def main(bron):
    d = json.load(open(bron))
    uit, gezien = [], set()
    for x in d["data"]:
        if x["vehicle_type"] != "car":
            continue
        dc, ac, k = x.get("dc_charger") or {}, x.get("ac_charger") or {}, x["usable_battery_size"]
        if (dc and dc.get("max_power") == k) or ac.get("max_power") == k:     # importfout in de bron
            if (x["brand"], x["model"]) not in DC_BEKEND:
                continue
            kw, poort = DC_BEKEND[(x["brand"], x["model"])]
            dc, ac = {"max_power": kw, "ports": [poort.lower()]}, ({} if ac.get("max_power") == k else ac)
        c = correctie(x)
        if c is None:
            continue
        if c == "ok":
            kw = dc.get("max_power")
            poort = {"ccs": "CCS", "chademo": "CHAdeMO", "tesla_suc": "Tesla"}.get((dc.get("ports") or [""])[0], (dc.get("ports") or [""])[0].upper()) if kw else None
            gem, noot = gem_vermogen(dc), None
        else:
            kw, poort, noot = c
            gem = round(kw * 0.7, 1) if kw else None
        e = {"b": MERK.get(x["brand"], x["brand"]), "m": x["model"].strip(), "var": (x.get("variant") or "").strip(),
             "j": x["release_year"], "k": k, "dc": kw, "p": poort, "gem": gem,
             "v": x["energy_consumption"].get("average_consumption"), "ac": ac.get("max_power")}
        e.update(FIX.get((x["brand"], e["m"], e["var"]), {}))
        r = x["energy_consumption"].get("range") or x.get("range")
        if r:
            e["r"] = r
        if noot:
            e["noot"] = noot
        sl = (e["b"], re.sub(r"[^a-z0-9]", "", e["m"].lower() + e["var"].lower()), e["j"], e["k"], e["dc"], e["gem"], e["v"])
        if sl in gezien:
            continue
        gezien.add(sl)
        uit.append({k2: v for k2, v in e.items() if v not in (None, "")})
    for e in AANVULLING:
        uit.append(dict(e, gem=round(e["dc"] * 0.7, 1)) if e.get("dc") else dict(e))
    uit.sort(key=lambda e: (e["b"], e["m"], e["j"], e["k"]))
    meta = {"bron": "Open EV Data (https://github.com/KilowattApp/open-ev-data), MIT-licentie met naamsvermelding",
            "bron_bijgewerkt": d["meta"]["updated_at"][:10], "aantal": len(uit),
            "velden": {"b": "merk", "m": "model", "var": "variant", "j": "vanaf bouwjaar", "k": "bruikbare accu kWh",
                       "dc": "max DC-laadvermogen kW", "p": "DC-aansluiting", "gem": "gemiddeld DC-vermogen 10-80% kW",
                       "v": "gemiddeld verbruik kWh/100 km", "ac": "max AC-laden kW", "r": "actieradius km (WLTP)", "noot": "opmerking"}}
    (ROOT / "ev_specs.json").write_text(json.dumps({"meta": meta, "auto": uit}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(len(uit), "vermeldingen geschreven")


if __name__ == "__main__":
    main(sys.argv[1])
