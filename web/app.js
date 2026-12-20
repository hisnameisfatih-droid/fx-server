/* GBP/JPY Tagesplan – liest data/dashboard.json, data/live.json, data/archive.json, data/backtest.json */
"use strict";

const FLAGGE = { GBP: "🇬🇧", JPY: "🇯🇵", USD: "🇺🇸" };
const TREND = { 1: "Aufwärtstrend", "-1": "Abwärtstrend", 0: "kein klarer Trend" };
const NEWS = { "-2": "klar belastend", "-1": "leicht belastend", 0: "neutral", 1: "leicht stützend", 2: "klar stützend" };
const S = { dash: null, live: null, archiv: null, bt: null, tage: null, newsFilter: "ALL", offen: null, trOffen: null };
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const zahl = (v, d = 3) => (v == null || isNaN(v) ? "–" : Number(v).toLocaleString("de-DE", { minimumFractionDigits: d, maximumFractionDigits: d }));
const vz = (v, d = 0, suf = "") => (v == null || isNaN(v) ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "±") + Math.abs(v).toLocaleString("de-DE", { minimumFractionDigits: d, maximumFractionDigits: d }) + suf);
const uhr = (d) => d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Berlin" });
const berlinTag = (d) => d.toLocaleDateString("sv-SE", { timeZone: "Europe/Berlin" });
const datumLang = (iso) => { const [y, m, d] = iso.split("-"); return `${d}.${m}.${y}`; };
const wochentag = (iso) => ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"][new Date(iso + "T12:00:00").getDay()];
const PIP = 0.01;

async function lade(name) {
  const r = await fetch(`data/${name}?t=${Date.now()}`, { cache: "no-store" });
  if (!r.ok) throw new Error(`${name}: ${r.status}`);
  return r.json();
}
const livePreis = () => S.live?.pairs?.gbpjpy?.price ?? S.dash?.report?.price ?? null;
/* Berliner Uhrzeit "HH:MM" eines FX-Tags, der bei s0 beginnt -> Zeitstempel.
   Der FX-Tag beginnt um 17:00 New York: meist 23:00 Berlin, in den Wochen mit versetzter
   Zeitumstellung (Ende März, Ende Oktober) 22:00 Berlin. Darum Startzeit aus dem Fenster lesen. */
const tagZeit = (s0, hhmm) => {
  const [h, m] = hhmm.split(":").map(Number);
  const [sh, sm] = uhr(new Date(s0 * 1000)).split(":").map(Number);
  return s0 + ((h * 60 + m - (sh * 60 + sm) + 1440) % 1440) * 60;
};
const fxZeit = (hhmm) => tagZeit(S.dash.fx_window[0], hhmm);

/* ---------------- Tooltip ---------------- */
const tip = $("tip");
function zeigeTip(x, y, html) {
  tip.innerHTML = html; tip.hidden = false;
  tip.style.left = Math.min(window.innerWidth - tip.offsetWidth - 8, Math.max(8, x + 12)) + "px";
  tip.style.top = Math.max(8, y - tip.offsetHeight - 12) + "px";
}
const versteckeTip = () => { tip.hidden = true; };

/* ---------------- Kopf ---------------- */
function renderKopf() {
  const p = livePreis(), vor = S.dash?.prev_close?.gbpjpy?.close;
  $("k-preis").textContent = zahl(p);
  const ch = p && vor ? (p / vor - 1) * 100 : null;
  const el = $("k-chg");
  el.className = "chg " + (ch == null ? "flach" : ch > 0 ? "auf" : ch < 0 ? "ab" : "flach");
  el.textContent = ch == null ? "" : `${ch > 0 ? "▲" : ch < 0 ? "▼" : ""} ${vz(ch, 2, " %")}`;
  const live = S.live, jetzt = Date.now() / 1000;
  let t;
  if (!live) t = "Live-Kurse fehlen";
  else if (live.market_closed) t = `<span class="punkt alt"></span>Markt geschlossen`;
  else {
    const alt = jetzt - live.updated;
    t = alt > 180 ? `<span class="punkt alt"></span>Live-Kurse ${Math.round(alt / 60)} Min alt` : `<span class="punkt"></span>live ${uhr(new Date(live.updated * 1000))}`;
  }
  const w = S.dash?.whatsapp;
  if (w && !w.ok) {
    const seit = w.fehler_seit ? new Date(w.fehler_seit) : null;
    t += `<div class="wa-fehler">⚠️ WhatsApp kommt nicht an${seit ? ` seit ${seit.toLocaleString("de-DE", { weekday: "short", hour: "2-digit", minute: "2-digit" })}` : ""}` +
      ` (${w.fehler_anzahl || 1}× fehlgeschlagen). CallMeBot sagt: „${esc(w.antwort || "keine Antwort")}“</div>`;
  }
  $("stand").innerHTML = t;
}

/* ---------------- Order-Zettel ---------------- */
function statusPill(su) {
  const p = livePreis(), o = su.orders?.[0];
  const st = su.state;
  if (st === "tp" || st === "sl" || st === "zeit") {
    const tr = su.trade || {};
    const k = st === "tp" ? "tp" : st === "sl" ? "sl" : "neutral";
    const txt = st === "tp" ? "Ziel erreicht" : st === "sl" ? "Stop erreicht" : "zum Tagesende geschlossen";
    return `<span class="status ${k}">${txt} · ${vz(tr.pips, 0, " Pips")} um ${esc(tr.t_exit || "")}</span>`;
  }
  if (st === "verfallen") return `<span class="status neutral">Verfallen – kein Ausbruch bis ${esc(su.ende)}</span>`;
  if (st === "ausgelöst") {
    const tr = su.trade || {};
    const pl = p && tr.entry ? (tr.richtung * (p - tr.entry)) / PIP : null;
    return `<span class="status laeuft">Läuft seit ${esc(tr.t_entry || "")} · ${vz(pl, 0, " Pips")}</span>`;
  }
  if (!o || !p) return `<span class="status wartet">Wartet auf Ausbruch</span>`;
  const abstand = Math.min(...su.orders.map((x) => Math.abs(x.entry - p) / PIP));
  return `<span class="status wartet">Wartet · noch ${zahl(abstand, 0)} Pips bis Entry</span>`;
}
function renderTicket() {
  const el = $("ticket"), su = S.dash?.setup, r = S.dash?.report, h = S.dash?.setup_historie?.setups?.london_trend?.gesamt;
  const akt = S.bt?.setups?.london_trend?.kennzahlen;
  const nurBeobachtung = akt?.n >= 30 && akt.avg_pips <= 0;
  const histZeile = akt?.n
    ? `<div>Backtest ${S.bt.von.slice(0, 4)}–${S.bt.bis.slice(0, 4)}: ${akt.n} Trades, ${pz(akt.trefferquote)} Treffer, Ø ${vz(akt.avg_pips, 1)} Pips je Trade nach Kosten</div>`
    : h ? `<div>Backtest 2012–22: ${h.trefferquote.toLocaleString("de-DE")} % Treffer, Ø ${vz(h.avg_pips, 1)} Pips je Trade nach Kosten, längste Verlustserie ${h.max_verlustserie}</div>` : "";
  const ts = Math.sign(S.dash?.treiber?.stufe || 0);
  const warnungen = (richtung) => [
    nurBeobachtung ? `<div class="t-warn">Nur Beobachtung: In den letzten 2 Jahren hat dieses Setup nach Kosten verloren (Ø ${vz(akt.avg_pips, 1)} Pips je Trade). Nicht danach handeln.</div>` : "",
    richtung && ts && richtung !== ts ? `<div class="t-warn">Widerspruch: Das Setup folgt nur dem Kurstrend (${richtung > 0 ? "Long" : "Short"}), die Treiber oben sind ${ts > 0 ? "bullish" : "bearish"} → auslassen.</div>` : "",
  ].join("");
  if (!su) {
    const vor = (r?.vorschau || "").split("\n").filter(Boolean);
    el.innerHTML = `<div class="t-kopf"><div class="t-art">London-Ausbruch in Trendrichtung</div>
      <div class="t-richtung keins">Setup um 09:00</div>
      <span class="status neutral">Asien-Spanne bildet sich noch</span></div>
      <div class="grund">${vor.length ? vor.map((z) => `<p>${esc(z)}</p>`).join("") : "<p>Vorschau kommt mit dem Morgenreport um 06:45.</p>"}</div>
      <div class="t-fuss">${histZeile}</div>`;
    return;
  }
  if (su.status !== "aktiv") {
    el.innerHTML = `<div class="t-kopf"><div class="t-art">${esc(su.name)}</div><div class="t-richtung keins">Heute kein Setup</div>
      <span class="status neutral">${esc(TREND[su.trend] || "")}</span></div>
      <div class="grund"><p>${esc(su.grund)}.</p>${su.spanne ? `<p>Asien-Spanne ${zahl(su.spanne[0])} – ${zahl(su.spanne[1])}</p>` : ""}
      <p>Die Regel handelt nur, wenn Trend und Spanne passen. An solchen Tagen gab es im Backtest keinen Vorteil.</p></div>
      <div class="t-fuss">${histZeile}</div>`;
    return;
  }
  const o = (su.trade && su.state !== "wartet") ? su.orders.find((x) => x.richtung === su.trade.richtung) || su.orders[0] : su.orders[0];
  const long = o.richtung > 0;
  const zeilen = [["Entry", "var(--entry)", o.entry, long ? "Kauf-Stop" : "Verkauf-Stop"],
    ["Stop", "var(--stop)", o.sl, `−${o.risiko_pips} Pips`], ["Ziel", "var(--ziel)", o.tp, `+${o.ziel_pips} Pips`]];
  el.innerHTML = `<div class="t-kopf"><div class="t-art">${esc(su.name)} · ${esc(TREND[su.trend])}</div>
      ${warnungen(o.richtung)}
      <div class="t-richtung ${long ? "long" : "short"}${nurBeobachtung || (ts && ts !== o.richtung) ? " gedaempft" : ""}">${long ? "LONG" : "SHORT"} ${long ? "über" : "unter"} <span class="num">${zahl(o.entry)}</span></div>
      ${statusPill(su)}</div>
    ${zeilen.map(([n, f, p, d]) => `<div class="lv"><span class="n"><i style="background:${f}"></i>${n}</span><span class="p">${zahl(p)}</span><span class="d">${d}</span></div>`).join("")}
    <div class="t-fuss"><div>Chance zu Risiko <b>1 : 2</b> · Entry gültig bis <b>${esc(su.ende)}</b> · spätestens <b>${esc(su.schluss)}</b> schließen</div>
      ${su.spanne ? `<div>Asien-Spanne ${zahl(su.spanne[0])} – ${zahl(su.spanne[1])} (${zahl(su.info?.breite_pips, 0)} Pips)</div>` : ""}
      ${histZeile}<div>Positionsgröße nach deinem Risiko. Keine Anlageberatung.</div></div>`;
}

