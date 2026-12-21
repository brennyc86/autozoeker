"""Rapportcijfer 'Reis naar het zuiden': 700 km snelweg met 100 km/u, vertrek met een volle accu.
De uitleg op de site (reisUitleg() in docs/index.html) volgt deze regels: samen aanpassen."""

AFSTAND = 700                   # km
SNELHEID = 100                  # km/u
OPSLAG_100 = 1.10               # verbruik bij 100 km/u t.o.v. WLTP/gemiddeld (bij ± 120 km/u rekenen we +25%)
RESERVE = 0.10                  # aankomen bij de laadpaal en op de bestemming met ± 10%
MAX_DC = 0.80                   # snelladen tot hooguit 80%: daarboven gaat het te traag
AANSLUIT_MIN = 5                # minuten per stop voor afrijden, parkeren en aansluiten
AC_RENDEMENT = 0.9              # bij gewoon laden gaat ± 10% verloren in de lader van de auto
AC_TRAAG = 0.7                  # 80-100% met maximaal AC-vermogen: gemiddeld 70% van het vermogen
STOP_KW, STOP_TRAAG = 2.3, 0.9  # gewoon stopcontact (10 A); de auto remt bij zo'n laag vermogen weinig af
BENZINE_UUR = 7.75              # benzineauto: 7 uur rijden + 3 pauzes van een kwartier
# totale reistijd (uur) -> cijfer; daartussen rechte lijn
SCHAAL = [(BENZINE_UUR, 10), (8.5, 9), (9.5, 8), (11, 6.5), (13, 5), (16, 3.5), (24, 2), (48, 1)]
MAX_GEEN_DC = 2.0               # geen snelladen: hooguit een 2


def lijn(punten, x):
    if x <= punten[0][0]:
        return punten[0][1]
    for (x0, y0), (x1, y1) in zip(punten, punten[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return punten[-1][1]


def laadtijd(stappen, k, van, kwh):
    """Minuten om `kwh` in de accu te krijgen vanaf deel `van`; stappen = kW per 10%-stap vanaf 0%; None als het niet past."""
    t, i = 0.0, round(van * 10)
    while kwh > 1e-9:
        if i >= len(stappen) or not stappen[i]:
            return None
        stap = min(kwh, 0.1 * k)
        t += stap / stappen[i] * 60
        kwh -= stap
        i += 1
    return t


def rit(k, sw, stappen, tot):
    """Snelste plan: aantal stops, elke stop van 10% tot hetzelfde niveau (hooguit `tot`)."""
    nodig = AFSTAND * sw
    bij = max(0.0, nodig - (1 - RESERVE) * k)
    rij_uur = AFSTAND / SNELHEID
    if bij == 0:
        return {"uur": rij_uur, "stops": 0, "laad_min": 0, "kwh": 0, "nodig": nodig}
    beste = None
    n = 1
    while n < 60:
        per = bij / n
        if per <= (tot - RESERVE) * k + 1e-9:
            m = laadtijd(stappen, k, RESERVE, per)
            if m is not None:
                t = rij_uur + n * (m + AANSLUIT_MIN) / 60
                if beste and t > beste["uur"]:
                    break                                   # meer stops maakt het alleen langer
                beste = {"uur": t, "stops": n, "laad_min": n * m, "kwh": bij, "nodig": nodig, "per_stop": per}
        n += 1
    return beste


def vol(k, kw, traag):
    """Uren van aankomst (10%) tot 100% met `kw` aan de muur."""
    p = kw * AC_RENDEMENT
    return (0.7 * k / p + 0.2 * k / (p * traag))


def reken(c, sw, curve, ac_van):
    """c = kandidaat-specs, sw = kWh/km bij ± 120 km/u (WLTP x 1,25), curve(e) = kW per 10%-stap 10-80%, ac_van(e) = AC-kW of None.
    Per kandidaat het snelste plan; het cijfer telt de langzaamste kandidaat (bij twijfel over de uitvoering)."""
    s100 = sw / 1.25 * OPSLAG_100
    uit = []
    for e in c:
        ac = ac_van(e)
        if e.get("dc"):
            stappen = [None] + curve(e)                     # 0-10% laden we niet; 10..80%
            r = rit(e["k"], s100, stappen, MAX_DC)
            soort = "dc"
        elif ac:
            p = ac * AC_RENDEMENT
            r = rit(e["k"], s100, [p] * 8 + [p * AC_TRAAG] * 2, 1.0)
            soort = "ac"
        else:
            continue
        if not r:
            continue
        r["soort"] = soort
        r["kw"] = r["kwh"] / (r["laad_min"] / 60) if r["laad_min"] else None
        if ac:
            r["vol_ac"], r["ac_kw"] = vol(e["k"], ac, AC_TRAAG), ac
        r["vol_stop"] = vol(e["k"], STOP_KW, STOP_TRAAG)
        uit.append(r)
    if not uit or len(uit) < len(c):                        # niet voor elke mogelijke uitvoering te berekenen: geen cijfer
        return None
    traag = max(uit, key=lambda r: r["uur"])
    cijfer = lijn(SCHAAL, traag["uur"])
    if traag["soort"] == "ac":
        cijfer = min(cijfer, MAX_GEEN_DC)
    rb = lambda k, nd=1: [round(min(r[k] for r in uit), nd), round(max(r[k] for r in uit), nd)] if all(r.get(k) is not None for r in uit) else None
    return {"cijfer": max(1.0, round(cijfer, 1)), "uur": rb("uur", 2), "stops": rb("stops", 0), "laad_min": rb("laad_min", 0),
            "kwh": rb("kwh", 0), "nodig": rb("nodig", 0), "kw": rb("kw", 0), "vol_ac": rb("vol_ac"), "ac_kw": rb("ac_kw"),
            "vol_stop": rb("vol_stop"), "verbruik": round(s100 * 100, 1), "soort": "/".join(sorted({r["soort"] for r in uit}))}


def regels():
    return {"km": AFSTAND, "v": SNELHEID, "opslag": round((OPSLAG_100 - 1) * 100), "reserve": round(RESERVE * 100), "max_dc": round(MAX_DC * 100),
            "aansluit": AANSLUIT_MIN, "ac_traag": round(AC_TRAAG * 100), "stop_kw": STOP_KW, "stop_traag": round(STOP_TRAAG * 100),
            "benzine": BENZINE_UUR, "schaal": SCHAAL, "max_geen_dc": MAX_GEEN_DC}
