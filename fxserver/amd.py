"""AMD-Muster (Akkumulation – Manipulation – Distribution) live verfolgen.

Jede Minute (refresh.py): 15-Min-Kerzen des laufenden FX-Tags aus live.json -> strategien.amd_erkennen
für beide Varianten (Asien → London, London → New York). Nachricht bei
  - Verdacht (Fehlausbruch läuft, noch nicht zurück in der Spanne)
  - Signal (Kerze schließt zurück in der Spanne -> Entry/SL/TP in Gegenrichtung)
  - Entwarnung (echter Ausbruch / kein Rücklauf / keine Bestätigung)
  - bei 3-6-9: Limit gefüllt bzw. Limit verfallen (kein Trade)
  - London-Retest: Vorwarnung beim Rücklauf in die Range (mit Stop-Order), Entry ausgelöst, Kein Trade
  - Ziel / Stop / Tagesende
Abschluss mit vollständigen Tiingo-15-Min-Kerzen um 23:05 (evaluate.py). Die Regeln sind identisch mit
dem Backtest (backtest.py, Variante amd_london / amd_ny). WhatsApp nur für Varianten mit ✅ im Backtest,
außer IMMER_MELDEN (Standard: alle live verfolgten): Vorwarnung mit geschätztem Entry/SL/TP, Signal mit
den letzten Ergebnissen, Entwarnung und die TP/SL-Meldung.
Keine Anlageberatung.
"""
from __future__ import annotations

import json
from datetime import datetime, time, timedelta, timezone

from . import forecast
from .common import TZ_BERLIN, de_zahl, fx_tag, fx_tag_ende, get_logger, jetzt_berlin
from .strategien import (AMD_VARIANTEN, LR_VARIANTEN, PIP, Z369_VARIANTEN, amd_erkennen, amd_setup, lr_erkennen,
                         lr_setup, lr_zeiten, simuliere, tm, z369_erkennen, z369_setup, z369_zeiten)

log = get_logger("amd")
KOSTEN_PIPS = 3.0
SCHEMA = """CREATE TABLE IF NOT EXISTS amd (
  date TEXT, variante TEXT, phase TEXT, data_json TEXT, state TEXT, trade_json TEXT, result_json TEXT, updated TEXT,
  PRIMARY KEY (date, variante)
);"""
RICHTUNG = {1: "LONG", -1: "SHORT"}
# live verfolgt: beide AMD-Varianten, je Zeitzone die Standard-Variante der 3-6-9 Time Map (Rücklauf, 2R)
# und der London-Retest (Range 30 Min nach London-Open, seit 14.11.2026)
LIVE = AMD_VARIANTEN + [p for p in Z369_VARIANTEN if p["live"]] + [p for p in LR_VARIANTEN if p["live"]]
ALLE_MELDEN = __import__("os").getenv("MUSTER_ALLE_MELDEN", "0") == "1"
# Varianten, die immer per WhatsApp melden – Vorwarnung, Entry, Ergebnis –, auch ohne ✅ im Backtest.
# Fatihs Wunsch: erst Asien → London (29.10.2026), seit 01.11.2026 alle live verfolgten AMD- und 3-6-9-Muster.
# Anpassbar über MUSTER_IMMER=amd_london,amd_ny ("keine" = nur Varianten mit ✅).
_IMMER_ENV = __import__("os").getenv("MUSTER_IMMER", "alle").strip()
# Muster, die trotz "nur Wichtiges" per WhatsApp kommen (neben London-Retest). Fatih, 30.11.2026: Asien → London.
WHATSAPP_MUSTER = {x.strip() for x in __import__("os").getenv("WHATSAPP_MUSTER", "amd_london").split(",") if x.strip()}
IMMER_MELDEN = ({p["id"] for p in LIVE} if _IMMER_ENV == "alle" else set() if _IMMER_ENV == "keine"
                else {v.strip() for v in _IMMER_ENV.split(",") if v.strip()})
GRUND_TEXT = {"tp": "✅ TP", "sl": "❌ SL", "zeit": "⏹ Tagesende"}


def bewaehrt(vid: str) -> tuple[bool, dict | None]:
    """WhatsApp nur für Varianten, die im letzten Wochen-Backtest nach Kosten klar positiv waren (✅)."""
    from .backtest import urteil
    from .common import PUBLIC_DIR
    try:
        k = json.loads((PUBLIC_DIR / "backtest.json").read_text())["setups"][vid]["kennzahlen"]
    except (OSError, ValueError, KeyError):
        return False, None
    return urteil(k)[0] == "✅", k


def _ist369(p_or_d) -> bool:
    return str(p_or_d.get("variante") or p_or_d.get("id", "")).startswith("z369")


