/* GBP/JPY-Dashboard: liest data/dashboard.json (jede Minute) und data/live.json (alle 15 Sekunden) */
"use strict";
const S = { d: null, live: null, fehler: 0 };
const $ = (id) => document.getElementById(id);
const PIP = 0.01, TZ = "Europe/Berlin";
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const zahl = (v, d = 3) => (v == null || isNaN(v) ? "–" : Number(v).toLocaleString("de-DE", { minimumFractionDigits: d, maximumFractionDigits: d }).replace("-", "−"));
const vz = (v, d = 0, suf = "") => (v == null || isNaN(v) ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "") + zahl(Math.abs(v), d) + suf);
const kl = (v) => (v > 0 ? "auf" : v < 0 ? "ab" : "still");
const uhr = (d) => d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit", timeZone: TZ });
const tagIso = (d) => d.toLocaleDateString("sv-SE", { timeZone: TZ });
const minus = (s) => esc(s).replace(/(^|[\s(])-(?=\d)/g, "$1−");
const datum = (iso) => { const [y, m, d] = iso.slice(0, 10).split("-"); return `${d}.${m}.${y.slice(2)}`; };
const TAGE = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];
const tagDiff = (d) => Math.round((Date.parse(tagIso(d) + "T00:00Z") - Date.parse(tagIso(new Date()) + "T00:00Z")) / 864e5);
const tagName = (d) => { const n = tagDiff(d); return n === 0 ? "heute" : n === 1 ? "morgen" : n === -1 ? "gestern" : `${TAGE[new Date(tagIso(d) + "T12:00Z").getUTCDay()]} ${tagIso(d).slice(8)}.${tagIso(d).slice(5, 7)}.`; };
const inTagen = (d) => { const n = tagDiff(d); return n <= 0 ? "heute" : n === 1 ? "morgen" : `in ${n} Tagen`; };
const preis = (p = "gbpjpy") => S.live?.pairs?.[p]?.price ?? null;
/* "HH:MM" Berliner Zeit im laufenden FX-Tag -> Sekunden */
const fxZeit = (hm) => { const s0 = S.d.fx_window[0], [h, m] = hm.split(":").map(Number), [a, b] = uhr(new Date(s0 * 1000)).split(":").map(Number);
  return s0 + ((h * 60 + m - a * 60 - b + 1440) % 1440) * 60; };
async function lade(n) { const r = await fetch(`data/${n}?t=${Date.now()}`, { cache: "no-store" }); if (!r.ok) throw new Error(r.status); return r.json(); }

function kopf() {
  const p = preis() ?? S.d?.treiber?.kurs, vor = S.d?.profi?.marken?.vortag_schluss, ch = p && vor ? (p / vor - 1) * 100 : null;
  $("k-preis").textContent = zahl(p);
  $("k-chg").className = kl(ch); $("k-chg").textContent = ch == null ? "" : vz(ch, 2, " %");
  const l = S.live, stoer = [];
  const ts = l?.pairs?.gbpjpy?.ts, alt = ts ? (Date.now() / 1000 - ts) / 60 : null, dAlt = S.d ? (Date.now() - new Date(S.d.generated)) / 6e4 : null;
  $("stand").textContent = !l ? "keine Live-Kurse" : l.market_closed ? "Markt geschlossen" : alt == null ? "keine Live-Kurse" : alt < 2 ? `live, ${uhr(new Date(ts * 1000))}` : `Kurs von ${uhr(new Date(ts * 1000))}`;
  if (l && !l.market_closed && (alt == null || alt > 5)) stoer.push(`Seit ${alt == null ? "dem Start" : `${Math.round(alt)} Minuten`} kommen keine Kurse an. Signale können fehlen. Kurs direkt in Plus500 prüfen.`);
  if (!l && S.fehler > 1) stoer.push("Live-Kurse lassen sich nicht laden. Signale können fehlen.");
  if (dAlt > 10) stoer.push(`Der Server hat diese Seite seit ${Math.round(dAlt)} Minuten nicht erneuert. Termine und Ampel können veraltet sein.`);
  if (S.d?.whatsapp && !S.d.whatsapp.ok) stoer.push(`WhatsApp kommt nicht an. CallMeBot meldet: „${esc(S.d.whatsapp.antwort || "keine Antwort")}“`);
  if (l?.tiingo_mb_month >= 800) stoer.push(`Kursdaten: ${zahl(l.tiingo_mb_month, 0)} MB in diesem Monat verbraucht. Im Gratis-Plan von Tiingo ist bei etwa 1.000 MB Schluss.`);
  $("stoerung").hidden = !stoer.length; $("stoerung").innerHTML = stoer.map((x) => `<p>${x}</p>`).join("");
}

