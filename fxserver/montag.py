"""Beobachtung „Montag long“: jeden Montag 09:00 kaufen, 21:00 verkaufen (Berliner Zeit) – nur auf dem Papier.

Hintergrund (Suche Dez. 2026, 1-Min-Daten, 3 Pips Kosten, ohne Übernachtung):
  2019–Mai 2024:      280 Montage, Ø +6 Pips, 51 % im Plus
  Juni 2024–Nov 2026: 129 Montage, Ø +24 Pips, 66 % im Plus
Dienstag bis Freitag zur selben Uhrzeit: Ø −12 bis +6 Pips. Kein Stop, kein Ziel – gemessen wird nur Ein- und Ausstieg.
Ziel: 3 Monate live mitschreiben, bevor echtes Geld daran hängt. Keine WhatsApp (nur Dashboard).
"""
from __future__ import annotations

from datetime import datetime, time

from .common import jetzt_berlin

PIP = 0.01
KOSTEN_PIPS = 3.0
EIN, AUS = time(9, 0), time(21, 0)
BACKTEST = [
    {"zeitraum": "2019 – Mai 2024", "tage": 280, "avg_pips": 6.2, "plus_pct": 51, "summe_pips": 1728},
    {"zeitraum": "Juni 2024 – Nov. 2026", "tage": 129, "avg_pips": 23.9, "plus_pct": 66, "summe_pips": 3088},
]
SCHEMA = """CREATE TABLE IF NOT EXISTS montag (
    date TEXT PRIMARY KEY, entry REAL, kurs REAL, pips REAL, tief_pips REAL, hoch_pips REAL, state TEXT)"""


def auswerten(kerzen: list[tuple], tag) -> dict | None:
    """5-Min-Kerzen (Berliner Zeit, Startzeit) -> Stand des Montags-Trades oder None vor 09:00."""
    ks = [k for k in kerzen if k[0].date() == tag and EIN <= k[0].time() < AUS]
    if not ks or ks[0][0].time() != EIN:
        return None   # ohne die 09:00-Kerze kein sauberer Einstieg
    entry = ks[0][1]
    pips = lambda x: round((x - entry) / PIP, 1)  # noqa: E731
    fertig = ks[-1][0].time() >= time(20, 55)
    return {"entry": round(entry, 3), "kurs": round(ks[-1][4], 3), "pips": round(pips(ks[-1][4]) - KOSTEN_PIPS, 1),
            "tief_pips": pips(min(k[3] for k in ks)), "hoch_pips": pips(max(k[2] for k in ks)),
            "state": "fertig" if fertig else "offen"}


def verfolgen(con, jetzt: datetime | None = None, kerzen: list[tuple] | None = None) -> dict | None:
    con.executescript(SCHEMA)
    jetzt = jetzt or jetzt_berlin()
    if jetzt.weekday() != 0 or jetzt.time() < EIN:
        return None
    tag = jetzt.date()
    alt = con.execute("SELECT state FROM montag WHERE date=?", (tag.isoformat(),)).fetchone()
    if alt and alt["state"] == "fertig":
        return None
    if kerzen is None:
        from .setup import kerzen_live
        kerzen = kerzen_live(jetzt)
    erg = auswerten(kerzen, tag)
    if erg is None:
        return None
    if jetzt.time() >= AUS and erg["state"] != "fertig":
        erg["state"] = "fertig"   # letzte Kerze fehlte (Server-Pause) – mit dem letzten bekannten Kurs abschließen
    con.execute("INSERT OR REPLACE INTO montag (date, entry, kurs, pips, tief_pips, hoch_pips, state) VALUES (?,?,?,?,?,?,?)",
                (tag.isoformat(), erg["entry"], erg["kurs"], erg["pips"], erg["tief_pips"], erg["hoch_pips"], erg["state"]))
    con.commit()
    return erg


def export_daten(con) -> dict:
    con.executescript(SCHEMA)
    rows = [dict(r) for r in con.execute("SELECT * FROM montag ORDER BY date DESC LIMIT 26")]
    fertig = [r for r in rows if r["state"] == "fertig"]
    alle = [r["pips"] for r in con.execute("SELECT pips FROM montag WHERE state='fertig'")]
    n = len(alle)
    return {
        "regel": "Montag 09:00 kaufen, 21:00 verkaufen (Berliner Zeit), ohne SL/TP, 3 Pips Kosten",
        "offen": rows[0] if rows and rows[0]["state"] == "offen" else None,
        "liste": fertig[:12],
        "bilanz": {"montage": n, "plus_pct": round(100 * sum(p > 0 for p in alle) / n) if n else None,
                   "summe_pips": round(sum(alle), 1) if n else 0, "avg_pips": round(sum(alle) / n, 1) if n else None},
        "backtest": BACKTEST,
    }
