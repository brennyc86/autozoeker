#!/usr/bin/env python3
"""Zoekt hoge personen-MPV's (Berlingo, Partner, Kangoo ...) op Marktplaats en AutoScout24,
haalt per kenteken de RDW-gegevens op en schrijft docs/data.json. Alleen standaardbibliotheek."""
import html, json, math, re, time, urllib.request, urllib.error, urllib.parse, datetime, pathlib, sys, unicodedata
import geschiktheid
import reis

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
      "Accept-Language": "nl-NL,nl;q=0.9"}
ROOT = pathlib.Path(__file__).parent
CFG = json.load(open(ROOT / "config.json"))
MAX = CFG["max_prijs"]
# Ruimer zoeken zodat de pagina kan tonen hoe ver auto's buiten het budget zitten
RUIM = CFG.get("ruim_max", 10000)
RUIM_EL = CFG.get("ruim_max_elektrisch", 25000)
EXTRA = CFG.get("extra_per_model", 12)
EXTRA_EL = CFG.get("extra_elektrisch_per_model", 8)
CONTROLE_PER_RUN = 80


def elektrisch(brandstof):
    b = (brandstof or "").lower()
    return "elektr" in b and not any(x in b for x in ("benz", "diesel", "hybr"))


class Extra:
    """Telt per model hoeveel duurdere (buiten MAX) auto's al zijn meegenomen."""
    def __init__(self):
        self.n = self.el = 0

    def toelaten(self, prijs, brandstof):
        if prijs <= MAX:
            return True
        if elektrisch(brandstof):
            if prijs <= RUIM_EL and self.el < EXTRA_EL:
                self.el += 1
                return True
            return False
        if prijs <= RUIM and self.n < EXTRA:
            self.n += 1
            return True
        return False
RDW = "https://opendata.rdw.nl/resource/"
MAANDEN = {m: i + 1 for i, m in enumerate("jan feb mrt apr mei jun jul aug sep okt nov dec".split())}
APK_RE = re.compile(r"apk[^0-9a-z]{0,12}(?:tot|t/m|geldig tot|t\.m\.?)?[^0-9a-z]{0,4}(\d{1,2})[-/. ](\d{1,2}|[a-z]{3,9})[-/. ](\d{2,4})", re.I)
APK_RE2 = re.compile(r"apk[^0-9]{0,15}(\d{1,2})[-/.](\d{4}|\d{2})\b", re.I)
KENTEKEN_RE = re.compile(r"\b(?:kenteken[: ]+)([A-Z0-9]{1,3}[- ]?[A-Z0-9]{2,3}[- ]?[A-Z0-9]{1,3})\b", re.I)
TITEL_VAN = re.compile(r"\b(cargo|express|maxi cargo|van|bestel\w*|l[12]h[12]|600|profit\+?|furgon\w*)\b", re.I)
EXPORT_RE = re.compile(r"export|duits kenteken|duitse kenteken|belgisch|belgische", re.I)


WEG, GEHAALD = set(), set()      # urls die 404/410 gaven; urls die deze run succesvol zijn opgehaald


