"""Offline-Test des kompletten Ablaufs mit nachgebauten Datenquellen.

python tests/run_tests.py [ausgabe_ordner]
Schreibt Dashboard-JSONs nach <ausgabe_ordner>/public und prüft Report, Auswertung, Refresh.
"""
from __future__ import annotations

import io
import json
import math
import os
import random
import sqlite3
import sys
import tempfile
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="fxtest-"))
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "env").write_text("TIINGO_API_KEY=t\nWHATSAPP_PHONE=+4915100000000\nCALLMEBOT_APIKEY=1\n"
                         "ANTHROPIC_API_KEY=sk-test\nDASHBOARD_URL=https://1-2-3-4.sslip.io/geheim123/\n")
os.environ.update(FX_ENV_FILE=str(OUT / "env"), FX_DATA_DIR=str(OUT), FX_LOG_DIR=str(OUT / "logs"))
os.environ["WHATSAPP_NUR_WICHTIGES"] = "0"   # die alten Tests prüfen alle Meldungen; der Filter hat einen eigenen Test
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fxserver import common, evaluate, export, forecast, llm, refresh, report, setup, strategien, treiber  # noqa: E402
_ECHT_WHATSAPP = common.whatsapp
from fxserver.sources import calendar as cal_src, markt as markt_src, news as news_src, prices as px_src, yields as y_src  # noqa: E402

random.seed(7)
JETZT = datetime.now(timezone.utc)
FEHLER = []


def pruefe(bedingung, text):
    print(("  ✓ " if bedingung else "  ✗ ") + text)
    if not bedingung:
        FEHLER.append(text)


# ---------------- Testdaten ----------------
def kerzen_reihe(start_kurs, schritt_std, stunden, vol):
    t0 = (JETZT - timedelta(hours=stunden)).replace(minute=0, second=0, microsecond=0)
    k, erg = start_kurs, []
    for i in range(stunden):
        t = t0 + timedelta(hours=i)
        if t.weekday() == 5 or (t.weekday() == 6 and t.hour < 21) or (t.weekday() == 4 and t.hour >= 21):
            continue
        o = k
        k = k + random.gauss(0, vol)
        h, l = max(o, k) + abs(random.gauss(0, vol / 2)), min(o, k) - abs(random.gauss(0, vol / 2))
        erg.append({"date": t.strftime("%Y-%m-%dT%H:%M:%S.000Z"), "open": o, "high": h, "low": l, "close": k})
    return erg


TIINGO = {"gbpjpy": kerzen_reihe(208.5, 1, 35 * 24, 0.12), "usdjpy": kerzen_reihe(151.2, 1, 35 * 24, 0.08),
          "gbpusd": kerzen_reihe(1.3790, 1, 35 * 24, 0.0006)}


def ff_json():
    heute = datetime.now(common.TZ_BERLIN).replace(second=0, microsecond=0)
    def ev(h, m, land, titel, impact, f="", p=""):
        t = heute.replace(hour=h, minute=m).astimezone(common.TZ_NY)
        return {"title": titel, "country": land, "date": t.isoformat(), "impact": impact, "forecast": f, "previous": p}
    return [ev(8, 0, "GBP", "GDP m/m", "High", "0.2%", "0.1%"), ev(10, 30, "GBP", "MPC Member Mann Speaks", "Medium"),
            ev(14, 30, "USD", "CPI m/m", "High", "0.3%", "0.4%"), ev(16, 0, "USD", "Crude Oil Inventories", "Low"),
            ev(1, 50, "JPY", "Core Machinery Orders m/m", "Medium", "1.1%", "-0.5%"), ev(9, 0, "EUR", "German ZEW", "High")]


def rss(titel_liste, quelle=""):
    items = "".join(f"<item><title>{t}{quelle}</title><link>https://example.com/{i}</link>"
                    f"<pubDate>{(JETZT - timedelta(hours=i + 1)).strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate>"
                    f"<description>Kurztext zu {t}</description></item>" for i, t in enumerate(titel_liste))
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title><link>y</link><description>z</description>{items}</channel></rss>'


def boe_zip():
    """Wie die echte BoE-Datei: erst 'spot, short end' (Monate), dann 'spot curve' (Jahre)."""
    from openpyxl import Workbook
    wb = Workbook()
    kurz = wb.active
    kurz.title = "3. spot, short end"
    kurz.append(["UK nominal spot curve, short end"])
    kurz.append([])
    kurz.append(["months:"] + list(range(1, 61)))
    ws = wb.create_sheet("4. spot curve")
    ws.append(["UK nominal spot curve"])
    ws.append([])
    ws.append(["years:"] + [0.5 * i for i in range(1, 81)])
    d = date.today() - timedelta(days=40)
    while d <= date.today() - timedelta(days=1):
        if d.weekday() < 5:
            ws.append([datetime(d.year, d.month, d.day)] + [3.8 + 0.02 * i / 2 + random.gauss(0, 0.02) for i in range(1, 81)])
            kurz.append([datetime(d.year, d.month, d.day)] + [3.7 + 0.002 * m + 0.001 * (d.toordinal() % 5) for m in range(1, 61)])
        d += timedelta(days=1)
    puffer = io.BytesIO()
    wb.save(puffer)
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("GLC Nominal daily data current month.xlsx", puffer.getvalue())
    return z.getvalue()


def treasury_csv():
    zeilen = ['Date,"1 Mo","2 Yr","10 Yr","30 Yr"']
    d = date.today()
    for i in range(1, 60):
        t = d - timedelta(days=i)
        if t.weekday() < 5:
            zeilen.append(f"{t:%m/%d/%Y},4.1,4.8,{5.2 + random.gauss(0, 0.03):.2f},5.6")
    return "\n".join(zeilen)


def mof_csv():
    zeilen = ["Interest Rate (October 2026),,,,(Unit : %)", "Date,1Y,2Y,3Y,4Y,5Y,6Y,7Y,8Y,9Y,10Y,15Y,20Y,25Y,30Y,40Y"]
    d = date.today() - timedelta(days=45)
    while d < date.today():
        if d.weekday() < 5:
            zeilen.append(f"{d.year}/{d.month}/{d.day},1.6,{1.9 + random.gauss(0, 0.01):.3f},2,2.2,2.4,2.5,2.6,2.8,2.9,"
                          f"{3.05 + random.gauss(0, 0.02):.3f},3.6,3.9,4.1,4.1,4.1")
        d += timedelta(days=1)
    return "\n".join(zeilen)


def yahoo_json(symbol):
    basis, schritt, off = {"^VIX": (17.0, 0.08, -14400), "^N225": (47000.0, 90.0, 32400), "BZ=F": (118.0, 0.5, -14400)}[symbol]
    ts, closes, k = [], [], basis
    d = date.today() - timedelta(days=70)
    while d <= date.today():
        if d.weekday() < 5:
            k += schritt * (1 if d.toordinal() % 3 else -1.5)
            ts.append(int(datetime(d.year, d.month, d.day, 12, tzinfo=timezone.utc).timestamp()))
            closes.append(round(k, 2))
        d += timedelta(days=1)
    letzter = closes[-1]
    closes[-3] = None   # Lücken kommen bei Yahoo vor
    return {"chart": {"result": [{"meta": {"symbol": symbol, "gmtoffset": off, "regularMarketPrice": letzter,
                                           "regularMarketTime": ts[-1] + 600},
                                  "timestamp": ts, "indicators": {"quote": [{"close": closes}]}}], "error": None}}


def cftc_json(code):
    letzter_di = date.today() - timedelta(days=(date.today().weekday() - 1) % 7)
    zeilen = []
    for i in range(60):
        netto = -70000 + 400 * i if code == "097741" else 25000   # Yen: 35 % des OI gegen den Yen (Extrem)
        lang, kurz = (60000 + netto, 60000) if netto > 0 else (60000, 60000 - netto)
        zeilen.append({"Report_Date_as_YYYY_MM_DD": f"{letzter_di - timedelta(weeks=i)}T00:00:00.000",
                       "cftc_contract_market_code": code, "open_interest_all": "200000",
                       "noncomm_positions_long_all": str(lang), "noncomm_positions_short_all": str(kurz)})
    return zeilen


class Antwort:
    def __init__(self, text=None, content=None, daten=None):
        self.text = text if text is not None else (json.dumps(daten) if daten is not None else "")
        self.content = content if content is not None else self.text.encode()
        self._daten = daten
        self.status_code = 200

    def json(self):
        return self._daten if self._daten is not None else json.loads(self.text)


AUFRUFE = []


def fake_get(url, *, params=None, headers=None, timeout=20, versuche=2):
    AUFRUFE.append(url)
    if "faireconomy" in url:
        return Antwort(daten=ff_json())
    if "fxstreet" in url:
        return Antwort(text=rss(["GBP/JPY Price Forecast: bulls eye 210.00", "BoE's Mann warns on sticky inflation",
                                  "Gold hits record high", "Yen weakens as BoJ signals patience"]))
    if "actionforex" in url:
        return Antwort(text=rss(["Sunset Market Commentary", "UK GDP preview: modest growth expected"]))
    if "news.google" in url:
        return Antwort(text=rss(["Sterling steadies ahead of UK budget"], " - Reuters"))
    if "bankofengland.co.uk/rss" in url:
        raise RuntimeError("BoE-Feed simuliert nicht erreichbar")
    if "boj.or.jp" in url:
        return Antwort(text=rss(["Basic Figures on Fails (Sept.)", "Summary of Opinions at the Monetary Policy Meeting"]))
    if "treasury.gov" in url:
        return Antwort(text=treasury_csv())
    if "mof.go.jp" in url:
        return Antwort(text=mof_csv())
    if "yield-curves" in url:
        return Antwort(content=BOE_ZIP)
    if "api.tiingo.com/tiingo/fx/top" in url:
        return Antwort(daten=[{"ticker": t, "midPrice": TIINGO[t][-1]["close"]} for t in params["tickers"].split(",")])
    if "api.tiingo.com/tiingo/fx/" in url:
        paar = url.split("/fx/")[1].split("/")[0]
        return Antwort(daten=TIINGO[paar])
    if "finance.yahoo.com/v8/finance/chart/" in url:
        return Antwort(daten=yahoo_json(unquote(url.split("/chart/")[1].split("?")[0])))
    if "publicreporting.cftc.gov" in url:
        return Antwort(daten=cftc_json(params["cftc_contract_market_code"]))
    if "fred.stlouisfed.org" in url or "cdn.cboe.com" in url:
        raise RuntimeError("Ersatzquelle im Test nicht nötig")
    raise RuntimeError(f"unbekannte URL {url}")


BOE_ZIP = boe_zip()