/* Tagesband: Handelszeiten, rote Termine, Einstiegsfenster und "jetzt" auf einer Achse */
function band(pr) {
  const jetzt = Date.now() / 1000, heute = tagIso(new Date());
  const W = Math.min(696, $("ampel").clientWidth - 36) || 340, H = 104, l = 2, r = W - 2;
  const mit = pr.sitzungen[1] ? pr.sitzungen[1].von : jetzt, [hh, mm] = uhr(new Date(mit * 1000)).split(":").map(Number);
  const t0 = mit - (hh * 60 + mm) * 60, X = (t) => l + Math.max(0, Math.min(1, (t - t0) / 86400)) * (r - l);
  let s = `<svg class="band" viewBox="0 0 ${W} ${H}" role="img" aria-label="Tagesablauf mit Handelszeiten und roten Terminen">`;
  pr.sitzungen.forEach((z, i) => { const a = X(z.von), b = X(z.bis), y = 30 + i * 17;
    s += `<rect x="${a}" y="${y}" width="${Math.max(0, b - a)}" height="14" fill="rgba(238,244,244,.16)"/><text x="${a + 5}" y="${y + 11}">${esc(z.name)}</text>`; });
  for (const h of [0, 6, 12, 18]) s += `<text class="dim" x="${X(t0 + h * 3600) + (h ? 0 : 0)}" y="${H - 4}" text-anchor="${h ? "middle" : "start"}">${String(h).padStart(2, "0")}:00</text>`;
  s += `<text class="dim" x="${r}" y="${H - 4}" text-anchor="end">24:00</text>`;
  let vor = -99;
  for (const e of pr.termine.filter((e) => e.ts.slice(0, 10) === heute)) { const x = X(new Date(e.ts) / 1000);
    s += `<line x1="${x}" x2="${x}" y1="18" y2="86" stroke="${e.gross ? "#ffc15e" : "#ff7a6b"}" stroke-width="3"/>`;
    if (x - vor > 44) { s += `<text x="${Math.min(Math.max(x, 18), W - 18)}" y="13" text-anchor="middle" style="font-weight:600">${uhr(new Date(e.ts))}</text>`; vor = x; } }
  const x = X(jetzt); s += `<line x1="${x}" x2="${x}" y1="24" y2="86" stroke="#eef4f4" stroke-width="1.5"/><circle cx="${x}" cy="24" r="4" fill="#eef4f4"/>`;
  return s + "</svg>";
}
function ampel() {
  const pr = S.d.profi, a = pr.ampel, n = pr.termine.find((e) => new Date(e.ts) > new Date()), el = $("ampel");
  const zins = pr.banken.filter((b) => b.naechster).sort((x, y) => x.naechster.localeCompare(y.naechster))[0];
  const fern = !n?.zins && zins ? `Nächster Zinsentscheid: ${esc(zins.name)}, ${tagName(new Date(zins.naechster))}, ${inTagen(new Date(zins.naechster))}` : "";
  let rest = "";
  if (n) { const m = Math.round((new Date(n.ts) - Date.now()) / 6e4); rest = `Als Nächstes: ${esc(n.titel)} ${m < 60 ? `in ${m} Minuten` : m < 1440 ? `in ${Math.floor(m / 60)} Std ${m % 60} Min` : `${tagName(new Date(n.ts))}, ${uhr(new Date(n.ts))}`}`; }
  el.className = `ampel ${a.farbe}`;
  el.innerHTML = `<h1>${esc(a.titel)}</h1><ul>${a.gruende.map((g) => `<li>${esc(g)}</li>`).join("")}</ul>${[rest, fern].filter(Boolean).map((z) => `<p class="naechster">${z}</p>`).join("")}${band(pr)}`;
}