def haal(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
                GEHAALD.add(url)
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                WEG.add(url)
                return ""
            if i == tries - 1:
                print("FOUT", url[:90], e, file=sys.stderr)
                return ""
            time.sleep(10 if e.code in (403, 429) else 2)
        except Exception as e:
            if i == tries - 1:
                print("FOUT", url[:90], e, file=sys.stderr)
                return ""
            time.sleep(10 if "403" in str(e) or "429" in str(e) else 2)


def apk_uit_tekst(t):
    """Zoek 'APK tot dd-mm-jjjj' in vrije tekst. Geeft YYYY-MM-DD (dag 28 bij alleen maand) of ''."""
    m = APK_RE.search(t or "")
    if m:
        mnd, jr = m.group(2), m.group(3)
        mnd = MAANDEN.get(mnd[:3].lower()) if not mnd.isdigit() else int(mnd)
        jr = int(jr) + (2000 if int(jr) < 100 else 0)
        if mnd and 1 <= mnd <= 12 and 2024 <= jr <= 2032:
            dag = int(m.group(1)) if 1 <= int(m.group(1)) <= 31 else 28
            return f"{jr}-{mnd:02d}-{dag:02d}"
    m = APK_RE2.search(t or "")
    if m and 1 <= int(m.group(1)) <= 12:
        jr = int(m.group(2)) + (2000 if int(m.group(2)) < 100 else 0)
        if 2024 <= jr <= 2032:
            return f"{jr}-{int(m.group(1)):02d}-28"
    return ""


def schoon_kenteken(k):
    k = re.sub(r"[^A-Z0-9]", "", (k or "").upper())
    return k if 5 <= len(k) <= 8 and re.search(r"\d", k) and re.search(r"[A-Z]", k) else ""


def attr(l, key):
    for a in l.get("attributes", []) + l.get("extendedAttributes", []):
        if a["key"] == key:
            return a.get("value", "")
    return ""


def versnelling(s):
    """Normaliseert tekst naar 'automaat', 'handgeschakeld' of ''."""
    t = (s or "").lower()
    if re.search(r"hand ?geschakeld|handbak|schakel ?bak|\bmanual|\bhandmatig", t):
        return "handgeschakeld"
    if re.search(r"automa|\bdsg\b|\btiptronic|\bcvt\b|\bpowershift|\bsemi-?auto|\bs[- ]?tronic|\beasytronic|\bamt\b|\bsequentiel", t):
        return "automaat"
    return ""


def bakken(s):
    """Aantal versnellingen uit tekst ('6 versnellingen', '5-bak', '6 speed'); 1 (= traploos) telt niet."""
    m = re.search(r"\b([2-9])\s*[- ]?(?:versnelling|bak\b|speed|gears?)", (s or "").lower())
    return int(m.group(1)) if m else 0


def heeft_trekhaak(tekst):
    t = (tekst or "").lower()
    return "trekhaak" in t and not re.search(r"(geen|zonder) trekhaak", t)


BTW_EXCL = re.compile(r"excl(?:usief|\.)?\s*(?:21\s*%\s*)?btw|\bex\.?\s*btw|prijs is exclusief|btw niet inbegrepen|\+\s*btw", re.I)
BTW_AFTREK = re.compile(r"btw[- ]?auto|btw (?:aftrekbaar|verrekenbaar)|btw is aftrekbaar|aftrekbaar van de btw|zakelijk(?:e)? (?:rijder|aankoop)", re.I)
BTW_INCL = re.compile(r"incl(?:usief|\.)?\s*(?:21\s*%\s*)?btw|btw inbegrepen", re.I)


def btw_status(label, tekst):
    """'marge' | 'excl' (prijs exclusief BTW) | 'aftrekbaar' (BTW-auto) | 'incl' | '' (onbekend)."""
    l, t = (label or "").lower(), (tekst or "")
    if l:
        if "marge" in l:
            return "marge"
        if "exclusief" in l or "excl" in l:
            return "excl"
        if "aftrekbaar" in l or "verrekenbaar" in l:
            return "aftrekbaar"
        if "incl" in l:
            return "incl"
    if BTW_EXCL.search(t):
        return "excl"
    if re.search(r"\bmarge\b|margeauto|marge-auto", t, re.I):
        return "marge"
    if BTW_AFTREK.search(t):
        return "aftrekbaar"
    if BTW_INCL.search(t):
        return "incl"
    return ""


def grijs_kenteken(tekst, url="", titel=""):
    t = (tekst or "").lower()
    return (bool(TITEL_VAN.search(titel)) or "/bestelauto" in url or "bestelauto" in t or "grijs kenteken" in t
            or "grijskenteken" in t or "bedrijfswagen" in t or "2 zits" in t or "2-zits" in t or "tweezits" in t)


# ---------------------------------------------------------------- Marktplaats
def marktplaats(model):
    """Gewone zoekronde (tot RUIM) plus een aparte ronde voor elektrisch (tot RUIM_EL)."""
    res = {a["id"]: a for a in mp_zoek(model, False)}
    time.sleep(0.7)
    for a in mp_zoek(model, True):
        res.setdefault(a["id"], a)
    return list(res.values())


def mp_zoek(model, elek):
    uit, off, extra = [], 0, Extra()
    trefwoord = [w for w in model["mp"].split() if w not in ("citroen", "peugeot", "opel")]
    while off < 900:                    # de API geeft 30 advertenties per pagina, ook als je om meer vraagt
        q = urllib.parse.urlencode({"query": model["mp"], "l1CategoryId": 91, "limit": 30, "offset": off,
                                    "sortBy": "PRICE", "sortOrder": "INCREASING"})
        if elek:
            q += "&attributesById[]=11756"          # brandstof = Elektrisch
        txt = haal("https://www.marktplaats.nl/lrp/api/search?" + q)
        if not txt:
            break
        ls = json.loads(txt).get("listings", [])
        if not ls:
            break
        for l in ls:
            p = l["priceInfo"].get("priceCents", 0) / 100
            pt = l["priceInfo"].get("priceType", "")
            if p > (RUIM_EL if elek else RUIM):
                continue
            titel = l["title"]
            if not any(w in titel.lower() for w in trefwoord) or re.search(r"gevraagd|gezocht|inkoop|gezocht", titel.lower()):
                continue
            jaar, km = attr(l, "constructionYear"), attr(l, "mileage")
            if not jaar or not km:      # geen auto maar onderdeel/aanbieding
                continue
            if not extra.toelaten(p, attr(l, "fuel")):
                continue
            uit.append(mp_item(l, model["naam"]))
        laatste = ls[-1]["priceInfo"].get("priceCents", 0) / 100
        if laatste > (RUIM_EL if elek else RUIM) or (laatste > MAX and (extra.el >= EXTRA_EL if elek else extra.n >= EXTRA)):
            break
        off += 30
        time.sleep(0.7)
    return uit


def mp_item(l, modelnaam):
    """Eén Marktplaats-zoekresultaat omzetten naar ons formaat."""
    p = l["priceInfo"].get("priceCents", 0) / 100
    pt = l["priceInfo"].get("priceType", "")
    titel = l["title"]
    jaar, km = attr(l, "constructionYear"), attr(l, "mileage")
    opties = " ".join(sum([a.get("values", []) for a in l.get("attributes", [])], []))
    tekst = titel + " " + l.get("description", "") + " " + l.get("categorySpecificDescription", "")
    url = "https://www.marktplaats.nl" + l.get("vipUrl", "")
    kt = KENTEKEN_RE.search(tekst)
    a = {
        "bron": "Marktplaats", "id": "mp-" + l["itemId"], "model": modelnaam, "titel": titel,
        "prijs": round(p), "vraagprijs": round(p),
        "prijs_twijfel": p < 100 or pt in ("SEE_DESCRIPTION", "ON_REQUEST"),
        "prijstype": {"FIXED": "vast", "MIN_BID": "bieden", "FREE": "gratis", "FAST_BID": "bieden",
                      "SEE_DESCRIPTION": "zie omschrijving"}.get(pt, pt.lower()),
        "jaar": int(jaar), "km": int(km), "brandstof": attr(l, "fuel"), "versnelling": versnelling(attr(l, "transmission")), "apk": apk_uit_tekst(tekst), "apk_bron": "tekst" if apk_uit_tekst(tekst) else "",
        "kenteken": schoon_kenteken(kt.group(1)) if kt else "", "trekhaak": heeft_trekhaak(opties + " " + tekst),
        "lat": l["location"].get("latitude"), "lon": l["location"].get("longitude"),
        "plaats": l["location"].get("cityName", ""), "verkoper": l.get("sellerInformation", {}).get("sellerName", ""),
        "type_verkoper": "", "grijs": grijs_kenteken(tekst, url, titel), "marge": "marge" in tekst.lower(),
        "export": bool(EXPORT_RE.search(tekst)), "geplaatst": l.get("date", ""),
        "gereserveerd": bool(l.get("reserved")) or bool(re.search(r"\b(gereserveerd|reserved|verkocht|sold)\b", titel, re.I)),
        "foto": ("https:" + l["imageUrls"][0]) if l.get("imageUrls") else "",
        "url": url, "tekst": re.sub(r"\s+", " ", l.get("description", ""))[:240],
    }
    return extra_velden(a, attr(l, "body"), attr(l, "range"), attr(l, "batteryCapacity"))


def extra_velden(a, carrosserie, radius, kwh):
    """Carrosserie en de actieradius/accu zoals de advertentie ze noemt (alleen opslaan als ze er zijn)."""
    if carrosserie:
        a["carrosserie"] = carrosserie
    r = re.search(r"(\d{2,4})\s*km", radius or "")
    if r and 30 <= int(r.group(1)) <= 1200:
        a["ad_radius"] = int(r.group(1))
    k = re.search(r"(\d{1,3}(?:[.,]\d)?)\s*kwh", kwh or "", re.I)
    if k and 5 <= float(k.group(1).replace(",", ".")) <= 250:
        a["ad_kwh"] = float(k.group(1).replace(",", "."))
    return a


def mp_detail(a, oud):
    """Kenteken en biedingen uit de advertentiepagina. Vaste prijs + bekend kenteken: niet opnieuw ophalen."""
    o = oud.get(a["id"]) or {}
    if o.get("kenteken"):
        a["kenteken"] = o["kenteken"]
    if o.get("geplaatst_op"):
        a["geplaatst_op"] = o["geplaatst_op"]
    if "btw" in o:
        a["btw"] = o["btw"]
    if o.get("versnelling"):
        a["versnelling"] = o["versnelling"]
    if o.get("bakken"):
        a["bakken"] = o["bakken"]
    if "accu_tekst" in o:
        a["accu_tekst"] = o["accu_tekst"]
    if a["id"] not in ACCU_BIJ and a.get("kenteken") and a.get("geplaatst_op") and "btw" in a and o.get("vs_gezocht") and a["prijstype"] != "bieden" and not o.get("biedingen_actief"):
        return
    time.sleep(0.6)
    h = haal(a["url"], tries=3)
    if not h:                           # mislukt: neem eerdere biedingen over
        for k in ("biedingen_actief", "biedingen_aantal", "hoogste_bod", "laatste_bod_datum", "biedingen"):
            if k in o:
                a[k] = o[k]
        if o.get("prijstype") == "hoogste bod" and a["prijs"] < 100:
            a["prijs"], a["prijstype"], a["prijs_twijfel"] = o["prijs"], "hoogste bod", False
        return
    mo = re.search(r'data-collapsable="description">(.*?)</div>', h, re.S)
    if mo and elektrisch(a.get("brandstof")):
        a["accu_tekst"] = accu_uit_tekst(a["titel"] + " | " + html.unescape(mo.group(1)))
    mt = re.search(r'"key":"transmission","label":"[^"]*","value":"([^"]+)"', h) or re.search(r'"vehicleTransmission":"([^"]+)"', h) \
        or re.search(r"Transmissie: <strong>([^<]+)</strong>", h)
    ts = mt.group(1) if mt else ""
    if not a.get("versnelling"):
        a["versnelling"] = versnelling(ts) or versnelling(a.get("titel", "") + " " + a.get("tekst", ""))
    if not a.get("bakken"):
        a["bakken"] = bakken(ts) or bakken(a.get("titel", "") + " " + a.get("tekst", ""))
    a["vs_gezocht"] = True
    mb = re.search(r"<strong>BTW/Marge</strong>: ?([^<]+)", h)
    a["btw"] = btw_status(mb.group(1) if mb else "", a.get("titel", "") + " " + a.get("tekst", ""))
    if a["btw"] == "marge":
        a["marge"] = True
    ms = re.search(r'"since":"(\d{4}-\d\d-\d\dT[^"]+)"', h)
    if ms:
        a["geplaatst_op"] = ms.group(1)       # eerste plaatsing (de lijstdatum verspringt bij opwaarderen)
    m = re.search(r'"licensePlate":"([^"]+)"', h)
    if m and schoon_kenteken(m.group(1)):
        a["kenteken"] = schoon_kenteken(m.group(1))
    i = h.find('"bidsInfo":')
    if i >= 0:
        try:
            info, _ = json.JSONDecoder().raw_decode(h[i + len('"bidsInfo":'):])
        except Exception:
            return
        bieden = []
        for b in info.get("bids", []):
            eur = b["value"] / 100
            if eur <= 50000:            # onzin-biedingen (bijv. €9.999.902) negeren
                bieden.append({"bedrag": round(eur), "datum": b["date"], "naam": (b.get("user") or {}).get("nickname", "")})
        a["biedingen_actief"] = bool(info.get("isBiddingEnabled"))
        a["biedingen_aantal"] = len(info.get("bids", []))
        if bieden:
            top = max(bieden, key=lambda b: (b["bedrag"], b["datum"]))
            a["hoogste_bod"] = top
            a["laatste_bod_datum"] = max(b["datum"] for b in bieden)
            a["biedingen"] = sorted(bieden, key=lambda b: b["datum"], reverse=True)[:40]
            if a["prijs"] < 100:           # vraagprijs ontbreekt: toon het hoogste bod als prijs
                a["prijs"], a["prijstype"], a["prijs_twijfel"] = top["bedrag"], "hoogste bod", False


# ---------------------------------------------------------------- AutoScout24
def autoscout(model):
    """Per merk/model een gewone ronde (goedkoopste eerst) en een elektrische ronde; duurdere auto's beperkt via Extra."""
    res = {}
    for mk, md in [model["as"]] + ([model["as2"]] if model.get("as2") else []):
        for elek in (False, True):
            for a in as_zoek(model, mk, md, elek):
                res.setdefault(a["id"], a)
            time.sleep(0.7)
    extra, uit = Extra(), []
    for a in sorted(res.values(), key=lambda a: a["prijs"]):
        if extra.toelaten(a["prijs"], a["brandstof"]):
            uit.append(a)
    return uit


def as_zoek(model, mk, md, elek):
    uit = []
    for pag in range(1, 8):
        h = haal(f"https://www.autoscout24.nl/lst/{mk}/{md}?atype=C&cy=NL&priceto={RUIM_EL if elek else RUIM}&sort=price&desc=0&page={pag}{'&fuel=E' if elek else ''}")
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', h, re.S)
        if not m:
            break
        pp = json.loads(m.group(1))["props"]["pageProps"]
        for l in pp.get("listings", []):
            if l["location"].get("countryCode") == "NL":
                uit.append(as_item(l, model["naam"]))
        if pag >= pp.get("numberOfPages", 1):
            break
        time.sleep(0.7)
    return uit


def as_item(l, modelnaam):
    """Eén AutoScout24-zoekresultaat omzetten naar ons formaat."""
    v = l["vehicle"]
    det = {d["ariaLabel"]: d["data"] for d in l.get("vehicleDetails", [])}
    km = re.sub(r"\D", "", det.get("Kilometerstand", "") or "0")
    jr = re.search(r"(\d{4})", det.get("Bouwjaar", ""))
    a = {
        "bron": "AutoScout24", "id": "as-" + l["id"], "model": modelnaam,
        "titel": f'{v.get("make") or ""} {v.get("model") or ""} {v.get("modelVersionInput") or ""}'.strip(),
        "prijs": l["price"]["priceRaw"], "vraagprijs": l["price"]["priceRaw"],
        "prijs_twijfel": l["price"]["priceRaw"] < 100, "prijstype": "vast",
        "jaar": int(jr.group(1)) if jr else 0, "km": int(km or 0), "brandstof": v.get("fuel", ""),
        "versnelling": versnelling(v.get("transmission") or det.get("Transmissie", "")),
        "apk": "", "apk_bron": "", "kenteken": "", "trekhaak": False,
        "postcode": (l["location"].get("zip") or "").upper().replace(" ", ""),
        "plaats": l["location"].get("city", "").title(), "verkoper": "",
        "type_verkoper": "handelaar" if l["seller"]["type"] == "Dealer" else "particulier",
        "grijs": bool(TITEL_VAN.search(v.get("modelVersionInput") or "")), "marge": False, "export": False,
        "geplaatst": "", "foto": (l.get("images") or [""])[0],
        "url": "https://www.autoscout24.nl" + l["url"].split("?")[0], "tekst": "",
    }
    return extra_velden(a, "", det.get("actieradius", ""), a["titel"])


def as_detail(a, oud):
    """Detailpagina: omschrijving, carrosserietype, kenteken (verzekeringsoptie) en trekhaak."""
    o = oud.get(a["id"])
    if o and a["id"] not in ACCU_BIJ and o.get("verrijkt") and "kenteken" in o and o.get("geplaatst_op") and "btw" in o and o.get("vs_gezocht"):
        for k in ("versnelling", "bakken", "vs_gezocht", "btw", "apk", "apk_bron", "tekst", "grijs", "marge", "export", "carrosserie", "kenteken", "trekhaak", "geplaatst_op", "accu_tekst"):
            if k in o:
                a[k] = o[k]
        a["verrijkt"] = True
        return
    h = haal(a["url"], tries=2)
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', h, re.S)
    if not m:
        return
    try:
        det = json.loads(m.group(1))["props"]["pageProps"]["listingDetails"]
    except Exception:
        return
    s = json.dumps(det, ensure_ascii=False)
    desc = re.sub(r"<br\s*/?>", " ", det.get("description") or "")
    veh = det.get("vehicle", {})
    if elektrisch(a.get("brandstof")):
        a["accu_tekst"] = accu_uit_tekst(a["titel"] + " | " + html.unescape(desc))
    bt = (veh.get("bodyType") or {}).get("formatted", "") if isinstance(veh.get("bodyType"), dict) else ""
    if not bt:
        mm = re.search(r'"bodyType": ?\{"formatted": ?"([^"]+)"', s)
        bt = mm.group(1) if mm else ""
    a["carrosserie"] = bt
    mgr = re.search(r'"numberOfGears": ?(\d+)', m.group(1)) or re.search(r'"gears": ?(\d+)', m.group(1))
    a["bakken"] = int(mgr.group(1)) if mgr and 2 <= int(mgr.group(1)) <= 9 else bakken(desc + " " + a["titel"])
    a["vs_gezocht"] = True
    if not a.get("versnelling"):
        a["versnelling"] = versnelling(str(veh.get("transmission") or "") + " " + desc + " " + a["titel"])
    mv = re.search(r'"vatLabel": ?"([^"]*)"', m.group(1))
    a["btw"] = btw_status(mv.group(1) if mv else "", desc + " " + a["titel"])
    if not a["btw"] and re.search(r'"vatReportable": ?true', m.group(1)):
        a["btw"] = "aftrekbaar"
    mg = re.search(r'"createdTimestampWithOffset": ?"([^"]+)"', s)
    if mg:
        a["geplaatst_op"] = mg.group(1)
    a["kenteken"] = schoon_kenteken(veh.get("licensePlate") or (det.get("identifier") or {}).get("licensePlate"))
    a["apk"] = apk_uit_tekst(desc)
    a["apk_bron"] = "tekst" if a["apk"] else ""
    a["trekhaak"] = bool(re.search(r'"id": ?"Trekhaak"', s)) or heeft_trekhaak(desc)
    a["tekst"] = re.sub(r"\s+", " ", desc)[:240]
    a["marge"] = "marge" in desc.lower() or a["btw"] == "marge"
    a["export"] = bool(EXPORT_RE.search(desc))
    a["grijs"] = bt.lower() in ("bestelwagen", "bedrijfswagen", "bestelbus") or grijs_kenteken(desc, "", a["titel"])
    a["verrijkt"] = True
    time.sleep(0.4)


# ---------------------------------------------------------------- alle elektrische auto's
EV = CFG.get("elektrisch_alle", {})
EV_MIN, EV_MAX = EV.get("min_prijs", 1000), EV.get("max_prijs", 15000)
EV_PER_BRON = EV.get("max_per_bron", 700)
EV_ROMMEL = re.compile(r"lease ?-?(?:ter )?overname|leaseovername|overname lease|private ?lease|financial ?lease|gevraagd|gezocht|"
                       r"inkoop|e-?step|scooter|golfkar|golf ?car|heftruck|spykstaal|goupil|stint|\bkart\b|\bquad\b|brommobiel|"
                       r"onderdelen|demontage|\bverhuur\b|abonnement|scootmobiel|\b45 ?km|\bami\b|twizy|bir[oò]\b|carver|econelo|"
                       r"aixam|ligier|microcar|estrima|caravan|wohnm|\bregis\b|^overig|tuk-?tuk|per maa(?:nd?)?\b|\bp/m\b|\bp\.m\.|"
                       r"\brocks\b|silence s0|topolino|microlino|jinpeng|linktour|gappy|triple dutch|bontu|mobilize duo|\bpacta\b|\bflinc\b", re.I)
MERK_NAAM = {"mercedes-benz": "Mercedes-Benz", "bmw": "BMW", "mg": "MG", "byd": "BYD", "ds": "DS", "vw": "Volkswagen",
             "citroen": "Citroën", "kia": "Kia", "mini": "MINI", "smart": "smart", "cupra": "Cupra", "jac": "JAC",
             "lynk-co": "Lynk & Co", "xpeng": "XPENG", "gwm": "GWM", "kgm": "KGM", "ssangyong": "SsangYong"}


def modelnaam_ev(merk, model, titel):
    """Camper-modellen houden hun eigen naam; de rest wordt 'Merk Model'."""
    t = titel.lower()
    for m in CFG["modellen"]:
        if all(w in t for w in m["mp"].split() if w not in ("citroen", "peugeot", "opel")):
            return m["naam"]
    if not model or model.lower().startswith(("overige", "none")):
        w = titel.split()
        model = w[1] if len(w) > 1 and w[0].lower() == merk.lower() else (w[0] if w else "")
    return f"{merk} {model}".strip()


def mp_alle_ev():
    """Alle elektrische auto's op Marktplaats (ook bestelauto's), goedkoopste eerst, tot EV_MAX en EV_PER_BRON."""
    uit, off, ids = [], 0, set()
    while off < 3000 and len(uit) < EV_PER_BRON:
        q = urllib.parse.urlencode({"l1CategoryId": 91, "limit": 30, "offset": off, "sortBy": "PRICE", "sortOrder": "INCREASING"})
        q += f"&attributesById[]=11756&attributeRanges[]=PriceCents:{EV_MIN * 100}:{EV_MAX * 100}"
        txt = haal("https://www.marktplaats.nl/lrp/api/search?" + q)
        ls = json.loads(txt).get("listings", []) if txt else []
        for l in ls:
            titel = l["title"]
            if l["itemId"] in ids or EV_ROMMEL.search(titel + " " + attr(l, "model")) or not attr(l, "constructionYear") or not attr(l, "mileage"):
                continue
            ids.add(l["itemId"])
            slug = (re.match(r"/v/auto-s/([^/]+)/", l.get("vipUrl", "")) or [None, ""])[1]
            merk = attr(l, "brand") or ("" if slug in ("bestelauto-s", "overige-auto-s", "oldtimers") else slug)
            merk = MERK_NAAM.get(merk.lower(), merk.replace("-", " ").title()) if merk else (titel.split() or [""])[0].title()
            a = mp_item(l, modelnaam_ev(merk, attr(l, "model"), titel))
            a["merk"], a["ronde"] = merk, "ev"
            if slug == "bestelauto-s":
                a["soort"] = "bus"
            uit.append(a)
            if len(uit) >= EV_PER_BRON:
                break
        if not ls:
            break
        off += 30
        time.sleep(0.7)
    return uit


def as_alle_ev():
    """Alle elektrische auto's (atype C) en bedrijfsbusjes (atype X) op AutoScout24 in NL. AutoScout toont per zoekvraag
    hooguit 20 pagina's; daarom wordt een te grote prijsband in tweeën gesplitst."""
    uit = {}

    def band(atype, lo, hi, diepte=0):
        basis = f"https://www.autoscout24.nl/lst?atype={atype}&cy=NL&fuel=E&pricefrom={lo}&priceto={hi}&sort=price&desc=0"
        for pag in range(1, 21):
            if len(uit) >= EV_PER_BRON:
                return
            h = haal(basis + f"&page={pag}")
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', h, re.S)
            if not m:
                return
            pp = json.loads(m.group(1))["props"]["pageProps"]
            if pag == 1 and pp.get("numberOfResults", 0) > 380 and hi - lo > 400 and diepte < 6:
                mid = (lo + hi) // 2
                time.sleep(0.7)
                band(atype, lo, mid, diepte + 1)
                band(atype, mid + 1, hi, diepte + 1)
                return
            for l in pp.get("listings", []):
                v = l["vehicle"]
                merk, mdl = v.get("make") or "", v.get("model") or ""
                titel = f'{merk} {mdl} {v.get("modelVersionInput") or ""}'
                if l["location"].get("countryCode") != "NL" or len(uit) >= EV_PER_BRON or EV_ROMMEL.search(titel):
                    continue
                a = as_item(l, modelnaam_ev(merk, mdl, titel))
                a["merk"], a["ronde"] = merk, "ev"
                if atype == "X":
                    a["soort"] = "bus"
                uit.setdefault(a["id"], a)
            if pag >= pp.get("numberOfPages", 1):
                return
            time.sleep(0.7)

    for atype in ("X", "C"):            # eerst de (weinige) bedrijfsbusjes, dan de personenauto's
        band(atype, EV_MIN, EV_MAX)
    return list(uit.values())


def alle_ev():
    res = {}
    if not EV.get("aan", True):
        return res
    for naam, fn in (("Marktplaats", mp_alle_ev), ("AutoScout24", as_alle_ev)):
        try:
            res[naam] = fn()
        except Exception as e:
            print("FOUT alle elektrische", naam, e, file=sys.stderr)
            res[naam] = []
    return res


BUS_RE = re.compile(r"berlingo|partner|rifter|kangoo|caddy|combo|dobl[oò]|nv ?200|townstar|citan|proace|vivaro|expert|jumpy|"
                    r"spacetourer|traveller|tourneo|transit|vito\b|eqv|sprinter|crafter|transporter|multivan|caravelle|california|"
                    r"id\.? ?buzz|\bmaster\b|trafic|movano|ducato|boxer|jumper|\bdaily\b|deliver|scudo|ulysse|talento|primastar|"
                    r"interstar|\btge\b|staria|zafira life|\bnv ?[34]00|bestel|kastenwagen|\bvan\b|l[1-4]h[1-3]|kipper|koelwagen|"
                    r"farizon|maxus|\bev ?[389]0\b|cargo", re.I)


def soort(a):
    """'bus' (bestel-/MPV-busje, groot of klein) of 'personenauto'."""
    if a.get("soort") == "bus" or a.get("grijs") or BUS_RE.search(a.get("model", "") + " " + a.get("titel", "")):
        return "bus"
    if re.search(r"bestel|bus\b|mpv", a.get("carrosserie", ""), re.I) and not re.search(r"multi ?purpose|mpv", a.get("carrosserie", ""), re.I):
        return "bus"
    return "personenauto"


# ---------------------------------------------------------------- accu, actieradius en snelladen
def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


MERK_ALIAS = {"mercedes": "mercedesbenz", "vw": "volkswagen", "opelvauxhall": "opel", "dsautomobiles": "ds", "skoda": "skoda"}
# Modellen zonder eigen vermelding: gegevens van het (technisch gelijke) tweelingmodel gebruiken
TWEELING = [("opel", r"combo", "peugeot", "epartner"), ("fiat", r"dobl", "peugeot", "epartner"),
            ("opel", r"vivaro|zafira", "peugeot", "eexpert"), ("fiat", r"scudo|ulysse", "peugeot", "eexpert"),
            ("citroen", r"berlingo", "citroen", "eberlingo"), ("peugeot", r"rifter", "peugeot", "erifter"),
            ("toyota", r"proace ?city", "toyota", "proacecity"), ("citroen", r"spacetourer", "citroen", "ejumpy"),
            ("peugeot", r"traveller", "peugeot", "etraveller"), ("mercedesbenz", r"vito", "mercedesbenz", "evito"),
            ("nissan", r"nv ?200", "nissan", "env200"), ("kia", r"niro", "kia", "eniro"), ("kia", r"soul", "kia", "esoul"),
            ("mg", r"\bzs\b", "mg", "zsev"), ("mercedesbenz", r"\bb[ -]?(?:250|klasse|electric)", "mercedesbenz", "b250e")]
VERBRUIK_OPSLAG = 1.25          # snelweg (± 120 km/u) t.o.v. WLTP-/gemiddeld verbruik
LAAD_MIN = 5                    # minuten snelladen


def merk_key(s):
    k = norm(s)
    return MERK_ALIAS.get(k, k)


def familie(m):
    """'IONIQ 5' -> 'ioniq5', 'Leaf' -> 'leaf', 'Kangoo Maxi ZE 33' -> 'kangoo', 'ID. Buzz' -> 'idbuzz'."""
    t = m.lower().split()
    f = norm(t[0]) if t else ""
    if len(t) > 1 and (re.fullmatch(r"\d{1,3}|[a-z0-9]", t[1]) or len(f) < 3):
        f += norm(t[1])
    return f


def tokens(s):
    s = re.sub(r"(\d+)\s+(ah|kwh)\b", r"\1\2", (s or "").lower())
    return {t for t in re.findall(r"[a-z0-9+]+", s) if len(t) > 1}


def specs_laden():
    try:
        d = json.load(open(ROOT / "ev_specs.json", encoding="utf-8"))
    except Exception:
        return {}
    idx = {}
    for e in d["auto"]:
        rest = " ".join(e["m"].split()[1:]) + " " + e.get("var", "")
        e["_hint"] = {t for t in tokens(rest) if not re.fullmatch(r"\d+(?:kwh)?|kwh|kw|ac|dc|electric|elektrisch|ev", t)}
        idx.setdefault(merk_key(e["b"]), {}).setdefault(familie(e["m"]), []).append(e)
    return idx


SPECS = specs_laden()


def getal(x):
    try:
        return float(x)
    except Exception:
        return None


def zoek_specs(a, kwh_hint):
    """Kandidaat-vermeldingen uit ev_specs.json voor deze advertentie (zelfde merk + modelfamilie, passend bouwjaar)."""
    mk = merk_key(a.get("merk") or (a.get("rdw") or {}).get("merk") or (a["titel"].split() or [""])[0])
    tekst = a.get("model", "") + " " + a["titel"] + " " + (a.get("rdw") or {}).get("type", "")
    fams = SPECS.get(mk, {})
    delen = [w for w in re.split(r"[\s|/,;:()*]+", tekst) if w]
    starts = {norm("".join(delen[i:i + 4])) for i in range(len(delen))}      # familie moet aan het begin van een woord staan
    hit = [f for f in fams if f and any(st.startswith(f) for st in starts)]
    if not hit:     # elektrische versie zonder 'e' in de naam: 'Golf' -> e-Golf, '208' -> e-208, 'Corsa' -> Corsa-e, '500' -> 500e
        kaal = lambda f: f[1:] if f.startswith("e") else f[:-1] if f.endswith("e") else ""
        hit = [f for f in fams if len(kaal(f)) >= 3 and any(st.startswith(kaal(f)) for st in starts)]
    cands, via = [], ""
    if hit:
        cands = fams[max(hit, key=len)]
    else:
        for b, rx, tb, tf in TWEELING:
            if b == mk and re.search(rx, tekst, re.I) and SPECS.get(tb, {}).get(tf):
                cands, via = SPECS[tb][tf], tb
                break
    if not cands:
        return [], ""
    j = a.get("jaar") or 0
    c = [e for e in cands if not j or e["j"] <= j + 1] or cands
    if j:
        c = [e for e in c if e["j"] >= j - 6] or c
    if kwh_hint:
        d = lambda e: min(abs(e["k"] - kwh_hint), abs(e["k"] - 0.92 * kwh_hint))
        tol = max(4, kwh_hint * 0.15)
        if min(map(d, c)) > tol and min(map(d, cands)) <= tol:     # bouwjaar in de bron wijkt af: accugrootte weegt zwaarder
            c = cands
        dmin = min(map(d, c))
        if dmin <= tol:
            c = [e for e in c if d(e) <= dmin + 2]
    tk = tokens(tekst)
    score = {id(e): len(e["_hint"] & tk) for e in c}
    if max(score.values()) > 0:
        c = [e for e in c if score[id(e)] == max(score.values())]
    return c, via


def bereik(xs, nd=0):
    xs = [x for x in xs if x is not None]
    if not xs:
        return None
    lo, hi = round(min(xs), nd), round(max(xs), nd)
    return [int(lo) if nd == 0 else lo, int(hi) if nd == 0 else hi]


# Laadcurve als de bron er geen heeft: deel van het maximum per 10%-stap van 10 tot 80% (samen ± 70% van het maximum)
CURVE_STD = [0.85, 0.85, 0.80, 0.75, 0.65, 0.60, 0.50]
AC_RENDEMENT = 0.9              # bij gewoon laden (AC) gaat ± 10% verloren in de lader van de auto
PAUZE_KM = 120                  # zoveel km wil Brendan er bij een koffiestop bij hebben


def curve(e):
    return e.get("c") or [round(f * e["dc"], 1) for f in CURVE_STD]


def laadstop(e, sw, km):
    """Snelladen vanaf 10%: minuten voor `km` snelweg-km erbij; None als dat niet past tussen 10 en 80%."""
    nodig, t = km * sw, 0.0
    for p in curve(e):
        stap = 0.1 * e["k"]
        if nodig <= stap:
            return t + nodig / p * 60
        nodig -= stap
        t += stap / p * 60
    return None


def piek_kw(e):
    """Gemiddeld vermogen in het snelle deel: van 10 tot 50% accu."""
    c = curve(e)[:4]
    return 4 / sum(1 / p for p in c)


def ev_info(a):
    """Accu, laadvermogen, actieradius en bijgeladen km per 5 minuten (snelladen én gewoon laden) voor een elektrische auto."""
    r = a.get("rdw") or {}
    wl_km, wl_wh = getal(r.get("wltp_km")), getal(r.get("wltp_wh"))
    ne_km, ne_wh = getal(r.get("nedc_km")), getal(r.get("nedc_wh"))
    m = re.search(r"(\d{2,3}(?:[.,]\d)?)\s*kwh", a["titel"], re.I)
    kwh_hint = float(m.group(1).replace(",", ".")) if m else a.get("ad_kwh")
    if not kwh_hint and (wl_km and wl_wh or ne_km and ne_wh):          # accu afleiden uit RDW-actieradius x verbruik
        kwh_hint = round((wl_km * wl_wh if wl_km and wl_wh else ne_km * ne_wh) / 1000 / 1.18, 1)
    cands, via = zoek_specs(a, kwh_hint)
    uniek = {}
    for e in cands:
        uniek.setdefault((e["k"], e.get("dc"), e.get("gem")), e)
    c = list(uniek.values())
    ev = {}
    if wl_wh:
        verbruik, ev["verbruik_bron"] = wl_wh / 10, "RDW (WLTP)"
    elif c and all(e.get("v") for e in c):
        verbruik, ev["verbruik_bron"] = sum(e["v"] for e in c) / len(c), "Open EV Data (gemiddeld)"
    elif ne_wh:
        verbruik, ev["verbruik_bron"] = ne_wh / 10, "RDW (NEDC)"
    else:
        verbruik = None
    if verbruik:
        ev["verbruik"] = round(verbruik, 1)
    rs = [e["r"] for e in c if e.get("r")]
    if wl_km:
        ev["radius"], ev["radius_bron"] = int(wl_km), "RDW (WLTP)"
    elif rs and len(rs) == len(c):
        ev["radius"], ev["radius_bron"] = bereik(rs), "Open EV Data (WLTP)"
    elif ne_km:
        ev["radius"], ev["radius_bron"] = int(ne_km), "RDW (NEDC, oude norm: optimistisch)"
    elif a.get("ad_radius"):
        ev["radius"], ev["radius_bron"] = a["ad_radius"], "advertentie"
    elif c and verbruik:
        ev["radius"], ev["radius_bron"] = bereik([e["k"] / verbruik * 100 for e in c]), "berekend (accu ÷ verbruik)"
    if c:
        ev["accu"] = bereik([e["k"] for e in c], 1)
        ev["zeker"] = len(c) == 1
        ev["spec"] = sorted({f'{e["b"]} {e["m"]} {e.get("var", "")}'.strip() + f' (vanaf {e["j"]})' for e in c})[:4]
        if via:
            ev["tweeling"] = True
        noot = {e.get("noot") for e in c if e.get("noot")}
        if noot:
            ev["noot"] = "; ".join(sorted(noot))
        dc = [e for e in c if e.get("dc")]
        if dc:
            ev["dc"] = bereik([e["dc"] for e in dc])
            ev["poort"] = "/".join(sorted({e["p"] for e in dc if e.get("p")}))
            ev["gem"] = bereik([e["gem"] for e in dc])
        if len(dc) < len(c):
            ev["geen_dc"] = "deels" if dc else True
        if dc:
            ev["curve"] = "bron" if all(e.get("c") for e in dc) else "deels" if any(e.get("c") for e in dc) else "standaard"
            ev["snel_kw"] = bereik([piek_kw(e) for e in dc])
            ev["pct5"] = bereik([piek_kw(e) * LAAD_MIN / 60 / e["k"] * 100 for e in dc])
        ac_e = [e for e in cands if e.get("ac") and any(abs(e["k"] - x["k"]) < 0.1 for x in c)]
        ac = [e["ac"] for e in ac_e]
        if ac:
            ev["ac"] = bereik(ac, 1)
            hand = [bool(e.get("ach")) for e in ac_e]               # handmatig ingevuld uit modelkennis?
            ev["ac_bron"] = "schatting" if all(hand) else "deels" if any(hand) else "bron"
        if verbruik:
            sw = verbruik * VERBRUIK_OPSLAG / 100                       # kWh per km op de snelweg
            ev["snelweg_verbruik"] = round(sw * 100, 1)
            ev["snelweg_radius"] = bereik([0.9 * e["k"] / sw for e in c])
            if dc:
                ev["km5"] = bereik([piek_kw(e) * LAAD_MIN / 60 / sw for e in dc])
                mn = [laadstop(e, sw, PAUZE_KM) for e in dc]
                if None not in mn:
                    ev["min120"] = bereik(mn)
                else:                                                   # accu te klein: toon wat 10 -> 80% oplevert
                    ev["stop80"] = {"km": bereik([0.7 * e["k"] / sw for e in dc]),
                                    "min": bereik([sum(0.1 * e["k"] / p * 60 for p in curve(e)) for e in dc])}
                    if any(x is not None for x in mn):
                        ev["min120_soms"] = bereik(mn)
            if ac:
                ev["km5_ac"] = bereik([x * AC_RENDEMENT * LAAD_MIN / 60 / sw for x in ac], 1)
                ev["uur120_ac"] = bereik([PAUZE_KM * sw / (x * AC_RENDEMENT) for x in ac], 1)
            ev["km5_stop"] = round(2.3 * AC_RENDEMENT * LAAD_MIN / 60 / sw, 1)      # gewoon stopcontact, 10 A
            ev["reis"] = reis.reken(c, sw, curve, lambda e: e.get("ac") or next((x["ac"] for x in ac_e if abs(x["k"] - e["k"]) < 0.1), None))
            if not ev["reis"]:
                del ev["reis"]
    elif kwh_hint and m or a.get("ad_kwh"):
        ev["accu"], ev["accu_bron"] = [kwh_hint or a["ad_kwh"]] * 2, "advertentie"
    return ev or None


# ---------------------------------------------------------------- wat zegt de advertentie over de accu?
ACCU_BIJ = set()                # advertenties waarvan we deze run alsnog de volledige tekst lezen
ACCU_PER_RUN = EV.get("accu_teksten_per_run", 250)
GOEDKOOP_VAST = EV.get("goedkoop_onder", 3500)          # hieronder is een elektrische auto altijd opvallend goedkoop
GOEDKOOP_DEEL = EV.get("goedkoop_deel_van_mediaan", 0.7)
_AC = r"(?:accu(?:pakket)?|batterij(?:pakket)?|battery)"
ACCU_GEEN_HUUR = re.compile(rf"geen (?:[a-z]+ ){{0,2}}(?:{_AC}[- ]?huur|huur[- ]?{_AC}|huur)|niet (?:in )?huur|geen {_AC} ?huur", re.I)
ACCU_HUUR = re.compile(rf"huur[- ]?{_AC}|{_AC}[- ]?huur|{_AC} (?:is |wordt |in |op )*(?:de )?(?:ge)?huur|{_AC} (?:te )?huren|huur (?:van )?(?:de )?{_AC}|"
                       rf"\b(?:ex|excl|exclusief|zonder)\.? ?(?:de )?{_AC}|battery (?:lease|rental)", re.I)
ACCU_KOOP = re.compile(rf"koop[- ]?{_AC}|eigen {_AC}|{_AC} (?:is )?(?:in )?(?:eigendom|gekocht|afgekocht|van (?:mij|ons|de auto))|\b(?:incl|inclusief|met)\.? ?(?:de )?{_AC}(?!\w)|"
                       rf"gekochte {_AC}|{_AC}[- ]?koop", re.I)
_PCT = r"(\d{2,3}(?:[.,]\d+)?)(?![\d.,]*\d|\s*km)"
ACCU_SOH = re.compile(rf"(?:\bsoh\b|state of health|{_AC}[- ]?(?:conditie|gezondheid|capaciteit|status))[^0-9%]{{0,25}}{_PCT}\s*%?|"
                      rf"(\d{{2,3}}(?:[.,]\d+)?)\s*%\s*(?:\bsoh\b|state of health|{_AC}[- ]?(?:conditie|gezondheid|capaciteit))", re.I)
ACCU_DEFECT = re.compile(rf"{_AC}[^.!|]{{0,25}}(?:defect|kapot|versleten|niet goed|storing|is slecht|moet vervangen)|(?:defecte|kapotte|slechte|versleten) {_AC}|"
                         r"elektrische storing aan|laadt niet|actie ?radius (?:is )?(?:zeer |erg )?beperkt|opladen\s*=?\s*(?:is )?niet goed|laadprobleem", re.I)
ACCU_GOED = re.compile(rf"{_AC}[- ]?(?:test|check|rapport|garantie|certificaat)|garantie op (?:de )?{_AC}|{_AC}[^.!|]{{0,25}}(?:goede staat|prima|top ?conditie|vervangen|nieuw)|"
                       rf"nieuwe? {_AC}|aviloo|bars? (?:over|vol)|\d+ (?:van de )?\d* ?(?:accu)?(?:blokjes|streepjes|bars)", re.I)
HUUR_MOGELIJK = re.compile(r"\bzoe\b|zoë|kangoo|fluence|twingo|\bsmart\b.*\b(?:ed|electric drive)\b", re.I)


def accu_uit_tekst(t):
    """Zoekt in (volledige) advertentietekst wat er over de accu staat. Leeg = niets gevonden."""
    t = re.sub(r"<[^>]+>|\s+", " ", t or "")
    uit, plek = {}, None
    for naam, rx in (("defect", ACCU_DEFECT), ("goed", ACCU_GOED)):
        m = rx.search(t)
        if m:
            uit[naam], plek = True, plek or m
    g, h, k = ACCU_GEEN_HUUR.search(t), ACCU_HUUR.search(ACCU_GEEN_HUUR.sub(" ", t)), ACCU_KOOP.search(t)
    if h and not g:
        uit["bezit"], plek = "beide" if k else "huur", plek or h
    elif g or k:
        uit["bezit"], plek = "koop", plek or g or k
    for m in ACCU_SOH.finditer(t):
        v = float((m.group(1) or m.group(2)).replace(",", "."))
        if 30 <= v <= 100:
            uit["soh"], plek = round(v), plek or m
            break
    if plek:
        uit["zin"] = t[max(0, plek.start() - 40):plek.end() + 60].strip()[:170]
    return uit


def accu_oordeel(lijst):
    """Waarschuwingen over de accu. Opvallend goedkoop = onder een vast bedrag of ver onder de mediaan van hetzelfde model."""
    groep = {}
    ev = [a for a in lijst if a.get("ev")]
    sl = lambda a: (a["model"].lower(), round((a["ev"].get("accu") or [0])[0] / 8))
    for a in ev:
        if a["prijs"] >= EV_MIN and a.get("online", True):
            groep.setdefault(sl(a), []).append(a["prijs"])
    for a in ev:
        info = dict(a.get("accu_tekst") or {})
        for k, v in accu_uit_tekst(a["titel"] + " | " + a.get("tekst", "")).items():
            info.setdefault(k, v)
        ps = sorted(groep.get(sl(a), []))
        med = ps[len(ps) // 2] if len(ps) >= 5 else None
        w = {k: info[k] for k in ("bezit", "soh", "defect", "goed", "zin") if k in info}
        if 100 <= a["prijs"] < GOEDKOOP_VAST or med and 100 <= a["prijs"] < GOEDKOOP_DEEL * med:
            w["goedkoop"] = True
            if med and a["prijs"] < med:
                w["mediaan"] = med
        if "bezit" not in info and HUUR_MOGELIJK.search(a["model"] + " " + a["titel"]) and (a.get("jaar") or 0) <= 2020:
            w["huur_mogelijk"] = True
        w["volledig"] = "accu_tekst" in a                # False: alleen titel en begin van de tekst gelezen
        a["accu_info"] = w


# ---------------------------------------------------------------- RDW
def rdw_json(dataset, where, select=""):
    q = {"$where": where, "$limit": 5000}
    if select:
        q["$select"] = select
    t = haal(RDW + dataset + ".json?" + urllib.parse.urlencode(q))
    try:
        return json.loads(t) if t else []
    except Exception:
        return []


def datum(s):
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) >= 8 and s[:8].isdigit() else ""


def rdw_ophalen(kentekens):
    uit, gebreken_namen = {}, {}
    kl = sorted(kentekens)
    for i in range(0, len(kl), 40):
        deel = kl[i:i + 40]
        w = "kenteken in(" + ",".join(f"'{k}'" for k in deel) + ")"
        for r in rdw_json("m9d7-ebf2", w):
            uit[r["kenteken"]] = {
                "voertuigsoort": r.get("voertuigsoort", ""), "inrichting": r.get("inrichting", ""),
                "merk": r.get("merk", ""), "type": r.get("handelsbenaming", ""),
                "apk": r.get("vervaldatum_apk_dt", "")[:10], "verzekerd": r.get("wam_verzekerd", ""),
                "tenaam": datum(r.get("datum_tenaamstelling")), "nl_sinds": datum(r.get("datum_eerste_tenaamstelling_in_nederland")),
                "eerste_toelating": datum(r.get("datum_eerste_toelating")), "zitplaatsen": r.get("aantal_zitplaatsen", ""),
                "massa_rijklaar": r.get("massa_rijklaar", ""), "trek_geremd": r.get("maximum_trekken_massa_geremd", ""),
                "trek_ongeremd": r.get("maximum_massa_trekken_ongeremd", ""), "cilinderinhoud": r.get("cilinderinhoud", ""),
                "tellerstand": r.get("tellerstandoordeel", ""), "terugroep": r.get("openstaande_terugroepactie_indicator", ""),
                "export": r.get("export_indicator", ""), "wok": r.get("wacht_op_keuren", ""),
                "tenaamstellen": r.get("tenaamstellen_mogelijk", ""), "taxi": r.get("taxi_indicator", ""),
                "zuinigheid": r.get("zuinigheidsclassificatie", ""), "kleur": r.get("eerste_kleur", ""),
            }
        for r in rdw_json("8ys7-d773", w):
            if r.get("brandstof_volgnummer") == "1" and r["kenteken"] in uit:
                uit[r["kenteken"]]["brandstof"] = r.get("brandstof_omschrijving", "")
                uit[r["kenteken"]]["euro"] = r.get("uitlaatemissieniveau", "")
                for k, veld in (("wltp_km", "actie_radius_enkel_elektrisch_wltp"), ("wltp_wh", "elektrisch_verbruik_enkel_elektrisch_wltp"),
                                ("nedc_km", "actieradius"), ("nedc_wh", "elektriciteitsverbruik_volledig_elektrisch")):
                    if r.get(veld) and getal(r[veld]):
                        uit[r["kenteken"]][k] = r[veld]
                if not r.get("actie_radius_enkel_elektrisch_wltp") and r.get("elektrisch_verbruik_enkel_elektrisch_wltp") and r.get("actieradius_extern_oplaadbaar"):
                    uit[r["kenteken"]]["wltp_km"] = r["actieradius_extern_oplaadbaar"]
        per = {}
        for r in rdw_json("a34c-vvps", w):
            per.setdefault(r["kenteken"], []).append(r)
        for k, rs in per.items():
            if k not in uit:
                continue
            laatste = max(r["meld_datum_door_keuringsinstantie"] for r in rs)
            uit[k]["laatste_keuring"] = datum(laatste)
            ids = [r["gebrek_identificatie"] for r in rs if r["meld_datum_door_keuringsinstantie"] == laatste]
            uit[k]["gebreken_ids"] = ids
    alle_ids = {g for v in uit.values() for g in v.get("gebreken_ids", [])}
    if alle_ids:
        for r in rdw_json("hx2c-gt7k", "gebrek_identificatie in(" + ",".join(f"'{g}'" for g in sorted(alle_ids)) + ")"):
            gebreken_namen[r["gebrek_identificatie"]] = r.get("gebrek_omschrijving", "")
    for v in uit.values():
        v["gebreken"] = [gebreken_namen.get(g, "gebrek " + g) for g in v.pop("gebreken_ids", [])]
    return uit


def pas_rdw_toe(a, r):
    a["rdw"] = r
    if r["apk"]:
        a["apk"], a["apk_bron"] = r["apk"], "RDW"
    # gele kentekens = personenauto; alles anders is (grijs) bedrijfs-/bestelauto
    a["grijs"] = r["voertuigsoort"] != "Personenauto"
    a["export"] = a["export"] or r["export"] == "Ja"


# ---------------------------------------------------------------- afstand
GEO_PAD = ROOT / "docs" / "geocache.json"


def geocode(zoek, cache):
    """Postcode of plaatsnaam -> [lat, lon] via PDOK (gratis, geen sleutel). Resultaat wordt gecachet."""
    if zoek in cache:
        return cache[zoek]
    is_pc = re.fullmatch(r"\d{4}[A-Z]{2}", zoek)
    q = urllib.parse.urlencode({"q": ("postcode:" + zoek) if is_pc else zoek, "fl": "centroide_ll", "rows": 1,
                                "fq": "type:postcode" if is_pc else "type:woonplaats"})
    t = haal("https://api.pdok.nl/bzk/locatieserver/search/v3_1/free?" + q, tries=2)
    try:
        m = re.search(r"POINT\(([\d.]+) ([\d.]+)\)", t)
        cache[zoek] = [float(m.group(2)), float(m.group(1))] if m else None
    except Exception:
        cache[zoek] = None
    return cache[zoek]


def hemelsbreed(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    x = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(x))


def bereken_afstanden(lijst):
    thuis = CFG.get("thuis")
    if not thuis:
        return
    try:
        cache = json.load(open(GEO_PAD))
    except Exception:
        cache = {}
    for a in lijst:
        punt = None
        if a.get("lat") and a.get("lon"):
            punt = [a["lat"], a["lon"]]
        elif a.get("postcode"):
            punt = geocode(a["postcode"], cache)
        if not punt and a.get("plaats"):
            punt = geocode(a["plaats"], cache)
        if punt:
            a["afstand_km"] = round(hemelsbreed([thuis["lat"], thuis["lon"]], punt))
    GEO_PAD.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")


# ---------------------------------------------------------------- historie
def nu_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="minutes")


