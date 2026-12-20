"""Rapportcijfers 'duikauto' en 'campeerauto' per model en bouwjaar. Gegevens: geschiktheid.json. De uitleg op de site volgt deze regels."""
import json, pathlib, re

D = json.load(open(pathlib.Path(__file__).parent / "geschiktheid.json", encoding="utf-8"))
BED_L, BED_B, BED_H = 185, 100, 70          # eis slaapplek (cm); hoogte = ruimte voor matras + liggend mens
MARGE = {"l": 10, "b": 5, "h": 5}           # zo ver mag een geschatte maat eronder zitten voor 'twijfel' in plaats van 'nee'
DUIK = {"hoogte": 50, "rek": 30, "wind": 20}
KAMP = {"slaap": 35, "zit": 15, "keuken": 15, "bed": 10, "stroom": 10, "ombouw": 10, "nacht": 5}
H_DUIK = [(60, 1), (90, 4), (113, 7.5), (135, 9), (150, 10)]      # 113 cm = Kangoo: werkt voor Brendan al
H_ZIT = [(70, 1), (100, 4), (113, 6), (125, 7), (140, 8.5), (180, 10)]
PUNT = {"ja": 10, "ombouw": 8, "beperkt": 5, "twijfel": 4, "nee": 0}
REK = {"ja": 10, "beperkt": 3, "nee": 0}
WIND = 8                                    # geen 10: er is geen automatisch ontvochtigen
MAX_LAAG_DUIK, LAAG_DUIK = 4.0, 100         # onder 100 cm kan een natpak ook dubbelgevouwen niet vrij hangen
MAX_GEEN_BED, MAX_TWIJFEL = 3.0, 4.5
MIN_BEKEND = 60                             # minder dan 60% van het gewicht bekend: geen cijfer
OPBOUW = re.compile(r"koel(?:wagen|auto|vries)|bakwagen|meubelbak|chassis|laadbak|open bak|pick-?up|kipper|low ?loader", re.I)


def lijn(punten, x):
    if x <= punten[0][0]:
        return punten[0][1]
    for (x0, y0), (x1, y1) in zip(punten, punten[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return punten[-1][1]


def slaapplek(g):
    """Uitkomst + uit bron? Een ombouwer die een passend bed levert gaat voor; anders volgt het uit de maten."""
    if g.get("slaap"):
        return g["slaap"]
    uit, bron = "ja", all(g[k].get("b") for k in ("lengte", "breedte", "hoogte"))
    for k, eis, m in (("lengte", BED_L, "l"), ("breedte", BED_B, "b"), ("hoogte", BED_H, "h")):
        v = g[k]["v"]
        v = v[0] if isinstance(v, list) else v
        if v is None:
            return {"v": None}
        if v < eis - (0 if g[k].get("b") else MARGE[m]):
            return {"v": "nee"}
        if v < eis:
            uit = "twijfel"
    return {"v": uit, "b": g["lengte"]["b"]} if bron else {"v": uit}


def cijfer(wegen, punten, bronnen):
    """Gewogen gemiddelde over wat bekend is; ook: welk deel bekend is en welk deel daarvan uit een bron komt."""
    bekend = sum(w for k, w in wegen.items() if punten.get(k) is not None)
    if bekend < MIN_BEKEND:
        return None, bekend, 0
    c = sum(w * punten[k] for k, w in wegen.items() if punten.get(k) is not None) / bekend
    return c, bekend, round(100 * sum(w for k, w in wegen.items() if punten.get(k) is not None and bronnen.get(k)) / bekend)


def beoordeel(m):
    g = dict(m["g"])
    g["slaap"] = slaapplek(g)
    p = {k: PUNT.get(g[k]["v"]) for k in ("bed", "keuken", "stroom", "nacht", "ombouw", "slaap")}
    p["rek"] = REK.get(g["rek"]["v"])
    p["wind"] = WIND if g["wind"]["v"] == "ja" else None
    h = g["hoogte"]["v"]
    p["hoogte"], p["zit"] = (lijn(H_DUIK, h), lijn(H_ZIT, h)) if h else (None, None)
    b = {k: g[k].get("b") for k in g}
    b["zit"] = b["hoogte"]
    uit = {"naam": m["naam"], "van": m["van"], "tot": m["tot"], "g": g}
    c, bek, br = cijfer(DUIK, p, b)
    if c is not None and h:
        if h < LAAG_DUIK and c > MAX_LAAG_DUIK:
            c, uit["duik_max"] = MAX_LAAG_DUIK, MAX_LAAG_DUIK
        uit["duik"], uit["duik_bron"], uit["duik_bekend"] = max(1.0, round(c, 1)), br, bek
    c, bek, br = cijfer(KAMP, p, b)
    if c is not None and g["slaap"]["v"]:                   # slaapplek onbekend = geen cijfer
        mx = {"nee": MAX_GEEN_BED, "twijfel": MAX_TWIJFEL}.get(g["slaap"]["v"])
        if mx and c > mx:
            c, uit["kamp_max"] = mx, mx
        uit["kamp"], uit["kamp_bron"], uit["kamp_bekend"] = max(1.0, round(c, 1)), br, bek
    return uit


MODELLEN = {m["id"]: beoordeel(m) for m in D["modellen"]}


def koppel(a):
    """(id van de modelrij, reden waarom er geen cijfer is) voor een advertentie; de eerste passende rij wint."""
    if OPBOUW.search(a["titel"]):
        return None, "opbouw"
    r = a.get("rdw") or {}
    t = " ".join((a.get("model") or "", a["titel"], r.get("type") or "")).lower()
    try:
        zit = int(r.get("zitplaatsen") or 0)
    except ValueError:
        zit = 0
    vorm = "mpv" if zit >= 4 else "bestel" if zit or a.get("grijs") else "mpv"
    j = a.get("jaar") or 0
    if not zit and j >= 2021 and "partner" in t:            # de personenversie heet sinds 2018 Rifter
        vorm = "bestel"
    for m in D["modellen"]:
        if not (j and m["van"] <= j <= m["tot"]) or (m.get("vorm") and m["vorm"] != vorm):
            continue
        if re.search(m["rx"], t) and not (m.get("niet") and re.search(m["niet"], t)):
            return m["id"], None
    return None, "model"


def regels():
    return {"duik": DUIK, "kamp": KAMP, "bronnen": D["bronnen"], "modellen": MODELLEN}