def _ist_lr(p_or_d) -> bool:
    return str(p_or_d.get("variante") or p_or_d.get("id", "")).startswith("lr_")


def _familie(p_or_d) -> str:
    return "369" if _ist369(p_or_d) else "lr" if _ist_lr(p_or_d) else "amd"


def tp2_text(d: dict) -> str:
    """Zweites Ziel (3-6-9: Gegenseite der Spanne). Liegt es näher als das Hauptziel, ist es ein Zwischenziel."""
    naeher = abs(d["tp2"] - d["entry"]) < abs(d["tp"] - d["entry"])
    return f"{'Zwischenziel' if naeher else 'TP2'} {de_zahl(d['tp2'])}" + (" (Gegenseite der Spanne)" if _ist369(d) else "")


def text_lr(d: dict, historie: str | None = None) -> str:
    """London-Retest: Kurs ist nach dem Ausbruch zurück in der Range -> Stop-Order an der Ausbruchskante."""
    r = d["richtung"]
    hoch, tief = d["spanne"]
    z = [f"⚠️ Achtung, gleich mögliches Entry ({d['name']}) {d['ruecklauf_zeit']}",
         f"Range {d['range_von']}–{d['range_bis']}: {de_zahl(tief)} – {de_zahl(hoch)} ({d['breite_pips']:.0f} P). "
         f"Ausbruch nach {'oben' if r > 0 else 'unten'} ({d['ausbruch_zeit']}), jetzt zurück in der Range.",
         f"{'BUY' if r > 0 else 'SELL'}-STOP {de_zahl(d['entry'])} – in 3 gleich großen Teilen:",
         *_lr_teile(d),
         f"Order erst ab {d['start']} anlegen (nächste 5-Min-Kerze) – im Backtest besser als sofort." if d.get("start") else "",
         f"Gültig bis {d['gueltig_bis']}. Läuft der Kurs vorher bis {de_zahl(d['storno'])} (Gegenseite der Range), "
         f"Order löschen – dann kein Trade."]
    z = [x for x in z if x]
    # Vortagesrichtung: Hinweis entfernt (Dez. 2026) – mit realistischer Füllung 2019–2026 kein Unterschied.
    # TP-90-Hinweis für frühe Longs entfällt seit 21.12.2026: Teil B hat immer TP 90.
    if historie:
        z.append(historie)
    z.append(LR_LANGZEIT)
    z.append("Keine Anlageberatung.")
    return "\n".join(z)


def vortag_richtung(con, heute: str) -> int:
    """+1/-1: Richtung des letzten ausgewerteten FX-Tags (Eröffnung -> Schluss), 0 wenn unbekannt oder älter als 4 Tage."""
    try:
        r = con.execute("SELECT date, open, close FROM evaluations WHERE date < ? AND open IS NOT NULL AND close IS NOT NULL "
                        "ORDER BY date DESC LIMIT 1", (heute,)).fetchone()
    except Exception:  # noqa: BLE001
        return 0
    if not r or (datetime.fromisoformat(heute) - datetime.fromisoformat(r[0])).days > 4 or r[2] == r[1]:
        return 0
    return 1 if r[2] > r[1] else -1


def _hm(s: str) -> time:
    return time(int(s[:2]), int(s[3:]))


def kerzen_15(kerzen_5: list[tuple], jetzt: datetime) -> list[tuple]:
    """5-Min-Kerzen -> abgeschlossene 15-Min-Kerzen (Startzeit Berlin, naiv)."""
    gruppen: dict[datetime, list] = {}
    for t, o, h, l, c in kerzen_5:
        start = t.replace(minute=t.minute - t.minute % 15, second=0, microsecond=0)
        g = gruppen.get(start)
        if g is None:
            gruppen[start] = [o, h, l, c]
        else:
            g[1], g[2], g[3] = max(g[1], h), min(g[2], l), c
    jetzt_naiv = jetzt.astimezone(TZ_BERLIN).replace(tzinfo=None)
    return [(t, *v) for t, v in sorted(gruppen.items()) if t + timedelta(minutes=15) <= jetzt_naiv]


def _db(con):
    con.executescript(SCHEMA)
    return con


def _atr(con, heute: str) -> float | None:
    from .setup import tage_bis
    return forecast.atr14(tage_bis(con, heute))


def _variante(vid: str) -> dict:
    return next(p for p in AMD_VARIANTEN + Z369_VARIANTEN + LR_VARIANTEN if p["id"] == vid)