const BEWEGUNG = (f) => (!f ? "" : f >= 1.2 ? `An solchen Tagen bewegt sich GBP/JPY etwa ${zahl(f, 1)}-mal so stark wie sonst.` : "Bewegt GBP/JPY im Tagesvergleich nicht stärker als ein normaler Tag.");
function termine() {
  const t = S.d.profi.termine;
  $("termine").innerHTML = t.length ? t.map((e) => { const d = new Date(e.ts);
    const w = [e.prognose && `Prognose ${esc(e.prognose)}`, e.vorher && `vorher ${esc(e.vorher)}`].filter(Boolean).join(", ");
    return `<div class="zeile termin${e.zins ? " zins" : ""}${d < Date.now() ? " vorbei" : ""}"><div class="t-zeit"><b>${tagName(d)}</b>${e.ungefaehr ? "ca. " : ""}${uhr(d)}</div>
      <div><div class="t-name">${esc(e.titel)} (${esc(e.waehrung)})</div>${w ? `<div class="klein">${minus(w)}</div>` : ""}
      ${e.wirkung ? `<div class="klein">${esc(e.wirkung)}</div>` : ""}${e.faktor ? `<div class="klein">${BEWEGUNG(e.faktor)}</div>` : ""}</div></div>`; }).join("")
    : `<p class="leer">Keine roten Termine eingetragen. Die Termine der neuen Woche kommen am Sonntag.</p>`;
}

/* aufklappbare Zeile; offene Zeilen bleiben beim Neuzeichnen offen */
const falte = (id, kopfz, mehr) => `<details class="auf-zu" data-id="${id}"${OFFEN.has(id) ? " open" : ""}><summary>${kopfz}</summary><div class="mehr">${mehr}</div></details>`;
const OFFEN = new Set();
document.addEventListener("toggle", (e) => { const i = e.target.dataset?.id; if (i && e.target.isConnected) OFFEN[e.target.open ? "add" : "delete"](i); }, true);
function zinsen() {
  const b = S.d.profi.banken, uk = b.find((x) => x.id === "boe"), jp = b.find((x) => x.id === "boj");
  $("zins-satz").innerHTML = `Das Pfund bringt <b>${zahl(uk.zins - jp.zins, 2)} Prozentpunkte</b> mehr Zins als der Yen. Schrumpft der Abstand, fällt GBP/JPY meist.`;
  $("zinsen").innerHTML = b.map((x) => { const l = x.letzter, n = x.naechster && new Date(x.naechster), m = x.markt;
    const schritt = l.schritt > 0 ? `um ${zahl(l.schritt, 2)} erhöht` : l.schritt < 0 ? `um ${zahl(-l.schritt, 2)} gesenkt` : "gehalten";
    const zusatz = l.text.replace(/^(gehalten|erhöht|gesenkt)\s*/, "");
    return falte(`z-${x.id}`, `<span><span class="name">${esc(x.name)}</span>${n ? `<span class="datum">${tagName(n)}, ${x.ungefaehr ? "ca. " : ""}${uhr(n)}</span>` : ""}</span><span class="rechts gross">${esc(x.zins_text)} %</span>`,
      `<p>${x.bestaetigt ? `Zuletzt am ${datum(l.datum)} ${schritt}${zusatz ? `, ${esc(zusatz)}` : ""}.` : ""}${n ? ` Nächster Entscheid ${inTagen(n)}.` : ""}</p>
      ${m ? `<p>2-Jahres-Zins ${zahl(m.zins2j, 2)} %: Der Markt rechnet eher mit ${m.richtung > 0 ? "höheren" : m.richtung < 0 ? "niedrigeren" : "gleichbleibenden"} Zinsen${m.delta_bp ? ` (${vz(m.delta_bp / 100, 2)} in 5 Tagen)` : ""}.</p>` : ""}
      <p>Höher als erwartet: ${esc(x.hoch)}.<br>Niedriger als erwartet: ${esc(x.tief)}.</p>${x.faktor ? `<p>${BEWEGUNG(x.faktor)}</p>` : ""}`) +
      (x.bestaetigt ? "" : `<p class="klein ab">Entscheid vom ${datum(x.offen)} ist hier noch nicht bestätigt. Gezeigt wird der alte Satz.</p>`); }).join("");
}

