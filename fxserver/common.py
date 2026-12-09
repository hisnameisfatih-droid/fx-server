"""Gemeinsame Bausteine: Konfiguration, Logging, HTTP, WhatsApp, Zeit, Datenbank."""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

# ------------------------------------------------------------
# Pfade und Zugangsdaten
# ------------------------------------------------------------
CODE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = Path(os.getenv("FX_ENV_FILE", "/etc/fx-server/env"))
DATA_DIR = Path(os.getenv("FX_DATA_DIR", "/var/lib/fx-server"))
LOG_DIR = Path(os.getenv("FX_LOG_DIR", "/var/log/fx-server"))
PUBLIC_DIR = DATA_DIR / "public"          # wird vom Webserver unter /<geheim>/data/ ausgeliefert
DB_FILE = DATA_DIR / "fx.db"

load_dotenv(ENV_FILE)

TIINGO_API_KEY = os.getenv("TIINGO_API_KEY", "").strip()
WHATSAPP_PHONE = os.getenv("WHATSAPP_PHONE", "").strip().replace(" ", "")
CALLMEBOT_APIKEY = os.getenv("CALLMEBOT_APIKEY", "").strip()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5").strip()
CLAUDE_MODEL_KLEIN = os.getenv("CLAUDE_MODEL_KLEIN", "claude-haiku-5-5").strip()
DASHBOARD_URL = os.getenv("DASHBOARD_URL", "").strip()

TZ_BERLIN = ZoneInfo("Europe/Berlin")
TZ_NY = ZoneInfo("America/New_York")
PIP = 0.01  # JPY-Paare; für GBP/USD wird 0.0001 genutzt
PIP_GROESSE = {"gbpjpy": 0.01, "usdjpy": 0.01, "gbpusd": 0.0001}
PAARE = ["gbpjpy", "usdjpy", "gbpusd"]
PAAR_NAME = {"gbpjpy": "GBP/JPY", "usdjpy": "USD/JPY", "gbpusd": "GBP/USD"}

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) fx-server/1.0 (private use)"