/* ---------------- Kerzen-Chart (heute und Vortage) ---------------- */
/* Kerzen [[t, o, h, l, c]] zu Blöcken von `schritt` Sekunden ab x0 zusammenfassen */
function verdichte(bars, x0, schritt) {
  const m = new Map();
  for (const b of bars) {
    const k = x0 + Math.floor((b[0] - x0) / schritt) * schritt, g = m.get(k);
    if (!g) m.set(k, [k, b[1], b[2], b[3], b[4]]);
    else { g[2] = Math.max(g[2], b[2]); g[3] = Math.min(g[3], b[3]); g[4] = b[4]; }
  }
  return [...m.values()].sort((a, b) => a[0] - b[0]);
}
const KURZ_ART = { setup: "", amd: "AMD ", "369": "3-6-9 ", lr: "LR " };
/* Entry/SL/TP-Linien eines Setups (Farben mit Bedeutung: Amber Entry, Rot Stop, Grün Ziel) */
const setupSchienen = (o, vor = "") => [
  { y: o.entry, f: "var(--entry)", t: `${vor}Entry`, strich: "6 4" },
  { y: o.sl, f: "var(--stop)", t: `${vor}SL` },
  { y: o.tp, f: "var(--ziel)", t: `${vor}TP` },
];
/* Einstieg (Dreieck in Trade-Richtung) und Ausstieg (Kreis: grün Ziel, rot Stop, grau Tagesende) */
function tradeMarken(tr, zeitVon) {
  const m = [];
  if (tr?.t_entry && tr.entry != null) m.push({ t: zeitVon(tr.t_entry), y: tr.entry, typ: "entry", richtung: tr.richtung });
  if (tr?.t_exit && tr.exit != null) m.push({ t: zeitVon(tr.t_exit), y: tr.exit, typ: "exit",
    f: tr.grund === "tp" ? "var(--ziel)" : tr.grund === "sl" ? "var(--stop)" : "var(--text-2)" });
  return m;
}
function schoenerSchritt(sp) {
  const roh = sp / 4, p = Math.pow(10, Math.floor(Math.log10(roh)));
  return [1, 2, 2.5, 5, 10].map((f) => f * p).find((s) => s >= roh) || roh;
}

/* o: { x0, x1, kerzen, linie, schienen, kaesten, band, marken, ringe, hoehe, aria } */
function kerzenChart(el, o) {
  const W = el.clientWidth || 640, klein = W < 520;
  const H = o.hoehe || (klein ? 300 : 380);
  const pad = { l: 8, r: klein ? 64 : 72, t: 26, b: 24 };
  const k = o.kerzen || [], linie = o.linie || [];
  const kern = k.flatMap((b) => [b[2], b[3]]).concat(linie.map((p) => p[1]))
    .concat((o.schienen || []).filter((s) => !s.leise).map((s) => s.y))
    .concat((o.kaesten || []).flatMap((b) => [b.y0, b.y1]).filter((v) => v != null))
    .concat((o.marken || []).map((m) => m.y)).filter((v) => v != null && !isNaN(v));
  if (!kern.length) { el.innerHTML = `<p class="leer">Noch keine Kurse für diesen Handelstag.</p>`; return; }
  let y0 = Math.min(...kern), y1 = Math.max(...kern);
  const sp0 = (y1 - y0) || 0.5;
  /* leise Linien (Vortageshoch/-tief, Schluss-Spanne) nur, wenn sie das Bild nicht zusammenquetschen */
  const nah = (v) => v != null && v >= y0 - sp0 * 0.45 && v <= y1 + sp0 * 0.45;
  const leise = (o.schienen || []).filter((s) => s.leise && nah(s.y));
  for (const s of leise) { y0 = Math.min(y0, s.y); y1 = Math.max(y1, s.y); }
  if (o.band && nah(o.band[0]) && nah(o.band[1])) { y0 = Math.min(y0, ...o.band); y1 = Math.max(y1, ...o.band); }
  const sp = (y1 - y0) || 0.5; y0 -= sp * 0.06; y1 += sp * 0.06;
  const { x0, x1 } = o;
  const X = (v) => pad.l + ((v - x0) / (x1 - x0)) * (W - pad.l - pad.r);
  const Y = (v) => pad.t + (1 - (v - y0) / (y1 - y0)) * (H - pad.t - pad.b);
  const unten = H - pad.b, rechts = W - pad.r;
  let s = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(o.aria || "GBP/JPY Kerzenchart")}">`;
  /* Handelssitzungen: Leiste oben + feine Trennlinien. New York ab 08:00 NY = Tagesbeginn + 15 h. */
  const ny0 = x0 + 15 * 3600, lon0 = tagZeit(x0, "09:00"), as0 = tagZeit(x0, "01:00");
  for (const [a, b, name, f] of [[as0, lon0, "Asien", "rgba(242,184,75,.16)"], [lon0, ny0, "London", "rgba(127,178,255,.16)"], [ny0, x1, "New York", "rgba(180,140,255,.16)"]]) {
    s += `<rect x="${X(a)}" y="4" width="${Math.max(0, X(b) - X(a) - 2)}" height="14" rx="3" fill="${f}"/>`;
    if (X(b) - X(a) > 46) s += `<text x="${X(a) + 6}" y="15" class="sitzung">${name}</text>`;
    s += `<line x1="${X(a)}" x2="${X(a)}" y1="${pad.t}" y2="${unten}" stroke="var(--raster)" stroke-dasharray="2 4"/>`;
  }
  /* Preisraster links */
  const st = schoenerSchritt(y1 - y0);
  for (let v = Math.ceil(y0 / st) * st; v <= y1; v += st) {
    s += `<line x1="${pad.l}" x2="${rechts}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--raster)"/>`;
    s += `<text x="${pad.l + 2}" y="${Y(v) - 3}" class="raster">${zahl(v, st < 0.1 ? 2 : st < 1 ? 1 : 0)}</text>`;
  }
  /* Zeitachse */
  const schritt = klein ? 6 * 3600 : 3 * 3600;
  for (let t = Math.ceil(x0 / 3600) * 3600; t <= x1; t += 3600) {
    const h = Number(uhr(new Date(t * 1000)).slice(0, 2));
    if (h % (schritt / 3600)) continue;
    if (X(t) > 20 && X(t) < rechts - 16) s += `<text x="${X(t)}" y="${H - 7}" text-anchor="middle">${uhr(new Date(t * 1000))}</text>`;
  }
  /* Schluss-Spanne (68 %) */
  if (o.band && nah(o.band[0]) && nah(o.band[1])) s += `<rect x="${pad.l}" y="${Y(Math.max(...o.band))}" width="${rechts - pad.l}" height="${Math.abs(Y(o.band[0]) - Y(o.band[1]))}" fill="var(--band)"/>`;
  /* Kästen: Spannen (Asien, AMD) und Entry-Fenster (ohne y = volle Höhe) */
  for (const b of o.kaesten || []) {
    const xa = X(b.t0), xb = X(b.t1);
    if (b.y0 == null) { s += `<rect x="${xa}" y="${pad.t}" width="${Math.max(0, xb - xa)}" height="${unten - pad.t}" fill="${b.fill}"/>`; continue; }
    const ya = Y(Math.max(b.y0, b.y1)), yb = Y(Math.min(b.y0, b.y1));
    s += `<rect x="${xa}" y="${ya}" width="${Math.max(0, xb - xa)}" height="${yb - ya}" fill="${b.fill}" stroke="${b.stroke || "none"}" stroke-dasharray="${b.dash || ""}" rx="2"/>`;
    if (b.t && xb - xa > 40) s += `<text x="${xa + 4}" y="${ya - 4}" class="kasten-t">${esc(b.t)}</text>`;
  }
  /* Linien: leise mit Beschriftung innen, wichtige mit Preisschild rechts (Schilder weichen einander aus) */
  const innen = [];
  for (const sch of leise) {
    const y = Y(sch.y);
    s += `<line x1="${pad.l}" x2="${rechts}" y1="${y}" y2="${y}" stroke="var(--leise)" stroke-width="1" stroke-dasharray="1 3"/>`;
    let ty = y - 4;
    for (let i = 0; i < 4 && innen.some((b) => Math.abs(b - ty) < 13); i++) ty += 13;
    innen.push(ty);
    s += `<text x="${rechts - 4}" y="${ty}" text-anchor="end" class="beschr">${esc(sch.t)} ${zahl(sch.y)}</text>`;
  }
  const wichtig = (o.schienen || []).filter((x) => !x.leise && x.y != null).map((x) => ({ ...x, py: Y(x.y) })).sort((a, b) => a.py - b.py);
  let letzte = -99;
  const beschr = [];
  for (const w of wichtig) { w.ly = Math.max(w.py, letzte + 17); letzte = w.ly; }
  for (let i = wichtig.length - 1, grenze = unten - 9; i >= 0; i--) { if (wichtig[i].ly > grenze) wichtig[i].ly = grenze; grenze = wichtig[i].ly - 17; }
  for (const w of wichtig) {
    s += `<line x1="${pad.l}" x2="${rechts}" y1="${w.py}" y2="${w.py}" stroke="${w.f}" stroke-width="1.4" stroke-dasharray="${w.strich || ""}" opacity=".9"/>`;
    /* Beschriftung über der Linie; liegt dort schon eine, weiter nach links ausweichen */
    let tx = rechts - 4;
    while (beschr.some((b) => Math.abs(b.y - w.py) < 12 && Math.abs(b.x - tx) < 78) && tx > pad.l + 120) tx -= 82;
    beschr.push({ x: tx, y: w.py });
    s += `<text x="${tx}" y="${w.py - 4}" text-anchor="end" class="beschr" style="fill:${w.f}">${esc(w.t)}</text>`;
    if (Math.abs(w.ly - w.py) > 1) s += `<path d="M${rechts},${w.py} L${rechts + 4},${w.ly}" stroke="${w.f}" fill="none"/>`;
    s += `<rect x="${rechts + 4}" y="${w.ly - 8.5}" width="${pad.r - 6}" height="17" rx="3" fill="${w.f}"/><text x="${rechts + 4 + (pad.r - 6) / 2}" y="${w.ly + 4}" text-anchor="middle" class="schild">${zahl(w.y)}</text>`;
  }
  /* Kerzen */
  if (k.length) {
    const sch = o.schritt || 900, bw = Math.max(1, Math.min(9, ((rechts - pad.l) / ((x1 - x0) / sch)) * 0.62));
    for (const b of k) {
      const auf = b[4] >= b[1], f = auf ? "var(--bull)" : "var(--bear)";
      const xm = X(b[0] + sch / 2);
      const ya = Y(Math.max(b[1], b[4])), yb = Y(Math.min(b[1], b[4]));
      s += `<line x1="${xm}" x2="${xm}" y1="${Y(b[2])}" y2="${Y(b[3])}" stroke="${f}" stroke-width="1"/>`;
      s += `<rect x="${xm - bw / 2}" y="${ya}" width="${bw}" height="${Math.max(1, yb - ya)}" fill="${f}"/>`;
    }
    const l = k[k.length - 1];
    if (o.jetzt) s += `<line x1="${pad.l}" x2="${rechts}" y1="${Y(l[4])}" y2="${Y(l[4])}" stroke="var(--kurs)" stroke-dasharray="2 3" opacity=".7"/><rect x="${rechts + 4}" y="${Y(l[4]) - 8.5}" width="${pad.r - 6}" height="17" rx="3" fill="var(--kurs)"/><text x="${rechts + 4 + (pad.r - 6) / 2}" y="${Y(l[4]) + 4}" text-anchor="middle" class="schild">${zahl(l[4])}</text>`;
  } else if (linie.length > 1) {
    s += `<path d="${linie.map((p, i) => `${i ? "L" : "M"}${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join("")}" fill="none" stroke="var(--kurs)" stroke-width="2"/>`;
  }
  /* Fehlausbruch-Ringe und Trade-Marken */
  for (const r of o.ringe || []) s += `<circle cx="${X(r.t)}" cy="${Y(r.y)}" r="5" fill="none" stroke="${r.f || "var(--amd)"}" stroke-width="2"/>`;
  for (const m of o.marken || []) {
    const x = X(m.t), y = Y(m.y);
    if (m.typ === "entry") s += `<path d="${m.richtung > 0 ? `M${x - 6},${y + 9} L${x + 6},${y + 9} L${x},${y + 1} Z` : `M${x - 6},${y - 9} L${x + 6},${y - 9} L${x},${y - 1} Z`}" fill="var(--entry)" stroke="var(--grund)" stroke-width="1"/>`;
    else s += `<circle cx="${x}" cy="${y}" r="5.5" fill="${m.f}" stroke="var(--grund)" stroke-width="2"/>`;
  }
  s += `<line class="cross" y1="${pad.t}" y2="${unten}" stroke="var(--text-2)" visibility="hidden"/><rect class="hit" x="${pad.l}" y="0" width="${rechts - pad.l}" height="${H}" fill="transparent"/></svg>`;
  el.innerHTML = s;
  const punkte = k.length ? k : linie;
  if (!punkte.length) return;
  const cross = el.querySelector(".cross"), hit = el.querySelector(".hit");
  const bewegen = (ev) => {
    const pt = ev.touches ? ev.touches[0] : ev, rc = el.querySelector("svg").getBoundingClientRect();
    const xv = x0 + (((pt.clientX - rc.left) * (W / rc.width) - pad.l) / (rechts - pad.l)) * (x1 - x0);
    let b = punkte[0]; for (const p of punkte) if (Math.abs(p[0] - xv) < Math.abs(b[0] - xv)) b = p;
    cross.setAttribute("x1", X(b[0])); cross.setAttribute("x2", X(b[0])); cross.setAttribute("visibility", "visible");
    zeigeTip(pt.clientX, pt.clientY, b.length > 2
      ? `${uhr(new Date(b[0] * 1000))} · O ${zahl(b[1])} · H ${zahl(b[2])} · T ${zahl(b[3])} · S <b>${zahl(b[4])}</b>`
      : `${uhr(new Date(b[0] * 1000))} · <b>${zahl(b[1])}</b>`);
  };
  const weg = () => { cross.setAttribute("visibility", "hidden"); versteckeTip(); };
  hit.addEventListener("mousemove", bewegen); hit.addEventListener("mouseleave", weg);
  hit.addEventListener("touchstart", bewegen, { passive: true }); hit.addEventListener("touchmove", bewegen, { passive: true }); hit.addEventListener("touchend", weg);
}

