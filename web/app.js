/* GBP/JPY-Dashboard: liest data/dashboard.json (jede Minute) und data/live.json (alle 15 Sekunden) */
"use strict";
const S = { d: null, live: null, fehler: 0 };
const $ = (id) => document.getElementById(id);
const PIP = 0.01, TZ = "Europe/Berlin";
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const zahl = (v, d = 3) => (v == null || isNaN(v) ? "–" : Number(v).toLocaleString("de-DE", { minimumFractionDigits: d, maximumFractionDigits: d }).replace("-", "−"));
const vz = (v, d = 0, suf = "") => (v == null || isNaN(v) ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "") + zahl(Math.abs(v), d) + suf);
const kl = (v) => (v > 0 ? "ok" : v < 0 ? "bad" : "dim");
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

/* ---------- Bausteine ---------- */
/* Zeile mit Titel, Unterzeile, rechtem Wert. Mit `blatt` wird sie zum Knopf, der Details öffnet. */
const zeile = ({ t, u = "", uk = "", r = "", ru = "", ruk = "", blatt = "", k = "" }) => { const e = blatt ? "button" : "div";
  return `<${e} class="zeile ${k}"${blatt ? ` type="button" data-blatt="${blatt}"` : ""}><span class="l"><b>${t}</b>${u ? `<small class="${uk}">${u}</small>` : ""}</span>${r || ru ? `<span class="r">${r ? `<b>${r}</b>` : ""}${ru ? `<small class="${ruk}">${ru}</small>` : ""}</span>` : ""}</${e}>`; };
const gruppe = (titel, inhalt) => `<div>${titel ? `<h2>${titel}</h2>` : ""}<div class="karte">${inhalt}</div></div>`;
const BEWEGUNG = (f) => (!f ? "" : f >= 1.2 ? `An solchen Tagen bewegt sich GBP/JPY etwa ${zahl(f, 1)}-mal so stark wie sonst.` : "Bewegt GBP/JPY meist nicht stärker als ein normaler Tag.");
const dauer = (d) => { const m = Math.round((d - Date.now()) / 6e4); return m < 0 ? "vorbei" : m < 60 ? `in ${m} Min` : m < 720 ? `in ${Math.floor(m / 60)} Std ${m % 60 ? `${m % 60} Min` : ""}` : inTagen(d); };

function kopf() {
  const p = preis() ?? S.d?.treiber?.kurs, vor = S.d?.profi?.marken?.vortag_schluss, ch = p && vor ? (p / vor - 1) * 100 : null;
  $("k-preis").textContent = zahl(p); $("k-chg").className = kl(ch); $("k-chg").textContent = ch == null ? "" : vz(ch, 2, " %");
  const l = S.live, x = [], ts = l?.pairs?.gbpjpy?.ts, alt = ts ? (Date.now() / 1000 - ts) / 60 : null, dAlt = S.d ? (Date.now() - new Date(S.d.generated)) / 6e4 : null;
  $("stand").textContent = !l ? "keine Kurse" : l.market_closed ? "geschlossen" : alt != null && alt < 2 ? "GBP/JPY live" : ts ? `Kurs von ${uhr(new Date(ts * 1000))}` : "keine Kurse";
  if (l && !l.market_closed && (alt == null || alt > 5)) x.push(`${alt == null ? "Es kommen keine Kurse an" : `Seit ${Math.round(alt)} Minuten keine Kurse`}. Signale können fehlen, bitte Plus500 prüfen.`);
  if (!l && S.fehler > 1) x.push("Live-Kurse laden nicht. Signale können fehlen.");
  if (dAlt > 10) x.push(`Diese Seite ist seit ${Math.round(dAlt)} Minuten nicht erneuert worden. Termine können veraltet sein.`);
  if (S.d?.whatsapp && !S.d.whatsapp.ok) x.push(`WhatsApp kommt nicht an. CallMeBot meldet: „${esc(S.d.whatsapp.antwort || "keine Antwort")}“`);
  if (l?.tiingo_mb_month >= 800) x.push(`${zahl(l.tiingo_mb_month, 0)} MB Kursdaten verbraucht. Bei etwa 1.000 MB im Monat ist im Gratis-Plan Schluss.`);
  $("stoerung").hidden = !x.length; $("stoerung").innerHTML = x.map((t) => `<p>${t}</p>`).join("");
}