def verlauf(con, vid: str, vor_datum: str | None = None, n: int = 5) -> list[dict]:
    """Letzte abgeschlossene Live-Signale einer Variante (neueste zuerst): date, richtung, grund, pips.
    Nimmt das Tiingo-Endergebnis (23:05, nach Kosten), sonst den Live-Stand (TP/SL/Tagesende)."""
    _db(con)
    sql = "SELECT * FROM amd WHERE variante=? AND phase='signal'" + (" AND date<?" if vor_datum else "") + " ORDER BY date DESC"
    erg = []
    for r in con.execute(sql, (vid, vor_datum) if vor_datum else (vid,)):
        res = json.loads(r["result_json"]) if r["result_json"] else None
        tr = json.loads(r["trade_json"]) if r["trade_json"] else None
        quelle = res if res and res.get("grund") in GRUND_TEXT else (tr if r["state"] in GRUND_TEXT and tr else None)
        if not quelle:
            continue
        erg.append({"date": r["date"], "richtung": quelle.get("richtung") or json.loads(r["data_json"])["richtung"],
                    "grund": quelle["grund"], "pips": quelle.get("pips")})
        if len(erg) >= n:
            break
    return erg


def _vz(x: float, d: int = 0) -> str:
    """Vorzeichen-Zahl im deutschen Format: +32 / −5,7."""
    return f"{x:+.{d}f}".replace(".", ",").replace("-", "−")


LR_LANGZEIT = ("Backtest 2019–Nov. 2026, Pips je Teil (2019–Mai 24 / Juni 24–Nov. 26): A −706 / +2452, "
               "B +1640 / +2796, C +2190 / +3183. Nur ~40 % Treffer bei B/C, Serien bis 10 Verluste möglich.")


def _lr_teile(d: dict) -> list[str]:
    """Die drei Teil-Orders des London-Retests (gleicher Einstieg, verschiedene Ausstiege)."""
    from .strategien import LR_TEILE
    r, e = d["richtung"], d["entry"]
    z = []
    for t, p in LR_TEILE.items():
        sl = de_zahl(round(e - r * p["sl_pips"] * PIP, 3))
        if p["tp_pips"] >= 150:
            z.append(f"{t}: SL {sl} (−{p['sl_pips']:.0f} P) | kein TP – um 21:00 schließen")
        else:
            z.append(f"{t}: SL {sl} (−{p['sl_pips']:.0f} P) | TP {de_zahl(round(e + r * p['tp_pips'] * PIP, 3))} "
                     f"(+{p['tp_pips']:.0f} P)")
    z.append("Größe z. B. 3 × 20.000 £ bei 10.000 € Konto (≈ 1 % Risiko gesamt). SL/TP sofort beim Anlegen setzen.")
    return z


def _kurz_datum(d: str) -> str:
    return f"{d[8:10]}.{d[5:7]}."


def historie_text(con, vid: str, vor_datum: str | None = None) -> str:
    """Kurzer Block für die WhatsApp: letzte Live-Ergebnisse + Backtest-Bilanz der Variante."""
    z = []
    live = verlauf(con, vid, vor_datum)
    if live:
        z.append("Letzte Signale live:")
        z += [f"• {_kurz_datum(t['date'])} {RICHTUNG.get(t['richtung'], '?')} {GRUND_TEXT[t['grund']]}"
              + (f" {_vz(t['pips'])} P" if t.get("pips") is not None else "") for t in live]
    else:
        z.append("Letzte Signale live: noch keine abgeschlossenen.")
    ok, k = bewaehrt(vid)
    if k and k.get("n"):
        from .backtest import urteil
        z.append(f"Backtest 2 J.: {k['n']} Trades, {de_zahl(k.get('tp_quote', k.get('trefferquote', 0)), 0)} % TP, "
                 f"Ø {_vz(k.get('avg_pips', 0), 1)} P nach Kosten {urteil(k)[0]}")
        try:
            from .common import PUBLIC_DIR
            bt = json.loads((PUBLIC_DIR / "backtest.json").read_text())["setups"][vid].get("letzte", [])[-5:]
        except (OSError, ValueError, KeyError):
            bt = []
        if bt:
            z.append("Backtest letzte 5: " + ", ".join(
                f"{_kurz_datum(t['date'])} {GRUND_TEXT.get(t['grund'], t['grund'])}" for t in reversed(bt)))
        if not ok:
            z.append("Im Backtest nicht profitabel → nur kleine Größe.")
    return "\n".join(z)