const TREIBER = { intervention: "USD/JPY, Interventionsgefahr", spread2: "Zinsabstand UK zu Japan, 2 Jahre", us10: "US-Zinsen, 10 Jahre", vix: "Angst am Aktienmarkt (VIX)", nikkei: "Aktien Japan (Nikkei)", cftc: "Spekulanten im Yen (CFTC)" };
function treiber() {
  const pc = S.d.prev_close || {}, r = (p) => (preis(p) && pc[p]?.close ? Math.log(preis(p) / pc[p].close) * 100 : null), u = r("usdjpy"), g = r("gbpusd");
  let satz = "";
  if (u != null && g != null) { const teil = Math.abs(u) + Math.abs(g), anteil = teil ? Math.round((100 * Math.abs(u)) / teil) : 0;
    satz = teil < 0.1 ? "Heute bewegt sich noch wenig." : anteil >= 60 ? `Heute kommt die Bewegung vor allem vom Yen (${anteil} %).` : anteil <= 40 ? `Heute kommt die Bewegung vor allem vom Pfund (${100 - anteil} %).` : "Heute bewegen Pfund und Yen den Kurs etwa gleich stark.";
    satz += ` USD/JPY <span class="${kl(u)}">${vz(u, 2, " %")}</span>, GBP/USD <span class="${kl(g)}">${vz(g, 2, " %")}</span>.`; }
  $("wer").innerHTML = satz;
  const it = S.d.treiber?.items || [];
  $("treiber").innerHTML = Object.entries(TREIBER).map(([id, name]) => { const i = it.find((x) => x.id === id); if (!i) return "";
    const w = i.signal == null ? ["still", "keine Daten"] : i.wirkung === "stützt" ? ["auf", "stützt GBP/JPY"] : i.wirkung === "drückt" ? ["ab", "drückt GBP/JPY"] : ["still", "neutral"];
    const wert = i.wert_text === "n/v" ? "–" : i.wert_text.replace("USD/JPY ", "").replace("% des OI", "% netto").replace(" Pp", " Punkte");
    return falte(`t-${id}`, `<span class="name">${name}</span><span class="rechts">${minus(wert)}<small class="${w[0]}">${w[1]}</small></span>`,
      `<p>${minus(i.text)}${i.aenderung_text && id !== "intervention" ? ` ${minus(i.aenderung_text)}.` : ""}</p><p>${esc(i.warum)}</p>`); }).join("") || `<p class="leer">Noch keine Daten.</p>`;
}