def probe(a):
    """Staat de advertentie nog online? 'online' / 'weg' / '?' (onbekend, bijv. geblokkeerd)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(a["url"], headers=UA), timeout=25) as r:
            body = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return "weg" if e.code in (404, 410) else "?"
    except Exception:
        return "?"
    return "online" if a["id"].split("-", 1)[1] in body else "weg"


def likes_laden():
    try:
        v = json.load(open(ROOT / "docs" / "likes.json"))
        return {k for k, x in v.items() if x.get("v") == "like"}
    except Exception:
        return set()


def sleutel(a):
    return a.get("kenteken") or a["id"]


BEWAAR_DAGEN = 30        # niet-gelikete offline auto's bewaren we zo lang
DETAIL_NIEUW_MAX = CFG.get("elektrisch_alle", {}).get("nieuwe_details_per_run", 300)
PROBES_OUD_MAX = 120     # zoveel verdwenen advertenties per run nacontroleren


def verrijk(a):
    """Alles wat uit de opgehaalde gegevens wordt afgeleid."""
    a["soort"] = soort(a)
    if elektrisch((a.get("rdw") or {}).get("brandstof") or a.get("brandstof")):
        a["ev"] = ev_info(a)
        a["gid"], a["g_geen"] = geschiktheid.koppel(a)          # rij in geschiktheid.json, of waarom er geen cijfer is


def kop():
    """Extra kopgegevens voor data.json."""
    return {"geschikt": geschiktheid.regels(), "reis": reis.regels()}


def main():
    pad = ROOT / "docs" / "data.json"
    oud = {}
    if pad.exists():
        try:
            oud = {a["id"]: a for a in json.load(open(pad))["auto"]}
        except Exception:
            pass
    nu = nu_iso()
    likes = likes_laden()
    alle, bronstatus = {}, {}
    for model in CFG["modellen"]:
        for naam, fn in (("Marktplaats", marktplaats), ("AutoScout24", autoscout)):
            try:
                res = fn(model)
                bronstatus[naam] = bronstatus.get(naam, 0) + len(res)
                for a in res:
                    alle[a["id"]] = a
            except Exception as e:
                print("FOUT", naam, model["naam"], e, file=sys.stderr)
                bronstatus.setdefault(naam, 0)
    for naam, res in alle_ev().items():          # alle elektrische auto's (personenauto's en busjes)
        bronstatus[naam] = bronstatus.get(naam, 0) + len(res)
        for a in res:
            if a["id"] in alle:
                alle[a["id"]]["merk"] = a["merk"]
            else:
                alle[a["id"]] = a
    for i in [i for i, a in alle.items() if re.search(r"te koop gevraagd|alles aanbieden", a["titel"], re.I)]:
        del alle[i]                     # opkopers, geen auto's
    lijst = list(alle.values())
    overgeslagen, nieuw_detail = set(), 0
    # bekende elektrische auto's waarvan we de volledige tekst nog niet op accu-informatie lazen: goedkoopste eerst
    ACCU_BIJ.update(a["id"] for a in sorted((a for a in lijst if a["id"] in oud and "accu_tekst" not in oud[a["id"]] and elektrisch(a.get("brandstof"))),
                                           key=lambda a: a["prijs"])[:ACCU_PER_RUN])
    for a in lijst:                     # serieel en rustig: Marktplaats blokkeert snelle verzoeken
        o = oud.get(a["id"]) or {}
        if a["id"] not in oud or not (o.get("vs_gezocht") and "btw" in o):
            nieuw_detail += 1
            if nieuw_detail > DETAIL_NIEUW_MAX:     # te veel nieuwe advertenties tegelijk: rest volgt in een volgende run
                overgeslagen.add(a["url"])
                for k in ("kenteken", "geplaatst_op", "btw", "versnelling", "bakken", "carrosserie", "trekhaak", "accu_tekst"):
                    if o.get(k):
                        a[k] = o[k]
                continue
        mp_detail(a, oud) if a["bron"] == "Marktplaats" else as_detail(a, oud)
    # Verlopen advertenties eruit: 404/410 op de detailpagina, en per run een deel van de rest steekproefsgewijs controleren
    nu_ = nu
    kand = sorted([a for a in lijst if a["url"] not in GEHAALD and a["url"] not in WEG and a["url"] not in overgeslagen],
                  key=lambda a: (oud.get(a["id"]) or {}).get("gecontroleerd", ""))[:CONTROLE_PER_RUN]
    for a in kand:
        time.sleep(0.5)
        if probe(a) == "weg":
            WEG.add(a["url"])
        else:
            a["gecontroleerd"] = nu_
    for a in lijst:
        if a["url"] in GEHAALD:
            a["gecontroleerd"] = nu_
        elif "gecontroleerd" not in a:
            a["gecontroleerd"] = (oud.get(a["id"]) or {}).get("gecontroleerd", "")
    for a in [a for a in lijst if a["url"] in WEG]:
        alle.pop(a["id"], None)
        if a["id"] in oud:
            oud[a["id"]]["gemist"] = 2          # meteen als verlopen afhandelen
    lijst = [a for a in lijst if a["url"] not in WEG]
    bereken_afstanden(lijst)
    kentekens = {a["kenteken"] for a in lijst if a.get("kenteken")}
    rdw = rdw_ophalen(kentekens) if kentekens else {}
    for a in lijst:
        if a.get("kenteken") in rdw:
            pas_rdw_toe(a, rdw[a["kenteken"]])
        verrijk(a)
        o = oud.get(a["id"])
        res = bool(a.get("gereserveerd"))
        was_res = bool(o and not o.get("online", True) and o.get("offline_reden") == "gereserveerd")
        a["gemist"], a["laatst_gezien"] = 0, nu
        a["eerst_gezien"] = o["eerst_gezien"] if o else nu
        a["gebeurtenissen"] = list(o.get("gebeurtenissen") or [{"d": o["eerst_gezien"], "t": "online"}]) if o else [{"d": nu, "t": "online"}]
        for k in ("terug_op", "terug_prijs_van"):
            if o and o.get(k):
                a[k] = o[k]
        if res:                         # gereserveerd/verkocht-label: tel als offline, maar blijf volgen
            a["online"], a["offline_reden"] = False, "gereserveerd"
            a["offline_sinds"] = o["offline_sinds"] if was_res and o.get("offline_sinds") else nu
            a["prijs_bij_reservering"] = o.get("prijs_bij_reservering", o["prijs"]) if was_res else a["prijs"]
            if not was_res:
                a["gebeurtenissen"].append({"d": nu, "t": "gereserveerd (als offline beschouwd)"})
        else:
            a["online"], a["offline_sinds"] = True, None
            if o and not o.get("online", True):
                if was_res:
                    a["terug_op"] = nu
                    a["terug_prijs_van"] = o.get("prijs_bij_reservering", o["prijs"])
                    a["gebeurtenissen"].append({"d": nu, "t": "weer beschikbaar (was gereserveerd)"})
                else:
                    a["gebeurtenissen"].append({"d": nu, "t": "weer online"})
        ph = list(o.get("prijshistorie", [])) if o else []
        if not ph and o:
            ph = [{"d": o["eerst_gezien"], "p": o["prijs"], "t": o.get("prijstype", "")}]
        if not ph or ph[-1]["p"] != a["prijs"] or ph[-1]["t"] != a["prijstype"]:
            ph.append({"d": nu, "p": a["prijs"], "t": a["prijstype"]})
        a["prijshistorie"] = ph
    # Dezelfde auto op meerdere sites (zelfde kenteken of model/jaar/km/prijs): één regel met extra link
    uniek = {}
    for a in sorted(lijst, key=lambda a: a["bron"] != "Marktplaats"):
        sl = ("kt", a["kenteken"]) if a.get("kenteken") else (a["model"], a["jaar"], a["km"], a["prijs"]) if a["km"] else a["id"]
        if sl in uniek:
            uniek[sl].setdefault("ook_op", []).append({"bron": a["bron"], "url": a["url"], "prijs": a["prijs"]})
            if not uniek[sl].get("apk"):
                uniek[sl]["apk"] = a.get("apk", "")
            uniek[sl]["trekhaak"] = uniek[sl]["trekhaak"] or a["trekhaak"]
        else:
            uniek[sl] = a
    # Auto's van een eerdere run die nu niet meer in de zoekresultaten staan
    probes = 0
    for oid, o in oud.items():
        if oid in alle:
            continue
        o = dict(o)
        verrijk(o)
        if o.get("online", True):
            if bronstatus.get(o["bron"], 0) == 0:       # bron faalde: niets concluderen
                uniek[("oud", oid)] = o
                continue
            o["gemist"] = o.get("gemist", 0) + 1
            if o.get("ronde") == "ev" and sleutel(o) not in likes and o["id"] not in likes and \
                    (o["gemist"] >= 2 or EV_ROMMEL.search(o.get("titel", ""))):
                continue        # elektrische auto buiten het zoekvenster (of rommel): niet bewaren, niet nacontroleren
            if o["gemist"] >= 2 and probes < PROBES_OUD_MAX:
                probes += 1
                st = probe(o)
                if st == "weg":
                    o["online"], o["offline_sinds"] = False, nu
                    o["gebeurtenissen"] = o.get("gebeurtenissen", []) + [{"d": nu, "t": "offline"}]
                elif st == "online":
                    o["gemist"] = 0               # nog online (bijv. prijs boven zoekgrens)
        elif not o.get("offline_sinds"):
            o["offline_sinds"] = nu
        if not o.get("online", True) and sleutel(o) not in likes and o["id"] not in likes:
            ouder = (datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(o["offline_sinds"].replace("Z", "+00:00"))).days
            if ouder > (EV.get("bewaar_dagen_offline", 7) if o.get("ronde") == "ev" else BEWAAR_DAGEN):
                continue
        uniek[("oud", oid)] = o
    accu_oordeel(list(uniek.values()))
    uit = {"bijgewerkt": nu, "max_prijs": MAX, "ruim_max": RUIM, "ruim_max_elektrisch": RUIM_EL,
           "camper_modellen": [m["naam"] for m in CFG["modellen"]],
           **kop(), "ev_alle": {"aan": EV.get("aan", True), "min": EV_MIN, "max": EV_MAX, "per_bron": EV_PER_BRON, "opslag": VERBRUIK_OPSLAG, "minuten": LAAD_MIN, "pauze_km": PAUZE_KM}, "thuis": CFG.get("thuis", {}).get("naam", ""), "bronnen": bronstatus, "rdw_gevonden": len(rdw), "kentekens": len(kentekens),
           "auto": sorted(uniek.values(), key=lambda a: a["prijs"])}
    pad.write_text(json.dumps(uit, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{sum(a.get('online', True) for a in uit['auto'])} online, {sum(not a.get('online', True) for a in uit['auto'])} offline, bronnen: {bronstatus}, kentekens: {len(kentekens)}, RDW: {len(rdw)}")


def herbereken():
    """Alleen de afgeleide gegevens (laden, waarschuwingen, cijfers) opnieuw uitrekenen; niets ophalen."""
    pad = ROOT / "docs" / "data.json"
    d = json.load(open(pad, encoding="utf-8"))
    for a in d["auto"]:
        verrijk(a)
    accu_oordeel(d["auto"])
    d.update(kop())
    pad.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(len(d["auto"]), "auto's herberekend")


if __name__ == "__main__":
    herbereken() if "--herbereken" in sys.argv else main()