def text_verdacht(d: dict) -> str:
    """Vorwarnung: Der Fehlausbruch/Sweep ist da, es fehlt nur noch der Auslöser. Mit geschätztem Entry/SL/TP."""
    p = _variante(d["variante"])
    oben = d["sweep_seite"] > 0
    r = -d["sweep_seite"]
    seite = "SHORT" if oben else "LONG"
    extrem = d["sweep_extrem"]
    hoch, tief = d["spanne"][0], d["spanne"][1]
    sl = extrem + d["sweep_seite"] * p["sl_puffer_pips"] * PIP
    if _ist369(d):
        mss = d.get("mss")
        if mss is None:
            return (f"⚠️ Achtung, gleich mögliches Entry ({d['name']})\nSweep {'über das Hoch' if oben else 'unter das Tief'} "
                    f"bis {de_zahl(extrem)} ({d['sweep_zeit']}). Signal nur nach kräftigem Strukturbruch bis {d['bis']}.")
        entry = mss + d["sweep_seite"] * 0.5 * abs(extrem - mss)
        tp = entry + r * p["tp_r"] * abs(entry - sl)
        return (f"⚠️ Achtung, gleich mögliches Entry ({d['name']})\n"
                f"Spanne {d['range_von']}–{d['range_bis']}: {de_zahl(tief)} – {de_zahl(hoch)}. "
                f"Sweep {'über das Hoch' if oben else 'unter das Tief'} bis {de_zahl(extrem)} ({d['sweep_zeit']}).\n"
                f"Auslöser: kräftige 5-Min-Kerze schließt bis {d['bis']} {'unter' if oben else 'über'} {de_zahl(mss)}.\n"
                f"Dann {seite}-Limit ca. {de_zahl(entry)} | SL ca. {de_zahl(sl)} | TP ca. {de_zahl(tp)} ({p['tp_r']:.0f}R)\n"
                f"Noch nicht einsteigen – die genauen Werte kommen mit dem Signal.")
    rand, gegen = (hoch, tief) if oben else (tief, hoch)
    sweep = datetime.combine(datetime(2000, 1, 1).date(), _hm(d["sweep_zeit"]))
    frist = min((sweep + timedelta(minutes=15 * p["max_kerzen"])).time(), _hm(d["manip_bis"]),
                key=lambda t: (t.hour * 60 + t.minute - 23 * 60) % 1440)
    return (f"⚠️ Achtung, gleich mögliches Entry ({d['name']})\n"
            f"Akkumulation {d['range_von']}–{d['range_bis']}: {de_zahl(tief)} – {de_zahl(hoch)} ({d['breite_pips']:.0f} P). "
            f"Fehlausbruch {'über das Hoch' if oben else 'unter das Tief'} bis {de_zahl(extrem)} ({d['sweep_zeit']}).\n"
            f"Auslöser: eine 15-Min-Kerze schließt bis {frist:%H:%M} wieder {'unter' if oben else 'über'} {de_zahl(rand)}.\n"
            f"Dann {seite} ca. {de_zahl(rand)} | SL ca. {de_zahl(sl)} | TP {de_zahl(gegen)}\n"
            f"Noch nicht einsteigen – erst nach dem Kerzenschluss. Läuft der Kurs weiter, wandert der SL mit.")


def signal_schluss(d: dict) -> str:
    """Uhrzeit, zu der das Signal feststand: Schluss der Signal-Kerze (3-6-9: 5 Min, AMD: 15 Min nach Start)."""
    if d.get("signal_schluss"):
        return d["signal_schluss"]
    if _ist_lr(d):
        return d["signal_zeit"]
    t = datetime.combine(datetime(2000, 1, 1).date(), _hm(d["signal_zeit"]))
    return (t + timedelta(minutes=5 if _ist369(d) else 15)).strftime("%H:%M")


def text_signal(d: dict, treiber_stufe: int | None = None, historie: str | None = None) -> str:
    r = d["richtung"]
    z = [f"🎯 {'3-6-9' if _ist369(d) else 'AMD'}-Signal {RICHTUNG[r]} ({d['name']}) {signal_schluss(d)}",
         f"{'Limit-Entry' if d.get('typ') == 'limit' else 'Entry ~'} {de_zahl(d['entry'])} | SL {de_zahl(d['sl'])} (−{d['risiko_pips']} P) | "
         f"TP {de_zahl(d['tp'])} (+{d['ziel_pips']} P) | {tp2_text(d)}",
         (f"Sweep {'unter' if d['sweep_seite'] < 0 else 'über'} die Spanne bis {de_zahl(d['sweep_extrem'])}, Strukturbruch "
          f"{'über' if r > 0 else 'unter'} {de_zahl(d['mss'])} (Kerze bis {signal_schluss(d)}). Limit gültig bis {d['gueltig_bis']}."
          if _ist369(d) else
          f"Fehlausbruch {'unter' if d['sweep_seite'] < 0 else 'über'} die Spanne bis {de_zahl(d['sweep_extrem'])}, "
          f"jetzt zurück drin → Distribution Richtung {'Hoch' if r > 0 else 'Tief'} der Spanne.")]
    if treiber_stufe:
        z.append("Treiber stützen die Richtung." if treiber_stufe * r > 0 else
                 "Achtung: Treiber zeigen in die Gegenrichtung → halbe Größe oder auslassen.")
    if historie:
        z.append(historie)
    z.append("Neue Regel, Trefferquote wird gemessen. Keine Anlageberatung.")
    return "\n".join(z)