# ------------------------------------------------------------
# Logging
# ------------------------------------------------------------
def get_logger(name: str) -> logging.Logger:
    log = logging.getLogger(name)
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(LOG_DIR / f"{name}.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        log.addHandler(fh)
    except OSError:
        pass
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    log.addHandler(sh)
    return log


# ------------------------------------------------------------
# HTTP
# ------------------------------------------------------------
_session = requests.Session()
_session.headers.update({"User-Agent": USER_AGENT})


def http_get(url: str, *, params: dict | None = None, headers: dict | None = None,
             timeout: int = 20, versuche: int = 2) -> requests.Response:
    letzter: Exception | None = None
    for i in range(versuche):
        try:
            r = _session.get(url, params=params, headers=headers, timeout=timeout)
            if r.status_code >= 500 or r.status_code == 429:
                raise requests.HTTPError(f"HTTP {r.status_code}", response=r)
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            letzter = e
            if i + 1 < versuche:
                time.sleep(3 * (i + 1))
    assert letzter is not None
    raise letzter


# ------------------------------------------------------------
# Nachrichten: Telegram (bevorzugt, ohne Limit), sonst WhatsApp über CallMeBot
# ------------------------------------------------------------
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_FILE = DATA_DIR / "telegram_chat_id"


def telegram_chat_id(log: logging.Logger | None = None) -> str | None:
    """Chat-ID aus der env-Datei, aus der gemerkten Datei oder automatisch aus der letzten /start-Nachricht."""
    fest = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if fest:
        return fest
    try:
        gemerkt = TELEGRAM_CHAT_FILE.read_text().strip()
        if gemerkt:
            return gemerkt
    except OSError:
        pass
    if not TELEGRAM_BOT_TOKEN:
        return None
    try:
        r = _session.get(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates", timeout=20)
        chats = [u.get("message", {}).get("chat", {}) for u in r.json().get("result", [])]
        privat = [c for c in chats if c.get("type") == "private" and c.get("id")]
        if not privat:
            (log or get_logger("telegram")).warning("Telegram: noch keine Nachricht an den Bot – im Bot auf Start tippen")
            return None
        chat = str(privat[-1]["id"])
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        TELEGRAM_CHAT_FILE.write_text(chat)
        os.chmod(TELEGRAM_CHAT_FILE, 0o644)   # auch der Alarm-Dienst liest sie
        return chat
    except (requests.RequestException, ValueError, OSError) as e:
        (log or get_logger("telegram")).warning("Telegram getUpdates: %s", e)
        return None


def telegram(text: str, log: logging.Logger | None = None) -> bool:
    log = log or get_logger("telegram")
    chat = telegram_chat_id(log) if TELEGRAM_BOT_TOKEN else None
    if not chat:
        return False
    for versuch in range(3):
        try:
            r = _session.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage", timeout=20,
                              json={"chat_id": chat, "text": text[:4000], "disable_web_page_preview": True})
            if r.status_code == 200 and r.json().get("ok"):
                log.info("Telegram gesendet (%d Zeichen)", len(text))
                return True
            log.warning("Telegram %s: %s", r.status_code, r.text[:200])
            if r.status_code in (400, 401, 403, 404):
                return False   # Token/Chat falsch – Wiederholen hilft nicht
        except requests.RequestException as e:
            log.warning("Telegram nicht erreichbar: %s", e)
        time.sleep(3 * (versuch + 1))
    return False


WHATSAPP_ABSTAND_SEK = 5   # CallMeBot verwirft Nachrichten, die zu dicht hintereinander kommen
CALLMEBOT_FEHLER = ("invalid", "not activated", "error:", "exceeded", "too many", "limit reached", "blocked", "not sent")


def _whatsapp_drossel() -> None:
    """Wartet, bis seit der letzten CallMeBot-Nachricht (aus irgendeinem Dienst) WHATSAPP_ABSTAND_SEK vergangen sind.
    Gemeinsame Datei + Dateisperre, damit Server-Läufe und Alarm-Dienst sich nicht überholen."""
    import fcntl
    pfad = DATA_DIR / "whatsapp_letzte.txt"
    try:
        with open(pfad, "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            try:
                letzte = float(f.read().strip() or 0)
            except ValueError:
                letzte = 0.0
            warten = letzte + WHATSAPP_ABSTAND_SEK - time.time()
            if 0 < warten <= 60:
                time.sleep(warten)
            f.seek(0)
            f.truncate()
            f.write(str(time.time()))
    except OSError:
        pass


def whatsapp_status_merken(ok: bool, antwort: str = "") -> None:
    """Letztes Sende-Ergebnis fürs Dashboard (ohne Nummer und API-Key). Zeigt, warum keine WhatsApp ankommt."""
    import re as _re
    try:
        pfad = DATA_DIR / "whatsapp_status.json"
        try:
            alt = json.loads(pfad.read_text())
        except (OSError, ValueError):
            alt = {}
        txt = _re.sub(r"<[^>]+>", " ", antwort or "")
        for geheim in sorted({WHATSAPP_PHONE, WHATSAPP_PHONE.lstrip("+"), CALLMEBOT_APIKEY}, key=len, reverse=True):
            if geheim:
                txt = txt.replace(geheim, "***")
        txt = _re.sub(r"\+?\d[\d*]{6,}", "***", _re.sub(r"\s+", " ", txt)).strip()[:240]
        jetzt = datetime.now(TZ_BERLIN).isoformat(timespec="seconds")
        neu = {"zeit": jetzt, "ok": ok, "antwort": txt,
               "letzte_ok": jetzt if ok else alt.get("letzte_ok"),
               "fehler_seit": None if ok else (alt.get("fehler_seit") if not alt.get("ok", True) else jetzt),
               "fehler_anzahl": 0 if ok else int(alt.get("fehler_anzahl") or 0) + 1}
        pfad.write_text(json.dumps(neu, ensure_ascii=False))
    except Exception:  # noqa: BLE001
        pass


# Nur das Nötigste per WhatsApp (Fatih, 24.11.2026 – CallMeBot-Kontingent): London-Retest, wichtige Nachrichten,
# Server-Fehler. Alles andere steht nur auf dem Dashboard. WHATSAPP_NUR_WICHTIGES=0 schaltet alles wieder ein.
NUR_WICHTIGES = os.getenv("WHATSAPP_NUR_WICHTIGES", "1") != "0"
WICHTIGE_ARTEN = {"muster", "news", "system"}


def whatsapp(text: str, log: logging.Logger | None = None, max_teil: int = 1500, art: str = "info") -> bool:
    """Schickt eine Nachricht: zuerst Telegram (falls eingerichtet), sonst/ersatzweise WhatsApp per CallMeBot.
    Längere WhatsApp-Texte werden an Absätzen geteilt. Bei NUR_WICHTIGES gehen nur die Arten in WICHTIGE_ARTEN
    raus; alles andere wird nur geloggt und gilt als erledigt (kein Nachsenden)."""
    log = log or get_logger("whatsapp")
    if NUR_WICHTIGES and art not in WICHTIGE_ARTEN:
        log.info("Nur Dashboard (WhatsApp nur für Wichtiges): %s", text.splitlines()[0][:120] if text else "")
        return True
    if TELEGRAM_BOT_TOKEN and telegram(text, log):
        whatsapp_status_merken(True, "per Telegram gesendet")
        return True
    if not (WHATSAPP_PHONE and CALLMEBOT_APIKEY):
        log.error("WhatsApp nicht konfiguriert")
        return False
    teile, aktuell = [], ""
    for absatz in text.split("\n\n"):
        kandidat = (aktuell + "\n\n" + absatz) if aktuell else absatz
        if len(kandidat) > max_teil and aktuell:
            teile.append(aktuell)
            aktuell = absatz
        else:
            aktuell = kandidat
    if aktuell:
        teile.append(aktuell)
    ok = True
    antwort = ""
    for nr, teil in enumerate(teile):
        gesendet = False
        for versuch in range(3):
            _whatsapp_drossel()
            try:
                r = _session.get("https://api.callmebot.com/whatsapp.php",
                                 params={"phone": WHATSAPP_PHONE, "text": teil, "apikey": CALLMEBOT_APIKEY},
                                 timeout=30)
                body = r.text.lower()
                antwort = f"HTTP {r.status_code}: {r.text}"
                if r.status_code == 200 and not any(m in body for m in CALLMEBOT_FEHLER):
                    gesendet = True
                    break
                log.warning("CallMeBot %s: %s", r.status_code, r.text[:200])
            except requests.RequestException as e:
                log.warning("CallMeBot nicht erreichbar: %s", e)
                antwort = f"nicht erreichbar: {type(e).__name__}"
            time.sleep(5 * (versuch + 1))
        if not gesendet:
            log.error("WhatsApp-Teil %d fehlgeschlagen", nr + 1)
            ok = False
    whatsapp_status_merken(ok, antwort)
    if ok:
        log.info("WhatsApp gesendet (%d Teil(e), %d Zeichen)", len(teile), len(text))
    return ok


# ------------------------------------------------------------
# Zeit
# ------------------------------------------------------------
def jetzt_berlin() -> datetime:
    return datetime.now(TZ_BERLIN)


def fx_tag(dt: datetime) -> date:
    """FX-Handelstag eines Zeitpunkts: Der Tag endet um 17:00 New Yorker Zeit.
    Benannt nach dem NY-Datum, an dem er schließt (Mo-Fr)."""
    ny = dt.astimezone(TZ_NY)
    d = ny.date() if ny.hour < 17 else ny.date() + timedelta(days=1)
    while d.weekday() >= 5:  # Sa/So gehören zum folgenden Montag
        d += timedelta(days=1)
    return d


def fx_tag_ende(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, 17, 0, tzinfo=TZ_NY)


def fx_tag_start(d: date) -> datetime:
    vor = d - timedelta(days=1)
    while vor.weekday() >= 5:
        vor -= timedelta(days=1)
    return datetime(vor.year, vor.month, vor.day, 17, 0, tzinfo=TZ_NY)


def parse_iso(s: str) -> datetime:
    s = s.strip().replace("Z", "+00:00")
    if "." in s:
        haupt, rest = s.split(".", 1)
        tz = ""
        for zeichen in "+-":
            if zeichen in rest:
                frac, tzteil = rest.split(zeichen, 1)
                tz = zeichen + tzteil
                break
        else:
            frac = rest
        s = f"{haupt}.{(frac + '000000')[:6]}{tz}"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def de_zahl(wert: float | None, stellen: int = 3) -> str:
    if wert is None:
        return "n/v"
    return f"{wert:,.{stellen}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def de_prozent(wert: float | None, stellen: int = 2, vorzeichen: bool = True) -> str:
    if wert is None:
        return "n/v"
    s = f"{wert:+.{stellen}f}" if vorzeichen else f"{wert:.{stellen}f}"
    return s.replace(".", ",") + "%"


# ------------------------------------------------------------
# Datenbank
# ------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
  date TEXT PRIMARY KEY, created TEXT, price REAL, prev_close REAL, sigma_pips REAL,
  range_low REAL, range_high REAL, target REAL, bias TEXT, bias_score INTEGER,
  bias_reason TEXT, bias_reason_long TEXT, level_up REAL, level_down REAL,
  message TEXT, data_json TEXT, missing TEXT, llm_ok INTEGER, sent INTEGER
);
CREATE TABLE IF NOT EXISTS evaluations (
  date TEXT PRIMARY KEY, open REAL, close REAL, high REAL, low REAL, prev_close REAL,
  change_pips REAL, in_range INTEGER, deviation_pips REAL, direction_hit INTEGER,
  naive_deviation_pips REAL, naive_direction_hit INTEGER, evaluated TEXT
);
CREATE TABLE IF NOT EXISTS news (
  id TEXT PRIMARY KEY, ts TEXT, source TEXT, title TEXT, url TEXT, summary TEXT,
  classified INTEGER DEFAULT 0, relevance INTEGER, currencies TEXT, effect TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS yields (
  date TEXT, series TEXT, value REAL, PRIMARY KEY (date, series)
);
CREATE TABLE IF NOT EXISTS calendar (
  id TEXT PRIMARY KEY, ts TEXT, currency TEXT, impact TEXT, title TEXT,
  forecast TEXT, previous TEXT, actual TEXT, effect TEXT, reminded INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS fxdaily (
  date TEXT, pair TEXT, open REAL, high REAL, low REAL, close REAL, PRIMARY KEY (date, pair)
);
CREATE TABLE IF NOT EXISTS markt (
  date TEXT, series TEXT, value REAL, PRIMARY KEY (date, series)
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
"""


def db() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    neu = not DB_FILE.exists()
    con = sqlite3.connect(DB_FILE, timeout=30)
    if neu:
        try:
            os.chmod(DB_FILE, 0o600)
        except OSError:
            pass
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    _spalten_ergaenzen(con)
    return con


ZUSATZ_SPALTEN = {
    "reports": {"news_score": "INTEGER", "news_reason": "TEXT", "exp_high": "REAL", "exp_low": "REAL", "atr_pips": "REAL",
                "treiber_score": "INTEGER", "treiber_ampel": "TEXT"},
    "evaluations": {"news_hit": "INTEGER", "treiber_hit": "INTEGER", "treiber_hit5": "INTEGER"},
    "news": {"alerted": "INTEGER DEFAULT 0", "seen": "TEXT", "speaker": "TEXT", "statement": "TEXT"},
}


def _spalten_ergaenzen(con: sqlite3.Connection) -> None:
    """Neue Spalten bei bestehenden Datenbanken nachrüsten (Updates ohne Datenverlust)."""
    for tabelle, spalten in ZUSATZ_SPALTEN.items():
        vorhanden = {r[1] for r in con.execute(f"PRAGMA table_info({tabelle})")}
        for name, typ in spalten.items():
            if name not in vorhanden:
                con.execute(f"ALTER TABLE {tabelle} ADD COLUMN {name} {typ}")
    con.commit()


def kv_get(con: sqlite3.Connection, key: str, default=None):
    row = con.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def kv_set(con: sqlite3.Connection, key: str, value) -> None:
    con.execute("INSERT OR REPLACE INTO kv(key, value) VALUES(?, ?)", (key, json.dumps(value)))
    con.commit()


def faellig(con: sqlite3.Connection, key: str, sekunden: int) -> bool:
    """True, wenn seit dem letzten Lauf von `key` mindestens `sekunden` vergangen sind (und markiert ihn)."""
    letzter = kv_get(con, f"lauf:{key}", 0)
    if time.time() - letzter < sekunden:
        return False
    kv_set(con, f"lauf:{key}", time.time())
    return True


def schreibe_json(name: str, daten) -> None:
    """Atomar nach PUBLIC_DIR schreiben (für das Dashboard)."""
    PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    ziel = PUBLIC_DIR / name
    tmp = ziel.with_suffix(".tmp")
    tmp.write_text(json.dumps(daten, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.chmod(tmp, 0o644)
    tmp.replace(ziel)