/* ---------------- Chart heute ---------------- */
function renderChart() {
  const el = $("chart"), d = S.dash, r = d?.report, su = d?.setup;
  if (!d) return;
  const [x0, x1] = d.fx_window;
  const W = el.clientWidth || 640;
  const roh = (S.live?.pairs?.gbpjpy?.ohlc || []).filter((b) => b[0] >= x0 && b[0] < x1);
  const schritt = W < 520 ? 1800 : 900, kerzen = verdichte(roh, x0, schritt);
  const linie = roh.length ? [] : (S.live?.pairs?.gbpjpy?.bars || []).filter((b) => b[0] >= x0);
  const schienen = [], kaesten = [], marken = [], ringe = [];
  const aktiv = su?.status === "aktiv";
  if (aktiv) {
    const o = su.trade?.richtung ? su.orders.filter((x) => x.richtung === su.trade.richtung) : su.orders;
    for (const x of o) schienen.push(...setupSchienen(x));
    kaesten.push({ t0: fxZeit(su.start), t1: fxZeit(su.ende), fill: "rgba(242,184,75,0.05)" });
    marken.push(...tradeMarken(su.trade, fxZeit));
  }
  if (su?.spanne) kaesten.push({ t0: fxZeit("01:00"), t1: fxZeit(su.start), y0: su.spanne[0], y1: su.spanne[1], fill: "var(--asien)", stroke: "rgba(242,184,75,.55)", t: "Asien-Spanne" });
  const amdV = (d.amd?.varianten || []).filter((v) => v.daten?.spanne && v.phase !== "kein");
  for (const v of amdV) {
    kaesten.push({ t0: fxZeit(v.range_von), t1: fxZeit(v.range_bis), y0: v.daten.spanne[0], y1: v.daten.spanne[1], fill: "rgba(180,140,255,0.08)", stroke: "rgba(180,140,255,0.6)", dash: "3 3" });
    if (v.daten.sweep_zeit) ringe.push({ t: fxZeit(v.daten.sweep_zeit), y: v.daten.sweep_extrem });
    if (v.phase === "signal") {
      const vor = KURZ_ART[v.familie] || "AMD ";
      if (!["tp", "sl", "zeit"].includes(v.state)) schienen.push(...setupSchienen(v.daten, vor));
      marken.push(...tradeMarken(v.trade, fxZeit));
    }
  }
  if (r?.levels?.[0]) schienen.push({ y: r.levels[0], t: "Vortageshoch", leise: true }, { y: r.levels[1], t: "Vortagestief", leise: true });
  kerzenChart(el, { x0, x1, kerzen, schritt, linie, schienen, kaesten, marken, ringe, band: r?.range?.[0] ? r.range : null, jetzt: true, aria: "GBP/JPY heute mit Setup-Marken" });
  $("legende").innerHTML = `<span><i class="kasten" style="background:var(--bull)"></i>steigend</span><span><i class="kasten" style="background:var(--bear)"></i>fallend</span>` +
    (aktiv || amdV.some((v) => v.phase === "signal") ? `<span><i style="background:var(--entry)"></i>Entry</span><span><i style="background:var(--stop)"></i>SL</span><span><i style="background:var(--ziel)"></i>TP</span>` : "") +
    (r?.range?.[0] ? `<span><i class="kasten" style="background:rgba(127,178,255,.25)"></i>Schluss-Spanne 68 %</span>` : "") +
    (amdV.length ? `<span><i class="kasten" style="background:rgba(180,140,255,.25);border:1px dashed rgba(180,140,255,.6)"></i>Muster-Spanne</span>` : "");
}