def _trade(d: dict, kerzen: list[tuple], laufend: bool, kosten: float = 0.0):
    p = _variante(d["variante"])
    setup = (z369_setup(d, p) if _ist369(d) else lr_setup(d, p) if _ist_lr(d) else amd_setup(d, p, _hm(d["start"])))
    return simuliere(setup, kerzen, kosten, d.get("date", ""), laufend=laufend)


def _trade_dict(tr) -> dict | None:
    if tr is None:
        return None
    return {"richtung": tr.richtung, "entry": tr.entry, "sl": tr.sl, "tp": tr.tp,
            "t_entry": tr.t_entry.strftime("%H:%M") if tr.t_entry else None, "exit": tr.exit,
            "t_exit": tr.t_exit.strftime("%H:%M") if tr.t_exit else None, "grund": tr.grund,
            "pips": tr.pips if tr.exit is not None else None}


def pruefen(con, jetzt: datetime | None = None, senden=None, treiber_stufe: int | None = None,
            kerzen_5: list[tuple] | None = None) -> list[str]:
    """Ein Durchlauf unter Dateisperre: Der Muster-Wächter (alle 5 s) und der Minuten-Lauf (refresh) können sich
    so nicht überholen – jede Meldung geht genau einmal raus."""
    import fcntl
    from .common import DATA_DIR
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        sperre = open(DATA_DIR / "muster.lock", "w")
    except OSError:
        return _pruefen(con, jetzt, senden, treiber_stufe, kerzen_5)
    with sperre:
        fcntl.flock(sperre, fcntl.LOCK_EX)
        try:
            return _pruefen(con, jetzt, senden, treiber_stufe, kerzen_5)
        except Exception as e:   # Fehler fürs Dashboard festhalten (sonst steht er nur im Server-Log)
            import traceback
            try:
                (DATA_DIR / "muster_fehler.json").write_text(json.dumps(
                    {"zeit": jetzt_berlin().strftime("%d.%m. %H:%M:%S"), "tag": fx_tag(jetzt_berlin()).isoformat(),
                     "fehler": f"{type(e).__name__}: {e}", "ort": traceback.format_exc().strip().splitlines()[-3:-1]}))
            except OSError:
                pass
            raise