/* ---------- Strategien ---------- */
const ENDE = { tp: "Ziel erreicht", sl: "Stop erreicht", zeit: "um 21:00 geschlossen" };
const KURZ = { lr_london_c: "London bis 21:00", lr_london_b: "London Ziel 90", amd_london: "Asien → London", montag: "Montag long" };
/* -> { wort (groß auf der Kachel), text (klein), k (Farbe), order, grund } */
function lage(s) {
  const h = s.heute, d = h?.daten, jetzt = uhr(new Date()), amd = s.id === "amd_london", fertig = (g, pips) => ({ wort: vz(pips, 0, " P"), text: g, k: kl(pips) });
  if (s.id === "montag") {
    if (h?.state === "offen") { const pl = ((preis() ?? h.kurs) - h.entry) / PIP - 3; return { wort: vz(pl, 0, " P"), text: "Läuft auf Papier", k: kl(pl) }; }
    return h ? fertig("Heute beendet", h.pips) : { wort: "Pause", text: "Startet Mo 09:00" };
  }
  if ([0, 6].includes(new Date(S.d.fx_day + "T12:00Z").getUTCDay())) return { wort: "Pause", text: "Wochenende" };
  const [a, , c] = amd ? ["09:00", "", "12:30"] : S.d.profi.strategien.lr_zeiten;
  if (h?.phase === "signal") {
    const L = d.richtung > 0, t = h.trade, name = L ? "Long" : "Short";
    if (h.state === "verfallen") return { wort: "Kein Trade", text: "Order ungültig" };
    if (ENDE[h.state]) return fertig(`${name}, ${ENDE[h.state]}`, t?.pips);
    const o = { L, entry: t?.entry ?? d.entry, sl: d.sl, ziel: s.id === "lr_london_c" ? "21:00" : zahl(d.tp), bis: d.gueltig_bis, storno: d.storno };
    if (h.state === "läuft") { const p = preis(), pl = p && t?.entry ? ((p - t.entry) * d.richtung) / PIP : null; return { wort: vz(pl, 0, " P"), text: `${name} läuft`, k: kl(pl), order: { ...o, laeuft: true, pl } }; }
    return amd ? { wort: name, text: "Signal, Einstieg zum Kurs", k: "warn", order: { ...o, markt: true } } : { wort: name, text: `Order bereit bis ${esc(d.gueltig_bis)}`, k: "warn", order: o };
  }
  if (h?.phase === "kein") return { wort: "Kein Trade", text: esc(d?.grund || "Heute kein Signal"), grund: d?.grund };
  if (h?.phase === "manipulation") return { wort: "Achtung", text: `Ausbruch nach ${d.sweep_seite > 0 ? "oben" : "unten"}`, k: "warn", grund: `Der Kurs ist ${d.sweep_seite > 0 ? "über das Hoch" : "unter das Tief"} der Asien-Spanne gelaufen. Schließt eine 15-Minuten-Kerze wieder darin, kommt das Signal ${d.sweep_seite > 0 ? "Short" : "Long"}` };
  if (h?.phase === "ausbruch") return { wort: "Achtung", text: "Wartet auf Rücklauf", k: "warn", grund: `Ausbruch nach ${d.richtung > 0 ? "oben" : "unten"} um ${d.ausbruch_zeit}. Einstieg erst, wenn der Kurs ${zahl(d.richtung > 0 ? d.spanne[0] : d.spanne[1])} wieder berührt` };
  if (d?.spanne && jetzt >= a && jetzt < c) return { wort: "Warten", text: `Noch kein Signal, bis ${c}`, grund: `${amd ? "Asien-Spanne" : "Range"} ${zahl(d.spanne[1])} bis ${zahl(d.spanne[0])}. ${amd ? "Es zählt ein Fehlausbruch, der wieder in der Spanne schließt" : "Es zählt ein 5-Minuten-Schluss außerhalb"}` };
  return jetzt < a || jetzt >= "23:00" ? { wort: "Pause", text: `Startet um ${a}` } : jetzt >= c ? { wort: "Kein Trade", text: "Heute kein Signal" } : { wort: "Warten", text: "Range bildet sich" };
}
/* Offene Orders und Trades in einer Tabelle: ein Blick, alle Werte für Plus500 */
const orderTabelle = (l) => `<div class="tafel"><div class="tk"><span></span><span>Einstieg</span><span>Stop</span><span>Ziel</span></div>${l.map(([s, o]) => `<div><span><b>${KURZ[s.id]}</b><small class="${o.laeuft ? kl(o.pl) : "warn"}">${o.L ? "Long" : "Short"}, ${o.laeuft ? vz(o.pl, 0, " Pips") : o.markt ? "zum Kurs" : `Stop-Order bis ${esc(o.bis)}`}</small></span><b>${zahl(o.entry)}</b><b>${zahl(o.sl)}</b><b>${o.ziel}</b></div>`).join("")}</div>`;
const kachel = (s) => { const l = lage(s); return `<button type="button" class="kachel ${l.k || ""}${l.order ? " aktiv" : ""}" data-blatt="s:${s.id}"><span class="kn">${KURZ[s.id]}</span><span class="kw">${l.wort}</span><span class="kt">${l.text}</span>${s.verliert ? `<span class="kv">Im Test im Minus</span>` : ""}</button>`; };

