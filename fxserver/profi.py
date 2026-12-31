"""Daten fürs Dashboard: was Profis vor einem Trade prüfen.

1. Ampel: steht ein Zinsentscheid oder ein anderer großer Termin an? Feiertag? Interventionsgefahr?
2. Leitzinsen (BoE, BoJ, Fed) mit letztem Schritt und nächstem Entscheid
3. Marken: Vortag, Woche, üblicher Tagesweg
4. Die Strategien: drei waren in beiden Testzeiträumen im Plus, Asien → London nicht (Feld `verliert`)

Die Ampel ist eine Vorsichtsregel, keine getestete Handelsregel.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .common import TZ_BERLIN, fx_tag, get_logger, http_get, jetzt_berlin

log = get_logger("profi")
PIP = 0.01

# ------------------------------------------------------------
# Notenbanken: Termine 2027 laut Bank of England, Bank of Japan und Federal Reserve (geprüft 29.12.2026).
# Fed 26./27.10.2027 ist eine Strategiesitzung ohne Zinsentscheid. Die BoJ nennt keine feste Uhrzeit (meist gegen Mittag).
# ------------------------------------------------------------
BANKEN = {
    "boe": {"name": "Bank of England", "land": "UK", "waehrung": "GBP", "typ": "BoE-Zinsentscheid", "tz": "Europe/London",
            "zeit": time(12, 0), "ungefaehr": False, "wirksam_tage": 1,
            "zins": 4.00, "stand": "2026-12-17",
            "letzter": {"datum": "2026-12-17", "schritt": 0.0, "text": "gehalten mit 5 zu 4 Stimmen, 4 wollten erhöhen"},
            "termine": ("2027-02-04", "2027-03-18", "2027-04-29", "2027-06-17", "2027-07-29", "2027-09-16", "2027-11-04",
                        "2027-12-16"),
            "hoch": "Pfund stärker, GBP/JPY steigt eher", "tief": "Pfund schwächer, GBP/JPY fällt eher"},
    "boj": {"name": "Bank of Japan", "land": "Japan", "waehrung": "JPY", "typ": "BoJ-Zinsentscheid", "tz": "Asia/Tokyo",
            "zeit": time(12, 0), "ungefaehr": True, "wirksam_tage": 4,
            "zins": 1.50, "stand": "2026-12-21",
            "letzter": {"datum": "2026-12-18", "schritt": 0.25, "text": "erhöht mit 7 zu 2 Stimmen, weitere Schritte angekündigt"},
            "termine": ("2027-01-22", "2027-03-18", "2027-04-28", "2027-06-11", "2027-07-22", "2027-09-22", "2027-10-29",
                        "2027-12-17"),
            "hoch": "Yen stärker, GBP/JPY fällt eher", "tief": "Yen schwächer, GBP/JPY steigt eher"},
    "fed": {"name": "Federal Reserve", "land": "USA", "waehrung": "USD", "typ": "Fed-Zinsentscheid", "tz": "America/New_York",
            "zeit": time(14, 0), "ungefaehr": False, "wirksam_tage": 1,
            "zins": 4.25, "stand": "2026-12-10",
            "letzter": {"datum": "2026-12-09", "schritt": 0.25, "text": "einstimmig"},
            "termine": ("2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15", "2027-11-17"),
            "hoch": "Dollar stärker, über USD/JPY steigt GBP/JPY eher", "tief": "Dollar schwächer, GBP/JPY fällt eher"},
}
# Tage mit geschlossenem Londoner Markt (England) + Neujahr
FEIERTAGE_LONDON = {"2026-12-25", "2026-12-28", "2027-01-01", "2027-03-26", "2027-03-29", "2027-05-03", "2027-05-31",
                    "2027-08-30", "2027-12-27", "2027-12-28"}
SITZUNGEN = (("Tokio", "Asia/Tokyo", time(9), time(18)), ("London", "Europe/London", time(8), time(16, 30)),
             ("New York", "America/New_York", time(8), time(17)))
SPERRE_VOR_STD, SPERRE_NACH_MIN = 3, 60      # Zinsentscheid / UK-Haushalt
ROT_VOR_MIN, ROT_NACH_MIN = 60, 30           # andere rote Termine


def _ts(tag: str, uhr: time, tz: str) -> datetime:
    return datetime.combine(date.fromisoformat(tag), uhr, ZoneInfo(tz)).astimezone(TZ_BERLIN)


# ------------------------------------------------------------
# Leitzinsen laden (Seeds oben gelten, bis eine Quelle etwas Neueres liefert)
# ------------------------------------------------------------
def parse_bis(text: str) -> dict[str, float]:
    """BIS-CSV (WS_CBPOL): Spalten TIME_PERIOD und OBS_VALUE."""
    erg = {}
    for row in csv.DictReader(io.StringIO(text)):
        k = {str(a).strip().upper(): b for a, b in row.items() if a}
        try:
            wert = float(k["OBS_VALUE"])
            tag = date.fromisoformat(str(k["TIME_PERIOD"])[:10]).isoformat()
        except (KeyError, TypeError, ValueError):
            continue
        if wert == wert:
            erg[tag] = wert
    return erg


def _bis(land: str) -> dict[str, float]:
    return parse_bis(http_get(f"https://stats.bis.org/api/v1/data/WS_CBPOL/D.{land}",
                              params={"lastNObservations": 120, "format": "csv"}, timeout=15, versuche=1).text)


def _boe() -> dict[str, float]:
    from .sources.yields import parse_iadb
    von = (date.today() - timedelta(days=150)).strftime("%d/%b/%Y")
    url = ("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp"
           f"?csv.x=yes&Datefrom={von}&Dateto=now&SeriesCodes=IUDBEDR&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N")
    return {d: v["uk10"] for d, v in parse_iadb(http_get(url, timeout=15, versuche=1).text).items()}


def _fed() -> dict[str, float]:
    from .sources.markt import fred
    return fred("DFEDTARU")


QUELLEN = {"boe": (_boe, lambda: _bis("GB")), "boj": (lambda: _bis("JP"),), "fed": (_fed,)}


def leitzinsen_aktualisieren(con, quellen: dict | None = None) -> list[str]:
    """Holt die Leitzinsen; gibt die Banken zurück, für die keine Quelle geantwortet hat."""
    fehler = []
    for b, fns in (quellen or QUELLEN).items():
        for fn in fns:
            try:
                werte = {d: v for d, v in fn().items() if -1 <= v <= 25}
                if not werte:
                    raise ValueError("leer")
            except Exception as e:  # noqa: BLE001
                log.info("Leitzins %s: %s", b, e)
                continue
            con.executemany("INSERT OR REPLACE INTO markt(date, series, value) VALUES(?,?,?)",
                            [(d, f"leitzins_{b}", v) for d, v in werte.items()])
            break
        else:
            fehler.append(b)
    con.commit()
    if fehler:
        log.warning("Leitzinsen ohne Antwort: %s", ", ".join(fehler))
    return fehler


def leitzins(con, b: str, jetzt: datetime) -> dict:
    """Aktueller Satz + letzter Schritt. `bestaetigt` ist False, wenn seit dem Stand ein Entscheid gefallen ist."""
    d = BANKEN[b]
    zins, stand, letzter = d["zins"], d["stand"], dict(d["letzter"])
    reihe = [(r["date"], r["value"]) for r in con.execute(
        "SELECT date, value FROM markt WHERE series=? ORDER BY date", (f"leitzins_{b}",))]
    if reihe and reihe[-1][0] > stand:
        neu = reihe[-1][1]
        if abs(neu - zins) > 0.001:
            wechsel = next((t for t, v in reihe if t > d["stand"] and abs(v - zins) > 0.001), reihe[-1][0])
            entscheid = max((t for t in d["termine"] if t <= wechsel), default=wechsel)
            schritt = round(neu - zins, 2)
            letzter = {"datum": entscheid, "schritt": schritt, "text": "erhöht" if schritt > 0 else "gesenkt"}
        else:
            vorbei = [t for t in d["termine"]
                      if (date.fromisoformat(t) + timedelta(days=d["wirksam_tage"])).isoformat() <= reihe[-1][0]]
            if vorbei:
                letzter = {"datum": vorbei[-1], "schritt": 0.0, "text": "gehalten"}
        zins, stand = neu, reihe[-1][0]
    gefallen = [t for t in d["termine"] if _ts(t, d["zeit"], d["tz"]) <= jetzt]
    bestaetigt = not gefallen or stand >= (date.fromisoformat(gefallen[-1]) + timedelta(days=d["wirksam_tage"])).isoformat()
    return {"zins": zins, "stand": stand, "letzter": letzter, "bestaetigt": bestaetigt,
            "offen": None if bestaetigt else gefallen[-1]}


def _reihe(con, serie: str, n: int = 8) -> list:
    return con.execute("SELECT date, value FROM yields WHERE series=? ORDER BY date DESC LIMIT ?", (serie, n)).fetchall()


def banken(con, jetzt: datetime) -> list[dict]:
    from .treiber import studie
    st = {t["name"]: t for t in studie().get("termine", [])}
    erg = []
    for b, d in BANKEN.items():
        z = leitzins(con, b, jetzt)
        naechster = next((t for t in d["termine"] if _ts(t, d["zeit"], d["tz"]) > jetzt), None)
        r2 = _reihe(con, {"boe": "uk2", "boj": "jp2", "fed": "us2"}[b], 6)
        markt = None
        if r2 and (jetzt.date() - date.fromisoformat(r2[0]["date"])).days <= 10:
            abstand = round(r2[0]["value"] - (z["zins"] - (0.125 if b == "fed" else 0)), 2)
            markt = {"zins2j": r2[0]["value"], "stand": r2[0]["date"], "abstand": abstand,
                     "delta_bp": round((r2[0]["value"] - r2[-1]["value"]) * 100) if len(r2) >= 6 else None,
                     "richtung": 1 if abstand >= 0.15 else -1 if abstand <= -0.15 else 0}
        erg.append({"id": b, "name": d["name"], "land": d["land"], **z,
                    "zins_text": (f"{z['zins'] - 0.25:.2f}–{z['zins']:.2f}" if b == "fed" else f"{z['zins']:.2f}").replace(".", ","),
                    "naechster": _ts(naechster, d["zeit"], d["tz"]).isoformat() if naechster else None,
                    "ungefaehr": d["ungefaehr"], "markt": markt, "hoch": d["hoch"], "tief": d["tief"],
                    "faktor": st.get(d["typ"], {}).get("faktor")})
    return erg


# ------------------------------------------------------------
# Termine der nächsten 7 Tage: rote Termine aus dem Kalender + Zinsentscheide aus der Liste oben
# ------------------------------------------------------------
def termine_woche(con, jetzt: datetime, tage: int = 7) -> list[dict]:
    from .treiber import studie, termin_typ
    st = {t["name"]: t for t in studie().get("termine", [])}
    start = jetzt.astimezone(TZ_BERLIN).replace(hour=0, minute=0, second=0, microsecond=0)
    ende = start + timedelta(days=tage)
    erg: list[dict] = []
    for r in con.execute("SELECT * FROM calendar WHERE impact='high' ORDER BY ts"):
        t = datetime.fromisoformat(r["ts"]).astimezone(TZ_BERLIN)
        if not start <= t < ende:
            continue
        typ = termin_typ(dict(r))
        zins = bool(typ and "Zinsentscheid" in typ)
        gleich = next((e for e in erg if typ and e["typ"] == typ and e["ts"][:10] == t.isoformat()[:10]), None)
        if gleich:
            continue   # z. B. Bank Rate, Votes und Summary = ein Entscheid
        s = st.get(typ or "", {})
        erg.append({"ts": t.isoformat(), "waehrung": r["currency"], "titel": typ or r["title"], "typ": typ, "zins": zins,
                    "faktor": s.get("faktor"), "prognose": r["forecast"] or None, "vorher": r["previous"] or None,
                    "wirkung": r["effect"] or None, "ungefaehr": False, "gross": zins or typ == "UK-Haushalt"})
    for b in BANKEN.values():
        for tag in b["termine"]:
            t = _ts(tag, b["zeit"], b["tz"])
            if start <= t < ende and not any(e["typ"] == b["typ"] and e["ts"][:10] == t.isoformat()[:10] for e in erg):
                erg.append({"ts": t.isoformat(), "waehrung": b["waehrung"], "titel": b["typ"], "typ": b["typ"], "zins": True,
                            "faktor": st.get(b["typ"], {}).get("faktor"), "prognose": None, "vorher": None, "wirkung": None,
                            "ungefaehr": b["ungefaehr"], "gross": True})
    return sorted(erg, key=lambda e: e["ts"])


# ------------------------------------------------------------
# Ampel
# ------------------------------------------------------------
def _uhr(t: datetime, ungefaehr: bool = False) -> str:
    return ("gegen " if ungefaehr else "um ") + f"{t:%H:%M}"


def _wann(t: datetime, jetzt: datetime) -> str:
    tage = (t.date() - jetzt.date()).days
    return "heute" if tage == 0 else "morgen" if tage == 1 else ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")[t.weekday()]


def ampel(con, jetzt: datetime, termine: list[dict], treiber: dict | None = None) -> dict:
    """rot = jetzt nichts Neues eröffnen, gelb = vorsichtig, gruen = kein großer Termin bis morgen Mittag, zu = Wochenende."""
    jetzt = jetzt.astimezone(TZ_BERLIN)
    rot, gelb = [], []
    morgen_mittag = (jetzt + timedelta(days=1)).replace(hour=13, minute=30, second=0, microsecond=0)
    for e in termine:
        t = datetime.fromisoformat(e["ts"])
        minuten = (t - jetzt).total_seconds() / 60
        wo = f"{e['titel']} {_wann(t, jetzt)} {_uhr(t, e['ungefaehr'])}"
        if e["gross"]:
            if -SPERRE_NACH_MIN <= minuten <= SPERRE_VOR_STD * 60:
                rot.append(f"{wo}. Nichts Neues eröffnen. Offene Trades: Stop prüfen, kleiner machen oder schließen."
                           if minuten > 0 else f"{wo} ist gerade gefallen. Erst abwarten, bis sich der Kurs beruhigt hat.")
            elif 0 < minuten and t <= morgen_mittag:
                gelb.append(f"{wo}. Bis dahin nichts offen lassen, was einen großen Sprung nicht verträgt.")
        elif -ROT_NACH_MIN <= minuten <= ROT_VOR_MIN:
            rot.append(f"{wo} ({e['waehrung']}). Kurz davor und danach nichts Neues eröffnen.")
        elif 0 < minuten and t.date() == jetzt.date():
            gelb.append(f"{wo} ({e['waehrung']}).")
    tag = jetzt.date().isoformat()
    if tag in FEIERTAGE_LONDON:
        gelb.append("Feiertag in London: kaum Handel, London-Retest auslassen.")
    elif (jetzt.month, jetzt.day) >= (12, 21) or (jetzt.month, jetzt.day) <= (1, 2):
        gelb.append("Zwischen den Jahren ist wenig los: Spreads sind breiter, Ausschläge größer.")
    if treiber:
        iv = treiber.get("intervention") or {}
        if iv.get("alarm") or iv.get("grad") in ("hoch", "akut"):
            gelb.append(f"Interventionsgefahr {iv['grad']}: Japan könnte den Yen stützen. GBP/JPY kann dann in Minuten "
                        "mehrere hundert Pips fallen. Longs nie ohne Stop.")
        if treiber.get("vix_alarm"):
            gelb.append("Angst am Aktienmarkt springt hoch (VIX): Geld flieht in den Yen.")
    offen = [BANKEN[b]["name"] for b in BANKEN if not leitzins(con, b, jetzt)["bestaetigt"]]
    if offen:
        gelb.append(f"{' und '.join(offen)}: Entscheid ist gefallen, der neue Zinssatz ist hier noch nicht bestätigt. Nachrichten prüfen.")
    zu = jetzt.weekday() == 5 or (jetzt.weekday() == 4 and jetzt.hour >= 23) or (jetzt.weekday() == 6 and jetzt.hour < 23)
    farbe = "rot" if rot else "zu" if zu else "gelb" if gelb else "gruen"
    titel = {"rot": "Jetzt nicht einsteigen", "gelb": "Vorsichtig handeln", "gruen": "Kein großer Termin voraus",
             "zu": "Markt geschlossen"}[farbe]
    text = rot + gelb
    if not text:
        text = ["Der Handel öffnet Sonntag gegen 23:00." if zu else "Bis morgen Mittag steht kein Zinsentscheid und kein roter Termin an."]
    return {"farbe": farbe, "titel": titel, "gruende": text}


def sitzungen(jetzt: datetime) -> list[dict]:
    """Handelszeiten von heute als Zeitstempel (Berliner Kalendertag)."""
    tag = jetzt.astimezone(TZ_BERLIN).date()
    erg = []
    for name, tz, von, bis in SITZUNGEN:
        z = ZoneInfo(tz)
        erg.append({"name": name, "von": datetime.combine(tag, von, z).timestamp(), "bis": datetime.combine(tag, bis, z).timestamp()})
    return erg


# ------------------------------------------------------------
# Marken
# ------------------------------------------------------------
def marken(con, jetzt: datetime) -> dict:
    from . import forecast
    from .setup import tage_bis
    heute = fx_tag(jetzt)
    rows = [dict(r) for r in con.execute(
        "SELECT date, high, low, close FROM fxdaily WHERE pair='gbpjpy' AND date<? ORDER BY date DESC LIMIT 12", (heute.isoformat(),))]
    rows = [r for r in rows if r["high"] and r["low"]]
    montag = heute - timedelta(days=heute.weekday())
    vorwoche = [r for r in rows if (montag - timedelta(days=7)).isoformat() <= r["date"] < montag.isoformat()]
    woche = [r for r in rows if r["date"] >= montag.isoformat()]
    try:
        atr = forecast.atr14(tage_bis(con, heute.isoformat()))
    except Exception:  # noqa: BLE001
        atr = None

    def hl(z):
        return [max(r["high"] for r in z), min(r["low"] for r in z)] if z else None
    return {"vortag": hl(rows[:1]), "vortag_schluss": rows[0]["close"] if rows else None, "vorwoche": hl(vorwoche),
            "woche": hl(woche), "atr_pips": round(atr / PIP) if atr else None}


# ------------------------------------------------------------
# Strategien
# ------------------------------------------------------------
STRATEGIEN = (
    {"id": "lr_london_c", "name": "London-Retest bis 21:00", "ausstieg": "Stop 30 Pips, kein Ziel, um 21:00 schließen",
     "frueher": 2190, "zuletzt": 3183, "treffer": 41, "schlupf": [998, 2656]},
    {"id": "lr_london_b", "name": "London-Retest mit Ziel 90", "ausstieg": "Stop 25 Pips, Ziel 90 Pips, spätestens 21:00",
     "frueher": 1640, "zuletzt": 2796, "treffer": 39, "schlupf": [410, 2257]},
    # Auf Wunsch wieder dabei (31.12.2026), obwohl sie im Test in jedem Jahr 2019–2026 verlor – die Seite sagt das dazu.
    {"id": "amd_london", "name": "Asien → London", "verliert": True,
     "ausstieg": "Gegen den Fehlausbruch handeln: Stop 5 Pips hinter dem Extrem, Ziel ist die andere Seite der Asien-Spanne, spätestens 21:00",
     "frueher": -3070, "zuletzt": -591, "treffer": 29, "schlupf": None},
    {"id": "montag", "name": "Montag long", "ausstieg": "Montag 09:00 kaufen, 21:00 verkaufen. Kein Stop getestet, nur beobachten",
     "frueher": 1728, "zuletzt": 3088, "treffer": 56, "schlupf": None},
)


def _live(pips: list[float]) -> dict:
    n = len(pips)
    return {"n": n, "summe": round(sum(pips)) if n else 0, "treffer": round(100 * sum(p > 0 for p in pips) / n) if n else None}


def strategien(con, jetzt: datetime) -> dict:
    from . import amd, montag
    amd._db(con)
    heute = fx_tag(jetzt).isoformat()
    erg, letzte = [], []
    for s in STRATEGIEN:
        z = {**s}
        if s["id"] == "montag":
            m = montag.export_daten(con)
            fertig = [r["pips"] for r in con.execute("SELECT pips FROM montag WHERE state='fertig'")]
            z.update(live={**_live(fertig), "seit": con.execute("SELECT MIN(date) FROM montag").fetchone()[0]}, heute=m["offen"] or next((r for r in m["liste"] if r["date"] == heute), None))
            letzte += [{"date": r["date"], "id": s["id"], "name": s["name"], "richtung": 1, "pips": r["pips"], "grund": "zeit"} for r in m["liste"][:6]]
        else:
            r = con.execute("SELECT * FROM amd WHERE date=? AND variante=?", (heute, s["id"])).fetchone()
            v = amd.verlauf(con, s["id"], n=1000)
            z.update(live={**_live([t["pips"] for t in v if t["pips"] is not None]), "seit": v[-1]["date"] if v else None},
                     heute={"phase": r["phase"], "state": r["state"], "daten": json.loads(r["data_json"]),
                            "trade": json.loads(r["trade_json"]) if r["trade_json"] else None} if r else None)
            letzte += [{"date": t["date"], "id": s["id"], "name": s["name"], "richtung": t["richtung"], "pips": t["pips"], "grund": t["grund"]}
                       for t in v[:8] if t["pips"] is not None]
        erg.append(z)
    from .strategien import LR_VARIANTEN, lr_zeiten
    p = next(p for p in LR_VARIANTEN if p["id"] == "lr_london_c")
    a, b, c = lr_zeiten(heute, p)
    letzte.sort(key=lambda t: t["date"], reverse=True)
    return {"liste": erg, "letzte": letzte[:10], "lr_zeiten": [x.strftime("%H:%M") for x in (a, b, c)]}


def export_daten(con, jetzt: datetime | None = None, treiber: dict | None = None) -> dict:
    jetzt = jetzt or jetzt_berlin()
    ts = termine_woche(con, jetzt)
    return {"ampel": ampel(con, jetzt, ts, treiber), "termine": ts, "banken": banken(con, jetzt), "sitzungen": sitzungen(jetzt),
            "marken": marken(con, jetzt), "strategien": strategien(con, jetzt)}