def _pruefen(con, jetzt: datetime | None = None, senden=None, treiber_stufe: int | None = None,
             kerzen_5: list[tuple] | None = None) -> list[str]:
    """Ein Durchlauf: erkennt Phasen, verfolgt Trades, schickt Meldungen bei Wechseln. Gibt die Texte zurück."""
    from .setup import kerzen_live
    _db(con)
    jetzt = jetzt or jetzt_berlin()
    heute = fx_tag(jetzt).isoformat()
    k5 = kerzen_5 if kerzen_5 is not None else kerzen_live(jetzt)
    kerzen = kerzen_15(k5, jetzt)
    atr = _atr(con, heute)
    if not kerzen or not atr:
        return []
    texte = []
    jetzt_naiv = jetzt.astimezone(TZ_BERLIN).replace(tzinfo=None)
    k5_fertig = [k for k in k5 if k[0] + timedelta(minutes=5) <= jetzt_naiv]
    for p in LIVE:
        row = con.execute("SELECT * FROM amd WHERE date=? AND variante=?", (heute, p["id"])).fetchone()
        alt = dict(row) if row else None
        if alt and alt["phase"] == "signal":
            d = json.loads(alt["data_json"])
            ende = _hm(d.get("gueltig_bis") or d["start"])
            # "verfallen" ist erst nach dem Einstiegsfenster endgültig: so korrigiert sich ein zu früh gesetzter
            # Verfall von selbst (16.11.2026: montags galten Sonntagskerzen als "nach dem Fenster").
            if alt["state"] in ("tp", "sl", "zeit") or (alt["state"] == "verfallen" and tm(jetzt_naiv) > tm(ende)):
                continue
            tr = _trade(d, k5, laufend=True)   # 5-Min-Kerzen: Ziel/Stop schneller erkannt
            storno = d.get("storno")
            storniert = tr is None and storno is not None and any(
                tm(k[0]) >= tm(_hm(d["start"])) and ((d["richtung"] > 0 and k[3] <= storno) or (d["richtung"] < 0 and k[2] >= storno))
                for k in k5)
            if tr is None:   # verfallen erst, wenn eine Kerze nach dem Entry-Fenster begonnen hat (wie simuliere)
                neu_state = "verfallen" if storniert or any(tm(k[0]) > tm(ende) for k in k5) else "wartet"
            else:
                neu_state = "läuft" if tr.grund == "offen" else tr.grund
            if neu_state != alt["state"]:
                con.execute("UPDATE amd SET state=?, trade_json=?, updated=? WHERE date=? AND variante=?",
                            (neu_state, json.dumps(_trade_dict(tr)), jetzt.isoformat(), heute, p["id"]))
                limit, stop = d.get("typ") == "limit", d.get("typ") == "stop"
                if neu_state == "verfallen":
                    if storniert:
                        grund = f"Kurs ist vor dem Einstieg bis {de_zahl(storno)} (Gegenseite) gelaufen – Order löschen."
                    elif limit or stop:
                        grund = (f"{'Limit' if limit else 'Stop-Order'} {de_zahl(d['entry'])} bis {d['gueltig_bis']} "
                                 f"nicht erreicht – Order löschen.")
                    else:
                        grund = "Einstieg nicht zustande gekommen (keine Kurse zur Einstiegszeit)."
                    texte.append(f"⏹ Kein Trade ({d['name']}): {grund}")
                elif neu_state == "wartet" and alt["state"] == "verfallen":
                    texte.append(f"↩️ Korrektur ({d['name']}): Die Order ist doch noch gültig – "
                                 f"{'Limit' if limit else 'Stop-Order' if stop else 'Entry'} {de_zahl(d['entry'])} bis {d.get('gueltig_bis') or d['start']}.")
                elif (limit or stop) and alt["state"] in ("wartet", "verfallen"):   # Order gefüllt (auch wenn es direkt bis TP/SL lief)
                    texte.append(f"🟢 {'Limit gefüllt' if limit else 'Entry ausgelöst'} ({d['name']}): {RICHTUNG[tr.richtung]} "
                                 f"{de_zahl(tr.entry)} um {tr.t_entry:%H:%M} | SL {de_zahl(tr.sl)} | TP {de_zahl(tr.tp)}")
                if neu_state in ("tp", "sl", "zeit"):
                    symbol = {"tp": "✅ Ziel erreicht", "sl": "❌ Stop erreicht", "zeit": "⏹ Schluss – jetzt in Plus500 schließen"}[neu_state]
                    txt = (f"{symbol} ({d['name']}): {RICHTUNG[tr.richtung]} {de_zahl(tr.entry)} → "
                           f"{de_zahl(tr.exit)} = {tr.pips:+.0f} Pips | {tr.t_exit:%H:%M}")
                    bisher = verlauf(con, p["id"], n=20)
                    if bisher:
                        tp_n = sum(1 for t in bisher if t["grund"] == "tp")
                        sl_n = sum(1 for t in bisher if t["grund"] == "sl")
                        summe = sum(t["pips"] or 0 for t in bisher)
                        txt += (f"\nBilanz live (letzte {len(bisher)}): {tp_n}× TP, {sl_n}× SL, "
                                f"{len(bisher) - tp_n - sl_n}× Tagesende, Summe {_vz(summe)} Pips")
                    texte.append(txt)
            continue
        if _ist369(p):
            erg = z369_erkennen(k5_fertig, atr, p, heute)
        elif _ist_lr(p):   # laufende Kerze mit: Rücklauf in die Range sofort melden
            erg = lr_erkennen(k5, atr, p, heute, letzte_offen=len(k5) > len(k5_fertig))
        else:
            erg = amd_erkennen(kerzen, atr, p)
        if not erg or not k5_fertig:
            continue
        erg["date"] = heute
        if erg["phase"] == "signal":
            erg["signal_schluss"] = signal_schluss(erg)
            if _ist_lr(p):   # Hinweise für die Nachricht (ändern die Order nicht)
                vr = vortag_richtung(con, heute)
                if vr:
                    erg["vortag"] = "gegen" if vr * erg["richtung"] < 0 else "mit"
                rb = _hm(erg["range_bis"])   # früh = Ausbruchskerze beginnt in den ersten 10 Min nach der Range
                erg["frueh"] = _hm(erg["ausbruch_zeit"]) < (datetime.combine(jetzt.date(), rb)
                                                             + timedelta(minutes=p.get("frueh_min", 10))).time()
        alt_phase = alt["phase"] if alt else None
        if erg["phase"] == alt_phase:
            if alt and alt["data_json"] != json.dumps(erg):   # z. B. tieferes Extrem während der Manipulation
                con.execute("UPDATE amd SET data_json=?, updated=? WHERE date=? AND variante=?",
                            (json.dumps(erg), jetzt.isoformat(), heute, p["id"]))
            continue
        if alt_phase == "kein":
            continue   # pro Tag und Variante ist "kein" endgültig
        con.execute("INSERT OR REPLACE INTO amd(date, variante, phase, data_json, state, updated) VALUES(?,?,?,?,?,?)",
                    (heute, p["id"], erg["phase"], json.dumps(erg), "wartet" if erg["phase"] == "signal" else "-",
                     jetzt.isoformat()))
        if erg["phase"] == "manipulation":
            texte.append(text_verdacht(erg))
        elif erg["phase"] == "signal":
            alter = ((jetzt_naiv - datetime.combine(jetzt_naiv.date(), _hm(erg["ruecklauf_zeit"]))).total_seconds() / 60
                     if _ist_lr(p) else 0)
            if alter > 10:   # z. B. nach einem Neustart: verspätete Vorwarnung wäre irreführend
                texte.append(f"ℹ️ Nachtrag ({erg['name']}): Der Rücklauf war schon um {erg['ruecklauf_zeit']} – erst jetzt erkannt. "
                             f"Das ist KEIN neues Signal, bitte nicht mehr handeln.")
            else:
                texte.append(text_lr(erg, historie_text(con, p["id"], heute)) if _ist_lr(p)
                             else text_signal(erg, treiber_stufe, historie_text(con, p["id"], heute)))
        elif erg["phase"] == "kein" and alt_phase == "manipulation":
            texte.append(f"⏹ Entwarnung ({erg['name']}): kein Entry – {erg['grund']}.")
        elif erg["phase"] == "kein" and erg.get("schwach"):
            texte.append(f"⚠️ Schwaches Setup ({erg['name']}): Ausbruch nach unten erst um {erg['ausbruch_zeit']} – "
                         f"laut Regel auslassen, keine Order. (Im Backtest nur ~44 % Treffer.)")
    con.commit()
    if texte and senden:
        for t in texte:
            vid = next((p["id"] for p in LIVE if f"({p['name']})" in t), None)
            teil = next((p.get("teil") for p in LIVE if p["id"] == vid), None)
            if teil in ("B", "C") and not t.startswith(("✅", "❌", "⏹ Schluss")):
                log.info("Teil %s: nur Ergebnis per WhatsApp (Signal kommt mit Teil A): %s", teil, t.splitlines()[0])
                continue
            ok, _ = bewaehrt(vid) if vid else (False, None)
            immer = vid in IMMER_MELDEN   # Vorwarnung, Entry, Entwarnung und Ergebnis
            from .common import NUR_WICHTIGES
            lr_var = vid is not None and (_ist_lr(next(p for p in LIVE if p["id"] == vid)) or vid in WHATSAPP_MUSTER)
            if NUR_WICHTIGES and not lr_var:
                log.info("Nur Dashboard (WhatsApp nur für London-Retest und %s): %s", ", ".join(WHATSAPP_MUSTER), t.splitlines()[0])
            elif ok or ALLE_MELDEN or immer:
                senden(t)
            else:
                log.info("Nur Dashboard (Backtest nicht positiv): %s", t.splitlines()[0])
    return texte