/* ---------- Ansichten ---------- */
const naechsteZinsen = () => S.d.profi.banken.filter((b) => b.naechster).map((b) => ({ ts: b.naechster, titel: b.name, zins: true, blatt: `b:${b.id}`, ungefaehr: b.ungefaehr })).sort((a, b) => a.ts.localeCompare(b.ts));
const BANKID = { "BoE-Zinsentscheid": "boe", "BoJ-Zinsentscheid": "boj", "Fed-Zinsentscheid": "fed" };
const terminZeile = (e, i) => { const d = new Date(e.ts), z = e.zins; return zeile({ t: esc((z && !e.blatt && S.d.profi.banken.find((b) => b.id === BANKID[e.typ])?.name) || e.titel), u: `${z ? "Zinsen, " : ""}${tagName(d)}, ${e.ungefaehr ? "ca. " : ""}${uhr(d)}`, ru: dauer(d), ruk: z && d > Date.now() && tagDiff(d) <= 1 ? "warn" : "", blatt: e.blatt || `t:${i}`, k: d < Date.now() ? "vorbei" : "" }); };
function heute() {
  const pr = S.d.profi, a = pr.ampel, f = { rot: "bad", gelb: "warn", gruen: "ok", zu: "dim" }[a.farbe], jetzt = Date.now(), st = pr.strategien;
  const kurz = a.gruende[0].split(/(?<=[a-zäöüß0-9)])\.\s/)[0].replace(/\.$/, "") + ".", offen = st.liste.map((s) => [s, lage(s).order]).filter(([, o]) => o);
  const kommend = pr.termine.map((e, i) => [e, i]).filter(([e]) => new Date(e.ts) > jetzt).slice(0, 2), zins = naechsteZinsen().filter((z) => !kommend.some(([e]) => e.zins && e.ts.slice(0, 10) === z.ts.slice(0, 10)))[0], lz = st.letzte[0];
  $("a-heute").innerHTML = `<button type="button" class="status ${f}" data-blatt="ampel"><b>${esc(a.titel)}</b><span>${esc(kurz)}</span></button>` +
    (offen.length ? `<div class="karte">${orderTabelle(offen)}</div>` : "") + `<div class="kacheln">${st.liste.map(kachel).join("")}</div>` +
    `<div class="karte">${kommend.map(([e, i]) => terminZeile(e, i)).join("")}${zins && kommend.length < 2 ? terminZeile(zins) : ""}${zeile({ t: "Letzte Trades", u: lz ? `${lz.date.slice(8)}.${lz.date.slice(5, 7)}. ${KURZ[lz.id] || ""}` : "Noch keiner", r: lz ? `<span class="${kl(lz.pips)}">${vz(lz.pips)}</span>` : "", blatt: lz ? "letzte" : "" })}</div>`;
}
function termine() {
  const pr = S.d.profi, b = pr.banken, ab = b.find((x) => x.id === "boe").zins - b.find((x) => x.id === "boj").zins;
  $("a-termine").innerHTML = gruppe("Diese Woche", pr.termine.map(terminZeile).join("") || `<p class="leer">Keine roten Termine eingetragen. Neue kommen am Sonntag.</p>`) +
    gruppe("Leitzinsen", b.map((x) => { const n = x.naechster && new Date(x.naechster); return zeile({ t: esc(x.name), u: x.bestaetigt ? (n ? `Entscheid ${tagName(n)}` : "") : "Neuer Zins noch nicht bestätigt", uk: x.bestaetigt ? "" : "bad", r: `${esc(x.zins_text)} %`, blatt: `b:${x.id}` }); }).join("") + zeile({ t: "Vorsprung zum Yen", r: `${zahl(ab, 2)} Punkte`, blatt: "abstand" }));
}
const TREIBER = { intervention: "USD/JPY", spread2: "Zinsabstand", us10: "US-Zinsen", vix: "Angstindex VIX", nikkei: "Aktien Japan", cftc: "Spekulanten im Yen" };
const RICHTUNG = { "GBP+": ["ok", "eher steigend"], "GBP-": ["bad", "eher fallend"], "JPY+": ["bad", "eher fallend"], "JPY-": ["ok", "eher steigend"] };
const treiber = (id) => { const i = (S.d.treiber?.items || []).find((x) => x.id === id); if (!i) return null;
  return { i, wert: minus(i.wert_text === "n/v" ? "–" : i.wert_text.replace("USD/JPY ", "").replace("% des OI", "% netto").replace(" Pp", " Punkte")), w: i.signal == null ? ["dim", "keine Daten"] : i.wirkung === "stützt" ? ["ok", "stützt"] : i.wirkung === "drückt" ? ["bad", "drückt"] : ["dim", "neutral"] }; };