/* ---------------- Treiber und Empfehlung ---------------- */
const RISIKO = { normal: "Risiko normal", halbiert: "Risiko halbieren", "kein neues Risiko": "Kein neues Risiko" };
const standText = (s) => (!s ? "–" : s.length > 10 ? uhr(new Date(s)) : datumLang(s).slice(0, 6));
const minus = (s) => esc(s).replace(/(^|[\s(])-(?=\d)/g, "$1−");   /* typografisches Minus in Server-Texten */
const tage = (n) => `${n} ${n === 1 ? "Tag" : "Tage"}`;
function treiberPlan(code, r) {
  if (!r?.exp?.[0] || !r?.levels?.[0]) return "";
  const [eh, et] = r.exp, [vh, vt] = r.levels, b = (v) => `<b>${zahl(v)}</b>`;
  if (code === "short" || code === "leicht_short")
    return `Shorts eher bei Rücklauf an ${b(eh)} (erw. Hoch) oder unter ${b(vt)} (Vortagestief). Ziel-Zone ${b(et)} (erw. Tief). Über ${b(vh)} (Vortageshoch) kippt das Bild.`;
  if (code === "long" || code === "leicht_long")
    return `Longs eher bei Rücklauf an ${b(et)} (erw. Tief) oder über ${b(vh)} (Vortageshoch). Ziel-Zone ${b(eh)} (erw. Hoch). Unter ${b(vt)} (Vortagestief) kippt das Bild.`;
  if (code === "long_meiden") return `Keine Longs. Shorts erst unter ${b(vt)} (Vortagestief), Ziel-Zone ${b(et)} (erw. Tief).`;
  return `Marken heute: erw. Hoch ${b(eh)} · erw. Tief ${b(et)} · Vortag ${b(vh)} / ${b(vt)}`;
}
/* Richtung aus der Treiber-Empfehlung (identisch mit WhatsApp), Trend und News als Gegencheck */
function richtungVon(t) {
  const st = t?.stufe ?? 0;
  if (t?.score == null) return { kl: "neutral", wort: "Keine Daten", stufe: "" };
  if (st >= 2) return { kl: "bull", wort: "Bullish", stufe: "klar" };
  if (st === 1) return { kl: "bull", wort: "Bullish", stufe: "leicht" };
  if (st <= -2) return { kl: "bear", wort: "Bearish", stufe: "klar" };
  if (st === -1) return { kl: "bear", wort: "Bearish", stufe: "leicht" };
  return { kl: "neutral", wort: "Neutral", stufe: "" };
}
function signalChip(name, wert) {
  const kl = wert > 0 ? "bull" : wert < 0 ? "bear" : "neutral";
  const txt = wert > 0 ? "bullish" : wert < 0 ? "bearish" : "neutral";
  return `<span class="chip-s ${kl}"><b>${wert > 0 ? "▲" : wert < 0 ? "▼" : "–"}</b>${name} ${txt}</span>`;
}
function amdChip() {
  const v = (S.dash?.amd?.varianten || []).find((x) => x.phase === "signal" && !["tp", "sl", "zeit"].includes(x.state)) ||
    (S.dash?.amd?.varianten || []).find((x) => x.phase === "manipulation");
  if (!v) return "";
  if (v.phase === "manipulation") return `<span class="chip-s zeit">⚠️ gleich mögliches Entry (${esc(v.familie === "369" ? v.name.split(" · ")[0] : v.name)})</span>`;
  const long = v.daten.richtung > 0;
  return `<span class="chip-s ${long ? "bull" : "bear"}"><b>${long ? "▲" : "▼"}</b>AMD ${long ? "Long" : "Short"}-Signal</span>`;
}
function renderUrteil() {
  const t = S.dash?.treiber, r = S.dash?.report, el = $("urteil");
  if (!t) { el.className = "urteil neutral"; el.innerHTML = `<div class="u-wort">Lädt …</div>`; $("k-urteil").textContent = ""; return; }
  const e = t.empfehlung || {}, ri = richtungVon(t);
  const items = (t.items || []).filter((i) => i.beitrag != null);
  const druecken = items.filter((i) => i.beitrag <= -1), stuetzen = items.filter((i) => i.beitrag >= 1);
  const summeAb = druecken.reduce((a, i) => a - i.beitrag, 0), summeAuf = stuetzen.reduce((a, i) => a + i.beitrag, 0);
  const gesamt = summeAb + summeAuf || 1;
  const warn = e.code === "long_meiden" || e.code === "abwarten";
  el.className = `urteil ${ri.kl}${warn ? " warnung" : ""}`;
  const k = $("k-urteil");
  k.className = `k-urteil ${ri.kl}`;
  k.textContent = t.score == null ? "" : `${ri.kl === "bull" ? "▲" : ri.kl === "bear" ? "▼" : "–"} ${ri.wort}`;
  const trend = r?.trend ?? 0, news = r?.news_score ?? 0;
  const pfeil = ri.kl === "bull" ? "▲" : ri.kl === "bear" ? "▼" : "◆";
  el.innerHTML = `
    <div class="u-oben">
      <div class="u-wort"><span class="u-pfeil" aria-hidden="true">${pfeil}</span>${esc(ri.wort)}${ri.stufe ? `<span class="u-stufe">${ri.stufe}</span>` : ""}</div>
      <div class="u-score"><span class="num">${t.score == null ? "–" : vz(t.score)}</span><span>Score von −100 bis +100</span></div>
    </div>
    ${warn ? `<div class="u-warn">${esc(e.titel)}: ${esc(e.text)}</div>` : `<p class="u-text">${esc(e.text || "")} <span class="u-risiko">${esc(RISIKO[e.risiko] || "")}</span></p>`}
    <div class="u-zug" role="img" aria-label="${druecken.length} Treiber drücken, ${stuetzen.length} stützen">
      <span class="ab" style="flex:${summeAb / gesamt}"></span><span class="auf" style="flex:${summeAuf / gesamt}"></span>
    </div>
    <div class="u-zug-l"><span>▼ ${druecken.length} drücken${druecken[0] ? `: ${esc(druecken.sort((a, b) => a.beitrag - b.beitrag).slice(0, 2).map((i) => i.kurz).join(", "))}` : ""}</span>
      <span>${stuetzen[0] ? `${esc(stuetzen.sort((a, b) => b.beitrag - a.beitrag).slice(0, 2).map((i) => i.kurz).join(", "))}: ` : ""}${stuetzen.length} stützen ▲</span></div>
    <div class="u-chips">${signalChip("Treiber", Math.sign(t.stufe || 0))}${signalChip("Trend", trend)}${signalChip("News", news)}
      ${t.termin_hinweis ? `<span class="chip-s zeit">⏰ ${esc(t.termin_hinweis)}</span>` : ""}${amdChip()}</div>`;
}
function renderTreiber() {
  const t = S.dash?.treiber, r = S.dash?.report;
  if (!t) { $("tr-liste").innerHTML = ""; $("tr-plan").innerHTML = ""; $("tr-stand").textContent = ""; return; }
  const e = t.empfehlung || {};
  $("tr-stand").textContent = `${t.abdeckung.n} von ${t.abdeckung.von} verfügbar, Stand ${uhr(new Date(t.stand))}`;
  const hinweise = (e.hinweise || []).map((h) => esc(h)).join(" ");
  const plan = treiberPlan(e.code, r);
  $("tr-plan").innerHTML = [plan, hinweise].filter(Boolean).join("<br>");
  $("tr-liste").innerHTML = t.items.map((i) => {
    const b = i.beitrag, auf = S.trOffen === i.id;
    const kl = i.signal == null ? "fehlt" : i.wirkung === "stützt" ? "auf" : i.wirkung === "drückt" ? "ab" : "flach";
    const pfeil = { fehlt: "·", auf: "▲", ab: "▼", flach: "–" }[kl];
    const breite = b == null ? 0 : Math.min(50, (Math.abs(b) / 20) * 50);
    return `<div class="tr-zeile${auf ? " offen" : ""}${i.signal == null ? " leise" : ""}">
      <button class="tr-kopf" data-id="${esc(i.id)}" aria-expanded="${auf}">
        <span class="tr-pfeil ${kl}" aria-label="${esc(i.wirkung || "keine Daten")}">${pfeil}</span>
        <span class="tr-name">${esc(i.name)}<small>${esc(i.text)}</small></span>
        <span class="tr-wert num">${minus(i.wert_text)}<small>${minus(i.aenderung_text || "")}</small></span>
        <span class="tr-balken" title="Beitrag zum Score: ${b == null ? "–" : vz(b, 1)} von max. ±${i.gewicht}"><i class="${b > 0 ? "pos" : "neg"}" style="width:${breite}%;left:${b > 0 ? 50 : 50 - breite}%"></i></span>
      </button>
      ${auf ? `<div class="tr-mehr"><p>${esc(i.warum)}</p>
        <div class="tr-meta"><span>Gewicht ${i.gewicht}</span><span>Beitrag ${b == null ? "–" : vz(b, 1)}</span><span>${esc(i.quelle)}</span><span>${esc(i.takt)}</span><span>Stand ${esc(standText(i.stand))}</span></div>
        ${i.id === "intervention" && i.warnungen?.length ? `<ul class="tr-warn">${i.warnungen.map((w) => `<li>${esc(w.title)} <span>${esc(w.source)}</span></li>`).join("")}</ul>` : ""}</div>` : ""}
    </div>`;
  }).join("");
  $("tr-liste").querySelectorAll(".tr-kopf").forEach((k) => k.addEventListener("click", () => { S.trOffen = S.trOffen === k.dataset.id ? null : k.dataset.id; renderTreiber(); }));
}

/* ---------------- AMD-Muster (Akkumulation – Manipulation – Distribution) ---------------- */
const AMD_ENDE = { tp: ["tp", "Ziel erreicht"], sl: ["sl", "Stop erreicht"], zeit: ["neutral", "zum Tagesende geschlossen"] };
function lrSchritte(v) {
  const d = v.daten, ph = v.phase;
  const sp = d?.spanne ? `${zahl(d.spanne[1])} – ${zahl(d.spanne[0])} (${zahl(d.breite_pips, 0)} P)` : "bildet sich";
  const a = { kl: d?.spanne ? "fertig" : (ph === "akkumulation" ? "aktiv" : "offen"), titel: "Range", text: `${v.range_von}–${v.range_bis}: ${sp}` };
  let b = { kl: d?.spanne ? "aktiv" : "offen", titel: "Ausbruch", text: `5-Min-Schluss über ${d?.spanne ? zahl(d.spanne[0]) : "Hoch"} oder unter ${d?.spanne ? zahl(d.spanne[1]) : "Tief"} bis ${v.manip_bis}` };
  let c = { kl: "offen", titel: "Rücklauf → Entry", text: "Kurs kommt zurück in die Range → Stop-Order an der Ausbruchskante, SL 30 / TP 45 Pips" };
  if (d?.richtung) {
    b = { kl: "fertig", titel: "Ausbruch", text: `nach ${d.richtung > 0 ? "oben" : "unten"} (${d.ausbruch_zeit})` };
    c.kl = ph === "ausbruch" ? "aktiv" : c.kl;
    if (ph === "ausbruch") c.text = `Warte auf Rücklauf bis ${zahl(d.richtung > 0 ? d.spanne[0] : d.spanne[1])} – dann kommt die WhatsApp`;
  }
  if (ph === "signal") c = { kl: d.richtung > 0 ? "long" : "short", titel: `Entry: ${d.richtung > 0 ? "LONG" : "SHORT"}`,
    text: `${d.richtung > 0 ? "Buy" : "Sell"}-Stop ${zahl(d.entry)} (bis ${d.gueltig_bis}) · SL ${zahl(d.sl)} (−${d.risiko_pips} P) · TP ${zahl(d.tp)} (+${d.ziel_pips} P) · löschen bei ${zahl(d.storno)}` };
  if (ph === "kein") c = { kl: "aus", titel: "Kein Trade heute", text: d?.grund || "" };
  return [a, b, c];
}
function amdSchritte(v) {
  if (v.familie === "lr") return lrSchritte(v);
  const d = v.daten, ph = v.phase;
  const sp = d?.spanne ? `${zahl(d.spanne[1])} – ${zahl(d.spanne[0])} (${zahl(d.breite_pips, 0)} P)` : "bildet sich";
  const a = { kl: d ? "fertig" : "aktiv", titel: "Akkumulation", text: `${v.range_von}–${v.range_bis}: ${sp}` };
  const z9 = v.familie === "369";
  let m = { kl: "offen", titel: "Manipulation", text: z9 ? `Sweep über Hoch/unter Tief bis ${v.manip_bis}?` : `Fehlausbruch bis ${v.manip_bis}?` };
  let di = { kl: "offen", titel: "Distribution", text: z9 ? "Einstieg erst nach kräftigem Strukturbruch, dann im Rücklauf" : "Einstieg erst nach Rücklauf in die Spanne" };
  if (d?.sweep_seite) m = { kl: ph === "manipulation" ? "aktiv" : "fertig", titel: "Manipulation",
    text: `Schon passiert: Kurs lief ${d.sweep_seite < 0 ? "unter das Tief" : "über das Hoch"} der Spanne – ${d.sweep_seite < 0 ? "tiefster" : "höchster"} Punkt ${zahl(d.sweep_extrem)}${d.sweep_zeit ? ` um ${d.sweep_zeit}` : ""}` };
  if (ph === "manipulation") di.text = v.familie === "369"
    ? `Signal, wenn bis ${d.bis} eine kräftige 5-Min-Kerze ${d.sweep_seite < 0 ? "über" : "unter"} ${zahl(d.mss)} schließt (Strukturbruch)`
    : `Signal, wenn eine 15-Min-Kerze ${d.sweep_seite < 0 ? "über " + zahl(d.spanne[1]) : "unter " + zahl(d.spanne[0])} schließt`;
  if (ph === "signal") {
    const long = d.richtung > 0;
    di = { kl: long ? "long" : "short", titel: `Distribution: ${long ? "LONG" : "SHORT"}`,
      text: `${d.typ === "limit" ? `Limit ${zahl(d.entry)} (bis ${d.gueltig_bis})` : `Entry ${zahl(d.entry)}`} · SL ${zahl(d.sl)} (−${d.risiko_pips} P) · TP ${zahl(d.tp)} (+${d.ziel_pips} P) · ${Math.abs(d.tp2 - d.entry) < Math.abs(d.tp - d.entry) ? "Zwischenziel" : "TP2"} ${zahl(d.tp2)}${z9 ? " (Gegenseite der Spanne)" : ""}` };
  }
  if (ph === "kein") { const z = d?.sweep_seite ? m : a; if (!d?.sweep_seite) m.text = "–"; di = { kl: "aus", titel: "Kein AMD heute", text: d?.grund || "" }; void z; }
  return [a, m, di];
}
function amdStatus(v) {
  if (v.phase !== "signal") return v.phase === "manipulation" ? `<span class="status wartet">⚠️ Achtung – gleich mögliches Entry</span>` : "";
  if (v.state === "verfallen") return `<span class="status neutral">Kein Trade – ${v.daten?.typ === "limit" ? `Limit ${zahl(v.daten.entry)} bis ${esc(v.daten.gueltig_bis || "")} nicht erreicht` : v.daten?.typ === "stop" ? "Order gelöscht (nicht ausgelöst oder Gegenseite erreicht)" : "kein Einstieg"}</span>`;
  const tr = v.trade || {}, e = AMD_ENDE[v.state];
  if (e) return `<span class="status ${e[0]}">${e[1]} · ${vz(tr.pips, 0, " Pips")}${tr.t_exit ? ` um ${esc(tr.t_exit)}` : ""}</span>`;
  if (v.state === "läuft") { const p = livePreis(); const pl = p && tr.entry ? (tr.richtung * (p - tr.entry)) / PIP : null; return `<span class="status laeuft">Läuft seit ${esc(tr.t_entry || "")} · ${vz(pl, 0, " Pips")}</span>`; }
  if (v.daten?.typ === "stop") return `<span class="status wartet">⚠️ Gleich mögliches Entry – ${v.daten.richtung > 0 ? "Buy" : "Sell"}-Stop ${zahl(v.daten.entry)} bis ${esc(v.daten.gueltig_bis || "")}</span>`;
  if (v.daten?.typ === "limit") return `<span class="status wartet">Signal ${esc(v.daten.signal_schluss || v.daten.signal_zeit || "")} – Kauf-/Verkaufs-Limit ${zahl(v.daten.entry)} bis ${esc(v.daten.gueltig_bis || "")}, noch nicht gefüllt</span>`.replace("Kauf-/Verkaufs-Limit", v.daten.richtung > 0 ? "Kauf-Limit" : "Verkaufs-Limit");
  return `<span class="status wartet">Signal ${esc(v.daten?.signal_schluss || v.daten?.signal_zeit || "")} – Einstieg jetzt zum Marktkurs</span>`;
}
function lrDiagnose(g) {
  if (!g) return "";
  const k = (g.kerzen || []).slice(-12).map((x) => `${x[0]} ${zahl(x[3])}`).join(" · ");
  return (g.fehler ? `<p class="hinweis" style="color:#ff6b6b">⚠️ Fehler im Muster-Wächter ${esc(g.fehler.zeit)}: ${esc(g.fehler.fehler)} ${esc((g.fehler.ort || []).join(" "))}</p>` : "") +
    (k ? `<p class="hinweis">Server-Kerzen (5 Min, Schlusskurs): ${esc(k)}</p>` : "");
}
function renderAmd() {
  const a = S.dash?.amd, el = $("amd");
  if (!a) { el.innerHTML = `<p class="leer">AMD-Erkennung startet mit dem nächsten Update.</p>`; return; }
  const b = a.bilanz || {}, bt = S.bt?.setups || {};
  $("amd-bilanz").textContent = b.trades ? `live: ${b.trades} Trades, ${vz(b.summe_pips, 0, " Pips")}` : "neu – wird gemessen";
  const PHASE = { akkumulation: "Spanne bildet sich", warten: "wartet auf das Zeitfenster", kein: "heute kein Muster", ausbruch: "Ausbruch – warte auf Rücklauf" };
  const auf = [...el.querySelectorAll("details.amd-zeile")].reduce((m, d) => ({ ...m, [d.dataset.id]: d.open }), {});
  el.innerHTML = a.varianten.map((v) => `<details class="amd-zeile" data-id="${esc(v.id)}"${(auf[v.id] ?? ["manipulation", "signal"].includes(v.phase)) ? " open" : ""}>
      <summary class="amd-kopf"><b>${esc(v.familie === "369" ? v.name.split(" · ")[0] : v.name)}</b>${amdStatus(v) || `<span class="status neutral">${esc(PHASE[v.phase] || (v.phase ? v.phase : "wartet auf das Zeitfenster"))}</span>`}</summary>
      <div class="amd-bt ${v.bewaehrt ? "ok" : ""}">${v.backtest?.n ? `${v.bewaehrt ? "✅ Backtest positiv – WhatsApp an" : (v.immer ? "📲 WhatsApp an (Vorwarnung, Entry, Ergebnis) – Backtest nicht positiv" : "🔬 Nur Beobachtung – Backtest nicht positiv, keine WhatsApp")} · ${v.backtest.n} Trades, ${pz(v.backtest.trefferquote)} Treffer, Ø ${vz(v.backtest.avg_pips, 1, " P")} nach Kosten` : "Backtest folgt – bis dahin nur Beobachtung"}</div>
      <ol class="amd-schritte">${amdSchritte(v).map((s) => `<li class="${s.kl}"><span class="t">${esc(s.titel)}</span><span class="x">${esc(s.text)}</span></li>`).join("")}</ol>${v.id === "lr_london" ? lrDiagnose(a.diagnose) : ""}
    </details>`).join("") +
    `<p class="hinweis">AMD: Fehlausbruch aus einer ruhigen Spanne und Rücklauf hinein → Gegenrichtung, Stop hinter dem Fehlausbruch, Ziel Gegenseite. 3-6-9: Spanne 08:10–08:40, Sweep bis 09:15, kräftiger Strukturbruch bis 09:45 → Limit auf halbem Weg zurück, Stop hinter dem Sweep, Ziel 2R. London-Retest: Range = 5-Min-Kerze 09:30 Berlin (30 Min nach London-Open), Ausbruch per Schlusskurs, Rücklauf in die Range → Stop-Order an der Kante in drei gleich großen Teilen: A SL 30 / TP 45, B SL 25 / TP 90, C SL 30 ohne Ziel bis 21:00. Gelöscht bei Erreichen der Gegenseite oder um 13:00. Ausbruch nach unten erst nach 09:45 = schwaches Setup, wird ausgelassen. WhatsApp für alle hier gezeigten Muster: Vorwarnung, sobald nur noch der Auslöser fehlt, dann Entry, Entwarnung oder Ergebnis. Keine Anlageberatung.</p>`;
}

/* ---------------- Studie: was GBP/JPY bewegt hat ---------------- */
function renderStudie() {
  const s = S.dash?.treiber_studie;
  if (!s) { $("studie").innerHTML = `<p class="leer">Studie nicht verfügbar.</p>`; return; }
  const pc = (v, d = 2) => `${zahl(v, d)} %`;
  $("sum-studie").textContent = `${s.zerlegung.yen_pct} % kommen über den Yen · BoJ-Tage ${zahl(s.termine[0]?.faktor, 1)}× Bewegung`;
  let h = `<div class="kpis">${kpi(pc(s.zerlegung.yen_pct, 0), "der Schwankung über den Yen", `Pfund: ${s.zerlegung.pfund_pct} %`)}
    ${kpi(pc(s.basis.avg_abs), "Ø Tagesbewegung", `Median ${pc(s.basis.median_abs)}`)}
    ${kpi(pc(s.basis.anteil_ueber_1pct, 1), "der Tage über 1 %", `${s.basis.tage_ueber_1pct} von ${s.tage} Tagen`)}
    ${kpi(s.tage, "Handelstage", `${datumLang(s.zeitraum[0])} – ${datumLang(s.zeitraum[1])}`)}</div>`;
  h += `<h3>Termine: wie stark bewegen sie GBP/JPY?</h3><div class="tabbox"><table><thead><tr><th>Termin</th><th class="r">Ø Bewegung</th><th class="r">× normal</th><th class="r">über 1 %</th><th class="r">Fälle</th></tr></thead><tbody>` +
    s.termine.map((t) => `<tr><td class="wrap">${esc(t.name)}${t.notiz ? `<div class="hinweis">${esc(t.notiz)}</div>` : ""}</td><td class="r">${pc(t.avg_abs)}</td><td class="r${t.faktor >= 1.5 ? " stark" : ""}">${zahl(t.faktor, 2)}×</td><td class="r">${t.anteil_ueber_1pct} %</td><td class="r">${t.n}</td></tr>`).join("") +
    `</tbody></table></div><p class="hinweis">Ein Tag ohne große Termine bewegt GBP/JPY im Schnitt ${pc(s.basis.ruhig_avg_abs)}. Gemessen von Mittag zu Mittag (New York).</p>`;
  const maxK = Math.max(...s.kategorien.map((k) => k.anzahl));
  h += `<h3>Ursachen der 40 größten Tagesbewegungen</h3><div class="st-balken">` +
    s.kategorien.map((k) => `<div><span>${esc(k.name)}</span><i style="width:${(k.anzahl / maxK) * 100}%"></i><b>${k.anzahl}</b></div>`).join("") + `</div>`;
  const tabelle = (zeilen, kopf, datum) => `<div class="tabbox"><table><thead><tr><th>${kopf}</th><th class="r">GBP/JPY</th><th>Ursache</th></tr></thead><tbody>` +
    zeilen.map((g) => `<tr><td>${datumLang(g[datum])}</td><td class="r ${g.r > 0 ? "ok" : "nein"}">${vz(g.r, 2, " %")}</td><td class="wrap">${esc(g.ursache)}</td></tr>`).join("") + `</tbody></table></div>`;
  h += `<h3>Die 20 größten Tage</h3>${tabelle(s.grosse_tage, "Tag", "datum")}`;
  h += `<h3>Die stärksten 5-Tage-Schübe</h3>${tabelle(s.schuebe_5t, "bis", "bis")}`;
  h += `<h3>Was die Daten sagen</h3><div class="st-befunde">` + s.befunde.map((b) => `<div><b>${esc(b.titel)}</b><p>${esc(b.text)}</p></div>`).join("") + `</div>`;
  h += `<p class="hinweis">${esc(s.daten)}.</p>`;
  $("studie").innerHTML = h;
}

/* ---------------- Tag auf einen Blick ---------------- */
function renderBlick() {
  const r = S.dash?.report, v = S.dash?.prev_close?.gbpjpy;
  const zelle = (l, w, h) => `<div><div class="l">${l}</div><div class="w">${w}</div><div class="h">${h}</div></div>`;
  if (!r) { $("blick").innerHTML = zelle("Prognose", "kommt um 06:45", "") + zelle("Erwartetes Hoch / Tief", "–", "") + zelle("Vortag Hoch / Tief", v ? `${zahl(v.high)} / ${zahl(v.low)}` : "–", ""); return; }
  $("blick").innerHTML =
    zelle("Schluss mit 68 %", `${zahl(r.range[0])} – ${zahl(r.range[1])}`, `Tagesschwankung ATR ${zahl(r.atr_pips, 0)} Pips`) +
    zelle("Erwartetes Hoch / Tief", `${zahl(r.exp[0])} / ${zahl(r.exp[1])}`, "wird an jedem zweiten Tag erreicht") +
    zelle("Vortag Hoch / Tief", `${zahl(r.levels[0])} / ${zahl(r.levels[1])}`, "Ausbruch darüber/darunter = Richtungswechsel");
}

/* ---------------- Termine ---------------- */
function renderTermine() {
  const heute = berlinTag(new Date()), jetzt = new Date();
  const liste = (S.dash?.calendar || []).filter((t) => berlinTag(new Date(t.ts)) === heute);
  $("termine").innerHTML = liste.length ? liste.map((t) => {
    const d = new Date(t.ts), auf = S.offen === t.id;
    return `<div class="termin${d < jetzt ? " vorbei" : ""}" data-id="${t.id}" role="button" tabindex="0" aria-expanded="${auf}">
      <span class="z">${uhr(d)}</span><span class="imp ${t.impact}" title="${t.impact === "high" ? "hoher" : "mittlerer"} Einfluss"></span>
      <span>${FLAGGE[t.currency] || ""} ${esc(t.title)}${t.faktor ? `<span class="fak${t.faktor >= 1.5 ? " hoch" : ""}" title="So viel Bewegung wie ein normaler Tag (Studie 2023–2026)">${zahl(t.faktor, 1)}×</span>` : ""}</span>
      ${auf ? `<div class="det"><span>Forecast ${esc(t.forecast || "–")}</span><span>Previous ${esc(t.previous || "–")}</span><span>Actual ${esc(t.actual || "n/v")}</span><div>${esc(t.effect || "Wirkung kommt mit dem Morgenreport.")}</div>${t.faktor ? `<div>Seit 2023 an solchen Tagen: GBP/JPY Ø ${zahl(t.avg_abs, 2)} % Bewegung (${zahl(t.faktor, 1)}× normal), ${t.anteil_1pct} % der Tage über 1 %.</div>` : ""}</div>` : ""}</div>`;
  }).join("") : `<p class="leer" style="padding:4px 0">Heute keine wichtigen Termine für GBP, JPY oder USD.</p>`;
  $("termine").querySelectorAll(".termin").forEach((z) => {
    const f = () => { S.offen = S.offen === z.dataset.id ? null : z.dataset.id; renderTermine(); };
    z.addEventListener("click", f); z.addEventListener("keydown", (e) => { if (e.key === "Enter") f(); });
  });
  renderCountdown();
}
function renderCountdown() {
  const jetzt = new Date();
  const n = (S.dash?.calendar || []).filter((t) => t.impact === "high" && new Date(t.ts) > jetzt).sort((a, b) => a.ts.localeCompare(b.ts))[0];
  if (!n) { $("countdown").textContent = "Kein roter Termin mehr heute"; return; }
  let s = Math.round((new Date(n.ts) - jetzt) / 1000); const h = Math.floor(s / 3600); s -= h * 3600; const m = Math.floor(s / 60); s -= m * 60;
  $("countdown").innerHTML = `Nächster roter Termin in <b>${h ? h + ":" : ""}${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}</b>`;
}

/* ---------------- Lage + News ---------------- */
function renderLage() {
  const r = S.dash?.report;
  $("sum-lage").textContent = r?.news_reason || "";
  $("lage").innerHTML = r ? `<p><b>🇬🇧 GBP</b>${esc(r.lage_gbp || "–")}</p><p><b>🇯🇵 JPY</b>${esc(r.lage_jpy || "–")}</p>
    <p><b>Nachrichtenlage</b>${esc(r.reason_long || "–")}</p><p><b>Risiken</b>${esc(r.risks || "–")}</p>` +
    (r.missing?.length ? `<p class="warn">Heute fehlende Quellen: ${esc(r.missing.join(", "))}</p>` : "") : `<p>Kommt mit dem Morgenreport um 06:45.</p>`;
  const f = S.newsFilter;
  const liste = (S.dash?.news || []).filter((n) => f === "ALL" || (n.currencies || []).includes(f));
  $("news").innerHTML = liste.length ? liste.map((n) => {
    const e = n.effect || "", kl = e.endsWith("+") ? "plus" : e.endsWith("-") ? "minus" : "neutral";
    const lab = e && e !== "neutral" ? `${e.slice(0, 3)} ${e.endsWith("+") ? "positiv" : "negativ"}` : "neutral";
    return `<li><div class="k"><span>${uhr(new Date(n.ts))}</span><span>${esc(n.source)}</span>${n.effect ? `<span class="tag ${kl}">${esc(lab)}</span>` : ""}</div>
      <a href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">${esc(n.title)}</a>${n.note ? `<div class="e">${esc(n.note)}</div>` : ""}</li>`;
  }).join("") : `<li class="leer">Keine passenden Meldungen in den letzten 24 Stunden.</li>`;
}
/* ---------------- Aussagen wichtiger Personen ---------------- */
const AUSSAGE_RICHTUNG = { "GBP+": ["▲", "plus", "GBP/JPY ↑"], "GBP-": ["▼", "minus", "GBP/JPY ↓"], "JPY+": ["▼", "minus", "GBP/JPY ↓"],
  "JPY-": ["▲", "plus", "GBP/JPY ↑"], "USD+": ["–", "neutral", "USD-Thema"], "USD-": ["–", "neutral", "USD-Thema"], "neutral": ["–", "neutral", "unklar"] };
function renderAussagen() {
  const liste = S.dash?.aussagen || [];
  $("aussagen").innerHTML = liste.length ? liste.map((a) => {
    const [pf, kl, txt] = AUSSAGE_RICHTUNG[a.effect] || AUSSAGE_RICHTUNG.neutral;
    const d = new Date(a.ts), heute = d.toDateString() === new Date().toDateString();
    const zeit = heute ? uhr(d) : d.toLocaleDateString("de-DE", { weekday: "short" }) + " " + uhr(d);
    return `<li><div class="a-kopf"><b>${esc(a.speaker)}</b><span class="a-zeit">${zeit}</span><span class="tag ${kl}">${pf} ${txt}</span></div>
      <a href="${esc(a.url)}" target="_blank" rel="noopener noreferrer">${esc(a.statement || a.title)}</a></li>`;
  }).join("") : `<li class="leer">Keine wichtigen Aussagen in den letzten 48 Stunden.</li>`;
}
$("news-filter").addEventListener("click", (e) => {
  const b = e.target.closest(".chip"); if (!b) return;
  S.newsFilter = b.dataset.f; $("news-filter").querySelectorAll(".chip").forEach((c) => c.classList.toggle("an", c === b)); renderLage(); renderAussagen();
});

/* ---------------- Montag long (Papier-Beobachtung) ---------------- */
function renderMontag() {
  const m = S.dash?.montag; if (!m) { $("montag").innerHTML = `<p class="hinweis">Noch keine Daten.</p>`; return; }
  const b = m.bilanz || {}, o = m.offen, kl = (v) => (v > 0 ? "ok" : v < 0 ? "nein" : "");
  const dt = (d) => new Date(d + "T12:00:00").toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "2-digit" });
  $("montag-stand").textContent = b.montage ? `${b.montage} Montage live` : "startet am nächsten Montag";
  let h = `<p class="hinweis">${esc(m.regel)}. Nur Papier – nach etwa 3 Monaten entscheiden.</p>`;
  if (o) h += `<div class="montag-offen"><b>Heute läuft:</b> Einstieg ${o.entry.toLocaleString("de-DE")} → jetzt ${o.kurs.toLocaleString("de-DE")}
    <span class="${kl(o.pips)}"><b>${vz(o.pips, 1, " P")}</b></span> <span class="hinweis">(tiefster Stand ${vz(o.tief_pips, 0)}, höchster ${vz(o.hoch_pips, 0)})</span></div>`;
  h += `<div class="kpis">${kpi(b.montage ?? 0, "Montage live")}${kpi(pz(b.plus_pct), "im Plus")}${kpi(vz(b.summe_pips, 0, " P"), "Summe nach Kosten")}${kpi(vz(b.avg_pips, 1, " P"), "Ø je Montag")}</div>`;
  h += `<div class="tabbox"><table><thead><tr><th>Backtest</th><th class="r">Montage</th><th class="r">Ø</th><th class="r">im Plus</th><th class="r">Summe</th></tr></thead><tbody>` +
    (m.backtest || []).map((x) => `<tr><td>${esc(x.zeitraum)}</td><td class="r">${x.tage}</td><td class="r">${vz(x.avg_pips, 1, " P")}</td><td class="r">${x.plus_pct} %</td><td class="r">${vz(x.summe_pips, 0, " P")}</td></tr>`).join("") + `</tbody></table></div>`;
  if ((m.liste || []).length) h += `<div class="tabbox"><table><thead><tr><th>Montag</th><th class="r">Einstieg</th><th class="r">Ausstieg</th><th class="r">tiefster</th><th class="r">Pips</th></tr></thead><tbody>` +
    m.liste.map((r) => `<tr><td>${dt(r.date)}</td><td class="r">${r.entry.toLocaleString("de-DE")}</td><td class="r">${r.kurs.toLocaleString("de-DE")}</td><td class="r">${vz(r.tief_pips, 0)}</td><td class="r ${kl(r.pips)}"><b>${vz(r.pips, 0)}</b></td></tr>`).join("") + `</tbody></table></div>`;
  $("montag").innerHTML = h;
}