function kurs() {
  const m = S.d.profi.marken, [x0, x1] = S.d.fx_window, roh = (S.live?.pairs?.gbpjpy?.ohlc || []).filter((b) => b[0] >= x0 && b[0] < x1);
  const hoch = roh.length ? Math.max(...roh.map((b) => b[2])) : null, tief = roh.length ? Math.min(...roh.map((b) => b[3])) : null;
  const weg = roh.length ? (hoch - tief) / PIP : null;
  $("weg").textContent = weg == null ? "" : m.atr_pips ? `Heute ${zahl(weg, 0)} Pips Spanne, üblich sind ${m.atr_pips}. ${weg >= m.atr_pips ? "Der übliche Tagesweg ist schon gelaufen." : `Bis zum üblichen Tagesweg fehlen ${zahl(m.atr_pips - weg, 0)}.`}` : `Heute ${zahl(weg, 0)} Pips Spanne.`;
  const el = $("chart");
  if (!roh.length) el.innerHTML = `<p class="leer">Noch keine Kurse für diesen Handelstag.</p>`;
  else {
    const W = el.clientWidth || 340, H = W < 520 ? 250 : 320, R = 58, sch = W < 520 ? 1800 : 900, g = new Map();
    for (const b of roh) { const k = x0 + Math.floor((b[0] - x0) / sch) * sch, a = g.get(k); if (!a) g.set(k, b.slice(1)); else { a[1] = Math.max(a[1], b[2]); a[2] = Math.min(a[2], b[3]); a[3] = b[4]; } }
    const s = aktiv(), lin = [];
    if (s) { lin.push(["Einstieg", s.entry, "#ffc15e"], ["Stop", s.sl, "#ff7a6b"]); if (s.ziel) lin.push(["Ziel", s.tp, "#63d2a4"]); }
    let lo = Math.min(tief, ...lin.map((x) => x[1])), hi = Math.max(hoch, ...lin.map((x) => x[1])); const sp0 = hi - lo || .3;
    for (const [n, v] of [["Hoch gestern", m.vortag?.[0]], ["Tief gestern", m.vortag?.[1]]]) if (v && v > lo - sp0 * .5 && v < hi + sp0 * .5) lin.push([n, v, "#8ca4ac", 1]);
    lo = Math.min(lo, ...lin.map((x) => x[1])); hi = Math.max(hi, ...lin.map((x) => x[1])); const pad = (hi - lo) * .07; lo -= pad; hi += pad;
    const X = (t) => ((t - x0) / (x1 - x0)) * (W - R), Y = (v) => 8 + (1 - (v - lo) / (hi - lo)) * (H - 32);
    let o = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="GBP/JPY heute, Hoch ${zahl(hoch)}, Tief ${zahl(tief)}">`;
    for (const t of ["03:00", "09:00", "15:00", "21:00"]) { const x = X(fxZeit(t)); o += `<line x1="${x}" x2="${x}" y1="8" y2="${H - 24}" stroke="#223d49"/><text x="${x}" y="${H - 7}" text-anchor="middle">${t}</text>`; }
    const belegt = [];
    for (const [n, v, f, d] of lin) { let ty = Y(v) - 5; while (belegt.some((b) => Math.abs(b - ty) < 13)) ty += 13; belegt.push(ty);
      o += `<line x1="0" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}" stroke="${f}" ${d ? 'stroke-dasharray="2 4"' : 'stroke-width="1.6"'}/><text x="2" y="${ty}" style="fill:${f}">${n} ${zahl(v)}</text>`; }
    const bw = Math.max(2, ((W - R) / ((x1 - x0) / sch)) * .62);
    for (const [t, b] of g) { const f = b[3] >= b[0] ? "#63d2a4" : "#ff7a6b", x = X(t + sch / 2), a = Y(Math.max(b[0], b[3]));
      o += `<line x1="${x}" x2="${x}" y1="${Y(b[1])}" y2="${Y(b[2])}" stroke="${f}"/><rect x="${x - bw / 2}" y="${a}" width="${bw}" height="${Math.max(1, Y(Math.min(b[0], b[3])) - a)}" fill="${f}"/>`; }
    const p = roh[roh.length - 1][4]; o += `<rect x="${W - R + 3}" y="${Y(p) - 10}" width="${R - 3}" height="20" fill="#eef4f4"/><text x="${W - R / 2 + 1}" y="${Y(p) + 4}" text-anchor="middle" style="fill:#10232d;font-weight:650">${zahl(p)}</text></svg>`;
    el.innerHTML = o;
  }
  const z = (n, v) => (v ? `<span>${n}</span><span>${zahl(v[0])}</span><span>${zahl(v[1])}</span>` : "");
  $("marken").innerHTML = `<span class="kopfz"></span><span class="kopfz">Hoch</span><span class="kopfz">Tief</span>` + z("Gestern", m.vortag) + z("Diese Woche", m.woche) + z("Letzte Woche", m.vorwoche);
}

