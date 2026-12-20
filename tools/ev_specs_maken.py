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


def stappen(dc):
    """Laadvermogen per 10%-stap van 10 tot 80% (7 getallen), alleen als er een echte curve is."""
    c = sorted((p["percentage"], p["power"]) for p in (dc or {}).get("charging_curve") or [])
    if len(c) < 3 or dc.get("is_default_charging_curve"):
        return None
    uit = []
    for lo in range(10, 80, 10):
        t = 0
        for s in range(lo, lo + 10):
            for (s0, p0), (s1, p1) in zip(c, c[1:]):
                if s0 <= s + 0.5 <= s1:
                    t += 1 / max(1.0, p0 + (p1 - p0) * (s + 0.5 - s0) / max(1e-9, s1 - s0))
                    break
        uit.append(round(min(10 / t, dc["max_power"]), 1))
    return uit


# AC-laadvermogen waar de bron een standaardwaarde (meestal 11 kW) of importfout heeft.
# Handmatig ingevuld uit algemeen bekende fabrieksopgaven: (merk, regex op model+variant, vanaf jaar, t/m jaar, kW)
AC_FIX = [
    ("Mitsubishi", r"miev", 0, 9999, 3.6), ("Peugeot", r"^ion", 0, 9999, 3.6), ("Citroën", r"c-zero", 0, 9999, 3.6),
    ("Citroën", r"berlingo multispace", 0, 2019, 3.2), ("Peugeot", r"partner tepee", 0, 2019, 3.2),
    ("Nissan", r"(leaf 24 kwh|leaf 30 kwh|e-nv200 evalia)$", 0, 2017, 3.6), ("Nissan", r"leaf|e-nv200 evalia", 2018, 9999, 6.6),
    ("Dacia", r"spring", 0, 9999, 6.6), ("Renault", r"zoe q", 0, 9999, 43), ("Renault", r"zoe", 0, 9999, 22),
    ("Renault", r"twingo", 0, 9999, 22), ("Renault", r"kangoo ze *$", 0, 2016, 3.6), ("Renault", r"kangoo maxi ze 33", 0, 2021, 7.4),
    ("smart", r"(fortwo|forfour)(?!.*22 kw)", 0, 2021, 4.6), ("SEAT", r"mii", 0, 9999, 7.2), ("Seat", r"mii", 0, 9999, 7.2),
    ("Skoda", r"citigo", 0, 9999, 7.2), ("Škoda", r"citigo", 0, 9999, 7.2), ("Kia", r"^soul", 0, 2018, 6.6),
    ("Volkswagen", r"e-up|e-golf", 0, 2016, 3.6), ("Volkswagen", r"e-up|e-golf", 2017, 2021, 7.2),
    ("BMW", r"i3", 2016, 9999, 11), ("Opel", r"ampera-e", 0, 9999, 7.4),
]
DC_OPTIE = [("Volkswagen", r"e-up|e-golf"), ("SEAT", r"mii"), ("Seat", r"mii"), ("Dacia", r"spring"), ("BMW", r"^i3"),
            ("Nissan", r"e-nv"), ("Skoda", r"citigo"), ("Škoda", r"citigo")]
# Auto's zonder bruikbare curve, technisch gelijk aan een auto die er wel een heeft
CURVE_VAN = {("Opel", "Corsa-e"): ("Peugeot", "e-208 11 kW-AC"), ("Opel", "Mokka-e"): ("Peugeot", "e-208 11 kW-AC")}


def nabewerken(uit):
    for e in uit:
        naam = (e["m"] + " " + e.get("var", "")).lower().strip()
        for b, rx, j0, j1, kw in AC_FIX:
            if e["b"] == b and j0 <= e["j"] <= j1 and re.search(rx, naam):
                e["ac"], e["ach"] = kw, 1          # ach = AC-vermogen handmatig (modelkennis), niet uit de bron
                break
        if e.get("dc") and "noot" not in e and any(e["b"] == b and re.search(rx, naam) for b, rx in DC_OPTIE):
            e["noot"] = "DC-snelladen was een optie: controleer of de stekker erop zit"
        bron = CURVE_VAN.get((e["b"], e["m"]))
        if bron:
            t = [x for x in uit if x["b"] == bron[0] and (x["m"] + " " + x.get("var", "")).strip().lower() == bron[1].lower() and x.get("c")]
            if t:
                e["c"], e["gem"] = t[0]["c"], t[0]["gem"]
            else:
                print("geen curve gevonden voor", e["b"], e["m"])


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
    if b == "Fiat" and m.startswith("500e") and j < 2020:
        return (None, None, "500e van vóór 2020 (import uit Amerika): kan niet DC-snelladen")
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
            gem, noot, curve = gem_vermogen(dc), None, stappen(dc)
        else:
            kw, poort, noot = c
            curve = stappen(dc) if kw and dc.get("max_power") == kw else None
            gem = gem_vermogen(dc) if curve else round(kw * 0.7, 1) if kw else None
        e = {"b": MERK.get(x["brand"], x["brand"]), "m": x["model"].strip(), "var": (x.get("variant") or "").strip(),
             "j": x["release_year"], "k": k, "dc": kw, "p": poort, "gem": gem,
             "v": x["energy_consumption"].get("average_consumption"), "ac": ac.get("max_power")}
        e.update(FIX.get((x["brand"], e["m"], e["var"]), {}))
        r = x["energy_consumption"].get("range") or x.get("range")
        if r:
            e["r"] = r
        if noot:
            e["noot"] = noot
        if curve and kw:
            e["c"] = curve
        sl = (e["b"], re.sub(r"[^a-z0-9]", "", e["m"].lower() + e["var"].lower()), e["j"], e["k"], e["dc"], e["gem"], e["v"])
        if sl in gezien:
            continue
        gezien.add(sl)
        uit.append({k2: v for k2, v in e.items() if v not in (None, "")})
    for e in AANVULLING:
        e = dict(e, ach=1)
        uit.append(dict(e, gem=round(e["dc"] * 0.7, 1)) if e.get("dc") else dict(e))
    nabewerken(uit)
    uit.sort(key=lambda e: (e["b"], e["m"], e["j"], e["k"]))
    meta = {"bron": "Open EV Data (https://github.com/KilowattApp/open-ev-data), MIT-licentie met naamsvermelding",
            "bron_bijgewerkt": d["meta"]["updated_at"][:10], "aantal": len(uit),
            "velden": {"b": "merk", "m": "model", "var": "variant", "j": "vanaf bouwjaar", "k": "bruikbare accu kWh",
                       "dc": "max DC-laadvermogen kW", "p": "DC-aansluiting", "gem": "gemiddeld DC-vermogen 10-80% kW",
                       "v": "gemiddeld verbruik kWh/100 km", "ac": "max AC-laden kW", "ach": "1 = AC-vermogen handmatig ingevuld uit modelkennis (schatting)", "r": "actieradius km (WLTP)", "noot": "opmerking",
                       "c": "laadcurve: kW per 10%-stap van 10 tot 80% (ontbreekt als de bron geen echte curve heeft)"}}
    (ROOT / "ev_specs.json").write_text(json.dumps({"meta": meta, "auto": uit}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(len(uit), "vermeldingen geschreven")


if __name__ == "__main__":
    main(sys.argv[1])