/* ---------------- Bilanz: Setup + Prognose ---------------- */
function kpi(w, l, v = "") { return `<div class="kpi"><div class="w">${w}</div><div class="l">${l}</div>${v ? `<div class="v">${v}</div>` : ""}</div>`; }
const pz = (x) => (x == null ? "–" : `${x.toLocaleString("de-DE")} %`);
function renderBilanz() {
  const d = S.dash; if (!d) return;
  const b = d.setup_bilanz || {}, hist = d.setup_historie, q = d.stats?.q30 || {}, bt = S.bt;
  $("sum-bilanz").textContent = bt?.woche ? `Letzte Woche: ${Object.values(bt.woche.setups || {}).reduce((a, x) => a + (x.trades || []).length, 0)} Trades, ${vz(Object.values(bt.woche.setups || {}).reduce((a, x) => a + (x.trades || []).reduce((c, y) => c + y.pips, 0), 0), 0, " Pips")}` : b.trades ? `Setup live: ${b.trades} Trades, ${vz(b.summe_pips, 0, " Pips")}` : "Backtest und Live-Bilanz";
  const wo = bt?.woche, ERGZ = { tp: "✅", sl: "❌", zeit: "⏹" };
  let h = "";
  if (wo) {
    const zeilen = Object.values(wo.setups || {});
    h += `<h3>Letzte Woche ${datumLang(wo.von).slice(0, 6)}–${datumLang(wo.bis).slice(0, 6)} (Regeln wie live, 3 Pips Kosten)</h3><div class="tabbox"><table class="vt-bilanz"><thead><tr><th>Setup</th><th class="r">Trades</th><th class="r">✅ Ziel</th><th class="r">❌ Stop</th><th>Tage</th><th class="r">Summe</th></tr></thead><tbody>` +
      zeilen.map((x) => { const t = x.trades || [], sum = t.reduce((a, b) => a + b.pips, 0);
        return `<tr><td>${esc(x.name)}</td><td class="r">${t.length}</td><td class="r ok">${t.filter((y) => y.grund === "tp").length}</td><td class="r nein">${t.filter((y) => y.grund === "sl").length}</td>
          <td class="wrap">${t.map((y) => `${wochentag(y.date)} ${y.richtung > 0 ? "▲" : "▼"} ${ERGZ[y.grund] || ""} ${vz(y.pips, 0)}`).join(" · ") || `<span class="hinweis">keine</span>`}</td>
          <td class="r ${sum > 0 ? "ok" : sum < 0 ? "nein" : ""}"><b>${t.length ? vz(sum, 0, " P") : "–"}</b></td></tr>`; }).join("") + `</tbody></table></div>`;
  }
  h += `<h3>Setup live (seit Start)</h3><div class="kpis">${kpi(b.trades ?? 0, "Trades", `${b.aktive_tage ?? 0} von ${b.tage ?? 0} Tagen mit Setup`)}
    ${kpi(pz(b.treffer_pct), "Gewinner")}${kpi(vz(b.summe_pips, 0, " P"), "Summe nach 3 Pips Kosten")}${kpi(vz(b.avg_pips, 1, " P"), "Ø je Trade")}</div>`;
  const liste = d.setup_liste || [];
  if (liste.length) {
    h += `<div class="tabbox"><table><thead><tr><th>Tag</th><th>Setup</th><th>Ergebnis</th><th class="r">Pips</th></tr></thead><tbody>` +
      liste.map((s) => {
        const res = s.result || {}, p = res.pips;
        const erg = s.status !== "aktiv" ? `<span class="hinweis">kein Setup</span>` : res.grund === "tp" ? `<span class="ok">Ziel</span>` : res.grund === "sl" ? `<span class="nein">Stop</span>` : res.grund === "zeit" ? "Tagesende" : res.grund === "kein_entry" ? "kein Ausbruch" : "offen";
        return `<tr><td>${wochentag(s.date)} ${datumLang(s.date).slice(0, 6)}</td><td class="wrap">${s.status === "aktiv" ? (s.trend > 0 ? "Long" : "Short") : esc(s.grund || "")}</td><td>${erg}</td><td class="r">${p == null ? "" : vz(p, 0)}</td></tr>`;
      }).join("") + "</tbody></table></div>";
  }
  if (bt?.setups?.london_trend) {
    const k = bt.setups.london_trend.kennzahlen, kb = bt.setups.london_beide?.kennzahlen;
    h += `<h3>Zum Vergleich: 09:00-Setup über 2 Jahre (${datumLang(bt.von.slice(0, 10))} – ${datumLang(bt.bis.slice(0, 10))})</h3>
      <div class="kpis">${kpi(k.n ?? 0, "Trades")}${kpi(pz(k.trefferquote), "Gewinner")}${kpi(vz(k.avg_pips, 1, " P"), "Ø je Trade nach Kosten", kb ? `ohne Trendfilter: ${vz(kb.avg_pips, 1, " P")}` : "")}${kpi(k.profit_faktor == null ? "–" : k.profit_faktor.toLocaleString("de-DE"), "Profit-Faktor", `max. Rückgang ${k.max_drawdown_pips ?? "–"} P`)}</div>
      <p class="hinweis">Diesen Zeitraum kannte ich beim Entwickeln der Regel nicht. Er ist deshalb der ehrlichste Test. Prognose-Spanne traf hier ${pz(bt.prognose?.spanne_abdeckung_pct)} der Tagesschlüsse (Ziel 68 %).</p>`;
  }
  if (hist) {
    h += `<h3>Alle getesteten Setups, ${esc(hist.daten.split(" (")[0])}</h3><div class="tabbox"><table><thead><tr><th>Setup</th><th class="r">Trades</th><th class="r">Gewinner</th><th class="r">Ø 2012–18</th><th class="r">Ø 2019–22</th><th class="r">Profit-Faktor</th></tr></thead><tbody>` +
      Object.values(hist.setups).map((s) => `<tr${s.live ? ' style="color:var(--entry)"' : ""}><td>${esc(s.name)}${s.live ? " (aktiv)" : ""}</td><td class="r">${s.gesamt.n}</td><td class="r">${s.gesamt.trefferquote.toLocaleString("de-DE")} %</td>
        <td class="r ${s.in.avg_pips > 0 ? "ok" : "nein"}">${vz(s.in.avg_pips, 1)}</td><td class="r ${s.out.avg_pips > 0 ? "ok" : "nein"}">${vz(s.out.avg_pips, 1)}</td><td class="r">${(s.gesamt.profit_faktor ?? 0).toLocaleString("de-DE")}</td></tr>`).join("") +
      `</tbody></table></div><p class="hinweis">Ø Pips je Trade nach ${hist.kosten_pips} Pips Kosten. Optimiert auf 2012–18, geprüft auf 2019–22. Nur das London-Setup in Trendrichtung lag in beiden Zeiträumen im Plus, der Vorteil ist klein. Längste Verlustserie im Backtest: ${hist.setups.london_trend.gesamt.max_verlustserie} Trades.</p>`;
  }
  h += `<h3>Tagesprognose (letzte 30 Tage)</h3><div class="kpis">${kpi(pz(q.range_pct), "Schluss in der Spanne", "Ziel 68 %")}${kpi(pz(q.direction_pct), "Trendregel richtig", `Vortagesrichtung: ${pz(q.naive_direction_pct)}`)}
    ${kpi(pz(q.news_pct), "News-Tendenz richtig", "Einschätzung von Claude")}${kpi(q.n ?? 0, "ausgewertete Tage")}</div>
    <p class="hinweis">Historisch trifft keine einfache Regel die Tagesrichtung deutlich öfter als 50 %. Trend und News sind Orientierung, keine Vorhersage.</p>`;
  const tv = d.treiber_verlauf || [];
  const ok = (x) => (x == null ? `<span class="hinweis">–</span>` : x ? `<span class="ok">✓</span>` : `<span class="nein">✗</span>`);
  h += `<h3>Treiber-Empfehlung (letzte 30 Tage)</h3><div class="kpis">${kpi(pz(q.treiber_pct), "Richtung am selben Tag", `${tage(q.treiber_n ?? 0)} mit klarer Richtung (Score ab ±15)`)}
    ${kpi(pz(q.treiber5_pct), "Richtung über 5 Tage", `${q.treiber5_n ?? 0} ausgewertet`)}</div>` +
    (tv.length ? `<div class="tabbox"><table><thead><tr><th>Tag</th><th class="r">Score</th><th>Empfehlung 06:45</th><th class="r">Tag</th><th class="r">5 Tage</th></tr></thead><tbody>` +
      tv.slice(0, 10).map((x) => `<tr><td>${wochentag(x.date)} ${datumLang(x.date).slice(0, 6)}</td><td class="r">${vz(x.score)}</td><td>${esc(x.ampel || "–")}</td><td class="r">${ok(x.hit)}</td><td class="r">${ok(x.hit5)}</td></tr>`).join("") +
      `</tbody></table></div>` : "") +
    `<p class="hinweis">Die Treiber zeigen Rückenwind und Risiko, nicht die sichere Richtung. Über 5 Tage sollten sie besser treffen als am einzelnen Tag – das wird hier ehrlich nachgemessen.</p>`;
  $("bilanz").innerHTML = h;
}