/* offene Order oder laufender Trade fürs Chart */
function aktiv() {
  for (const s of S.d.profi.strategien.liste) { const h = s.heute; if (s.id !== "montag" && h?.phase === "signal" && ["wartet", "läuft"].includes(h.state)) return { ...h.daten, ziel: s.id === "lr_london_b" }; }
  return null;
}
const ENDE = { tp: "Ziel erreicht", sl: "Stop erreicht", zeit: "um 21:00 geschlossen" };
function lrLage(s) {
  const [a, b, c] = S.d.profi.strategien.lr_zeiten, h = s.heute, d = h?.daten, jetzt = uhr(new Date()), we = [0, 6].includes(new Date(S.d.fx_day + "T12:00Z").getUTCDay());
  const box = (k, t) => `<div class="lage ${k}">${t}</div>`;
  if (we) return box("", "Am Wochenende kein Handel.");
  if (h?.phase === "signal") {
    const L = d.richtung > 0, r = L ? "Long" : "Short", k = L ? "long" : "short", t = h.trade;
    if (h.state === "verfallen") return box("", "Heute kein Trade. Die Order wurde nicht ausgelöst oder ist ungültig geworden.");
    if (ENDE[h.state]) return box("", `<b>${r} beendet:</b> ${ENDE[h.state]}, <b class="${kl(t?.pips)}">${vz(t?.pips, 0, " Pips")}</b>`);
    const order = `<div class="order"><div><span>Einstieg</span><strong>${zahl(d.entry)}</strong></div><div><span>Stop</span><strong>${zahl(d.sl)}</strong></div><div><span>Ziel</span><strong>${s.id === "lr_london_b" ? zahl(d.tp) : "21:00"}</strong></div></div>`;
    if (h.state === "läuft") { const p = preis(), pl = p && t?.entry ? ((p - t.entry) * d.richtung) / PIP : null; return box(k, `<b>${r} läuft seit ${esc(t?.t_entry)}</b>, <b class="${kl(pl)}">${vz(pl, 0, " Pips")}</b>${order}`); }
    return box("wartet", `<b>${L ? "Kauf" : "Verkauf"}-Stop bereit</b>, gültig bis ${esc(d.gueltig_bis)}. Löschen, wenn der Kurs vorher ${zahl(d.storno)} erreicht.${order}`);
  }
  if (h?.phase === "kein") return box("", `Heute kein Trade: ${esc(d?.grund || "kein passendes Signal")}.`);
  if (h?.phase === "ausbruch") return box("wartet", `Ausbruch nach ${d.richtung > 0 ? "oben" : "unten"} um ${esc(d.ausbruch_zeit)}. Jetzt auf den Rücklauf bis <b>${zahl(d.richtung > 0 ? d.spanne[0] : d.spanne[1])}</b> warten.`);
  if (d?.spanne) return box("", `Range ${zahl(d.spanne[1])} bis ${zahl(d.spanne[0])}. Wartet auf einen 5-Minuten-Schluss außerhalb, bis ${c}.`);
  if (jetzt < a || jetzt >= "23:00") return box("", `Startet um ${a}. Dann bildet sich bis ${b} die Range.`);
  return box("", jetzt >= c ? "Heute kein Signal erkannt." : "Range bildet sich.");
}
function montagLage(s) {
  const h = s.heute;
  if (h?.state === "offen") { const p = preis() ?? h.kurs; const pl = (p - h.entry) / PIP - 3; return `<div class="lage long"><b>Läuft auf Papier</b> ab ${zahl(h.entry)}, <b class="${kl(pl)}">${vz(pl, 0, " Pips")}</b> nach Kosten</div>`; }
  if (h) return `<div class="lage">Heute beendet: <b class="${kl(h.pips)}">${vz(h.pips, 0, " Pips")}</b></div>`;
  return `<div class="lage">Nächster Start: Montag 09:00.</div>`;
}
function strategien() {
  const st = S.d.profi.strategien, w = (l, v, z = "") => `<div><span>${l}</span><strong class="${kl(v)}">${vz(v)}</strong>${z ? `<span>${z}</span>` : ""}</div>`;
  $("strategien").innerHTML = st.liste.map((s) => `<article class="strat"><h3>${esc(s.name)}</h3><p class="klein">${esc(s.ausstieg)}</p>${s.id === "montag" ? montagLage(s) : lrLage(s)}
    <div class="bilanz">${w("Test 2019 bis Mai 24", s.frueher, "Pips")}${w("Test Juni 24 bis Nov. 26", s.zuletzt, "Pips")}${s.live.n ? w("Live seit 21.12.26", s.live.summe, `Pips, ${s.live.n} ${s.live.n === 1 ? "Trade" : "Trades"}`) : `<div><span>Live seit 21.12.26</span><strong class="still">–</strong><span>noch kein Trade</span></div>`}</div>
    <p class="klein fein">${s.treffer} von 100 Trades im Plus.${s.schlupf ? ` Mit 1 Pip schlechterer Ausführung bleiben ${vz(s.schlupf[0])} und ${vz(s.schlupf[1])} Pips.` : ""}</p></article>`).join("") +
    (st.letzte.length ? `<h3>Letzte Trades</h3><div class="letzte">${st.letzte.map((t) => `<div class="zeile"><span class="klein">${t.date.slice(8)}.${t.date.slice(5, 7)}.</span><span>${esc(t.name)}<span class="klein"> ${t.richtung > 0 ? "long" : "short"}, ${ENDE[t.grund] || ""}</span></span><b class="${kl(t.pips)}">${vz(t.pips)}</b></div>`).join("")}</div>` : "");
}