def abschliessen(con) -> None:
    """Signale abgeschlossener FX-Tage abrechnen: Einstieg wie live gesehen, Verlauf mit Tiingo-Kerzen + 3 Pips Kosten."""
    from .setup import ergebnis_mit_kosten, tiingo_tag
    _db(con)
    jetzt = datetime.now(timezone.utc)
    for row in con.execute("SELECT * FROM amd WHERE phase='signal' AND result_json IS NULL ORDER BY date").fetchall():
        tag = datetime.fromisoformat(row["date"]).date()
        if fx_tag_ende(tag) > jetzt:
            continue
        d = json.loads(row["data_json"])
        live_tr = json.loads(row["trade_json"]) if row["trade_json"] else None
        if row["state"] in ("verfallen", "wartet") and not live_tr:
            # Live nie gefüllt: so hast du es gesehen, so wird es gezählt – auch wenn Tiingo-Kerzen die Order
            # knapp berühren (andere Datenquelle, Mittel- statt Kauf-/Verkaufskurs).
            erg, state = {"grund": "kein_entry", "quelle": "live"}, "verfallen"
        else:
            try:
                kerzen = tiingo_tag(tag, "15min" if _familie(d) == "amd" else "5min")
            except Exception as e:  # noqa: BLE001
                log.warning("AMD-Abschluss %s: %s", row["date"], e)
                continue
            tr = _trade(d, kerzen, laufend=False, kosten=KOSTEN_PIPS)
            if tr:
                erg, state = _trade_dict(tr), tr.grund
            elif live_tr and live_tr.get("exit") is not None:
                erg, state = ergebnis_mit_kosten(live_tr, KOSTEN_PIPS), live_tr["grund"]
            else:
                erg, state = {"grund": "kein_entry"}, "verfallen"
        con.execute("UPDATE amd SET result_json=?, state=? WHERE date=? AND variante=?",
                    (json.dumps(erg), state, row["date"], row["variante"]))
    con.commit()