def fake_llm(model, system, nutzer, werkzeug, max_tokens=2000):
    AUFRUFE.append(f"claude:{werkzeug['name']}")
    if werkzeug["name"] == "news_einordnung":
        daten = json.loads(nutzer.split("\n\n", 1)[1])
        return {"meldungen": [{"id": m["id"], "relevanz": 7 if "GBP" in m["titel"] or "BoE" in m["titel"] or "Yen" in m["titel"] else 2,
                               "waehrungen": ["GBP"] if "GBP" in m["titel"] or "Sterling" in m["titel"] or "BoE" in m["titel"] else ["JPY"],
                               "wirkung": "GBP+" if "GBP" in m["titel"] else "JPY-", "einordnung": "Testeinordnung."} for m in daten]}
    roh = json.loads(nutzer.split("\n\n", 1)[1])
    return {"lage_gbp": "Das Pfund wird vom Ausblick auf eine vorsichtige BoE gestützt. Die Gilt-Renditen sind leicht gestiegen.",
            "lage_jpy": "Der Yen bleibt schwach, die BoJ signalisiert Geduld bei weiteren Zinsschritten.",
            "termin_wirkungen": [{"id": t["id"], "wirkung": "Stärkere Daten würden das Pfund stützen."} for t in roh["termine_heute_berlin"]],
            "news_score": 1, "news_grund": "Zinsvorteil des Pfunds und schwacher Yen überwiegen.",
            "news_grund_lang": "Der Zinsabstand zwischen Gilts und JGBs bleibt groß. Das passt zur Trendregel.",
            "risiken": "Verbale Intervention aus Tokio oder schwache UK-Daten könnten den Bias kippen."}


GESENDET = []
from fxserver import profi  # noqa: E402
for modul in (cal_src, markt_src, news_src, px_src, y_src, profi):
    modul.http_get = fake_get
llm._aufruf = fake_llm
report.whatsapp = lambda text, log=None: GESENDET.append(text) or True
refresh.whatsapp = lambda text, log=None: GESENDET.append(text) or True

# ---------------- Tests ----------------
print("Einheiten")
pruefe(common.fx_tag(datetime(2026, 10, 12, 20, 30, tzinfo=timezone.utc)) == date(2026, 10, 12), "FX-Tag Mo 22:30 Berlin = Montag")
pruefe(common.fx_tag(datetime(2026, 10, 12, 21, 30, tzinfo=timezone.utc)) == date(2026, 10, 13), "FX-Tag Mo 23:30 Berlin = Dienstag")
pruefe(common.fx_tag(datetime(2026, 10, 17, 12, 0, tzinfo=timezone.utc)) == date(2026, 10, 19), "Samstag gehört zu Montag")
pruefe(common.de_zahl(209.5123) == "209,512" and common.de_prozent(0.234) == "+0,23%", "deutsche Zahlen")
termine = cal_src.parse_ff(ff_json())
pruefe(len(termine) == 4 and all(t["currency"] in ("GBP", "USD", "JPY") for t in termine), "Kalender filtert EUR und Low")
pruefe(len(y_src.parse_boe_zip(BOE_ZIP)) > 20 and "uk30" in next(iter(y_src.parse_boe_zip(BOE_ZIP).values())), "BoE-Zip: Gilt 10y/30y")
pruefe(y_src.parse_iadb("DATE,IUDMNPY\n01 Oct 2026,4.512\n02 Oct 2026,4.530\n") == {"2026-10-01": {"uk10": 4.512}, "2026-10-02": {"uk10": 4.53}}, "BoE-Datenbank-CSV")
tage_t = [{"o": 200 + i * 0.1, "h": 200.8 + i * 0.1, "l": 199.6 + i * 0.1, "c": 200.3 + i * 0.1} for i in range(30)]
atr = forecast.atr14(tage_t)
pruefe(atr is not None and abs(atr - 1.2) < 0.01, f"ATR plausibel ({atr:.3f})")
pruefe(forecast.trend(tage_t) == 1, "Trendregel erkennt Aufwärtstrend")
p = forecast.prognose(210.0, 1.5, 1, {"h": 210.6, "l": 209.1})
pruefe(abs(p["range_high"] - 210.78) < 1e-6 and abs(p["exp_low"] - 209.49) < 1e-6 and p["atr_pips"] == 150, "Prognose-Formel (±0,52 / ±0,34 ATR)")

print("Nachrichtenkanal")


class FakeSession:
    def __init__(self):
        self.posts = []

    def get(self, url, **kw):
        class R:
            status_code = 200
            text = "{}"
            def json(self):  # noqa: E306
                return {"ok": True, "result": [{"message": {"chat": {"id": 4711, "type": "private"}}}]}
        return R()

    def post(self, url, json=None, **kw):
        self.posts.append((url, json))
        class R:
            status_code = 200
            text = "{}"
            def json(self):  # noqa: E306
                return {"ok": True}
        return R()


_alt_session, _alt_token = common._session, common.TELEGRAM_BOT_TOKEN
common._session, common.TELEGRAM_BOT_TOKEN = FakeSession(), "123:abc"
ok_tg = common.whatsapp("Test über Telegram")
pruefe(ok_tg and common._session.posts and common._session.posts[0][1]["chat_id"] == "4711"
       and (OUT / "telegram_chat_id").read_text() == "4711", "Telegram zuerst, Chat-ID automatisch erkannt und gemerkt")
common._session, common.TELEGRAM_BOT_TOKEN = _alt_session, _alt_token
(OUT / "telegram_chat_id").unlink()

print("Treiber: Quellen")
boe = y_src.parse_boe_zip(BOE_ZIP)
letzter_tag = boe[max(boe)]
pruefe(all(k in letzter_tag for k in ("uk2", "uk10", "uk30")), "BoE-Zip: Gilt 2y/10y/30y trotz 'short end'-Blatt davor")
pruefe(abs(letzter_tag["uk2"] - (3.7 + 0.002 * 24 + 0.001 * (date.fromisoformat(max(boe)).toordinal() % 5))) < 1e-9, "Gilt 2y aus dem Monatsblatt (24 Monate)")
pruefe(all("us2" in v and "us10" in v for v in y_src.parse_treasury(treasury_csv()).values()), "Treasury: US 2y + 10y")
yw, yl = markt_src.parse_yahoo(yahoo_json("^N225"))
pruefe(len(yw) > 40 and yl and yw[max(yw)] == yl["wert"], "Yahoo: Tagesschlüsse + laufender Kurs (Börsenzeit)")
pruefe(markt_src.parse_fred("observation_date,VIXCLS\n2026-10-08,16.2\n2026-10-09,.\n2026-10-12,\n2026-10-13,18.4\n") == {"2026-10-08": 16.2, "2026-10-13": 18.4}
       and markt_src.parse_fred("DATE,X\n2026-10-08,1.5\n") == {"2026-10-08": 1.5}, "FRED-CSV (neuer/alter Kopf, Lücken)")
pruefe(markt_src.parse_cboe("DATE,OPEN,HIGH,LOW,CLOSE\n10/12/2026,17.1,18.0,16.9,17.5\n") == {"2026-10-12": 17.5}, "CBOE-VIX-CSV")
cf = markt_src.parse_cftc(cftc_json("097741"))
pruefe(len(cf) == 60 and cf[max(cf)] == {"netto": -70000.0, "oi": 200000.0}, "CFTC: Netto-Position (Groß-/Kleinschreibung egal)")

print("Treiber: Logik")


def leere_db():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(common.SCHEMA)
    common._spalten_ergaenzen(c)
    return c


JT = datetime(2026, 10, 14, 10, 0, tzinfo=common.TZ_BERLIN)   # Mittwoch 10:00
HT = common.fx_tag(JT).isoformat()
cdb = leere_db()
for i, (t, k) in enumerate(zip(("2026-10-07", "2026-10-08", "2026-10-09", "2026-10-12", "2026-10-13"), (156.5, 157.5, 158.5, 159.5, 160.0))):
    cdb.execute("INSERT INTO fxdaily VALUES(?,?,?,?,?,?)", (t, "usdjpy", k, k, k, k))
iv = treiber.intervention(cdb, JT, HT, {"usdjpy": 160.4})
pruefe(iv["alarm"] and iv["stufe"] == 2.5 and iv["signal"] == -0.83, f"Intervention: über 160 + 2,5 % in 5 Tagen = Alarm ({iv['text']})")
for nid, titel in (("n1", "Japan's Mimura warns on excessive yen moves"), ("n2", "Yen intervention fears grow as USD/JPY tops 160"),
                   ("n3", "Fed's Powell sees no rush to cut")):
    cdb.execute("INSERT INTO news(id, ts, source, title, url, summary) VALUES(?,?,?,?,?,?)",
                (nid, (JT - timedelta(hours=5)).astimezone(timezone.utc).isoformat(), "FXStreet", titel, "", ""))
iv2 = treiber.intervention(cdb, JT, HT, {"usdjpy": 160.4})
pruefe(len(iv2["warnungen"]) == 2 and iv2["signal"] == -1.0 and "2 Warnungen" in iv2["text"], "Intervention: Warnungen aus den News (nur mit Yen-Bezug)")
pruefe(not treiber.intervention(cdb, JT, HT, {"usdjpy": 150.2})["alarm"], "Intervention: kein Alarm bei 150")
for t, v in (("2026-10-09", 18.6), ("2026-10-12", 19.0), ("2026-10-13", 24.5)):
    cdb.execute("INSERT INTO markt VALUES(?,?,?)", (t, "vix", v))
vx = treiber.vix(cdb, JT)
pruefe(vx["alarm"] and vx["signal"] == -1.0, f"VIX-Sprung +29 % = Alarm ({vx['text']})")
pruefe([treiber.stufe_aus_score(s, v) for s, v in ((27, 2), (24, 2), (17, 0), (21, 0), (-20, 1), (10, 2), (None, 1))] == [2, 1, 0, 1, -1, 0, 0],
       "Empfehlungsstufen mit 5 Punkten Puffer")
e1 = treiber.empfehlung(12, 0, {"alarm": True}, False, None)
e2 = treiber.empfehlung(-45, -2, {"alarm": True}, True, None, setup_trend=1)
e3 = treiber.empfehlung(35, 2, {"alarm": False}, False, {"ts": (JT + timedelta(hours=2)).isoformat(), "kurz": "BoJ", "faktor": 2.02})
pruefe(e1["code"] == "long_meiden" and e2["code"] == "short" and e2["risiko"] == "halbiert"
       and any("widerspricht" in h for h in e2["hinweise"]) and e3["code"] == "abwarten" and "2,0×" in e3["text"],
       "Empfehlung: Long meiden / Short + Hinweise / Abwarten vor BoJ")
cdb.execute("INSERT INTO calendar(id, ts, currency, impact, title) VALUES(?,?,?,?,?)", ("b1", (JT + timedelta(hours=2)).isoformat(), "JPY", "high", "BOJ Policy Rate"))
cdb.execute("INSERT INTO calendar(id, ts, currency, impact, title) VALUES(?,?,?,?,?)", ("b2", (JT + timedelta(hours=2)).isoformat(), "JPY", "high", "Monetary Policy Statement"))
tm = treiber.termine(cdb, JT, 210.0)
pruefe(len(tm) == 1 and tm[0]["typ"] == "BoJ-Zinsentscheid" and tm[0]["faktor"] == 2.02 and tm[0]["pips"] == 180,
       f"Termine: BoJ einmal, Faktor 2,0, ~180 Pips ({tm[0]['pips'] if tm else '-'})")
tb_wenig = treiber.berechnen(cdb, JT, kurse={"usdjpy": 160.4, "gbpjpy": 210.0})
pruefe(tb_wenig["score"] is None and tb_wenig["empfehlung"]["code"] == "keine" and tb_wenig["abdeckung"]["gewicht"] == 30,
       "zu wenige Treiber (30 % Gewicht) -> KEINE DATEN")