function markt() {
  const m = S.d.profi.marken, z = (t, v) => (v ? zeile({ t, r: `${zahl(v[1])} bis ${zahl(v[0])}` }) : ""), a = (S.d.aussagen || []).slice(0, 4);
  $("a-markt").innerHTML = `<div class="karte"><div class="chart" id="chart"></div><div class="weg" id="weg"></div></div>` +
    gruppe("Was GBP/JPY bewegt", Object.entries(TREIBER).map(([id, n]) => { const t = treiber(id); return t ? zeile({ t: n, r: t.wert, ru: t.w[1], ruk: t.w[0], blatt: `d:${id}` }) : ""; }).join("") || `<p class="leer">Noch keine Daten.</p>`) +
    gruppe("Tief und Hoch", z("Gestern", m.vortag) + z("Diese Woche", m.woche) + z("Letzte Woche", m.vorwoche) || `<p class="leer">Noch keine Daten.</p>`) +
    gruppe("Wer hat was gesagt", a.map((n, i) => zeile({ t: esc(n.speaker), u: esc(n.statement || n.title), blatt: `n:${i}` })).join("") || `<p class="leer">Keine wichtige Aussage in den letzten 48 Stunden.</p>`);
  chart();
}

/* ---------- Chart: Linie des Tages, mit dem Finger ablesbar ---------- */
function chart() {
  const el = $("chart"); if (!el || !el.clientWidth) return;
  const m = S.d.profi.marken, [x0, x1] = S.d.fx_window, roh = (S.live?.pairs?.gbpjpy?.ohlc || []).filter((b) => b[0] >= x0 && b[0] < x1);
  if (roh.length < 2) { el.innerHTML = `<p class="leer">Noch keine Kurse für diesen Handelstag.</p>`; $("weg").innerHTML = ""; return; }
  const W = el.clientWidth, H = 210, hoch = Math.max(...roh.map((b) => b[2])), tief = Math.min(...roh.map((b) => b[3])), vor = m.vortag_schluss;
  let lo = tief, hi = hoch; const sp0 = hi - lo || .3; if (vor && vor > lo - sp0 && vor < hi + sp0) { lo = Math.min(lo, vor); hi = Math.max(hi, vor); }
  const o = S.d.profi.strategien.liste.map((s) => lage(s).order).find(Boolean), lin = o ? [["Einstieg", o.entry, "var(--warn)"], ["Stop", o.sl, "var(--bad)"]] : [];
  for (const [, v] of lin) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
  const pad = (hi - lo) * .08; lo -= pad; hi += pad;
  const X = (t) => ((t - x0) / (x1 - x0)) * W, Y = (v) => 24 + (1 - (v - lo) / (hi - lo)) * (H - 50), P = roh.map((b) => [X(b[0] + 300 > x1 ? x1 : b[0] + 300), Y(b[4]), b]);
  const pfad = P.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(""), f = vor && roh.at(-1)[4] < vor ? "var(--bad)" : "var(--ok)", l = P.at(-1);
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="GBP/JPY heute, Tief ${zahl(tief)}, Hoch ${zahl(hoch)}"><path d="${pfad}L${l[0]},${H - 24}L${P[0][0]},${H - 24}Z" fill="${f}" opacity=".1"/>`;
  if (vor && vor > lo && vor < hi) s += `<line x1="0" x2="${W}" y1="${Y(vor)}" y2="${Y(vor)}" stroke="var(--dim)" stroke-dasharray="2 5" opacity=".6"/>`;
  for (const [n, v, c] of lin) s += `<line x1="0" x2="${W}" y1="${Y(v)}" y2="${Y(v)}" stroke="${c}" stroke-width="1.5"/><text x="16" y="${Y(v) + (n === "Stop" ? 15 : -5)}" style="fill:${c}">${n}</text>`;
  s += `<path d="${pfad}" fill="none" stroke="${f}" stroke-width="2.2" stroke-linejoin="round"/><circle cx="${l[0]}" cy="${l[1]}" r="4.5" fill="${f}"/>`;
  for (const t of ["03:00", "09:00", "15:00", "21:00"]) s += `<text x="${X(fxZeit(t))}" y="${H - 6}" text-anchor="middle">${t}</text>`;
  s += `<g id="faden" visibility="hidden"><line y1="20" y2="${H - 24}" stroke="var(--ink)"/><circle r="5" fill="var(--ink)"/></g><text id="faden-t" x="16" y="13"></text></svg>`;
  el.innerHTML = s;
  const g = el.querySelector("#faden"), tx = el.querySelector("#faden-t"), std = "Gestrichelt: Schluss gestern"; tx.textContent = vor && vor > lo && vor < hi ? std : "";
  const zeig = (e) => { const x = ((e.clientX - el.getBoundingClientRect().left) / el.clientWidth) * W; let p = P[0]; for (const q of P) if (Math.abs(q[0] - x) < Math.abs(p[0] - x)) p = q;
    g.setAttribute("visibility", "visible"); g.firstChild.setAttribute("x1", p[0]); g.firstChild.setAttribute("x2", p[0]); g.lastChild.setAttribute("cx", p[0]); g.lastChild.setAttribute("cy", p[1]);
    tx.textContent = `${uhr(new Date((p[2][0] + 300) * 1000))} Uhr: ${zahl(p[2][4])}`; S.zieht = true; };
  const weg = () => { g.setAttribute("visibility", "hidden"); tx.textContent = vor && vor > lo && vor < hi ? std : ""; S.zieht = false; };
  el.onpointerdown = el.onpointermove = (e) => { if (e.pointerType === "mouse" || e.type === "pointerdown" || e.buttons) zeig(e); }; el.onpointerup = el.onpointerleave = el.onpointercancel = weg;
  const w = (hoch - tief) / PIP; $("weg").innerHTML = `<p><b>Tagesspanne</b><span class="dim">${zahl(w, 0)} Pips${m.atr_pips ? `, üblich ${m.atr_pips}` : ""}</span></p>${m.atr_pips ? `<div><i style="width:${Math.min(100, (100 * w) / m.atr_pips)}%"></i></div>` : ""}`;
}

/* ---------- Blätter mit den Details ---------- */
const absatz = (...x) => `<div class="karte">${x.filter(Boolean).map((t) => `<p>${t}</p>`).join("")}</div>`;
function inhalt(key) {
  const pr = S.d.profi, [art, id] = key.split(":");
  if (art === "ampel") return [pr.ampel.titel, absatz(...pr.ampel.gruende.map(esc)) + `<p class="fuss">Die Ampel ist eine Vorsichtsregel, kein Kaufsignal. Rot gilt ab 3 Stunden vor einem Zinsentscheid und ab 1 Stunde vor anderen roten Terminen.</p>`];
  if (art === "s") { const s = pr.strategien.liste.find((x) => x.id === id), l = lage(s);
    return [esc(s.name), (l.order ? `<div class="karte">${orderTabelle([[s, l.order]])}</div>${l.order.laeuft || l.order.markt ? "" : absatz(`Löschen, wenn der Kurs vorher ${zahl(l.order.storno)} erreicht.`)}` : absatz(`<b class="${l.k || ""}">${l.wort}.</b> ${l.grund ? esc(l.grund) : l.text}.`)) + (s.verliert ? absatz(`<span class="bad">Diese Strategie hat im Test in jedem Jahr seit 2019 verloren.</span> Beobachten ja, mit echtem Geld nein.`) : "") + absatz(esc(s.ausstieg) + ".") +
      `<div class="karte">${zeile({ t: "Test 2019 bis Mai 2024", r: `<span class="${kl(s.frueher)}">${vz(s.frueher)}</span>` })}${zeile({ t: "Test Juni 2024 bis Nov. 2026", r: `<span class="${kl(s.zuletzt)}">${vz(s.zuletzt)}</span>` })}${zeile({ t: s.live.seit ? `Live seit ${datum(s.live.seit)}` : "Live", r: s.live.n ? `<span class="${kl(s.live.summe)}">${vz(s.live.summe)}</span>` : "–", ru: s.live.n ? `${s.live.n} ${s.live.n === 1 ? "Trade" : "Trades"}` : "" })}${zeile({ t: "Trades im Plus", r: `${s.treffer} von 100` })}</div>
      <p class="fuss">Summe in Pips nach 3 Pips Kosten pro Trade.${s.schlupf ? ` Mit 1 Pip schlechterer Ausführung bleiben ${vz(s.schlupf[0])} und ${vz(s.schlupf[1])}.` : ""} Keine Anlageberatung.</p>`]; }
  if (art === "b") { const x = pr.banken.find((b) => b.id === id), l = x.letzter, n = x.naechster && new Date(x.naechster), m = x.markt, zu = l.text.replace(/^(gehalten|erhöht|gesenkt)\s*/, "");
    return [esc(x.name), `<div class="karte">${zeile({ t: "Leitzins", r: `${esc(x.zins_text)} %` })}${n ? zeile({ t: "Nächster Entscheid", u: `${x.ungefaehr ? "ca. " : ""}${uhr(n)} Uhr`, r: tagName(n), ru: inTagen(n) }) : ""}${m ? zeile({ t: "Zins für 2 Jahre", u: `Markt erwartet eher ${m.richtung > 0 ? "höhere" : m.richtung < 0 ? "niedrigere" : "gleiche"} Zinsen`, r: `${zahl(m.zins2j, 2)} %` }) : ""}</div>` +
      absatz(x.bestaetigt ? `Zuletzt am ${datum(l.datum)} ${l.schritt > 0 ? `um ${zahl(l.schritt, 2)} erhöht` : l.schritt < 0 ? `um ${zahl(-l.schritt, 2)} gesenkt` : "gehalten"}${zu ? `, ${esc(zu)}` : ""}.` : `<span class="bad">Der Entscheid vom ${datum(x.offen)} ist hier noch nicht bestätigt. Gezeigt wird der alte Zins.</span>`, `Höher als erwartet: ${esc(x.hoch)}.`, `Niedriger als erwartet: ${esc(x.tief)}.`, BEWEGUNG(x.faktor))]; }
  if (art === "t") { const e = pr.termine[+id]; if (!e) return null; if (e.zins && BANKID[e.typ] && !e.prognose) return inhalt(`b:${BANKID[e.typ]}`); const d = new Date(e.ts);
    return [esc(e.titel), `<div class="karte">${zeile({ t: "Zeit", r: `${tagName(d)}, ${uhr(d)}`, ru: dauer(d) })}${e.prognose ? zeile({ t: "Prognose", r: minus(e.prognose) }) : ""}${e.vorher ? zeile({ t: "Vorher", r: minus(e.vorher) }) : ""}${zeile({ t: "Währung", r: esc(e.waehrung) })}</div>` + (e.wirkung || e.faktor ? absatz(e.wirkung && esc(e.wirkung), BEWEGUNG(e.faktor)) : "")]; }
  if (art === "d") { const t = treiber(id); if (!t) return null; return [TREIBER[id], `<div class="karte">${zeile({ t: "Jetzt", r: t.wert, ru: t.w[1] + (t.i.signal == null ? "" : t.w[0] === "dim" ? "" : " GBP/JPY"), ruk: t.w[0] })}</div>` + absatz(minus(t.i.text), id !== "intervention" && t.i.aenderung_text ? minus(t.i.aenderung_text) : "") + absatz(minus(t.i.warum))]; }
  if (art === "n") { const n = (S.d.aussagen || [])[+id]; if (!n) return null; const d = new Date(n.ts), r = RICHTUNG[n.effect], u = /^https?:\/\//.test(n.url || "") ? n.url : null;
    return [esc(n.speaker), absatz(esc(n.statement || n.title), `${tagName(d)}, ${uhr(d)}${r ? `. Für GBP/JPY <span class="${r[0]}">${r[1]}</span>` : ""}.`, u && `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">Meldung lesen</a>`)]; }
  if (art === "letzte") return ["Letzte Trades", `<div class="karte">${pr.strategien.letzte.map((t) => zeile({ t: KURZ[t.id] || esc(t.name), u: `${t.date.slice(8)}.${t.date.slice(5, 7)}., ${t.richtung > 0 ? "Long" : "Short"}, ${ENDE[t.grund] || ""}`, r: `<span class="${kl(t.pips)}">${vz(t.pips)}</span>` })).join("")}</div><p class="fuss">Ergebnis in Pips.</p>`];
  if (art === "abstand") return ["Vorsprung Pfund zu Yen", absatz("Das Pfund bringt mehr Zins als der Yen. Dieser Vorsprung hat GBP/JPY jahrelang gestützt.", "Schrumpft er, fällt GBP/JPY meist. Das passiert, wenn Japan die Zinsen erhöht oder Großbritannien sie senkt.")];
  return null;
}
const B = $("blatt"), G = $("grund"); let vorher = null;
function auf(key) { const x = inhalt(key); if (!x) return; S.blatt = key; vorher = document.activeElement; $("b-titel").innerHTML = x[0]; $("innen").innerHTML = x[1]; $("innen").scrollTop = 0; B.style.transform = G.style.opacity = ""; document.body.classList.add("offen", "zu"); $("fertig").focus({ preventScroll: true }); }
function zu() { S.blatt = null; B.style.transition = B.style.transform = G.style.opacity = G.style.transition = ""; document.body.classList.remove("offen", "zu"); if (vorher?.isConnected) vorher.focus({ preventScroll: true }); }
/* Blatt klebt 1:1 am Finger, lässt sich mitten in der Bewegung greifen */
{ let y0 = 0, s0 = 0, y = 0, v = 0, t = 0, an = false; const gr = $("griff");
  gr.addEventListener("pointerdown", (e) => { if (e.target.closest("button")) return; an = true; s0 = new DOMMatrix(getComputedStyle(B).transform).m42; y0 = e.clientY; y = s0; v = 0; t = e.timeStamp; B.style.transition = G.style.transition = "none"; B.style.transform = `translateY(${s0}px)`; gr.setPointerCapture(e.pointerId); });
  gr.addEventListener("pointermove", (e) => { if (!an) return; const h = B.offsetHeight, roh = s0 + e.clientY - y0, n = roh < 0 ? -(1 - 1 / ((-roh * .55) / h + 1)) * h : roh; v = (n - y) / Math.max(1, e.timeStamp - t) * 1000; y = n; t = e.timeStamp; B.style.transform = `translateY(${n}px)`; G.style.opacity = Math.max(0, 1 - Math.max(0, n) / h); });
  const los = () => { if (!an) return; an = false; B.style.transition = G.style.transition = ""; if (y > B.offsetHeight * .35 || v > 700) zu(); else { B.style.transform = ""; G.style.opacity = ""; } };
  gr.addEventListener("pointerup", los); gr.addEventListener("pointercancel", los); }