def bilanz(con) -> dict:
    _db(con)
    pips = [json.loads(r["result_json"]).get("pips") for r in con.execute(
        "SELECT result_json FROM amd WHERE result_json IS NOT NULL")]
    pips = [p for p in pips if p is not None]
    n = len(pips)
    return {"signale": con.execute("SELECT COUNT(*) FROM amd WHERE phase='signal'").fetchone()[0], "trades": n,
            "treffer_pct": round(100 * sum(1 for p in pips if p > 0) / n) if n else None,
            "summe_pips": round(sum(pips)) if n else 0, "avg_pips": round(sum(pips) / n, 1) if n else None}


def export_daten(con, jetzt: datetime) -> dict:
    _db(con)
    heute = fx_tag(jetzt).isoformat()
    heute_rows = {r["variante"]: r for r in con.execute("SELECT * FROM amd WHERE date=?", (heute,))}
    varianten = []
    for p in LIVE:
        r = heute_rows.get(p["id"])
        if _ist369(p):
            a, m, dz, *_ = z369_zeiten(heute, p["tz"])
        elif _ist_lr(p):
            a, m, dz = lr_zeiten(heute, p)
        else:
            a, m, dz = p["range_von"], p["range_bis"], p["manip_bis"]
        ok, k = bewaehrt(p["id"])
        varianten.append({"id": p["id"], "name": p["name"], "familie": _familie(p),
                          "bewaehrt": ok, "immer": p["id"] in IMMER_MELDEN, "backtest": k, "range_von": a.strftime("%H:%M"),
                          "range_bis": m.strftime("%H:%M"), "manip_bis": dz.strftime("%H:%M"),
                          "phase": r["phase"] if r else None, "state": r["state"] if r else None,
                          "daten": json.loads(r["data_json"]) if r else None,
                          "trade": json.loads(r["trade_json"]) if r and r["trade_json"] else None})
    liste = []
    for r in con.execute("SELECT * FROM amd WHERE phase='signal' AND date<? ORDER BY date DESC LIMIT 15", (heute,)):
        d = json.loads(r["data_json"])
        res = json.loads(r["result_json"]) if r["result_json"] else None
        liste.append({"date": r["date"], "name": d["name"], "richtung": d["richtung"], "entry": d["entry"],
                      "sl": d["sl"], "tp": d["tp"], "result": res})
    # Diagnose fürs Dashboard: die 5-Min-Kerzen, mit denen der Server rechnet (London-Retest), und der letzte Fehler
    diagnose = {}
    try:
        from .common import DATA_DIR
        from .setup import kerzen_live
        lrp = next((p for p in LIVE if _ist_lr(p)), None)
        if lrp:
            A, _, Z = lr_zeiten(heute, lrp)
            jn = jetzt.astimezone(TZ_BERLIN).replace(tzinfo=None)
            ks = [k for k in kerzen_live(jetzt) if tm(A) <= tm(k[0]) <= tm(Z) and k[0] + timedelta(minutes=5) <= jn]
            diagnose["kerzen"] = [[k[0].strftime("%H:%M"), round(k[2], 3), round(k[3], 3), round(k[4], 3)] for k in ks[-48:]]
        f = json.loads((DATA_DIR / "muster_fehler.json").read_text())
        if f.get("tag") == heute:
            diagnose["fehler"] = f
    except (OSError, ValueError):
        pass
    return {"varianten": varianten, "liste": liste, "bilanz": bilanz(con), "diagnose": diagnose}


def wache(pause: float = 5.0) -> None:
    """Dauerläufer (fx-muster.service): prüft alle Muster, sobald live.json neu geschrieben wurde (alle ~5 s).
    Damit kommen Vorwarnung, Entry und Ziel/Stop wenige Sekunden nach dem Kurs – nicht erst mit dem Minuten-Lauf."""
    import time as _t
    from .common import PUBLIC_DIR, db, kv_get, whatsapp
    letzte = 0.0
    log.info("Muster-Wächter gestartet (alle %.0f s)", pause)
    while True:
        try:
            if jetzt_berlin().weekday() < 5 or fx_tag(jetzt_berlin()).weekday() < 5:
                m = (PUBLIC_DIR / "live.json").stat().st_mtime
                if m != letzte:
                    letzte = m
                    con = db()
                    try:
                        pruefen(con, senden=lambda text: whatsapp(text, log, art="muster"), treiber_stufe=kv_get(con, "treiber:stufe"))
                    finally:
                        con.close()
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa: BLE001
            log.warning("Muster-Wächter: %s", e)
        _t.sleep(pause)


if __name__ == "__main__":
    wache()