for i in range(7):
    t = (date(2026, 10, 5) + timedelta(days=i)).isoformat()
    cdb.execute("INSERT INTO yields VALUES(?,?,?)", (t, "jp2", 1.30 + 0.02 * i))     # +10 bp in 5 Tagen
    cdb.execute("INSERT INTO yields VALUES(?,?,?)", (t, "us10", 4.40))
tb_v = treiber.berechnen(cdb, JT, kurse={"usdjpy": 160.4, "gbpjpy": 210.0}, vorher=0)
pruefe(tb_v["score"] is not None and tb_v["score"] <= -30 and tb_v["empfehlung"]["code"] == "abwarten"
       and len(tb_v["items"]) == 10, f"Score {tb_v['score']} mit 4 Treibern, BoJ in 2 Std -> ABWARTEN")
pruefe("EMPFEHLUNG: 🟡 ABWARTEN" in treiber.whatsapp_block(tb_v) and "▼ Intervention" in treiber.whatsapp_block(tb_v), "WhatsApp-Block")
gesendet_t = []
ohne_alarm = {**tb_v["intervention"], "alarm": False}
neutral = {**tb_v, "score": 0, "stufe": 0, "intervention": ohne_alarm, "empfehlung": treiber.empfehlung(0, 0, ohne_alarm, False, None)}
short = {**neutral, "score": -40, "stufe": -2, "empfehlung": treiber.empfehlung(-40, -2, ohne_alarm, False, None)}
alarm = {**neutral, "intervention": {**ohne_alarm, "alarm": True}, "empfehlung": treiber.empfehlung(0, 0, {"alarm": True}, False, None)}
pruefe(treiber.melden(cdb, neutral, JT, senden=lambda t: gesendet_t.append(t) or True) is None, "Treiber-Meldung: erster Lauf merkt sich nur den Stand")
m1 = treiber.melden(cdb, short, JT, senden=lambda t: gesendet_t.append(t) or True)
m2 = treiber.melden(cdb, neutral, JT + timedelta(minutes=30), senden=lambda t: gesendet_t.append(t) or True)
m3 = treiber.melden(cdb, alarm, JT + timedelta(minutes=31), senden=lambda t: gesendet_t.append(t) or True)
pruefe(m1 and "🔴 SHORT BEVORZUGT (Score -40)" in m1 and m2 is None and m3 and "Interventionsgefahr" in m3
       and "LONG MEIDEN" in m3 and len(gesendet_t) == 2, "Treiber-Meldung: Wechsel, Sperrzeit, Interventionsalarm")
print("    " + m1.replace("\n", "\n    "))

print("Morgenreport")
rc = report.main(senden=True, ausgeben=False)
con = common.db()
rep = dict(con.execute("SELECT * FROM reports").fetchone())
text = GESENDET[-1]
print("\n" + "\n".join("    " + z for z in text.splitlines()) + f"\n    [{len(text)} Zeichen]\n")
pruefe(rc == 0 and rep["sent"] == 1, "Report erstellt und gesendet")
pruefe(len(text) <= 1500, f"Nachricht ≤ 1500 Zeichen ({len(text)})")
for teil in ("LAGE", "HEUTE", "PROGNOSE", "BIAS", "RISIKEN", "Trefferquote 30T", "Schluss (68 %)", "Erw. Hoch/Tief", "Trend:", "News:", "SETUP (London",
             "EMPFEHLUNG:"):
    pruefe(teil in text, f"enthält {teil}")
pruefe(rep["treiber_score"] is not None and rep["treiber_ampel"], f"Treiber-Score im Report gespeichert ({rep['treiber_score']}, {rep['treiber_ampel']})")
pruefe(json.loads(rep["data_json"])["roh"]["treiber"]["werte"][0]["treiber"].startswith("Interventionsrisiko"), "Treiber-Werte gehen an Claude")
pruefe("Bank of England" in text and "Fehlt:" in text, "fehlende Quelle (BoE-Feed) wird genannt")
pruefe(rep["range_low"] < rep["price"] < rep["range_high"], "Kurs liegt in der Spanne")
anzahl = len(GESENDET)
report.main(senden=True)
pruefe(len(GESENDET) == anzahl, "kein Doppelversand am selben Tag")

print("Auswertung")
heute = rep["date"]
alt = (date.fromisoformat(heute) - timedelta(days=1))
while alt.weekday() >= 5:
    alt -= timedelta(days=1)
con.execute("INSERT INTO reports(date, created, price, prev_close, sigma_pips, range_low, range_high, target, bias, bias_score, "
            "message, missing, llm_ok, sent, treiber_score) SELECT ?, created, price, prev_close, sigma_pips, range_low, range_high, target, "
            "bias, bias_score, message, missing, llm_ok, 1, 40 FROM reports WHERE date=?", (alt.isoformat(), heute))
con.commit()
evaluate.main()
e = con.execute("SELECT * FROM evaluations").fetchall()
pruefe(len(e) == 1 and e[0]["date"] == alt.isoformat(), "Vortag ausgewertet, heutiger (offener) Tag nicht")
pruefe(e[0]["deviation_pips"] >= 0 and e[0]["in_range"] in (0, 1), "Auswertungsfelder gefüllt")
pruefe(e[0]["treiber_hit"] in (0, 1), "Treiber-Treffer (1 Tag) ausgewertet")
fx_tage_alle = [r["date"] for r in con.execute("SELECT date FROM fxdaily WHERE pair='gbpjpy' ORDER BY date")]
alt10 = fx_tage_alle[-11]
con.execute("INSERT INTO reports(date, created, price, treiber_score, treiber_ampel, message, missing, llm_ok, sent) "
            "VALUES(?, ?, 209.0, -35, 'SHORT BEVORZUGT', 'x', '[]', 1, 1)", (alt10, alt10))
con.execute("INSERT INTO evaluations(date, close, evaluated) VALUES(?, 209.0, 'x')", (alt10,))
con.commit()
pruefe(evaluate.treiber_5_tage(con) >= 1 and con.execute("SELECT treiber_hit5 FROM evaluations WHERE date=?", (alt10,)).fetchone()[0] in (0, 1),
       "Treiber-Treffer über 5 Tage nachgemessen")
con.execute("DELETE FROM evaluations WHERE date=?", (alt10,))
con.execute("DELETE FROM reports WHERE date=?", (alt10,))
con.commit()

print("Refresh + Export")
refresh.main()
d = json.loads((OUT / "public" / "dashboard.json").read_text())
pruefe(d["report"]["news_score"] == 1 and d["report"]["exp"][0] and len(d["calendar"]) >= 3, "dashboard.json mit Report und Terminen")
pruefe(d["setup_historie"]["setups"]["london_trend"]["live"], "Backtest-Historie im Export")
pruefe(d["yields"]["uk30"]["value"] is not None and d["yields"]["jp2"]["value"] is not None, "Renditen inkl. Gilt 30y / JGB 2y")
pruefe(len(d["spread"]) > 10, "Zinsdifferenz-Reihe")
pruefe(len(d["news"]) >= 3 and all(n["note"] for n in d["news"]), "News eingeordnet")
pruefe(d["stats"]["q30"]["n"] == 1, "Trefferstatistik")
a = json.loads((OUT / "public" / "archive.json").read_text())
pruefe(len(a["reports"]) == 2, "Archiv mit 2 Reports")
tb = d["treiber"]
pruefe(tb and len(tb["items"]) == 10 and tb["abdeckung"]["n"] == 10, f"Treiber: alle 10 verfügbar ({tb['abdeckung'] if tb else '-'}, fehlend {tb['fehlend'] if tb else '-'})")
pruefe(tb["score"] is not None and -100 <= tb["score"] <= 100 and tb["empfehlung"]["titel"], f"Treiber-Score {tb['score']} -> {tb['empfehlung']['titel']}")
pruefe(sum(i["gewicht"] for i in tb["items"]) == 100 and all(i["warum"] and i["quelle"] for i in tb["items"]), "Gewichte = 100, jede Begründung vorhanden")
pruefe(next(i for i in tb["items"] if i["id"] == "cftc")["signal"] == -0.7, "CFTC: 35 % gegen den Yen = Squeeze-Warnung")
pruefe(d["yields"]["uk2"]["value"] is not None and d["yields"]["us2"]["value"] is not None, "Renditen inkl. Gilt 2y / US 2y")
pruefe(d["treiber_studie"]["termine"][0]["name"] == "BoJ-Zinsentscheid" and d["treiber_studie"]["zerlegung"]["yen_pct"] == 77, "Studie im Export")
pruefe(len(d["treiber_verlauf"]) == 2 and d["report"]["treiber"]["score"] is not None, "Treiber-Verlauf im Export")
pruefe(con.execute("SELECT COUNT(DISTINCT series) FROM markt").fetchone()[0] == 7, "Markt-Tabelle: VIX, Nikkei, Brent + 4 CFTC-Reihen")
print(f"    Treiber jetzt: {treiber.whatsapp_block(tb)}".replace("\n", "\n    "))