/* ---------------- Renditen ---------------- */
function renderRenditen() {
  const y = S.dash?.yields || {};
  const reihen = ["uk2", "uk10", "uk30", "jp2", "jp10", "us2", "us10"].filter((k) => y[k]);
  $("sum-renditen").textContent = y.uk10?.value != null && y.jp10?.value != null ? `Gilt 10y ${zahl(y.uk10.value, 2)} % · JGB 10y ${zahl(y.jp10.value, 2)} %` : "";
  $("renditen").innerHTML = `<thead><tr><th>Anleihe</th><th class="r">Rendite</th><th class="r">zum Vortag</th><th class="r">Stand</th></tr></thead><tbody>` +
    reihen.map((k) => { const s = y[k]; return `<tr><td>${esc(s.name)}</td><td class="r">${s.value == null ? "n/v" : zahl(s.value, 3) + " %"}</td><td class="r">${vz(s.delta_bp, 1, " bp")}</td><td class="r">${s.date ? datumLang(s.date).slice(0, 6) : "–"}</td></tr>`; }).join("") + "</tbody>";
  const pts = (S.dash?.spread || []).map((p) => [new Date(p[0] + "T12:00:00Z").getTime() / 1000, p[1]]);
  const el = $("spread");
  if (pts.length < 2) { el.innerHTML = `<p class="leer">Noch keine Renditedaten.</p>`; return; }
  const W = el.clientWidth || 500, H = 160, pad = { l: 4, r: 52, t: 8, b: 20 };
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs); let y0 = Math.min(...ys), y1 = Math.max(...ys); const sp = (y1 - y0) || 0.1; y0 -= sp * 0.1; y1 += sp * 0.1;
  const X = (v) => pad.l + ((v - x0) / (x1 - x0)) * (W - pad.l - pad.r), Y = (v) => pad.t + (1 - (v - y0) / (y1 - y0)) * (H - pad.t - pad.b);
  let s = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="Zinsabstand Gilt minus JGB">`;
  for (let i = 0; i <= 2; i++) { const v = y0 + ((y1 - y0) * i) / 2; s += `<line x1="${pad.l}" x2="${W - pad.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--raster)"/><text x="${W - pad.r + 6}" y="${Y(v) + 4}">${zahl(v, 2)}</text>`; }
  s += `<text x="${pad.l}" y="${H - 5}">${new Date(x0 * 1000).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit" })}</text><text x="${W - pad.r}" y="${H - 5}" text-anchor="end">${new Date(x1 * 1000).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit" })}</text>`;
  s += `<path d="${pts.map((p, i) => `${i ? "L" : "M"}${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join("")}" fill="none" stroke="var(--kurs)" stroke-width="2"/></svg>`;
  el.innerHTML = s;
}


/* ---------------- Vortage: welche Setups gab es, wie sind sie ausgegangen ---------------- */
const ERG_CHIP = { tp: ["tp", "✅", "Ziel erreicht"], sl: ["sl", "❌", "Stop erreicht"], zeit: ["neutral", "⏹", "zum Tagesende geschlossen"],
  kein_entry: ["leise", "–", "nicht ausgelöst"], offen: ["laeuft", "…", "lief zum Stand noch"], wartet: ["leise", "…", "Ergebnis folgt"] };
const ENDE_GRUENDE = ["tp", "sl", "zeit"];
const setupName = (x) => x.art === "setup" ? "09:00-Setup" : x.art === "amd" ? `AMD ${x.name}` : x.name.split(" · ")[0];
function ergChip(x) {
  if (x.status !== "aktiv") return `<span class="vt-chip leise">${esc(setupName(x))}: kein Setup</span>`;
  const e = x.ergebnis || {}, c = ERG_CHIP[e.grund] || ERG_CHIP.wartet, r = e.richtung ?? x.orders?.[0]?.richtung;
  const p = ENDE_GRUENDE.includes(e.grund) && e.pips != null ? ` ${vz(e.pips, 0)}` : "";
  const symbol = ENDE_GRUENDE.includes(e.grund) ? c[1] : c[2];
  return `<span class="vt-chip ${c[0]}" title="${esc(c[2])}">${esc(setupName(x))} ${r > 0 ? "▲" : r < 0 ? "▼" : ""} ${esc(symbol)}${p}</span>`;
}
function tagBewegung(t) {
  if (t.report?.eval?.change_pips != null) return t.report.eval.change_pips;
  const k = t.kerzen; return k.length ? (k[k.length - 1][4] - k[0][1]) / PIP : null;
}
function setupZeile(x) {
  if (x.status !== "aktiv") return `<div class="vt-s"><div class="vt-s-k"><b>${esc(setupName(x))}</b><span class="vt-chip leise">kein Setup</span></div>${x.grund_kein ? `<div class="vt-s-t">${esc(x.grund_kein)}</div>` : ""}</div>`;
  const e = x.ergebnis || {}, r = e.richtung ?? x.orders[0].richtung;
  const o = x.orders.find((z) => z.richtung === r) || x.orders[0], c = ERG_CHIP[e.grund] || ERG_CHIP.wartet;
  const einstieg = e.t_entry ? `Einstieg ${esc(e.t_entry)}${e.entry != null ? ` zu ${zahl(e.entry)}` : ""}` : "";
  const ausgang = ENDE_GRUENDE.includes(e.grund) ? `${c[2]}${e.t_exit ? ` um ${esc(e.t_exit)}` : ""}${e.exit != null ? ` bei ${zahl(e.exit)}` : ""} · <b class="${e.pips > 0 ? "ok" : e.pips < 0 ? "nein" : ""}">${vz(e.pips, 0, " Pips")}</b>${e.endgueltig ? " nach Kosten" : ""}`
    : e.grund === "kein_entry" ? "Entry wurde nicht erreicht" : c[2];
  return `<div class="vt-s"><div class="vt-s-k"><b>${esc(setupName(x))} · <span class="${r > 0 ? "ok" : "nein"}">${r > 0 ? "LONG" : "SHORT"}</span></b><span class="vt-chip ${c[0]}">${c[1]} ${esc(c[2])}</span></div>
    <div class="vt-s-t num">${x.typ === "limit" ? "Limit" : "Entry"} ${zahl(o.entry)} · SL ${zahl(o.sl)}${o.risiko_pips ? ` (−${o.risiko_pips} P)` : ""} · TP ${zahl(o.tp)}${o.ziel_pips ? ` (+${o.ziel_pips} P)` : ""}${x.signal_zeit ? ` · Signal ${esc(x.signal_zeit)}` : ""}</div>
    <div class="vt-s-t">${[einstieg, ausgang].filter(Boolean).join(" → ")}</div></div>`;
}
function reportZeile(t) {
  const r = t.report; if (!r) return "";
  const e = r.eval;
  return `<details class="vt-report"><summary>Morgenreport: ${esc(r.bias || "–")} · Schluss-Spanne ${zahl(r.range[0])} – ${zahl(r.range[1])}${e ? ` · <span class="${e.in_range ? "ok" : "nein"}">Schluss ${zahl(e.close)} ${e.in_range ? "drin" : "außerhalb"}</span>` : ""}</summary><pre>${esc(r.message || "")}</pre></details>`;
}
function zeichneTag(dt) {
  const t = S.tage?.tage?.find((x) => x.date === dt.dataset.d), el = dt.querySelector(".vt-chart");
  if (!t || !el) return;
  if (!t.kerzen.length) { el.innerHTML = `<p class="leer">Für diesen Tag sind keine Kerzen gespeichert.</p>`; return; }
  const [x0, x1] = t.fx_window, W = el.clientWidth || 640, schritt = W < 520 ? 1800 : 900, zeit = (hm) => tagZeit(x0, hm);
  const aktive = t.setups.filter((x) => x.status === "aktiv"), schienen = [], kaesten = [], marken = [], ringe = [];
  for (const x of t.setups) {
    const lila = x.art !== "setup";
    if (x.spanne && x.spanne_von && x.start) kaesten.push({ t0: zeit(x.spanne_von), t1: zeit(x.start), y0: x.spanne[0], y1: x.spanne[1],
      fill: lila ? "rgba(180,140,255,0.08)" : "var(--asien)", stroke: lila ? "rgba(180,140,255,.6)" : "rgba(242,184,75,.55)", dash: lila ? "3 3" : "" });
    if (x.status !== "aktiv") continue;
    const e = x.ergebnis || {};
    for (const o of e.richtung ? x.orders.filter((z) => z.richtung === e.richtung) : x.orders) schienen.push(...setupSchienen(o, aktive.length > 1 ? KURZ_ART[x.art] : ""));
    marken.push(...tradeMarken(e, zeit));
    if (x.sweep?.[0]) ringe.push({ t: zeit(x.sweep[0]), y: x.sweep[1] });
  }
  kerzenChart(el, { x0, x1, kerzen: verdichte(t.kerzen, x0, schritt), schritt, schienen, kaesten, marken, ringe,
    band: t.report?.range?.[0] ? t.report.range : null, hoehe: W < 520 ? 260 : 320, aria: `GBP/JPY am ${datumLang(t.date)} mit Setups` });
}
function renderVortage() {
  const el = $("vortage"), T = S.tage;
  if (!T) { el.innerHTML = `<p class="leer">Wird geladen …</p>`; return; }
  if (!T.tage?.length) { el.innerHTML = `<p class="leer">Noch keine abgeschlossenen Tage gespeichert. Die Ansicht füllt sich jeden Abend um 23:05.</p>`; return; }
  const fam = new Map();
  for (const t of T.tage) for (const x of t.setups) {
    if (x.status !== "aktiv") continue;
    const n = setupName(x), f = fam.get(n) || { n, sig: 0, tp: 0, sl: 0, zeit: 0, kein: 0, pips: 0 }, g = x.ergebnis?.grund;
    f.sig++;
    if (ENDE_GRUENDE.includes(g)) { f[g]++; f.pips += x.ergebnis.pips || 0; } else if (g === "kein_entry") f.kein++;
    fam.set(n, f);
  }
  $("vt-stand").textContent = `${T.tage.length} Handelstage · Stand ${standText(T.erstellt)}`;
  const zeilen = [...fam.values()];
  let h = zeilen.length ? `<div class="tabbox"><table class="vt-bilanz"><thead><tr><th>Setup</th><th class="r">Signale</th><th class="r">✅ Ziel</th><th class="r">❌ Stop</th><th class="r schmal-weg">⏹ Ende</th><th class="r schmal-weg">nicht ausgelöst</th><th class="r">Summe</th></tr></thead><tbody>` +
    zeilen.map((f) => `<tr><td>${esc(f.n)}</td><td class="r">${f.sig}</td><td class="r ok">${f.tp}</td><td class="r nein">${f.sl}</td><td class="r schmal-weg">${f.zeit}</td><td class="r schmal-weg">${f.kein}</td><td class="r ${f.pips > 0 ? "ok" : f.pips < 0 ? "nein" : ""}"><b>${vz(f.pips, 0, " P")}</b></td></tr>`).join("") +
    `</tbody></table></div>` : `<p class="hinweis">In diesem Zeitraum gab es noch keine ausgelösten Setups.</p>`;
  h += `<div class="vt-liste-tage">` + T.tage.map((t) => {
    const bew = tagBewegung(t);
    const chips = t.setups.length ? t.setups.map(ergChip).join("") : `<span class="vt-chip leise">keine Signale</span>`;
    return `<details class="vt-tag" data-d="${t.date}"><summary><span class="vt-datum">${wochentag(t.date)} ${datumLang(t.date).slice(0, 6)}</span><span class="vt-chips">${chips}</span><span class="vt-bew num ${bew > 0 ? "auf" : bew < 0 ? "ab" : ""}">${vz(bew, 0, " P")}</span></summary>
      <div class="vt-inhalt"><div class="chart vt-chart"></div><div class="vt-setups">${t.setups.map(setupZeile).join("") || `<p class="hinweis">An diesem Tag hat keine Regel ein Signal geliefert.</p>`}</div>${reportZeile(t)}</div></details>`;
  }).join("") + `</div><p class="hinweis">Klick auf einen Tag zeigt den Kerzenchart mit Entry (Dreieck), Stop/Ziel-Linien und Ausstieg (Kreis: grün Ziel, rot Stop, grau Tagesende). Ergebnisse nach 23:05 sind mit Tiingo-Kerzen und 3 Pips Kosten abgerechnet. Keine Anlageberatung.</p>`;
  const offen = [...el.querySelectorAll("details.vt-tag[open]")].map((d) => d.dataset.d);
  el.innerHTML = h;
  el.querySelectorAll("details.vt-tag").forEach((dt) => {
    if (offen.includes(dt.dataset.d)) { dt.open = true; zeichneTag(dt); }
    dt.addEventListener("toggle", () => { if (dt.open) zeichneTag(dt); });
  });
}

/* ---------------- Archiv ---------------- */
function quoten(ev) {
  const pct = (f) => { const w = ev.map((e) => e[f]).filter((x) => x != null); return w.length ? Math.round((100 * w.reduce((a, b) => a + b, 0)) / w.length) : null; };
  const avg = (f) => { const w = ev.map((e) => e[f]).filter((x) => x != null); return w.length ? Math.round((10 * w.reduce((a, b) => a + b, 0)) / w.length) / 10 : null; };
  return { n: ev.length, range: pct("in_range"), richtung: pct("direction_hit"), abw: avg("deviation_pips") };
}
function renderArchiv() {
  const alle = S.archiv?.reports || [], von = $("von").value, bis = $("bis").value;
  const aus = alle.filter((r) => (!von || r.date >= von) && (!bis || r.date <= bis));
  const q = quoten(aus.filter((r) => r.eval).map((r) => r.eval));
  $("archiv-kpis").innerHTML = kpi(pz(q.range), "Schluss in der Spanne") + kpi(pz(q.richtung), "Trend richtig") + kpi(vz(q.abw, 1, " P").replace("+", ""), "Ø Abweichung") + kpi(q.n, "ausgewertete Tage");
  $("archiv").innerHTML = `<div class="archiv">` + (aus.length ? aus.map((r) => {
    const e = r.eval;
    const erg = e ? `<span class="${e.in_range ? "ok" : "nein"}">${e.in_range ? "in Spanne" : "außerhalb"}</span>` : `<span class="hinweis">offen</span>`;
    const nach = e ? `\n\nErgebnis: Schluss ${zahl(e.close)}, Hoch ${zahl(e.high)}, Tief ${zahl(e.low)}, Veränderung ${vz(e.change_pips, 1)} Pips` : "";
    return `<details><summary><span>${wochentag(r.date)} ${datumLang(r.date)}</span><span class="b">${esc(r.bias || "–")} · ${zahl(r.range[0])} – ${zahl(r.range[1])}</span><span>${erg}</span></summary><pre>${esc(r.message || "")}${esc(nach)}</pre></details>`;
  }).join("") : `<p class="leer">Keine Reports im gewählten Zeitraum.</p>`) + `</div>`;
}
function zeitraum(t) { $("bis").value = t ? berlinTag(new Date()) : ""; $("von").value = t ? berlinTag(new Date(Date.now() - t * 86400000)) : ""; renderArchiv(); }
$("von").addEventListener("change", renderArchiv); $("bis").addEventListener("change", renderArchiv);
$("z30").addEventListener("click", () => zeitraum(30)); $("z90").addEventListener("click", () => zeitraum(90)); $("zalle").addEventListener("click", () => zeitraum(0));
$("d-archiv").addEventListener("toggle", () => { if ($("d-archiv").open && !S.archiv) ladeArchiv(); });

/* ---------------- Laden ---------------- */
function allesZeichnen() { renderKopf(); renderUrteil(); renderTicket(); renderChart(); renderTreiber(); renderAmd(); renderBlick(); renderTermine(); renderLage(); renderAussagen(); renderMontag(); renderBilanz(); renderStudie(); renderRenditen(); }
async function ladeLive() { try { S.live = await lade("live.json"); } catch (e) { S.live = null; } if (S.dash) { renderKopf(); renderTicket(); renderChart(); renderAmd(); } }
async function ladeDash() {
  try { S.dash = await lade("dashboard.json"); } catch (e) { $("stand").textContent = "Noch keine Daten – der Server sammelt gerade."; return; }
  try { S.bt = await lade("backtest.json"); } catch (e) { S.bt = null; }
  allesZeichnen();
}
async function ladeTage() { try { S.tage = await lade("tage.json"); } catch (e) { S.tage = { tage: [] }; } renderVortage(); }
async function ladeArchiv() { try { S.archiv = await lade("archive.json"); } catch (e) { S.archiv = { reports: [] }; } renderArchiv(); }
(async () => {
  await ladeDash(); await ladeLive(); ladeTage();
  setInterval(ladeLive, 30000);
  setInterval(ladeTage, 15 * 60000);
  setInterval(ladeDash, 60000);
  setInterval(renderCountdown, 1000);
  let w = window.innerWidth;
  window.addEventListener("resize", () => { if (Math.abs(window.innerWidth - w) > 40) { w = window.innerWidth; renderChart(); renderRenditen(); document.querySelectorAll("details.vt-tag[open]").forEach(zeichneTag); } });
})();