G.addEventListener("click", zu); $("fertig").addEventListener("click", zu);
document.addEventListener("keydown", (e) => { if (!S.blatt) return; if (e.key === "Escape") zu(); if (e.key === "Tab") { const f = [...B.querySelectorAll("button, a")]; const i = f.indexOf(document.activeElement); e.preventDefault(); f[(i + (e.shiftKey ? -1 : 1) + f.length) % f.length].focus(); } });

/* ---------- Bedienung ---------- */
let unten = null, ux = 0, uy = 0; const hoch = () => { unten?.classList.remove("is-down"); unten = null; };
document.addEventListener("pointerdown", (e) => { hoch(); unten = e.target.closest("button"); unten?.classList.add("is-down"); ux = e.clientX; uy = e.clientY; }, true);
document.addEventListener("pointermove", (e) => { if (unten && Math.hypot(e.clientX - ux, e.clientY - uy) > 10) hoch(); }, true);
for (const n of ["pointerup", "pointercancel"]) document.addEventListener(n, hoch, true);
document.addEventListener("click", (e) => { const b = e.target.closest("[data-blatt]"), t = e.target.closest("[data-tab]"); if (b) auf(b.dataset.blatt); if (t) tab(t.dataset.tab, true); });
const TABS = { heute, termine, markt };
function tab(n, klick) { if (!TABS[n]) n = "heute"; S.tab = n; for (const k in TABS) $(`a-${k}`).classList.toggle("an", k === n);
  document.querySelectorAll("[data-tab]").forEach((b) => (b.dataset.tab === n ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current")));
  if (klick) { history.replaceState(null, "", `#${n}`); scrollTo(0, 0); } alles(); }
function alles() {
  kopf(); if (!S.d) return; const el = $(`a-${S.tab}`);
  if (!S.d.profi) { el.innerHTML = `<div class="karte"><p class="leer">Daten fehlen. Der Server erneuert die Seite jede Minute.</p></div>`; return; }
  if (S.zieht || unten) return;   /* nicht unter dem Finger neu zeichnen */
  try { TABS[S.tab](); } catch (e) { console.error(e); el.innerHTML = `<div class="karte"><p class="leer">Dieser Bereich kann gerade nicht angezeigt werden.</p></div>`; }
  if (S.blatt) { const x = inhalt(S.blatt); if (x && !B.querySelector("a:focus")) $("innen").innerHTML = x[1]; }
}
async function dash() { try { S.d = await lade("dashboard.json"); } catch (e) { if (!S.d) $("stand").textContent = "nicht erreichbar"; } alles(); }
async function live() { try { S.live = await lade("live.json"); S.fehler = 0; } catch (e) { S.fehler++; if (S.fehler > 3) S.live = null; } alles(); }
tab(location.hash.slice(1)); Promise.all([live(), dash()]);
setInterval(live, 15000); setInterval(dash, 60000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) { live(); dash(); } });
{ let b = innerWidth; addEventListener("resize", () => { if (innerWidth !== b) { b = innerWidth; alles(); } }); }