const RICHTUNG = { "GBP+": ["auf", "eher steigend"], "GBP-": ["ab", "eher fallend"], "JPY+": ["ab", "eher fallend"], "JPY-": ["auf", "eher steigend"] };
function news() {
  const a = (S.d.aussagen || []).slice(0, 5);
  $("news").innerHTML = a.length ? a.map((n) => { const r = RICHTUNG[n.effect], d = new Date(n.ts), u = /^https?:\/\//.test(n.url || "") ? n.url : null, t = esc(n.statement || n.title);
    return `<li><b>${esc(n.speaker)}:</b> ${u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${t}</a>` : t}<div class="klein">${tagName(d)}, ${uhr(d)}${r ? `, für GBP/JPY <span class="${r[0]}">${r[1]}</span>` : ""}</div></li>`; }).join("")
    : `<li class="leer">In den letzten 48 Stunden keine wichtige Aussage von Notenbank oder Regierung.</li>`;
}

function sicher(f, id) { try { f(); } catch (e) { console.error(e); if ($(id)) $(id).innerHTML = `<p class="leer">Dieser Teil kann gerade nicht angezeigt werden.</p>`; } }
function alles() {
  kopf(); if (!S.d) return;
  if (!S.d.profi) { $("ampel").className = "ampel zu"; $("ampel").innerHTML = "<h1>Daten fehlen</h1><p>Der Server erneuert die Seite jede Minute. Bleibt das so, bitte Bescheid geben.</p>"; return; }
  [[ampel, "ampel"], [termine, "termine"], [zinsen, "zinsen"], [treiber, "treiber"], [kurs, "chart"], [strategien, "strategien"], [news, "news"]].forEach(([f, i]) => sicher(f, i));
  $("fuss").textContent = `Stand ${uhr(new Date(S.d.generated))}. Testwerte sind Pips nach 3 Pips Kosten pro Trade. Die Ampel ist eine Vorsichtsregel und kein Kaufsignal. Keine Anlageberatung.`;
}
async function dash() { try { S.d = await lade("dashboard.json"); } catch (e) { if (!S.d) $("stand").textContent = "Daten nicht erreichbar, neuer Versuch läuft"; } alles(); }
async function live() { try { S.live = await lade("live.json"); S.fehler = 0; } catch (e) { S.fehler++; if (S.fehler > 3) S.live = null; } kopf(); if (S.d?.profi) { sicher(treiber, "treiber"); sicher(kurs, "chart"); sicher(strategien, "strategien"); } }
(async () => { await live(); await dash(); setInterval(live, 15000); setInterval(dash, 60000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { live(); dash(); } });
  let b = innerWidth; addEventListener("resize", () => { if (innerWidth !== b) { b = innerWidth; alles(); } }); })();