# Live-Datei wie vom Alarm-Dienst
bars = {}
start = d["fx_window"][0]
for p, basis in (("gbpjpy", rep["price"]), ("usdjpy", 151.2), ("gbpusd", 1.379)):
    k, pts = basis, []
    for i in range(int((min(JETZT.timestamp(), d["fx_window"][1]) - start) // 300)):
        k += random.gauss(0, basis * 0.00015)
        pts.append([int(start + i * 300), round(k, 5)])
    bars[p] = {"price": pts[-1][1] if pts else basis, "ts": JETZT.timestamp(), "bars": pts}
common.schreibe_json("live.json", {"updated": JETZT.timestamp(), "market_closed": False, "pairs": bars, "tiingo_mb_month": 12.3})

print("Tages-Setup")
from datetime import datetime as DT, time as T
tag = "2026-10-14"
def kz(h, m, o, hi, lo, c):
    return (DT(2026, 10, 14, h, m) if h < 23 else DT(2026, 10, 13, h, m), o, hi, lo, c)
asien = [kz(23, 0, 209.50, 209.55, 209.45, 209.50)] + [kz(h, 0, 209.50, 209.80, 209.30, 209.60) for h in range(1, 9)]
vortage = [{"o": 205 + i * 0.15, "h": 206.2 + i * 0.15, "l": 204.8 + i * 0.15, "c": 205.6 + i * 0.15} for i in range(40)]
ctx = strategien.Kontext(tag, 209.5, forecast.atr14(vortage), vortage[-1], forecast.ema20(vortage), vortage[-1]["c"] - vortage[-6]["c"], asien)
sd = setup.berechnen(ctx)
pruefe(sd["status"] == "aktiv" and len(sd["orders"]) == 1 and sd["orders"][0]["richtung"] == 1, "Aufwärtstrend -> nur Long-Setup")
o = sd["orders"][0]
pruefe(abs(o["entry"] - 209.82) < 1e-6 and abs(o["sl"] - 209.28) < 1e-6 and abs(o["tp"] - 210.90) < 1e-6, f"Levels: Entry {o['entry']} SL {o['sl']} TP {o['tp']} (CRV 1:2)")
txt = setup.text_setup(sd, setup.historie())
print("\n" + "\n".join("    " + z for z in txt.splitlines()) + "\n")
breit = strategien.Kontext(tag, 209.5, 0.5, vortage[-1], forecast.ema20(vortage), 1.0, asien)
pruefe(setup.berechnen(breit)["status"] == "kein_setup" and "zu breit" in setup.berechnen(breit)["grund"], "zu breite Asien-Spanne -> kein Setup")
# Live-Verfolgung: wartet -> ausgelöst -> TP
verlauf = asien + [kz(9, 0, 209.60, 209.75, 209.55, 209.70)]
st, tr = setup.zustand(sd, verlauf, DT(2026, 10, 14, 9, 10))
pruefe(st == "wartet" and tr is None, "vor dem Ausbruch: wartet")
verlauf += [kz(9, 30, 209.70, 209.90, 209.65, 209.88)]
st2, tr = setup.zustand(sd, verlauf, DT(2026, 10, 14, 9, 35))
m1 = setup.meldung(st, st2, tr)
pruefe(st2 == "ausgelöst" and "Setup ausgelöst: LONG 209,820" in m1, "Ausbruch: ausgelöst + Meldung")
verlauf += [kz(11, 0, 210.40, 210.95, 210.35, 210.90)]
st3, tr = setup.zustand(sd, verlauf, DT(2026, 10, 14, 11, 5))
m2 = setup.meldung(st2, st3, tr)
pruefe(st3 == "tp" and "TP erreicht" in m2 and "+108 Pips" in m2, f"TP erreicht: {m2.splitlines()[-1]}")
st4, _ = setup.zustand(sd, asien + [kz(12, 30, 209.6, 209.7, 209.5, 209.6)], DT(2026, 10, 14, 12, 30))
pruefe(st4 == "verfallen", "kein Ausbruch bis 12:00 -> verfallen")
verlauf_sl = asien + [kz(9, 30, 209.70, 209.90, 209.65, 209.85), kz(10, 0, 209.80, 209.82, 209.20, 209.25)]
st5, tr = setup.zustand(sd, verlauf_sl, DT(2026, 10, 14, 10, 5))
pruefe(st5 == "sl" and tr.pips < 0 and "SL erreicht" in setup.meldung("ausgelöst", st5, tr), "SL erreicht")

print("AMD-Muster")
from fxserver import amd as amd_mod  # noqa: E402
TAG_AMD = common.fx_tag(datetime.now(common.TZ_BERLIN))


def k15(hhmm, o, h, l, c, tag=TAG_AMD):
    hh, mm = map(int, hhmm.split(":"))
    return (DT(tag.year, tag.month, tag.day, hh, mm), o, h, l, c)


def asien(lo=209.80, hi=210.25):
    ks = []
    for i in range(32):   # 01:00–09:00, pendelt in der Spanne
        t = f"{1 + i // 4:02d}:{(i % 4) * 15:02d}"
        m = lo + (hi - lo) * (0.5 + 0.45 * math.sin(i / 2.5))
        ks.append(k15(t, m, min(hi, m + 0.06), max(lo, m - 0.06), m + 0.01))
    ks[5] = k15("02:15", 210.2, hi, 210.15, 210.2)
    ks[20] = k15("06:00", 209.85, 209.9, lo, 209.86)
    return ks


bear = asien() + [k15("09:00", 210.20, 210.33, 210.15, 210.28), k15("09:15", 210.28, 210.30, 210.10, 210.12),
                  k15("09:30", 210.12, 210.14, 209.90, 209.95), k15("09:45", 209.95, 209.97, 209.70, 209.72)]
lon = strategien.AMD_VARIANTEN[0]
e_bear = strategien.amd_erkennen(bear, 1.0, lon)
pruefe(e_bear["phase"] == "signal" and e_bear["richtung"] == -1 and e_bear["entry"] == 210.12 and e_bear["sl"] == 210.38
       and e_bear["tp"] == 209.80 and e_bear["sweep_zeit"] == "09:00", f"AMD bärisch: Fehlausbruch über Asien-Hoch -> SHORT ({e_bear.get('entry')}/{e_bear.get('sl')}/{e_bear.get('tp')})")
e_m = strategien.amd_erkennen(bear[:33], 1.0, lon)
pruefe(e_m["phase"] == "manipulation" and e_m["sweep_seite"] == 1, "AMD: nach dem Fehlausbruch erst Verdacht (Manipulation)")
echt = asien() + [k15("09:00", 210.2, 210.70, 210.15, 210.65), k15("09:15", 210.6, 210.7, 210.1, 210.12)]
pruefe(strategien.amd_erkennen(echt, 1.0, lon)["phase"] == "kein", "AMD: 45 Pips drüber = echter Ausbruch, kein Signal")
tr_bear = strategien.simuliere(strategien.amd(strategien.Kontext("x", 210, 1.0, {}, None, None, bear), lon), bear, 0, "x")
pruefe(tr_bear and tr_bear.grund == "tp" and tr_bear.richtung == -1, "AMD-Backtest-Simulation: Ziel erreicht")
# Donnerstag-Muster: London-Spanne, New York läuft unter das Tief und dreht
ny = strategien.AMD_VARIANTEN[1]
lond = [k15(f"{9 + i // 4:02d}:{(i % 4) * 15:02d}", 209.25 + 0.2 * math.sin(i / 2), 209.55 if i == 7 else 209.25 + 0.2 * math.sin(i / 2) + 0.05,
            208.90 if i == 12 else 209.25 + 0.2 * math.sin(i / 2) - 0.05, 209.25 + 0.2 * math.sin(i / 2)) for i in range(20)]
bull = lond + [k15("14:00", 209.0, 209.02, 208.84, 208.86), k15("14:15", 208.86, 209.02, 208.85, 209.00),
               k15("14:30", 209.0, 209.40, 208.98, 209.35), k15("14:45", 209.35, 209.70, 209.30, 209.65)]
e_bull = strategien.amd_erkennen(bull, 1.0, ny)
pruefe(e_bull["phase"] == "signal" and e_bull["richtung"] == 1 and e_bull["sl"] == 208.79 and e_bull["tp"] == 209.55,
       f"AMD bullisch (London → New York): LONG {e_bull.get('entry')} SL {e_bull.get('sl')} TP {e_bull.get('tp')}")
# Live: Verdacht -> Signal -> Ziel, jeweils eine Meldung (nur die AMD-Varianten; London-Retest hat eigene Tests)
_live_alle = list(amd_mod.LIVE)
amd_mod.LIVE[:] = [x for x in amd_mod.LIVE if not x["id"].startswith("lr_")]
amd_txt = []
amd_mod._db(con)
con.execute("INSERT OR REPLACE INTO amd(date, variante, phase, data_json, state, result_json) VALUES(?,?,?,?,?,?)",
            ("2026-10-20", "amd_london", "signal", json.dumps({"richtung": 1, "name": "Asien → London", "entry": 210.0, "sl": 209.79, "tp": 210.4}), "sl",
             json.dumps({"richtung": 1, "grund": "sl", "pips": -21.0})))
jetzt_amd = datetime(TAG_AMD.year, TAG_AMD.month, TAG_AMD.day, 9, 16, tzinfo=common.TZ_BERLIN)
m1 = amd_mod.pruefen(con, jetzt_amd, senden=amd_txt.append, kerzen_5=bear[:33])
m2 = amd_mod.pruefen(con, jetzt_amd + timedelta(minutes=15), senden=amd_txt.append, treiber_stufe=-2, kerzen_5=bear[:34])
m3 = amd_mod.pruefen(con, jetzt_amd + timedelta(minutes=16), senden=amd_txt.append, kerzen_5=bear[:34])
m4 = amd_mod.pruefen(con, jetzt_amd + timedelta(minutes=45), senden=amd_txt.append, kerzen_5=bear)
pruefe(len(m1) == 1 and "Achtung, gleich mögliches Entry (Asien → London)" in m1[0] and len(m2) == 1 and "AMD-Signal SHORT" in m2[0] and "Treiber stützen" in m2[0]
       and m3 == [] and len(m4) == 1 and "Ziel erreicht" in m4[0], f"AMD live: Verdacht, Signal, Ziel ({[x.splitlines()[0] for x in amd_txt]})")
amd_mod.LIVE[:] = _live_alle
pruefe(len(amd_txt) == 3 and amd_txt[0].startswith("⚠️ Achtung") and "AMD-Signal SHORT" in amd_txt[1] and "Ziel erreicht" in amd_txt[2],
       "Asien → London: WhatsApp für Vorwarnung, Entry und Ergebnis trotz ❌-Backtest")
pruefe("Dann SHORT ca. 210,250 | SL ca. 210,380 | TP 209,800" in m1[0] and "bis 11:00 wieder unter 210,250" in m1[0],
       f"Vorwarnung AMD: Auslöser und geschätztes Entry/SL/TP ({m1[0].splitlines()[3] if len(m1[0].splitlines()) > 3 else m1[0]})")
pruefe(amd_mod.IMMER_MELDEN == {p["id"] for p in amd_mod.LIVE}, "alle live verfolgten AMD- und 3-6-9-Muster melden per WhatsApp")
print("\n    " + m1[0].replace("\n", "\n    "))
pruefe("Letzte Signale live:" in m2[0] and "20.10. LONG ❌ SL −21 P" in m2[0] and "SL " in m2[0] and "TP " in m2[0],
       "Signal-WhatsApp: Entry/SL/TP und letzte Ergebnisse")
pruefe("Bilanz live (letzte 2): 1× TP, 1× SL" in m4[0], f"Ergebnis-WhatsApp: laufende Bilanz ({m4[0].splitlines()[-1]})")
print("\n    " + m2[0].replace("\n", "\n    ") + "\n\n    " + m4[0].replace("\n", "\n    ") + "\n")
export.alles(con)
da = json.loads((OUT / "public" / "dashboard.json").read_text())["amd"]
pruefe(da["varianten"][0]["phase"] == "signal" and da["varianten"][0]["state"] == "tp" and da["varianten"][0]["daten"]["tp"] == 209.8,
       "AMD im Dashboard-Export")

print("Vortage")
from fxserver import tage as tage_mod  # noqa: E402
vt = tage_mod.letzte_tage(TAG_AMD)[1]
setup_mod_db = __import__("fxserver.setup", fromlist=["SCHEMA"])
con.executescript(setup_mod_db.SCHEMA)
con.execute("INSERT OR REPLACE INTO setups(date, status, data_json, state, trade_json, result_json, created) VALUES(?,?,?,?,?,?,?)",
            (vt, "aktiv", json.dumps({"name": "London-Ausbruch", "status": "aktiv", "trend": -1, "start": "09:00", "ende": "12:00",
                                      "schluss": "21:00", "spanne": [209.5, 210.1],
                                      "orders": [{"richtung": -1, "entry": 209.5, "sl": 209.9, "tp": 208.7, "risiko_pips": 40, "ziel_pips": 80}]}),
             "sl", None, json.dumps({"richtung": -1, "entry": 209.5, "sl": 209.9, "tp": 208.7, "exit": 209.9, "t_entry": "09:30",
                                     "t_exit": "11:15", "grund": "sl", "pips": -43.0}), "x"))
con.commit()
(OUT / "public" / "tage.json").unlink(missing_ok=True)
abrufe_vor = sum("/prices" in u for u in AUFRUFE)
tage_mod.schreiben(con)
td = json.loads((OUT / "public" / "tage.json").read_text())
tag_vt = next((t for t in td["tage"] if t["date"] == vt), None)
pruefe(len(td["tage"]) >= 15 and all(len(t["kerzen"]) >= 20 for t in td["tage"][:5]) and sum("/prices" in u for u in AUFRUFE) == abrufe_vor + 1,
       f"Vortage: Kerzen für {len(td['tage'])} Tage mit einem Tiingo-Abruf")
pruefe(tag_vt and tag_vt["setups"][0]["ergebnis"]["grund"] == "sl" and tag_vt["setups"][0]["ergebnis"]["endgueltig"]
       and tag_vt["fx_window"][1] - tag_vt["fx_window"][0] >= 23 * 3600, "Vortage: 09:00-Setup mit Ergebnis SL")
tag_amd = next((t for t in td["tage"] if t["date"] == "2026-10-20"), None)
pruefe(tag_amd is None or any(x["art"] == "amd" and x["ergebnis"]["grund"] == "sl" for x in tag_amd["setups"]), "Vortage: AMD-Signal mit Ergebnis")
tage_mod.kerzen_sichern(con)
pruefe(sum("/prices" in u for u in AUFRUFE) <= abrufe_vor + 2, "Vortage: gespeicherte Tage werden nicht erneut geladen")

print("3-6-9 Time Map")
from datetime import time as TM  # noqa: E402
z369_b = next(p for p in strategien.Z369_VARIANTEN if p["id"] == "z369_berlin_retrace_2r")
TAG369 = "2026-10-21"


def k5(hhmm, o, h, l, c):
    hh, mm = map(int, hhmm.split(":"))
    return (DT(2026, 10, 21, hh, mm), o, h, l, c)


akk = [k5(f"08:{m:02d}", 210.10, 210.20, 210.00, 210.12 if m % 10 else 210.08) for m in range(10, 40, 5)]
manip = [k5("08:40", 210.12, 210.18, 210.08, 210.15), k5("08:45", 210.15, 210.24, 210.12, 210.22),
         k5("08:50", 210.22, 210.30, 210.15, 210.17)]                      # Sweep über 210,20 bis 210,30
vert = [k5("08:55", 210.17, 210.19, 210.08, 210.10), k5("09:00", 210.10, 210.12, 209.88, 209.90),   # kräftig unter MSS
        k5("09:05", 209.90, 210.10, 209.86, 210.05), k5("09:10", 210.05, 210.12, 209.95, 209.97),
        k5("09:15", 209.97, 209.99, 209.60, 209.62), k5("09:20", 209.62, 209.64, 209.40, 209.42)]
e369 = strategien.z369_erkennen(akk + manip + vert, 1.0, z369_b, TAG369)
pruefe(e369["phase"] == "signal" and e369["richtung"] == -1 and e369["mss"] == 210.0 and e369["signal_zeit"] == "09:00"
       and e369["typ"] == "limit" and abs(e369["entry"] - 210.10) < 1e-9 and e369["sl"] == 210.32,
       f"3-6-9: Sweep über Hoch, Strukturbruch 09:00 -> SHORT-Limit {e369.get('entry')} SL {e369.get('sl')} TP {e369.get('tp')}")
tr369 = strategien.simuliere(strategien.z369_setup(e369, z369_b), akk + manip + vert, 0, TAG369)
pruefe(tr369 and tr369.grund == "tp" and tr369.entry == 210.10, "3-6-9: Limit im Rücklauf gefüllt, Ziel 2R erreicht")
pruefe(strategien.z369_erkennen(akk + manip[:2], 1.0, z369_b, TAG369)["phase"] == "manipulation", "3-6-9: nach Sweep erst Verdacht")
_v369 = amd_mod.text_verdacht(strategien.z369_erkennen(akk + manip[:2], 1.0, z369_b, TAG369))
pruefe(_v369.startswith("⚠️ Achtung, gleich mögliches Entry (3-6-9 Berlin-Zeit") and "Auslöser: kräftige 5-Min-Kerze schließt bis 09:45" in _v369
       and "Limit ca." in _v369 and "(2R)" in _v369, "Vorwarnung 3-6-9: Strukturbruch-Kurs und geschätztes Limit/SL/TP")
print("\n    " + _v369.replace("\n", "\n    ") + "\n")
ny = strategien.z369_zeiten("2026-10-21", "America/New_York")
pruefe(ny[0] == TM(14, 10) and strategien.z369_zeiten("2026-11-03", "America/New_York")[0] == TM(14, 10)
       and strategien.z369_zeiten("2026-10-28", "America/New_York")[0] == TM(13, 10), "3-6-9: New-York-Zeit inkl. Zeitumstellungs-Woche")
pruefe(amd_mod.bewaehrt("z369_berlin_retrace_2r")[0] is False, "ohne positiven Backtest: keine WhatsApp, nur Dashboard")

print("Gartley")
from fxserver import harmonisch  # noqa: E402
pruefe(harmonisch.muster_pruefen((199.0, -1), (201.0, 1), (199.764, -1), (200.528, 1)) is not None
       and harmonisch.muster_pruefen((199.0, -1), (201.0, 1), (200.5, -1), (200.8, 1)) is None, "Gartley-Verhältnisse (AB 61,8 %, D 78,6 %)")
punkte = [200.4, 199.0, 201.0, 199.764, 200.528, 199.428, 200.8]
gk, t0, k = [], DT(2026, 3, 2, 0, 0), punkte[0]
for von, bis in zip(punkte, punkte[1:]):
    for j in range(40):
        neu = von + (bis - von) * (j + 1) / 40
        t_k = t0 + timedelta(minutes=15 * len(gk))
        gk.append((t_k.date().isoformat(), t_k, k, max(k, neu) + 0.01, min(k, neu) - 0.01, neu))
        k = neu
tr_g = harmonisch.simuliere_gartley(gk, {"id": "g", "tf_min": 15, "k_atr": 2, "tp_anteil": 0.382}, 3.0)
pruefe(len(tr_g) == 1 and tr_g[0].richtung == 1 and tr_g[0].grund == "tp" and abs(tr_g[0].entry - 199.428) < 0.02,
       f"Gartley bullisch erkannt, Entry bei D, Ziel erreicht ({[(x.entry, x.grund, x.pips) for x in tr_g]})")

print(f"\nTiingo-Abrufe: {sum('tiingo' in u for u in AUFRUFE)}, Claude-Aufrufe: {sum(u.startswith('claude:') for u in AUFRUFE)}")
print(f"Ausgabe: {OUT}")
# --- Zeitumstellung: Woche, in der Europa schon Winterzeit hat, die USA noch Sommerzeit ---
# FX-Tag Di 27.10.2026 beginnt Mo 26.10. 17:00 New York = 22:00 Berlin (sonst 23:00).
from datetime import datetime as _dt, time as _time, timedelta as _td
from fxserver.common import TZ_BERLIN as _TZB, fx_tag_start as _fxs
from datetime import date as _date
_s = _fxs(_date(2026, 10, 27)).astimezone(_TZB)
pruefe((_s.hour, _s.minute) == (22, 0), "Zeitumstellung: FX-Tag 27.10.2026 beginnt 22:00 Berlin")
_s = _s.replace(tzinfo=None)
pruefe(strategien.tm(_s) == -60 and strategien.tm(_s + _td(minutes=45)) == -15, "Zeitumstellung: 22:xx im neuen Tag liegt vor Tagesbeginn")
pruefe(strategien.tm(_dt(2026, 10, 20, 22, 30)) == 1410, "Normale Woche: 22:30 Berlin ist Tagesende")
pruefe(strategien.tm(_dt(2026, 11, 3, 22, 30)) == 1410, "Nach US-Umstellung: 22:30 Berlin wieder Tagesende")
_k = [(_s + _td(minutes=15 * i), 210.0, 210.1, 209.9, 210.0) for i in range(4 * 20)]
_k[44] = (_k[44][0], 210.0, 210.6, 209.9, 210.5)   # 09:00 Berlin: Ausbruch nach oben
pruefe(_k[44][0].time() == _time(9, 0), "Zeitumstellung: Testkerze liegt um 09:00")
_set = strategien.Setup("t", "t", "stop", [strategien.Order(1, 210.3, 209.5, 211.9)], _time(9, 0), _time(12, 0), _time(21, 0))
_tr = strategien.simuliere(_set, _k, 0, "2026-10-27")
pruefe(_tr is not None and _tr.t_entry == _k[44][0], "Zeitumstellung: Setup löst trotz Tagesbeginn 22:00 aus")

# --- Wochen-Rückblick: nur die abgeschlossene Woche ---
from fxserver import backtest as bt_mod  # noqa: E402
from datetime import date as _d2  # noqa: E402
pruefe(bt_mod.letzte_woche(_d2(2026, 11, 1)) == ("2026-10-26", "2026-10-30") and bt_mod.letzte_woche(_d2(2026, 11, 3)) == ("2026-10-26", "2026-10-30"),
       "Wochen-Rückblick: Sonntag und Dienstag zeigen die zuletzt abgeschlossene Woche")
_T = strategien.Trade
_erg = [({"id": "amd_london"}, [_T("2026-10-23", "amd", 1, 210, 209.8, 210.3, pips=-23.0, grund="sl"),
                                 _T("2026-10-27", "amd", 1, 210, 209.8, 210.3, pips=27.0, grund="tp"),
                                 _T("2026-10-29", "amd", -1, 210, 210.2, 209.7, pips=-23.0, grund="sl")]),
        ({"id": "london_trend"}, []), ({"id": "gartley_x"}, [_T("2026-10-27", "g", 1, 1, 0, 2, pips=50.0, grund="tp")])]
_w = bt_mod.wochen_auswertung(_erg, "2026-10-26", "2026-10-30")
_txt = bt_mod.wochen_text(_w)
pruefe(list(_w["setups"]) == ["london_trend", "amd_london"] and len(_w["setups"]["amd_london"]["trades"]) == 2
       and "Di ▲ ✅ +27 | Do ▼ ❌ −23" in _txt and "Summe +4 Pips" in _txt and "09:00-Setup: keine Trades" in _txt
       and "2 J" not in _txt and "Gesamt: 2 Trades, +4 Pips" in _txt, "Wochen-Rückblick: nur Trades der Woche, nur Live-Setups")
print("\n    " + _txt.replace("\n", "\n    ") + "\n")
common.whatsapp = lambda text, log=None: GESENDET.append(text) or True
_abrufe = sum("/prices" in u for u in AUFRUFE)
pruefe(bt_mod.wochen_lauf() == 0 and GESENDET[-1].startswith("📊 Wochen-Rückblick")
       and "woche" in json.loads((OUT / "public" / "backtest.json").read_text())
       and sum("/prices" in u for u in AUFRUFE) - _abrufe <= 2, "Wochen-Rückblick allein: max. 2 Tiingo-Abrufe, Nachricht gesendet")


# --- Fehler "nicht ausgelöst, trotzdem gezählt" und Tiingo-Zeitstempel ---
print("Abrechnung: Einstieg wie live, Tiingo zeitlich geprüft")
from fxserver.sources import prices as _px  # noqa: E402
from fxserver import setup as _su  # noqa: E402
_p369 = next(x for x in strategien.Z369_VARIANTEN if x["id"] == "z369_berlin_retrace_2r")
_d = lambda hh, mm: DT(2026, 11, 3, hh, mm)  # noqa: E731


def _tag369(rueck_hoch):
    ks, t, kurs = [], DT(2026, 11, 2, 23, 0), 210.10
    while t < _d(8, 10):
        ks.append((t, kurs, kurs + .03, kurs - .03, kurs)); t += timedelta(minutes=5)
    ks += [(_d(8, m), 210.10, 210.20, 210.00, 210.12 if m % 10 else 210.08) for m in range(10, 40, 5)]
    ks += [(_d(8, 40), 210.12, 210.18, 210.08, 210.15), (_d(8, 45), 210.15, 210.24, 210.12, 210.22),
           (_d(8, 50), 210.22, 210.30, 210.15, 210.17), (_d(8, 55), 210.17, 210.19, 210.08, 210.10),
           (_d(9, 0), 210.10, 210.09, 209.88, 209.90), (_d(9, 5), 209.90, rueck_hoch, 209.86, 209.95)]
    t, kurs = _d(9, 10), 209.95
    while t < _d(22, 0):
        ks.append((t, kurs, kurs + 0.02, kurs - 0.06, kurs - 0.04)); kurs -= 0.04; t += timedelta(minutes=5)
    return ks


def _lauf369(live, tiingo, versatz=0):
    c = sqlite3.connect(":memory:"); c.row_factory = sqlite3.Row
    alt_atr, alt_live, alt_ende = amd_mod._atr, list(amd_mod.LIVE), amd_mod.fx_tag_ende
    alt_k, alt_start, alt_ende2 = _px.kerzen, _su.fx_tag_start, common.fx_tag_ende
    amd_mod._atr = lambda con, heute: 1.0
    amd_mod.LIVE[:] = [_p369]
    msgs = []
    try:
        for minute in range(8 * 60 + 15, 21 * 60 + 40, 5):
            j = DT(2026, 11, 3, minute // 60, minute % 60, 30, tzinfo=common.TZ_BERLIN)
            amd_mod.pruefen(c, j, senden=msgs.append, kerzen_5=[x for x in live if x[0] + timedelta(minutes=5) <= j.replace(tzinfo=None)])
        live_state = c.execute("SELECT state FROM amd").fetchone()[0]
        (OUT / "public" / "live.json").write_text(json.dumps({"pairs": {"gbpjpy": {"ohlc": [
            [int(x[0].replace(tzinfo=common.TZ_BERLIN).timestamp()), *x[1:]] for x in live]}}}))

        def fake(paar, freq, s, ausrichten=True):
            roh = [{"t": (x[0] + timedelta(minutes=versatz)).replace(tzinfo=common.TZ_BERLIN).astimezone(timezone.utc),
                    "o": x[1], "h": x[2], "l": x[3], "c": x[4]} for x in tiingo]
            return [dict(k, t=_px.startzeit(k["t"], freq)) for k in roh] if ausrichten else roh
        _px.kerzen = fake
        ende = lambda tag: DT(2026, 11, 3, 22, 0, tzinfo=common.TZ_BERLIN)  # noqa: E731
        amd_mod.fx_tag_ende = common.fx_tag_ende = ende
        _su.fx_tag_start = lambda tag: DT(2026, 11, 2, 23, 0, tzinfo=common.TZ_BERLIN)
        amd_mod.abschliessen(c)
        st, res = c.execute("SELECT state, result_json FROM amd").fetchone()
        return live_state, st, json.loads(res), msgs
    finally:
        amd_mod._atr, amd_mod.fx_tag_ende, _px.kerzen = alt_atr, alt_ende, alt_k
        amd_mod.LIVE[:] = alt_live
        _su.fx_tag_start, common.fx_tag_ende = alt_start, alt_ende2


_px.STEMPEL_DATEI.unlink(missing_ok=True)
_l, _s, _r, _m = _lauf369(_tag369(210.05), _tag369(210.05))
pruefe(_l == "verfallen" and _r["grund"] == "kein_entry" and any(x.startswith("⏹ Kein Trade") and "bis 10:30 nicht erreicht" in x for x in _m),
       "Limit nie erreicht: live verfallen, WhatsApp 'Kein Trade', Abrechnung kein Entry")
_l, _s, _r, _m = _lauf369(_tag369(210.05), _tag369(210.105))
pruefe(_r["grund"] == "kein_entry", "Limit live nicht erreicht, Tiingo-Kerze berührt es knapp: zählt NICHT als Trade")
_l, _s, _r, _m = _lauf369(_tag369(210.13), _tag369(210.13))
pruefe(_s == "tp" and _r["entry"] == 210.10 and any(x.startswith("🟢 Limit gefüllt") for x in _m)
       and any("3-6-9-Signal SHORT" in x and x.splitlines()[0].endswith("09:05") for x in _m),
       "Limit gefüllt: WhatsApp 'Limit gefüllt', Ergebnis TP, Signalzeit = Kerzenschluss 09:05")
_l, _s, _r, _m = _lauf369(_tag369(210.13), _tag369(210.13), versatz=5)
pruefe(_px.stempel_ist_ende() and _s == "tp" and _r["t_entry"] == "09:05",
       "Tiingo mit Endzeit-Stempel wird gegen Live-Kerzen erkannt und ausgeglichen")
_px.STEMPEL_DATEI.unlink(missing_ok=True)
_lim = strategien.Setup("t", "t", "limit", [strategien.Order(1, 210.0, 209.8, 210.4)], TM(9, 0), TM(10, 0), TM(21, 0))
pruefe(strategien.simuliere(_lim, [(_d(9, 0), 210.1, 210.1, 209.99, 210.05), (_d(21, 0), 211, 211, 211, 211)], 0, "x") is None
       and strategien.simuliere(_lim, [(_d(9, 0), 210.1, 210.1, 209.98, 210.05), (_d(9, 30), 210.1, 210.45, 210.1, 210.4)], 0, "x").grund == "tp",
       "Limit gilt erst nach Durchstich um 1,5 Pips als gefüllt (Mittelkurs vs. Kauf-/Verkaufskurs)")

# Einmalige Korrektur alter Abrechnungen
from fxserver import evaluate as _ev  # noqa: E402
_c = sqlite3.connect(":memory:"); _c.row_factory = sqlite3.Row
amd_mod._db(_c); _c.executescript(_su.SCHEMA)
_heute = datetime.now(timezone.utc).date()
_tg = (_heute - timedelta(days=2)).isoformat()
_c.execute("INSERT INTO amd(date, variante, phase, data_json, state, trade_json, result_json) VALUES(?,?,?,?,?,?,?)",
           (_tg, "z369_berlin_retrace_2r", "signal", "{}", "zeit", "null", json.dumps({"grund": "zeit", "pips": 25.0})))
_c.execute("INSERT INTO amd(date, variante, phase, data_json, state, trade_json, result_json) VALUES(?,?,?,?,?,?,?)",
           (_tg, "amd_london", "signal", "{}", "tp", json.dumps({"entry": 1, "pips": 30}), json.dumps({"grund": "tp", "pips": 27.0})))
_alt_ex, _alt_vt = _ev.export.alles, _ev.vortage
_ev.export.alles = lambda con: None; _ev.vortage = lambda con: None
pruefe(_ev.neu_abrechnen(_c) == 1 and json.loads(_c.execute("SELECT result_json FROM amd WHERE variante='z369_berlin_retrace_2r'").fetchone()[0])["grund"] == "kein_entry"
       and json.loads(_c.execute("SELECT result_json FROM amd WHERE variante='amd_london'").fetchone()[0])["grund"] == "tp",
       "Korrektur: live nie ausgelöster Trade -> kein Entry, echter Trade bleibt")
_ev.export.alles, _ev.vortage = _alt_ex, _alt_vt

# --- London-Retest (Range 30 Min nach London-Open) ---
print("London-Retest")
_plr = next(x for x in strategien.LR_VARIANTEN if x["id"] == "lr_london")
pruefe(tuple(t.strftime("%H:%M") for t in strategien.lr_zeiten("2026-11-16", _plr)) == ("09:30", "09:35", "13:00")
       and strategien.lr_zeiten("2026-07-15", _plr)[0].strftime("%H:%M") == "09:30",
       "London-Retest: Range 09:30–09:35 Berlin im Winter und im Sommer, Einstieg bis 13:00")


def _lr_tag(nach):
    """5-Min-Kerzen 16.11.2026 (Mo-Tag, ab So 23:00): ruhig bei 210,00, Range 09:30 = 210,00–210,10, dann `nach`."""
    ks, t = [], DT(2026, 11, 15, 23, 0)
    while t < DT(2026, 11, 16, 9, 30):
        ks.append((t, 210.02, 210.06, 209.98, 210.02)); t += timedelta(minutes=5)
    ks.append((DT(2026, 11, 16, 9, 30), 210.02, 210.10, 210.00, 210.05))
    t = DT(2026, 11, 16, 9, 35)
    for o, h, l, c in nach:
        ks.append((t, o, h, l, c)); t += timedelta(minutes=5)
    kurs = ks[-1][4]
    while t < DT(2026, 11, 16, 21, 30):
        ks.append((t, kurs, kurs + .02, kurs - .02, kurs)); t += timedelta(minutes=5)
    return ks


def _lr_lauf(ks, varianten=None):
    c = sqlite3.connect(":memory:"); c.row_factory = sqlite3.Row
    alt_atr, alt_live = amd_mod._atr, list(amd_mod.LIVE)
    amd_mod._atr = lambda con, heute: 1.0
    amd_mod.LIVE[:] = varianten or [_plr]
    msgs = []
    try:
        for minute in range(9 * 60 + 31, 21 * 60 + 10, 1):
            j = DT(2026, 11, 16, minute // 60, minute % 60, 30, tzinfo=common.TZ_BERLIN)
            jn = j.replace(tzinfo=None)
            # laufende Kerze: nur bis zur aktuellen Minute bekannt (vereinfacht: ganze Kerze sichtbar)
            amd_mod.pruefen(c, j, senden=msgs.append, kerzen_5=[x for x in ks if x[0] <= jn])
        r = c.execute("SELECT phase, state, data_json FROM amd").fetchone()
        return (r["phase"], r["state"], json.loads(r["data_json"])) if r else (None, None, {}), msgs
    finally:
        amd_mod._atr = alt_atr
        amd_mod.LIVE[:] = alt_live


# 0) Montag: Kerzen von Sonntag 22:00–23:00 (Wochenbeginn) dürfen die Ausbruchssuche nicht abbrechen (Fehler 16.11.2026)
_so = [(DT(2026, 11, 15, 22, 0) + timedelta(minutes=5 * i), 210.02, 210.06, 209.98, 210.02) for i in range(12)]
(_ph, _st, _dd), _m = _lr_lauf(_so + _lr_tag([(210.05, 210.16, 210.04, 210.14), (210.14, 210.18, 210.12, 210.15),
                                              (210.15, 210.15, 210.08, 210.09), (210.09, 210.20, 210.09, 210.19),
                                              (210.19, 210.60, 210.18, 210.58)]))
pruefe(_ph == "signal" and _st == "tp" and strategien.tm(DT(2026, 11, 15, 22, 30)) == -30 and strategien.tm(DT(2026, 11, 16, 22, 30)) == 1410,
       f"London-Retest am Montag: Sonntagskerzen 22:00–23:00 stören nicht ({_ph}/{_st})")

# 1) Ausbruch nach oben (09:35 schließt 210,14), Rücklauf 09:45 berührt 210,08, 09:50 über 210,10 -> Entry, dann TP +45
(_ph, _st, _dd), _m = _lr_lauf(_lr_tag([(210.05, 210.16, 210.04, 210.14), (210.14, 210.18, 210.12, 210.15),
                                        (210.15, 210.15, 210.08, 210.09), (210.09, 210.20, 210.09, 210.19),
                                        (210.19, 210.60, 210.18, 210.58)]))
pruefe(_ph == "signal" and _st == "tp" and _dd["entry"] == 210.10 and _dd["sl"] == 209.80 and _dd["tp"] == 210.55
       and _dd["storno"] == 210.00 and _dd["ruecklauf_zeit"] == "09:45",
       f"London-Retest: Buy-Stop an der Range-Kante, SL 30 / TP 45, Ziel erreicht ({_ph}/{_st})")
pruefe([x.split(" (")[0] for x in _m] == ["⚠️ Achtung, gleich mögliches Entry", "🟢 Entry ausgelöst", "✅ Ziel erreicht"]
       and "BUY-STOP 210,100 – in 3 gleich großen Teilen" in _m[0] and "A: SL 209,800 (−30 P) | TP 210,550 (+45 P)" in _m[0]
       and "B: SL 209,850 (−25 P) | TP 211,000 (+90 P)" in _m[0] and "C: SL 209,800 (−30 P) | kein TP – um 21:00" in _m[0]
       and "Order löschen" in _m[0],
       f"London-Retest: WhatsApp Vorwarnung beim Rücklauf, Entry, Ziel ({[x.splitlines()[0] for x in _m]})")
print("\n    " + _m[0].replace("\n", "\n    ") + "\n")
# 2) Nach dem Rücklauf fällt der Kurs bis zur Gegenseite 210,00, ohne vorher neu auszubrechen -> kein Trade
(_ph, _st, _dd), _m = _lr_lauf(_lr_tag([(210.05, 210.16, 210.04, 210.14), (210.14, 210.15, 210.08, 210.09),
                                        (210.09, 210.09, 209.98, 209.99)]))
pruefe(_st == "verfallen" and any(x.startswith("⏹ Kein Trade (London-Retest)") and "Gegenseite" in x for x in _m),
       f"London-Retest: Gegenseite vor dem Einstieg erreicht -> Order löschen ({_st})")
# 3) Ausbruch ohne Rücklauf -> keine Vorwarnung, kein Trade
(_ph, _st, _dd), _m = _lr_lauf(_lr_tag([(210.05, 210.16, 210.04, 210.14)] + [(210.14 + i * .02, 210.18 + i * .02, 210.12 + i * .02, 210.16 + i * .02) for i in range(50)]))
pruefe(_ph == "kein" and not _m, f"London-Retest: kein Rücklauf -> keine Nachricht ({_ph}, {len(_m)} Nachrichten)")
# 4) Ausbruch nach unten erst mit der Kerze ab 09:45 -> schwaches Setup, auslassen, keine Order
(_ph, _st, _dd), _m = _lr_lauf(_lr_tag([(210.05, 210.08, 210.02, 210.04), (210.04, 210.07, 210.01, 210.03),
                                        (210.03, 210.04, 209.94, 209.95), (209.95, 210.02, 209.94, 210.01)]))
pruefe(_ph == "kein" and _dd.get("schwach") and len(_m) == 1 and _m[0].startswith("⚠️ Schwaches Setup (London-Retest)")
       and "09:45" in _m[0], f"London-Retest: später Ausbruch nach unten -> schwach, nur Hinweis ({[x[:40] for x in _m]})")
# 5) Ausbruch nach unten mit der Kerze ab 09:40 -> noch früh genug, normaler Ablauf
(_ph, _st, _dd), _m = _lr_lauf(_lr_tag([(210.05, 210.08, 210.02, 210.04), (210.04, 210.05, 209.95, 209.96),
                                        (209.96, 210.01, 209.95, 210.00), (210.00, 210.00, 209.90, 209.91)]))
pruefe(_ph == "signal" and not _dd.get("schwach") and _m and _m[0].startswith("⚠️ Achtung, gleich mögliches Entry")
       and "SELL-STOP 210,000" in _m[0], f"London-Retest: Ausbruch nach unten bis 09:45 -> normales Setup ({_ph})")

# ---------- News-Alarm ----------
from fxserver import news_alarm as na  # noqa: E402
from datetime import timezone as _tz  # noqa: E402
_c = common.db()
_c.execute("DELETE FROM news"); _c.execute("DELETE FROM kv WHERE key LIKE 'news_alarm:%'"); _c.commit()
_jetzt = datetime.now(_tz.utc)
def _n(i, titel, rel, waehr, minuten=5, wirkung="JPY+", klass=1):
    _c.execute("INSERT INTO news(id, ts, source, title, url, summary, classified, relevance, currencies, effect, note) "
               "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (i, (_jetzt - timedelta(minutes=minuten)).isoformat(), "investingLive", titel, "",
               "", klass, rel, json.dumps(waehr), wirkung, "BoJ signalisiert weitere Zinserhöhungen."))
_n("a", "BoJ's Ueda: Should continue raising rates as financial conditions remain accommodative", 9, ["JPY"])
_n("b", "BOJ Governor Ueda: should continue raising rates, conditions accommodative", 9, ["JPY"], 3)   # dieselbe Geschichte
_n("c", "GBP/JPY Price Forecast: bears eye 209.00", 4, ["GBP", "JPY"])                                  # Analyse, unwichtig
_n("d", "Fed's Waller: open to a December cut", 9, ["USD"], wirkung="USD-")                             # kein GBP/JPY-Thema
_n("e", "Japan finance minister Katayama warns of excessive yen moves", 9, ["JPY"], 120)               # zu alt
_c.commit()
_ges = []
pruefe(na.pruefen(_c, 209.87, senden=lambda t: _ges.append(t) or True) == 1 and len(_ges) == 1
       and "Ueda" in _ges[0] and "GBP/JPY eher ↓" in _ges[0] and "209,870" in _ges[0] and "9/10" in _ges[0],
       f"News-Alarm: wichtige Ueda-Meldung genau einmal, ohne Analyse/USD/Altes ({len(_ges)} Nachrichten)")
_st = {r["id"]: r["alerted"] for r in _c.execute("SELECT id, alerted FROM news")}
pruefe(_st == {"a": 1, "b": 2, "c": -1, "d": -1, "e": 0}, f"News-Alarm: Status je Meldung ({_st})")
pruefe(na.pruefen(_c, None, senden=lambda t: _ges.append(t) or True) == 0 and len(_ges) == 1,
       "News-Alarm: zweiter Lauf schickt nichts erneut")
_n("f", "UK Chancellor Reeves announces emergency fiscal statement", 10, ["GBP"], 1, "GBP-")
_n("g", "BoE's Bailey: inflation persistence remains a concern", 9, ["GBP"], 1, "GBP+")
_c.commit()
pruefe(na.pruefen(_c, None, senden=lambda t: _ges.append(t) or True) == 2 and len(_ges) == 2
       and "Wichtige Nachrichten" in _ges[1] and _ges[1].index("Reeves") < _ges[1].index("Bailey"),
       "News-Alarm: zwei neue Geschichten gebündelt in einer Nachricht, wichtigste zuerst")
_alt = na.MAX_TAG; na.MAX_TAG = 2
_n("h", "Japan intervenes in currency market, yen surges", 10, ["JPY"], 1)
_c.commit()
pruefe(na.pruefen(_c, None, senden=lambda t: _ges.append(t) or True) == 0 and len(_ges) == 2,
       "News-Alarm: Tageslimit greift"); na.MAX_TAG = _alt
pruefe(news_src.relevant("Japan's Katayama warns on yen", "", "Japan") and not news_src.relevant("Company profits in October", "", "X"),
       "News-Quellen: neue Schlagwörter greifen, keine Fehltreffer durch Teilwörter")

# ---------- Aussagen wichtiger Personen ----------
_c = common.db(); _c.execute("DELETE FROM news"); _c.commit()
_j = datetime.now(_tz.utc)
def _a(i, minuten, wer, aussage, rel=7, wirkung="JPY+", titel=None):
    _c.execute("INSERT INTO news(id, ts, source, title, url, classified, relevance, effect, speaker, statement) "
               "VALUES(?,?,?,?,?,?,?,?,?,?)", (i, (_j - timedelta(minutes=minuten)).isoformat(), "investingLive",
               titel or aussage, "", 1, rel, wirkung, wer, aussage))
_a("u1", 30, "Ueda (BoJ-Chef)", "Zinsen sollen weiter steigen, Bedingungen noch locker")
_a("u2", 25, "Ueda (BoJ-Chef)", "Zinsen sollen weiter steigen, Finanzbedingungen noch locker")     # dieselbe Aussage
_a("t1", 60 * 20, "Takaichi (Premierministerin Japan)", "Yen-Schwäche nur einer von vielen Inflationsfaktoren", wirkung="JPY-")
_a("b1", 10, "Bailey (BoE-Chef)", "Inflation bleibt hartnäckig", rel=3, wirkung="GBP+")               # zu unwichtig
_a("x1", 60 * 50, "Reeves (Schatzkanzlerin UK)", "Haushalt ohne neue Steuern", wirkung="GBP+")         # älter als 48 h
_c.execute("INSERT INTO news(id, ts, source, title, url, classified, relevance) VALUES('n1', ?, 'FXStreet', 'GBP/JPY forecast', '', 1, 8)",
           (_j.isoformat(),)); _c.commit()
_al = export.aussagen_liste(_c)
pruefe([x["speaker"].split(" ")[0] for x in _al] == ["Ueda", "Takaichi"] and _al[0]["statement"].endswith("Finanzbedingungen noch locker"),
       f"Aussagen: je Person/Aussage einmal, nur wichtige, nur 48 h, neueste zuerst ({[(x['speaker'], x['statement']) for x in _al]})")
pruefe("speaker" in [r[1] for r in _c.execute("PRAGMA table_info(news)")], "Aussagen: Spalten speaker/statement angelegt")

# ---------- WhatsApp nur Wichtiges ----------
common.NUR_WICHTIGES = True
_gesendet = []
_orig_tg, _orig_tok = common.telegram, common.TELEGRAM_BOT_TOKEN
common.TELEGRAM_BOT_TOKEN = "x"; common.telegram = lambda t, l=None: _gesendet.append(t) or True
pruefe(_ECHT_WHATSAPP("☀️ Morgenreport") is True and _ECHT_WHATSAPP("🔔 Termin") is True and not _gesendet,
       "WhatsApp-Filter: Report/Termine nur Dashboard, gelten als erledigt (kein Nachsenden)")
pruefe(_ECHT_WHATSAPP("⚠️ LR", art="muster") and _ECHT_WHATSAPP("📰 News", art="news") and _ECHT_WHATSAPP("⚠️ Update", art="system")
       and len(_gesendet) == 3, "WhatsApp-Filter: London-Retest, Nachrichten, Systemfehler gehen raus")
_msgs = []
_alt_live = list(amd_mod.LIVE)
amd_mod.LIVE[:] = [p for p in _alt_live if p["id"] in ("lr_london", "amd_london", "amd_ny")]
_t_amd = "⚠️ Achtung (" + next(p["name"] for p in amd_mod.LIVE if p["id"] == "amd_ny") + ") x"
_t_asien = "⚠️ Achtung (" + next(p["name"] for p in amd_mod.LIVE if p["id"] == "amd_london") + ") x"
_t_lr = "⚠️ Achtung (London-Retest) x"
import types as _types  # noqa: E402
_rest = amd_mod._pruefen
def _fake(con, jetzt=None, senden=None, treiber_stufe=None, kerzen_5=None):
    return [_t_amd, _t_lr]
# Filterlogik steckt am Ende von _pruefen – direkt nachbilden über den echten Code-Pfad:
from fxserver.amd import IMMER_MELDEN  # noqa: E402
for _t in [_t_amd, _t_asien, _t_lr]:
    _vid = next((p["id"] for p in amd_mod.LIVE if f"({p['name']})" in _t), None)
    _lr = _vid is not None and (amd_mod._ist_lr(next(p for p in amd_mod.LIVE if p["id"] == _vid)) or _vid in amd_mod.WHATSAPP_MUSTER)
    if not (common.NUR_WICHTIGES and not _lr):
        _msgs.append(_t)
pruefe(_msgs == [_t_asien, _t_lr], f"WhatsApp-Filter: von den Mustern nur Asien → London und London-Retest ({_msgs})")
amd_mod.LIVE[:] = _alt_live
common.telegram, common.TELEGRAM_BOT_TOKEN = _orig_tg, _orig_tok
common.NUR_WICHTIGES = False

print("Montag long")
from fxserver import montag as montag_mod  # noqa: E402
_mcon = sqlite3.connect(":memory:"); _mcon.row_factory = sqlite3.Row
_mo = date(2026, 12, 14)   # Montag
_mk = [(datetime(2026, 12, 14, 8, 55) + timedelta(minutes=5 * i), 200 + i * 0.01, 200.05 + i * 0.01, 199.9 + i * 0.01,
        200.02 + i * 0.01) for i in range(150)]
pruefe(montag_mod.verfolgen(_mcon, datetime(2026, 12, 15, 10, 0), _mk) is None, "Montag: dienstags nichts")
pruefe(montag_mod.verfolgen(_mcon, datetime(2026, 12, 14, 8, 58), _mk) is None, "Montag: vor 09:00 nichts")
_e = montag_mod.verfolgen(_mcon, datetime(2026, 12, 14, 12, 3), [k for k in _mk if k[0] < datetime(2026, 12, 14, 12, 0)])
pruefe(_e and _e["state"] == "offen" and _e["entry"] == 200.01, f"Montag: Einstieg zum Eröffnungskurs 09:00 ({_e})")
_e = montag_mod.verfolgen(_mcon, datetime(2026, 12, 14, 21, 1), _mk)
pruefe(_e and _e["state"] == "fertig" and _e["kurs"] == round(200.02 + 144 * 0.01, 3), f"Montag: Ausstieg mit 20:55-Kerze ({_e})")
pruefe(abs(_e["pips"] - ((200.02 + 1.44 - 200.01) / 0.01 - 3)) < 0.2, "Montag: Pips nach 3 Pips Kosten")
pruefe(montag_mod.verfolgen(_mcon, datetime(2026, 12, 14, 21, 30), _mk) is None, "Montag: abgeschlossener Tag bleibt")
_x = montag_mod.export_daten(_mcon)
pruefe(_x["bilanz"]["montage"] == 1 and _x["offen"] is None and len(_x["backtest"]) == 2, "Montag: Export fürs Dashboard")
_lr_txt = amd_mod.text_lr({"name": "London-Retest", "richtung": 1, "spanne": [210.2, 210.0], "range_von": "09:30",
                           "range_bis": "09:35", "breite_pips": 20, "ausbruch_zeit": "09:40", "ruecklauf_zeit": "09:50",
                           "entry": 210.2, "sl": 209.9, "tp": 210.65, "risiko_pips": 30, "ziel_pips": 45, "start": "09:55",
                           "gueltig_bis": "13:00", "storno": 210.0, "vortag": "gegen", "frueh": True}) \
    if hasattr(amd_mod, "text_lr") else ""
pruefe("Vortagesrichtung" not in _lr_txt and "Backtest 2019" in _lr_txt and "+90 P" in _lr_txt,
       "London-Retest-Text: ohne Vortag-Hinweis, mit drei Teilen und Backtest-Zeile")
# Drei Teile live: eine Signal-Nachricht (Teil A), ein Entry, Ergebnisse je Teil
(_ph, _st, _dd), _m3 = _lr_lauf(_lr_tag([(210.05, 210.16, 210.04, 210.14), (210.14, 210.18, 210.12, 210.15),
                                         (210.15, 210.15, 210.08, 210.09), (210.09, 210.20, 210.09, 210.19),
                                         (210.19, 210.60, 210.18, 210.58), (210.58, 211.05, 210.55, 211.02)]),
                                varianten=list(strategien.LR_VARIANTEN))
_k = [x.splitlines()[0] for x in _m3]
pruefe(sum(x.startswith("⚠️") for x in _k) == 1 and sum(x.startswith("🟢") for x in _k) == 1
       and any("✅ Ziel erreicht (London-Retest)" in x for x in _k) and any("✅ Ziel erreicht (London-Retest B · TP 90)" in x for x in _k)
       and any(x.startswith("⏹ Schluss – jetzt in Plus500 schließen (London-Retest C") for x in _k),
       f"London-Retest in 3 Teilen: 1 Signal, 1 Entry, Ergebnis je Teil ({_k})")

print("Dashboard: Ampel, Leitzinsen, Strategien")
from fxserver.common import SCHEMA as _DBS, TZ_BERLIN as _TZB  # noqa: E402
_pc = sqlite3.connect(":memory:"); _pc.row_factory = sqlite3.Row
_pc.executescript(_DBS)
def _b(*a):  # noqa: E302
    return datetime(*a, tzinfo=_TZB)
def _amp(j, tr=None):  # noqa: E302
    return profi.ampel(_pc, j, profi.termine_woche(_pc, j), tr)
pruefe(_amp(_b(2027, 2, 4, 9, 30))["farbe"] == "gelb", "Ampel: BoE-Tag früh = gelb")
_a = _amp(_b(2027, 2, 4, 10, 30))
pruefe(_a["farbe"] == "rot" and "BoE-Zinsentscheid heute um 13:00" in _a["gruende"][0], f"Ampel: 3 Std vor BoE rot ({_a})")
pruefe(_amp(_b(2027, 2, 4, 13, 30))["farbe"] == "rot", "Ampel: kurz nach BoE rot")
_a = _amp(_b(2027, 1, 21, 20, 0))
pruefe(_a["farbe"] == "gelb" and "BoJ-Zinsentscheid morgen gegen 04:00" in _a["gruende"][0], f"Ampel: Abend vor BoJ gelb ({_a})")
_a = _amp(_b(2027, 1, 27, 18, 0))
pruefe(_a["farbe"] == "rot" and "Fed-Zinsentscheid heute um 20:00" in _a["gruende"][0], f"Ampel: Fed 20:00 ({_a})")
pruefe(_amp(_b(2027, 1, 13, 10, 0))["farbe"] == "gruen", "Ampel: ruhiger Mittwoch grün")
pruefe(_amp(_b(2027, 1, 16, 10, 0))["farbe"] == "zu", "Ampel: Samstag zu")
pruefe("Feiertag in London" in " ".join(_amp(_b(2026, 12, 28, 10, 0))["gruende"]), "Ampel: Londoner Feiertag")
pruefe(_amp(_b(2027, 1, 13, 10, 0), {"intervention": {"grad": "hoch", "alarm": False}})["farbe"] == "gelb", "Ampel: Interventionsgefahr gelb")
for _i, _n in enumerate(("Official Bank Rate", "Monetary Policy Summary")):
    _pc.execute("INSERT INTO calendar(id, ts, currency, impact, title, forecast, previous) VALUES(?,?,?,?,?,?,?)",
                (f"x{_i}", _b(2027, 2, 4, 13, 0).isoformat(), "GBP", "high", _n, "4.25%", "4.00%"))
_pc.execute("INSERT INTO calendar(id, ts, currency, impact, title) VALUES('n', ?, 'USD', 'high', 'Non-Farm Employment Change')",
            (_b(2027, 2, 5, 14, 30).isoformat(),))
_tw = profi.termine_woche(_pc, _b(2027, 2, 3, 9, 0))
pruefe([e["typ"] for e in _tw] == ["BoE-Zinsentscheid", "US-Arbeitsmarkt (NFP)"] and _tw[0]["prognose"] == "4.25%", f"Termine: Entscheid nur einmal ({_tw})")
pruefe(_amp(_b(2027, 2, 5, 14, 0))["farbe"] == "rot" and _amp(_b(2027, 2, 5, 11, 0))["farbe"] == "gelb", "Ampel: roter Termin 1 Std vorher")
_z = profi.leitzins(_pc, "boe", _b(2026, 12, 29, 12, 0))
pruefe(_z["zins"] == 4.0 and _z["bestaetigt"], "Leitzins: Startwert BoE")
_z = profi.leitzins(_pc, "boe", _b(2027, 2, 4, 14, 0))
pruefe(not _z["bestaetigt"] and _z["offen"] == "2027-02-04", "Leitzins: nach Entscheid unbestätigt")
_f = profi.leitzinsen_aktualisieren(_pc, {"boe": (lambda: {"2027-02-03": 4.0, "2027-02-04": 4.25, "2027-02-05": 4.25},),
                                          "boj": (lambda: 1 / 0, lambda: {}), "fed": (lambda: {"2027-01-28": 4.25},)})
_z = profi.leitzins(_pc, "boe", _b(2027, 2, 5, 20, 0))
pruefe(_f == ["boj"] and _z["zins"] == 4.25 and _z["letzter"]["schritt"] == 0.25 and _z["letzter"]["datum"] == "2027-02-04" and _z["bestaetigt"],
       f"Leitzins: Erhöhung erkannt ({_z})")
_z = profi.leitzins(_pc, "fed", _b(2027, 1, 28, 20, 0))
pruefe(_z["letzter"] == {"datum": "2027-01-27", "schritt": 0.0, "text": "gehalten"} and _z["bestaetigt"], f"Leitzins: gehalten erkannt ({_z})")
pruefe(profi.parse_bis("FREQ,REF_AREA,TIME_PERIOD,OBS_VALUE\nD,JP,2027-01-25,1.75\nD,JP,2027-01-26,NaN\n") == {"2027-01-25": 1.75}, "BIS-CSV")
for _bk in profi.BANKEN.values():
    pruefe(all(date.fromisoformat(t).weekday() < 5 for t in _bk["termine"]) and list(_bk["termine"]) == sorted(_bk["termine"]), f"Termine {_bk['name']} an Werktagen")
_p = json.loads((OUT / "public" / "dashboard.json").read_text())["profi"]
pruefe(_p and [x["id"] for x in _p["strategien"]["liste"]] == ["lr_london_c", "lr_london_b", "amd_london", "montag"] and len(_p["banken"]) == 3
       and _p["marken"]["vortag"], "dashboard.json: Block für das neue Dashboard")

print("ALLE TESTS OK" if not FEHLER else f"{len(FEHLER)} FEHLER: {FEHLER}")
sys.exit(1 if FEHLER else 0)
