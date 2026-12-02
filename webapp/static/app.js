"use strict";
// Cricket Manager front end. One page; views are routed through the browser history so Back (the button in the top bar,
// the browser's, or a mouse back key) returns to the previous view with its filters, tabs and scroll position intact.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
// the page's recent errors (scripts, promises, failed requests), sent with a bug report
const ERRS = [];
function noteErr(kind, msg, extra) {
  ERRS.push({ t: new Date().toISOString(), kind, msg: String(msg ?? "").slice(0, 500), extra: extra ? String(extra).slice(0, 2000) : undefined });
  if (ERRS.length > 30) ERRS.shift();
}
window.addEventListener("error", e => noteErr("script", e.message, `${e.filename}:${e.lineno}:${e.colno}\n${(e.error && e.error.stack) || ""}`));
window.addEventListener("unhandledrejection", e => noteErr("promise", (e.reason && e.reason.message) || e.reason, e.reason && e.reason.stack));
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const FMTS = ["test", "odi", "t20"];
const FMT = { test: "Test", odi: "ODI", t20: "T20" };
const ATTR = { ability: "Ability", tempo: "Attack", defense: "Defense", power: "Power", rotation: "Rotation",
  vs_pace: "vs Pace", vs_spin: "vs Spin", new_ball: "New ball", attack: "Attack", control: "Control",
  phase_pp: "Swing/Flight", phase_mid: "Bounce/Turn", phase_death: "Variation", fitness: "Fitness" };
const BAT = ["ability", "tempo", "defense", "power", "rotation", "vs_pace", "vs_spin", "new_ball"];
const BOWL = ["attack", "control", "phase_pp", "phase_mid", "phase_death", "fitness"];
const ROLE = { opener: "Opener", batter: "Batter", allrounder: "All-rounder", pacer: "Pacer", spinner: "Spinner" };
const ROLE_HINT = { opener: "The best opener", batter: "The best batter for this position", allrounder: "Bats here and bowls",
  pacer: "The best pace bowler", spinner: "The best spinner" };
// bowler tiers as chevrons: 3 front-line, 2 secondary, 1 part-time
const TIER_N = { front: 3, secondary: 2, part: 1 };
const TIER_T = { front: "Front-line bowler", secondary: "Secondary bowler", part: "Part-time bowler" };
const chev = t => TIER_N[t] ? `<span class="chev" title="${TIER_T[t]}"><svg viewBox="0 0 10 14">${[0, 1, 2].map(i =>
  `<polyline points="1.5,${12.5 - 4 * i} 5,${9 - 4 * i} 8.5,${12.5 - 4 * i}" class="${i < TIER_N[t] ? "on" : ""}"/>`).join("")}</svg></span>` : "";
const bowlR = x => x.bowl_r >= 20 || TIER_N[x.tier] ? `<span class="bowlR">${lensR(x.bowl_r, x.bowl_prime, x.bowl_play)}${chev(x.tier)}</span>${lens() === "ability" ? PP(x.bowl_r, x.bowl_prime, x.age) : ""}` : `<span class="dash">–</span>`;
const ROLES_P = ["Batter", "Wicketkeeper", "All-rounder", "Pace bowler", "Spin bowler"];
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const I = {   // stroke icons (24px grid)
  home: '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z"/>',
  squad: '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  training: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
  inbox: '<polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
  scouting: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><line x1="12" y1="1" x2="12" y2="5"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="1" y1="12" x2="5" y2="12"/><line x1="19" y1="12" x2="23" y2="12"/>',
  stats: '<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>',
  results: '<rect x="3" y="4" width="18" height="16" rx="2"/><line x1="3" y1="10" x2="21" y2="10"/><line x1="9" y1="15" x2="15" y2="15"/>',
  comps: '<path d="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0z"/><path d="M17 5h3v2a3 3 0 0 1-3 3M7 5H4v2a3 3 0 0 0 3 3"/>',
  rankings: '<line x1="6" y1="20" x2="6" y2="13"/><line x1="12" y1="20" x2="12" y2="6"/><line x1="18" y1="20" x2="18" y2="10"/><polyline points="4 9 12 3 20 7"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
  pin: '<path d="M21 10c0 7-9 13-9 13S3 17 3 10a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/>',
  arrow: '<polyline points="9 18 15 12 9 6"/>',
  ball: '<circle cx="12" cy="12" r="9"/><path d="M7 5c2 4 2 10 0 14M17 5c-2 4-2 10 0 14"/>',
  user: '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
  globe: '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15 15 0 0 1 4 10 15 15 0 0 1-4 10 15 15 0 0 1-4-10 15 15 0 0 1 4-10z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon: '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>',
  search: '<circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
  x: '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
  play: '<polygon points="6 4 18 12 6 20 6 4"/>',
  cloud: '<path d="M7 18a4.5 4.5 0 0 1-.5-9 6 6 0 0 1 11.5 1.5A3.75 3.75 0 0 1 17.5 18z"/>',
  rain: '<path d="M7 14a4.5 4.5 0 0 1-.5-9 6 6 0 0 1 11.5 1.5A3.75 3.75 0 0 1 17.5 14z"/><line x1="8" y1="17" x2="7" y2="21"/><line x1="12" y1="17" x2="11" y2="21"/><line x1="16" y1="17" x2="15" y2="21"/>',
};
const icon = (k, cls = "") => `<svg viewBox="0 0 24 24" class="${cls}">${I[k]}</svg>`;

// ── per-viewer conveniences in localStorage (the game itself is saved by the server) ─────────────────────────
const store = {
  get(k, d) { try { const v = localStorage.getItem("cm." + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem("cm." + k, JSON.stringify(v)); } catch (e) { /* private mode */ } },
};
const UI = store.get("ui", {});           // per-view state: filters, tabs, sort ... survives navigation and reloads
function vstate(view, defaults) { UI[view] = Object.assign({}, defaults, UI[view] || {}); return UI[view]; }
let uiT = null;
function saveUI() { clearTimeout(uiT); uiT = setTimeout(() => store.set("ui", UI), 120); }
// the ratings lens: what every rating chip shows (one preference, in the header). Ability is what he is; Playing at
// his ability with his form (what matches are played at and AI selectors pick on); Form what his recent matches add
// or take, in rating points; Prime his expected peak (young) or his past one; Stats only hides ratings, so players
// are judged on their records
const LENSES = [["ability", "Ability"], ["play", "Playing at"], ["form", "Form"], ["prime", "Prime"], ["off", "Stats only"]];
const lens = () => { const v = (UI.prefs || {}).lens; return LENSES.some(([k]) => k === v) ? v : "ability"; };
function setLens(v) {
  UI.prefs = Object.assign({}, UI.prefs || {}, { lens: v }); saveUI();
  const sel = $("#lensSel"); if (sel) sel.value = v;
  if (CUR) render(CUR, { quiet: true, keepScroll: window.scrollY });
}
function bindLens() {
  const sel = $("#lensSel");
  if (!sel) return;
  sel.innerHTML = LENSES.map(([k, l]) => `<option value="${k}">${l}</option>`).join("");
  sel.value = lens();
  sel.onchange = () => setLens(sel.value);
}
const HID = `<span class="r hid" title="Ratings hidden (Stats only): judge him on his numbers">·</span>`;
// rating columns in the stats tables (scouting, national squads): any of the views side by side, none = stats only
const RCOLS = [["ability", "Ability"], ["play", "Playing at"], ["form", "Form"], ["prime", "Prime"]];
const rcols = () => { const v = (UI.prefs || {}).rcols; return Array.isArray(v) ? v.filter(k => RCOLS.some(([c]) => c === k)) : ["ability"]; };
const rcolsBox = () => `<span class="rcolsBox" title="Rating columns to show beside the stats; none = stats only"><span class="fL">Ratings</span><div class="seg rcolsSeg">${RCOLS.map(([k, l]) => `<button data-v="${k}" class="${rcols().includes(k) ? "on" : ""}">${l}</button>`).join("")}</div></span>`;
document.addEventListener("click", e => {
  const b = e.target.closest(".rcolsSeg button");
  if (!b) return;
  e.preventDefault(); e.stopPropagation();
  const cur = rcols(), k = b.dataset.v;
  const next = cur.includes(k) ? cur.filter(x => x !== k) : RCOLS.map(([c]) => c).filter(c => c === k || cur.includes(c));
  UI.prefs = Object.assign({}, UI.prefs || {}, { rcols: next }); saveUI();
  if (CUR) render(CUR, { quiet: true, keepScroll: window.scrollY });
}, true);
// one rating column's cell: side bat / bowl, view as RCOLS
function viewR(x, side, view) {
  const bat = side === "bat", now = bat ? x.bat : x.bowl_r;
  if (!bat && !(x.bowl_r >= 20 || TIER_N[x.tier])) return `<span class="dash">–</span>`;
  const play = bat ? x.bat_play : x.bowl_play, prime = bat ? x.bat_prime : x.bowl_prime;
  const chip = view === "prime" ? R(prime ?? now) : view === "play" ? R(play ?? now) : view === "form" ? FPTS(play == null ? 0 : play - now) : R(now, bat ? x.bat_conf : null);
  return bat ? chip : `<span class="bowlR">${chip}${chev(x.tier)}</span>`;
}
const RCOL_KEY = { ability: ["bat", "bowl"], play: ["bat_play", "bowl_play"], form: ["bat_form", "bowl_form"], prime: ["bat_prime", "bowl_prime"] };
const RCOL_SORTS = Object.values(RCOL_KEY).flat();
const rcolHead = () => rcols().flatMap(k => { const l = RCOLS.find(([c]) => c === k)[1]; return [[RCOL_KEY[k][0], `Bat <span class="sub2">${l}</span>`, "num"], [RCOL_KEY[k][1], `Bowl <span class="sub2">${l}</span>`, "num"]]; });
const rcolCells = p => rcols().map(k => `<td class="num">${viewR(p, "bat", k)}</td><td class="num">${viewR(p, "bowl", k)}</td>`).join("");
// form in rating points: + good, − poor
const FPTS = d => d == null || isNaN(d) ? `<span class="dash">–</span>`
  : `<span class="fpts ${d >= 1 ? "up" : d <= -1 ? "down" : "flat"}" title="Form: rating points his recent matches add to or take from his ability">${d > 0 ? "+" : d < 0 ? "−" : "±"}${Math.abs(Math.round(d))}</span>`;
// a chip through the lens: now = ability (1-99), prime and play (1-99), conf
function lensR(now, prime, play, conf) {
  const L = lens();
  if (now == null) return `<span class="dash">–</span>`;
  if (L === "off") return HID;
  if (L === "prime") return R(prime ?? now);
  if (L === "play") return R(play ?? now, conf);
  if (L === "form") return FPTS(play == null ? 0 : play - now);
  return R(now, conf);
}
// one skill of a list row (player_row's ratings / prime / form / conf by attribute) through the lens
const attrR = (x, a) => { const r = (x.ratings || {})[a], f = (x.form || {})[a];
  return lensR(r, (x.prime || {})[a], r == null || f == null ? null : r + f, (x.conf || {})[a]); };
// a skills row [value, rating, conf, z, prime rating, prime z, form points] through the lens
const skillR = v => !v ? `<span class="dash">–</span>` : lensR(v[1], v[4], v[6] == null ? null : v[1] + v[6], v[2]);
// the numbers behind each rating (z, form, confidence): one preference, shown in scouting and on player pages
const numsOn = () => (UI.prefs || {}).nums !== false;
const numsBox = () => `<label class="chk"><input type="checkbox" class="numsBox" ${numsOn() ? "checked" : ""}> Show the numbers behind ratings</label>`;
function bindNums() {
  document.body.classList.toggle("nums-off", !numsOn());
  $$(".numsBox").forEach(b => { b.checked = numsOn(); b.onchange = e => {
    UI.prefs = Object.assign({}, UI.prefs || {}, { nums: e.target.checked }); saveUI();
    document.body.classList.toggle("nums-off", !e.target.checked); $$(".numsBox").forEach(o => o.checked = e.target.checked); } });
}

// every request to the game's server says what day it is where the player is (the web version's daily challenge)
const LOCAL_DAY = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
// and, for the web version's leaderboards, which player this browser is (a random id kept in its storage)
const PLAYER_ID = (() => {
  try {
    let id = localStorage.getItem("cm.player.id");
    if (!id || !/^[A-Za-z0-9-]{8,64}$/.test(id)) {
      id = crypto.randomUUID ? crypto.randomUUID() : Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join("");
      localStorage.setItem("cm.player.id", id);
    }
    return id;
  } catch (e) { return ""; }
})();
{
  const raw = window.fetch.bind(window);
  window.fetch = (u, o = {}) => typeof u === "string" && u.startsWith("/api/")
    ? raw(u, Object.assign({}, o, { headers: Object.assign({}, o.headers || {}, { "X-Local-Date": LOCAL_DAY() }, PLAYER_ID ? { "X-Player": PLAYER_ID } : {}) })) : raw(u, o);
}
// the hosted web version (webapp/app.py WEB): challenges only, the history kept in this browser
let WEB = false, WEB_SHARE = {};

// ── API with a small cache: GETs are reused until anything changes (any POST), so Back is instant ────────────
const CACHE = new Map();
async function api(url, body) {
  if (body === undefined && CACHE.has(url)) return CACHE.get(url);
  if (body !== undefined) CACHE.clear();
  const p = fetch(url, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    .then(async r => { const j = await r.json(); if (!r.ok) { noteErr("request", `${url}: ${j.error || r.statusText}`); throw new Error(j.error || r.statusText); } return j; });
  if (body === undefined) { CACHE.set(url, p); p.catch(() => CACHE.delete(url)); }
  else p.finally(() => CACHE.clear());
  return p;
}

// ── dates & formatting ──────────────────────────────────────────────────────────────────────────────────────
const realDate = d => new Date(Date.UTC(d.season, 0, 1 + (d.week - 1) * 7 + (d.day || 1) - 1));
const fmtDay = d => realDate(d).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const fmtShort = d => realDate(d).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const fmtDow = d => realDate(d).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
const absDay = d => (d.season * 52 + d.week - 1) * 7 + (d.day || 1) - 1;
const ov = (b, bpo = 6) => `${Math.floor(b / bpo)}${b % bpo ? "." + (b % bpo) : ""}`;
const inDays = n => n === 0 ? "today" : n === 1 ? "tomorrow" : `in ${n} days`;
const num = v => v == null || v === "" ? `<span class="dash">–</span>` : v;
const tier = v => v >= 85 ? 5 : v >= 70 ? 4 : v >= 55 ? 3 : v >= 40 ? 2 : 1;
const R = (v, conf, cls = "") => v == null ? `<span class="dash">–</span>` :
  `<span class="r t${tier(v)} ${conf != null && conf < 0.5 ? "unsure" : ""} ${cls}" ${conf != null ? `title="Scouts' confidence ${Math.round(conf * 100)}%"` : ""}>${Math.round(v)}</span>`;
// the numbers behind a rating: z, form (rating points) and confidence, under the badge
const sgn = v => v == null ? "–" : (v >= 0 ? "+" : "") + Number(v).toFixed(1);
// beside a rating (his current: his recent matches in that competition, faded, against his career), always shown
// when it differs from it: his prime, one number read by his age (engine/lifecycle/current.py prime). Before 27 the
// level he is expected to reach at his prime (above or below where he is now); from 30 how good he was at it
const PRIME_TIP = age => age != null && age < 27
  ? "Prime: the level he is expected to reach at his peak, from his ability, his age and the cricket he has played. A forecast, revised every season; he may end up above or below it."
  : "Prime: how good he was, or is, at his peak: his average ability over his peak years";
const PP = (r, prime, age) => r == null || prime == null || Math.abs(prime - r) < 2 ? ""
  : `<span class="pp"><span class="${prime > r ? "pot" : "peak"}" title="${PRIME_TIP(age)}">prime ${Math.round(prime)}</span></span>`;
// the batting / bowling chip of the list views, with his prime (webapp/app.py player_row)
const batR = x => `${lensR(x.bat, x.bat_prime, x.bat_play, x.bat_conf ?? (x.conf || {}).ability)}${lens() === "ability" ? PP(x.bat, x.bat_prime, x.age) : ""}`;
const RATING_NUMS = (r, conf, z, prime, form, age) => r == null ? `<span class="dash">–</span>` : lens() !== "ability"
  ? lensR(r, prime, form == null ? null : r + form, conf) :
  `${R(r, conf)}${PP(r, prime, age)}<span class="rnums"><span title="z: standard deviations from the format's pool average">z ${sgn(z)}</span><span title="Form: rating points his current form adds">form ${sgn(form)}</span><span title="Confidence: how sure the scouts are">conf ${conf != null ? Math.round(conf * 100) + "%" : "–"}</span></span>`;
const fmtTag = f => f ? `<span class="fmt ${f}">${FMT[f] || f}</span>` : "";
const formStrip = (form, n = 5) => {
  const xs = [...(form || [])].slice(0, n).reverse();
  while (xs.length < n) xs.unshift(null);
  return `<span class="form">${xs.map(x => x ? `<span class="fr ${x.r}" title="${esc(x.text)} (v ${esc(x.opp)})">${x.r}</span>` : `<span class="fr none">·</span>`).join("")}</span>`;
};

// his record in one line (webapp/app.py career_brief): batting, bowling, or both for an all-rounder
const recLine = c => {
  if (!c || !c.m) return "";
  const bat = c.runs ? `${c.runs.toLocaleString()} r · avg ${c.avg ?? "–"} · SR ${c.sr ?? "–"}` : "";
  const bowl = c.bwk ? `${c.bwk} w · avg ${c.bavg ?? "–"} · econ ${c.econ ?? "–"}` : "";
  const bowler = c.bwk && c.bwk * 25 > (c.runs || 0), both = (c.runs || 0) >= 20 * c.m && c.bwk >= c.m / 2;
  return [`${c.m} m`, ...(both ? [bat, bowl] : [bowler ? bowl : bat || bowl])].filter(Boolean).join(" · ");
};
// team badges: known colours for national and franchise sides, otherwise a stable hue from the name
const TEAM_COL = {
  afghanistan: "#1e5bc6", australia: "#e6b400", bangladesh: "#0a7a44", england: "#1d3f8f", india: "#1a73e8", ireland: "#169b62",
  "new zealand": "#2a2a2a", pakistan: "#0b6b2f", "south africa": "#0f7a3b", "sri lanka": "#1a3b8f", "west indies": "#7b1e3a", zimbabwe: "#c8102e",
  "chennai super kings": "#f9c80e", "delhi capitals": "#17479e", "gujarat titans": "#1b2a4a", "kolkata knight riders": "#3a225d",
  "lucknow super giants": "#1c3f94", "mumbai indians": "#004ba0", "punjab kings": "#d71920", "rajasthan royals": "#ea1a85",
  "royal challengers bengaluru": "#c8102e", "sunrisers hyderabad": "#f26522", "adelaide strikers": "#0090d4", "brisbane heat": "#00a19a",
  "hobart hurricanes": "#683a8f", "melbourne renegades": "#e31b23", "melbourne stars": "#00a651", "perth scorchers": "#f37021",
  "sydney sixers": "#e5007e", "sydney thunder": "#7cb342",
};
const CODES = { afghanistan: "AFG", australia: "AUS", bangladesh: "BAN", england: "ENG", india: "IND", ireland: "IRE", "new zealand": "NZ",
  pakistan: "PAK", "south africa": "SA", "sri lanka": "SL", "west indies": "WI", zimbabwe: "ZIM" };
const STOP = new Set(["and", "of", "the", "cricket", "club", "cc"]);
function teamCode(nm) {
  const k = String(nm || "").toLowerCase();
  if (CODES[k]) return CODES[k];
  const w = k.replace(/[^a-z0-9 ]/g, "").split(/\s+/).filter(x => x && !STOP.has(x));
  if (!w.length) return "?";
  return (w.length === 1 ? w[0].slice(0, 3) : w.map(x => x[0]).join("").slice(0, 3)).toUpperCase();
}
function teamColor(nm) {
  const k = String(nm || "").toLowerCase();
  if (TEAM_COL[k]) return TEAM_COL[k];
  let h = 0; for (const c of k) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `hsl(${h} 52% 40%)`;
}
function badge(id, nm, size = "") {
  const c = teamColor(nm), light = /^#/.test(c) && (() => { const n = parseInt(c.slice(1), 16); return (0.299 * (n >> 16) + 0.587 * (n >> 8 & 255) + 0.114 * (n & 255)) > 170; })();
  return `<span class="tb ${size}" style="--c:${c};${light ? "color:#141414;text-shadow:none" : ""}" title="${esc(nm)}">${esc(teamCode(nm))}</span>`;
}

// ── router ──────────────────────────────────────────────────────────────────────────────────────────────────
const VIEWS = {};       // name -> {fn, nav, title}
let ST = null, FILTERS = null, CUR = null, RENDER = 0, SEQ = Date.now(), FIRST = null;
history.scrollRestoration = "manual";
const hashOf = (v, p) => "#/" + v + (p && Object.keys(p).length ? "?" + new URLSearchParams(p) : "");
function fromHash() {
  const m = location.hash.match(/^#\/([a-z]+)(?:\?(.*))?$/);
  return { view: m ? m[1] : "home", params: m && m[2] ? Object.fromEntries(new URLSearchParams(m[2])) : {}, seq: ++SEQ };
}
function keepScroll() {        // remember where we were on the page being left
  if (!history.state) return;
  history.replaceState({ ...history.state, scroll: window.scrollY, inner: $$("#view .tableWrap, #view .keepScroll").map(el => el.scrollTop) }, "");
}
function go(view, params = {}, opts = {}) {
  keepScroll();
  const st = { view, params, seq: ++SEQ };
  history[opts.replace ? "replaceState" : "pushState"](st, "", hashOf(view, params));
  if (!opts.replace) SFX.ui("nav");
  render(st);
}
function back() {
  if (history.state && FIRST != null && history.state.seq > FIRST) history.back();
  else go((VIEWS[CUR && CUR.view] || {}).parent || "home");
}
window.addEventListener("popstate", e => { if (ST) render(e.state || fromHash()); });
const stale = tk => tk !== RENDER;
function consumeParams() {    // link parameters (e.g. "All fixtures") apply once; after that the view's own saved state rules
  if (history.state && history.state.params && Object.keys(history.state.params).length)
    history.replaceState({ ...history.state, params: {} }, "", hashOf(history.state.view, {}));
}

async function render(st, opts = {}) {
  CUR = st;
  const tk = ++RENDER, v = VIEWS[st.view] ? st.view : "home", V = VIEWS[v];
  closeModal(); hideTip();
  $$("#menu a").forEach(a => a.classList.toggle("on", a.dataset.nav === (V.nav || v)));
  $("#backBtn").style.visibility = (V.parent || (FIRST != null && st.seq > FIRST)) ? "visible" : "hidden";
  if (!opts.quiet) $("#view").innerHTML = `<div class="loading"><span class="spinner"></span>Loading…</div>`;
  try {
    await V.fn(st.params || {}, tk);
  } catch (e) {
    if (!stale(tk)) $("#view").innerHTML = `<div class="panel pad"><div class="ph">Something went wrong</div><p class="loss">${esc(e.message)}</p></div>`;
    console.error(e);
  }
  if (stale(tk)) return;
  requestAnimationFrame(() => {
    window.scrollTo(0, opts.keepScroll ? opts.keepScroll : st.scroll || 0);
    (st.inner || []).forEach((y, i) => { const el = $$("#view .tableWrap, #view .keepScroll")[i]; if (el) el.scrollTop = y; });
  });
}
const refresh = () => { keepScroll(); render(history.state || CUR, { quiet: true, keepScroll: window.scrollY }); };
function crumbs(items) {     // items: [label, view, params] or a plain label (current page)
  $("#crumbs").innerHTML = items.map((x, i) => (i ? `<span class="sep">/</span>` : "") +
    (Array.isArray(x) ? `<a data-nav="${x[1]}" ${x[2] ? `data-params='${esc(JSON.stringify(x[2]))}'` : ""}>${esc(x[0])}</a>` : `<span class="cur">${esc(x)}</span>`)).join("");
  document.title = `${typeof items.at(-1) === "string" ? items.at(-1) : items.at(-1)[0]} · The World of Cricket`;
}

// global link handling: data-player / data-match / data-nav anywhere (tables, cards, modal)
document.addEventListener("click", e => {
  if (e.target.closest("select, input, label, .noNav")) return;
  const a = e.target.closest("[data-player], [data-match], [data-nav], [data-act]");
  if (!a) return;
  if (a.dataset.act) { e.preventDefault(); return ACTS[a.dataset.act] && ACTS[a.dataset.act](a); }
  e.preventDefault();
  if (a.dataset.player) go("player", { id: a.dataset.player });
  else if (a.dataset.match) go("match", { id: a.dataset.match });
  else go(a.dataset.nav, a.dataset.params ? JSON.parse(a.dataset.params) : {});
});
const ACTS = {
  continue: () => advance("stop"),
  squadDue: () => gotoSquadDue(),
  day: () => advance("day"),
  play: () => confirmSim(),
};

// ── modal / toast / tooltip ─────────────────────────────────────────────────────────────────────────────────
function modal(html) { $("#modalBody").innerHTML = html; if ($("#modal").classList.contains("hidden")) SFX.ui("open"); $("#modal").classList.remove("hidden"); }
function closeModal() { const m = $("#modal"); if (!m.classList.contains("hidden")) SFX.ui("close"); m.classList.add("hidden"); }
$("#modalClose").onclick = closeModal;
$("#modal").onclick = e => { if (e.target.id === "modal" || e.target.closest("[data-player], [data-match], [data-nav]")) closeModal(); };
document.addEventListener("keydown", e => { if (e.key === "Escape") closeModal(); });
// a toast's sound from its words: a refusal or error buzzes, a deal or a save chimes up, anything else is a notice
const TOAST_BAD = /^(<b>)?(Error|Can't|Not done|No deal|Off:|Match:|Days are already)/i, TOAST_GOOD = /^(<b>)?(Saved|Deal done)|is yours for/i;
function toast(html, ms = 4500, sound) {
  SFX.ui(sound || (TOAST_BAD.test(html) ? "error" : TOAST_GOOD.test(html) ? "success" : "notify"));
  const t = $("#toast");
  t.innerHTML = html; t.style.display = "block";
  clearTimeout(toast.h); toast.h = setTimeout(() => t.style.display = "none", ms);
}
$("#toast").onclick = () => $("#toast").style.display = "none";
function tip(ev, html) { const t = $("#tip"); t.innerHTML = html; t.style.display = "block"; t.style.left = Math.min(ev.clientX + 14, innerWidth - 380) + "px"; t.style.top = ev.clientY + 14 + "px"; }
function hideTip() { $("#tip").style.display = "none"; }

// ── shell ───────────────────────────────────────────────────────────────────────────────────────────────────
const MENU = [["Club", [["home", "Home"], ["squad", "Squad"], ["training", "Training"], ["inbox", "Inbox"]]],
  ["World", [["scouting", "Scouting"], ["stats", "Stats"], ["results", "Results"], ["comps", "Competitions"], ["rankings", "Rankings"], ["calendar", "Calendar"]]]];
function shell() {
  $("#menu").innerHTML = MENU.map(([g, items]) => `<div class="grp">${g}</div>` +
    items.filter(([k]) => !(k === "domestic" && ST.team.kind === "franchise")).map(([k, n]) => `<a data-nav="${k}">${icon(k)}<span>${n}</span>${k === "inbox" ? `<span class="badge hidden" id="inboxBadge"></span>` : ""}</a>`).join("")).join("");
  $("#backBtn").onclick = back;
  $("#advanceBtn").onclick = () => advance("stop");
  $("#dayBtn").onclick = () => advance("day");
bindLens();
  $("#feedBtn").onclick = () => feedToggle();
  $("#themeBtn").onclick = () => {
    const dark = document.documentElement.dataset.theme !== "dark";
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    try { localStorage.setItem("cm.theme", dark ? "dark" : "light"); } catch (e) { /* ignore */ }
    themeIcon();
  };
  themeIcon();
  $("#soundBtn").onclick = () => { SFX.toggle(); soundLabel(); };
  soundLabel();
  $("#newGameLink").onclick = e => { e.preventDefault(); showStart("saves"); };
  $("#bugLinkGame").onclick = e => { e.preventDefault(); openReport(); };
}
function soundLabel() { const b = $("#soundBtn"); if (b) { b.textContent = SFX.on ? "Sound on" : "Sound off"; b.classList.toggle("off", !SFX.on); b.setAttribute("aria-pressed", SFX.on); } }
function themeIcon() { $("#themeBtn").innerHTML = document.documentElement.dataset.theme === "dark" ? icon("sun") + "Light" : icon("moon") + "Dark"; }
const matchDay = () => ST.next && ST.next.days === 0;
function header() {
  const t = ST.team, d = ST.date;
  $("#teamCard").innerHTML = `${badge(t.id, t.name, "md")}<div><div class="tn">${esc(t.name)}</div><div class="tk">${esc(t.kind)} side · manager</div></div>`;
  $("#dateBlock").innerHTML = `<b>${fmtDow(d)} ${d.season}</b><span>SEASON ${d.season} · WEEK ${d.week}</span>`;
  const n = ST.next, chip = $("#nextChip");
  if (n) {
    chip.className = "nextChip" + (n.days === 0 ? " today" : "");
    chip.innerHTML = `${badge(n.opp, n.opp_name, "sm")}<span>${n.home ? "vs" : "at"} <b>${esc(n.opp_name)}</b> · ${FMT[n.format]}</span><span class="cd">${n.days === 0 ? "TODAY" : n.days === 1 ? "TMRW" : n.days + "D"}</span>`;
    chip.dataset.match = n.id; chip.classList.remove("hidden");
    chip.title = `${n.comp_name} · ${n.stage} · ${fmtDay(n.date)}`;
  } else chip.classList.add("hidden");
  $("#advanceLabel").textContent = matchDay() ? "Play match" : "Continue";
  const unread = Math.max(0, (ST.inbox_n || 0) - store.get(seenKey(), 0)), b = $("#inboxBadge");
  if (b) { b.textContent = unread > 99 ? "99+" : unread; b.classList.toggle("hidden", !unread); }
  if (window.orgHeader) orgHeader();
}

// ── boot & start screen ─────────────────────────────────────────────────────────────────────────────────────
async function boot() {
  const s = await api("/api/status");
  if ((s.api || 0) < 13) {     // the page was updated but the Python server is still running the old code
    document.body.insertAdjacentHTML("afterbegin", `<div style="position:fixed;inset:0 0 auto 0;z-index:100;padding:12px 18px;background:var(--bad);color:#fff;font-weight:600">
      The game server is running old code. Stop it and start it again (python webapp/app.py), then reload this page.</div>`);
  }
  if (s.version) $("#lnVersion").textContent = s.version;
  if (s.web) { WEB = true; WEB_SHARE = s.share || {}; document.body.classList.add("web"); return showWeb(); }
  if (!s.game) return showStart(location.hash === "#challenges" ? "challenges" : undefined);   // /#challenges: straight to them
  ST = s;
  $("#start").classList.add("hidden"); $("#app").classList.remove("hidden");
  FILTERS = await api("/api/filters");
  shell(); header();
  const st = history.state && history.state.view ? history.state : fromHash();
  FIRST = st.seq;
  history.replaceState(st, "", hashOf(st.view, st.params));
  render(st);
  if (s.live) openLive(s.live);              // a captain's match in progress: straight back to it
  else if (s.squad_due) gotoSquadDue();        // the selectors are waiting for a squad
  else if (s.room) go("room");                 // an auction or draft is waiting for him
  setTimeout(() => { if ($("#start").classList.contains("hidden") && !LV.fid) tour("game"); }, 1500);
}
const seenKey = () => "seen:" + ((ST && ST.slot) || "");
const fresh = url => { CACHE.delete(url); return api(url); };
const START = { tab: null, busy: false, teams: null, poll: null };
const CATS = [["international", "International"], ["franchise", "Franchise leagues"], ["domestic", "Domestic"]];
const ago = t => { const m = Math.round((Date.now() / 1000 - t) / 60);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`; };

// the start screen: saved games, and a new game's team picked by category and league or country
async function showStart(tab) {
  if (WEB) return showWeb();
  $("#app").classList.add("hidden"); $("#start").classList.remove("hidden");
  const sv = await fresh("/api/saves");
  START.saves = sv;
  $("#backToGame").classList.toggle("hidden", !sv.active);
  $("#backToGame").onclick = e => { e.preventDefault(); location.reload(); };
  $("#quitLink").onclick = async e => {
    e.preventDefault();
    if (!confirm("Save and close the game? Start it again from The World of Cricket app.")) return;
    await api("/api/quit", {}).catch(() => null);
    document.body.innerHTML = `<div class="empty" style="padding:80px 20px;font-size:15px">The game is saved and closed. You can close this tab.</div>`;
  };
  $$("#startTabs button").forEach(b => b.onclick = () => startTab(b.dataset.t));
  $("#bugLink").onclick = e => { e.preventDefault(); openReport(); };
  drawUpdate();
  drawContinue();
  startTab(tab || (sv.saves.length ? "saves" : "new"));
  setTimeout(() => tour("launcher"), 500);
}
// the web version's launcher: the challenges, settings, and the way to the full game
function showWeb() {
  $("#app").classList.add("hidden"); $("#start").classList.remove("hidden");
  $$("#startTabs [data-t=new], #startTabs [data-t=saves], #quitLink, #backToGame, #lnUpdate").forEach(el => el.classList.add("hidden"));
  const set = $("#startTabs [data-t=settings]");
  set.querySelector(".k").textContent = "02";
  set.querySelector("small").textContent = "Display, the tour, about the game";
  const get = $("#lnContinue"), dl = WEB_SHARE.download_url;
  get.classList.toggle("hidden", !dl);
  if (dl) get.innerHTML = `<a class="lnGo" id="lnGetGame" href="${esc(dl)}" target="_blank" rel="noopener">
      <span class="saveIcon">${icon("home")}</span>
      <span class="lnGoText"><span class="lnGoLabel">Get the full game</span><span class="lnGoSub">A free cricket manager for Windows</span></span>
      <span class="lnArrow">→</span></a>`;
  $(".lnFoot").firstChild.textContent = "The daily challenge is one part of The World of Cricket, a free cricket management game for Windows. "
    + "In the full game you run a side for a whole career, and you can captain any of its matches the way you captain this one.";
  $$("#startTabs button").forEach(b => b.onclick = () => startTab(b.dataset.t));
  $("#bugLink").onclick = e => { e.preventDefault(); openReport(); };
  startTab("challenges");
}
// the web version's history: each finished attempt as the server sent it, in this browser's storage
const CH_HIST_KEY = "cm.challenge.history";
function chHist() { try { const r = JSON.parse(localStorage.getItem(CH_HIST_KEY) || "[]"); return Array.isArray(r) ? r : []; } catch (e) { return []; } }
function chKeep(a) {
  if (!WEB || !a || !a.fixture) return;
  const rows = chHist();
  if (rows.some(r => r.fixture === a.fixture)) return;
  rows.push(a);
  try { localStorage.setItem(CH_HIST_KEY, JSON.stringify(rows.slice(-2000))); } catch (e) { /* storage full or off */ }
}
// what the server needs for the record (the latest attempts with their share cards)
const chHistPost = () => chHist().map((r, i, all) => i >= all.length - 40 ? r : Object.assign({}, r, { card: undefined }));
// the launcher's Continue card: the game in play, else the last played, else the newest save
function drawContinue() {
  const sv = START.saves, el = $("#lnContinue");
  const r = sv.saves.find(x => x.slot === sv.active) || sv.saves.find(x => x.slot === sv.last)
    || [...sv.saves].sort((a, b) => b.modified - a.modified)[0];
  el.classList.toggle("hidden", !r);
  if (!r) return;
  const open = r.slot === sv.active;
  el.innerHTML = `<button class="lnGo" id="continueBtn">
      ${r.team ? badge(r.team, r.team_name || r.slot, "md") : `<span class="saveIcon">${icon("home")}</span>`}
      <span class="lnGoText"><span class="lnGoLabel">${open ? "Resume" : "Continue"}</span>
        <span class="lnGoSub">${esc(r.team_name || r.slot)}${r.date ? ` · ${fmtDay(r.date)}` : ""}</span></span>
      <span class="lnArrow">→</span></button>`;
  $("#continueBtn").onclick = () => open ? location.reload() : loadGame(r.slot);
}
function startTab(t) {
  START.tab = t;
  $$("#startTabs button").forEach(b => b.classList.toggle("on", b.dataset.t === t));
  $("#startSaves").classList.toggle("hidden", t !== "saves");
  $("#startNew").classList.toggle("hidden", t !== "new");
  $("#startSettings").classList.toggle("hidden", t !== "settings");
  $("#startChallenges").classList.toggle("hidden", t !== "challenges");
  $("#startStatus").textContent = "";
  if (t === "saves") drawSaves(); else if (t === "new") drawNew(); else if (t === "challenges") drawChallenges(); else drawSettings();
}
function drawSettings() {
  drawAbout();
  $("#tourAgain").onclick = () => { tourReset(); if (WEB) startTab("challenges"); else tour("launcher", true); };
  const cur = document.documentElement.dataset.theme === "dark" ? "dark" : "light";
  $("#themeSeg").innerHTML = seg("themeSegBtns", [["light", "Light"], ["dark", "Dark"]], cur);
  $$("#themeSegBtns button").forEach(b => b.onclick = () => {
    document.documentElement.dataset.theme = b.dataset.v;
    try { localStorage.setItem("cm.theme", b.dataset.v); } catch (e) { /* ignore */ }
    drawSettings();
  });
}
function drawSaves() {
  const sv = START.saves, rows = sv.saves;
  $("#savesBar").innerHTML = `<span class="sub2">${rows.length} saved game${rows.length === 1 ? "" : "s"} in <span style="font-family:var(--mono)">${esc(sv.dir)}</span></span>` +
    (sv.active ? `<button class="sm" id="saveAs">Save a copy of this game…</button>` : "");
  $("#saveList").innerHTML = rows.length ? rows.map(r => {
    const open = r.slot === sv.active, last = !sv.active && r.slot === sv.last;
    return `<div class="saveRow${open ? " open" : ""}">
      ${r.team ? badge(r.team, r.team_name || r.slot, "md") : `<span class="saveIcon">${icon("home")}</span>`}
      <div class="saveInfo"><div class="saveName">${esc(r.slot)}${open ? ` <span class="chip good">Playing</span>` : last ? ` <span class="chip">Last played</span>` : ""}${r.live ? ` <span class="chip warn">Match in progress</span>` : ""}</div>
        <div class="sub2">${r.team_name ? `${esc(r.team_name)} · ` : ""}${r.date ? fmtDay(r.date) : "date unknown"} · saved ${ago(r.modified)}</div></div>
      <div class="saveBtns">${open ? `<button class="go sm" data-back="1">Back to game</button>` :
        `<button class="go sm" data-load="${esc(r.slot)}">${last ? "Continue" : "Load"}</button><button class="ghost sm" data-del="${esc(r.slot)}">Delete</button>`}</div></div>`;
  }).join("") : `<div class="empty">No saved games yet. Start one from New game.</div>`;
  $$("[data-back]").forEach(b => b.onclick = () => location.reload());
  $$("[data-load]").forEach(b => b.onclick = () => loadGame(b.dataset.load));
  $$("[data-del]").forEach(b => b.onclick = async () => {
    if (!confirm(`Delete the saved game “${b.dataset.del}”? This cannot be undone.`)) return;
    try { START.saves.saves = (await api("/api/saves/delete", { slot: b.dataset.del })).saves; drawSaves(); drawContinue(); }
    catch (e) { $("#startStatus").textContent = "Error: " + e.message; }
  });
  const sa = $("#saveAs");
  if (sa) sa.onclick = async () => {
    const name = prompt("Name for the copy (you carry on playing the copy; the original stays as it was):", sv.active + " (copy)");
    if (!name) return;
    startBusy(`<span class="spinner"></span> Saving a copy…`);
    try { const r = await api("/api/saves/copy", { name }); ST.slot = r.slot; START.saves = await fresh("/api/saves"); drawSaves(); $("#startStatus").textContent = `Saved as “${r.slot}”.`; }
    catch (e) { $("#startStatus").textContent = "Error: " + e.message; }
    START.busy = false;
  };
}
function startBusy(html) { START.busy = true; $("#startStatus").innerHTML = html; $$("#start button, #start [data-team]").forEach(b => b.style.pointerEvents = "none"); }
function startFree(msg) { START.busy = false; $("#startStatus").textContent = msg || ""; $$("#start button, #start [data-team]").forEach(b => b.style.pointerEvents = ""); }
async function loadGame(slot) {
  startBusy(`<span class="spinner"></span> Loading <b>${esc(slot)}</b>…`);
  try {
    const s = await api("/api/load", { slot });
    store.set("ui", {});
    if (s.slot) ST = s;
    location.hash = ""; location.reload();
  } catch (e) { startFree("Error: " + e.message); }
}
async function drawNew() {
  if (!START.teams) {
    $("#teamList").innerHTML = `<div class="empty"><span class="spinner"></span> Loading teams…</div>`;
    const r = await api("/api/teams?seed=" + (+$("#newSeed").value || 1));
    START.teams = r.teams;
  }
  const ui = store.get("startPick", {}), teams = START.teams;
  const cat = CATS.some(([k]) => k === ui.cat) ? ui.cat : "international";
  const groups = [...new Set(teams.filter(t => t.category === cat).map(t => t.group))];
  if (cat === "international") groups.sort((a, b) => (a !== "Full members") - (b !== "Full members"));
  const grp = groups.includes(ui.grp) ? ui.grp : "";
  const q = $("#teamSearch").value.trim().toLowerCase();
  const pick = (c, g) => { store.set("startPick", { cat: c, grp: g }); drawNew(); };
  $("#catSeg").innerHTML = seg("catSegBtns", CATS.map(([k, l]) => [k, `${l} <span class="n">${teams.filter(t => t.category === k).length}</span>`]), q ? "" : cat);
  $$("#catSegBtns button").forEach(b => b.onclick = () => { $("#teamSearch").value = ""; pick(b.dataset.v, ""); });
  $("#grpChips").innerHTML = q ? "" : [["", "All"], ...groups.map(g => [g, g])].map(([g, l]) =>
    `<button class="grpChip${g === grp ? " on" : ""}" data-grp="${esc(g)}">${esc(l)}${g ? ` <span class="n">${teams.filter(t => t.category === cat && t.group === g).length}</span>` : ""}</button>`).join("");
  $$("[data-grp]").forEach(b => b.onclick = () => pick(cat, b.dataset.grp));
  const shown = q ? teams.filter(t => [t.name, t.group].some(x => x.toLowerCase().includes(q)))
    : teams.filter(t => t.category === cat && (!grp || t.group === grp));
  const byGroup = new Map();
  shown.forEach(t => { const k = q ? `${CATS.find(([c]) => c === t.category)[1]} · ${t.group}` : t.group; if (!byGroup.has(k)) byGroup.set(k, []); byGroup.get(k).push(t); });
  const order = q ? [...byGroup.keys()] : groups.filter(g => byGroup.has(g));
  $("#teamList").innerHTML = order.map(g => `<div class="teamGroup"><h4>${esc(g)}</h4>${byGroup.get(g).map(t =>
    `<a data-team="${t.id}">${badge(t.id, t.name, "sm")}${esc(t.name)}</a>`).join("")}</div>`).join("")
    || `<div class="empty">No team matches “${esc(q)}”.</div>`;
  $$("[data-team]").forEach(a => a.onclick = () => showPreview(a.dataset.team, a.textContent));
  $("#teamSearch").oninput = () => drawNew();
  $("#newSeed").onchange = () => { START.teams = null; drawNew(); };
  worldState();
}
async function worldState() {
  clearTimeout(START.poll);
  if (START.tab !== "new" || START.busy) return;
  const seed = +$("#newSeed").value || 1;
  const r = await fresh("/api/start_state?seed=" + seed).catch(() => null);
  const st = r && r.start, el = $("#worldState");
  el.innerHTML = st === "ready" ? `✓ The starting world is ready: pick a team to begin.`
    : st === "building" ? `<span class="spinner"></span> Building the starting world (the game data changed since it was last built). This takes a few minutes, once.`
    : `<span class="spinner"></span> Loading the starting world…`;
  if (st !== "ready") START.poll = setTimeout(worldState, 2500);
}
// a team before the career starts: where it stands now and in the real record, how hard it will be, and why
const ORD = n => n + (n % 100 >= 11 && n % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th"));
const DIFF_C = ["", "var(--accent)", "var(--accent)", "var(--sun)", "var(--orange)", "var(--wicket)"];
async function showPreview(id, nm) {
  const el = $("#teamPreview"), seq = START.preview = (START.preview || 0) + 1;
  el.classList.remove("hidden");
  el.innerHTML = `<div class="tpBox"><div class="tpTop">${badge(id, nm, "lg")}<div class="tpName"><h2>${esc(nm)}</h2>
    <div class="sub2"><span class="spinner"></span> Reading the scouting reports…</div></div></div></div>`;
  el.onclick = e => { if (e.target === el) closePreview(); };
  document.addEventListener("keydown", previewKey);
  let d;
  for (;;) {
    try { d = await fresh(`/api/team_preview?team=${encodeURIComponent(id)}&seed=${+$("#newSeed").value || 1}`); }
    catch (e) { if (seq === START.preview) el.querySelector(".sub2").textContent = "Error: " + e.message; return; }
    if (seq !== START.preview) return;
    if (!d.loading) break;
    el.querySelector(".sub2").innerHTML = `<span class="spinner"></span> ${d.start === "building" ? "Building the starting world (a few minutes, once)…" : "Loading the starting world…"}`;
    await new Promise(r => setTimeout(r, 1500));
  }
  el.innerHTML = previewHtml(d);
  $$("[data-tp-close]").forEach(b => b.onclick = closePreview);
  $("#tpStart").onclick = () => { closePreview(); newGame(d.id, d.name); };
}
function previewKey(e) { if (e.key === "Escape") closePreview(); }
function closePreview() {
  START.preview = (START.preview || 0) + 1;
  $("#teamPreview").classList.add("hidden");
  document.removeEventListener("keydown", previewKey);
}
function previewHtml(d) {
  const df = d.difficulty, kind = { national: "National side", franchise: "Franchise", domestic: "Domestic club" }[d.kind];
  const pc = (rows, cls, none) => rows.length ? rows.map(x => `<li class="${cls}"><b>${esc(x.t)}</b><span>${esc(x.d)}</span></li>`).join("")
    : `<li class="tpNone">${none}</li>`;
  const fmtRows = d.formats.map(f => {
    const s = d.strength[f], lo = Math.max(0, Math.floor((s.peer_min ?? 0) / 10) * 10 - 10), hi = Math.min(100, Math.ceil((s.peer_max ?? 100) / 10) * 10 + 5);
    const x = v => `${Math.max(0, Math.min(100, (v - lo) / (hi - lo) * 100)).toFixed(1)}%`;
    return `<div class="tpFmt"><span class="fmt ${f}">${FMT[f]}</span>
      <div class="tpTrack" title="Best XI ${s.rating} · peers ${s.peer_min}–${s.peer_max}, average ${s.peer_avg}">
        <span class="tpRange" style="left:${x(s.peer_min)};width:calc(${x(s.peer_max)} - ${x(s.peer_min)})"></span>
        <span class="tpAvg" style="left:${x(s.peer_avg)}"></span><span class="tpMe" style="left:${x(s.rating)}"></span></div>
      <span class="tpRank"><b>${ORD(s.rank)}</b> of ${s.of}</span>
      <span class="tpIcc">${s.icc ? `ICC <b>#${s.icc.rank}</b>` : ""}</span></div>`;
  }).join("");
  const h = d.history, maxN = Math.max(1, ...h.seasons.map(s => s.w + s.l + s.d));
  const years = h.seasons.length ? h.seasons.map(s => { const n = s.w + s.l + s.d;
    return `<div class="tpYear"><span class="y">${s.year}</span><div class="tpWl" style="width:${(n / maxN * 100).toFixed(1)}%">
      <i class="w" style="flex:${s.w}"></i><i class="d" style="flex:${s.d}"></i><i class="l" style="flex:${s.l}"></i></div>
      <span class="r">${s.w}–${s.l}${s.d ? `–${s.d}` : ""}</span></div>`; }).join("")
    : `<div class="tpNone">No ball-by-ball record for this side in the real data.</div>`;
  const fam = Object.entries(h.by_format).filter(([, c]) => c.pct != null).map(([f, c]) => `<span class="chip">${FMT[f]} ${c.pct}%</span>`).join(" ");
  const titles = h.titles.length ? `<div class="tpTitles">${h.titles.slice(0, 8).map(x => `<span class="tpCup">🏆 ${esc(x.name)}${x.year ? ` ${x.year}` : ""}</span>`).join("")}
    ${h.titles.length > 8 ? `<span class="sub2">+${h.titles.length - 8} more</span>` : ""}</div>` : "";
  const rec = (p) => { const r = p.rec || {}; if (!r.m) return "no real record";
    const bat = r.runs ? `${r.runs} runs${r.avg != null ? ` @ ${(+r.avg).toFixed(1)}` : ""}` : "", bowl = r.bwk ? `${r.bwk} wkts${r.econ != null ? ` · econ ${(+r.econ).toFixed(1)}` : ""}` : "";
    return `${r.m} ${FMT[p.fmt]}s · ${[bat, bowl].filter(Boolean).join(" · ") || "–"}`; };
  const player = p => `<div class="tpPl"><span class="tpRt">${p.rating}</span><div class="tpPi"><b>${esc(p.name)}</b>${p.placeholder ? ` <span class="chip warn">stand-in</span>` : ""}
    <span class="sub2">${esc(p.role)} · ${p.age ?? "?"}${d.kind !== "national" ? ` · ${esc(p.nat)}` : ""} · ${rec(p)}</span></div></div>`;
  const mini = (title, rows, f) => rows.length ? `<div class="tpMini"><h5>${title}</h5>${rows.map(f).join("")}</div>` : "";
  const sq = d.squad;
  const tile = (k, v, s) => `<div class="tpTile"><span class="k">${k}</span><b>${v}</b>${s ? `<span class="s">${s}</span>` : ""}</div>`;
  const rk = o => o.share == null ? "level with the rest" : `${ORD(o.rank)} of ${o.of}`;
  const people = n => n >= 1e6 ? `${(n / 1e6).toFixed(n >= 1e7 ? 0 : 1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : `${n}`;
  return `<div class="tpBox">
    <div class="tpTop">${badge(d.id, d.name, "lg")}
      <div class="tpName"><h2>${esc(d.name)}</h2><div class="sub2">${kind} · ${esc(d.league)}${d.group && d.kind === "domestic" ? ` · ${esc(d.group)}` : ""}</div></div>
      <div class="tpDiff" style="--dc:${DIFF_C[df.level]}" title="Mostly how the squad compares with its peers, then money and fans.">
        <span class="k">Difficulty</span><div class="pips">${[1, 2, 3, 4, 5].map(i => `<i class="${i <= df.level ? "on" : ""}"></i>`).join("")}</div><b>${df.label}</b></div>
      <button class="ghost sm tpX" data-tp-close title="Back (Esc)">✕</button>
    </div>
    <div class="tpTiles">
      ${tile("Revenue", money(d.money.revenue), rk(d.money))}
      ${tile("Cash", money(d.money.cash), `wage budget ${money(d.money.wages)}`)}
      ${tile("Fans", people(d.fans.count || 0), rk(d.fans))}
      ${tile("Influence", Math.round(d.influence.value ?? 0), rk(d.influence))}
      ${tile("Real form", h.recent_pct != null ? h.recent_pct + "%" : "–", h.recent_n ? `won, ${h.recent_n} matches since ${d.date.season - 3}` : "no recent matches")}
    </div>
    <div class="tpCols">
      <div class="tpCol">
        <section><h4>Pros &amp; cons</h4><div class="tpPc"><ul>${pc(d.pros, "pro", "Nothing stands out.")}</ul><ul>${pc(d.cons, "con", "No obvious weaknesses.")}</ul></div></section>
        <section><h4>Squad strength <span class="sub2">best XI against ${d.kind === "franchise" ? "the league" : d.kind === "domestic" ? "the other clubs" : "the other national sides"}</span></h4>
          ${fmtRows}<div class="tpKey"><span><i class="me"></i>${esc(d.name)}</span><span><i class="avg"></i>average</span><span><i class="rng"></i>range of peers</span></div></section>
        <section><h4>History <span class="sub2">real results by year${h.first ? `, ball-by-ball since ${h.first}` : ""}</span></h4>
          ${titles}<div class="tpYears">${years}</div>${fam ? `<div class="tpFam"><span class="sub2">Win rate since ${d.date.season - 3}:</span> ${fam}</div>` : ""}</section>
      </div>
      <div class="tpCol">
        <section><h4>Key players</h4>${sq.stars.map(player).join("")}</section>
        ${mini("Rising talent", sq.young, player)}
        ${mini("Veterans", sq.veterans, p => `<div class="tpPl tpSm"><span class="tpRt">${p.rating}</span><div class="tpPi"><b>${esc(p.name)}</b> <span class="sub2">${p.age} · ${esc(p.role)}</span></div></div>`)}
        <section><h4>The year ahead</h4>${d.ahead.length ? d.ahead.map(a => `<div class="tpAhead"><span class="dt">${fmtDay(a.start).replace(/^\w+,? /, "")}</span>
          <div><b>${esc(a.name)}</b><span class="sub2">${esc(a.detail)}</span></div></div>`).join("") : `<div class="tpNone">Nothing scheduled yet.</div>`}</section>
      </div>
    </div>
    <div class="tpFoot"><button class="ghost" data-tp-close>← Back to teams</button>
      <button class="lnGo tpGo" id="tpStart"><span class="lnGoText"><span class="lnGoLabel">Start career</span><span class="lnGoSub">as manager of ${esc(d.name)}</span></span><span class="lnArrow">→</span></button></div>
  </div>`;
}
async function newGame(team, nm) {
  if (START.busy) return;
  startBusy(`<span class="spinner"></span> Setting up your game with <b>${esc(nm)}</b>: the first week's squads, signings and fixtures…`);
  try {
    const s = await api("/api/new", { team, seed: +$("#newSeed").value || 1, name: $("#newName").value.trim() });
    store.set("ui", {}); store.set("seen:" + s.slot, 0);
    location.hash = ""; location.reload();
  } catch (e) { startFree("Error: " + e.message); }
}

// ── playing days ────────────────────────────────────────────────────────────────────────────────────────────
const RUN = { stop: false, active: false };
const FLUSH = new Set();                   // pending lineup saves, written before the clock moves
const STOP_TEXT = { match_day: "Match day: your XI is ready to check.", squad_needed: "A squad needs picking.", tour_start: "A tour begins.",
  icc_event_start: "An ICC event begins.", league_start: "Your league begins.", season_review: "The season is over: the review is in your inbox.",
  ftp_published: "A new Future Tours Programme is out.", player_franchise_only: "A player has quit international cricket.",
  limit: "Half a season passed without anything for you.", stopped: "Stopped.",
  auction_open: "The auction is open.", draft_open: "The draft is open.", retention_window: "Retention window: choose who to keep before the deadline.",
  player_demand: "A player has named his terms for a new contract.", confidence_warning: "The board's confidence is low.",
  change_of_direction: "The board forces a change of direction.", debt_crisis: "Debt crisis.", objectives_set: "The board's priorities for the season are in.",
  proposal_open: "A rule change needs your vote.", tour_proposed: "Another board proposes a series.",
  objective_result: "The board's verdict on the season is in.", board_ultimatum: "Ultimatum: influence is below zero. You have a year.",
  ultimatum_final: "Final warning: the ultimatum runs out soon.", manager_sacked: "You have been sacked.",
  trade_offer: "Another side has offered you a trade." };
async function advance(until, opts = {}) {
  if (RUN.active) return toast("<b>Days are already being played.</b> Stop the run first, or carry on looking around.");
  if (ST.squad_due) return gotoSquadDue();
  if (matchDay() && !opts.playToday) return matchChoice();          // never past a match day without a choice
  await Promise.all([...FLUSH].map(f => f()));
  RUN.active = true; RUN.stop = false;
  SFX.ui("run");
  const bar = runBar(true);                         // the days pass in the background: the rest of the game stays open
  const from = CUR && CUR.seq;
  FEED.days = []; FEED.n = 0; feedButton();
  let days = 0, matches = 0, results = [], r = null, gate = null, first = true;
  try {
    for (;;) {                                     // one request = one day, so each day shows as it passes
      r = await lvPost("/api/advance", { until, play_today: first && !!opts.playToday });
      first = false;
      days += r.days; matches += r.matches; results = results.concat(r.my_results);
      ST.date = r.date; ST.next = r.next; ST.inbox_n = r.inbox_n; ST.squad_due = r.squad_due;
      ST.org = r.org; ST.room = r.room; ST.retention = r.retention; ST.pending = r.pending; ST.trades = r.trades; header();
      CACHE.clear();                               // views opened from now on show the new day
      feedAdd(r.date, r.played || []);
      bar.tick(r.date, days, matches);
      if (r.reason === "running") SFX.ui("day", { n: days });
      if (r.reason !== "running") break;
      if (RUN.stop) { r.reason = "stopped"; await api("/api/save", {}); break; }
    }
  } catch (e) {
    if (["match_choice", "squad_due", "market_room", "retentions"].includes(e.code)) gate = e.code;
    else toast(`<b>Error:</b> ${esc(e.message)}`);
  }
  runBar(false); RUN.active = false; feedButton(); if (FEED.open) feedDraw();
  CACHE.clear();
  const away = CUR && CUR.seq !== from && CUR.view !== "home";   // he went elsewhere while the days ran: leave him there
  if (r && r.reason === "manager_sacked") {          // a new side: everything keyed to the old one goes
    const old = ST.team.name;
    SFX.ui("lose");
    ST = await api("/api/status"); shell(); header(); go("home");
    modal(`<div class="ph">Sacked</div><h2 style="margin:0 0 6px">${esc(old)} have dismissed you</h2>
      <div class="sub2">Influence stayed below zero for the whole ultimatum. You take over <b>${esc(ST.team.name)}</b>, a smaller job.
      The new board starts with confidence ♥${Math.round(ST.org.confidence)}. Details are in your inbox.</div>
      <div class="mdFoot" style="margin-top:16px"><button class="go big" id="skOk">Start at ${esc(ST.team.name)}</button></div>`);
    $("#skOk").onclick = closeModal;
    return;
  }
  if (gate === "market_room" || (r && (r.reason === "auction_open" || r.reason === "draft_open"))) {
    SFX.ui("alert");
    if (away) return toast(`<b>The market room is open.</b> <a data-nav="room">Go to the room</a> to bid, pass or let the AI finish.`, 8000);
    toast("<b>The market room is open.</b> Bid, pass or let the AI finish.");
    return go("room");
  }
  if (gate === "retentions" || (r && r.reason === "retention_window")) {
    SFX.ui("alert");
    if (away) return toast(`<b>Retentions are due.</b> <a data-nav="retentions">Choose who to keep</a> before you carry on.`, 8000);
    toast(gate ? "<b>Retention deadline.</b> Submit your retentions to continue." : "<b>The retention window is open.</b> Untick anyone you want to release.");
    return go("retentions");
  }
  if (gate === "squad_due" || ST.squad_due) {
    if (results.length) fullTime(results, `${days} day${days !== 1 ? "s" : ""} · ${matches} matches around the world`);
    if (away && ST.squad_due) return toast(`<b>The selectors need your ${FMT[ST.squad_due.format]} squad for ${esc(ST.squad_due.comp_name)}.</b> <a data-act="squadDue">Pick it</a> to carry on.`, 8000);
    return gotoSquadDue();
  }
  if (gate === "match_choice" || (r && r.reason === "match_day" && !results.length)) {
    if (away) refresh(); else if (CUR.view !== "home") go("home"); else refresh();
    return matchChoice();
  }
  if (!away && r && (r.reason === "match_day" || results.length)) { if (CUR.view === "home") refresh(); else go("home"); }
  else refresh();
  const span = `${days} day${days !== 1 ? "s" : ""} · ${matches} matches around the world`;
  if (results.length) fullTime(results, span);
  else if (r && r.reason !== "day") toast(`<b>${esc(STOP_TEXT[r.reason] || r.reason)}</b> <span class="muted">${span}</span>`);
  else if (r) toast(`<span class="muted">${fmtDay(r.date)} · ${r.matches} matches played yesterday</span>`, 2500);
}
function runBar(on) {             // the strip under the header while days are played; the page stays usable
  const el = $("#runbar"), stop = $("#stopBtn");
  document.body.classList.toggle("running", on);
  el.classList.toggle("hidden", !on);
  if (!on) return;
  $("#runDate").textContent = fmtDow(ST.date); $("#runDays").textContent = 0; $("#runMatches").textContent = 0;
  stop.disabled = false; stop.lastChild.textContent = "Stop";
  stop.onclick = () => { RUN.stop = true; stop.disabled = true; stop.lastChild.textContent = "Stopping…"; };
  return { tick: (d, days, n) => {
    const x = $("#runDate"); x.textContent = fmtDow(d); x.classList.remove("tick"); void x.offsetWidth; x.classList.add("tick");
    $("#runDays").textContent = days; $("#runMatches").textContent = n;
  } };
}
// Results as they come in: every match of each day played in the current (or last) run, newest day first.
const FEED = { days: [], n: 0, open: false, mine: false };
function feedAdd(date, fs) {
  if (!fs.length) return;
  FEED.days.unshift({ date, fs }); FEED.n += fs.length;
  while (FEED.days.length > 60) FEED.n -= FEED.days.pop().fs.length;
  feedButton(); if (FEED.open) feedDraw();
}
function feedButton() {
  const b = $("#feedBtn");
  b.classList.toggle("hidden", !FEED.n && !RUN.active);
  b.classList.toggle("live", RUN.active);
  b.innerHTML = `${RUN.active ? `<span class="pulse"></span>` : ""}Results <b>${FEED.n}</b>`;
}
function feedToggle(on = !FEED.open) {
  FEED.open = on; $("#feed").classList.toggle("hidden", !on);
  if (on) feedDraw();
}
function feedDraw() {
  const me = ST.team.id, el = $("#feed"), mine = ST.team.competitions || [];
  const days = FEED.days.map(d => ({ date: d.date, fs: FEED.mine ? d.fs.filter(f => f.mine || mine.includes(f.comp)) : d.fs })).filter(d => d.fs.length);
  const body = el.querySelector(".feedBody"), y = body ? body.scrollTop : 0;
  el.innerHTML = `<div class="feedHead"><b>Results</b><span class="muted">${RUN.active ? "coming in as the days are played" : "from the last run"}</span>
      <label class="chk"><input type="checkbox" id="feedMine" ${FEED.mine ? "checked" : ""}> My competitions</label>
      <button class="iconBtn" id="feedClose" title="Close"><svg viewBox="0 0 24 24"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg></button></div>
    <div class="feedBody">${days.map(d => `<div class="feedDay">${fmtDow(d.date)} · ${d.fs.length} match${d.fs.length !== 1 ? "es" : ""}</div>
      ${d.fs.slice().sort((a, b) => b.mine - a.mine).map(f => fxRow(f, me)).join("")}`).join("") ||
      `<div class="empty">${RUN.active ? "No results yet." : "Nothing played."}</div>`}</div>`;
  el.querySelector(".feedBody").scrollTop = y;
  $("#feedClose").onclick = () => feedToggle(false);
  $("#feedMine").onchange = e => { FEED.mine = e.target.checked; feedDraw(); };
  $$("[data-match]", el).forEach(a => a.addEventListener("click", () => feedToggle(false)));
}
function gotoSquadDue() {
  const d = ST.squad_due;
  if (!d) return;
  if (!(CUR.view === "squad" && (UI.squad || {}).fmt === d.format)) go("squad", { fmt: d.format });
  toast(`<b>The selectors need your ${FMT[d.format]} squad for ${esc(d.comp_name)}.</b> Pick it and confirm it to carry on.`, 6000);
}
async function matchChoice() {
  CACHE.clear();
  const T = await api("/api/today");
  if (!T.games.length) return;
  const g = T.games[0], f = g.fixture;
  if (g.live) return openLive(f.id);
  modal(`<div class="ph">Match day</div><h2 style="margin:0 0 4px">${esc(f.home_name)} v ${esc(f.away_name)}</h2>
    <div class="sub2">${FMT[g.format]} · ${esc(f.comp_name)} · ${esc(f.stage)}${T.games.length > 1 ? ` · and ${T.games.length - 1} more of your matches today` : ""}</div>
    <div class="choiceBtns"><button class="go big" id="mcXi">Pick the XI ${icon("arrow")}</button>
      <button class="go big" id="mcCap">Play as captain</button>
      <button class="ghost" id="mcSim">Simulate match…</button></div>
    <div class="sub2">As captain you call the toss, the bowling, each batter's aggression and who comes in at each wicket${g.format === "test" ? ", and in a multi-day match the declarations, the new ball and the follow-on" : ""}. Simulate plays it at once with your saved XI and order, after you confirm the XI.</div>`);
  $("#mcSim").onclick = () => confirmSim();
  $("#mcCap").onclick = e => startCaptain(f.id, e.currentTarget);
  $("#mcXi").onclick = () => { closeModal(); go("xi", { fixture: f.id }); };
}
// Player of the match: Impact (CVAP) in limited overs, his runs and wickets in multi-day cricket.
const potmLine = pm => pm.cvap != null ? `${pm.cvap > 0 ? "+" : ""}${pm.cvap.toFixed(1)} Impact` : [pm.runs && `${pm.runs} runs`, pm.wkts && `${pm.wkts} wkts`].filter(Boolean).join(", ");
const potmMini = pm => pm ? `<div class="mini"><div class="k">Player of the match</div><a class="pname" data-player="${pm.id}">${esc(pm.name)}</a>
        <div class="sub2">${potmLine(pm)}</div></div>` : "";
const cvCell = v => v == null ? `<span class="dash">–</span>` : `<span class="dv ${v > 0 ? "pos" : v < 0 ? "neg" : ""}">${v > 0 ? "+" : ""}${v.toFixed(1)}</span>`;
const mfCell = (v, notOut) => v == null ? `<span class="dash">–</span>` : `<span class="dv ${v >= 1.05 ? "pos" : v <= 0.95 ? "neg" : ""}">${v.toFixed(2)}${notOut ? "*" : ""}</span>`;
function fullTime(results, span) {
  const me = ST.team.id, last = results.at(-1), rr = last.result;
  const verdict = rr.type === "abandoned" ? ["draw", "Abandoned"] : rr.winner === me ? ["win", "Victory"] : rr.winner ? ["loss", "Defeat"] : rr.type === "draw" ? ["draw", "Drawn"] : ["draw", "Tied"];
  SFX.ui(verdict[0] === "loss" ? "lose" : verdict[0], { fmt: last.format || last.fmt });
  const perf = f => f.result.top_bat ? `<div class="ftPerf">
      <div class="mini"><div class="k">Top score</div><a class="pname" data-player="${f.result.top_bat.id}">${esc(f.result.top_bat.name)}</a>
        <div class="sub2">${f.result.top_bat.runs}${f.result.top_bat.out ? "" : "*"} (${f.result.top_bat.balls})</div></div>
      <div class="mini"><div class="k">Best bowling</div><a class="pname" data-player="${f.result.top_bowl.id}">${esc(f.result.top_bowl.name)}</a>
        <div class="sub2">${f.result.top_bowl.wkts}/${f.result.top_bowl.runs}</div></div>${potmMini(f.result.potm)}</div>` : "";
  modal(`<div class="ft"><div class="ph" style="justify-content:center">Full time</div><div class="verdict ${verdict[0]}">${verdict[1]}</div>
      <div class="muted">${esc(rr.text)}</div></div>
    ${results.slice().reverse().map(f => `<div class="ftCard">${fxRow(f, me)}${perf(f)}
      ${f.result && f.result.type !== "abandoned" ? `<div class="choiceBtns"><button class="go" data-ftreview="${f.id}">Full scorecard and charts ${icon("play")}</button></div>` : ""}</div>`).join("")}
    <p class="note" style="text-align:center">${span}</p>`);
  $$("[data-ftreview]").forEach(b => b.onclick = e => { e.stopPropagation(); closeModal(); openLive(b.dataset.ftreview, null, true); });
}

// ── shared pieces ───────────────────────────────────────────────────────────────────────────────────────────
function fxRow(f, me) {
  const r = f.result, d = realDate(f.date), sc = {};
  if (r) r.scores.forEach(s => sc[s.team] = sc[s.team] ? sc[s.team] + " & " + s.text : s.text);
  const st = t => r && r.winner ? (r.winner === t ? "won" : "lost") : "";
  const cls = r && f.mine && me ? (r.winner === me ? "win" : r.winner ? "loss" : "") : "";
  const letter = r && f.mine && me ? (r.type === "abandoned" ? "A" : r.winner === me ? "W" : r.winner ? "L" : r.type === "draw" ? "D" : "T") : null;
  return `<div class="fx ${cls}" data-match="${f.id}">
    <div class="fxDate"><b>${d.getUTCDate()}</b><span>${MON[d.getUTCMonth()]}</span></div>
    <div class="fxTeams">
      <div class="ln ${st(f.home)}">${badge(f.home, f.home_name, "sm")}<span class="nm">${esc(f.home_name)}</span><span class="sc">${esc(sc[f.home] || "")}</span></div>
      <div class="ln ${st(f.away)}">${badge(f.away, f.away_name, "sm")}<span class="nm">${esc(f.away_name)}</span><span class="sc">${esc(sc[f.away] || "")}</span></div>
      ${r ? `<div class="fxRes">${esc(r.text)}</div>` : ""}
      <div class="fxMeta">${fmtTag(f.fmt)}<span>${esc(f.comp_name)} · ${esc(f.stage)}</span></div>
    </div>
    <div class="fxSide">${r ? `${letter ? `<span class="fr ${letter}">${letter}</span>` : ""}`
      : `<span class="txt muted">${fmtDow(f.date)}</span>${f.days > 1 ? `<span class="sub2">${f.days} days</span>` : ""}`}</div>
  </div>`;
}
function fxList(fs, me, empty = "Nothing here yet.", group = false) {
  if (!fs.length) return `<div class="empty">${empty}</div>`;
  if (!group) return fs.map(f => fxRow(f, me)).join("");
  let last = null, out = "";
  for (const f of fs) {
    const k = fmtDay(f.date);
    if (k !== last) { out += `<div class="dayHead">${k}</div>`; last = k; }
    out += fxRow(f, me);
  }
  return out;
}
const COND = [   // pitch reading: ratio > 1 helps that side
  ["Pace", c => c.pace_wkt / c.pace_econ], ["Spin", c => c.spin_wkt / c.spin_econ],
  ["Batting", c => ((c.pace_econ + c.spin_econ) / 2) / ((c.pace_wkt + c.spin_wkt) / 2)],
  ["New ball", c => c.new_ball_pace], ["Wear", c => c.wear_spin]];
const groundChip = f => f.venue_name ? `<a class="chip" data-nav="stadium" data-params='${esc(JSON.stringify({ venue: f.venue }))}' title="${esc(f.country || "")}">${icon("pin")}${esc(f.venue_name)}</a>`
  : f.country ? `<span class="chip">${icon("pin")}${esc(f.country)}</span>` : "";
function condNote(c) {   // where a ground's typical profile comes from
  if (!c.venue_name) return "The country's usual profile; the pitch on the day falls somewhere in the shaded range, revealed at the toss.";
  return (c.balls ? `${esc(c.venue_name)}'s usual profile, learned from ${c.balls.toLocaleString()} balls there (pulled towards ${esc(c.country)}'s where the data is thin)`
    : `No data for ${esc(c.venue_name)} yet: it plays like a typical pitch in ${esc(c.country || "its country")}`)
    + (c.works ? ", with the work done on it" : "") + ". The pitch on the day falls somewhere in the shaded range, revealed at the toss.";
}
function condVerdict(c) {
  const v = Object.fromEntries(COND.map(([k, f]) => [k, f(c)]));
  const best = Object.entries(v).filter(([k]) => ["Pace", "Spin", "Batting"].includes(k)).sort((a, b) => b[1] - a[1])[0];
  if (best[1] < 1.04) return "Balanced";
  return { Pace: "Helps seam", Spin: "Helps spin", Batting: "Good for batting" }[best[0]];
}
function condSpan(c, f) {   // lowest and highest a reading can be over the pitch's range (each factor at either end)
  const keys = Object.keys(c.range || {});
  let lo = Infinity, hi = -Infinity;
  for (let m = 0; m < 1 << keys.length; m++) {
    const q = Object.assign({}, c);
    keys.forEach((k, i) => q[k] = c.range[k][(m >> i) & 1]);
    const v = f(q); lo = Math.min(lo, v); hi = Math.max(hi, v);
  }
  return [lo, hi];
}
const sgnPct = d => `${d >= 0 ? "+" : "−"}${Math.abs(Math.round(d * 100))}%`;
function condBlock(c, withRange) {   // withRange: shade the range a pitch at this ground can be (c.range)
  const pos = d => Math.max(0, Math.min(100, 50 + d * 250));
  return COND.filter(([k]) => !(c.limited && (k === "New ball" || k === "Wear"))).map(([k, f]) => {
    const d = f(c) - 1, w = Math.min(50, Math.abs(d) * 250);
    const sp = withRange && c.range ? condSpan(c, f).map(x => x - 1) : null;
    return `<div class="cond" ${sp ? `title="${k}: ${sgnPct(sp[0])} to ${sgnPct(sp[1])} on the day"` : ""}><span class="lab">${k}</span><span class="track">
      ${sp ? `<b class="rng" style="left:${pos(sp[0])}%;width:${pos(sp[1]) - pos(sp[0])}%"></b>` : ""}<i style="${d >= 0 ? `left:50%` : `right:50%`};width:${w}%;background:${d >= 0 ? "var(--cyan)" : "var(--warn)"}"></i></span>
      <span class="val">${sgnPct(d)}</span></div>`;
  }).join("") + (withRange && c.range ? `<div class="sub2 condKey">${c.kind === "actual" ? "Bar: this pitch. Shaded: the range a pitch there can be" : "Bar: the middle of this ground's range. Shaded: how far the pitch on the day can be either side"} (hover for the numbers).</div>` : "");
}
function courseBlock(cs, title) {   // how the pitch is expected to play through the match (app.py pitch_course)
  if (!cs || !cs.rows || !cs.rows.length) return "";
  const cell = v => `<td class="num" style="color:${v >= 3 ? "var(--cyan)" : v <= -3 ? "var(--warn)" : "var(--ink2)"}">${v > 0 ? "+" : ""}${v}%</td>`;
  return `<div class="sub2" style="margin:12px 0 6px">${title || "Through the match"}</div>
    <table class="t course"><thead><tr><th></th><th class="num">Seam</th><th class="num">Spin</th><th class="num">Scoring</th></tr></thead><tbody>
    ${cs.rows.map(r => `<tr><td>${esc(r.label)}</td>${cell(r.seam)}${cell(r.spin)}${cell(r.scoring)}</tr>`).join("")}</tbody></table>
    ${cs.words.map(x => `<div class="sub2">${esc(x)}.</div>`).join("")}`;
}
// rain per day (engine/weather.py report levels): forecast dry / low / possible / likely; played none / delay / light / lost / washout
const RAIN_LVL = { dry: ["", "sun"], low: ["", "cloud"], possible: ["warn", "rain"], likely: ["bad", "rain"],
  none: ["", "sun"], delay: ["", "cloud"], light: ["warn", "cloud"], lost: ["warn", "rain"], washout: ["bad", "rain"] };
function weatherBlock(rows, title) {   // the weather day by day (engine/weather.py report)
  if (!rows || !rows.length) return "";
  const fx = r => [r.swing >= 3 ? `new ball swings +${r.swing}%` : "",
    r.heat >= 5 ? `heat: players tire ${r.heat}% faster` : r.heat <= -5 ? `cool: players tire ${-r.heat}% slower` : ""].filter(Boolean).join(" · ");
  return `<div class="sub2" style="margin:12px 0 6px">${title || "Weather"}</div>` + rows.map(r => {
    const [cls, ic] = RAIN_LVL[r.level] || ["", "cloud"], f = fx(r);
    return `<div class="wxDay"><div class="wxRow"><span>${rows.length > 1 ? `<b>Day ${r.day}</b> · ` : ""}${esc(r.text)}</span>
      <span class="chip ${cls}">${icon(ic, "wxIcon")}${esc(r.rain)}</span></div>
      ${f ? `<div class="sub2" title="Swing: help for the quicks with a new ball from cloud and humid air. Heat: how much faster players tire.">${f}</div>` : ""}</div>`;
  }).join("");
}
function rainBanner(notes) {   // what the weather has done to this match (live.py rain_notes)
  return notes && notes.length ? `<div class="rainNote">${icon("rain", "wxIcon")}<div>${notes.map(n => `<div>${esc(n)}</div>`).join("")}</div></div>` : "";
}
function previewMinis(pv, myName) {
  if (!pv || !pv.opp) return pv && pv.conditions ? `<div class="mini"><div class="k">Conditions</div>${condBlock(pv.conditions, pv.conditions.kind === "typical")}${courseBlock(pv.conditions.course, pv.conditions.kind === "typical" ? "Expected through the match" : "Through the match")}</div>` : "";
  const h = pv.h2h, tot = Math.max(1, h.played), c = pv.conditions;
  return `<div class="mini"><div class="k">Form · ${FMT[pv.format]}</div>
      <div class="row2"><span>${esc(myName)}</span>${formStrip(pv.form)}</div>
      <div class="row2"><span>${esc(pv.opp_name)}</span>${formStrip(pv.opp_form)}</div></div>
    <div class="mini"><div class="k">Head to head · ${FMT[pv.format]} <span>${h.played} played</span></div>
      ${h.played ? `<div class="h2hBar"><i style="width:${100 * h.won / tot}%;background:var(--good)"></i><i style="width:${100 * h.drawn / tot}%;background:var(--draw)"></i><i style="width:${100 * h.lost / tot}%;background:var(--bad)"></i></div>
      <div class="row2"><span><b>${h.won}</b> won</span><span><b>${h.drawn}</b> drawn</span><span><b>${h.lost}</b> lost</span></div>` : `<div class="sub2" style="margin-top:6px">First meeting in this game.</div>`}</div>
    <div class="mini"><div class="k">Conditions <span>${c.kind === "typical" ? "expected" : "pitch"}${c.venue_name ? " · " + esc(c.venue_name) : c.country ? " · " + esc(c.country) : ""}</span></div>
      <div class="sub2" style="margin:-3px 0 8px;color:var(--ink)">${condVerdict(c)}${c.venue_name && c.country_profile ? ` <span class="faint">· ${esc(c.country)}: ${condVerdict(c.country_profile).toLowerCase()}</span>` : ""}</div>${condBlock(c, c.kind === "typical")}
      ${courseBlock(c.course, c.kind === "typical" ? "Expected through the match" : "Through the match")}${weatherBlock(c.weather, "Forecast")}</div>
    <div class="mini"><div class="k">Their key players</div>${pv.threats.map(t => `<div class="threat"><span class="tInfo"><a class="pname" data-player="${t.id}">${esc(t.name)}</a>
      <span class="pcRec">${t.rec && t.rec.m ? `${FMT[pv.format]} ${recLine(t.rec)}` : esc(t.role)}</span></span>${R(t.bat)}${t.bowl >= 30 ? R(t.bowl) : ""}</div>`).join("") || `<div class="sub2">Unknown</div>`}</div>`;
}
function sortHead(cols, S, onSort) {   // cols: [key, label, cls]; S: {sort, dir}
  return `<thead><tr>${cols.map(([k, l, c = ""]) => `<th class="${c} ${k ? "sort" : ""} ${k && S.sort === k ? "sorted" + (S.dir > 0 ? " asc" : "") : ""}" ${k ? `data-sort="${k}"` : ""}>${l}</th>`).join("")}</tr></thead>`;
}
function bindSort(root, S, redraw, defaultsDir = {}) {
  $$("th[data-sort]", root).forEach(th => th.onclick = () => {
    const k = th.dataset.sort;
    if (S.sort === k) S.dir = -S.dir; else { S.sort = k; S.dir = defaultsDir[k] || -1; }
    saveUI(); redraw();
  });
}
const cmp = (a, b) => (a == null) - (b == null) || (typeof a === "string" ? a.localeCompare(b) : a - b);
function seg(id, opts, cur) { return `<div class="seg" id="${id}">${opts.map(([k, l]) => `<button data-v="${k}" class="${k === cur ? "on" : ""}">${l}</button>`).join("")}</div>`; }
function bindSeg(id, fn) { $$(`#${id} button`).forEach(b => b.onclick = () => { $$(`#${id} button`).forEach(x => x.classList.toggle("on", x === b)); fn(b.dataset.v); }); }

// favourites (saved with the game) and the quick player card shown beside the squad and XI pickers
const starBtn = x => `<button class="star noNav ${x.fav ? "on" : ""}" data-fav="${x.id}" title="${x.fav ? "Remove from favourites" : "Add to favourites"}">${x.fav ? "★" : "☆"}</button>`;
function bindFav(root, byPlayer, redraw) {
  $$("[data-fav]", root).forEach(b => b.onclick = async e => {
    e.preventDefault(); e.stopPropagation();
    const x = byPlayer[b.dataset.fav]; if (!x) return;
    x.fav = !x.fav; redraw();
    try { await api("/api/favourite", { id: x.id, on: x.fav }); } catch (err) { x.fav = !x.fav; redraw(); }
  });
}
function playerCard(x, bowlFirst = false) {
  if (!x) return `<div class="sub2">Click a player to see his ratings and this season.</div>`;
  const rs = x.ratings || {}, col = keys => keys.filter(k => k in rs)
    .map(k => `<div class="rrow"><span>${ATTR[k] || k}</span>${R(rs[k], (x.conf || {})[k])}</div>`).join("");
  const cols = (bowlFirst ? [BOWL, BAT] : [BAT, BOWL]).map(col).filter(Boolean);
  const ratings = cols.map(c => `<div>${c}</div>`).join("");
  const season = x.season ? (x.season.inns ? `${x.season.inns} inns · ${x.season.runs} runs · ${x.season.bwk || 0} wkts` : "No innings this season.") : "";
  return `<div class="pcName"><a class="pname" data-player="${x.id}">${esc(x.name)}</a>${x.keeper ? ` <span class="wk">WK</span>` : ""}${starBtn(x)}</div>
    <div class="sub2">${esc(x.role)}${x.style ? " · " + esc(x.style) : ""}</div>
    <div class="sub2">${x.age ?? "?"} years · ${esc(x.nat || "")}</div>
    ${x.rec && x.rec.m ? `<div class="pcRec">${recLine(x.rec)}</div>` : ""}
    <div class="pcLine">${x.bat_conf != null || x.bat ? `<span>Bat ${batR(x)}</span>` : ""}${x.bowl_r >= 20 || TIER_N[x.tier] ? `<span>Bowl ${bowlR(x)}</span>` : ""}</div>
    ${season ? `<div class="sub2">This season: ${season}</div>` : ""}
    <div class="pcRatings${cols.length > 1 ? " two" : ""}">${ratings}</div>`;
}

// ═══ HOME ════════════════════════════════════════════════════════════════════════════════════════════════════
VIEWS.home = { fn: home };
async function home(_, tk) {
  const [P, T] = await Promise.all([api("/api/portal"), api("/api/today")]);
  if (stale(tk)) return;
  crumbs(["Home"]);
  const me = P.team.id, games = T.games, HS = vstate("home", { fmt: "t20" });
  const unread = Math.max(0, (ST.inbox_n || 0) - store.get(seenKey(), 0));
  const todo = [];
  if (games.length) todo.push(`<div class="todo urgent" data-nav="xi" data-params='${esc(JSON.stringify({ fixture: games[0].fixture.id }))}'><span class="ic">${icon("ball")}</span><span class="tx"><b>Match day</b>Pick your XI, then play.</span><span class="arr">${icon("arrow")}</span></div>`);
  for (const s of P.squads || []) if (s.days <= 28) todo.push(`<div class="todo ${s.days <= 7 ? "urgent" : ""}" data-nav="squad" data-params='{"fmt":"${s.format}"}'>
      <span class="ic">${icon("squad")}</span><span class="tx"><b>${FMT[s.format]} squad · ${esc(s.comp_name)}</b>Starts ${inDays(s.days)} · ${s.n} picked</span><span class="arr">${icon("arrow")}</span></div>`);
  if (unread) todo.push(`<div class="todo" data-nav="inbox"><span class="ic">${icon("inbox")}</span><span class="tx"><b>${unread} new message${unread > 1 ? "s" : ""}</b>Results, squads and news</span><span class="arr">${icon("arrow")}</span></div>`);
  const pulseHtml = () => {
    const bf = P.by_format[HS.fmt], rec = bf.record || {};
    return `<section class="panel pad" id="pulseSec"><div class="ph">Season ${P.date.season} <span class="right">${seg("homeFmt", FMTS.map(f => [f, FMT[f]]), HS.fmt)}</span></div>
      <div class="kpis"><div class="kpi"><div class="k">Won</div><div class="v" style="color:var(--good)">${rec.W || 0}</div></div>
        <div class="kpi"><div class="k">Lost</div><div class="v" style="color:var(--bad)">${rec.L || 0}</div></div>
        <div class="kpi"><div class="k">Drawn</div><div class="v">${(rec.D || 0) + (rec.T || 0)}</div></div></div>
      <div class="row2" style="display:flex;justify-content:space-between;align-items:center;margin-top:12px"><span class="sub2">Last six</span>${formStrip(bf.form, 6)}</div></section>`;
  };
  const todoP = `<section class="panel pad"><div class="ph">To do</div>${todo.join("") || `<div class="empty" style="padding:8px 0">Nothing needs you right now. Press <b>Continue</b> to move the world on.</div>`}</section>`;
  const tables = P.tables.map(t => `<div style="margin-bottom:14px"><div class="tableName"><a data-nav="comps" data-params='{"source":"${esc(t.source)}"}'>${esc(t.name)}</a>
      <span class="pos">${t.position ? `${t.position}<span class="muted">/${t.of}</span>` : "–"}</span></div>
    <table class="t miniTable"><thead><tr><th>#</th><th>Team</th><th class="num">P</th><th class="num">W</th><th class="num">L</th><th class="num">Pts</th><th class="num">NRR</th></tr></thead><tbody>
    ${t.rows.map((r, i) => `${i && r.pos - t.rows[i - 1].pos > 1 ? `<tr><td colspan="7" class="faint" style="text-align:center;padding:2px">⋯</td></tr>` : ""}<tr class="${r.team === me ? "mine" : ""}"><td class="rank">${r.pos}</td>
      <td>${badge(r.team, r.name, "sm")} ${esc(r.name)}</td><td class="num">${r.p}</td><td class="num">${r.w}</td><td class="num">${r.l}</td><td class="num"><b>${r.pts}</b></td><td class="num">${r.nrr.toFixed(2)}</td></tr>`).join("")}
    </tbody></table></div>`).join("");
  const ld = (rows, unit) => rows.length ? rows.map((r, i) => `<div class="leader"><span class="rank">${i + 1}</span><span><a class="pname" data-player="${r.id}">${esc(r.name)}</a> <span class="sub2">${r.m} m · ${unit === "runs" ? `avg ${r.avg ?? "–"} · SR ${r.sr ?? "–"}` : `avg ${r.bavg ?? "–"} · econ ${r.econ ?? "–"}`}</span></span><span class="v">${r.v}<span class="sub2"> ${unit}</span></span></div>`).join("") : `<div class="sub2">No matches yet.</div>`;
  const leadersHtml = () => {
    const L = P.by_format[HS.fmt].leaders;
    return `<section class="panel pad" id="leadSec"><div class="ph">Team leaders · ${P.date.season} · ${FMT[HS.fmt]}</div><div class="sub2" style="margin-bottom:4px">Runs</div>${ld(L.runs, "runs")}
      <div class="sub2" style="margin:10px 0 4px">Wickets</div>${ld(L.wkts, "wkts")}</section>`;
  };
  const nt = P.next_tour;
  const sidePanel = ST.team.kind === "national"
    ? (nt ? `<section class="panel pad"><div class="ph">Next tour</div><div class="pname" style="font-size:15px">${esc(nt.name)}</div>
        <div class="sub2">${fmtDay(nt.start)} · ${nt.weeks} weeks</div><div style="display:flex;gap:6px;margin:10px 0">${nt.series.map(s => `<span class="chip">${s.matches} × ${fmtTag(s.format)}</span>`).join("")}</div>
        <button class="sm" data-nav="squad">Review squads</button></section>` : "")
    : `<section class="panel pad"><div class="ph">Away this week <span class="more muted">${P.away.length}</span></div>${P.away.length ? P.away.slice(0, 10).map(a =>
        `<div class="threat"><a class="pname" data-player="${a.id}">${esc(a.name)}</a><span class="chip warn">${esc(a.why)}</span></div>`).join("") + (P.away.length > 10 ? `<div class="sub2" style="margin-top:6px">+${P.away.length - 10} more</div>` : "")
      : `<div class="sub2">Everyone is available.</div>`}</section>`;
  const inbox = P.inbox.slice(0, 6);
  // the lower panels sit in three column stacks, so a short panel leaves no hole beside a long one
  const comingP = `<section class="panel pad"><div class="ph">Coming up <a class="more" data-nav="results" data-params='{"status":"scheduled"}'>All fixtures</a></div>${fxList(P.upcoming.slice(0, 5), me, "No fixtures scheduled yet.")}</section>`;
  const recentP = `<section class="panel pad"><div class="ph">Recent results <a class="more" data-nav="results">All results</a></div>${fxList(P.recent.slice(0, 5), me, "No matches played yet.")}</section>`;
  const tablesP = `<section class="panel pad"><div class="ph">Standings</div>${tables || `<div class="sub2">No league or domestic table this season yet.</div>`}</section>`;
  const inboxP = `<section class="panel pad"><div class="ph">Inbox <a class="more" data-nav="inbox">Open inbox</a></div>${inbox.map(m => inboxItem(m, false)).join("") || `<div class="sub2">Nothing yet.</div>`}</section>`;
  const col = (...ps) => `<div class="s4 stack">${ps.join("")}</div>`;
  $("#view").innerHTML = `<div class="grid home">
    ${games.length
      ? `<section class="panel pad matchDay s12" id="matchDay"></section>${col(todoP, comingP, leadersHtml())}${col(pulseHtml(), recentP)}${col(sidePanel, tablesP, inboxP)}`
      : `<section class="panel hero s8">${heroHtml(T, P)}</section>${col(todoP, pulseHtml(), sidePanel)}${col(comingP, leadersHtml())}${col(recentP)}${col(tablesP, inboxP)}`}
  </div>`;
  const bindFmt = () => bindSeg("homeFmt", f => {
    HS.fmt = f; saveUI();
    $("#pulseSec").outerHTML = pulseHtml(); $("#leadSec").outerHTML = leadersHtml(); bindFmt();
  });
  bindFmt();
  if (games.length) matchDayPanel(T, me);
}
function heroHtml(T, P) {
  const n = T.next, pv = T.next_preview, days = T.days_to_next;
  if (!n) return `<div class="ph">Next match</div><div class="matchup"><div></div><div class="vs"><div class="big">—</div><div class="lbl">no fixture yet</div></div><div></div></div>
    <p class="note" style="text-align:center">Domestic and league fixtures are added as their season approaches; tours come from the published FTP.</p>
    <div class="mdFoot" style="justify-content:center"><button class="go big" data-act="continue">Continue ${icon("play")}</button><button class="ghost" data-act="day">Next day</button></div>`;
  const me = P.team.id, side = (t, nm) => `${badge(t, nm, "lg")}<div><div class="tname">${esc(nm)}</div><div class="tsub">${t === me ? "Your side" : ""}${t === n.home ? (t === me ? " · home" : "Home") : (t === me ? " · away" : "Away")}</div></div>`;
  return `<div class="heroTop"><span class="ph" style="margin:0">Next match</span>${fmtTag(n.fmt)}<span class="chip">${esc(n.comp_name)}</span><span class="chip">${esc(n.stage)}</span>
      ${groundChip(n)}<span class="when">${fmtDay(n.date)}${n.days > 1 ? ` · ${n.days} days` : ""}</span></div>
    <div class="matchup"><div class="side1">${side(n.home, n.home_name)}</div>
      <div class="vs ${days === 0 ? "today" : ""}"><div class="big">${days === 0 ? "Today" : days}</div><div class="lbl">${days === 0 ? "match day" : days === 1 ? "day to go" : "days to go"}</div></div>
      <div class="side2">${side(n.away, n.away_name)}</div></div>
    <div class="heroGrid">${previewMinis(pv, P.team.name)}</div>
    <div class="mdFoot"><button class="go big" data-act="continue">Continue to match day ${icon("play")}</button><button class="ghost" data-act="day">Next day</button>
      <a data-match="${n.id}" class="linkBtn">Match centre →</a></div>`;
}

// ── match day: a summary on Home; the XI is picked on its own page (VIEWS.xi) ─────────────────────────────────
const flushLineups = () => Promise.all([...FLUSH].map(f => f()));
// who would play, in order, with the slot notes: auto-filled, standing in for an unavailable pick
function xiPlaying(g) {
  const by = Object.fromEntries(g.candidates.map(p => [p.id, p]));
  return g.playing.map((id, i) => {
    const s = g.slots[i] || {}, p = by[id], pick = s.id && by[s.id];
    return p && { p, i, keeper: !!s.keeper, auto: !s.id, standIn: pick && pick.id !== id ? pick : null };
  }).filter(Boolean);
}
// the side's shape (who would actually play): bowling options, pace and spin, the keeper, batting and attack
function xiBalanceHtml(slots, playing, byId, format) {
  const xi = playing.map(x => byId[x]).filter(Boolean);
  const n = t => xi.filter(p => p.tier === t).length, nf = n("front"), ns = n("secondary"), np = n("part");
  const bowlers = xi.filter(p => TIER_N[p.tier] >= 2);
  const pace = bowlers.filter(p => p.bowl === "pace").length, spin = bowlers.filter(p => p.bowl === "spin").length;
  const test = format === "test", short = nf < (test ? 4 : 3) || nf + ns + np < (test ? 5 : 6);
  const gk = slots.findIndex(s => s.keeper), kp = gk >= 0 ? byId[playing[gk]] : null;
  const avg = a => a.length ? Math.round(a.reduce((x, y) => x + y, 0) / a.length) : 0;
  const top6 = avg(xi.slice(0, 6).map((p, i) => p.fit.batter ? p.fit.batter[i] : p.bat));
  const attack = avg([...xi].sort((a, b) => b.bowl_r - a.bowl_r).slice(0, 5).map(p => p.bowl_r));
  return `<span class="chip ${xi.length < 11 ? "bad" : ""}">${xi.length}/11 picked</span>
    <span class="chip ${short ? "warn" : "good"}" title="Front-line, secondary and part-time bowlers in the XI">${nf} front-line · ${ns} secondary · ${np} part-time</span>
    <span class="chip">${pace} pace · ${spin} spin</span>
    <span class="chip ${gk < 0 ? "warn" : kp && kp.keeper ? "good" : "bad"}">${gk < 0 ? "No keeper: click WK on a slot" : kp && kp.keeper ? "Keeper: " + esc(kp.name) : kp ? `Gloves: ${esc(kp.name)} isn't a keeper` : "Keeper: auto"}</span>
    <span class="chip" title="Batting ratings at their places in the order">Top-6 bat ${R(top6)}</span><span class="chip" title="The best five bowling ratings">Attack ${R(attack)}</span>`;
}
function xiList(g, cls = "") {
  return `<ol class="simXi ${cls}">${xiPlaying(g).map(x => `<li><span class="n">${x.i + 1}</span><span class="nm"><a class="pname" data-player="${x.p.id}">${esc(x.p.name)}</a>${x.keeper ? ` <span class="wk">WK</span>` : ""}</span>
    <span class="sub2">${x.standIn ? `<span class="warn">for ${esc(x.standIn.name)} (${esc(x.standIn.unavailable)})</span>` : x.auto ? `<span class="warn">auto-picked</span>` : esc(x.p.role)}</span></li>`).join("")}</ol>`;
}
async function startCaptain(fid, btn) {
  if (RUN.active) return toast("<b>Days are being played.</b> Stop the run first.");
  if (btn) btn.disabled = true;
  try { await flushLineups(); const d = await lvPost("/api/live/start", { fixture: fid }); closeModal(); openLive(fid, d); }
  catch (e) { if (btn) btn.disabled = false; toast(`<b>Can't start:</b> ${esc(e.message)}`); }
}
// Simulating needs a confirmation with the XI that will play; playing as captain does not.
async function confirmSim() {
  if (RUN.active) return toast("<b>Days are already being played.</b> Stop the run first, or carry on looking around.");
  await flushLineups();
  CACHE.clear();
  const T = await api("/api/today");
  const live = T.games.find(g => g.live);
  if (live) return openLive(live.fixture.id);
  if (!T.games.length) return advance("stop", { playToday: true });
  modal(`<div class="ph">Simulate</div><h2 style="margin:0 0 4px">Simulate with ${T.games.length > 1 ? "these sides" : "this XI"}?</h2>
    <div class="sub2">The match${T.games.length > 1 ? "es are" : " is"} played out at once with the XI and batting order below. You make no calls during play${T.games.some(g => g.format === "test") ? ", and a multi-day match is played in full" : ""}.</div>
    ${T.games.map(g => { const f = g.fixture, by = Object.fromEntries(g.candidates.map(p => [p.id, p]));
      return `<div class="simGame"><div class="simHead">${fmtTag(g.format)}<b>${esc(f.home_name)} v ${esc(f.away_name)}</b><span class="sub2">${esc(f.comp_name)} · ${esc(f.stage)}</span></div>
        ${xiList(g)}<div class="balance">${xiBalanceHtml(g.slots, g.playing, by, g.format)}</div></div>`; }).join("")}
    <div class="choiceBtns"><button class="go big" id="csGo">Simulate match${T.games.length > 1 ? "es" : ""} ${icon("play")}</button>
      ${CUR.view !== "xi" ? `<button class="ghost" id="csEdit">Change the XI</button>` : `<button class="ghost" id="csEdit">Keep editing</button>`}
      ${T.games.length === 1 ? `<button class="ghost" id="csCap">Play as captain instead</button>` : ""}</div>`);
  $("#csGo").onclick = () => { closeModal(); advance("stop", { playToday: true }); };
  $("#csEdit").onclick = () => { closeModal(); if (CUR.view !== "xi") go("xi", { fixture: T.games[0].fixture.id }); };
  if ($("#csCap")) $("#csCap").onclick = e => startCaptain(T.games[0].fixture.id, e.currentTarget);
}
function matchDayPanel(T, me) {
  const el = $("#matchDay");
  const anyLive = T.games.some(g => g.live);
  el.innerHTML = `<div class="heroTop"><span class="liveTag">Match day</span><span class="sub2">${fmtDay(T.date)} · ${T.games.length} match${T.games.length > 1 ? "es" : ""}</span>
      <span class="when">${anyLive ? "Your captain's match is in progress" : "Pick the XI, then play"}</span></div>
    ${T.games.map(g => {
      const f = g.fixture, by = g.live ? {} : Object.fromEntries(g.candidates.map(p => [p.id, p]));
      return `<div class="mdGame"><div class="matchup" style="margin:16px 0 14px">
        <div class="side1">${badge(f.home, f.home_name, "md")}<div><div class="tname" style="font-size:26px">${esc(f.home_name)}</div><div class="tsub">${f.home === me ? "Your side" : "Home"}</div></div></div>
        <div class="vs today"><div class="big" style="font-size:30px">VS</div><div class="lbl">${fmtTag(g.format)} ${esc(f.stage)}</div></div>
        <div class="side2">${badge(f.away, f.away_name, "md")}<div><div class="tname" style="font-size:26px">${esc(f.away_name)}</div><div class="tsub">${f.away === me ? "Your side" : "Away"}</div></div></div></div>
        ${g.live ? `<div class="capRow"><button class="go big" data-resume="${f.id}">Back to the match ${icon("play")}</button></div>`
          : `<div class="mdBody"><div class="mini mdXi"><div class="k">Your XI <a class="more" data-nav="xi" data-params='${esc(JSON.stringify({ fixture: f.id }))}'>Change</a></div>${xiList(g, "two")}
              <div class="balance">${xiBalanceHtml(g.slots, g.playing, by, g.format)}</div></div>
            <div class="heroGrid">${previewMinis(g.preview, ST.team.name)}</div></div>
          <div class="capRow"><button class="go big" data-nav="xi" data-params='${esc(JSON.stringify({ fixture: f.id }))}'>Pick the XI ${icon("arrow")}</button>
            <button class="go" data-captain="${f.id}">Play as captain ${icon("play")}</button>
            <span class="sub2">As captain you call the toss, the bowling, each batter's aggression and who comes in at each wicket.</span></div>`}</div>`;
    }).join("")}
    ${anyLive ? "" : `<div class="mdFoot"><button class="ghost" data-act="play">Simulate match${T.games.length > 1 ? "es" : ""}…</button>
      <span class="muted">Simulate plays the match at once with your saved XI and order (you confirm the XI first). An empty slot, or one whose player can't play, is filled with the best available player for its role.</span></div>`}`;
  $$("[data-captain]", el).forEach(b => b.onclick = () => startCaptain(b.dataset.captain, b));
  $$("[data-resume]", el).forEach(b => b.onclick = () => openLive(b.dataset.resume));
}

// ═══ PICK THE XI: today's match on a page of its own ═════════════════════════════════════════════════════════
VIEWS.xi = { fn: xiPage, parent: "home", nav: "home" };
async function xiPage(params, tk) {
  const T = await api("/api/today");
  if (stale(tk)) return;
  if (!T.games.length) return go("home", {}, { replace: true });
  crumbs([["Home", "home"], "Pick the XI"]);
  const g = T.games.find(x => x.fixture.id === params.fixture) || T.games[0], f = g.fixture, me = ST.team.id;
  const opp = f.home === me ? f.away_name : f.home_name;
  const tabs = T.games.length > 1 ? `<div class="tabsBar">${T.games.map(x => `<button class="${x === g ? "on" : ""}" data-nav="xi" data-params='${esc(JSON.stringify({ fixture: x.fixture.id }))}'>
    ${fmtTag(x.format)} v ${esc(x.fixture.home === me ? x.fixture.away_name : x.fixture.home_name)}</button>`).join("")}</div>` : "";
  if (g.live) {
    $("#view").innerHTML = `<div class="pageHead"><div><h1>Pick the XI</h1><div class="sub">${esc(f.home_name)} v ${esc(f.away_name)}</div></div></div>${tabs}
      <section class="panel pad"><div class="ph">Your captain's match is in progress</div><button class="go big" id="xiResume">Back to the match ${icon("play")}</button></section>`;
    $("#xiResume").onclick = () => openLive(f.id);
    return;
  }
  $("#view").innerHTML = `<div class="pageHead xiHead"><div><h1>Pick the XI</h1>
      <div class="sub xiSub">${fmtTag(g.format)}<b>${esc(f.home_name)} v ${esc(f.away_name)}</b><span>${esc(f.comp_name)} · ${esc(f.stage)}</span>${groundChip(f)}<span>${fmtDay(f.date)}</span></div></div>
      <div class="right"><span class="saveState" id="luMsg">Changes save as you go</span>
        <button class="go" id="xiCap">Play as captain ${icon("play")}</button><button class="go big" id="xiSim">Simulate match…</button></div></div>
    ${tabs}
    <div class="xiGrid">
      <section class="panel pad xiOrder"><div class="ph">Batting order<span class="grow"></span>
          <button class="ghost sm" id="xiBest" title="Put these eleven in the order the selectors would bat them: each at the place that suits his record there and his game">Best order</button></div>
        <div class="palette">Click a slot, then a player on the right to put him there. Drag or use the arrows to reorder. The strip rates him at each place in the order (underlined: where he usually bats).
          A slot's role picks the stand-in if its player can't play; <span class="wk">WK</span> gives the gloves.</div>
        <ol class="slots" id="slots"></ol><div class="balance" id="bal"></div>
        <div class="mini pickInfo xiCard" id="xiCard"></div></section>
      <section class="panel pad xiSquad" id="xiSquad"></section>
    </div>
    <section class="panel pad" style="margin-top:18px"><div class="ph">The match · v ${esc(opp)}</div><div class="heroGrid">${previewMinis(g.preview, ST.team.name)}</div></section>`;
  xiEditor(g, T.roles, opp);
  $("#xiSim").onclick = () => confirmSim();
  $("#xiCap").onclick = e => startCaptain(f.id, e.currentTarget);
}

// the squad table's views: [key, label, value for sorting, cell, lower is better]
const XI_VIEWS = [["ratings", "Ratings"], ["bat", "Batting"], ["bowl", "Bowling"], ["form", "Recent matches"]];
const XI_ROLE = [["", "All"], ["bat", "Batters"], ["wk", "Keepers"], ["ar", "All-rounders"], ["bowl", "Bowlers"]];
const xiRoleOk = (p, k) => !k || (k === "wk" ? p.keeper : k === "ar" ? p.role === "All-rounder"
  : k === "bowl" ? /bowler/.test(p.role) || p.role === "All-rounder" || TIER_N[p.tier] >= 2 : !/bowler/.test(p.role));
const bestKey = s => { const m = /^(\d+)\/(\d+)/.exec(s || ""); return m ? +m[1] * 1000 - +m[2] : null; };
const hsKey = s => s == null ? null : parseInt(s, 10);
const XI_STATS = {
  bat: [["m", "M"], ["inns", "Inns"], ["runs", "Runs"], ["hs", "HS", hsKey], ["avg", "Avg"], ["sr", "SR"], ["fifties", "50s"], ["hundreds", "100s"],
    ["bdry", "Bdry %"], ["imp_m", "Impact/m"]],
  bowl: [["m", "M"], ["binns", "Inns"], ["bwk", "Wkts"], ["best", "Best", bestKey], ["bavg", "Avg", null, true], ["econ", "Econ", null, true], ["bsr", "SR", null, true],
    ["five", "5w"], ["bimp_m", "Impact/m"]],
};
function xiEditor(g, roles, opp) {
  const byId = Object.fromEntries(g.candidates.map(p => [p.id, p]));
  const S = vstate("xi", { view: "ratings", scope: "career", role: "", q: "", hideNa: false, sort: "auto", dir: -1 });
  const st = { slots: g.slots.map(s => ({ ...s, keeper: !!s.keeper })), playing: g.playing, sel: null, menu: null };
  const scopes = [["career", "Career"], ["recent", "Last 12 months"], ["comp", "This competition"], ["opp", `v ${opp}`]];
  let saveT = null, pending = null, hover = null, stats = null;
  const msg = (t, cls = "") => { const m = $("#luMsg"); if (m) { m.textContent = t; m.className = "saveState " + cls; } };
  const write = async () => {
    clearTimeout(saveT); saveT = null;
    try {
      const r = await api("/api/lineup", { fixture: g.fixture.id, slots: st.slots });
      st.slots = r.slots; st.playing = r.playing; msg("Saved", "ok"); draw();
    } catch (e) { msg(e.message, "bad"); }
    FLUSH.delete(flush);
  };
  const flush = () => saveT ? write() : pending || Promise.resolve();
  const persist = () => { clearTimeout(saveT); msg("Saving…"); FLUSH.add(flush); saveT = setTimeout(() => { pending = write(); }, 300); };
  const chips = p => `${lensR(p.bat, p.bat_prime, p.bat_play, p.bat_conf)}${p.bowl_r >= 20 || TIER_N[p.tier] ? `<span class="bowlR">${lensR(p.bowl_r, p.bowl_prime, p.bowl_play)}${chev(p.tier)}</span>` : ""}`;
  const swap = (i, j) => {             // the players swap slots; the gloves go with the keeper
    const a = st.slots[i], b = st.slots[j];
    [a.id, b.id] = [b.id, a.id]; [a.keeper, b.keeper] = [b.keeper, a.keeper]; fixRole(i); fixRole(j);
  };
  // fit for a role at slot i (0-based; the server rates him at that place in the order); a slot with the gloves wants a keeper
  const fit = (p, role, i, gloves = false) => { const v = (p.fit[role] || [])[i] ?? -1000; return gloves && !p.keeper ? v - 10000 : v; };
  const natural = (p, i) => {          // as role_of in engine/selection.py
    if (p.bowl === "pace" || p.bowl === "spin") {
      if (p.bat >= 50 && p.bowl_r >= 50 && Math.abs(p.bat - p.bowl_r) <= 12) return "allrounder";
      if (p.bowl_r >= p.bat - 5) return p.bowl === "pace" ? "pacer" : "spinner";
    }
    return i < 2 ? "opener" : "batter";
  };
  const fixRole = i => { const p = byId[st.slots[i].id]; if (p && fit(p, st.slots[i].role, i) < -500) st.slots[i].role = natural(p, i); };
  const gloves = i => {                // the gloves move to slot i, or come off it (a keeper's slot is a batting one)
    const on = !st.slots[i].keeper;
    st.slots.forEach(s => s.keeper = false);
    st.slots[i].keeper = on;
    if (on && ["pacer", "spinner"].includes(st.slots[i].role)) st.slots[i].role = i < 2 ? "opener" : "batter";
  };
  const place = (pid, i) => {          // into slot i; whoever was there takes his old slot
    const j = st.slots.findIndex(s => s.id === pid);
    if (j >= 0 && j !== i) { st.slots[j].id = st.slots[i].id; if (st.slots[j].keeper) gloves(i); fixRole(j); }
    st.slots[i].id = pid;
    if (byId[pid] && byId[pid].keeper && st.slots.every(s => !s.keeper)) st.slots[i].keeper = true;
    fixRole(i);
  };
  const add = pid => {                 // into the chosen slot, else the first empty one
    const i = st.sel != null ? st.sel : st.slots.findIndex(s => !s.id);
    if (i < 0) return toast("<b>The XI is full.</b> Click a slot to replace its player, or take someone out first.");
    place(pid, i);
    const next = st.slots.findIndex((s, j) => j > i && !s.id);
    st.sel = st.sel != null && next >= 0 ? next : null;
    hover = pid; draw(); persist();
  };
  const remove = pid => { const j = st.slots.findIndex(s => s.id === pid); if (j >= 0) { st.slots[j].id = null; st.sel = j; draw(); persist(); } };
  const card = () => { const c = $("#xiCard"); if (c) { c.innerHTML = playerCard(byId[hover]); bindFav(c, byId, () => { card(); squad(); }); } };
  const draw = () => {
    const root = $("#slots");
    if (!root) return;
    root.innerHTML = st.slots.map((s, i) => {
      const p = s.id && byId[s.id], plays = st.playing[i], sub = plays && plays !== s.id ? byId[plays] : null;
      const note = p && p.unavailable ? `<span class="warn">${esc(p.unavailable)}${sub ? ` → ${esc(sub.name)} plays` : ""}</span>`
        : !s.id && sub ? `<span class="auto">Auto: ${esc(sub.name)}</span>` : "";
      const glove = s.keeper ? (p && !p.keeper ? "bad" : "on") : "";
      return `<li class="slot ${st.sel === i ? "on" : ""}" draggable="${s.id ? "true" : "false"}" data-slot="${i}">
        <span class="sn">${i + 1}<span class="mv"><button data-mv="${i}:-1" title="Move up" ${i ? "" : "disabled"}>▲</button><button data-mv="${i}:1" title="Move down" ${i < 10 ? "" : "disabled"}>▼</button></span></span>
        <span class="roleWrap"><button class="roleBtn r-${s.role}" data-rm="${i}" title="Who stands in if this slot's player can't play">${ROLE[s.role]}<svg viewBox="0 0 24 24"><path d="M7 10l5 5 5-5"/></svg></button>
          ${st.menu === i ? `<div class="roleMenu">${roles.map(r => {
            const v = p ? fit(p, r, i) : null;
            return `<button data-role="${r}" class="${r === s.role ? "on" : ""}"><span><b>${ROLE[r]}</b><span class="sub2">${r === "batter" ? `The best batter at No. ${i + 1}` : ROLE_HINT[r]}</span></span>
              ${p ? `<span class="num ${v > -500 ? "" : "dash"}" title="${esc(p.name)} in this role">${v > -500 ? Math.round(v) : "–"}</span>` : ""}</button>`; }).join("")}</div>` : ""}</span>
        <span class="pl">${p ? `<span class="ln1"><a class="pname" data-player="${p.id}">${esc(p.name)}</a><span class="rs">${chips(p)}</span></span>
          <span class="posLine">${posStrip(p, i)}<span class="sub2">${esc(p.role)}</span>${awayNote(p, i)}</span>` : `<span class="auto">${st.sel === i ? "Choose a player on the right" : "Empty · click to choose"}${s.keeper ? " (a keeper)" : ""}</span>`}${note}</span>
        <button class="glove ${glove}" data-gl="${i}" title="${s.keeper ? (p && !p.keeper ? `${esc(p.name)} isn't a keeper` : "Keeps wicket · click to take the gloves off") : "Give this slot the gloves"}">WK</button>
        ${s.id ? `<a class="x noNav" data-clear="${i}" title="Take him out of the XI">${icon("x")}</a>` : "<span></span>"}</li>`;
    }).join("");
    $("#bal").innerHTML = xiBalanceHtml(st.slots, st.playing, byId, g.format);
    squad(); card();
    $$("[data-slot]", root).forEach(li => {
      const i = +li.dataset.slot;
      li.onclick = e => { if (e.target.closest("select,a,button,.roleMenu")) return; st.sel = st.sel === i ? null : i; if (st.slots[i].id) hover = st.slots[i].id; draw(); };
      li.ondragstart = e => e.dataTransfer.setData("text/plain", "slot:" + i);
      li.ondragover = e => { e.preventDefault(); li.classList.add("over"); };
      li.ondragleave = () => li.classList.remove("over");
      li.ondrop = e => {
        e.preventDefault(); li.classList.remove("over");
        const [kind, v] = e.dataTransfer.getData("text/plain").split(":");
        if (kind === "slot") { if (+v !== i) swap(i, +v); }
        else if (kind === "player") place(v, i);
        draw(); persist();
      };
    });
    $$("[data-mv]", root).forEach(b => b.onclick = e => {
      e.stopPropagation();
      const [i, d] = b.dataset.mv.split(":").map(Number), j = i + d;
      if (j < 0 || j > 10) return;
      swap(i, j);
      if (st.sel === i) st.sel = j;
      draw(); persist();
    });
    $$("[data-rm]", root).forEach(b => b.onclick = e => { e.stopPropagation(); const i = +b.dataset.rm; st.menu = st.menu === i ? null : i; draw(); });
    $$(".roleMenu [data-role]", root).forEach(b => b.onclick = e => {
      e.stopPropagation(); st.slots[st.menu].role = b.dataset.role; st.menu = null; draw(); persist();
    });
    $$("[data-gl]", root).forEach(b => b.onclick = e => { e.stopPropagation(); gloves(+b.dataset.gl); draw(); persist(); });
    $$("[data-clear]", root).forEach(a => a.onclick = e => { e.stopPropagation(); e.preventDefault(); st.slots[+a.dataset.clear].id = null; draw(); persist(); });
  };
  const closeMenu = e => {
    const root = $("#slots");
    if (!root || !root.isConnected) return document.removeEventListener("click", closeMenu);
    if (st.menu != null && !e.target.closest(".roleWrap")) { st.menu = null; draw(); }
  };
  document.addEventListener("click", closeMenu);
  // the squad: one table, four views; a chosen slot sorts by fit for it unless a column is chosen
  const stat = (p, k) => { const a = stats && stats[p.id] && stats[p.id][S.scope]; return a ? a[k] : undefined; };
  const sortVal = p => {
    const i = st.sel;
    if (S.sort === "auto") {
      if (i != null) return fit(p, st.slots[i].role, i, st.slots[i].keeper);
      const at = st.playing.indexOf(p.id);
      return at >= 0 ? 1000 - at : Math.max(p.bat || 0, p.bowl_r || 0);
    }
    if (S.sort === "bat") return p.bat;
    if (S.sort === "bowl_r") return p.bowl_r;
    if (S.sort === "at") return p.fit.batter ? p.fit.batter[i ?? 0] : null;
    if (S.sort === "name") return p.name;
    if (S.sort === "age") return p.age;
    const col = [...XI_STATS.bat, ...XI_STATS.bowl].find(c => c[0] === S.sort);
    if (!col) return null;
    const v = stat(p, S.sort);
    return col[2] ? col[2](v) : v;
  };
  const head = (k, l, cls = "num", tip = "") => `<th class="${cls} sort ${S.sort === k ? "sorted" + (S.dir > 0 ? " asc" : "") : ""}" data-sort="${k}" ${tip ? `title="${esc(tip)}"` : ""}>${l}</th>`;
  const cell = v => v == null ? `<span class="dash">${stats ? "–" : "·"}</span>` : v;
  const formCell = p => {
    const ms = stats && stats[p.id] ? stats[p.id].last : null;
    if (!ms) return `<td colspan="5"><span class="dash">${stats ? "No matches yet" : "·"}</span></td>`;
    return [0, 1, 2, 3, 4].map(k => { const m = ms[k];
      if (!m) return `<td></td>`;
      const imp = (m.bat_imp || 0) + (m.bowl_imp || 0), has = m.bat_imp != null || m.bowl_imp != null;
      return `<td class="fmCell" title="${esc(`${fmtShortIso(m.date)} · ${m.comp} · v ${m.opp}${m.result ? ` (${m.result})` : ""}${has ? ` · Impact ${imp > 0 ? "+" : ""}${imp.toFixed(1)}` : ""}`)}">
        <span class="fmChip ${has ? (imp > 3 ? "up" : imp < -3 ? "down" : "") : ""}">${m.bat.length ? `<b>${esc(m.bat.join(" & "))}</b>` : `<span class="faint">dnb</span>`}${m.bowl.length ? `<span>${esc(m.bowl.join(", "))}</span>` : ""}</span>
        <span class="fmOpp">v ${esc(m.opp || "")}</span></td>`; }).join("");
  };
  const squad = () => {
    const box = $("#xiSquad");
    if (!box) return;
    const i = st.sel, q = S.q.toLowerCase(), inXi = new Set(st.playing);
    const slotOf = id => st.slots.findIndex(s => s.id === id);
    const rows = g.candidates.filter(p => (!q || p.name.toLowerCase().includes(q)) && (!S.hideNa || !p.unavailable) && xiRoleOk(p, S.role));
    const dir = S.sort === "auto" ? -1 : S.dir;
    const key = new Map(rows.map(p => [p.id, sortVal(p)]));
    rows.sort((a, b) => { const x = key.get(a.id), y = key.get(b.id);      // no number: last either way
      return (!!a.unavailable - !!b.unavailable) || (x == null) - (y == null) || (x == null ? 0 : dir * cmp(x, y)); });
    const maxFit = i == null ? 1 : Math.max(1, ...g.candidates.map(p => fit(p, st.slots[i].role, i, st.slots[i].keeper)).filter(v => v > -500));
    const statsView = S.view === "bat" || S.view === "bowl", oldT = $(".xiTable", box), y = oldT ? oldT.scrollTop : 0;
    let cols;
    if (S.view === "ratings") cols = head("bat", "Bat") + head("bowl_r", "Bowl") + head("at", `At No. ${(i ?? 0) + 1}`, "num", "His batting rating at that place in the order: his batting, his record there and how his game suits it")
      + `<th title="His rating at each place in the order; underlined where he usually bats">Positions</th>` + (i != null ? head("auto", `Fit for No. ${i + 1}`, "") : "");
    else if (statsView) cols = XI_STATS[S.view].map(([k, l, , low]) => head(k, l, "num", low ? "Lower is better" : "")).join("");
    else cols = `<th colspan="5">Last five matches, newest first <span class="sub2">(${esc(stats ? (stats._family || "") : "loading")})</span></th>`;
    const pickCell = p => {
      if (p.unavailable) return `<span class="chip warn" title="Can't play this match">${esc(p.unavailable)}</span>`;
      const j = slotOf(p.id), at = st.playing.indexOf(p.id);
      if (j >= 0) return `<button class="xiPick in noNav" data-out="${p.id}" title="In the XI at No. ${j + 1}: click to take him out">No. ${j + 1}<span class="xo">${icon("x")}</span></button>`;
      if (at >= 0) return `<button class="xiPick auto noNav" data-add="${p.id}" data-at="${at}" title="Picked automatically for the empty slot No. ${at + 1}: click to fix him there">Auto ${at + 1}</button>`;
      return `<button class="xiPick noNav" data-add="${p.id}" title="${i != null ? `Put him in at No. ${i + 1}` : "Add him to the first empty slot"}">${i != null ? `→ ${i + 1}` : "+ Add"}</button>`;
    };
    box.innerHTML = `<div class="ph">${i != null ? `Choosing No. ${i + 1} · ${ROLE[st.slots[i].role]}${st.slots[i].keeper ? " · keeper" : ""} <a class="more" id="xiDesel">Done</a>` : `Squad <span class="sub2">${inXi.size}/11 in the XI · ${g.candidates.length} available to pick from</span>`}</div>
      <div class="toolbar xiTools">${seg("xiView", XI_VIEWS, S.view)}
        ${S.view !== "ratings" && S.view !== "form" ? `<label class="sub2">Record ${`<select id="xiScope">${scopes.map(([k, l]) => `<option value="${k}" ${k === S.scope ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`}</label>` : ""}</div>
      <div class="toolbar xiTools">${seg("xiRole", XI_ROLE, S.role)}
        <div class="search grow"><svg viewBox="0 0 24 24">${I.search}</svg><input id="xiQ" placeholder="Find a player" value="${esc(S.q)}" style="width:100%"></div>
        <label class="sub2"><input type="checkbox" id="xiNa" ${S.hideNa ? "checked" : ""}> Hide unavailable</label>
        ${S.sort !== "auto" ? `<a class="linkBtn" id="xiAuto">${i != null ? "Sort by fit" : "Default order"}</a>` : ""}</div>
      ${statsView && stats ? `<div class="sub2 xiNote">${esc(stats._family)} · ${S.scope === "comp" ? esc(stats._comp) : S.scope === "opp" ? `against ${esc(opp)}` : S.scope === "recent" ? "the last 12 months" : "whole career"}, real and in-game matches${S.view === "bat" ? ". Impact/m: runs added a match against an average player in the same situations" : ""}</div>` : ""}
      <div class="tableWrap xiTable keepScroll"><table class="t"><thead><tr><th></th>${head("name", "Player", "")}${cols}</tr></thead><tbody>
      ${rows.map(p => `<tr class="${p.unavailable ? "na" : "click"} ${inXi.has(p.id) ? "inXi" : ""} ${hover === p.id ? "hov" : ""}" data-row="${p.id}" ${p.unavailable ? "" : `draggable="true"`}>
        <td class="pickTd">${pickCell(p)}</td>
        <td><div class="nameRow">${starBtn(p)}<a class="pname" data-player="${p.id}">${esc(p.name)}</a>${p.keeper ? ` <span class="wk">WK</span>` : ""}</div>
          <div class="sub2">${esc(p.role)}${p.style ? " · " + esc(p.style) : ""}${p.age ? " · " + p.age : ""}</div></td>
        ${S.view === "ratings" ? `<td class="num">${batR(p)}</td><td class="num">${bowlR(p)}</td><td class="num">${p.fit.batter ? R(Math.round(p.fit.batter[i ?? 0])) : `<span class="dash">–</span>`}</td>
            <td>${posStrip(p, i)}<div class="sub2">${usualText(p.bp)}</div></td>
            ${i != null ? `<td>${fit(p, st.slots[i].role, i, st.slots[i].keeper) > -500 ? `<span class="fitBar"><i style="width:${Math.max(4, 100 * fit(p, st.slots[i].role, i, st.slots[i].keeper) / maxFit)}%"></i></span>` : `<span class="dash">–</span>`}</td>` : ""}`
          : statsView ? XI_STATS[S.view].map(([k]) => `<td class="num">${cell(stat(p, k))}</td>`).join("") : formCell(p)}</tr>`).join("")
        || `<tr><td colspan="12"><div class="empty">No one matches.</div></td></tr>`}
      </tbody></table></div>`;
    $(".xiTable", box).scrollTop = y;
    bindSeg("xiView", v => { S.view = v; saveUI(); squad(); });
    bindSeg("xiRole", v => { S.role = v; saveUI(); squad(); });
    if ($("#xiScope")) $("#xiScope").onchange = e => { S.scope = e.target.value; saveUI(); squad(); };
    let qt; $("#xiQ").oninput = e => { clearTimeout(qt); qt = setTimeout(() => { S.q = e.target.value; saveUI(); squad(); const x = $("#xiQ"); x.focus(); x.setSelectionRange(x.value.length, x.value.length); }, 150); };
    $("#xiNa").onchange = e => { S.hideNa = e.target.checked; saveUI(); squad(); };
    if ($("#xiAuto")) $("#xiAuto").onclick = () => { S.sort = "auto"; saveUI(); squad(); };
    if ($("#xiDesel")) $("#xiDesel").onclick = () => { st.sel = null; draw(); };
    $$("th[data-sort]", box).forEach(th => th.onclick = () => {
      const k = th.dataset.sort, low = k === "name" || k === "age" || XI_STATS.bowl.some(c => c[0] === k && c[3]);
      if (S.sort === k) S.dir = -S.dir; else { S.sort = k; S.dir = low ? 1 : -1; }
      saveUI(); squad();
    });
    $$("[data-row]", box).forEach(tr => {
      const id = tr.dataset.row;
      tr.onmouseenter = () => { if (hover !== id) { hover = id; card(); } };
      tr.onclick = e => { if (e.target.closest("a,button,input")) return; if (!byId[id].unavailable && slotOf(id) < 0) add(id); else { hover = id; card(); } };
      tr.ondragstart = e => e.dataTransfer.setData("text/plain", "player:" + id);
    });
    $$("[data-add]", box).forEach(b => b.onclick = e => { e.stopPropagation(); if (b.dataset.at != null && st.sel == null) { place(b.dataset.add, +b.dataset.at); hover = b.dataset.add; draw(); persist(); } else add(b.dataset.add); });
    $$("[data-out]", box).forEach(b => b.onclick = e => { e.stopPropagation(); remove(b.dataset.out); });
    bindFav(box, byId, squad);
  };
  $("#xiBest").onclick = async () => {
    const b = $("#xiBest"); b.disabled = true;
    try {
      await flush();
      const r = await api("/api/lineup/order", { fixture: g.fixture.id });
      st.slots = r.slots; st.playing = r.playing; st.sel = null; msg("Saved", "ok"); draw();
    } catch (e) { msg(e.message, "bad"); }
    b.disabled = false;
  };
  draw();
  // the records load once for the page (they don't change while the XI is picked)
  fetch(`/api/lineup/stats?fixture=${encodeURIComponent(g.fixture.id)}&ids=${encodeURIComponent(g.candidates.map(p => p.id).join("|"))}`)
    .then(r => r.json()).then(d => {
      if (d.error) throw new Error(d.error);
      stats = Object.assign(d.players, { _comp: d.comp, _family: d.family });
      if ($("#xiSquad")) squad();
    }).catch(e => { stats = { _comp: "", _family: "" }; msg("Records didn't load: " + e.message, "bad"); if ($("#xiSquad")) squad(); });
}
const fmtShortIso = s => { const d = new Date(s + "T00:00:00Z"); return isNaN(d) ? s : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }); };

// ═══ THE CAPTAIN'S MATCH: full screen until the match is over ════════════════════════════════════════════════
const LV = { fid: null, tab: "bat", inn: null, timer: null, d: null, change: false, creaseKey: "", ctlKey: "", balls: [], bn: 0, h2h: null,
  gen: 0, busy: false, queued: null, viewKey: "", fx: [], combo: 0, resultSeen: false, holdTo: 0, auto: false, autoT: null, autoWait: 0 };
async function lvGet(url) { const r = await fetch(url); const j = await r.json(); if (!r.ok) { noteErr("request", `${url}: ${j.error || r.statusText}`); throw new Error(j.error || r.statusText); } return j; }
async function lvPost(url, body) {
  // the match's requests say how many balls the page holds, so the reply brings the new ones (one round trip a ball)
  if (LV.fid && body && body.fixture === LV.fid && url !== "/api/live/start") body = Object.assign({}, body, { since: LV.bn });
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json();
  if (!r.ok) { noteErr("request", `${url}: ${j.error || r.statusText}`); const e = new Error(j.error || r.statusText); e.code = j.code; throw e; }
  return j;
}
// ── arcade feel for the captain's match: synthesised sounds (WebAudio, no files) and pop-ups per ball ──
// Each format has its own voice: T20 a bright arcade cabinet (square waves, quick), ODI softer (triangle), Tests a
// quiet ground (sine bells, a bat's knock, applause and an "ooh" from the crowd).
const SFX_VOICE = {
  t20: { wave: "square", vol: 0.06, step: 0.05, crowd: 0.035, up: 2 },
  odi: { wave: "triangle", vol: 0.11, step: 0.065, crowd: 0.05, up: 1 },
  test: { wave: "sine", vol: 0.1, step: 0.09, crowd: 0.07, up: 1 },
};
const SFX = {
  on: store.get("sfx", true), ctx: null, bus: null, nbuf: null,
  toggle() { this.on = !this.on; store.set("sfx", this.on); if (this.on) this.click(); },
  ready() {
    if (!this.on) return null;
    if (!this.ctx) {
      const C = window.AudioContext || window.webkitAudioContext;
      if (!C) return null;
      this.ctx = new C();
      const comp = this.ctx.createDynamicsCompressor();
      this.bus = this.ctx.createGain(); this.bus.gain.value = 0.8;
      this.bus.connect(comp); comp.connect(this.ctx.destination);
    }
    if (this.ctx.state === "suspended") this.ctx.resume();
    return this.ctx;
  },
  tone(f, at, dur, o = {}) {
    const c = this.ctx, t = c.currentTime + at, osc = c.createOscillator(), g = c.createGain(), v = o.vol ?? 0.08;
    osc.type = o.type || "square"; osc.frequency.setValueAtTime(f, t);
    if (o.to) osc.frequency.exponentialRampToValueAtTime(o.to, t + dur);
    if (o.vib) {
      const l = c.createOscillator(), lg = c.createGain();
      l.frequency.value = o.vib; lg.gain.value = f * 0.05; l.connect(lg); lg.connect(osc.frequency); l.start(t); l.stop(t + dur + 0.05);
    }
    g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(v, t + (o.atk || 0.005)); g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    osc.connect(g); g.connect(this.bus); osc.start(t); osc.stop(t + dur + 0.03);
  },
  noise(at, dur, o = {}) {
    const c = this.ctx, t = c.currentTime + at;
    if (!this.nbuf) {
      this.nbuf = c.createBuffer(1, c.sampleRate * 2, c.sampleRate);
      const ch = this.nbuf.getChannelData(0);
      for (let i = 0; i < ch.length; i++) ch[i] = Math.random() * 2 - 1;
    }
    const s = c.createBufferSource(), fl = c.createBiquadFilter(), g = c.createGain(), v = o.vol ?? 0.08;
    s.buffer = this.nbuf; s.loop = true;
    fl.type = o.filter || "bandpass"; fl.frequency.setValueAtTime(o.f || 1000, t); fl.Q.value = o.q || 1;
    if (o.fTo) fl.frequency.exponentialRampToValueAtTime(o.fTo, t + dur);
    g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(v, t + (o.atk || 0.005)); g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    s.connect(fl); fl.connect(g); g.connect(this.bus); s.start(t, Math.random()); s.stop(t + dur + 0.05);
  },
  seq(notes, step, o = {}) { notes.forEach((f, i) => f && this.tone(f, (o.at || 0) + i * step, o.dur || step * 1.8, o)); },
  click() { if (this.ready()) this.tone(1400, 0, 0.025, { type: "sine", vol: 0.03 }); },
  play(kind, fmt, n = 0) {
    if (!this.ready()) return;
    const V = SFX_VOICE[fmt] || SFX_VOICE.t20, w = V.wave, v = V.vol, s = V.step, test = fmt === "test", u = V.up;
    const knock = () => { this.noise(0, 0.04, { f: 1900, q: 5, vol: 0.12 }); this.tone(340, 0, 0.06, { type: "sine", to: 190, vol: 0.08 }); };
    const applause = (len, vol) => this.noise(0.04, len, { f: 2600, q: 0.5, vol, atk: len / 5 });
    switch (kind) {
      case "dot":
        if (test) knock(); else this.tone(170, 0, 0.05, { type: w, to: 120, vol: v * 0.5 });
        break;
      case "runs":                   // a coin per run, each a step higher
        if (test) { knock(); for (let i = 0; i < n; i++) this.tone([659, 784, 988][i] || 988, 0.05 + i * 0.11, 0.16, { type: "sine", vol: v * 0.7 }); }
        else for (let i = 0; i < Math.min(n, 4); i++) { this.tone(988 * 2 ** (i / 12 * 2), i * 0.1, 0.05, { type: w, vol: v }); this.tone(1319 * 2 ** (i / 12 * 2), i * 0.1 + 0.05, 0.16, { type: w, vol: v }); }
        break;
      case "four":                   // the experience-points arpeggio
        if (test) knock();
        this.seq(test ? [392, 494, 587, 784] : [523, 659, 784, 1047, 1319].map(f => f * (u > 1 ? 1 : 0.75)), s, { type: w, vol: v, at: test ? 0.05 : 0 });
        applause(test ? 1.4 : 0.7, V.crowd);
        break;
      case "six":                    // a power-up sweep into a two-octave run, the crowd up
        if (test) knock();
        this.tone(220, 0, 0.3, { type: w, to: 1760, vol: v * 0.9 });
        this.seq([523, 659, 784, 1047, 1319, 1568, 2093], s * 0.9, { type: w, vol: v, at: 0.28 });
        if (!test) [2637, 3136].forEach((f, i) => this.tone(f, 0.75 + i * 0.07, 0.12, { type: "sine", vol: v * 0.6 }));
        this.noise(0.15, test ? 2 : 1.3, { filter: "lowpass", f: test ? 3000 : 1600, vol: V.crowd * 1.6, atk: 0.3 });
        break;
      case "wicket":
        if (test) {                  // a gong and the crowd's "ooh"
          [[110, 0.2, 1.8], [220, 0.08, 1.3], [277, 0.05, 1.1], [415, 0.035, 0.9]].forEach(([f, vol, d]) => this.tone(f, 0, d, { type: "sine", vol }));
          this.noise(0.08, 1.1, { f: 520, q: 3, vol: V.crowd * 1.3, atk: 0.3 });
        } else {                     // the crash and the game-over slide
          this.noise(0, 0.35, { filter: "lowpass", f: 2400, fTo: 160, vol: 0.2 });
          this.tone(880, 0, 0.5, { type: fmt === "t20" ? "sawtooth" : w, to: 98, vol: v * 1.1 });
          this.tone(110, 0.48, 0.45, { type: w, vol: v * 1.1 });
        }
        break;
      case "extra":                  // the buzzer
        this.tone(330, 0, 0.08, { type: w, vol: v * 0.8 }); this.tone(262, 0.09, 0.14, { type: w, vol: v * 0.8 });
        break;
      case "drama":                  // a let-off: a wobble
        this.tone(600, 0.12, 0.35, { type: test ? "sine" : w, vib: 16, vol: v * 0.8 });
        break;
      case "fifty":                  // level up
        this.seq([523, 659, 784, 1047], s * 1.3, { type: w, vol: v });
        [1047, 1319, 1568].forEach(f => this.tone(f, 4 * s * 1.3, 0.55, { type: w, vol: v * 0.6 }));
        applause(1.6, V.crowd * 1.4);
        break;
      case "hundred":                // the fanfare
        this.seq([392, 523, 659, 784, 659, 784], s * 1.5, { type: w, vol: v });
        [1047, 1319, 1568, 2093].forEach(f => this.tone(f, 6 * s * 1.5, 0.9, { type: w, vol: v * 0.5 }));
        applause(2.6, V.crowd * 1.8);
        break;
      case "win":
        this.seq([523, 659, 784, 1047, 784, 1047, 1319], s * 1.6, { type: w, vol: v });
        [1047, 1319, 1568, 2093].forEach(f => this.tone(f, 7 * s * 1.6, 1.1, { type: w, vol: v * 0.5 }));
        applause(3, V.crowd * 2);
        break;
      case "lose":                   // wah, wah, wah, waaah
        [392, 370, 349].forEach((f, i) => this.tone(f, i * 0.32, 0.3, { type: w, vol: v }));
        this.tone(330, 0.96, 0.9, { type: w, vol: v, vib: 6 });
        break;
      case "draw":
        this.seq([523, 659, 523, 784], s * 1.6, { type: w, vol: v });
        break;
    }
  },
};
// the rest of the game: quiet taps and toggles, page turns, pop-ups, toasts, the calendar ticking over, the market.
// The interface stays soft (sine and triangle, short); results and signings get the arcade jingles. A sound within
// `hush` of a big one is skipped, so a toast does not talk over the fanfare that came with it.
Object.assign(SFX, {
  last: {}, hush: 0,
  ui(kind, o = {}) {
    if (!this.ready()) return;
    const now = performance.now();
    if (now - (this.last[kind] || 0) < 45) return;
    if (["notify", "tap", "nav", "open", "close"].includes(kind) && now < this.hush) return;
    this.last[kind] = now;
    const t = (f, at, d, x = {}) => this.tone(f, at, d, Object.assign({ type: "sine", vol: 0.05 }, x));
    const big = ms => { this.hush = now + ms; };
    switch (kind) {
      case "tap": t(1250, 0, 0.03, { vol: 0.025 }); break;
      case "toggle": o.on ? (t(880, 0, 0.04, { vol: 0.035 }), t(1320, 0.04, 0.05, { vol: 0.035 })) : (t(1320, 0, 0.04, { vol: 0.03 }), t(880, 0.04, 0.05, { vol: 0.03 })); break;
      case "nav": this.noise(0, 0.09, { f: 1400, fTo: 3200, q: 1.2, vol: 0.018, atk: 0.03 }); break;
      case "open": t(660, 0, 0.06, { type: "triangle", vol: 0.04 }); t(990, 0.05, 0.08, { type: "triangle", vol: 0.04 }); break;
      case "close": t(990, 0, 0.05, { type: "triangle", vol: 0.03 }); t(660, 0.045, 0.07, { type: "triangle", vol: 0.03 }); break;
      case "notify": t(1047, 0, 0.12, { vol: 0.045 }); t(1568, 0.08, 0.2, { vol: 0.04 }); break;
      case "success": this.seq([784, 988, 1319], 0.07, { type: "triangle", vol: 0.06 }); big(600); break;
      case "error": t(220, 0, 0.1, { type: "square", vol: 0.035 }); t(185, 0.11, 0.16, { type: "square", vol: 0.035 }); big(400); break;
      case "day": t(1800 + 120 * ((o.n || 0) % 5), 0, 0.025, { type: "triangle", vol: 0.022 }); break;     // the calendar's tick
      case "run": this.seq([523, 784], 0.06, { type: "triangle", vol: 0.04 }); break;
      case "alert": this.seq([784, 1047, 784, 1047], 0.09, { type: "triangle", vol: 0.06 }); big(900); break;
      case "bid": t(600 * 2 ** (Math.min(o.n || 0, 24) / 24), 0, 0.06, { type: "triangle", vol: o.mine ? 0.07 : 0.04 }); break;   // each bid a little higher
      case "going": this.noise(0, 0.05, { f: 1100, q: 4, vol: 0.09 }); t(240, 0, 0.09, { to: 160, vol: 0.06 }); break;
      case "hammer": this.noise(0, 0.07, { f: 900, q: 3, vol: 0.2 }); t(150, 0, 0.18, { to: 90, vol: 0.12 }); big(500); break;
      case "sold": t(1319, 0, 0.1, { type: "triangle", vol: 0.04 }); t(1760, 0.07, 0.14, { type: "triangle", vol: 0.035 }); break;
      case "unsold": t(330, 0, 0.18, { type: "triangle", to: 220, vol: 0.05 }); break;
      case "yours": this.play("fifty", "t20"); big(1600); break;
      case "win": this.play("win", o.fmt || "t20"); big(2500); break;
      case "lose": this.play("lose", o.fmt || "t20"); big(2000); break;
      case "draw": this.play("draw", o.fmt || "t20"); big(1200); break;
    }
  },
});
// every button, link and tab clicked anywhere: a soft tap; tick boxes and switches: up or down
document.addEventListener("pointerdown", e => {
  if (e.button !== 0) return;
  const el = e.target.closest && e.target.closest("button, a, [data-nav], [data-player], [data-match], [data-act], [data-team], select, summary");
  if (el && !el.disabled) SFX.ui("tap");
}, true);
document.addEventListener("change", e => {
  if (e.target.matches && e.target.matches("input[type=checkbox], input[type=radio]")) SFX.ui("toggle", { on: e.target.checked });
}, true);
window.addEventListener("popstate", () => SFX.ui("nav"));
const LV_GAP = { t20: 160, odi: 190, test: 230 };        // ms between the balls of an over played out on screen
function lvFxIn(ms, fn, must = false) {                  // must: run at once if the next reply cuts this one short
  if (ms <= 0) return fn();
  const e = { fn, must };
  e.h = setTimeout(() => { LV.fx = LV.fx.filter(x => x !== e); fn(); }, ms);
  LV.fx.push(e);
}
const lvFxEnd = n => n ? (n - 1) * LV.gapMs + 420 : 0;   // when the last of n balls has landed
const lvFxAt = (n, fn) => lvFxIn(lvFxEnd(n), fn, true);
function lvFxStop(flush = false) {
  const pend = LV.fx || [];
  LV.fx = [];
  pend.forEach(e => { clearTimeout(e.h); if (flush && e.must) e.fn(); });
}
function lvJolt(el, cls, ms = 650) {               // restarts a one-shot CSS animation
  if (!el) return;
  el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls);
  clearTimeout(el["_" + cls]); el["_" + cls] = setTimeout(() => el.classList.remove(cls), ms);
}
function lvPop(text, cls, sub = "") {
  const fx = $("#lvFx");
  if (!fx) return;
  const r = ($("#lvNum") || $("#lvBoard")).getBoundingClientRect(), seen = r.height && r.bottom > 0 && r.top < innerHeight;
  const el = document.createElement("div");
  el.className = `lvPop ${cls}`;
  el.style.left = (seen ? Math.min(r.right + 110, innerWidth - 140) : innerWidth / 2) + "px";
  el.style.top = (seen ? r.top + r.height / 2 : innerHeight * 0.3) + "px";
  el.innerHTML = `${esc(text)}${sub ? `<small>${esc(sub)}</small>` : ""}`;
  el.addEventListener("animationend", () => el.remove());
  fx.appendChild(el);
  while (fx.children.length > 3) fx.firstChild.remove();
}
function lvBallFx(b, fmt) {                         // one ball landing: its sound, its pop-up, the board's jolt
  const tier = b.drama ? (LV_MARK[b.drama] || "!").length : 0, tot = b.runs + b.ext, bnd = b.runs === 4 || b.runs === 6;
  if (LV.comboInn !== b.inn) { LV.combo = 0; LV.comboInn = b.inn; }
  LV.combo = bnd && !b.wkt ? LV.combo + 1 : 0;
  let kind, text, cls, sub = LV.combo >= 2 ? `Combo ×${LV.combo}` : "";
  if (b.wkt) { kind = "wicket"; text = b.how && /run out/i.test(b.how) ? "RUN OUT!" : "OUT!"; cls = "pW"; }
  else if (b.runs === 6) { kind = "six"; text = "SIX!"; cls = "p6"; }
  else if (b.runs === 4) { kind = "four"; text = "FOUR!"; cls = "p4"; }
  else if (!b.legal) { kind = "extra"; text = b.how === "wide" ? (tot > 1 ? `WIDE +${tot}` : "WIDE") : "NO BALL"; cls = "pX"; }
  else if (tot > 0) { kind = "runs"; text = `+${tot}`; cls = "p1"; }
  else { kind = "dot"; text = "•"; cls = "p0"; }
  if (!b.legal && bnd) sub = "Off a no-ball";
  if (tier === 3 && !b.wkt) { const dr = (LV_DRAMA[b.drama] || b.drama).toUpperCase() + "!"; if (kind === "dot") { text = dr; cls = "pD"; } else sub = dr; }
  SFX.play(kind, fmt, tot);
  if (tier === 3 && !b.wkt) SFX.play("drama", fmt);
  lvPop(text, cls, sub);
  if (b.wkt) lvJolt($("#lvBoard"), "lvShake");
  if (b.runs === 6) lvJolt($("#lvBoard"), "lvFlash");
}
function lvFx(fresh, d) {                           // the balls just bowled, played out one after another
  const cc = d.innings.find(c => c.n === d.current.inn), mine = cc ? fresh.filter(b => b.inn === cc.n) : [];
  let R = cc ? cc.runs - mine.reduce((a, b) => a + b.runs + b.ext, 0) : 0, W = cc ? cc.wkts - mine.filter(b => b.wkt).length : 0;
  const count = mine.length && R >= 0 && W >= 0 && $("#lvRuns");
  if (count) { $("#lvRuns").textContent = R; $("#lvWk").textContent = W; }    // the score counts up as they land
  fresh.forEach((b, i) => lvFxIn(i * LV.gapMs, () => {
    if (count && b.inn === cc.n) {
      R += b.runs + b.ext; W += b.wkt;
      const r = $("#lvRuns"), w = $("#lvWk");
      if (r && w) { r.textContent = R; w.textContent = W; lvJolt($("#lvNum"), "lvBump", 260); }
    }
    lvBallFx(b, d.format);
  }));
}
// keys: Space next ball (or close the card, resume play), O end of over, S simulate over (at once), A autoplay on / off, P stop, M sound
document.addEventListener("keydown", e => {
  if (!LV.fid || LV.review || e.ctrlKey || e.metaKey || e.altKey || (e.repeat && e.key !== " ")) return;
  const on = e.target.closest && e.target.closest("input, select, textarea, button, a, [contenteditable]");
  if (!$("#modal").classList.contains("hidden") || (on && on.offsetParent)) return;   // a hidden one that kept the focus doesn't count
  if (on && on.blur) on.blur();
  const press = sel => {
    const b = $(sel);
    if (!b || b.disabled || !b.offsetParent) return false;
    lvJolt(b, "lvPress", 140); SFX.ui("tap"); b.click(); return true;
  };
  const k = e.key.toLowerCase();
  let hit = false;
  if (k === " " || k === "enter") hit = press("#lvMile:not(.hidden) .go[data-lcardx]") || press("#lvHub:not(.hidden) [data-lcmd=continue]") || (k === " " && press("#lvCtl [data-lcmd=ball]"));
  else if (k === "o") hit = press("#lvCtl [data-lcmd=over]");
  else if (k === "s") hit = press("#lvCtl [data-lcmd=sim]");
  else if (k === "a") hit = press("#lvCtl [data-lauto]");
  else if (k === "p") hit = press("#lvCtl [data-lcmd=pause]");
  else if (k === "m") { SFX.toggle(); soundLabel(); LV.ctlKey = ""; if (LV.d) drawLive(LV.d); hit = true; }
  if (hit) e.preventDefault();
});
function openLive(fid, first, review = false) {   // review: a played match's scorecard, charts and ball by ball
  Object.assign(LV, { fid, tab: review ? "sum" : "bat", inn: null, d: null, change: false, menu: false, creaseKey: "", ctlKey: "", fieldKey: "", hubKey: "",
    balls: [], bn: 0, fetching: false, h2h: null, mileSeen: null, mileQ: [], card: null, tabKey: "", worm: "team", muMode: "bat", muSel: "", bbbWho: "", bbbAll: false, fieldAll: true, review,
    creaseOrder: [], scrub: {}, scrubSel: null, drag: null, gen: LV.gen + 1, busy: false, queued: null, viewKey: "", combo: 0, resultSeen: null,
    holdTo: 0, auto: false, autoWait: 0, landing: 0 });
  clearTimeout(LV.autoT);
  lvFxStop();
  let el = $("#liveScreen");
  if (!el) { el = document.createElement("div"); el.id = "liveScreen"; document.body.appendChild(el); }
  el.classList.remove("hidden"); document.body.classList.add("liveOpen");
  el.innerHTML = `<header class="lvTop"><div id="lvHead" class="lvHead"></div><div class="lvCtl" id="lvCtl"></div></header>
    <div class="lvBoard" id="lvBoard"></div>
    <div class="lvMain"><div class="lvLeft"><section class="panel pad lvCard"><div class="lvTabs" id="lvTabs"></div><div id="lvTable"></div></section>
        <section class="panel pad lvFeed"><div class="ph">Ball by ball</div><div id="lvOver"></div></section></div>
      <aside class="lvSide"><section class="panel pad lvCreaseSec"><div class="ph">At the crease <span id="lvFreeze"></span></div><div id="lvCrease"></div><div id="lvPart" class="lvPart"></div></section>
        <section class="panel pad lvBowlSec"><div class="ph">Bowling</div><div id="lvBowler"></div></section>
        <section class="panel pad lvFieldSec"><div id="lvField"></div></section></aside></div>
    <nav class="lvPanes" id="lvPanes" aria-label="Match screen">${LV_PANES.map(([k, t]) => `<button class="ghost" data-lpane="${k}">${t}</button>`).join("")}</nav>
    <div class="lvPick hidden" id="lvPick"></div><div class="lvHub hidden" id="lvHub"></div><div class="lvPick lvMile hidden" id="lvMile"></div>
    <div class="lvFx" id="lvFx" aria-hidden="true"></div>`;
  el.onclick = liveClick;
  lvPane(LV.pane);
  const tb = $("#lvTable", el);
  tb.onmousemove = e => { const t = !LV.drag && e.target.closest("[data-tip]"); t ? tip(e, t.dataset.tip) : hideTip(); };
  tb.onmouseleave = hideTip;
  const mi = $("#lvMile", el);
  mi.onmousemove = e => { const t = !LV.drag && e.target.closest("[data-tip]"); t ? tip(e, t.dataset.tip) : hideTip(); };
  mi.onmouseleave = hideTip;
  el.onmouseover = e => { const h = e.target.closest("[data-lhelp]"); if (h) lvHelpShow(h); };
  el.onmouseout = e => { if (e.target.closest("[data-lhelp]")) hideTip(); };
  lvGet(`/api/live/h2h?fixture=${encodeURIComponent(fid)}`).then(r => { if (LV.fid === fid) { LV.h2h = r; LV.tabKey = ""; if (LV.d) drawLive(LV.d); } }).catch(() => {});
  el.onchange = async e => {
    if (e.target.dataset.lfreeze) {
      try { drawLive(await lvPost("/api/live/orders", { fixture: LV.fid, batter: e.target.dataset.lfreeze, freeze: e.target.checked })); } catch (err) { toast(esc(err.message)); }
    }
    if (e.target.dataset.lsel) { LV[e.target.dataset.lsel] = e.target.value; lvDrawTable(LV.d); }
  };
  [tb, mi].forEach(lvScrubWire);
  if (first) drawLive(first);
  pollLive();
}
function closeLive() {
  const wasChallenge = !!(LV.d && LV.d.challenge);
  clearTimeout(LV.timer); clearTimeout(LV.autoT); LV.fid = null; LV.gen++; LV.auto = false; LV.holdTo = 0; lvFxStop();
  const el = $("#liveScreen"); if (el) el.classList.add("hidden");
  document.body.classList.remove("liveOpen");
  CACHE.clear();
  if (wasChallenge) return showStart("challenges");
  api("/api/status").then(s => { ST = s; header(); refresh(); });
}
// the screen without its ball log: a poll that brings nothing new is not drawn again
const lvViewKey = d => JSON.stringify(Object.assign({}, d, { log: undefined }));
function lvSchedule() {
  clearTimeout(LV.timer);
  if (LV.fid && !(LV.d && LV.d.done)) LV.timer = setTimeout(pollLive, LV.d && ["over", "sim"].includes(LV.d.mode) ? 300 : 700);
}
async function pollLive() {
  clearTimeout(LV.timer);
  if (!LV.fid) return;
  if (LV.busy) return lvSchedule();
  const g = LV.gen;
  try {
    const d = await lvGet(`/api/live?fixture=${encodeURIComponent(LV.fid)}&since=${LV.bn}`);
    // a command sent while this was on its way has the newer screen; an unchanged one is not drawn again
    if (g === LV.gen && !LV.busy && (lvViewKey(d) !== LV.viewKey || (d.log && d.log.balls.length) || !LV.d)) drawLive(d);
  } catch (e) { if (!LV.d) { toast(`<b>Match:</b> ${esc(e.message)}`); return closeLive(); } }
  lvSchedule();
}
const LV_PLAY = ["ball", "over", "sim", "auto", "continue"];
function lvTour() {
  setTimeout(() => { const d = LV.d; if (LV.fid && d && !LV.review && !d.hub && !d.waiting && !d.done && !d.error) tour("match"); }, 700);
}
async function liveCmd(cmd) {
  if (LV_PLAY.includes(cmd)) {
    if (LV.busy) { LV.queued = cmd; return; }              // pressed again before the reply: played straight after it
    LV.busy = true;
  }
  LV.gen++; clearTimeout(LV.timer);
  // "sim": the over lands at once, without playing its balls out one by one
  try { const r = await lvPost("/api/live/cmd", { fixture: LV.fid, cmd }); LV.instant = cmd === "sim"; drawLive(r); if (cmd === "continue") lvTour(); } catch (e) { toast(esc(e.message)); }
  LV.instant = false;
  if (LV_PLAY.includes(cmd)) LV.busy = false;
  const q = LV.queued, d = LV.d; LV.queued = null;
  if (q && d && !d.waiting && !d.hub && !d.done && LV.fid) return liveCmd(q);
  if (LV.auto && LV_PLAY.includes(cmd)) lvAutoNext((LV.landing || 0) + (LV_BEAT[d && d.format] || 400));
  lvSchedule();
}
async function liveFarm(pid) {
  try { drawLive(await lvPost("/api/live/orders", { fixture: LV.fid, farm: pid || null })); } catch (e) { toast(`<b>Can't:</b> ${esc(e.message)}`); }
}
async function livePick(kind, id) {
  LV.gen++;
  try { LV.change = false; drawLive(await lvPost("/api/live/pick", { fixture: LV.fid, kind, id })); lvTour(); } catch (e) { toast(`<b>Can't:</b> ${esc(e.message)}`); }
  lvSchedule();
}
async function liveField(bowler, field) {
  const F = LV.d && LV.d.fields, batter = F && F.batter && !LV.fieldAll ? F.batter : undefined;
  try { drawLive(await lvPost("/api/live/orders", { fixture: LV.fid, bowler, field, batter })); } catch (e) { toast(`<b>Can't:</b> ${esc(e.message)}`); }
}
// a phone held sideways shows one pane at a time (style.css): the middle, the scorecard or the commentary
const LV_PANES = [["play", "Middle"], ["card", "Scorecard"], ["feed", "Commentary"]];
function lvPane(k) {
  LV.pane = LV_PANES.some(([x]) => x === k) ? k : "play";
  const el = $("#liveScreen"); if (!el) return;
  el.dataset.pane = LV.pane;
  $$("#lvPanes [data-lpane]").forEach(b => b.classList.toggle("on", b.dataset.lpane === LV.pane));
  const main = $(".lvMain", el); if (main) main.scrollTop = 0;
}
function liveClick(e) {
  const h = e.target.closest("[data-lhelp]");
  if (h) { e.preventDefault(); e.stopPropagation(); return lvHelpShow(h); }     // a tap on a "?": its tip until the next tap
  hideTip();
  const t = e.target.closest("[data-lpane], [data-lvp], [data-lcmd],[data-ltab], [data-linn], [data-lpick], [data-lchange], [data-lclose], [data-lend], [data-lfield], [data-lfall], [data-lmenu], [data-lopt], [data-lreview], [data-lcard], [data-lcardx], [data-agg], [data-lfarm], [data-scrubx], [data-lsnd], [data-lauto], [data-chshare], [data-chagain], [data-chrestart], [data-lbug]");
  if (!t || t.disabled) return;
  e.preventDefault(); e.stopPropagation();
  if (e.detail && t.blur) t.blur();   // a mouse click: Space stays "next ball" (a picker's button is hidden, not removed, and kept the focus)
  if (t.dataset.lpane) return lvPane(t.dataset.lpane);
  if (t.dataset.lsnd !== undefined) { SFX.toggle(); soundLabel(); LV.ctlKey = ""; return drawLive(LV.d); }
  if (t.dataset.agg) { const [pid, v] = t.dataset.agg.split(":"); return liveAggr(pid, +v); }
  if (t.dataset.lfarm !== undefined) return liveFarm(t.dataset.lfarm);
  if (t.dataset.scrubx !== undefined) { LV.scrubSel = null; return lvScrubDraw(t.dataset.scrubx); }
  if (t.dataset.lcard) { const [k, n, id] = t.dataset.lcard.split(":"); LV.card = { kind: k, inn: +n, id }; return lvCard(); }
  if (t.dataset.lcardx !== undefined) { LV.card = LV.mileQ.shift() || null; return lvCard(); }
  if (t.dataset.lreview !== undefined) { LV.review = true; LV.tab = "sum"; LV.inn = null; LV.ctlKey = ""; LV.tabKey = ""; return drawLive(LV.d); }
  if (t.dataset.lvp) return liveProfile(t.dataset.lvp);
  if (t.dataset.lauto !== undefined) {
    if (t.dataset.lauto === "1") return lvAutoStart();
    lvAutoStop(); return liveCmd("pause");
  }
  if (t.dataset.lcmd) return liveCmd(t.dataset.lcmd);
  if (t.dataset.ltab) { LV.tab = t.dataset.ltab; return drawLive(LV.d); }
  if (t.dataset.linn) { LV.inn = +t.dataset.linn; return drawLive(LV.d); }
  if (t.dataset.lpick) { const [k, id] = t.dataset.lpick.split(":"); return livePick(k, id); }
  if (t.dataset.lfield) { const [b, f] = t.dataset.lfield.split(":"); return liveField(b, f); }
  if (t.dataset.lfall !== undefined) { LV.fieldAll = t.dataset.lfall === "1"; LV.fieldKey = null; return drawLive(LV.d); }
  if (t.dataset.lmenu !== undefined) { LV.menu = t.dataset.lmenu === "1"; return drawLive(LV.d); }
  if (t.dataset.lchange !== undefined) { LV.change = true; return drawLive(LV.d); }
  if (t.dataset.lclose !== undefined) { LV.change = false; return drawLive(LV.d); }
  if (t.dataset.lend !== undefined) return closeLive();
  if (t.dataset.chshare !== undefined) return chShare(LV.d.challenge.card);
  if (t.dataset.lbug !== undefined) return openReport();
  if (t.dataset.chagain !== undefined) return chPlay(LV.d.challenge.id, LV.d.challenge.side);
  if (t.dataset.chrestart !== undefined) {
    if (!confirm("Restart this challenge from the beginning? This attempt is thrown away and not recorded.")) return;
    return chPlay(LV.d.challenge.id, LV.d.challenge.side, LV.fid);
  }
  if (t.dataset.chboard !== undefined) return chBoard(t.dataset.chboard || null);
  if (t.dataset.lopt) { const [k, v] = t.dataset.lopt.split(":"); LV[k] = v === "1" ? true : v === "0" ? false : v; return lvDrawTable(LV.d); }
}
const lvBack = d => d && d.challenge ? "Back to challenges" : "Back to the game";
const lvName = (p, cls = "") => `<a class="pname ${cls}" data-lvp="${p.id}">${esc(p.name)}</a>`;
const lvNum = v => v == null ? "–" : v;
const lvStam = s => !s ? "" : `<span class="stam ${s.spent ? "out" : s.pct < 35 ? "low" : ""}" title="Stamina: ${s.pct}% left${s.spent ? ". Out of stamina: he needs a rest before he can bowl again" : ""}"><span class="stamBar"><i style="width:${s.pct}%"></i></span>${s.spent ? "Out of stamina" : `Stamina ${s.pct}%`}</span>`;
// aggression: ten gears, set at once on screen, then sent. Under each his strike rate, balls until out and average
// (from those two) from here, none highlighted: reading them is the manager's call
const AG_LBL = ["", "Dig in", "Dig in", "Careful", "Careful", "Steady", "Push on", "Go hard", "Go hard", "Swing", "All out"];
const AG_TIP = "Each level is a gear. Dropping a gear buys him more balls before he gets out, more so the better his Defense, at the cost of runs. Going up a gear buys runs, more so the better his Attack, at the cost of risk. His tempo is the gear where his average is best on his skills alone: about 3 in an ODI and 4 in a T20 or a Test for an average batter. That is slower than a side can afford to bat for long, since the normal pace is about 6.5 in limited overs and 5.5 in a Test, so the match decides how much average you give up for runs. A new batter scores more slowly at the same risk until he is set, and the bowler moves both runs and risk.";
const lvAvg = p => { const a = p.bpd * p.sr / 100; return a < 100 ? a.toFixed(1) : a.toFixed(0); };
const lvAgg = (b, extra = "", projHelp = "") => {
  const t = b.tempo_lvl, P = b.proj || [];
  const row = (lab, f) => `<span class="agLab">${lab}</span>${P.map(p => `<span>${f(p)}</span>`).join("")}`;
  return `<div class="agWrap"><div class="agHead"><span class="lab">Aggression${t != null ? ` · his tempo ${t.toFixed(1)}` : ""} ${lvHelp(AG_TIP)}</span>${extra}
    ${projHelp ? `<span class="agProjHelp sub2">Figures ${lvHelp(projHelp)}</span>` : ""}<b>${AG_LBL[b.aggr] || ""} · ${b.aggr}</b></div>
  <div class="agBtns" role="group" aria-label="Aggression for ${esc(b.name)}"><span class="agLab">Level</span>${[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(i =>
    `<button data-agg="${b.id}:${i}" class="${i <= b.aggr ? (i >= 8 ? "hot" : "on") : ""} ${i === b.aggr ? "cur" : ""}" aria-label="Aggression ${i}">${i}</button>`).join("")}</div>
  ${P.length ? `<div class="agProj">${row("SR", p => p.sr.toFixed(0))}${row("Balls", p => p.bpd.toFixed(0))}${row("Avg", lvAvg)}</div>` : ""}</div>`;
};
async function liveAggr(pid, v) {
  const b = LV.d && LV.d.crease.find(x => x.id === pid);
  if (!b || b.aggr === v) return;
  b.aggr = v; lvCrease(LV.d);
  try { await lvPost("/api/live/aggr", { fixture: LV.fid, batter: pid, value: v }); } catch (err) { toast(esc(err.message)); }
}
// the runs and wickets of the last five complete overs of the innings
function lvLast5(d) {
  const all = lvOversOf(d.current.inn), done = all.at(-1) && all.at(-1).legal < 6 ? all.slice(0, -1) : all, os = done.slice(-5);
  return os.length < 2 ? null : [os.reduce((a, o) => a + o.runs, 0), os.reduce((a, o) => a + o.wkts, 0), os.length];
}
// a field as a picture (engine/match/orders.py FIELDS): the ground from behind the bowler, the striker at the top, the
// 30-yard circle, the keeper and the nine fielders at named positions, for a right-hander (mirrored for a left-hander)
const FPOS = {
  slip: [45.6, 36.5, "First slip"], slip2: [42.8, 37.8, "Second slip"], slip3: [40.2, 39.4, "Third slip"], gully: [37, 42, "Gully"],
  silly: [45, 44.5, "Silly point"], shortleg: [55.2, 44.5, "Short leg"], legslip: [54.4, 36.5, "Leg slip"],
  point: [28, 46, "Point"], cover: [31, 57, "Cover"], xcover: [37.5, 64, "Extra cover"], midoff: [44, 69, "Mid-off"], midon: [56, 69, "Mid-on"],
  midwkt: [69, 57, "Midwicket"], sqleg: [72, 46, "Square leg"], shortfine: [62, 35, "Short fine leg"], shortthird: [37, 33, "Short third man"],
  thirdman: [27, 12, "Third man"], dpoint: [5, 46, "Deep point"], dcover: [10, 68, "Deep cover"], longoff: [37, 95, "Long-off"],
  longon: [63, 95, "Long-on"], cow: [81, 83, "Cow corner"], dmid: [90, 66, "Deep midwicket"], dsq: [95, 46, "Deep square leg"], fineleg: [73, 10, "Fine leg"],
};
const FDEEP = new Set(["thirdman", "dpoint", "dcover", "longoff", "longon", "cow", "dmid", "dsq", "fineleg"]);
// "deep>in": that fielder comes inside the circle when the restrictions allow fewer out (the last ones first)
const FIELD_SPOTS = {
  lo: { balanced: ["point", "xcover", "midoff", "midwkt", "thirdman", "dcover>cover", "longon>midon", "dsq>sqleg", "fineleg"],
    spread: ["point", "midoff", "midon", "sqleg", "dcover>cover", "longoff", "longon", "dmid", "dsq>shortfine"],
    ring: ["point", "cover", "xcover", "midoff", "midon", "midwkt", "sqleg", "shortthird", "fineleg"],
    close: ["slip", "slip2", "gully", "point", "shortleg", "midoff", "midon", "dsq", "thirdman"],
    off: ["slip", "point", "cover", "xcover", "midoff", "midon", "thirdman", "dcover", "longoff>gully"],
    leg: ["slip", "point", "midoff", "midon", "midwkt", "sqleg", "dsq", "fineleg", "dmid>shortleg"] },
  md: { balanced: ["slip", "slip2", "gully", "point", "cover", "midoff", "midon", "sqleg", "fineleg"],
    spread: ["slip", "point", "dpoint", "cover", "midoff", "midon", "dmid", "dsq", "fineleg"],
    ring: ["slip", "gully", "point", "cover", "xcover", "midoff", "midon", "midwkt", "sqleg"],
    close: ["slip", "slip2", "slip3", "gully", "silly", "shortleg", "legslip", "midoff", "fineleg"],
    off: ["slip", "slip2", "gully", "point", "cover", "xcover", "midoff", "midon", "fineleg"],
    leg: ["slip", "gully", "shortleg", "legslip", "sqleg", "midwkt", "midon", "dsq", "fineleg"] },
};
function fieldSpots(k, nOut = 5, multi = false) {
  const L = (multi ? FIELD_SPOTS.md : FIELD_SPOTS.lo)[k];
  if (!L) return [];
  const out = L.map(s => s.split(">")[0]);
  let deep = out.filter(s => FDEEP.has(s)).length;
  for (let i = L.length - 1; i >= 0 && deep > nOut; i--) if (L[i].includes(">")) { out[i] = L[i].split(">")[1]; deep--; }
  return out;
}
function fieldPic(k, { nOut = 5, multi = false, left = false } = {}) {
  const spots = fieldSpots(k, nOut ?? 5, multi);
  if (!spots.length) return "";
  const X = x => left ? 100 - x : x;
  const dot = (x, y, cls, t) => `<circle cx="${X(x)}" cy="${y}" r="3.3" class="${cls}"><title>${t}</title></circle>`;
  return `<svg class="fieldPic" viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="48.5" class="fpGround"/>
    <circle cx="50" cy="50" r="25" class="fpRing"/><rect x="47.6" y="40" width="4.8" height="20" rx="1" class="fpPitch"/>
    <text x="${left ? 92 : 8}" y="9" class="fpLab" text-anchor="${left ? "end" : "start"}">OFF</text><text x="${left ? 8 : 92}" y="9" class="fpLab" text-anchor="${left ? "start" : "end"}">LEG</text>
    <rect x="48.4" y="40.6" width="3.2" height="3" rx=".6" class="fpBat"><title>Striker</title></rect>
    ${dot(50, 35.5, "fpKeep", "Wicketkeeper")}${dot(50, 63, "fpBowl", "Bowler")}
    ${spots.map(s => dot(FPOS[s][0], FPOS[s][1], FDEEP.has(s) ? "fpF deep" : "fpF", FPOS[s][2])).join("")}</svg>`;
}
function lvHubShown(d) {
  const q = d.waiting;
  if (LV.review && !d.error) return false;
  return !!(d.hub || (q && (q.kind === "toss" || q.kind === "follow_on")) || d.done || d.error || LV.menu || (!d.innings.length && !q));
}
function drawLive(d) {
  if (!d || !LV.fid) return;
  if (d.challenge && d.challenge.attempt) chKeep(d.challenge.attempt);
  let fresh = [];
  if (d !== LV.d) LV.viewKey = lvViewKey(d);
  LV.gapMs = LV_GAP[d.format] || 190;
  $("#liveScreen").style.setProperty("--lvGap", LV.gapMs + "ms");
  if (d.log) {                       // the balls since the last reply: animated and heard unless the screen is just opening
    const had = LV.bn, got = lvTake(d.log);
    delete d.log;
    if (got && got.length) lvFxStop(true);           // the last batch still playing out: it lands at once
    if (got && had && got.length <= 15 && !d.restoring && !LV.review && !LV.instant) fresh = got;   // more is a catch-up, not an over
    if (got && got.length) lvMilestones(d, fresh.length);
  }
  LV.d = d;
  $("#liveScreen").dataset.fmt = d.format;
  const myBat = d.my_bat, myBowl = d.my_bowl;
  const inns = d.innings, curN = d.current.inn, view = inns.find(c => c.n === (LV.inn || curN)) || inns.at(-1);
  // top bar: scores, chase, controls
  const sc = c => `<span class="lvScore ${c.n === curN && !d.done ? "on" : ""}"><b>${esc(c.team)}</b> ${c.runs}${c.wkts < 10 ? "/" + c.wkts : ""}${c.declared ? "d" : ""} <span class="sub2">(${c.overs})</span></span>`;
  const cc = inns.find(c => c.n === curN), crr = cc && cc.balls && !d.done ? `<span class="chip">CRR ${(6 * cc.runs / cc.balls).toFixed(2)}</span>` : "";
  const ch = d.chase && !d.done ? `<span class="chip">Need ${d.chase.need}${d.chase.balls != null ? ` from ${d.chase.balls} balls` : " to win"}${d.chase.rate != null ? ` · RRR ${d.chase.rate}` : ""}</span>` : "";
  const rn = d.rain_notes || [], wet = rn.length && !d.done ? `<span class="chip warn" title="${esc(rn.join(" · "))}">${icon("rain", "wxIcon")}${esc(rn.at(-1).replace(/^[^.]*\. /, ""))}</span>` : "";
  const T = d.days, lead = T && T.lead && !d.chase ? `<span class="chip">${esc(T.lead.team)} ${T.lead.runs >= 0 ? `lead by ${T.lead.runs}` : `trail by ${-T.lead.runs}`}</span>` : "";
  const dayLine = T ? `<div class="lvDay"><b>Day ${T.day} of ${T.of}</b> · ${T.session} session · ${T.overs_left_today} overs left today
      ${T.brk ? `<span class="chip warn">${esc(T.brk)}</span>` : ""}${d.toss ? `<span class="sub2">${esc(d.toss)}</span>` : ""}</div>` : (d.toss ? `<div class="lvDay sub2">${esc(d.toss)}</div>` : "");
  const busy = !!d.waiting || !!d.hub || d.done;
  $("#lvHead").innerHTML = `<div class="lvTitle"><span class="liveTag">Captain</span><b>${esc(d.fixture.home_name)} v ${esc(d.fixture.away_name)}</b>
      <span class="sub2">${esc(d.fixture.comp_name)} · ${esc(d.fixture.stage)} · ${FMT[d.format]}</span></div>
    <div class="lvScores">${inns.map(sc).join("") || `<span class="sub2">The toss is first</span>`} ${crr} ${ch} ${wet} ${lead}</div>${dayLine}`;
  const landing = fresh.length > 0, board = cc && (!d.done || landing);   // the board stays while the last balls land
  const l5 = board ? lvLast5(d) : null;
  $("#lvBoard").innerHTML = board ? `<div class="panel lvBig"><div class="lvBigScore">${badge(cc.team_id, cc.team, "md")}<span class="num" id="lvNum"><span id="lvRuns">${cc.runs}</span><i>/</i><span id="lvWk">${cc.wkts}</span></span><span class="ovs">${cc.overs} ov</span></div>
      ${d.chase ? `<div class="lvSticker">Need ${d.chase.need}<small>${d.chase.balls != null ? `off ${d.chase.balls} balls` : "to win"}</small></div>`
        : T && T.lead ? `<div class="lvSticker">${esc(T.lead.team)}<small>${T.lead.runs >= 0 ? `lead by ${T.lead.runs}` : `trail by ${-T.lead.runs}`}</small></div>` : ""}
      <div class="lvRates2">${cc.balls ? `<span>Run rate</span><b>${(6 * cc.runs / cc.balls).toFixed(2)}</b>` : ""}${d.chase && d.chase.rate != null ? `<span>Req rate</span><b>${d.chase.rate}</b>` : ""}
        ${l5 ? `<span>Last ${l5[2]} ov</span><b>${l5[0]}/${l5[1]}</b>` : ""}</div></div>` : "";
  const canDeclare = d.multi && myBat && !d.done && T && T.can_declare, canNew = d.multi && myBowl && T && T.new_ball_due && !d.done;
  $("#liveScreen").classList.toggle("lvReview", !!LV.review);
  const playing = ["over", "sim"].includes(d.mode) && !busy && !LV.auto;
  const ctlKey = [busy, playing, d.restoring, canDeclare, T && T.declare_req, canNew, T && T.newball_req, d.between, LV.review, SFX.on, LV.auto, !!d.challenge && !d.done].join("|");
  const snd = `<button class="ghost lvSnd ${SFX.on ? "" : "off"}" data-lsnd title="Sound effects (M)" aria-pressed="${SFX.on}">${SFX.on ? "Sound on" : "Sound off"}</button>`;
  if (ctlKey !== LV.ctlKey && LV.review) {
    LV.ctlKey = ctlKey;
    $("#lvCtl").innerHTML = `${d.result ? `<span class="verdict sm">${esc(d.result)}</span>` : ""}<button class="go" data-lend>${lvBack(d)} ${icon("play")}</button>`;
  } else if (ctlKey !== LV.ctlKey) {           // rebuilt only when it changes, so a click is not lost to a redraw
    LV.ctlKey = ctlKey;
    $("#lvCtl").innerHTML = `${d.restoring ? `<span class="sub2">Picking up the match…</span>` : ""}
      ${snd}<button class="ghost" data-lmenu="1">Match centre</button>
      ${d.challenge && !d.done ? `<button class="ghost" data-chrestart title="Start this challenge again from the beginning, with a fresh draw">Restart</button>` : ""}
      ${canDeclare ? `<button class="ghost ${T.declare_req ? "on" : ""}" data-lcmd="declare" title="Declared at the end of this over">${T.declare_req ? "Declaring at end of over · undo" : "Declare"}</button>` : ""}
      ${canNew ? `<button class="ghost ${T.newball_req ? "on" : ""}" data-lcmd="newball" title="${d.between ? "Taken for the over about to start" : "Taken at the start of the next over"}">${T.newball_req ? `New ball ${d.between ? "this" : "next"} over · undo` : `Take the new ball (${T.ball_age} ov old)`}</button>` : ""}
      ${LV.auto ? `<span class="chip acc lvAutoTag">Autoplay</span><button class="go" data-lauto="0" title="Stops after this ball (A)">Stop autoplay <kbd>A</kbd></button>`
        : `<button class="ghost" data-lcmd="ball" ${busy || playing ? "disabled" : ""} title="Bowls one ball (Space)">Next ball <kbd>Space</kbd></button>
      ${playing ? `<button class="go" data-lcmd="pause">Stop after this ball</button>`
        : `<button class="go" data-lcmd="over" ${busy ? "disabled" : ""} title="Plays to the end of the over ball by ball, stopping if a wicket falls (O)">End of over ${icon("play")} <kbd>O</kbd></button>`}
      ${playing ? "" : `<button class="ghost" data-lcmd="sim" ${busy ? "disabled" : ""} title="Plays to the end of the over at once, stopping if a wicket falls (S)">Simulate over <kbd>S</kbd></button>`}
      <button class="ghost" data-lauto="1" ${d.done || d.error ? "disabled" : ""} title="Keeps playing over after over, the AI making your calls: bowling changes, who comes in, batting aggression, fields${d.multi ? ", declarations and the new ball" : ""} (A)">Autoplay <kbd>A</kbd></button>`}`;
  }
  // scorecard tabs
  LV.names = {}; Object.values(d.xis).forEach(xi => xi.forEach(p => LV.names[p.id] = p.name));
  const oneInn = LV.tab === "sum" || LV.tab === "xi" || (LV.tab === "worm" && LV.worm === "team") || (LV.tab === "man" && !d.multi);
  $("#lvTabs").innerHTML = `${seg("lvTabSeg", LV_TABS, LV.tab)}
    ${inns.length > 1 && !oneInn ? `<span class="lvInns">${inns.map(c => `<button class="ghost sm ${view && c.n === view.n ? "on" : ""}" data-linn="${c.n}">${esc(c.team)}${d.multi ? ` ${c.n > 2 ? "2nd" : "1st"}` : ""}</button>`).join("")}</span>` : ""}`;
  $$("#lvTabSeg button").forEach(b => b.dataset.ltab = b.dataset.v);
  lvDrawTable(d);
  if (LV.review) { lvHub(d); lvPicker(d); lvSyncBalls(d); return; }
  // this over (or, before its first ball, the last one); the balls just bowled pop in one after another
  const overNo = d.current.over + 1;
  const chip = lvBallChip, last = fresh.at(-1);
  const inOver = last ? fresh.filter(b => b.inn === last.inn && b.over === last.over).length : 0;
  const popIn = (c, j, row) => {             // the row's last chips are the balls just bowled
    const k = j - (row.length - Math.min(inOver, row.length));
    return k < 0 ? chip(c) : chip(c).replace(`class="ball `, `style="--i:${fresh.length - inOver + k}" class="ball fresh `);
  };
  const lastLine = !d.over.length && d.last_over.length ? `<div class="sub2 lvLast">Last over ${d.last_over.map((c, j, row) => popIn(c, j, row)).join("")}</div>` : "";
  fresh.forEach(b => b.fresh = true);
  $("#lvOver").innerHTML = `<div class="lvFeedHead"><span class="sub2">${d.over.length ? `Over ${overNo}${d.between ? " complete" : ""}` : inns.length ? `Over ${d.between ? d.upcoming_over : overNo} about to start` : ""}</span>
      <div class="lvChips">${d.over.map((b, j, row) => popIn(b.chip, j, row)).join("") || `<span class="sub2">New over</span>`}</div>${lastLine}${lvRecent(d)}</div>
    ${lvFeed(d)}`;
  fresh.forEach(b => delete b.fresh);
  lvCrease(d);
  lvBowlerPanel(d);
  if (landing) LV.holdTo = performance.now() + lvFxEnd(fresh.length);
  lvOverlays(d);
  lvSyncBalls(d);
  if (fresh.length) lvFx(fresh, d);
  if (LV.resultSeen === null) LV.resultSeen = !!d.result;  // opened on a finished match: no fanfare
  else if (d.result && !LV.resultSeen) { LV.resultSeen = true; lvFxAt(fresh.length, () => SFX.play(d.winner == null ? "draw" : d.winner === d.team ? "win" : "lose", d.format)); }
  LV.landing = landing ? lvFxEnd(fresh.length) : 0;
  if (LV.auto && (d.done || d.error)) lvAutoStop();
}
// what comes at the end of the balls just bowled (the innings break, the result, the new batter, the bowler to pick)
// waits until their chips have all landed
function lvOverlays(d) {
  const wait = LV.holdTo - performance.now();
  if (wait > 0 && !LV.review) {
    $("#lvPick").classList.add("hidden"); $("#lvHub").classList.add("hidden"); LV.hubKey = "";
    lvFxIn(wait, () => { LV.holdTo = 0; if (LV.d) { lvPicker(LV.d); lvHub(LV.d); } }, true);
    return;
  }
  lvPicker(d); lvHub(d);
}
// autoplay: over after over, the server's AI making his calls ("auto"), each over once the last one has landed;
// the match centre and a milestone card stay up a moment, the toss and the follow-on are his
const LV_BEAT = { t20: 450, odi: 400, test: 300 };
function lvAutoStart() {
  if (!LV.fid || !LV.d || LV.d.done || LV.review) return;
  LV.auto = true; LV.autoWait = 0; LV.ctlKey = ""; drawLive(LV.d);
  lvAutoStep();
}
function lvAutoStop(note) {
  if (!LV.auto) return;
  LV.auto = false; clearTimeout(LV.autoT); LV.ctlKey = "";
  if (note) toast(note, 3000, "notify");
  if (LV.d) drawLive(LV.d);
}
function lvAutoNext(ms) { clearTimeout(LV.autoT); if (LV.auto && LV.fid) LV.autoT = setTimeout(lvAutoStep, Math.max(0, ms)); }
function lvAutoStep() {
  const d = LV.d;
  if (!LV.auto || !LV.fid || !d) return;
  if (d.done || d.error) return lvAutoStop();
  if (LV.busy || LV.holdTo > performance.now()) return lvAutoNext(250);
  const q = d.waiting, now = performance.now();
  if (q && (q.kind === "toss" || q.kind === "follow_on")) return lvAutoStop("<b>Autoplay stopped:</b> this call is yours.");
  if (LV.card || d.hub) {                      // let it be read, then go on
    if (!LV.autoWait) { LV.autoWait = now + (d.hub ? 2600 : 2200); return lvAutoNext(LV.autoWait - now); }
    if (now < LV.autoWait) return lvAutoNext(LV.autoWait - now);
    LV.autoWait = 0;
    if (LV.card) { LV.card = LV.mileQ.shift() || null; lvCard(); return lvAutoNext(LV.card ? 0 : 300); }
    return liveCmd("continue");
  }
  LV.autoWait = 0;
  liveCmd("auto");
}
// the pair at the crease in a fixed order: a new batter takes the place of the one he replaced, the other keeps his
function lvPairOrder(prev, ids) {
  if (prev.length === 2 && ids.every(x => prev.includes(x))) return prev;
  const stay = prev.find(x => ids.includes(x));
  if (prev.length === 2 && stay) { const fresh = ids.find(x => x !== stay); return prev.map(x => x === stay ? stay : fresh); }
  return ids;
}
const SET_WORD = g => g < 0.2 ? "New at the crease" : g < 0.45 ? "Getting his eye in" : g < 0.7 ? "Set" : "Well set";
// a "?" beside a control: its explanation in full sentences, shown on hover or on a tap (liveClick)
const lvHelp = t => `<span class="lvHelp" role="button" tabindex="0" aria-label="${esc(t)}" data-lhelp="${esc(t)}">?</span>`;
function lvHelpShow(h) {
  const r = h.getBoundingClientRect(), t = $("#tip");
  t.innerHTML = esc(h.dataset.lhelp); t.style.display = "block";
  const w = t.offsetWidth, ht = t.offsetHeight;
  t.style.left = Math.max(8, Math.min(r.left - 10, innerWidth - w - 8)) + "px";
  t.style.top = (r.bottom + 8 + ht > innerHeight ? Math.max(8, r.top - ht - 8) : r.bottom + 8) + "px";
}
const SETTLED_HELP = "This is how confident he is. It grows with every ball he faces and with his score. It also moves with his last 10 balls: runs and well-hit shots push it up, while plays and misses, edges and let-offs pull it down. His control this innings counts too. It rises slowly and is very hard to fill, and drinks, a session break or stumps take a little away. A confident batter gets a little more out of every gear.";
const lvSettled = g => g == null ? "" : `<div class="lvMeter">
  <span class="lab">Settled ${lvHelp(SETTLED_HELP)}</span><span class="mBar"><i style="width:${Math.round(100 * g)}%"></i></span><b>${Math.round(100 * g)}%</b><span class="sub2">${SET_WORD(g)}</span></div>`;
// the bowler's threat to this batter now (tactics.threat, log): his quality here, less tiredness, rhythm against the batter's read
const THREAT = [[0.15, "Dangerous spell", "bad"], [0.05, "Testing", "warn"], [-0.05, "Ordinary", ""], [-0.15, "Below par", "good"], [-9, "There for the taking", "good"]];
function lvThreat(t, bw) {
  if (t == null || !bw) return "";
  const [, word, cls] = THREAT.find(([x]) => t > x);
  return `<span class="chip ${cls}">${esc(bw.name.split(" ").at(-1))}: ${word}</span>${lvHelp(`This is how dangerous ${bw.name} is to him now. It is the bowler's quality in these conditions, less his tiredness, and his rhythm against how well the batter has read him. Against a dangerous spell, going hard costs more and digging in saves more. A weak or tired bowler can be attacked for less risk, and a bowler who is hit is taken off sooner.`)}`;
}
const lvFarmBtn = b => `<button class="ghost sm lvFarm ${b.farm ? "on" : ""}" data-lfarm="${b.farm ? "" : b.id}">${b.farm ? "Keeping the strike · stop" : "Keep the strike"}</button>${lvHelp("Use this when batting with the tail. He turns down singles before the over's last ball and looks for one off it, and his partner tries to give him the strike back. It costs some singles, and a forced single can end in a run out.")}`;
const FREEZE_HELP = "When his aggression is frozen, he keeps one level for every bowler. When it is unfrozen, the level you set applies against the bowler on now, and it is remembered for that bowler.";
function lvProjHelp(d, b, bwOn) {
  return `The figures under each level are what this ball should bring on average at that level: his strike rate, the balls he would last before getting out, and the average the two make together. `
    + `They take in his game, his confidence and his tiredness now${b.field ? `, and the ${b.field.name.toLowerCase()} field he faces` : ""}. `
    + (bwOn ? `They are against ${bwOn.name} as he is now, which means his quality on this pitch with this ball, his tiredness and his rhythm.` : "They are against an average bowler.")
    + (!b.frozen && d.bowler ? ` Because his aggression is unfrozen, the level you set applies only against ${d.bowler.name}.` : "");
}
function lvCrease(d) {
  const myBat = d.my_bat;
  $("#lvFreeze").innerHTML = "";
  LV.creaseOrder = lvPairOrder(LV.creaseOrder, d.crease.map(b => b.id));
  const pair = LV.creaseOrder.map(id => d.crease.find(b => b.id === id)).filter(Boolean);
  const key = pair.map(b => b.id).join("|") + (myBat ? ":m" : "");
  if (key !== LV.creaseKey) {                  // one card per batter, kept in its place while the same pair is in
    LV.creaseKey = key;
    $("#lvCrease").innerHTML = pair.map(b => `<div class="lvBat" data-bid="${b.id}"><div class="lvBatInfo"></div></div>`).join("");
  }
  const bwOn = d.my_bowl && d.between ? d.next_bowler || d.bowler : d.bowler;
  pair.forEach(b => {
    const box = $(`#lvCrease [data-bid="${b.id}"] .lvBatInfo`); if (!box) return;
    const n = b.now || { runs: 0, balls: 0, fours: 0, sixes: 0 }, c = b.career || {};
    box.parentElement.classList.toggle("striker", !!b.striker);
    const faced = myBat && b.field ? `<span class="lvFaced sub2">Their field: <span class="chip">${esc(b.field.name)}</span>
        <span class="lvFacedPic">${fieldPic(b.field.key, { nOut: d.n_out, multi: d.multi, left: /^l/i.test(b.bat_hand || "") })}</span>${b.field.desc ? lvHelp(b.field.desc) : ""}</span>` : "";
    const freeze = myBat ? `<span class="lvFreezeBox"><label class="lvFreeze"><input type="checkbox" data-lfreeze="${b.id}" ${b.frozen ? "checked" : ""}> Freeze</label>${lvHelp(FREEZE_HELP)}</span>` : "";
    box.innerHTML = `<div class="lvBatTop"><div class="pcName">${lvName(b)}${b.striker ? `<span class="chip acc">on strike</span>` : ""}${/^l/i.test(b.bat_hand || "") ? `<span class="chip">left-handed</span>` : ""}</div>
      <div class="lvNow"><b>${n.runs}</b> <span class="sub2">(${n.balls})</span> · ${n.fours}×4 ${n.sixes}×6 · SR ${n.balls ? (100 * n.runs / n.balls).toFixed(0) : "–"}</div></div>
      ${lvSettled(b.settled)}
      <div class="lvThreatRow">${lvThreat(b.threat, bwOn)}${myBat ? lvFarmBtn(b) : ""}${faced}</div>
      ${myBat ? lvAgg(b, freeze, b.proj ? lvProjHelp(d, b, bwOn) : "") : ""}
      ${lvVsLine(d, b.id)}
      <div class="sub2">${FMT[d.format]} career: ${lvNum(c.inns)} inns · ${lvNum(c.runs)} runs · avg ${lvNum(c.avg)} · SR ${lvNum(c.sr)} · HS ${lvNum(c.hs)}</div>
      <div class="lvRates"><span>Bat ${R(b.bat, b.bat_conf)}</span>${Object.entries(b.bat_ratings || {}).filter(([k]) => k !== "ability").map(([k, v]) => `<span>${ATTR[k] || k} ${R(v, (b.conf || {})[k])}</span>`).join("")}</div>`;
  });
}
function lvBowlerCard(d, bw, label) {
  const n = bw.now || { overs: "0", maidens: 0, runs: 0, wkts: 0, balls: 0 }, c = bw.career || {}, T = d.days;
  return `<div class="pcName">${lvName(bw)}<span class="sub2">${label}</span></div>
    <div class="sub2">${esc(bw.style || bw.role || "")}</div>
    <div class="lvNow"><b>${n.overs}-${n.maidens}-${n.runs}-${n.wkts}</b> <span class="sub2">econ ${n.balls ? (6 * n.runs / n.balls).toFixed(2) : "–"}</span> ${lvStam(bw.stamina)}</div>
    ${lvSpellLine(d, bw.id)}
    <div class="sub2">${FMT[d.format]} career: ${lvNum(c.bwk)} wkts · avg ${lvNum(c.bavg)} · econ ${lvNum(c.econ)} · SR ${lvNum(c.bsr)} · best ${lvNum(c.best)}</div>
    <div class="lvRates"><span>Bowl ${R(bw.bowl_r)}</span>${Object.entries(bw.bowl_ratings || {}).map(([k, v]) => `<span>${ATTR[k] || k} ${R(v, (bw.conf || {})[k])}</span>`).join("")}</div>`;
}
// the ball in use (engine/match/flow.py): its condition, 100% new; an ODI has one at each end
function lvBallState(d) {
  const B = d.ball;
  if (!B || !d.innings.length || d.done) return "";
  const pct = Math.round(100 * B.h);
  const word = B.reverse ? "Old and rough: reversing for the quicks" : B.h >= 0.8 ? "New: hard, swinging and seaming, coming onto the bat"
    : B.h >= 0.55 ? "Still hard: some movement" : B.h >= 0.35 ? "Softening: less movement, harder to time" : "Old and soft: little movement, hard to hit";
  const help = `This is the ball's condition, where 100% is new. A hard new ball swings and seams for the quicks and comes onto the bat. It softens with every ball and with every run hit into the outfield${B.multi ? ", and an old, rough ball reverses" : ""}. The mark on the bar is the innings' average ball, ${Math.round(100 * B.mean)}%.`;
  return `<div class="lvMeter lvBallSt">
    <span class="lab">Ball ${lvHelp(help)}</span><span class="mBar"><i style="width:${pct}%"></i><s style="left:${Math.round(100 * B.mean)}%"></s></span><b>${pct}%</b>
    <span class="sub2">${word} · ${B.overs} overs old${B.two ? ` · ball at the other end ${Math.round(100 * B.other)}%` : ""}</span></div>`;
}
function lvBowlerPanel(d) {
  const myBowl = d.my_bowl, bw = d.bowler, nb = d.next_bowler;
  let html;
  if (myBowl && d.between && !d.done) {         // the over is done: the next over's man first, with his numbers
    html = `<div class="lvNext"><b>Over ${d.upcoming_over}</b>${nb ? "" : `<span class="sub2">you choose</span>`}<button class="ghost sm" data-lchange>Change bowler</button></div>
      ${nb ? lvBowlerCard(d, nb, "bowls next, at this end") : ""}
      ${bw && (!nb || bw.id !== nb.id) ? `<div class="lvPrev sub2">Last over: ${lvName(bw)} ${bw.now ? `${bw.now.overs}-${bw.now.maidens}-${bw.now.runs}-${bw.now.wkts}` : ""} ${lvStam(bw.stamina)}</div>` : ""}`;
  } else if (bw) {
    const nextLine = myBowl && !d.done ? `<div class="lvNext">Over ${d.upcoming_over}: ${nb ? `<b>${lvName(nb)}</b> ${lvStam(nb.stamina)}` : `<span class="sub2">you choose</span>`}
        <button class="ghost sm" data-lchange>Change bowler</button></div>` : "";
    html = nextLine + lvBowlerCard(d, bw, d.between ? "bowled the last over" : "bowling");
  } else html = `<div class="sub2">The first over is about to start.</div>`;
  $("#lvBowler").innerHTML = lvBallState(d) + html;
  // the field for this (or the next over's) bowler
  const F = d.fields, fk = F ? JSON.stringify(F) + !!LV.fieldAll + d.n_out : "";
  if (fk !== LV.fieldKey) {                     // rebuilt only when it changes, so a click is not lost to a redraw
    LV.fieldKey = fk;
    const all = LV.fieldAll || !F || !F.batter, shown = F && F.set;    // highlighted: the field he bowls to the striker with
    const sk = F && d.crease.find(b => b.id === F.batter), pic = { nOut: d.n_out, multi: d.multi, left: !!sk && /^l/i.test(sk.bat_hand || "") };
    const help = `The figures under each field are his expected economy, strike rate and average with it. They take in his stamina, his rhythm and the stage of the innings, against an average batter on an average pitch. `
      + `The pictures are drawn from behind the bowler, ${pic.left ? "for the left-handed striker" : "for a right-handed striker"}.${d.multi ? "" : ` ${d.n_out} fielders are allowed outside the circle now.`}`;
    $("#lvField").innerHTML = !F ? "" : `<div class="lvFieldHead"><span class="ph" style="margin:0">Field for ${esc(F.name)} ${lvHelp(help)}</span>
        ${d.multi ? "" : `<span class="sub2">${d.n_out} out</span>`}</div>
      ${F.batter ? `<div class="seg lvFieldTo"><button class="${all ? "on" : ""}" data-lfall="1">To every batter</button><button class="${all ? "" : "on"}" data-lfall="0">Only to ${esc(F.batter_name)}${F.own ? " (own field)" : ""}</button></div>` : ""}
      ${F.now !== F.set ? `<div class="sub2 warnText">${esc((F.options.find(o => o.key === F.set) || {}).why_not || "")}: balanced field for now.</div>` : ""}
      <div class="lvFields">${F.options.map(o => `<button class="lvFld ${o.key === shown ? "on" : ""}" data-lfield="${F.bowler}:${o.key}" ${o.why_not ? "disabled" : ""}
          title="${esc(o.why_not || o.desc)}"><b>${esc(o.name)}${o.fit ? ` <span class="chip ${o.fit === "good" ? "good" : "warn"}">${o.fit === "good" ? "suits him" : "poor fit"}</span>` : ""}</b>${fieldPic(o.key, pic)}
          <span class="sub2">${o.why_not ? esc(o.why_not) : `econ ${o.proj.econ} · SR ${o.proj.sr} · avg ${o.proj.avg}`}</span></button>`).join("")}</div>`;
  }
}
// ── the match ball by ball: charts, partnerships, spells and matchups, all from /api/live/balls ──
const LV_TABS = [["bat", "Batting"], ["bowl", "Bowling"], ["sum", "Summary"], ["xi", "Teams"], ["bbb", "Ball by ball"], ["man", "Manhattan"], ["worm", "Worm"],
  ["part", "Partnerships"], ["spell", "Spells"], ["mu", "Matchups"]];
const LV_SIDE = ["#2340ff", "#ff6a13"];                       // first and second side to bat, as in the impact chart
const LV_BATC = ["#22b8e0", "#f59e0b", "#a78bfa", "#3ddc97", "#ff6ec7", "#e9d8ae"];   // batters 1-6 in order of coming in
// a batch of deliveries from the server (/api/live/balls, or the "log" a match reply carries) into LV.balls -> the
// balls that are new to the page, or null when the batch does not join on (fetched again by lvSyncBalls)
function lvTake(r) {
  if (r.since === 0) { LV.balls = []; LV.bn = 0; }       // from the start (the first batch, or a rebuilt match)
  if (r.since > LV.bn) return null;
  const rows = r.balls.slice(LV.bn - r.since).map(a => ({ inn: a[0], over: a[1], ball: a[2], bat: a[3], non: a[4], bowl: a[5], runs: a[6], ext: a[7], legal: !!a[8], wkt: !!a[9], how: a[10], comm: a[11], drama: a[12], before: a[13] || [], after: a[14] || [] }));
  LV.balls.push(...rows);
  LV.bn = Math.max(LV.bn, r.n);
  return rows;
}
async function lvSyncBalls(d) {
  if (LV.fetching || !LV.fid || d.pos === LV.bn) return;
  LV.fetching = true;
  try {
    lvTake(await lvGet(`/api/live/balls?fixture=${encodeURIComponent(LV.fid)}&since=${d.pos < LV.bn ? 0 : LV.bn}`));
  } catch (e) { return; } finally { LV.fetching = false; }
  lvMilestones(d);
  if (LV.d) drawLive(LV.d);
}
const lvNm = id => (LV.names && LV.names[id]) || "?";
const lvConc = b => b.runs + (b.legal ? 0 : b.ext);              // byes are not the bowler's
const lvFaced = b => b.how !== "wide";
const lvCredited = b => b.wkt && !/run out/i.test(b.how || "");
const lvOv = l => `${Math.floor(l / 6)}${l % 6 ? "." + l % 6 : ""}`;
const lvSR = (r, b) => b ? (100 * r / b).toFixed(1) : "–";
function lvChipOf(b) {
  if (b.wkt) return "W";
  if (!b.legal) { const t = b.how === "wide" ? "wd" : "nb", n = b.ext + b.runs; return n <= 1 ? t : n + t; }
  if (b.ext) return b.ext + "b";
  return (b.runs ? String(b.runs) : "·") + (b.drama ? LV_MARK[b.drama] || "!" : "");
}
// how dangerously he is living (engine/match/shot.py MOMENT_TIER): ! out of control, !! dangerous (yellow),
// !!! should have been out (orange); wickets are red
const LV_DRAMA = { beaten: "beaten", mistimed: "mistimed", edge: "edged, safe", pads: "struck on the pad", "lbw shout": "lbw shout",
  "no man's land": "in the air, safe", dropped: "dropped", "missed stumping": "stumping missed", "not given": "plumb, not given", "missed run out": "run out missed" };
const LV_MARK = { edge: "!!", pads: "!!", "lbw shout": "!!", "no man's land": "!!", dropped: "!!!", "missed stumping": "!!!", "not given": "!!!", "missed run out": "!!!" };
// a ball as a scorecard site calls it: "Bumrah to Head, FOUR, full outside off, Head drives it through the covers",
// the moment's chip after it and a wicket's dismissal below
function lvBallText(b) {
  const res = b.wkt ? `<b class="badText">OUT</b>` : !b.legal ? esc(b.how) + (b.runs ? `, ${b.runs} off the bat` : "") + (b.ext > 1 && b.how === "wide" ? ` (${b.ext})` : "")
    : b.ext ? `${b.ext} bye${b.ext > 1 ? "s" : ""}` : { 4: "<b>FOUR</b>", 6: "<b>SIX</b>", 0: "no run" }[b.runs] || `${b.runs} run${b.runs > 1 ? "s" : ""}`;
  const mk = b.drama ? LV_MARK[b.drama] || "!" : "";
  const dr = b.drama ? ` <span class="drama dr${mk.length}">${mk} ${esc(LV_DRAMA[b.drama] || b.drama)}</span>` : "";
  return `${esc(lvNm(b.bowl))} to ${esc(lvNm(b.bat))}, ${res}${b.comm ? ", " + esc(b.comm) : ""}${dr}`
    + (b.wkt ? `<span class="bbComm">${esc(b.how)}</span>` : "");
}
const lvBallChip = c => {
  const n = (c.match(/!+$/) || [""])[0].length, nb = c.match(/^(\d+)nb$/);
  const bd = nb && { 5: " b4", 7: " b6" }[nb[1]] || "";    // a four or six off a no-ball takes the boundary's colour
  return `<span class="ball b${c.replace(/[^a-z0-9]/gi, "")}${bd}${n ? " dr" + n : ""}">${esc(c)}</span>`;
};
// side comments between balls (commentary.feed): their own rows, after-notes above the ball and before-notes below
// it, since the feed reads latest first
const lvNotes = ns => (ns || []).map(t => `<div class="lvNote">${esc(t)}</div>`).join("");
const lvBallLine = b => lvNotes((b.after || []).slice().reverse()) + `<div class="ballLine ${b.wkt ? "wk" : b.runs >= 4 ? "bd" : ""}${b.fresh ? " fresh" : ""}"><span class="bbN">${b.over}.${b.ball}</span><span>${lvBallText(b)}</span></div>` + lvNotes(b.before);
function lvFeed(d) {                       // under the scorecard: this over and the three before it, ball by ball with commentary, latest first
  const os = lvOversOf(d.current.inn).slice(-4).reverse();
  if (!os.length) return d.over.length ? `<div class="lvFeedLines">${d.over.slice().reverse().map(b => lvNotes((b.after || []).slice().reverse()) + `<div class="ballLine"><span>${esc(b.text)}${b.comm ? ", " + esc(b.comm) : ""}</span></div>` + lvNotes(b.before)).join("")}</div>` : "";
  return `<div class="lvFeedLines">${os.map(o => `<div class="lvFeedOver"><div class="sub2 lvFeedOvHead">Over ${o.over + 1} · ${esc(lvNm(o.bowl))} · ${o.runs} run${o.runs === 1 ? "" : "s"}${o.wkts ? `, ${o.wkts} wkt${o.wkts > 1 ? "s" : ""}` : ""}</div>
    ${o.balls.slice().reverse().map(lvBallLine).join("")}</div>`).join("")}</div>`;
}
function lvOversOf(n) {                    // the innings over by over, with the score at the end of each
  const out = []; let runs = 0, wk = 0, L = 0, cur = null;
  for (const b of LV.balls) {
    if (b.inn !== n) continue;
    if (!cur || cur.over !== b.over) { cur = { over: b.over, bowl: b.bowl, balls: [], runs: 0, conc: 0, wkts: 0, cw: 0, legal: 0 }; out.push(cur); }
    cur.balls.push(b); cur.runs += b.runs + b.ext; cur.conc += lvConc(b); cur.wkts += b.wkt; cur.cw += lvCredited(b); cur.legal += b.legal;
    runs += b.runs + b.ext; wk += b.wkt; L += b.legal; cur.score = runs; cur.wk = wk; cur.L = L;
  }
  return out;
}
function lvPartsOf(n) {                   // a: the batter shown on the left, b: on the right; a new batter takes the side of the man he replaced
  const ps = []; let p = null, last = null;
  for (const b of LV.balls) {
    if (b.inn !== n) continue;
    if (!p) {
      let [x, y] = [b.bat, b.non];
      const stay = last && (last.out === last.a ? last.b : last.a);
      if (stay && (b.bat === stay || b.non === stay)) {
        const fresh = b.bat === stay ? b.non : b.bat;
        [x, y] = last.out === last.a ? [fresh, stay] : [stay, fresh];
      }
      p = { a: x, b: y, runs: 0, balls: 0, ext: 0, r: {}, f: {}, open: true }; ps.push(p);
    }
    p.runs += b.runs + b.ext; p.balls += b.legal; p.ext += b.ext;
    p.r[b.bat] = (p.r[b.bat] || 0) + b.runs;
    if (lvFaced(b)) p.f[b.bat] = (p.f[b.bat] || 0) + 1;
    if (b.wkt) { p.out = b.bat; p.open = false; last = p; p = null; }
  }
  return ps;
}
function lvSpellsOf(n) {                   // bowler -> spells (a spell ends when he misses his next turn at that end)
  const by = {};
  for (const o of lvOversOf(n)) {
    const sp = by[o.bowl] || (by[o.bowl] = []), last = sp.at(-1);
    let s = last;
    if (!last || o.over - last.end > 2) { s = { start: o.over, end: o.over, legal: 0, runs: 0, wkts: 0, maidens: 0, overs: [] }; sp.push(s); }
    s.end = o.over; s.legal += o.legal; s.runs += o.conc; s.wkts += o.cw; s.maidens += o.legal === 6 && o.conc === 0; s.overs.push(o);
  }
  return by;
}
const lvFig = s => `${lvOv(s.legal)}-${s.maidens}-${s.runs}-${s.wkts}`;
function lvVs(bat, bowl) {                 // this match, every innings
  const m = { balls: 0, runs: 0, outs: 0, dots: 0 };
  for (const b of LV.balls) {
    if (b.bat !== bat || b.bowl !== bowl) continue;
    if (lvFaced(b)) { m.balls++; m.dots += !b.runs; }
    m.runs += b.runs; m.outs += lvCredited(b);
  }
  return m;
}
function lvCareer(bat, bowl) {
  const r = LV.h2h && LV.h2h.pairs && (LV.h2h.pairs[bat] || {})[bowl];
  return r ? { balls: r[0], runs: r[1], outs: r[2], dots: r[3] } : null;
}
function lvVsLine(d, bid) {
  const bw = d.bowler; if (!bw) return "";
  const m = lvVs(bid, bw.id), c = lvCareer(bid, bw.id);
  return `<div class="sub2 lvVs">v ${esc(bw.name)}: today <b>${m.runs}</b> (${m.balls})${m.outs ? " · out" : ""}
    · career ${c ? `<b>${c.runs}</b> (${c.balls}), ${c.outs} out${c.outs === 1 ? "" : "s"}, SR ${lvSR(c.runs, c.balls)}` : LV.h2h && LV.h2h.available === false ? "no data" : "never met"}</div>`;
}
function lvSpellLine(d, bid) {
  const sp = (lvSpellsOf(d.current.inn)[bid] || []).at(-1);
  if (!sp) return "";
  const live = d.current.over - sp.end <= 2;
  return `<div class="sub2">${live ? "This spell" : "Last spell"}: <b>${lvFig(sp)}</b> · ${sp.overs.length} over${sp.overs.length > 1 ? "s" : ""} · econ ${sp.legal ? (6 * sp.runs / sp.legal).toFixed(2) : "–"}</div>`;
}
function lvRecent(d) {
  const all = lvOversOf(d.current.inn), done = all.at(-1) && all.at(-1).legal < 6 ? all.slice(0, -1) : all, os = done.slice(-5);
  if (os.length < 2) return "";
  const r = os.reduce((a, o) => a + o.runs, 0), w = os.reduce((a, o) => a + o.wkts, 0), L = os.reduce((a, o) => a + o.legal, 0);
  return `<div class="sub2 lvRecent">Last ${os.length} overs: <b>${r}/${w}</b> · RR ${L ? (6 * r / L).toFixed(2) : "–"}</div>`;
}
function lvPartLine(d) {
  const p = lvPartsOf(d.current.inn).at(-1);
  if (!p || !p.open || d.done) return "";
  return `Partnership <b>${p.runs}</b> (${p.balls}) · ${esc(lvNm(p.a))} ${p.r[p.a] || 0}, ${esc(lvNm(p.b))} ${p.r[p.b] || 0}`;
}
function lvDrawTable(d) {
  if (!d) return;
  const inns = d.innings, view = inns.find(c => c.n === (LV.inn || d.current.inn)) || inns.at(-1), el = $("#lvTable");
  $("#lvPart").innerHTML = lvPartLine(d);
  if (LV.tab === "xi") { LV.tabKey = ""; el.innerHTML = lvTeams(d); return; }
  if (!view) { el.innerHTML = `<div class="empty">The match is about to start.</div>`; LV.tabKey = ""; return; }
  if (["bat", "bowl", "sum"].includes(LV.tab)) {
    LV.tabKey = "";
    el.innerHTML = LV.tab === "bat" ? lvBatting(d, view) : LV.tab === "bowl" ? lvBowling(view, d) : lvSummary(d);
    return;
  }
  // charts and tables of the balls: rebuilt only when something they show changes, so hovers and lists hold still
  const key = [LV.tab, view.n, LV.bn, !!LV.h2h, LV.worm, LV.muMode, LV.muSel, LV.bbbWho, LV.bbbAll, d.done, d.crease.map(b => b.id).join(), d.bowler && d.bowler.id].join("|");
  if (key === LV.tabKey) return;
  LV.tabKey = key;
  if (!LV.balls.length) { el.innerHTML = `<div class="empty">${d.pos ? `<span class="spinner"></span>` : "No balls bowled yet."}</div>`; return; }
  el.innerHTML = { bbb: lvBbb, man: lvManhattan, worm: lvWorm, part: lvParts, spell: lvSpells, mu: lvMatchups }[LV.tab](d, view);
  $$("svg[data-scrub]", el).forEach(x => lvScrubDraw(x.dataset.scrub));      // a selection survives the next ball
}
const lvSideCol = (d, team) => LV_SIDE[d.innings.length && team === d.innings[0].team_id ? 0 : 1];
const lvInnLabel = (d, c) => `${esc(c.team)}${d.multi ? ` ${c.n > 2 ? "2nd" : "1st"} inns` : ""}`;
function lvTicks(hi, n = 5) {
  const raw = Math.max(hi, 1) / n, p = Math.pow(10, Math.floor(Math.log10(raw))), s = [1, 2, 5, 10].find(k => k * p >= raw) * p, out = [];
  for (let t = 0; t <= hi + 1e-9; t += s) out.push(t);
  return out;
}
function lvBarPath(x, y0, top, w) {            // rounded at the data end only, anchored to the baseline
  const h = y0 - top, r = Math.min(3, w / 2, h);
  return h <= 0 ? "" : `M${x},${y0} V${top + r} Q${x},${top} ${x + r},${top} H${x + w - r} Q${x + w},${top} ${x + w},${top + r} V${y0} Z`;
}
function lvFrame(W_, H, pl, pr, pt, pb, hi, xs, xLab) {      // grid, y ticks, x labels
  const Y = v => pt + (1 - v / hi) * (H - pt - pb);
  return lvTicks(hi).map(t => `<line x1="${pl}" x2="${W_ - pr}" y1="${Y(t)}" y2="${Y(t)}" stroke="${t ? "var(--line)" : "var(--line2)"}"/>
      <text x="${pl - 6}" y="${Y(t) + 3.5}" font-size="10" fill="var(--muted)" text-anchor="end">${t}</text>`).join("")
    + xs.map(([x, l]) => `<text x="${x}" y="${H - pb + 14}" font-size="10" fill="var(--muted)" text-anchor="middle">${l}</text>`).join("")
    + `<text x="${W_ - pr}" y="${H - 1}" font-size="10" fill="var(--faint)" text-anchor="end">${xLab}</text>`;
}
const lvXStep = n => n <= 20 ? 1 : n <= 50 ? 5 : n <= 120 ? 10 : 20;
const lvMaxOvers = d => d.multi ? 1 : ({ t20: 20, odi: 50 }[d.format] || 1);
function lvManhattan(d, view) {
  const S = (d.multi ? [view] : d.innings).map(c => ({ c, col: lvSideCol(d, c.team_id), overs: lvOversOf(c.n) }));
  const nOv = Math.max(lvMaxOvers(d), ...S.map(s => s.overs.length ? s.overs.at(-1).over + 1 : 0));
  const hi = Math.max(8, ...S.flatMap(s => s.overs.map(o => o.runs))) * 1.18;
  const W_ = 960, H = 280, pl = 34, pr = 8, pt = 12, pb = 28, slot = (W_ - pl - pr) / nOv, k = S.length;
  const bw = Math.max(1.5, Math.min(16, (slot - 2) / k - (k > 1 ? 2 : 0))), y0 = H - pb, Y = v => pt + (1 - v / hi) * (H - pt - pb);
  const st = lvXStep(nOv), xs = [];
  for (let i = st === 1 ? 0 : st - 1; i < nOv; i += st) xs.push([pl + (i + 0.5) * slot, i + 1]);
  const marks = S.map((s, j) => s.overs.map(o => {
    const x = pl + o.over * slot + (slot - k * bw - (k - 1) * 2) / 2 + j * (bw + 2), top = Y(o.runs);
    return `<path d="${lvBarPath(x, y0, top, bw)}" fill="${s.col}"/>`
      + Array.from({ length: o.wkts }, (_, i) => `<circle cx="${x + bw / 2}" cy="${top - 6 - i * 8}" r="${Math.max(2.5, Math.min(4, bw / 2))}" fill="var(--bad)" stroke="var(--panelSolid)" stroke-width="1.5"/>`).join("");
  }).join("")).join("");
  const hits = Array.from({ length: nOv }, (_, i) => {
    const rows = S.map(s => { const o = s.overs.find(x => x.over === i); return o ? `<br><b>${lvInnLabel(d, s.c)}</b>: ${o.runs} run${o.runs === 1 ? "" : "s"}${o.wkts ? `, ${o.wkts} wkt` : ""} · ${esc(lvNm(o.bowl))} · ${o.score}/${o.wk}` : ""; }).join("");
    return rows ? `<rect class="hitcol" x="${pl + i * slot}" y="${pt}" width="${slot}" height="${H - pt - pb}" data-tip="${esc(`Over ${i + 1}${rows}`)}"/>` : "";
  }).join("");
  return `<svg class="lvSvg" viewBox="0 0 ${W_} ${H}">${lvFrame(W_, H, pl, pr, pt, pb, hi, xs, "overs · runs per over")}${hits}<g class="nohit">${marks}</g></svg>
    <div class="legend">${S.map(s => `<span class="lg"><i class="sw" style="background:${s.col}"></i>${lvInnLabel(d, s.c)} ${s.c.runs}/${s.c.wkts}</span>`).join("")}
      <span class="lg"><i class="sw" style="background:var(--bad);border-radius:50%"></i>Wicket</span><span class="lg">Hover an over</span></div>
    ${lvOverTable(d, S)}`;
}
function lvOverTable(d, S) {                   // the chart as a table
  const n = Math.max(...S.map(s => s.overs.length ? s.overs.at(-1).over + 1 : 0));
  return `<details class="lvMore"><summary class="sub2">Runs per over as a table</summary><div class="tableWrap flat"><table class="t lvT"><thead><tr><th>Over</th>
    ${S.map(s => `<th class="num">${lvInnLabel(d, s.c)}</th><th class="num">Score</th>`).join("")}</tr></thead><tbody>
    ${Array.from({ length: n }, (_, i) => `<tr><td>${i + 1}</td>${S.map(s => { const o = s.overs.find(x => x.over === i);
      return o ? `<td class="num">${o.runs}${o.wkts ? ` <span class="badText">${"W".repeat(o.wkts)}</span>` : ""}</td><td class="num sub2">${o.score}/${o.wk}</td>` : `<td></td><td></td>`; }).join("")}</tr>`).join("")}</tbody></table></div></details>`;
}
function lvWorm(d, view) {
  const ctl = `<div class="lvChartCtl">${["team", "player"].map(k => `<button class="ghost sm ${LV.worm === k ? "on" : ""}" data-lopt="worm:${k}">${k === "team" ? "Teams" : "Batters"}</button>`).join("")}</div>`;
  return ctl + (LV.worm === "team" ? lvTeamWorm(d) : lvBatWorm(d, view));
}
function lvTeamWorm(d) {
  const S = d.innings.map(c => {             // runs and wickets after each legal ball (extras off a no-ball or wide count with the next)
    const r = [0], w = [0], wk = []; let run = 0, out = 0;
    for (const b of LV.balls) if (b.inn === c.n) {
      run += b.runs + b.ext; out += b.wkt;
      if (b.legal) { r.push(run); w.push(out); }
      if (b.wkt) wk.push([(r.length - 1) / 6, run, b]);
    }
    r[r.length - 1] = run; w[w.length - 1] = out;
    return { c, r, w, wk, col: lvSideCol(d, c.team_id), dash: d.multi && c.n > 2, label: lvInnLabel(d, c), kind: "team", per: 6 };
  });
  const maxO = Math.max(lvMaxOvers(d), ...S.map(s => (s.r.length - 1) / 6));
  const target = !d.multi && d.innings.length > 1 ? d.innings[0].runs + 1 : null;
  const hi = Math.max(20, target || 0, ...S.map(s => s.r.at(-1))) * 1.08;
  const W_ = 960, H = 300, pl = 40, pr = 80, pt = 12, pb = 28, X = o => pl + o / maxO * (W_ - pl - pr), Y = v => pt + (1 - v / hi) * (H - pt - pb);
  const st = lvXStep(maxO), xs = []; for (let i = st; i <= maxO; i += st) xs.push([X(i), i]);
  const lines = S.map(s => `<polyline points="${s.r.map((y, i) => `${X(i / 6).toFixed(1)},${Y(y).toFixed(1)}`).join(" ")}" fill="none" stroke="${s.col}" stroke-width="2" ${s.dash ? `stroke-dasharray="6 4"` : ""} stroke-linejoin="round"/>
      ${s.wk.map(([x, y, b]) => `<circle cx="${X(x)}" cy="${Y(y)}" r="4" fill="${s.col}" stroke="var(--panelSolid)" stroke-width="2" data-tip="${esc(`<b>${esc(lvNm(b.bat))}</b> out at ${y} · ${esc(b.how)} · ${b.over}.${b.ball}`)}"/>`).join("")}
      <text x="${X((s.r.length - 1) / 6) + 6}" y="${Y(s.r.at(-1)) + 4}" font-size="11" fill="var(--ink2)">${esc(teamCode(s.c.team))} ${s.c.runs}/${s.c.wkts}</text>`).join("");
  const tgt = target ? `<line x1="${pl}" x2="${W_ - pr}" y1="${Y(target)}" y2="${Y(target)}" stroke="var(--muted)" stroke-dasharray="3 4"/><text x="${pl + 4}" y="${Y(target) - 5}" font-size="10" fill="var(--muted)">Target ${target}</text>` : "";
  const hits = Array.from({ length: Math.ceil(maxO) }, (_, i) => {
    const rows = S.map(s => {
      const k = Math.min(6 * (i + 1), s.r.length - 1);
      return k > 6 * i ? `<br><b>${s.label}</b>: ${s.r[k]}/${s.w[k]}` : "";
    }).join("");
    return rows ? `<rect class="hitcol" x="${X(i)}" y="${pt}" width="${X(i + 1) - X(i)}" height="${H - pt - pb}" data-tip="${esc(`After ${i + 1} over${i ? "s" : ""}${rows}`)}"/>` : "";
  }).join("");
  const sc = lvScrubReg("team", { series: S, W_, H, pl, pr, pt, pb, max: maxO, hi });
  return `<svg class="lvSvg" viewBox="0 0 ${W_} ${H}" ${sc}>${lvFrame(W_, H, pl, pr, pt, pb, hi, xs, "overs · runs")}${hits}${tgt}${lines}<g class="scrubG"></g></svg>
    <div class="scrubOut" data-scrubout="team"></div>
    <div class="legend">${S.map(s => `<span class="lg"><i class="sw" style="background:${s.col}"></i>${s.label}</span>`).join("")}<span class="lg">Dots are wickets · click a spot for the score then, drag for the score over a stretch</span></div>`;
}
// each batter of an innings ball by ball: his runs after each ball he faced, and the score then
function lvBatSeries(n) {
  const S = {}, order = []; let tr = 0, tw = 0;
  for (const b of LV.balls) {
    if (b.inn !== n) continue;
    for (const id of [b.bat, b.non]) if (id && !S[id]) { S[id] = { id, r: [0], tr: [tr], tw: [tw], runs: 0, f: 0, out: null }; order.push(id); }
    tr += b.runs + b.ext; tw += b.wkt;
    const s = S[b.bat];
    s.runs += b.runs;
    if (lvFaced(b)) { s.f++; s.r.push(s.runs); s.tr.push(tr); s.tw.push(tw); }
    else s.r[s.r.length - 1] = s.runs;
    if (b.wkt) s.out = b;
  }
  return { S, order };
}
function lvBatWorm(d, view) {
  const { S, order } = lvBatSeries(view.n);
  const L = order.map((id, i) => Object.assign(S[id], { col: LV_BATC[i] || "var(--faint)", i, label: esc(lvNm(id)), kind: "bat", per: 1 })).filter(s => s.f);
  if (!L.length) return `<div class="empty">Nobody has faced a ball yet.</div>`;
  const maxB = Math.max(12, ...L.map(s => s.f)), hi = Math.max(10, ...L.map(s => s.runs)) * 1.08;
  const W_ = 960, H = 300, pl = 40, pr = 110, pt = 12, pb = 28, X = v => pl + v / maxB * (W_ - pl - pr), Y = v => pt + (1 - v / hi) * (H - pt - pb);
  const xs = lvTicks(maxB, 8).filter(Boolean).map(t => [X(t), t]);
  const pts = s => s.r.map((y, i) => `${X(i).toFixed(1)},${Y(y).toFixed(1)}`).join(" ");
  const lines = [...L].reverse().map(s => `<g class="wl"><polyline points="${pts(s)}" fill="none" stroke="${s.col}" stroke-width="2" stroke-linejoin="round"/>
      <circle cx="${X(s.f)}" cy="${Y(s.runs)}" r="4" fill="${s.out ? "var(--panelSolid)" : s.col}" stroke="${s.col}" stroke-width="2"/>
      <polyline points="${pts(s)}" fill="none" stroke="transparent" stroke-width="12"
        data-tip="${esc(`<b>${esc(lvNm(s.id))}</b> ${s.runs}${s.out ? "" : "*"} (${s.f}) · SR ${lvSR(s.runs, s.f)}${s.out ? `<br>${esc(s.out.how)}` : ""}`)}"/></g>`).join("");
  const labels = L.filter(s => s.i < LV_BATC.length).map(s => `<text x="${X(s.f) + 7}" y="${Y(s.runs) + 4}" font-size="11" fill="var(--ink2)">${esc(lvNm(s.id).split(" ").at(-1))} ${s.runs}${s.out ? "" : "*"}</text>`).join("");
  const id = `bat${view.n}`, sc = lvScrubReg(id, { series: L, W_, H, pl, pr, pt, pb, max: maxB, hi });
  return `<svg class="lvSvg" viewBox="0 0 ${W_} ${H}" ${sc}>${lvFrame(W_, H, pl, pr, pt, pb, hi, xs, "balls faced · runs")}${lines}${labels}<g class="scrubG"></g></svg>
    <div class="scrubOut" data-scrubout="${id}"></div>
    <div class="legend">${L.map(s => `<span class="lg"><i class="sw" style="background:${s.col}"></i>${esc(lvNm(s.id))} ${s.runs}${s.out ? "" : "*"} (${s.f})</span>`).join("")}<span class="lg">Hollow end: out · click a batter's line for his score then, drag along it for a stretch</span></div>`;
}
// clicking a worm: the score at that ball; dragging: the score over the stretch between (LV.scrub: the charts on screen)
function lvScrubReg(id, cfg) { LV.scrub[id] = cfg; return `data-scrub="${id}"`; }
function lvScrubIdx(cfg, s, vx) {
  const x = (vx - cfg.pl) / (cfg.W_ - cfg.pl - cfg.pr) * cfg.max;
  return Math.max(0, Math.min(s.r.length - 1, Math.round(x * s.per)));
}
function lvScrubPt(svg, e) {
  const m = svg.getScreenCTM();
  return m ? new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse()) : null;
}
function lvScrubWire(box) {
  box.addEventListener("pointerdown", e => {
    const svg = e.target.closest("svg[data-scrub]"), cfg = svg && LV.scrub[svg.dataset.scrub];
    if (!cfg || e.button !== 0) return;
    const p = lvScrubPt(svg, e); if (!p) return;
    const Y = v => cfg.pt + (1 - v / cfg.hi) * (cfg.H - cfg.pt - cfg.pb);
    let si = 0, best = Infinity;                // the line nearest the pointer where it was pressed
    cfg.series.forEach((s, k) => { const dy = Math.abs(Y(s.r[lvScrubIdx(cfg, s, p.x)]) - p.y); if (dy < best) { best = dy; si = k; } });
    const i = lvScrubIdx(cfg, cfg.series[si], p.x);
    LV.drag = { id: svg.dataset.scrub, si, svg };
    LV.scrubSel = { id: svg.dataset.scrub, si, a: i, b: i };
    svg.setPointerCapture(e.pointerId);
    hideTip(); e.preventDefault();
    lvScrubDraw(LV.drag.id);
  });
  box.addEventListener("pointermove", e => {
    const g = LV.drag; if (!g) return;
    const cfg = LV.scrub[g.id], p = cfg && lvScrubPt(g.svg, e); if (!p) return;
    const i = lvScrubIdx(cfg, cfg.series[g.si], p.x);
    if (i !== LV.scrubSel.b) { LV.scrubSel.b = i; lvScrubDraw(g.id); }
  });
  const up = () => { LV.drag = null; };
  box.addEventListener("pointerup", up);
  box.addEventListener("pointercancel", up);
}
function lvScrubDraw(id) {
  const svg = $(`svg[data-scrub="${id}"]`), out = $(`[data-scrubout="${id}"]`), cfg = LV.scrub[id], sel = LV.scrubSel;
  if (!svg || !cfg) return;
  const g = $(".scrubG", svg), s = sel && sel.id === id && cfg.series[sel.si];
  if (!s) { g.innerHTML = ""; if (out) out.innerHTML = ""; return; }
  const n = s.r.length - 1, lo = Math.min(n, sel.a, sel.b), hi = Math.min(n, Math.max(sel.a, sel.b));
  const X = i => cfg.pl + i / s.per / cfg.max * (cfg.W_ - cfg.pl - cfg.pr), Y = v => cfg.pt + (1 - v / cfg.hi) * (cfg.H - cfg.pt - cfg.pb);
  const vline = i => `<line x1="${X(i)}" x2="${X(i)}" y1="${cfg.pt}" y2="${cfg.H - cfg.pb}" class="scrubLine"/>`;
  const mark = i => `<circle cx="${X(i)}" cy="${Y(s.r[i])}" r="5" fill="${s.col}" stroke="var(--panelSolid)" stroke-width="2"/>`;
  g.innerHTML = (hi > lo ? `<rect x="${X(lo)}" y="${cfg.pt}" width="${X(hi) - X(lo)}" height="${cfg.H - cfg.pt - cfg.pb}" class="scrubBand"/>${vline(lo)}` : "")
    + vline(hi) + (hi > lo ? mark(lo) : "") + mark(hi);
  const pl = (k, w) => `${k} ${w}${k === 1 ? "" : "s"}`;
  let txt;
  if (s.kind === "team") {
    const sc = i => `${s.r[i]}/${s.w[i]}`;
    txt = hi === lo ? `<b>${s.label}</b> after ${lvOv(hi)} overs: <b>${sc(hi)}</b>${hi ? ` · run rate ${(6 * s.r[hi] / hi).toFixed(2)}` : ""}`
      : `<b>${s.label}</b>, overs ${lvOv(lo)} to ${lvOv(hi)}: <b>${pl(s.r[hi] - s.r[lo], "run")}</b>, ${pl(s.w[hi] - s.w[lo], "wicket")} off ${pl(hi - lo, "ball")} · run rate ${(6 * (s.r[hi] - s.r[lo]) / (hi - lo)).toFixed(2)} <span class="sub2">(${sc(lo)} to ${sc(hi)})</span>`;
  } else {
    const sc = i => `${s.tr[i]}/${s.tw[i]}`;
    txt = hi === lo ? `<b>${s.label}</b> after ${pl(hi, "ball")}: <b>${s.r[hi]}</b>${hi ? ` · SR ${lvSR(s.r[hi], hi)}` : ""} <span class="sub2">· the score then ${sc(hi)}</span>`
      : `<b>${s.label}</b>, balls ${lo + 1} to ${hi}: <b>${s.r[hi] - s.r[lo]}</b> off ${pl(hi - lo, "ball")} · SR ${lvSR(s.r[hi] - s.r[lo], hi - lo)} <span class="sub2">(${s.r[lo]} to ${s.r[hi]}; the score ${sc(lo)} to ${sc(hi)})</span>`;
  }
  if (out) out.innerHTML = `${txt} <a class="more" data-scrubx="${id}">Clear</a>`;
}
const lvNth = i => `${i + 1}${i < 3 ? ["st", "nd", "rd"][i] : "th"}`;
function lvParts(d, view) {
  const ps = lvPartsOf(view.n);
  if (!ps.length) return `<div class="empty">No partnerships yet.</div>`;
  const mx = Math.max(10, ...ps.map(p => p.runs)), best = ps.reduce((a, p) => p.runs > a.runs ? p : a, ps[0]);
  const live = view.n === d.current.inn && !d.done;
  return `<div class="lvParts">${ps.map((p, i) => {
    const ra = p.r[p.a] || 0, rb = p.r[p.b] || 0, w = v => (100 * v / mx).toFixed(2);
    return `<div class="lvPRow ${p.open && live ? "on" : ""}">
      <div class="lvPLab"><b>${lvNth(i)} wkt</b><span class="sub2">${p.open ? (live ? "at the crease" : "unbroken") : `${esc(lvNm(p.out))} out`}</span></div>
      <div class="lvPBody"><div class="lvPNames"><span>${lvName({ id: p.a, name: lvNm(p.a) })} ${ra} <span class="sub2">(${p.f[p.a] || 0})</span></span>
          <span><b>${p.runs}</b> <span class="sub2">(${p.balls} balls${p.balls ? `, RR ${(6 * p.runs / p.balls).toFixed(2)}` : ""})</span></span>
          <span>${lvName({ id: p.b, name: lvNm(p.b) })} ${rb} <span class="sub2">(${p.f[p.b] || 0})</span></span></div>
        <div class="lvPBar" data-tip="${esc(`${esc(lvNm(p.a))} ${ra} · ${esc(lvNm(p.b))} ${rb} · extras ${p.ext}`)}"><i style="width:${w(ra)}%;background:${LV_SIDE[0]}"></i><i style="width:${w(p.ext)}%;background:var(--faint)"></i><i style="width:${w(rb)}%;background:${LV_SIDE[1]}"></i></div></div></div>`;
  }).join("")}</div>
  <div class="legend"><span class="lg"><i class="sw" style="background:${LV_SIDE[0]}"></i>Batter on the left</span><span class="lg"><i class="sw" style="background:var(--faint)"></i>Extras</span>
    <span class="lg"><i class="sw" style="background:${LV_SIDE[1]}"></i>Batter on the right</span><span class="lg">A batter keeps his side through each wicket; the new man takes the side of the one he replaced</span>
    <span class="lg">Best: ${best.runs} for the ${lvNth(ps.indexOf(best))} wicket</span></div>`;
}
function lvSpells(d, view) {
  const by = lvSpellsOf(view.n), live = view.n === d.current.inn && !d.done;
  const ids = view.bowling.map(b => b.id).filter(id => by[id]);
  if (!ids.length) return `<div class="empty">No overs bowled yet.</div>`;
  const mx = Math.max(6, ...ids.flatMap(id => by[id].flatMap(s => s.overs.map(o => o.conc))));
  const spark = s => `<svg class="lvSpark" viewBox="0 0 ${s.overs.length * 9} 28" width="${s.overs.length * 9}" height="28">${s.overs.map((o, i) =>
    `<path d="${lvBarPath(i * 9 + 1, 27, 27 - 25 * Math.max(o.conc, 0.4) / mx, 7)}" fill="${o.cw ? "var(--bad)" : "var(--cyan)"}" data-tip="${esc(`Over ${o.over + 1}: ${o.conc} run${o.conc === 1 ? "" : "s"}${o.cw ? `, ${o.cw} wkt` : ""}`)}"/>`).join("")}</svg>`;
  return `<div class="tableWrap flat"><table class="t lvT"><thead><tr><th>Bowler</th><th>Spells</th><th class="num">Innings</th><th class="num">Dots</th><th class="num">4s</th><th class="num">6s</th><th class="num">Wd</th><th class="num">Nb</th></tr></thead><tbody>
    ${ids.map(id => {
      const sp = by[id], balls = LV.balls.filter(b => b.inn === view.n && b.bowl === id), all = view.bowling.find(b => b.id === id);
      const legal = balls.filter(b => b.legal).length, dots = balls.filter(b => b.legal && !b.runs && !b.ext).length;
      const on = live && d.bowler && d.bowler.id === id;
      return `<tr class="${on ? "atCrease" : ""}"><td>${lvName({ id, name: lvNm(id) })}${on ? ` <span class="chip acc">on</span>` : ""}</td>
        <td><div class="lvSpells">${sp.map((s, k) => `<span class="lvSpell ${live && k === sp.length - 1 && d.current.over - s.end <= 2 ? "cur" : ""}">
          ${spark(s)}<span><b>${lvFig(s)}</b><span class="sub2"> ov ${s.start + 1}${s.end > s.start ? "–" + (s.end + 1) : ""}</span></span></span>`).join("")}</div></td>
        <td class="num"><b>${all.overs}-${all.maidens}-${all.runs}-${all.wkts}</b><div class="sub2">econ ${all.balls ? (6 * all.runs / all.balls).toFixed(2) : "–"}</div></td>
        <td class="num">${dots}<div class="sub2">${legal ? Math.round(100 * dots / legal) : 0}%</div></td>
        <td class="num">${balls.filter(b => b.runs === 4).length}</td><td class="num">${balls.filter(b => b.runs === 6).length}</td>
        <td class="num">${all.wides}</td><td class="num">${all.noballs}</td></tr>`;
    }).join("")}</tbody></table></div>
    <div class="legend"><span class="lg"><i class="sw" style="background:var(--cyan)"></i>Runs off each over</span><span class="lg"><i class="sw" style="background:var(--bad)"></i>Wicket in the over</span><span class="lg">A spell ends when he misses his next turn at his end</span></div>`;
}
function lvMatchups(d, view) {
  // this innings: batter x bowler
  const bats = [], bowls = [];
  for (const b of LV.balls) if (b.inn === view.n) {
    if (!bats.includes(b.bat)) bats.push(b.bat);
    if (b.non && !bats.includes(b.non)) bats.push(b.non);
    if (!bowls.includes(b.bowl)) bowls.push(b.bowl);
  }
  const cell = (x, y) => {
    let r = 0, n = 0, w = false;
    for (const b of LV.balls) if (b.inn === view.n && b.bat === x && b.bowl === y) { r += b.runs; n += lvFaced(b); w = w || lvCredited(b); }
    return n || w ? `<td class="num" data-tip="${esc(`${esc(lvNm(x))} v ${esc(lvNm(y))}: ${r} off ${n}${w ? ", out" : ""}`)}">${r}<span class="sub2">(${n})</span>${w ? ` <span class="badText">W</span>` : ""}</td>` : `<td class="num sub2">·</td>`;
  };
  const grid = `<div class="ph">This innings · runs (balls) off each bowler</div><div class="tableWrap flat"><table class="t lvT"><thead><tr><th></th>${bowls.map(y => `<th class="num">${esc(lvNm(y).split(" ").at(-1))}</th>`).join("")}</tr></thead>
    <tbody>${bats.map(x => `<tr><td>${lvName({ id: x, name: lvNm(x) })}</td>${bowls.map(y => cell(x, y)).join("")}</tr>`).join("")}</tbody></table></div>`;
  // one player against the other side: this match and career
  const batSide = d.xis[view.team_id] || [], bowlSide = (Object.entries(d.xis).find(([t]) => t !== view.team_id) || [])[1] || [];
  const byBat = LV.muMode === "bat", mine = byBat ? batSide : bowlSide, other = byBat ? bowlSide : batSide;
  const live = view.n === d.current.inn && !d.done, striker = d.crease.find(b => b.striker);
  const def = byBat ? (live && striker && striker.id) || bats[0] : (live && d.bowler && d.bowler.id) || bowls[0];
  const sel = mine.some(p => p.id === LV.muSel) ? LV.muSel : def || (mine[0] && mine[0].id);
  const rows = other.map(p => {
    const [bt, bw] = byBat ? [sel, p.id] : [p.id, sel];
    return { p, m: lvVs(bt, bw), c: lvCareer(bt, bw) };
  }).filter(x => x.m.balls || x.m.outs || (x.c && x.c.balls)).sort((a, b) => b.m.balls - a.m.balls || ((b.c || {}).balls || 0) - ((a.c || {}).balls || 0));
  const line = (s, rich) => !s ? `<td class="num sub2" colspan="${rich ? 6 : 4}">never met</td>`
    : `<td class="num">${s.runs}</td><td class="num">${s.balls}</td><td class="num">${s.outs}</td><td class="num">${lvSR(s.runs, s.balls)}</td>${rich ? `<td class="num">${s.outs ? (s.runs / s.outs).toFixed(1) : "–"}</td><td class="num">${s.balls ? Math.round(100 * s.dots / s.balls) + "%" : "–"}</td>` : ""}`;
  const pick = `<div class="lvChartCtl">${[["bat", "Batter v bowlers"], ["bowl", "Bowler v batters"]].map(([k, l]) => `<button class="ghost sm ${LV.muMode === k ? "on" : ""}" data-lopt="muMode:${k}">${l}</button>`).join("")}
    <select data-lsel="muSel">${mine.map(p => `<option value="${p.id}" ${p.id === sel ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>`;
  const h2h = `<div class="ph" style="margin-top:18px">Head to head · this match and ${FMT[d.format]} career</div>${pick}
    ${LV.h2h && LV.h2h.available === false ? `<div class="sub2 warnText" style="margin-bottom:8px">Career matchups need data/seed/matchups.json.gz (python pipeline/export_matchups.py).</div>` : ""}
    <div class="tableWrap flat"><table class="t lvT"><thead><tr><th></th><th colspan="4" class="num">This match</th><th colspan="6" class="num">Career</th></tr>
      <tr><th>${byBat ? "Bowler" : "Batter"}</th><th class="num">R</th><th class="num">B</th><th class="num">Out</th><th class="num">SR</th><th class="num">R</th><th class="num">B</th><th class="num">Out</th><th class="num">SR</th><th class="num">Avg</th><th class="num">Dot%</th></tr></thead>
      <tbody>${rows.map(x => `<tr><td>${lvName(x.p)}</td>${x.m.balls || x.m.outs ? line(x.m, false) : `<td class="num sub2" colspan="4">–</td>`}${line(x.c, true)}</tr>`).join("") || `<tr><td colspan="11" class="empty">No meetings yet, in this match or before.</td></tr>`}</tbody></table></div>`;
  return grid + h2h;
}
function lvBbb(d, view) {
  let os = lvOversOf(view.n).reverse();
  const who = LV.bbbWho, ppl = [...new Set(LV.balls.filter(b => b.inn === view.n).flatMap(b => [b.bat, b.bowl]))];
  if (who) os = os.map(o => Object.assign({}, o, { shown: o.balls.filter(b => b.bat === who || b.bowl === who) })).filter(o => o.shown.length);
  const n = os.length, cut = LV.bbbAll ? n : 20;
  const ctl = `<div class="lvChartCtl"><select data-lsel="bbbWho"><option value="">Every ball</option>${ppl.map(id => `<option value="${id}" ${id === who ? "selected" : ""}>${esc(lvNm(id))}</option>`).join("")}</select>
    <span class="sub2">${lvInnLabel(d, view)} · latest first</span></div>`;
  return ctl + `<div class="lvBbb">${os.slice(0, cut).map(o => `<div class="lvOverBlk"><div class="lvOverHead"><b>Over ${o.over + 1}</b><span>${esc(lvNm(o.bowl))}</span>
      <span class="lvChips">${o.balls.map(b => lvBallChip(lvChipOf(b))).join("")}</span><span class="sub2">${o.runs} run${o.runs === 1 ? "" : "s"} · ${esc(teamCode(view.team))} ${o.score}/${o.wk}</span></div>
      ${(o.shown || o.balls).slice().reverse().map(lvBallLine).join("")}</div>`).join("")}</div>
    ${n > cut ? `<button class="ghost" data-lopt="bbbAll:1">Show all ${n} overs</button>` : ""}`;
}
function lvBatting(d, c) {
  const batted = new Set(c.batting.map(b => b.id)), xi = (d.xis[c.team_id] || []).filter(p => !batted.has(p.id));
  const crease = new Set(d.crease.map(b => b.id)), cv = c.batting.some(b => b.cvap != null), mo = lvHasMoments();
  const span = (cv ? 5 : 4) + (mo ? 4 : 0);
  const mcols = b => { const m = lvBatInn(c.n, b.id); return `<td class="num">${m.t[1]}</td><td class="num">${m.t[2] ? `<span class="drama dr2">${m.t[2]}</span>` : 0}</td>
      <td class="num">${m.t[3] ? `<span class="drama dr3">${m.t[3]}</span>` : 0}</td><td class="num">${m.ctrl == null ? "–" : m.ctrl + "%"}</td>`; };
  return `<div class="tableWrap flat"><table class="t lvT"><thead><tr><th>Batter</th><th></th><th class="num">R</th><th class="num">B</th><th class="num">4s</th><th class="num">6s</th><th class="num">SR</th>${cv ? `<th class="num derived" title="${esc(STAT_TIP.cvap)}">Impact</th>` : ""}
      ${mo ? `<th class="num" title="Out of control: beaten, mistimed">!</th><th class="num" title="Dangerous: edged, struck on the pad, in the air but safe">!!</th>
        <th class="num" title="Should have been out: dropped, stumping missed, plumb lbw not given, run out missed">!!!</th><th class="num" title="Control: share of the balls he faced that he played without a false shot (and was not out to)">Ctrl</th>` : ""}</tr></thead><tbody>
    ${c.batting.map(b => `<tr class="${crease.has(b.id) && c.n === d.current.inn && !d.done ? "atCrease" : ""}"><td>${lvName(b)}</td><td class="sub2">${b.out ? esc(b.how) : "not out"}</td>
      <td class="num"><a class="lvCardLink" data-lcard="bat:${c.n}:${b.id}" title="His innings: worm, scoring and control"><b>${b.runs}</b></a></td><td class="num">${b.balls}</td><td class="num">${b.fours}</td><td class="num">${b.sixes}</td><td class="num">${b.balls ? (100 * b.runs / b.balls).toFixed(1) : "–"}</td>${cv ? `<td class="num">${cvCell(b.cvap)}</td>` : ""}${mo ? mcols(b) : ""}</tr>`).join("")}
    <tr class="grpRow"><td>Extras</td><td></td><td class="num">${c.extras}</td><td colspan="${span}"></td></tr>
    <tr class="grpRow"><td>Total</td><td class="sub2">${c.overs} overs</td><td class="num"><b>${c.runs}/${c.wkts}</b></td><td colspan="${span}"></td></tr></tbody></table></div>
    ${xi.length ? `<div class="sub2 lvYet">Yet to bat: ${xi.map(p => lvName(p)).join(", ")}</div>` : ""}
    ${c.fow.length ? `<div class="sub2 lvYet">Fall of wickets: ${c.fow.map(x => `${x.runs}-${x.wkts} (${esc(x.name)})`).join(", ")}</div>` : ""}`;
}
// both XIs in batting order, with what each has done in his side's latest innings with the bat and with the ball
function lvTeams(d) {
  const first = d.innings.length ? d.innings[0].team_id : d.fixture.home;
  const ids = Object.keys(d.xis).sort((a, b) => (b === first) - (a === first));
  if (!ids.length) return `<div class="empty">The teams are not in yet.</div>`;
  const live = !d.done, crease = new Set(d.crease.map(b => b.id));
  const side = t => {
    const bat = [...d.innings].reverse().find(c => c.team_id === t), bowl = [...d.innings].reverse().find(c => c.team_id !== t);
    const row = (p, i) => {
      const b = bat && bat.batting.find(x => x.id === p.id), w = bowl && bowl.bowling.find(x => x.id === p.id);
      const at = live && bat && bat.n === d.current.inn && crease.has(p.id);
      const batTxt = at ? `<b>${b ? b.runs : 0}*</b> <span class="sub2">(${b ? b.balls : 0}) batting</span>`
        : b ? `<b>${b.runs}${b.out ? "" : "*"}</b> <span class="sub2">${b.balls !== "" ? `(${b.balls})` : ""}${b.out ? " · " + esc(b.how) : ""}</span>` : `<span class="sub2">${bat ? "yet to bat" : ""}</span>`;
      return `<tr class="${at ? "atCrease" : ""}"><td class="num sub2">${i + 1}</td><td>${lvName(p)}${p.keeper ? ` <span class="chip" title="Wicketkeeper">wk</span>` : ""}${/^l/i.test(p.bat_hand || "") ? ` <span class="chip" title="Left-handed bat">LHB</span>` : ""}
        <div class="sub2">${esc(p.role || "")}</div></td><td>${batTxt}</td><td class="num">${w ? `${w.wkts}/${w.runs}${w.overs ? ` <span class="sub2">(${w.overs})</span>` : ""}` : ""}</td></tr>`;
    };
    return `<div><div class="lvXiHead">${badge(t, d.team_names[t] || t, "sm")}<b>${esc(d.team_names[t] || t)}</b>${t === d.team ? ` <span class="chip acc">your side</span>` : ""}</div>
      <div class="tableWrap flat"><table class="t lvT"><thead><tr><th class="num">#</th><th>Player</th><th>Batting</th><th class="num">Bowling</th></tr></thead>
      <tbody>${d.xis[t].map(row).join("")}</tbody></table></div></div>`;
  };
  return `<div class="lvXis">${ids.map(side).join("")}</div><div class="sub2" style="margin-top:8px">Batting order as picked; figures from each side's latest innings.</div>`;
}
function lvBowling(c, d) {
  const live = c.n === d.current.inn && !d.done, stam = live ? d.stamina || {} : {}, cv = c.bowling.some(b => b.cvap != null);
  return `<div class="tableWrap flat"><table class="t lvT"><thead><tr><th>Bowler</th><th class="num">O</th><th class="num">M</th><th class="num">R</th><th class="num">W</th><th class="num">Econ</th><th class="num">Wd</th><th class="num">Nb</th>${cv ? `<th class="num derived" title="${esc(STAT_TIP.bcvap)}">Impact</th>` : ""}${live ? "<th>Stamina</th>" : ""}</tr></thead><tbody>
    ${c.bowling.map(b => `<tr><td>${lvName(b)}</td><td class="num">${b.overs}</td><td class="num">${b.maidens}</td><td class="num">${b.runs}</td><td class="num"><a class="lvCardLink" data-lcard="bowl:${c.n}:${b.id}" title="His spell: over by over, wickets and false shots"><b>${b.wkts}</b></a></td>
      <td class="num">${b.balls ? (6 * b.runs / b.balls).toFixed(2) : "–"}</td><td class="num">${b.wides}</td><td class="num">${b.noballs}</td>${cv ? `<td class="num">${cvCell(b.cvap)}</td>` : ""}${live ? `<td>${lvStam(stam[b.id])}</td>` : ""}</tr>`).join("") || `<tr><td colspan="10" class="empty">No overs bowled yet.</td></tr>`}</tbody></table></div>`;
}
function lvSummary(d) {
  return d.innings.map(c => {
    const bats = [...c.batting].sort((a, b) => b.runs - a.runs).slice(0, 3), bowls = [...c.bowling].sort((a, b) => b.wkts - a.wkts || a.runs - b.runs).slice(0, 3);
    return `<div class="lvSum"><div class="lvSumHead"><b>${esc(c.team)}</b> ${c.runs}/${c.wkts}${c.declared ? "d" : ""} <span class="sub2">(${c.overs} overs · extras ${c.extras} · RR ${c.balls ? (6 * c.runs / c.balls).toFixed(2) : "–"})</span></div>
      <div class="lvSumCols"><div>${bats.map(b => `<div class="leader"><span></span>${lvName(b)}<span class="v">${b.runs}${b.out ? "" : "*"}${b.balls !== "" ? `<span class="sub2"> (${b.balls})</span>` : ""}</span></div>`).join("")}</div>
        <div>${bowls.map(b => `<div class="leader"><span></span>${lvName(b)}<span class="v">${b.wkts}/${b.runs}${b.overs ? `<span class="sub2"> (${b.overs})</span>` : ""}</span></div>`).join("")}</div></div>
      ${c.fow.length ? `<div class="sub2">FoW: ${c.fow.map(x => `${x.runs}-${x.wkts}`).join(", ")}</div>` : ""}</div>`;
  }).join("") + (d.result ? `<div class="verdict" style="margin-top:12px">${esc(d.result)}</div>${lvPotm(d)}` : d.chase && d.chase.balls != null ? `<div class="sub2" style="margin-top:12px">Need ${d.chase.need} from ${d.chase.balls} balls.</div>` : "");
}
// player of the match (engine/match/cvap.py potm), with what he did in this match
const lvPotmOf = d => d.fixture && d.fixture.result && d.fixture.result.potm;
function lvPotm(d) {
  const pm = lvPotmOf(d);
  if (!pm) return "";
  const bat = d.innings.flatMap(c => c.batting.filter(b => b.id === pm.id).map(b => `${b.runs}${b.out ? "" : "*"} (${b.balls})`));
  const bowl = d.innings.flatMap(c => c.bowling.filter(b => b.id === pm.id && b.balls).map(b => `${b.wkts}/${b.runs} (${b.overs})`));
  return `<div class="lvPotm"><span class="liveTag">Player of the match</span>${lvName(pm)}
    <span class="sub2">${[...bat, ...bowl].join(" · ")}${potmLine(pm) ? ` · ${esc(potmLine(pm))}` : ""}</span></div>`;
}
// moments (engine/match/shot.py): "!" out of control, "!!" dangerous, "!!!" should have been out; only captain's matches have them
const lvTier = b => b.drama ? (LV_MARK[b.drama] || "!").length : 0;
const lvHasMoments = () => LV.balls.some(b => b.drama);
function lvBatInn(n, id) {                 // his innings ball by ball: scoring, moments, control
  const m = { balls: [], runs: 0, faced: 0, sc: { 0: 0, 1: 0, 2: 0, 3: 0, 4: 0, 6: 0 }, t: { 1: 0, 2: 0, 3: 0 }, loose: 0, out: null, ctrl: null };
  for (const b of LV.balls) {
    if (b.inn !== n || b.bat !== id) continue;
    m.balls.push(b); m.runs += b.runs;
    if (b.wkt) m.out = b;
    if (!lvFaced(b)) continue;
    m.faced++; m.sc[b.runs] = (m.sc[b.runs] || 0) + 1;
    const t = lvTier(b);
    if (t) m.t[t]++;
    if (t || lvCredited(b)) m.loose++;
  }
  if (m.faced && lvHasMoments()) m.ctrl = Math.round(100 * (1 - m.loose / m.faced));
  return m;
}
function lvBowlInn(n, id) {                // his bowling in an innings: over by over, wickets, false shots he drew
  const m = { overs: lvOversOf(n).filter(o => o.bowl === id), wk: [], t: { 1: 0, 2: 0, 3: 0 }, legal: 0, dots: 0, fours: 0, sixes: 0 };
  for (const o of m.overs) for (const b of o.balls) {
    m.legal += b.legal; m.dots += b.legal && !b.runs && !b.ext; m.fours += b.runs === 4; m.sixes += b.runs === 6;
    const t = lvTier(b); if (t) m.t[t]++;
    if (lvCredited(b)) m.wk.push(b);
  }
  return m;
}
function lvMiniWorm(m, inn, pid) {         // runs against balls faced, his moments marked on the line; click or drag for the score then
  const W_ = 520, H = 150, pl = 34, pr = 12, pt = 10, pb = 24;
  const marks = []; let r = 0, f = 0;
  for (const b of m.balls) {
    r += b.runs; if (lvFaced(b)) f++;
    if (b.wkt) marks.push([f, r, 4]); else if (lvTier(b)) marks.push([f, r, lvTier(b), b]);
  }
  const s = Object.assign(lvBatSeries(inn).S[pid] || { r: [0], tr: [0], tw: [0] }, { col: "var(--cyan)", label: esc(lvNm(pid)), kind: "bat", per: 1 });
  const maxB = Math.max(12, f), hi = Math.max(10, r) * 1.1, X = v => pl + v / maxB * (W_ - pl - pr), Y = v => pt + (1 - v / hi) * (H - pt - pb);
  const xs = lvTicks(maxB, 6).filter(Boolean).map(t => [X(t), t]);
  const col = { 1: "var(--muted)", 2: "var(--warn)", 3: "var(--orange)", 4: "var(--bad)" };
  const id = `card${inn}_${pid}`, sc = lvScrubReg(id, { series: [s], W_, H, pl, pr, pt, pb, max: maxB, hi });
  return `<svg class="lvSvg" viewBox="0 0 ${W_} ${H}" ${sc}>${lvFrame(W_, H, pl, pr, pt, pb, hi, xs, "balls · runs")}
    <polyline points="${s.r.map((y, x) => `${X(x).toFixed(1)},${Y(y).toFixed(1)}`).join(" ")}" fill="none" stroke="var(--cyan)" stroke-width="2" stroke-linejoin="round"/>
    ${marks.map(([x, y, t, b]) => `<circle cx="${X(x).toFixed(1)}" cy="${Y(y).toFixed(1)}" r="${t >= 3 ? 4 : t === 2 ? 3.5 : 2.5}" fill="${col[t]}"
      data-tip="${esc(t === 4 ? "Out" : `${LV_MARK[b.drama] || "!"} ${LV_DRAMA[b.drama] || b.drama} · ${b.over}.${b.ball}`)}"/>`).join("")}<g class="scrubG"></g></svg>
    <div class="scrubOut" data-scrubout="${id}"><span class="sub2">Click the line for his score then, drag along it for a stretch</span></div>`;
}
function lvCard() {                        // one batter's innings or one bowler's spell, on a milestone or from the scorecard
  const box = $("#lvMile"), c = LV.card, d = LV.d;
  if (!box) return;
  if (!c || !d) { box.classList.add("hidden"); return; }
  const card = d.innings.find(x => x.n === c.inn);
  if (!card) { LV.card = null; box.classList.add("hidden"); return; }
  const more = LV.mileQ.length ? ` <span class="sub2">(${LV.mileQ.length} more)</span>` : "";
  const head = `<div class="ph">${c.mile ? `<span class="chip good">${esc(c.mile)}</span> ` : ""}${lvName({ id: c.id, name: lvNm(c.id) })}${more}<a class="more" data-lcardx>Close</a></div>`;
  let body;
  if (c.kind === "bat") {
    const row = card.batting.find(b => b.id === c.id) || {}, m = lvBatInn(c.inn, c.id), mo = lvHasMoments();
    const sc = [[0, "Dots"], [1, "1s"], [2, "2s"], [3, "3s"], [4, "4s"], [6, "6s"]].filter(([k]) => k !== 3 || m.sc[3]);
    body = `${head}<div class="lvCardHead"><b class="lvCardBig">${m.runs}${m.out ? "" : "*"}</b> <span class="sub2">(${m.faced} balls · SR ${lvSR(m.runs, m.faced)} · ${esc(lvInnLabel(d, card))})</span>
        ${m.out ? `<div class="sub2">${esc(m.out.how)}</div>` : ""}</div>
      ${lvMiniWorm(m, c.inn, c.id)}
      <div class="lvCardStats">${sc.map(([k, l]) => `<div class="mini"><div class="k">${l}</div><b>${m.sc[k] || 0}</b></div>`).join("")}</div>
      ${mo ? `<div class="lvCardStats"><div class="mini"><div class="k">! out of control</div><b>${m.t[1]}</b></div>
        <div class="mini"><div class="k"><span class="drama dr2">!!</span> dangerous</div><b>${m.t[2]}</b></div>
        <div class="mini"><div class="k"><span class="drama dr3">!!!</span> survived</div><b>${m.t[3]}</b></div>
        <div class="mini"><div class="k">Control</div><b>${m.ctrl == null ? "–" : m.ctrl + "%"}</b></div></div>` : ""}
      ${row.cvap != null ? `<div class="sub2">Impact ${cvCell(row.cvap)}</div>` : ""}`;
  } else {
    const row = card.bowling.find(b => b.id === c.id) || {}, m = lvBowlInn(c.inn, c.id), mo = lvHasMoments();
    const mx = Math.max(6, ...m.overs.map(o => o.conc));
    const bars = `<svg class="lvSvg" viewBox="0 0 ${Math.max(10, m.overs.length) * 30 + 20} 90">${m.overs.map((o, i) =>
      `<path d="${lvBarPath(14 + i * 30, 70, 70 - 60 * Math.max(o.conc, 0.4) / mx, 20)}" fill="${o.cw ? "var(--bad)" : "var(--cyan)"}" data-tip="${esc(`Over ${o.over + 1}: ${o.conc} run${o.conc === 1 ? "" : "s"}${o.cw ? `, ${o.cw} wkt` : ""}`)}"/>
      <text x="${24 + i * 30}" y="84" font-size="10" text-anchor="middle" fill="var(--muted)">${o.over + 1}</text>`).join("")}</svg>`;
    body = `${head}<div class="lvCardHead"><b class="lvCardBig">${row.wkts}/${row.runs}</b> <span class="sub2">(${row.overs} overs · econ ${row.balls ? (6 * row.runs / row.balls).toFixed(2) : "–"} · ${esc(lvInnLabel(d, card))})</span></div>
      <div class="sub2">Runs off each of his overs, by over of the innings (red: a wicket)</div>${bars}
      <div class="lvCardStats"><div class="mini"><div class="k">Dots</div><b>${m.dots}</b><div class="sub2">${m.legal ? Math.round(100 * m.dots / m.legal) : 0}%</div></div>
        <div class="mini"><div class="k">4s</div><b>${m.fours}</b></div><div class="mini"><div class="k">6s</div><b>${m.sixes}</b></div>
        ${mo ? `<div class="mini"><div class="k">False shots drawn</div><b>${m.t[1] + m.t[2] + m.t[3]}</b><div class="sub2">${m.t[2]} !! · ${m.t[3]} !!!</div></div>` : ""}</div>
      ${m.wk.length ? `<div class="sub2">Wickets: ${m.wk.map(b => `${esc(lvNm(b.bat))} (${b.over}.${b.ball}, ${esc(b.how)})`).join(" · ")}</div>` : ""}
      ${row.cvap != null ? `<div class="sub2">Impact ${cvCell(row.cvap)}</div>` : ""}`;
  }
  box.innerHTML = `<div class="panel pad lvPickBox lvCardBox">${body}<div class="choiceBtns"><button class="go" data-lcardx>${LV.mileQ.length ? "Next" : "Back to the match"}</button></div></div>`;
  box.classList.remove("hidden");
  $$("svg[data-scrub]", box).forEach(x => LV.scrubSel && LV.scrubSel.id === x.dataset.scrub && lvScrubDraw(x.dataset.scrub));
}
const LV_WKT_MILE = { t20: 3, odi: 4, test: 5 };
// fifties and hundreds, and a big haul (3 in T20, 4 in ODIs, 5 in Tests): his card pops up, with a level-up jingle,
// once the `after` balls being played out on screen have landed
function lvMilestones(d, after = 0) {
  if (LV.review) return;
  const found = [], thr = LV_WKT_MILE[d.format] || 5, runs = {}, wk = {};
  for (const b of LV.balls) {
    const k = `${b.inn}:${b.bat}`, before = runs[k] || 0;
    runs[k] = before + b.runs;
    for (let m = 50; m <= runs[k]; m += 50) if (before < m) found.push({ key: `bat:${k}:${m}`, kind: "bat", inn: b.inn, id: b.bat, mile: m === 50 ? "Fifty" : m === 100 ? "Hundred" : `${m}` });
    if (lvCredited(b)) {
      const j = `${b.inn}:${b.bowl}`;
      wk[j] = (wk[j] || 0) + 1;
      if (wk[j] >= thr) found.push({ key: `bowl:${j}:${wk[j]}`, kind: "bowl", inn: b.inn, id: b.bowl, mile: `${wk[j]} wickets` });
    }
  }
  if (LV.mileSeen === null) { LV.mileSeen = new Set(found.map(x => x.key)); return; }      // opening the screen: nothing pops up
  const fresh = found.filter(x => !LV.mileSeen.has(x.key));
  fresh.forEach(x => LV.mileSeen.add(x.key));
  if (!fresh.length) return;
  const big = fresh.some(x => x.kind === "bat" && x.mile !== "Fifty") ? "hundred" : "fifty";
  lvFxAt(after, () => {
    SFX.play(big, d.format);
    LV.mileQ.push(...fresh);
    if (!LV.card) { LV.card = LV.mileQ.shift(); lvCard(); }
  });
}
function lvHub(d) {
  const box = $("#lvHub");
  if (!lvHubShown(d)) { box.classList.add("hidden"); LV.hubKey = ""; return; }
  const q = d.waiting, H = d.hub, P = d.pitch;
  const key = JSON.stringify([q, H, d.done, d.error, LV.menu, d.innings.map(c => [c.runs, c.wkts, c.balls]), d.result, d.toss, !!P, lvPotmOf(d)]);
  if (key === LV.hubKey && !box.classList.contains("hidden")) return;
  LV.hubKey = key;
  box.classList.remove("hidden");
  const title = d.error ? "The match stopped" : d.done ? "Result" : q && q.kind === "toss" ? "You won the toss"
    : q && q.kind === "follow_on" ? "The follow-on" : H ? H.title : !d.innings.length ? "The toss" : "Match centre";
  let lead = "", acts = "", plug = "";
  const C = d.challenge;
  if (d.error) { lead = esc(d.error); acts = `<button class="go big" data-lend>${lvBack(d)} ${icon("play")}</button><button class="ghost big" data-lbug>Report this</button>`; }
  else if (d.done && C && C.outcome) {
    lead = `<div class="verdict">${esc(d.result || "Match over")}</div>${chStars(C.outcome.stars, C.outcome.max_stars, "big")}
      ${C.outcome.line ? `<div class="chLine">${esc(C.outcome.line)}</div>` : ""}`;
    acts = `<button class="go big" data-chshare>Share result ${icon("play")}</button><button class="ghost big" data-chagain>Play again as ${esc(C.side_name)}</button>${WEB ? `<button class="ghost big" data-chboard="${esc(C.id)}">Leaderboard</button>` : ""}
      <button class="ghost big" data-lreview>Full scorecard and charts</button><button class="ghost big" data-lend>Back to challenges</button>`;
    if (WEB && WEB_SHARE.download_url) plug = `<p class="chPlug">This match ran on the engine of The World of Cricket, a free cricket management game for Windows.
      In the full game you pick the squads, bid at the auctions and captain your side through whole seasons.
      <a href="${esc(WEB_SHARE.download_url)}" target="_blank" rel="noopener">Get the full game</a></p>`;
  }
  else if (d.done) {
    lead = `<div class="verdict">${esc(d.result || "Match over")}</div>${lvPotm(d)}`;
    acts = `<button class="go big" data-lreview>Full scorecard and charts ${icon("play")}</button><button class="ghost big" data-lend>${lvBack(d)}</button>`;
  }
  else if (q && q.kind === "toss") {
    lead = "Bat or bowl first? Read the pitch below: a green one helps the quicks with the new ball, a dry one the spinners as it wears.";
    acts = q.options.map(o => `<button class="go big" data-lpick="toss:${o.id}">${esc(o.name)}</button>`).join("");
  } else if (q && q.kind === "follow_on") {
    lead = `You ${esc(q.reason)}. Make them bat again now, or bat yourselves and set a target. Your bowlers have just been in the field.`;
    acts = q.options.map(o => `<button class="go big" data-lpick="follow_on:${o.id}">${esc(o.name)}</button>`).join("");
  } else if (H) {
    const D = d.days, resume = !D ? "Play resumes after the break."
      : /Stumps/.test(H.title) ? `Day ${D.day} starts with ${D.overs_left_today} overs to bowl.`
      : `The ${D.session.toLowerCase()} session is next: ${D.overs_left_today} overs left today.`;
    lead = [H.text, H.next || (H.kind === "start" ? d.toss || "" : H.kind === "break" ? resume : H.kind === "rain" ? "Play resumes when the weather clears." : "")]
      .filter(Boolean).map(esc).join(" ");
    if (C && H.kind === "start") lead += `<div class="chGoal"><span class="chip acc">You captain ${esc(C.side_name)}</span> ${esc(C.goal || "")}</div>`;
    acts = `<button class="go big" data-lcmd="continue">${H.kind === "start" ? "Start play" : "Resume play"} ${icon("play")}</button>`;
  } else if (LV.menu) {
    acts = `<button class="go big" data-lmenu="0">Back to the middle ${icon("play")}</button><button class="ghost big" data-lbug>Report a bug</button>`;
  } else {
    lead = `<span class="spinner"></span> Setting up the match…`;
  }
  const T = d.days, info = [d.toss && !(H && H.kind === "start") ? esc(d.toss) : "", T ? `Day ${T.day} of ${T.of} · ${T.overs_left} overs left in the match` : "",
    T && T.weather ? esc(T.weather) : "", T && T.lost ? `${T.lost} overs lost to the weather in all` : "",
    T && T.lead ? `${esc(T.lead.team)} ${T.lead.runs >= 0 ? `lead by ${T.lead.runs}` : `trail by ${-T.lead.runs}`}` : ""].filter(Boolean);
  const pitch = P ? `<div class="hubPitch"><div class="ph">The pitch</div><div class="hubPitchWord">${esc(P.summary)}</div>
      ${P.rows.map(r => { const w = Math.min(50, Math.abs(r.v) * 2.5); return `<div class="cond"><span class="lab">${r.k}</span><span class="track"><i style="${r.v >= 0 ? "left:50%" : "right:50%"};width:${w}%;background:${r.v >= 0 ? "var(--cyan)" : "var(--warn)"}"></i></span><span class="sub2">${r.v > 0 ? "+" : ""}${r.v}%</span></div>`; }).join("")}
      <div class="sub2">Against an average pitch: wickets for pace and spin, and runs.</div>${courseBlock(P.course, "Expected through the match")}${weatherBlock(P.weather, "Weather")}</div>` : "";
  box.innerHTML = `<div class="panel pad hubBox">
      <div class="hubHead"><span class="liveTag">${d.done ? "Full time" : "Match centre"}</span><span class="sub2">${esc(d.fixture.home_name)} v ${esc(d.fixture.away_name)} · ${esc(d.fixture.comp_name)} · ${FMT[d.format]}</span></div>
      <h2 class="hubTitle">${esc(title)}</h2>
      ${lead ? `<div class="hubLead">${lead}</div>` : ""}
      ${info.length ? `<div class="sub2 hubInfo">${info.join(" · ")}</div>` : ""}
      ${rainBanner(d.rain_notes)}
      ${acts ? `<div class="choiceBtns">${acts}</div>` : ""}${plug}
      <div class="hubCols"><div>${d.innings.length ? `<div class="ph">Scorecard</div>${lvSummary(Object.assign({}, d, { result: null, chase: null }))}` : `<div class="sub2">No balls bowled yet.</div>`}</div>${pitch}</div>
    </div>`;
}
function lvPicker(d) {
  const box = $("#lvPick"), q = d.waiting;
  const onHub = q && (q.kind === "toss" || q.kind === "follow_on");
  if (onHub || (!q && !(LV.change && d.change_options.length && !d.done))) { box.classList.add("hidden"); return; }
  const forced = !!q, kind = q ? q.kind : "bowler", opts = q ? q.options : d.change_options;
  const title = !q ? `Change bowler: who bowls over ${d.upcoming_over}?`
    : q.kind === "batter" ? "Wicket! Who comes in next?"
    : { start: "Who opens the bowling at this end?", quota: "The bowler at this end has bowled his quota. Who bowls this over?",
        tired: "The bowler at this end is out of stamina. Who bowls this over?" }[q.reason] || "Who bowls this over?";
  const row = o => {
    const c = o.career || {}, n = o.now;
    const line = kind === "batter" ? `${esc(o.role || "")} · ${FMT[d.format]}: avg ${lvNum(c.avg)}, SR ${lvNum(c.sr)} · Bat ${R(o.bat, o.bat_conf)}`
      : `${esc(o.style || o.role || "")} · today ${n ? `${n.overs}-${n.maidens}-${n.runs}-${n.wkts}` : "0-0-0-0"} · ${FMT[d.format]}: econ ${lvNum(c.econ)}, avg ${lvNum(c.bavg)} · Bowl ${R(o.bowl_r)}`;
    return `<button class="lvOpt" data-lpick="${kind}:${o.id}"><b>${esc(o.name)}</b><span class="sub2">${line}</span>${kind === "bowler" ? lvStam(o.stamina) : ""}</button>`;
  };
  box.classList.remove("hidden");
  box.innerHTML = `<div class="panel pad lvPickBox"><div class="ph">${title}${forced ? "" : `<a class="more" data-lclose>Cancel</a>`}</div>
    ${!forced ? `<div class="sub2" style="margin-bottom:8px">${d.between ? "He bowls the over about to start." : "He takes over when this over ends."}</div>` : ""}
    <div class="lvOpts">${opts.map(row).join("")}</div></div>`;
}
async function liveProfile(pid) {
  modal(`<div class="loading"><span class="spinner"></span></div>`);
  try {
    const p = await lvGet(`/api/live/player/${encodeURIComponent(pid)}`);
    const f = p.by_format, any = f[LV.d ? LV.d.format : "t20"];
    const rates = (o, keys) => Object.entries(keys).map(([k, v]) => `<div class="rrow"><span>${ATTR[k] || k}</span>${R(v, (o.conf || {})[k])}</div>`).join("");
    modal(`<h2 style="margin:0 0 4px">${esc(p.name)}</h2><div class="sub2">${esc(any.role)}${any.style ? " · " + esc(any.style) : ""}${any.bat_hand ? " · " + esc(any.bat_hand) + "-hand bat" : ""} · ${any.age ?? "?"} years</div>
      <table class="t" style="margin-top:12px"><thead><tr><th></th><th class="num">M</th><th class="num">Runs</th><th class="num">Avg</th><th class="num">SR</th><th class="num">HS</th><th class="num">Wkts</th><th class="num">Bowl avg</th><th class="num">Econ</th><th class="num">Bat</th><th class="num">Bowl</th></tr></thead><tbody>
      ${FMTS.map(k => { const c = f[k].career; return `<tr><td>${FMT[k]}</td><td class="num">${lvNum(c.m)}</td><td class="num">${lvNum(c.runs)}</td><td class="num">${lvNum(c.avg)}</td><td class="num">${lvNum(c.sr)}</td><td class="num">${lvNum(c.hs)}</td><td class="num">${lvNum(c.bwk)}</td><td class="num">${lvNum(c.bavg)}</td><td class="num">${lvNum(c.econ)}</td><td class="num">${R(f[k].bat, f[k].bat_conf)}</td><td class="num">${f[k].bowl_r >= 20 ? R(f[k].bowl_r) : "–"}</td></tr>`; }).join("")}</tbody></table>
      <div class="pcRatings" style="display:grid;grid-template-columns:1fr 1fr;gap:16px"><div><div class="ph">Batting · ${FMT[LV.d.format]}</div>${rates(any, any.bat_ratings)}</div>
        <div><div class="ph">Bowling · ${FMT[LV.d.format]}</div>${rates(any, any.bowl_ratings) || `<div class="sub2">Doesn't bowl.</div>`}</div></div>`);
  } catch (e) { modal(`<div class="empty">${esc(e.message)}</div>`); }
}
// Batting positions (engine/selection.py slot_z): his rating at slots 1-7 and 8+ (fit.batter), where he usually bats
// (bp.hist: shares of open / three / middle / lower / tail) and each slot's familiarity and style parts (form points).
const POS_G = [["open", "opens"], ["three", "No. 3"], ["middle", "4-5"], ["lower", "6-7"], ["tail", "8-11"]];
const SLOT_G = [0, 0, 1, 2, 2, 3, 3, 4, 4, 4, 4];
function usualText(bp) {
  if (!bp || !bp.hist) return "no batting record yet";
  const top = bp.hist.map((x, g) => [x, g]).filter(([x]) => x >= 0.15).sort((a, b) => b[0] - a[0]).slice(0, 2);
  return "usually " + top.map(([x, g]) => `${POS_G[g][1]} ${Math.round(100 * x)}%`).join(", ");
}
function posTip(p, s) {
  const bp = p.bp || {}, v = p.fit.batter ? Math.round(p.fit.batter[s]) : null;
  const sg = n => (n > 0 ? "+" : "") + n;
  return `No. ${s + 1}${s === 7 ? "+" : ""}: ${v ?? "–"}` + (bp.fam ? ` · record here ${sg(bp.fam[s])}, style ${sg(bp.style[s])}` : "");
}
function posStrip(p, cur = null) {
  if (!p.fit || !p.fit.batter) return "";
  const h = (p.bp || {}).hist;
  return `<span class="posStrip">${[0, 1, 2, 3, 4, 5, 6, 7].map(s => {
    const v = Math.round(p.fit.batter[s]), usual = h && h[SLOT_G[s]] >= 0.25;
    return `<i class="${s === cur || (cur > 7 && s === 7) ? "cur" : ""} ${usual ? "us" : ""}" style="--rc:var(--r${tier(v)})" title="${esc(posTip(p, s))}">${s === 7 ? "8+" : s + 1}</i>`;
  }).join("")}</span>`;
}
function awayNote(p, i) {
  const f = (p.bp || {}).fam;
  return f && f[i] <= -3 && i < 8 ? `<span class="warn" title="${esc(posTip(p, i))}. The selectors keep players where they have batted; in the match his skills decide">rarely bats here</span>` : "";
}

// ═══ STATS GRID ══════════════════════════════════════════════════════════════════════════════════════════════
// One filterable table of records for scouting and squad selection (server: /api/statgrid, numbers from stats.py).
const GRID_DEF = { src: "all", lvl: "", comps: [], y0: "", y1: "", opp: "", res: "", phase: "", inn: "", pos: "", kind: "bat", sort: "s:runs", dir: -1, min: 0, rates: true };
const GRID_LOW = new Set(["s:bavg", "s:econ", "s:bsr", "s:bpb", "name", "age"]);     // lower is better: sorted that way first
const GRID_TIP = { bdry: "Boundary %: share of balls faced hit for four or six", bpb: "Balls per boundary", binns: "Innings bowled",
  ducks: "Ducks", hs: "Highest score", best: "Best bowling in an innings" };
const GRID_COLS = {
  bat: [["m", "M"], ["inns", "Inns"], ["no", "NO"], ["runs", "Runs"], ["hs", "HS"], ["avg", "Avg"], ["sr", "SR"], ["hundreds", "100", "whole"], ["fifties", "50", "whole"],
    ["ducks", "0"], ["fours", "4s"], ["sixes", "6s"], ["bdry", "Bdry %"], ["bpb", "B/bdry"], ["imp", "Impact"], ["imp_m", "Impact/m"], ["cvap_pd", "Impact/dis", "cvap"], ["mf", "MF", "mf"], ["potm", "PoM", "potm"]],
  bowl: [["m", "M"], ["binns", "Inns"], ["bb", "Overs"], ["br", "Runs"], ["bwk", "Wkts"], ["best", "Best"], ["bavg", "Avg"], ["econ", "Econ"], ["bsr", "SR"], ["five", "5w", "whole"],
    ["bimp", "Impact"], ["bimp_m", "Impact/m"], ["bcvap_ov", "Impact/ov", "cvap"], ["bmf", "Bowl MF", "mf"], ["potm", "PoM", "potm"]],
  all: [["m", "M"], ["runs", "Runs"], ["avg", "Bat avg"], ["sr", "SR"], ["imp_m", "Bat imp/m"], ["mf", "MF", "mf"], ["bwk", "Wkts"], ["bavg", "Bowl avg"], ["econ", "Econ"],
    ["bimp_m", "Bowl imp/m"], ["bmf", "Bowl MF", "mf"], ["potm", "PoM", "potm"]],
};
const GRID_MIN = { inns: "innings", binns: "innings bowled", m: "matches" };
const gridLvl = S => S.lvl || SKILL_FAMILY[S.fmt];
const gridLimited = S => SKILL_FAMILY[S.fmt] !== "multi";
function gridCols(S) {
  const show = showFor(gridLvl(S)), ph = S.phase !== "" && gridLimited(S);
  return GRID_COLS[S.kind].filter(([, , need]) => !need || (need === "whole" ? !ph : need === "mf" ? show.mf && !ph : show[need]));
}
function gridQuery(S, extra = {}) {
  const q = { fmt: S.fmt, lvl: gridLvl(S), src: S.src, kind: S.kind, sort: S.sort, dir: S.dir, ...extra };
  if (S.comps.length) q.comps = S.comps.join("|");
  for (const k of ["y0", "y1", "opp", "res", "inn"]) if (S[k] !== "" && S[k] != null) q[k] = S[k];
  if (S.phase !== "" && gridLimited(S)) q.phase = S.phase;
  if (S.pos && S.kind !== "bowl") q.pos = S.pos;
  return q;
}
function gridFix(S) {          // the level must be in the format's family, the sort a column of the current table
  const fam = SKILL_FAMILY[S.fmt];
  if (S.lvl && S.lvl !== fam && !FAMILY_LEVELS[fam].includes(S.lvl)) S.lvl = "";
  if (!gridLimited(S)) S.phase = "";
  const keys = ["name", "age", ...RCOL_SORTS, ...gridCols(S).map(([k]) => "s:" + k)];
  if (!keys.includes(S.sort)) { S.sort = S.kind === "bowl" ? "s:bwk" : "s:runs"; S.dir = -1; }
}
function mselHtml(id, opts, cur, allLabel) {
  const lab = !cur.length ? allLabel : cur.length <= 2 ? cur.join(", ") : `${cur.slice(0, 2).join(", ")} +${cur.length - 2}`;
  return `<div class="msel" id="${id}"><button type="button" class="mselBtn ${cur.length ? "on" : ""}">${esc(lab)}<span class="caret">▾</span></button>
    <div class="mselPop hidden"><div class="mselTools"><input class="mselQ" placeholder="Find"><a class="linkBtn" data-clear>Clear</a></div>
      <div class="mselList">${opts.map(c => `<label class="chk"><input type="checkbox" value="${esc(c)}" ${cur.includes(c) ? "checked" : ""}> ${esc(c)}</label>`).join("") || `<div class="sub2">None in these records</div>`}</div></div></div>`;
}
function bindMsel(id, S, key, onChange) {
  const box = $("#" + id);
  if (!box) return;
  const pop = $(".mselPop", box);
  $(".mselBtn", box).onclick = e => {
    e.stopPropagation();
    const shut = pop.classList.toggle("hidden");
    if (!shut) {
      $(".mselQ", box).focus();
      const away = ev => { if (!box.contains(ev.target)) { pop.classList.add("hidden"); document.removeEventListener("click", away); } };
      document.addEventListener("click", away);
    }
  };
  $(".mselQ", box).oninput = e => { const q = e.target.value.toLowerCase(); $$(".mselList label", box).forEach(l => l.classList.toggle("hidden", !!q && !l.textContent.toLowerCase().includes(q))); };
  let t;
  const changed = () => {
    S[key] = $$(".mselList input:checked", box).map(i => i.value);
    const btn = $(".mselBtn", box), cur = S[key];
    btn.firstChild.textContent = !cur.length ? "All competitions" : cur.length <= 2 ? cur.join(", ") : `${cur.slice(0, 2).join(", ")} +${cur.length - 2}`;
    btn.classList.toggle("on", cur.length > 0);
    clearTimeout(t); t = setTimeout(onChange, 350);
  };
  $$(".mselList input", box).forEach(i => i.onchange = changed);
  $("[data-clear]", box).onclick = () => { $$(".mselList input", box).forEach(i => i.checked = false); changed(); };
}
// The record filters (stats rows): what the numbers are made of. playerRow: the scope's own player filters.
function gridFilters(S, o, playerRow = "") {
  const fam = SKILL_FAMILY[S.fmt], limited = gridLimited(S);
  const years = o.years ? Array.from({ length: o.years[1] - o.years[0] + 1 }, (_, i) => o.years[1] - i) : [];
  const ysel = (id, cur, lab) => `<select id="${id}"><option value="">${lab}</option>${years.map(y => `<option ${String(y) === String(cur) ? "selected" : ""}>${y}</option>`).join("")}</select>`;
  const lvls = [[fam, LEVEL_OPTS.find(x => x[0] === fam)[1]], ...FAMILY_LEVELS[fam].map(l => [l, LEVEL_OPTS.find(x => x[0] === l)[1]])];
  const minKey = { bat: "inns", bowl: "binns", all: "m" }[S.kind];
  const phaseNote = !o.phases && ((limited && S.phase !== "") || S.inn !== "") ? `<div class="gridNote">The real records don't have innings numbers or phase splits yet (they need the real-match export rerun), so with ${S.inn !== "" ? "an innings" : "a phase"} picked only game matches count. Game matches have innings numbers, and phase splits from now on.</div>` : "";
  return `<div class="fRow"><span class="fTitle">Record</span>
      <div class="fG"><span class="fL">Source</span>${seg("gSrc", [["all", "Real + game"], ["real", "Real"], ["game", "In game"]], S.src)}</div>
      <div class="fG"><span class="fL">Level</span><select id="gLvl">${lvls.map(([k, l]) => `<option value="${k}" ${k === gridLvl(S) ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="fG"><span class="fL">Competitions</span>${mselHtml("gComps", o.comps, S.comps, "All competitions")}</div>
      <div class="fG"><span class="fL">Seasons</span>${ysel("gY0", S.y0, "From")}<span class="fDash">to</span>${ysel("gY1", S.y1, "To")}</div>
      <div class="fG"><span class="fL">Opponent</span><div class="search"><svg viewBox="0 0 24 24">${I.search}</svg><input id="gOpp" list="gOppList" placeholder="Any team" value="${esc(S.opp)}"></div>
        <datalist id="gOppList">${o.opps.map(t => `<option value="${esc(t)}">`).join("")}</datalist></div>
      <div class="fG"><span class="fL">Result</span>${seg("gRes", [["", "Any"], ["W", "Won"], ["L", "Lost"]], S.res)}</div></div>
    <div class="fRow"><span class="fTitle">Situation</span>
      <div class="fG ${limited ? "" : "off"}" title="${limited ? (fam === "oneday" ? "Overs 1-10 / 11-40 / 41-50" : "Overs 1-6 / 7-16 / 17-20") : "Limited-overs cricket only"}"><span class="fL">Phase</span>${seg("gPhase", [["", "Whole innings"], ["0", "Powerplay"], ["1", "Middle"], ["2", "Death"]], limited ? S.phase : "")}</div>
      <div class="fG" title="${limited ? "Batting first or chasing; bowling first or defending" : "The match's innings 1-2, or 3-4"}"><span class="fL">Innings</span>${seg("gInn", [["", "Any"], ["1", limited ? "1st (setting)" : "1st or 2nd"], ["2", limited ? "2nd (chasing)" : "3rd or 4th"]], String(S.inn))}</div>
      <div class="fG ${S.kind === "bowl" ? "off" : ""}" title="Batting position (batting numbers only)"><span class="fL">Batting at</span>${seg("gPos", [["", "Any"], ["top", "1-3"], ["mid", "4-7"], ["low", "8-11"]], S.pos)}</div>
      <div class="fG"><span class="fL">At least</span><select id="gMin">${[0, 1, 5, 10, 20, 50, 100].map(n => `<option value="${n}" ${+S.min === n ? "selected" : ""}>${n ? `${n} ${GRID_MIN[minKey]}` : "No minimum"}</option>`).join("")}</select></div>
      <span class="grow"></span><a class="linkBtn" id="gReset">Reset record filters</a></div>
    ${playerRow}${phaseNote}`;
}
function bindGridFilters(S, reload) {
  const set = (k, v) => { S[k] = v; reload(); };
  bindSeg("gSrc", v => set("src", v));
  bindSeg("gRes", v => set("res", v));
  bindSeg("gPhase", v => { if (gridLimited(S)) set("phase", v); });
  bindSeg("gInn", v => set("inn", v));
  bindSeg("gPos", v => { if (S.kind !== "bowl") set("pos", v); });
  $("#gLvl").onchange = e => set("lvl", e.target.value === SKILL_FAMILY[S.fmt] ? "" : e.target.value);
  $("#gY0").onchange = e => set("y0", e.target.value);
  $("#gY1").onchange = e => set("y1", e.target.value);
  $("#gMin").onchange = e => set("min", +e.target.value);
  let ot;
  $("#gOpp").oninput = e => { clearTimeout(ot); const v = e.target.value.trim(); ot = setTimeout(() => { if (v !== S.opp) set("opp", v); }, 450); };
  bindMsel("gComps", S, "comps", reload);
  $("#gReset").onclick = () => { for (const k of ["src", "lvl", "comps", "y0", "y1", "opp", "res", "phase", "inn", "pos", "min"]) S[k] = Array.isArray(GRID_DEF[k]) ? [] : GRID_DEF[k]; reload(true); };
}
// The table: the player, then his record, then the ratings; who he is and plays for (and extra: contract,
// club games missed, drop cost) trail at the end. lead: extra leading cells per row (the squad's pick button).
function gridTable(S, rows, { lead = null, cls = () => "", country = true, extra = [], empty = "No players match these filters." } = {}) {
  const sc = gridCols(S), tipOf = k => GRID_TIP[k] || STAT_TIP[k];
  const head = [...(lead ? [["", ""]] : []), ["name", "Player", "sticky"], ["age", "Age", "num"],
    ...sc.map(([k, l]) => ["s:" + k, l, "num" + (DERIVED.has(k) ? " derived" : "")]), ...rcolHead(),
    ["", "Role"], ...(country ? [["", "Country"]] : []), ["", "Teams"], ...extra.map(e => ["", e.label])];
  const html = sortHead(head, S) + "<tbody>" + (rows.map(p => `<tr class="click ${cls(p)}" data-row="${p.id}">${lead ? `<td class="c pickCell">${lead(p)}</td>` : ""}
      <td class="sticky"><div class="nameRow"><a class="pname" data-player="${p.id}">${esc(p.name)}</a>${p.keeper ? ` <span class="wk">WK</span>` : ""}</div></td>
      <td class="num">${num(p.age)}</td>
      ${sc.map(([k]) => `<td class="num ${S.sort === "s:" + k ? "sortedCol" : ""}">${statCell(p.stats, k)}</td>`).join("")}
      ${rcolCells(p)}
      <td class="sub2">${esc(p.role)}</td>${country ? `<td class="sub2">${esc(p.nat)}</td>` : ""}
      <td class="sub2 teamsCell" title="${esc(p.teams.join(", "))}">${esc(p.teams.slice(0, 2).join(", ")) || `<span class="dash">–</span>`}</td>
      ${extra.map(e => `<td class="${e.cls || ""}">${e.cell(p)}</td>`).join("")}</tr>`).join("")
    || `<tr><td colspan="${head.length}" class="empty">${empty}</td></tr>`) + "</tbody>";
  return { html, tips: Object.fromEntries(sc.filter(([k]) => tipOf(k)).map(([k]) => ["s:" + k, tipOf(k)])) };
}
function bindGridHead(table, S, tips, reload) {
  $$("th[data-sort]", table).forEach(th => {
    if (tips[th.dataset.sort]) th.title = tips[th.dataset.sort];
    th.onclick = () => {
      const k = th.dataset.sort;
      if (S.sort === k) S.dir = -S.dir; else { S.sort = k; S.dir = GRID_LOW.has(k) ? 1 : -1; }
      reload();
    };
  });
}
function gridQualNote(S, d) {       // rate stats rank only players with a big enough sample
  const m = d.mins && d.mins[S.sort.slice(2)];
  return m ? `Ranked on ${$("th.sorted") ? $("th.sorted").textContent.replace(/[▾▴]/g, "").trim() : "this"}: players with fewer than ${m[1]} ${{ inns: "innings", bf: "balls faced", bwk: "wickets", bb: "balls bowled" }[m[0]] || m[0]} come after the rest.` : "";
}
function rowMenu(ev, items) {       // items: [label, fn, cls]
  closeRowMenu();
  const m = document.createElement("div");
  m.className = "rowMenu";
  m.innerHTML = items.map(([l, , c = ""], i) => `<button data-i="${i}" class="${c}">${l}</button>`).join("");
  document.body.appendChild(m);
  const w = m.offsetWidth, h = m.offsetHeight;
  m.style.left = Math.min(ev.clientX + 4, innerWidth - w - 8) + "px";
  m.style.top = Math.min(ev.clientY + 4, innerHeight - h - 8) + "px";
  $$("button", m).forEach(b => b.onclick = e => { e.stopPropagation(); closeRowMenu(); items[+b.dataset.i][1](); });
  setTimeout(() => document.addEventListener("click", closeRowMenu, { once: true }), 0);
}
function closeRowMenu() { $$(".rowMenu").forEach(x => x.remove()); }

// ═══ SQUAD ═══════════════════════════════════════════════════════════════════════════════════════════════════
VIEWS.squad = { fn: squad };
const SQ_DEF = { fmt: "test", tab: "pool", q: "", role: "", favOnly: false, ...GRID_DEF };
async function squad(p, tk) {
  const S = vstate("squad", SQ_DEF);
  if (!Array.isArray(S.comps)) S.comps = [];
  if (p.fmt && FMTS.includes(p.fmt)) { S.fmt = p.fmt; saveUI(); consumeParams(); }
  const d = await api(`/api/squad?fmt=${S.fmt}`);
  if (stale(tk)) return;
  crumbs(["Squad"]);
  if (d.club) return clubSquad(d, S, tk);
  const open = !!d.due;                       // the selectors' window: the one chance to pick this squad
  let sq = [...d.squad], rows = [], byId = {}, meta = null, optKey = null, seq = 0;
  const favs = new Set(d.pool.filter(x => x.fav).map(x => x.id));
  $("#view").innerHTML = `<div class="pageHead"><div><h1>National squads</h1><div class="sub">${open
      ? `Shortlist as many as you like, then cut it to ${d.min}-${d.max} players and confirm it. Once confirmed it is fixed for ${esc(d.due.comp_name)}.`
      : `Squads are picked once, when the selectors ask (about two weeks before a tour or ICC event), and stay fixed until then.`}</div></div>
      <div class="right">${seg("sqFmt", FMTS.map(f => [f, FMT[f]]), S.fmt)}</div></div>
    <div id="sqBar"></div>
    <div class="tabsBar" id="sqTabs"></div>
    <section class="panel pad gridF" id="sqF"><div class="sub2">Loading records…</div></section>
    <div class="gridBar">${seg("gKind", [["bat", "Batting"], ["bowl", "Bowling"], ["all", "All-round"]], S.kind)}
      <div class="search"><svg viewBox="0 0 24 24">${I.search}</svg><input id="sqQ" placeholder="Search players" value="${esc(S.q)}"></div>
      <select id="sqRole"><option value="">All roles</option>${ROLES_P.map(r => `<option ${r === S.role ? "selected" : ""}>${r}</option>`).join("")}</select>
      <label class="chk"><input type="checkbox" id="sqFav" ${S.favOnly ? "checked" : ""}> Favourites</label>
      ${rcolsBox()}
      <span class="grow"></span><span class="count" id="sqN"></span></div>
    <div id="sqBody"></div>`;
  bindSeg("sqFmt", f => { S.fmt = f; saveUI(); go("squad", {}, { replace: true }); });
  let saveT = null;
  const status = (t, cls = "") => { const m = $("#sqMsg"); if (m) { m.textContent = t; m.className = "saveState " + cls; } };
  const persist = () => {
    if (!open) return;
    clearTimeout(saveT);
    status("Saving…");
    saveT = setTimeout(async () => {
      try { await api("/api/squad", { fmt: S.fmt, ids: sq }); status("Shortlist saved", "ok"); }
      catch (e) { status(e.message, "bad"); }
    }, 400);
  };
  const toggle = id => {
    if (id === d.captain && sq.includes(id)) return toast(`<b>${esc(d.captain_name)} is the captain.</b> Change the captaincy on the Board before dropping him.`);
    sq = sq.includes(id) ? sq.filter(x => x !== id) : [...sq, id]; persist(); drawBar(); drawTabs(); drawBody();
  };
  // club cricket (domestic and franchise) the squad's players miss while the tour or event holds them
  const missLine = ids => {
    const M = d.misses, by = {};
    let n = 0, who = 0;
    for (const id of ids) { const m = M.players[id]; if (!m) continue; n += m.n; who++; for (const [c, k] of m.comps) by[c] = (by[c] || 0) + k; }
    const win = `${fmtShort(M.start)} – ${fmtShort(M.end)}`;
    const tail = M.partial ? " Next year's domestic fixtures aren't published yet, so games then aren't counted." : "";
    return n ? `<b>Club cricket missed</b> (${win}): ${n} games by ${who} player${who > 1 ? "s" : ""} — ${Object.entries(by).sort((a, b) => b[1] - a[1]).map(([c, k]) => `${k} ${esc(c)}`).join(" · ")}.${tail}`
      : `<b>Club cricket missed</b> (${win}): none.${tail}`;
  };
  const dropped = () => Object.entries(d.prices).filter(([id]) => !sq.includes(id)).map(([id, x]) => ({ id, ...x }));
  const dropCost = () => dropped().reduce((t, x) => t + x.cost, 0);
  const moneyK = v => v >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : `$${Math.round(v / 1e3)}k`;
  const years = w => w >= 52 ? `${(w / 52).toFixed(1)} yr` : `${w} wk`;
  const drawBar = () => {
    const n = sq.length, over = n - d.max, under = d.min - n, cost = dropCost(), short = cost > d.influence + 1e-9, ok = over <= 0 && under <= 0 && !short;
    const verdict = !open ? `<span class="chip">Fixed</span>` : short ? `<span class="chip warn">Drops cost ◆${cost.toFixed(1)}, you have ◆${d.influence.toFixed(1)}</span>` : over > 0 ? `<span class="chip warn">Drop ${over} to confirm</span>`
      : under > 0 ? `<span class="chip warn">Add ${under} more to confirm</span>` : `<span class="chip good">Ready to confirm</span>`;
    $("#sqBar").innerHTML = `<div class="panel pad sqStatus ${open ? "open" : ""}">
      <div class="sqStatN"><span class="sqCount ${over > 0 ? "over" : ""}">${n}<small>/${d.max}</small></span><span class="sub2">${open ? "shortlisted" : "in the squad"}</span></div>
      <div class="sqStatTxt">${open ? `<b>The selectors need your ${FMT[S.fmt]} squad for ${esc(d.due.comp_name)}</b>
        <div class="sub2">First match ${d.due.first ? fmtDay(d.due.first) : "soon"}. A squad is ${d.min}-${d.max} players; the game waits until you confirm it, and it cannot be changed afterwards.</div>`
        : `<b>${FMT[S.fmt]} squad</b><div class="sub2">Picked when the selectors last asked. You can still browse the records.</div>`}
        <div class="sqStatState">${verdict}${open && dropped().length ? ` <span class="chip" title="${esc(dropped().map(x => (byId[x.id] || d.pool.find(y => y.id === x.id) || { name: x.id }).name + " ◆" + x.cost).join(", "))}">${dropped().length} dropped · ◆${cost.toFixed(1)}</span>` : ""} <span class="saveState" id="sqMsg"></span></div></div>
      ${open ? `<button class="go big" id="sqConfirm" ${ok ? "" : "disabled"} title="${ok ? "" : short ? "Not enough influence for these drops" : over > 0 ? `Drop ${over} first` : `Add ${under} more first`}">Confirm squad ${icon("play")}</button>` : ""}</div>`;
    if (open) $("#sqConfirm").onclick = confirm;
  };
  const drawTabs = () => {
    $("#sqTabs").innerHTML = [["squad", `Selected squad <span class="tabN ${sq.length > d.max ? "over" : ""}">${sq.length}/${d.max}</span>`],
      ["pool", `Available players <span class="tabN">${rows.length || d.pool.length}</span>`],
      ["contract", `Contracted players <span class="tabN">${rows.filter(x => x.grade).length}</span>`]]
      .map(([k, l]) => `<button data-t="${k}" class="${k === S.tab ? "on" : ""}">${l}</button>`).join("");
    $$("#sqTabs button").forEach(b => b.onclick = () => { S.tab = b.dataset.t; saveUI(); drawTabs(); drawBody(); });
  };
  const minKey = () => ({ bat: "inns", bowl: "binns", all: "m" })[S.kind];
  const shown = () => {
    const q = S.q.toLowerCase(), inSq = new Set(sq);
    return rows.filter(x => S.tab === "squad" ? inSq.has(x.id)
      : S.tab === "contract" ? !!x.grade && (!q || x.name.toLowerCase().includes(q)) && (!S.role || x.role === S.role) && (!S.favOnly || favs.has(x.id))
      : (!q || x.name.toLowerCase().includes(q)) && (!S.role || x.role === S.role) && (!S.favOnly || favs.has(x.id)) && (inSq.has(x.id) || (x.stats[minKey()] || 0) >= +S.min));
  };
  const drawBody = () => {
    if (!meta) return;
    const inSq = new Set(sq), xs = shown();
    $("#sqN").textContent = S.tab === "squad" ? `${xs.length} shortlisted` : S.tab === "contract" ? `${xs.length} contracted` : `${xs.length} of ${rows.length} players`;
    const lead = open ? x => x.id === d.captain && inSq.has(x.id) ? `<button class="pickBtn on noNav" disabled title="Captain: change the captaincy on the Board to drop him">C</button>`
      : inSq.has(x.id) ? `<button class="pickBtn on noNav" data-pick="${x.id}" title="Remove from the squad">✓</button>`
      : `<button class="pickBtn noNav" data-pick="${x.id}" title="Add to the squad">+</button>` : null;
    const extra = [{ label: "Contract", cls: "sub2", cell: x => x.grade ? `${x.grade} · ${moneyK(x.salary)}` : `<span class="dash">–</span>` }];
    if (d.misses) extra.push({ label: "Club games missed", cls: "sub2", cell: x => {
      const m = d.misses.players[x.id];
      return m ? `<span title="${esc(m.teams.join(", ") + ": " + m.comps.map(([c, n]) => `${n} ${c}`).join(", "))}">${m.n} <span class="faint">${esc(m.comps.map(([c, n]) => `${n} ${c}`).join(" · "))}</span></span>` : `<span class="dash">–</span>`;
    } });
    if (S.tab === "squad") extra.push({ label: "Drop cost", cls: "sub2", cell: x => {
      const c = d.prices[x.id];
      return x.id === d.captain ? `<span class="chip acc" title="Captain">C</span>` : c ? `${c.cost ? `◆${c.cost.toFixed(1)}` : "free"} <span class="faint">${years(c.weeks)}</span>` : `<span class="dash">new</span>`;
    } });
    const T = gridTable(S, xs, { lead, cls: x => S.tab !== "squad" && inSq.has(x.id) ? "picked" : "", country: false, extra,
      empty: S.tab === "squad" ? "Nobody shortlisted yet. Add players from Available players." : S.tab === "contract" ? "No contracted players match these filters." : "No players match these filters." });
    let bal = "";
    if (S.tab === "squad") {
      const ps = sq.map(id => byId[id]).filter(Boolean), cnt = r => ps.filter(x => x.role === r).length, minPace = S.fmt === "test" ? 4 : 3;
      bal = `<div class="balGrid">${[["Batters", cnt("Batter"), 4], ["Keepers", ps.filter(x => x.keeper).length, 1], ["All-round", cnt("All-rounder"), 1],
        ["Pace", ps.filter(x => x.bowl === "pace" && x.bowl_r >= 45).length, minPace], ["Spin", ps.filter(x => x.bowl === "spin" && x.bowl_r >= 45).length, 1]]
        .map(([k, v, mn]) => `<div class="bal ${v < mn ? "low" : ""}" title="${v < mn ? `Suggest at least ${mn}` : ""}"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("")}</div>`;
    }
    if (S.tab === "squad" && d.misses) bal += `<div class="sub2" style="margin:0 0 10px">${missLine(sq)}</div>`;
    $("#sqBody").innerHTML = `${bal}<div class="tableWrap gridWrap"><table class="t gridT" id="sqT">${T.html}</table></div><div class="gridFoot sub2" id="sqFoot"></div>`;
    $("#sqFoot").textContent = gridQualNote(S, meta);
    bindGridHead($("#sqT"), S, T.tips, load);
    $$("#sqT [data-pick]").forEach(b => b.onclick = e => { e.stopPropagation(); toggle(b.dataset.pick); });
    $$("#sqT tr[data-row]").forEach(tr => tr.onclick = e => {
      if (e.target.closest("button,a")) return;
      const id = tr.dataset.row, x = byId[id], on = inSq.has(id);
      rowMenu(e, [...(open && !(on && id === d.captain) ? [[on ? `Remove ${esc(x.name)} from the squad` : `Add ${esc(x.name)} to the squad`, () => toggle(id), on ? "danger" : "primary"]] : []),
        ["Open player page", () => go("player", { id })], [favs.has(id) ? "Remove from favourites" : "Add to favourites", () => fav(id)]]);
    });
  };
  const fav = async id => {
    const on = !favs.has(id);
    try { await api("/api/favourite", { id, on }); on ? favs.add(id) : favs.delete(id); drawBody(); } catch (e) { toast(esc(e.message)); }
  };
  const load = async (refilter = false) => {
    gridFix(S); saveUI();
    const my = ++seq;
    $("#sqBody").classList.add("busy");
    const r = await api(`/api/statgrid?${new URLSearchParams(gridQuery(S, { scope: "squad" }))}`);
    if (my !== seq || stale(tk)) return;
    $("#sqBody").classList.remove("busy");
    const keep = S.comps.filter(c => r.options.comps.includes(c));
    if (keep.length !== S.comps.length) { S.comps = keep; return load(true); }
    rows = r.players; byId = Object.fromEntries(rows.map(x => [x.id, x])); meta = r;
    rows.forEach(x => { if (x.fav) favs.add(x.id); });
    const key = [S.fmt, S.src, gridLvl(S), S.kind, r.options.phases].join("|");
    if (refilter || key !== optKey) {
      optKey = key;
      $("#sqF").innerHTML = gridFilters(S, r.options);
      bindGridFilters(S, load);
    }
    drawTabs(); drawBody();
  };
  bindSeg("gKind", v => { S.kind = v; load(true); });
  let qt; $("#sqQ").oninput = e => { clearTimeout(qt); qt = setTimeout(() => { S.q = e.target.value; saveUI(); drawBody(); }, 120); };
  $("#sqRole").onchange = e => { S.role = e.target.value; saveUI(); drawBody(); };
  $("#sqFav").onchange = e => { S.favOnly = e.target.checked; saveUI(); drawBody(); };

  const confirm = () => {
    if (sq.length < d.min || sq.length > d.max) return toast(`<b>Not yet:</b> a squad is ${d.min}-${d.max} players (${sq.length} shortlisted).`);
    const ps = sq.map(id => byId[id] || d.pool.find(x => x.id === id)).filter(Boolean);
    modal(`<h2 style="margin:0 0 6px">Confirm the ${FMT[S.fmt]} squad?</h2>
      <div class="sub2" style="margin-bottom:12px">${ps.length} players for ${esc(d.due.comp_name)}. Once confirmed it is final: you cannot change it for this tour or event.</div>
      <div class="sqConfirmList">${ps.map(x => `<span class="chip">${esc(x.name)} <span class="sub2">${esc(x.role)}</span></span>`).join("")}</div>
      ${d.misses ? `<div class="sub2" style="margin-top:10px">${missLine(sq)}</div>` : ""}
      ${dropped().length ? `<div class="ph" style="margin-top:14px">Dropped from the squad</div><div class="sqConfirmList">${dropped().map(x => { const q = byId[x.id] || d.pool.find(y => y.id === x.id); return `<span class="chip">${esc(q ? q.name : x.id)} <span class="sub2">${years(x.weeks)} · ${x.cost ? `◆${x.cost.toFixed(1)}` : "free"}</span></span>`; }).join("")}</div>
        <div class="sub2" style="margin-top:8px">Total <b>◆${dropCost().toFixed(1)}</b> of your ◆${d.influence.toFixed(1)} influence.</div>` : ""}
      <div class="mdFoot" style="margin-top:16px"><button class="go big" id="sqYes">Confirm squad</button><button class="ghost" id="sqNo">Keep editing</button></div>`);
    $("#sqNo").onclick = closeModal;
    $("#sqYes").onclick = async () => {
      $("#sqYes").disabled = true;
      try {
        clearTimeout(saveT);
        await api("/api/squad", { fmt: S.fmt, ids: sq, confirm: true });
        closeModal();
        ST = await api("/api/status"); header();
        toast(`<b>${FMT[S.fmt]} squad confirmed.</b> ${ST.squad_due ? `Next: the ${FMT[ST.squad_due.format]} squad.` : "Press Continue when you're ready."}`);
        if (ST.squad_due) go("squad", { fmt: ST.squad_due.format }, { replace: true }); else go("squad", {}, { replace: true });
      } catch (e) { $("#sqYes").disabled = false; toast(`<b>Not confirmed:</b> ${esc(e.message)}`); }
    };
  };
  drawBar(); drawTabs();
  if (open && sq.length) status("Shortlist saved", "ok");
  await load(true);
}
function clubSquad(d, S0, tk) {
  const S = vstate("clubSquad", { q: "", role: "", sort: "best", dir: -1 });
  S.fmt = S0.fmt;
  const AWAY = { national: "International duty", franchise: "Franchise league" };
  const val = (x, k) => ({ best: Math.max(x.bat, x.bowl_r), name: x.name, age: x.age, bat: x.bat, bowl: x.bowl_r, m: x.season.m || 0, runs: x.season.runs || 0, wkts: x.season.bwk || 0, role: x.role, away: x.away || "" })[k];
  const away = d.pool.filter(x => x.away).length;
  $("#view").innerHTML = `<div class="pageHead"><div><h1>Squad</h1><div class="sub">Your whole registered squad is available for every match: there's no squad to pick. Set the XI on Home on match day.</div></div>
      <div class="right">${seg("sqFmt", FMTS.map(f => [f, FMT[f]]), S.fmt)}</div></div>
    <div class="kpis" style="margin-bottom:16px"><div class="kpi"><div class="k">Registered</div><div class="v">${d.pool.length}</div></div>
      <div class="kpi"><div class="k">Available now</div><div class="v" style="color:var(--good)">${d.pool.length - away}</div></div>
      <div class="kpi"><div class="k">Away this week</div><div class="v" style="color:${away ? "var(--warn)" : "inherit"}">${away}</div></div>
      <div class="kpi"><div class="k">Keepers</div><div class="v">${d.pool.filter(x => x.keeper).length}</div></div></div>
    <div class="toolbar"><div class="search"><svg viewBox="0 0 24 24">${I.search}</svg><input id="clQ" placeholder="Search players" value="${esc(S.q)}"></div>
      <select id="clRole"><option value="">All roles</option>${ROLES_P.map(r => `<option ${r === S.role ? "selected" : ""}>${r}</option>`).join("")}</select></div>
    <div class="tableWrap"><table class="t" id="clT"></table></div>`;
  bindSeg("sqFmt", f => { S0.fmt = f; saveUI(); go("squad", {}, { replace: true }); });
  const cols = [["name", "Player"], ["role", "Role"], ["age", "Age", "num"], ["", `${FMT[S.fmt]} record`], ["bat", `${FMT[S.fmt]} bat`, "num"], ["bowl", "Bowl", "num"], ["m", "M", "num"], ["runs", "Runs", "num"], ["wkts", "Wkts", "num"], ["away", "This week"]];
  const draw = () => {
    const q = S.q.toLowerCase();
    const rows = d.pool.filter(x => (!q || x.name.toLowerCase().includes(q)) && (!S.role || x.role === S.role)).sort((a, b) => S.dir * cmp(val(a, S.sort), val(b, S.sort)));
    $("#clT").innerHTML = sortHead(cols, S) + "<tbody>" + rows.map(x => `<tr class="click ${x.away ? "na" : ""}" data-player="${x.id}"><td><span class="pname">${esc(x.name)}</span>${x.keeper ? ` <span class="wk">WK</span>` : ""}</td>
      <td class="sub2">${esc(x.role)}</td><td class="num">${num(x.age)}</td><td class="recCell">${recLine(x.rec) || `<span class="dash">–</span>`}</td><td class="num">${batR(x)}</td><td class="num">${bowlR(x)}</td>
      <td class="num">${x.season.m || 0}</td><td class="num">${x.season.runs || 0}</td><td class="num">${x.season.bwk || 0}</td>
      <td>${x.away ? `<span class="chip warn">${AWAY[x.away] || esc(x.away)}</span>` : `<span class="chip good">Available</span>`}</td></tr>`).join("") + "</tbody>";
    bindSort($("#clT"), S, draw, { name: 1, role: 1, age: 1, away: 1 });
  };
  let qt; $("#clQ").oninput = e => { clearTimeout(qt); qt = setTimeout(() => { S.q = e.target.value; saveUI(); draw(); }, 120); };
  $("#clRole").onchange = e => { S.role = e.target.value; saveUI(); draw(); };
  draw();
}

// ═══ TRAINING ════════════════════════════════════════════════════════════════════════════════════════════════
VIEWS.training = { fn: training };
async function training(_, tk) {
  const S = vstate("training", { q: "", role: "", sort: "name", dir: 1 });
  const d = await api("/api/training");
  if (stale(tk)) return;
  crumbs(["Training"]);
  const T = d.settings, onAuto = d.players.filter(p => p.auto).length;
  const focusName = f => !f ? "general" : f.attribute ? ATTR[f.attribute] : FMT[f.format];
  const val = (p, k) => ({ name: p.name, age: p.age, role: p.role, test: p.formats.test.ability, odi: p.formats.odi.ability, t20: p.formats.t20.ability, weeks: p.weeks_trained })[k];
  $("#view").innerHTML = `<div class="pageHead"><div><h1>Training</h1><div class="sub">The coaches set each player's focus (Auto), or set one yourself. It saves straight away and runs all season.</div></div>
      <div class="right"><span class="chip acc">${onAuto} of ${d.players.length} on auto</span>
        <button class="ghost sm" id="trAllAuto">All on auto</button><button class="ghost sm" id="trAllManual" title="Keep every player's current focus as your own choice">All manual</button></div></div>
    <section class="panel pad" style="margin-bottom:16px"><div class="ph">How training works</div>
      <div class="sub2" style="font-size:12.5px;line-height:1.6">A season focused on one <b>skill</b> adds up to <b>+${T.gain}</b> to it (less with age) and takes the same amount, spread out, from the player's
      other skills of that role. A <b>format</b> focus moves strength from the other formats into that one. Players still develop mainly by <b>playing</b>:
      more and higher-level cricket, and staying active in a format. A <b>batting position</b> is set beside the focus: his domestic club bats him there.
      On <b>Auto</b> the coaches work on his weakest style skill for his main format and role (chosen each season); it never trains the headline skill.</div></section>
    <div class="toolbar"><div class="search"><svg viewBox="0 0 24 24">${I.search}</svg><input id="trQ" placeholder="Search players" value="${esc(S.q)}"></div>
      <select id="trRole"><option value="">All roles</option>${ROLES_P.map(r => `<option ${r === S.role ? "selected" : ""}>${r}</option>`).join("")}</select></div>
    <div class="tableWrap"><table class="t" id="trT"></table></div>`;
  const cols = [["name", "Player"], ["role", "Role"], ["age", "Age", "num"], ["test", "Test bat · bowl", "num"], ["odi", "ODI", "num"], ["t20", "T20", "num"], ["", "Focus"], ["weeks", "Weeks", "num"], ["", "Bats at"], ["", ""]];
  const posName = n => n === 1 ? "Opener" : "No. " + n;
  const draw = () => {
    const q = S.q.toLowerCase();
    const rows = d.players.filter(p => (!q || p.name.toLowerCase().includes(q)) && (!S.role || p.role === S.role)).sort((a, b) => S.dir * cmp(val(a, S.sort), val(b, S.sort)));
    $("#trT").innerHTML = sortHead(cols, S) + "<tbody>" + rows.map(p => {
      const cur = p.auto ? "auto" : p.training ? (p.training.attribute ? "a:" + p.training.attribute : "f:" + p.training.format) : "";
      const opts = `<option value="auto" ${p.auto ? "selected" : ""}>Auto: ${esc(focusName(p.auto_focus))}</option><option value="" ${cur === "" ? "selected" : ""}>General (no focus)</option><optgroup label="Skill">${p.attrs.map(a => `<option value="a:${a}" ${cur === "a:" + a ? "selected" : ""}>${ATTR[a]}</option>`).join("")}</optgroup>
        <optgroup label="Format">${FMTS.map(f => `<option value="f:${f}" ${cur === "f:" + f ? "selected" : ""}>${FMT[f]}</option>`).join("")}</optgroup>`;
      const fr = f => `${R(p.formats[f].ability)} ${p.formats[f].attack ? R(p.formats[f].attack) : ""}`;
      return `<tr><td><a class="pname" data-player="${p.id}">${esc(p.name)}</a>${p.rec && p.rec.m ? `<div class="pcRec">${FMT[p.rec_fmt]} ${recLine(p.rec)}</div>` : ""}</td><td class="sub2">${esc(p.role)}</td><td class="num">${num(p.age)}</td>
        <td class="num">${fr("test")}</td><td class="num">${fr("odi")}</td><td class="num">${fr("t20")}</td>
        <td><select data-train="${p.id}" style="${!p.auto ? "border-color:var(--mineLine)" : ""}">${opts}</select></td><td class="num">${p.weeks_trained}</td>
        <td><select data-pos="${p.id}" style="${p.bat_position ? "border-color:var(--mineLine)" : ""}"><option value="">Where his club picks</option>${d.positions.map(n => `<option value="${n}" ${p.bat_position === n ? "selected" : ""}>${posName(n)}</option>`).join("")}</select></td>
        <td><span class="saveState" id="ts-${p.id}"></span></td></tr>`;
    }).join("") + "</tbody>";
    bindSort($("#trT"), S, draw, { name: 1, role: 1, age: 1 });
    $$("[data-train]").forEach(s => s.onchange = async () => {
      const v = s.value, focus = !v ? null : v === "auto" ? { auto: true } : v.startsWith("a:") ? { attribute: v.slice(2) } : { format: v.slice(2) };
      const m = $(`#ts-${s.dataset.train}`);
      try {
        const r = await api("/api/training", { player: s.dataset.train, focus }); const p = d.players.find(x => x.id === s.dataset.train);
        p.auto = v === "auto"; p.training = r.focus; if (p.auto) p.auto_focus = r.focus;
        m.textContent = "Saved"; m.className = "saveState ok"; s.style.borderColor = p.auto ? "" : "var(--mineLine)";
        $(".pageHead .chip").textContent = `${d.players.filter(x => x.auto).length} of ${d.players.length} on auto`;
      }
      catch (e) { m.textContent = e.message; m.className = "saveState bad"; }
    });
    $$("[data-pos]").forEach(s => s.onchange = async () => {
      const position = s.value ? +s.value : null, m = $(`#ts-${s.dataset.pos}`);
      try { await api("/api/training", { player: s.dataset.pos, position }); d.players.find(x => x.id === s.dataset.pos).bat_position = position; m.textContent = "Saved"; m.className = "saveState ok"; s.style.borderColor = position ? "var(--mineLine)" : ""; }
      catch (e) { m.textContent = e.message; m.className = "saveState bad"; }
    });
  };
  let qt; $("#trQ").oninput = e => { clearTimeout(qt); qt = setTimeout(() => { S.q = e.target.value; saveUI(); draw(); }, 120); };
  $("#trRole").onchange = e => { S.role = e.target.value; saveUI(); draw(); };
  const all = auto => async () => { await api("/api/training/all", { auto }); training(_, tk); };
  $("#trAllAuto").onclick = all(true);
  $("#trAllManual").onclick = all(false);
  draw();
}

// ═══ SCOUTING ════════════════════════════════════════════════════════════════════════════════════════════════
VIEWS.scouting = { fn: scouting };
const SC_DEF = { fmt: "t20", mode: "stats", comp: "", team: "", role: "", nat: "", age0: "", age1: "", q: "", limit: 150, ...GRID_DEF };
async function scouting(_, tk) {
  const S = vstate("scout", SC_DEF), F = FILTERS;
  if (!Array.isArray(S.comps)) S.comps = [];
  if (S.mode === "stats" && !S.sort.startsWith("s:") && !["name", "age", ...RCOL_SORTS].includes(S.sort)) S.sort = "s:runs";
  crumbs(["Scouting"]);
  const nats = [...new Set(F.teams.filter(t => t.kind === "national").map(t => t.name))].sort();
  $("#view").innerHTML = `<div class="pageHead"><div><h1>Scouting</h1><div class="sub">Every player in the world: his record under any filters (real, in game or both), or the scouts' ratings.</div></div>
      <div class="right">${seg("scFmt", FMTS.map(f => [f, FMT[f]]), S.fmt)}${seg("scMode", [["stats", "Records"], ["ratings", "Ratings"]], S.mode)}</div></div>
    <section class="panel pad gridF" id="scF"><div class="sub2">Loading records…</div></section>
    <div class="gridBar"><span id="scKindBox">${seg("gKind", [["bat", "Batting"], ["bowl", "Bowling"], ["all", "All-round"]], S.kind)}</span>
      <span class="${S.mode === "stats" ? "" : "hidden"}" id="scRatesBox">${rcolsBox()}</span>
      <span id="scNums" class="${S.mode === "ratings" ? "" : "hidden"}">${numsBox()}</span>
      <span class="grow"></span><span class="count" id="sN"></span></div>
    <div class="tableWrap gridWrap" style="max-height:calc(100vh - 250px)"><table class="t gridT" id="sT"></table></div>
    <div class="gridFoot sub2" id="sFoot"></div>
    <div style="text-align:center;margin-top:12px" id="sMore"></div>`;
  const playerRow = () => `<div class="fRow"><span class="fTitle">Players</span>
      <div class="fG"><span class="fL">Name</span><div class="search"><svg viewBox="0 0 24 24">${I.search}</svg><input id="sQ" placeholder="Player name" value="${esc(S.q)}"></div></div>
      <div class="fG"><span class="fL">Role</span><select id="sRole"><option value="">All roles</option>${[["batter", "Batters"], ["wicketkeeper", "Keepers"], ["all-rounder", "All-rounders"], ["pace", "Pace bowlers"], ["spin", "Spin bowlers"]].map(([k, v]) => `<option value="${k}" ${k === S.role ? "selected" : ""}>${v}</option>`).join("")}</select></div>
      <div class="fG"><span class="fL">Country</span><select id="sNat"><option value="">Any country</option>${nats.map(n => `<option ${n === S.nat ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></div>
      <div class="fG"><span class="fL">Age</span><input id="sAge0" type="number" min="14" max="50" placeholder="From" value="${esc(S.age0)}" class="ageIn"><span class="fDash">to</span><input id="sAge1" type="number" min="14" max="50" placeholder="To" value="${esc(S.age1)}" class="ageIn"></div>
      <div class="fG"><span class="fL">Plays in</span><select id="sComp"><option value="">Any competition</option>${F.competitions.map(c => `<option value="${c.id}" ${c.id === S.comp ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select>
        <select id="sTeam"></select></div>
      <span class="grow"></span><a class="linkBtn" id="sReset">Reset all</a></div>`;
  let optKey = null, seq = 0;
  const reset = () => { S.limit = SC_DEF.limit; load(); };
  const bindPlayers = () => {
    const teamOpts = () => {
      const ts = F.teams.filter(t => !S.comp || t.comps.includes(S.comp));
      $("#sTeam").innerHTML = `<option value="">Any team</option>` + ts.map(t => `<option value="${t.id}" ${t.id === S.team ? "selected" : ""}>${esc(t.name)}</option>`).join("");
    };
    teamOpts();
    $("#sComp").onchange = e => { S.comp = e.target.value; S.team = ""; teamOpts(); reset(); };
    $("#sTeam").onchange = e => { S.team = e.target.value; reset(); };
    $("#sRole").onchange = e => { S.role = e.target.value; reset(); };
    $("#sNat").onchange = e => { S.nat = e.target.value; reset(); };
    let at;
    for (const k of ["age0", "age1"]) $(`#s${k[0].toUpperCase()}${k.slice(1)}`).oninput = e => { clearTimeout(at); at = setTimeout(() => { S[k] = e.target.value; reset(); }, 400); };
    let qt; $("#sQ").oninput = e => { clearTimeout(qt); qt = setTimeout(() => { S.q = e.target.value; reset(); }, 250); };
    $("#sReset").onclick = () => { Object.assign(S, SC_DEF, { comps: [], fmt: S.fmt, mode: S.mode }); saveUI(); go("scouting", {}, { replace: true }); };
  };
  const drawFilters = o => {
    $("#scF").innerHTML = (S.mode === "stats" ? gridFilters(S, o, playerRow()) : playerRow());
    if (S.mode === "stats") bindGridFilters(S, refilter => { S.limit = SC_DEF.limit; load(refilter === true); });
    bindPlayers();
  };
  const load = async (refilter = false) => {
    const stats = S.mode === "stats";
    if (stats) gridFix(S);
    saveUI();
    const my = ++seq;
    const q = { ...gridQuery(S, { scope: "world", limit: S.limit, min: S.min }), q: S.q, role: S.role, nat: S.nat, age0: S.age0, age1: S.age1, comp: S.comp, team: S.team };
    if (!stats) Object.assign(q, { ratings: 1, min: 0, sort: S.sort.startsWith("s:") ? "bat" : S.sort });
    $("#sT").classList.add("busy");
    const d = await api(`/api/statgrid?${new URLSearchParams(q)}`);
    if (my !== seq || stale(tk)) return;
    $("#sT").classList.remove("busy");
    if (stats) {
      const keep = S.comps.filter(c => d.options.comps.includes(c));
      if (keep.length !== S.comps.length) { S.comps = keep; return load(true); }
    }
    const key = [S.mode, S.fmt, S.src, gridLvl(S), S.kind, d.options.phases].join("|");
    if (refilter || key !== optKey) { optKey = key; drawFilters(d.options); }
    $("#sN").textContent = `${d.total.toLocaleString()} players`;
    if (stats) {
      const T = gridTable(S, d.players, { empty: "No players with a record under these filters." });
      $("#sT").innerHTML = T.html;
      bindGridHead($("#sT"), S, T.tips, () => { S.limit = SC_DEF.limit; load(); });
      $("#sFoot").textContent = gridQualNote(S, d);
    } else {
      const lead = [["name", "Player", "sticky"], ["age", "Age", "num"], ["", "Country"], ["", "Role"], ["", "Teams"]];
      const attrs = BOWL.includes(S.sort) || S.sort === "bowl" ? [...BOWL, ...BAT] : [...BAT, ...BOWL];   // sorted by bowling: bowling first
      const cols = [...lead, ...attrs.map(a => a === "ability" ? ["bat", "Bat", "num"] : [a, ATTR[a], "num"])];
      const sortKey = S.sort.startsWith("s:") ? "bat" : S.sort;
      $("#sT").innerHTML = sortHead(cols, { sort: sortKey, dir: S.dir }) + "<tbody>" + d.players.map(p => `<tr class="click" data-player="${p.id}">
        <td class="sticky"><span class="pname">${esc(p.name)}</span>${p.keeper ? ` <span class="wk">WK</span>` : ""}</td><td class="num">${num(p.age)}</td><td class="sub2">${esc(p.nat)}</td>
        <td class="sub2">${esc(p.role)}</td><td class="sub2 teamsCell">${esc(p.teams.slice(0, 3).join(", "))}</td>
        ${attrs.map(a => `<td class="num">${RATING_NUMS(p.ratings[a], p.conf[a], p.z[a], (p.prime || {})[a], p.form[a], p.age)}</td>`).join("")}</tr>`).join("") + "</tbody>";
      $$("#sT th[data-sort]").forEach(th => th.onclick = () => {
        const k = th.dataset.sort;
        if (sortKey === k) S.dir = -S.dir; else { S.sort = k; S.dir = GRID_LOW.has(k) ? 1 : -1; }
        S.limit = SC_DEF.limit; load();
      });
      $("#sFoot").textContent = "";
    }
    $$("#sT tr[data-row]").forEach(tr => tr.onclick = e => { if (!e.target.closest("a,button")) go("player", { id: tr.dataset.row }); });
    $("#sMore").innerHTML = d.total > d.players.length ? `<button id="sMoreBtn">Show ${Math.min(150, d.total - d.players.length)} more</button>` : "";
    if ($("#sMoreBtn")) $("#sMoreBtn").onclick = () => { S.limit += 150; load(); };
  };
  bindSeg("scMode", v => {
    S.mode = v;
    if (v === "stats" && !S.sort.startsWith("s:")) { S.sort = S.kind === "bowl" ? "s:bwk" : "s:runs"; S.dir = -1; }
    if (v === "ratings" && S.sort.startsWith("s:")) { S.sort = S.kind === "bowl" ? "bowl" : "bat"; S.dir = -1; }
    $("#scRatesBox").classList.toggle("hidden", v !== "stats");
    $("#scNums").classList.toggle("hidden", v !== "ratings");
    $("#scKindBox").classList.toggle("hidden", v !== "stats");
    S.limit = SC_DEF.limit; load(true);
  });
  bindSeg("scFmt", v => { S.fmt = v; S.lvl = ""; S.phase = gridLimited(S) ? S.phase : ""; S.limit = SC_DEF.limit; load(true); });
  bindSeg("gKind", v => { S.kind = v; S.limit = SC_DEF.limit; load(true); });

  $("#scKindBox").classList.toggle("hidden", S.mode !== "stats");
  bindNums();
  await load(true);
}

// ═══ PLAYER ══════════════════════════════════════════════════════════════════════════════════════════════════
VIEWS.player = { fn: playerPage, parent: "scouting", nav: "scouting" };
async function playerPage(params, tk) {
  const S = vstate("player", { tab: "overview", hView: "allround", hFmt: "t20", sitFmt: "t20", yFmt: "test" });
  const d = await api(`/api/player/${encodeURIComponent(params.id)}`);
  if (stale(tk)) return;
  const p = d.info;
  crumbs([["Scouting", "scouting"], p.name]);
  const attrs = Object.keys(ATTR).filter(a => d.real_attrs.includes(a));
  const hasBowl = d.real_attrs.includes("attack");
  const bowlNow = f => hasBowl && d.ratings[f].attack ? (d.ratings[f].attack[1] + (d.ratings[f].control || [0, 0])[1]) / 2 : null;
  // bowling prime as bowlNow: the mean of attack's and control's (skills index 4)
  const bowlAt = (f, i) => { const a = d.ratings[f].attack, c = d.ratings[f].control || a;
    return hasBowl && a && a.length > i && c.length > i && a[i] != null && c[i] != null ? (a[i] + c[i]) / 2 : null; };
  const ppOf = v => v && lens() === "ability" ? PP(v[1], v[4], p.age) : "";
  const initials = p.name.split(" ").map(x => x[0]).join("").slice(0, 3);
  const status = p.retired ? `<span class="chip bad">Retired</span>` : d.status ? `<span class="chip warn">${esc(d.status)}</span>` : `<span class="chip good">Available</span>`;
  // the record leads: his career in each format beside the scouts' one-number view
  const C = d.career || {};
  const bowlFirst = hasBowl && FMTS.some(f => bowlNow(f) != null && bowlNow(f) > ((d.ratings[f].ability || [0, 0])[1] || 0));
  const recRow = f => {
    const c = C[f] || {}, ab = d.ratings[f].ability;
    return `<tr><td><b>${FMT[f]}</b></td><td class="num">${num(c.m || null)}</td><td class="num">${c.runs ? c.runs.toLocaleString() : num(null)}</td><td class="num">${num(c.avg)}</td><td class="num">${num(c.sr)}</td>
      ${hasBowl ? `<td class="num">${c.bwk ? c.bwk : num(null)}</td><td class="num">${num(c.bavg)}</td><td class="num">${num(c.econ)}</td>` : ""}
      <td class="num">${ab ? skillR(ab) + ppOf(ab) : num(null)}</td>${hasBowl ? `<td class="num">${bowlNow(f) != null ? lensR(bowlNow(f), bowlAt(f, 4), bowlAt(f, 1) != null && bowlAt(f, 6) != null ? bowlAt(f, 1) + bowlAt(f, 6) : null) + (lens() === "ability" ? PP(bowlNow(f), bowlAt(f, 4), p.age) : "") : num(null)}</td>` : ""}
      <td class="sub2">${esc((d.roles || {})[f] || "–")}</td></tr>`;
  };
  $("#view").innerHTML = `<section class="panel pHero">
      <div class="pHeroMain"><span class="mono2 ${bowlFirst ? "bowl" : ""}" aria-hidden="true">${esc(initials)}</span><div style="min-width:0">
        <div class="nameRow" style="gap:10px;flex-wrap:wrap"><h1>${esc(p.name)}</h1>${d.mine ? `<span class="chip acc">Your player</span>` : ""}</div>
        <div class="pMeta"><span>${esc(p.role)}</span><span>${p.age ?? "?"} years</span><span>${badge(p.nat, p.nat, "sm")}${esc(p.nat)}</span>${p.bat_hand ? `<span>${esc(p.bat_hand)}-hand bat</span>` : ""}
          ${p.bowl_style ? `<span>${esc(p.bowl_style)}</span>` : ""}<span class="muted">${p.generated ? `Debut ${p.debut}` : "Real player"}</span></div>
        <div class="pTags">${status}${p.franchise_only ? `<span class="chip warn">Franchise-only</span>` : ""}<span class="chip" title="Relation with his board, −100 to 100">Board relation ${p.relation}</span>
          ${d.registrations.map(r => `<span class="chip">${badge(r.team, r.team_name, "sm")}${esc(r.team_name)}<span class="faint">${r.comp ? esc(r.comp) : esc(r.kind)}</span></span>`).join("")}</div></div></div>
      <div class="pRec"><table class="t"><thead><tr><th>Career</th><th class="num">M</th><th class="num">Runs</th><th class="num">Avg</th><th class="num">SR</th>
        ${hasBowl ? `<th class="num">Wkts</th><th class="num" title="Bowling average">B avg</th><th class="num">Econ</th>` : ""}<th class="num" title="Scouts' batting rating">Bat</th>${hasBowl ? `<th class="num" title="Scouts' bowling rating">Bowl</th>` : ""}<th>Role</th></tr></thead>
        <tbody>${FMTS.map(recRow).join("")}</tbody></table></div>
    </section>
    <div id="orgPanel"></div>
    <div class="tabsBar" id="pTabs">${[["overview", "Overview"], ["career", "Stats in detail"], ["matches", "Matches and impact"], ["batting", "Batting detail"], ["scouting", "Scouting"]].map(([k, l]) => `<button data-t="${k}" class="${k === S.tab ? "on" : ""}">${l}</button>`).join("")}</div>
    <div id="pBody"></div>`;
  if (window.orgPlayerPanel) orgPlayerPanel(params.id);
  // the scouts' view follows the ratings lens (Ability, Playing at, Form, Prime, Stats only)
  const scoutSummary = () => {
    const mode = lens();
    if (mode === "off") return `<p class="note">Ratings are hidden (Stats only in the header). His record is above and in the Stats in detail tab; choose a view here to show the scouts' numbers.</p>`;
    const dash = `<span class="dash">–</span>`;
    const cell = v => skillR(v);
    const ex = d.expect || {};
    const expRow = k => (mode === "ability" || mode === "form") && FMTS.some(f => ex[f] && ex[f][k] != null) ? `<tr><td title="${mode === "form" ? "His form overall: the rating points it adds to or takes from his ability" : "Ability with his form: what he is playing at now, and what the AI selectors pick on"}"><b>${mode === "form" ? "Form overall" : "Playing at"}</b></td>${FMTS.map(f => `<td class="num">${ex[f] && ex[f][k] != null ? (mode === "form" ? FPTS(ex[f][k + "_form"]) : R(ex[f][k])) : dash}</td>`).join("")}</tr>` : "";
    const tbl = (keys, head) => keys.length ? `<div class="tableWrap flat"><table class="t"><thead><tr><th>${head}</th>${FMTS.map(f => `<th class="num">${FMT[f]}</th>`).join("")}</tr></thead><tbody>
      ${keys.map(a => `<tr><td>${ATTR[a]}</td>${FMTS.map(f => `<td class="num">${cell(d.ratings[f][a])}</td>`).join("")}</tr>`).join("")}
      ${expRow(head === "Batting" ? "bat" : "bowl")}</tbody></table></div>` : "";
    const note = { ability: "Ability: what he is now, as a percentile in the format's pool (50 is average; one scale per format, so a 70 in one league is a 70 in another). It moves slowly, with his results over seasons. Playing at: ability with his form.",
      play: "Playing at: his ability with his form, what his matches are played at now and what AI selectors pick on.",
      form: "Form: the rating points his recent matches add to or take from each skill. It rises and falls over months and fades when he does not play. A young player keeps more of a good run in his ability; an older one more of a poor one.",
      prime: `Prime: ${p.age != null && p.age < 27 ? "the level he is expected to reach at his peak, from his ability, his age and the cricket he has played. It is a forecast, revised every season by what he does." : "how good he was, or is, at his peak: his average ability over his peak years."}` }[mode];
    return `<div class="cols2" style="grid-template-columns:repeat(auto-fit,minmax(300px,1fr))">${tbl(attrs.filter(a => BAT.includes(a)), "Batting")}${tbl(attrs.filter(a => BOWL.includes(a)), "Bowling")}</div>
      <p class="note">${note}</p>`;
  };
  // recent form from the stats engine: his last ten matches in a format, oldest first
  const formHtml = (ms, bowl) => {
    if (!ms.length) return `<div class="empty">No matches in this format yet.</div>`;
    let runs = 0, outs = 0, balls = 0, wk = 0, conc = 0, bb = 0;
    const val = m => {
      if (bowl) return m.bowl.length ? m.bowl.reduce((t, x) => t + parseInt(x), 0) : null;
      return m.bat.length ? m.bat.reduce((t, x) => t + parseInt(x), 0) : null;
    };
    ms.forEach(m => {
      m.bat.forEach(x => { runs += parseInt(x); outs += !x.includes("*"); balls += parseInt(x.split("(")[1]) || 0; });
      m.bowl.forEach(x => { const [o, b2] = x.split("(")[1].split("."); wk += parseInt(x); conc += parseInt(x.split("/")[1]); bb += 6 * parseInt(o) + parseInt(b2); });
    });
    const hi = Math.max(bowl ? 4 : 60, ...ms.map(m => val(m) || 0));
    const lab = m => (bowl ? m.bowl : m.bat).map(x => x.split(" ")[0]).join(" & ") || (bowl ? "–" : "dnb");
    const bars = ms.map(m => { const v = val(m) || 0, good = bowl ? v >= 3 : v >= 50;
      return `<div title="${esc(`${m.date} · v ${m.opp} · ${m.comp}`)}"><b>${esc(lab(m))}</b><i class="${m.src === "game" ? "game" : good ? "hi" : ""}" style="height:${Math.max(3, Math.round(100 * v / hi))}px"></i></div>`; }).join("");
    const sum = bowl ? [["Wickets", wk], ["Average", wk ? (conc / wk).toFixed(1) : "–"], ["Economy", bb ? (6 * conc / bb).toFixed(2) : "–"]]
      : [["Runs", runs], ["Average", outs ? (runs / outs).toFixed(1) : "–"], ["Strike rate", balls ? (100 * runs / balls).toFixed(1) : "–"]];
    return `<div class="formBars">${bars}</div><div class="formOpp">${ms.map(m => `<span>${esc(teamCode(m.opp))}</span>`).join("")}</div>
      <div class="kpis" style="margin-top:12px">${sum.map(([k, v]) => `<div class="kpi"><div class="k">${k}</div><div class="v" style="font-size:20px">${v}</div></div>`).join("")}</div>
      <p class="note">Last ${ms.length} matches, real and in game (yellow: in game).</p>`;
  };
  const tabs = {
    overview: async () => {
      $("#pBody").innerHTML = `<div class="grid"><section class="panel pad s7"><div class="ph">Career record <a class="more" data-act="careerTab">By year, tournament, host, opponent →</a></div><div id="pSum"><div class="loading"><span class="spinner"></span></div></div>
          <p class="note">Real and in-game records together, by level. Impact/dis: runs added per dismissal over an average player in the same spot (CVAP). MF: runs per dismissal against the match's top-6 average (1.00 = par).</p></section>
        <section class="panel pad s5"><div class="ph">Form <span class="grow"></span>${seg("pfF", FMTS.map(f => [f, FMT[f]]), S.formFmt || "t20")}</div><div id="pForm"><div class="loading"><span class="spinner"></span></div></div></section>
        <section class="panel pad s12"><div class="ph">Skills <span class="grow"></span>${seg("skbF", FMTS.map(f => [f, FMT[f]]), S.skbFmt || "t20")}</div><div id="skbBody"></div></section>
        <section class="panel pad s12"><div class="ph">Scouts' view <span class="grow"></span>${seg("rvSeg", LENSES, lens())}<a class="more" data-act="scoutTab">Full scout report →</a></div><div id="scoutSum">${scoutSummary()}</div></section></div>`;
      const bars = f => { $("#skbBody").innerHTML = skillBars(d, f, attrs, p.age); };
      bindSeg("skbF", v => { S.skbFmt = v; saveUI(); bars(v); });
      bars(S.skbFmt || "t20");
      bindSeg("rvSeg", v => setLens(v));
      ACTS.careerTab = () => show("career");
      ACTS.scoutTab = () => show("scouting");
      const form = async f => {
        const r = await api(`/api/pmatches/${encodeURIComponent(params.id)}?src=all&fmt=${SKILL_FAMILY[f]}&n=10`);
        if ($("#pForm")) $("#pForm").innerHTML = formHtml(r.matches.slice().reverse(), bowlFirst);
      };
      bindSeg("pfF", v => { S.formFmt = v; saveUI(); form(v); });
      form(S.formFmt || "t20");
      await statsExplorer($("#pSum"), params.id, true);
    },
    scouting: () => {
      $("#pBody").innerHTML = `<div class="grid"><section class="panel pad s12"><div class="ph">Scouting ratings <span class="grow"></span>${numsBox()}</div>
          <div class="attrRow head"><span>Skill</span>${FMTS.map(f => `<span>${FMT[f]}</span>`).join("")}</div>
          ${attrs.map(a => `${a === attrs.find(x => BOWL.includes(x)) ? `<div class="attrRow head" style="padding-top:14px"><span>Bowling</span></div>` : a === attrs[0] ? `<div class="attrRow head" style="padding-top:6px"><span>Batting</span></div>` : ""}<div class="attrRow"><span>${ATTR[a]}</span>${FMTS.map(f => { const v = d.ratings[f][a]; if (!v) return `<span class="dash">–</span>`;
            return `<span class="attrCell"><span class="attrMain">${R(v[1], v[2])}<span class="meter"><i style="width:${v[1]}%;--mc:var(--r${tier(v[1])})"></i></span></span>${ppOf(v)}
              <span class="rnums"><span title="z: standard deviations from the format's pool average">z ${sgn(v[3])}</span><span title="Form: rating points his current form adds">form ${sgn(v[6])}</span><span title="Confidence: how sure the scouts are">conf ${v[2] != null ? Math.round(v[2] * 100) + "%" : "–"}</span></span></span>`; }).join("")}</div>`).join("")}
          <details class="explain"><summary>How the ratings work</summary>
            <p>Rating = his percentile in the pool (50 = average, 84 ≈ +1 SD, 98 ≈ +2 SD); the small number is z, standard deviations from the average player of that format's
            international / top-franchise pool. Fainter chips = the scouts are less sure.</p>
            <p>Attack = relative strike rate; Defense = relative balls per dismissal. Batting ability: ODI / T20 = Impact (CVAP) per dismissal; Test = match factor (relative average), adjusted
            for how hard his top-6 slot is. vs pace / spin: the same on those balls. Fitness = how little his game drops as his workload builds up (long spells, long innings,
            heavy match workloads) and how rarely he misses matches.</p>
            <p>Two numbers per skill and competition. The rating is his <b>current</b>: his matches in that competition, each softening as he plays more
            and as time passes, so a regular's last twenty matches carry about half of it and his career mark the rest; an idle spell drifts it back to his
            career mark, being left out of a side drops it to at least the level of whoever is picked ahead of him, and age moves it along the age curve.
            His other competitions count too. <b>prime</b> is one number read by his age: before 27, the level he is expected to reach at his prime
            (27-29), learned from players with records like his, the level he has played at and the chances he has had; he may end up above or below
            it. From 30 it is how good he was at his prime, and his decline and late-career form are read against it.</p>
            <p>form = the rating points his current form adds to (or takes from) the rating shown. conf = how sure the scouts are of the rating.</p>
            <p>Ratings are his level now, current form included, and move after every match he plays: each match his skills are drawn from this estimate (wider when the scouts
            are less sure), and the result is added to his record.</p></details></section>
        <section class="panel pad s12"><div class="ph">Rating history</div>
          <div class="toolbar"><select id="hView"><option value="allround">All-round</option><option value="batting">Batting</option>${hasBowl ? `<option value="bowling">Bowling</option>` : ""}
            <optgroup label="One skill">${attrs.map(a => `<option value="${a}">${ATTR[a]}</option>`).join("")}</optgroup></select>
            ${seg("hFmt", FMTS.map(f => [f, FMT[f]]), S.hFmt)}
            <input id="hCmp" list="hCmpList" placeholder="Compare with…" autocomplete="off" style="min-width:200px"><datalist id="hCmpList"></datalist>
            <a id="hCmpClear" class="linkBtn hidden">Clear comparison</a><span class="grow"></span><span class="sub2">Hover a line to pick it out · dots: fainter = less evidence that season</span></div>
          <div id="hChart" class="chart"></div></section>
        <section class="panel pad s12 hiddenPanel"><div class="ph">Hidden state <span class="sub2">· what the game works with</span><span class="grow"></span>${seg("hidF", FMTS.map(f => [f, FMT[f]]), S.hidFmt || "t20")}</div>
          <div id="hidBody"></div></section></div>`;
      $("#hView").value = [...$("#hView").options].some(o => o.value === S.hView) ? S.hView : "allround";
      let other = null, found = {};
      const chart = () => ratingChart($("#hChart"), d, $("#hView").value, S.hFmt, other);
      $("#hView").onchange = () => { S.hView = $("#hView").value; saveUI(); chart(); };
      bindSeg("hFmt", v => { S.hFmt = v; saveUI(); chart(); });
      let ct;
      $("#hCmp").oninput = () => {
        const q = $("#hCmp").value.trim();
        if (found[q]) { api(`/api/player/${encodeURIComponent(found[q])}`).then(o => { other = o; $("#hCmpClear").classList.remove("hidden"); chart(); }); return; }
        clearTimeout(ct);
        if (q.length < 2) return;
        ct = setTimeout(async () => {
          const r = await api(`/api/players?${new URLSearchParams({ q, limit: 12, retired: 1, fmt: S.hFmt })}`);
          found = Object.fromEntries(r.players.filter(x => x.id !== params.id).map(x => [`${x.name} (${x.nat}, ${x.age ?? "?"})`, x.id]));
          $("#hCmpList").innerHTML = Object.keys(found).map(k => `<option value="${esc(k)}">`).join("");
        }, 200);
      };
      $("#hCmpClear").onclick = () => { other = null; $("#hCmp").value = ""; $("#hCmpClear").classList.add("hidden"); chart(); };
      chart();
      const hid = () => hiddenState($("#hidBody"), d.hidden, S.hidFmt || "t20");
      bindSeg("hidF", v => { S.hidFmt = v; saveUI(); hid(); });
      hid();
      bindNums();
    },
    batting: () => {
      const GROUPS = [["open", "Opener 1-2"], ["three", "No. 3"], ["middle", "Middle 4-5"], ["lower", "Lower 6-7"], ["tail", "Tail 8-11"]];
      const GCOL = ["#45e3ff", "#4ff0a2", "#d9ef5a", "#ffb547", "#ff6b6b"];
      const pexp = FMTS.map(f => {
        const e = (d.position_exp || {})[f] || {}, tot = Object.values(e).reduce((a, b) => a + b, 0);
        return tot ? `<div style="display:grid;grid-template-columns:44px 1fr 60px;gap:10px;align-items:center;margin-bottom:8px"><span class="sub2">${FMT[f]}</span>
          <div class="posBar">${GROUPS.map(([g, n], i) => e[g] ? `<i style="width:${100 * e[g] / tot}%;background:${GCOL[i]}" title="${n}: ${Math.round(100 * e[g] / tot)}%">${100 * e[g] / tot >= 12 ? Math.round(100 * e[g] / tot) + "%" : ""}</i>` : "").join("")}</div>
          <span class="sub2 num">${Math.round(tot)} inns</span></div>` : "";
      }).join("");
      const sg = n => n > 0 ? "+" + n : n < 0 ? "−" + -n : "0";
      const bpRows = FMTS.filter(f => (d.bat_pos || {})[f]).map(f => {
        const b = d.bat_pos[f];
        return `<tr><td class="sub2">${FMT[f]}</td>${[0, 1, 2, 3, 4, 5, 6, 7].map(s => {
          const v = Math.round(b.slots[s]), us = b.hist && b.hist[SLOT_G[s]] >= 0.25;
          return `<td class="cell"><span class="hc ${us ? "us" : ""}" style="--rc:var(--r${tier(v)});--a:${12 + v / 5}%" title="No. ${s + 1}${s === 7 ? "+" : ""}: record here ${sg(b.fam[s])}, style ${sg(b.style[s])}">${v}</span>
            <span class="bpParts">${sg(b.fam[s])} · ${sg(b.style[s])}</span></td>`;
        }).join("")}</tr>`;
      }).join("");
      $("#pBody").innerHTML = `<div class="grid">${bpRows ? `<section class="panel pad s12"><div class="ph">Rating by batting position</div>
          <div style="overflow-x:auto"><table class="t heat bpT"><thead><tr><th></th>${[1, 2, 3, 4, 5, 6, 7].map(n => `<th class="c">No. ${n}</th>`).join("")}<th class="c">8+</th></tr></thead><tbody>${bpRows}</tbody></table></div>
          <p class="note">How the selectors rate him at each place in the order (the AI's batting orders and the lineup screen): his batting, plus his <b>record there</b>
            (first small number: the selectors keep players where they have batted; it fades as he bats somewhere new, in matches or by training the position;
            in the match itself an unfamiliar place costs little) plus <b>style</b> (second: what his Attack, Defense and New ball skill make of the gears and the
            ball at that place in matches). Underlined: where he usually bats.</p></section>` : ""}
        <section class="panel pad s7"><div class="ph">Batting by entry point</div>
          <div class="toolbar">${seg("sitF", [["t20", "T20"], ["odi", "ODI"], ["test", "Test"]], S.sitFmt)}<span class="sub2">Role: <b id="sitRole"></b></span></div>
          <div id="sitGrid" style="overflow-x:auto"></div>
          <p class="note">His batting rating by the wickets down and the over when he comes in (Tests: overs into the innings), against the field there.
            Where he has rarely batted the rating is lower: the learned cost of an unfamiliar situation.</p></section>
        <section class="panel pad s5"><div class="ph">Batting positions</div>${pexp ? pexp + `<div class="lgd" style="margin-top:12px">${GROUPS.map(([, n], i) => `<span><i class="sw" style="background:${GCOL[i]}"></i>${n}</span>`).join("")}</div>
          <p class="note">Share of his recent innings (fading 25% a season) in each slot. Batting where he has little experience costs strike rate and survival (learned from real players moved up or down the order).</p>`
          : `<div class="empty">No batting record yet.</div>`}</section></div>`;
      const BANDS = { t20: ["1-6", "7-11", "12-16", "17-20"], odi: ["1-10", "11-25", "26-40", "41-50"], test: ["1-20", "21-50", "51-80", "80+"] };
      const sit = f => {
        const g = (d.situations || {})[f];
        $("#sitRole").textContent = (d.roles || {})[f] || "–";
        $("#sitGrid").innerHTML = g ? `<table class="t heat"><thead><tr><th>Came in</th>${BANDS[f].map(b => `<th class="c">Overs ${b}</th>`).join("")}</tr></thead><tbody>
          ${[0, 1, 2, 3, 4, 5, 6].map(wk => `<tr><td class="sub2">${wk}${wk === 6 ? "+" : ""} down</td>${BANDS[f].map((_, b) => {
            const v = g[String(wk * 10 + b)];
            return `<td class="cell">${v != null ? `<span class="hc" style="--rc:var(--r${tier(v)});--a:${12 + v / 5}%">${v}</span>` : `<span class="dash">–</span>`}</td>`; }).join("")}</tr>`).join("")}</tbody></table>`
          : `<div class="empty">No entry-point ratings in this format.</div>`;
      };
      bindSeg("sitF", v => { S.sitFmt = v; saveUI(); sit(v); });
      sit(S.sitFmt);
    },
    career: () => {
      $("#pBody").innerHTML = `<section class="panel pad"><div class="ph">Statistics</div><div id="pStats"><div class="loading"><span class="spinner"></span></div></div></section>`;
      return statsExplorer($("#pStats"), params.id);
    },
    matches: () => {
      $("#pBody").innerHTML = `<section class="panel pad"><div class="ph">Impact · last 20 matches</div><div id="pImp"><div class="loading"><span class="spinner"></span></div></div></section>`;
      return impactPanel($("#pImp"), params.id);
    },
  };
  const show = t => { S.tab = t; saveUI(); $$("#pTabs button").forEach(b => b.classList.toggle("on", b.dataset.t === t)); return tabs[t](); };
  $$("#pTabs button").forEach(b => b.onclick = () => show(b.dataset.t));
  await show(tabs[S.tab] ? S.tab : "overview");
}
// One format's skills as bars on one 0-100 scale: ability filled (coloured by its tier), now (ability with form) a
// line, prime a diamond. Skills rows are [value, rating, conf, z, prime rating, prime z, form points].
function skillBars(d, f, attrs, age) {
  if (lens() === "off") return `<p class="note">Ratings are hidden (Stats only in the header). Choose another view there to see his skills.</p>`;
  const rs = d.ratings[f] || {}, have = attrs.filter(a => rs[a]);
  if (!have.length) return `<div class="empty">No ${FMT[f]} ratings.</div>`;
  const cl = v => Math.max(0, Math.min(100, v));
  const row = a => {
    const v = rs[a], ab = v[1], now = v[6] == null ? ab : cl(ab + v[6]), prime = v[4];
    const fm = Math.round(now - ab);
    return `<div class="skbName">${ATTR[a]}</div>
      <div class="skbTrack" title="${esc(`${ATTR[a]}: ability ${Math.round(ab)}, now ${Math.round(now)}${prime != null ? `, prime ${Math.round(prime)}` : ""}`)}">
        <i class="skbAb" style="width:${cl(ab)}%;--rc:var(--r${tier(ab)})"></i>
        ${prime != null ? `<i class="skbPrime" style="left:${cl(prime)}%"></i>` : ""}<i class="skbNow" style="left:${now}%"></i></div>
      <div class="skbNums"><span>Ab <b>${Math.round(ab)}</b></span><span>Now <b class="${fm >= 1 ? "up" : fm <= -1 ? "down" : ""}">${Math.round(now)}</b></span>
        <span title="${esc(PRIME_TIP(age))}">Prime <b>${prime != null ? Math.round(prime) : "–"}</b></span></div>`;
  };
  const group = (name, keys) => keys.length ? `<div class="skbHead">${name}</div><div class="skbAxis"><span style="left:0">0</span><span style="left:25%">25</span><span style="left:50%">50</span><span style="left:75%">75</span><span style="left:100%">100</span></div><div class="skbAxisPad"></div>${keys.map(row).join("")}` : "";
  return `<div class="lgd"><span><i class="skbKey ab"></i>Ability</span><span><i class="skbKey now"></i>Now (ability with form)</span><span><i class="skbKey prime"></i>Prime</span></div>
    <div class="skb">${group("Batting", have.filter(a => BAT.includes(a)))}${group("Bowling", have.filter(a => BOWL.includes(a)))}</div>
    <p class="note">One scale for every skill: his percentile in the ${FMT[f]} pool (50 is average). Now is what his matches are played at; prime ${age != null && age < 27 ? "is the level he is expected to reach at his peak" : "is how good he was, or is, at his peak"}.</p>`;
}

// ── hidden state (shown with the numbers behind ratings) ────────────────────────────────────────────────────
// The ability, form and prime behind each rating (engine/lifecycle/current.py), the career-mark estimate under them
// (season.py) and what the match engine makes of them (webapp/app.py: hidden_state). Values are log ratios: 0 = that
// format's reference level, +0.10 ≈ 10% better.
const HID_EXTRA = { accuracy: "Accuracy", bounce: "Bounce (raw)", surface: "Surface", swing: "Swing (raw)", variation: "Variation (raw)" };
function hiddenState(el, h, f) {
  if (!h || !Object.keys(h.attrs || {}).length) { el.innerHTML = `<div class="empty">No hidden state: this player has no skill estimate.</div>`; return; }
  const x = (v, k = 3) => v == null ? `<span class="dash">–</span>` : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(k);
  const pm = (m, s) => m == null ? `<span class="dash">–</span>` : `${x(m)}<span class="sub2"> ±${s == null ? "–" : s.toFixed(3)}</span>`;
  const lv = o => o ? `${x(o.value)} <span class="sub2">(${Math.round(o.rating)})</span>` : `<span class="dash">–</span>`;
  const obs = o => o ? `${x(o[0])} <span class="sub2">±${Math.sqrt(Math.max(o[1], 0)).toFixed(3)} · ${Math.round(o[2])}</span>` : `<span class="dash">–</span>`;
  const name = a => ATTR[a] ? (a === "tempo" ? "Bat attack" : a === "attack" ? "Bowl attack" : ATTR[a]) : `<i>${HID_EXTRA[a] || a}</i> <span class="sub2">not rated</span>`;
  const order = [...BAT, ...BOWL];
  const keys = Object.keys(h.attrs).sort((a, b) => (order.indexOf(a) < 0 ? 99 : order.indexOf(a)) - (order.indexOf(b) < 0 ? 99 : order.indexOf(b)) || a.localeCompare(b));
  const lvr = (v, r) => v == null ? `<span class="dash">–</span>` : `${x(v)} <span class="sub2">(${r == null ? "–" : Math.round(r)})</span>`;
  const cu = ((h.current || {}).by_fmt || {})[f] || {};
  const ck = keys.filter(a => cu[a]);
  const curTable = ck.length ? `<div class="ph">Ability, form and prime <span class="sub2">· age ${h.current.age} · value (rating)</span></div>
    <div class="tableWrap flat"><table class="t"><thead><tr><th>Skill</th>
      <th class="num" title="His ability: his career mark in the format (all his evidence), moved by his results over seasons">Ability</th>
      <th class="num" title="His form: what his recent matches say against his ability">Form</th>
      <th class="num" title="The form pool: his faded matches W against the anchor K (form is about W / (W + K) of how far those matches are from his ability)">W · K</th>
      <th class="num" title="What a match is played at: ability + form">Playing at</th>
      <th class="num" title="Prime: before his peak the level he is expected to reach; after it how good he was">Prime</th>
      <th class="num" title="Prime mark: the mean of his season-end abilities in his prime window · seasons">Prime mark</th>
      <th class="num" title="The age this skill peaks at for him: his kind of player's peak and his own shift">Peak age</th>
      <th class="num" title="His top-level matches in the format (internationals and franchise leagues), fading by the year">Top-level</th>
      <th title="The highest level he has played the format at">Level</th></tr></thead><tbody>
      ${ck.map(a => { const c = cu[a]; return `<tr><td>${name(a)}</td><td class="num">${lvr(c.value, c.rating)}</td>
        <td class="num">${x(c.form)}</td><td class="num sub2">${c.W ?? "–"} · ${c.K ?? "–"}</td><td class="num">${lvr(c.played, c.played_r)}</td>
        <td class="num">${lvr(c.prime, c.prime_r)}</td>
        <td class="num">${c.mark_n ? `${lvr(c.mark, c.mark_r)} <span class="sub2">· ${c.mark_n}</span>` : `<span class="dash">–</span>`}</td>
        <td class="num">${c.peak ?? "–"}</td><td class="num">${c.opp ?? "–"}</td><td class="sub2">${c.tier}</td></tr>`; }).join("")}</tbody></table></div>` : "";
  const rows = keys.map(a => {
    const s = h.attrs[a], r = s.formats[f], form = s.comps[s.comps.length - 1];
    const moved = r.start != null && r.value != null && Math.abs(r.value - r.start) >= 0.0005;
    return `<tr><td>${name(a)}${r.own ? "" : ` <span class="sub2" title="He has no multiplier for this format: base + form only">base</span>`}</td>
      <td class="num">${R(r.rating)} <span class="sub2" title="Without form">${r.no_form == null ? "" : Math.round(r.no_form)}</span></td>
      <td class="num" title="z ${r.z}">${pm(r.value, r.sd)}</td>
      <td class="num" title="Season-start estimate (offset included) and how far this season's matches have moved it">${x(r.start)}${moved ? ` <span class="${r.value > r.start ? "goodText" : "badText"}">${x(r.value - r.start)}</span>` : ""}</td>
      <td class="num">${x(form.mean)}</td>
      <td class="num" title="${r.late ? `Late format: ${r.n ?? 0} units played, learning speed ${r.speed ?? 1}` : "Not a late format"}">${r.late ? x(r.offset) : `<span class="dash">–</span>`}</td>
      <td class="num" title="Pool centre ${r.centre ?? "–"}${r.engine_range ? ` · ±1 SD of the draw: ${r.engine_range.join(" – ")}` : ""}">${r.engine == null ? `<span class="dash">–</span>` : `×${r.engine.toFixed(3)}`}${r.engine_range ? `<span class="sub2"> ${r.engine_range[0].toFixed(2)}–${r.engine_range[1].toFixed(2)}</span>` : ""}</td>
      <td class="num">${obs(r.evidence)}</td>
      <td class="num">${r.draws ? `${x(r.draws[0])} <span class="sub2">· ${r.draws[1]}</span>` : `<span class="dash">–</span>`}</td>
      <td class="num">${r.last ? `${x(r.last[0])} <span class="sub2">· ${Math.round(r.last[1])}</span>` : `<span class="dash">–</span>`}</td>
      <td class="num sub2">${r.top == null ? "–" : r.top.toFixed(2)}</td></tr>`;
  }).join("");
  const comp = keys.map(a => {
    const s = h.attrs[a], by = Object.fromEntries(s.comps.map(c => [c.name, c]));
    const cell = c => c ? `<td class="num" title="Season start ${x(c.start)} ±${c.start_sd ?? "–"}">${pm(c.mean, c.sd)}</td>` : `<td class="num"><span class="dash">–</span></td>`;
    return `<tr><td>${name(a)}</td>${cell(by.base)}${FMTS.map(g => cell(by[g])).join("")}${cell(by.form)}
      <td class="num sub2">${s.kappa ?? "–"}</td><td class="num sub2">${s.form_a ?? "–"}</td></tr>`;
  }).join("");
  el.innerHTML = `${curTable}<div class="ph" style="margin-top:16px">Career mark estimate <span class="sub2">· all his evidence (season.py): the current's anchor</span></div>
    <div class="tableWrap flat"><table class="t"><thead><tr><th>Skill</th><th class="num" title="Rating shown, and without form">Rating</th>
      <th class="num" title="Value now: base + multiplier + form + inexperience; ± the SD a match draws with">Value ±draw SD</th><th class="num">Season start</th>
      <th class="num">Form</th><th class="num">Inexp.</th>
      <th class="num" title="Factor the match engine uses at the mean (1 = pool average); phase skills: beyond attack + control">Engine ×</th>
      <th class="num" title="This season's observation from his simulated balls: y ±SD · sample (balls)">Evidence now</th>
      <th class="num" title="Mean of this season's match draws · matches">Draws</th><th class="num" title="Last season's observation · sample">Last season</th>
      <th class="num" title="Share of last season that was top-level cricket in this format (shields the age lean)">Top</th></tr></thead><tbody>${rows}</tbody></table></div>
    <div class="ph" style="margin-top:16px">Estimate components <span class="sub2">· mean ±SD now (hover: season start)</span></div>
    <div class="tableWrap flat"><table class="t"><thead><tr><th>Skill</th><th class="num">Base</th>${FMTS.map(g => `<th class="num">× ${FMT[g]}</th>`).join("")}<th class="num">Form</th>
      <th class="num" title="Observation-noise scale">κ</th><th class="num" title="Form persistence a season">Form a</th></tr></thead><tbody>${comp}</tbody></table></div>
    <details class="explain"><summary>What these numbers are</summary>
      <p>There is no hidden true skill. For the rated skills (batting, bowling attack and control) his <i>current</i> is his matches in the competition, softening
      as he plays more and as time passes, missed matches at the level of whoever keeps him out, and his <i>career mark</i> as the anchor he drifts back to. His
      <i>prime</i> is one number read by age: before 27 the level he is expected to reach at 27-29; from 30 his prime mark, the mean of his season-end ratings at 27-29.
      Each match the engine draws the skill around his rating at the start of the season moved toward his prime at his age (w, fitted per age band), plus
      his deviation for the season. A career mark counts as much as the evidence behind it; the rest is the level of the cricket he has played.</p>
      <p>The career mark is one estimate per attribute (mean and covariance of base, format multipliers and form, on the log-ratio scale), recomputed after each
      match from the season-start estimate plus this season's evidence (<i>Evidence now</i>: y ± its SD · balls). The unrated skills (fitness, phases, the
      italic ones) are drawn from it directly (value ± draw SD). Form fades by <i>Form a</i> each season. <i>Inexp.</i> is the offset in a format taken up late; it
      fades as he plays it. <i>Engine ×</i> = exp(engine mean − pool centre), with part-time bowlers
      capped and phase skills counted only beyond attack + control. At match time the draw is also adjusted for batting position, effort and familiarity with the
      conditions, which are not shown here. Rows in italics are skills the engine uses but the ratings don't show.</p></details>`;
}

// ── rating history chart ────────────────────────────────────────────────────────────────────────────────────
// Views: all-round (batting ability + bowling), batting (every batting skill), bowling (every bowling skill) or one skill.
// Main lines strong, secondary medium, the rest faint; hovering a line or its legend entry highlights it.
// Comparing with another player shows only the main lines of the view for both (his dashed).
const BAT_REST = ["power", "rotation", "vs_pace", "vs_spin", "new_ball"], BOWL_REST = ["phase_pp", "phase_mid", "phase_death", "fitness"];
const SERIES_NAME = { ...ATTR, ability: "Batting ability", attack: "Bowling attack", bowling: "Bowling (overall)" };
const SERIES_COL = { ability: "#22b8e0", tempo: "#f59e0b", defense: "#22c55e", power: "#ef4444", rotation: "#a78bfa", vs_pace: "#3b82f6",
  vs_spin: "#ec4899", new_ball: "#84cc16", bowling: "#84cc16", attack: "#ef4444", control: "#3b82f6", phase_pp: "#22b8e0",
  phase_mid: "#f59e0b", phase_death: "#a78bfa", fitness: "#22c55e" };
function viewSeries(view, hasBowl) {
  if (view === "allround") return [["ability", 3], ...(hasBowl ? [["bowling", 3]] : [])];
  if (view === "batting") return [["ability", 3], ["tempo", 2], ["defense", 2], ...BAT_REST.map(a => [a, 1])];
  if (view === "bowling") return hasBowl ? [["bowling", 3], ["attack", 2], ["control", 2], ...BOWL_REST.map(a => [a, 1])] : [];
  return [[view, 3]];
}
function historyOf(hist, key, f) {
  if (key !== "bowling") return ((hist[key] || {})[f] || []).map(q => [q[0], q[1], q[2] || 0]);
  const a = new Map(((hist.attack || {})[f] || []).map(q => [q[0], q])), c = new Map(((hist.control || {})[f] || []).map(q => [q[0], q]));
  return [...a.keys()].filter(y => c.has(y)).sort((x, y) => x - y).map(y => [y, (a.get(y)[1] + c.get(y)[1]) / 2, Math.min(a.get(y)[2] || 0, c.get(y)[2] || 0)]);
}
function ratingChart(el, d, view, f, other) {
  const hasBowl = d.real_attrs.includes("attack");
  let series = viewSeries(view, hasBowl).filter(([k]) => k === "bowling" || d.real_attrs.includes(k));
  if (other) series = series.filter(([, w]) => w >= 2).slice(0, 3).map(([k]) => [k, 3]);
  const lines = series.map(([k, w]) => ({ key: k, w, pts: historyOf(d.history, k, f), who: d.info.name, dash: false }));
  if (other) {
    const oBowl = other.real_attrs.includes("attack");
    for (const [k] of series) if (k !== "bowling" || oBowl) lines.push({ key: k, w: 3, pts: historyOf(other.history, k, f), who: other.info.name, dash: true });
  }
  const all = lines.flatMap(l => l.pts);
  if (!all.length) { el.innerHTML = `<div class="empty">No history for this view and format.</div>`; return; }
  const W_ = 960, H = 250, padL = 34, padB = 24, padR = 12;
  const x0 = Math.min(...all.map(q => q[0])), x1 = Math.max(x0 + 1, ...all.map(q => q[0]));
  const X = y => padL + (y - x0) / (x1 - x0) * (W_ - padL - padR), Y = r => 10 + (100 - r) / 100 * (H - padB - 10);
  const g0 = d.game_start, step = Math.max(1, Math.ceil((x1 - x0) / 12)), yrs = [];
  for (let y = x0; y <= x1; y += step) yrs.push(y);
  const STY = { 3: [2.4, 1], 2: [1.8, .7], 1: [1.3, .3] };
  const paths = lines.map((l, i) => {
    if (!l.pts.length) return "";
    const pts = l.pts.map(q => `${X(q[0])},${Y(q[1])}`).join(" "), [sw, op] = STY[l.w], col = SERIES_COL[l.key] || "var(--cyan)";
    const dots = l.w === 3 ? l.pts.map(q => `<circle cx="${X(q[0])}" cy="${Y(q[1])}" r="4" fill="${col}" stroke="var(--panelSolid)" stroke-width="2" opacity="${0.3 + 0.7 * q[2]}"><title>${q[0]}: ${Math.round(q[1])}</title></circle>`).join("") : "";
    return `<g class="ser" data-i="${i}" data-op="${op}" data-sw="${sw}" style="opacity:${op}">
      <polyline class="vis" fill="none" stroke="${col}" stroke-width="${sw}" stroke-linejoin="round" ${l.dash ? 'stroke-dasharray="6 4"' : ""} points="${pts}"/>
      <polyline fill="none" stroke="transparent" stroke-width="14" points="${pts}"><title>${esc(l.who + ": " + (SERIES_NAME[l.key] || l.key))}</title></polyline>${dots}</g>`;
  }).join("");
  const legend = lines.map((l, i) => l.pts.length ? `<span class="lg" data-i="${i}"><svg viewBox="0 0 22 8"><line x1="0" x2="22" y1="4" y2="4" stroke="${SERIES_COL[l.key]}" stroke-width="${STY[l.w][0]}" ${l.dash ? 'stroke-dasharray="5 3"' : ""}/></svg>${other ? esc(l.who.split(" ").at(-1)) + " · " : ""}${esc(SERIES_NAME[l.key] || l.key)}</span>` : "").join("");
  el.innerHTML = `<svg viewBox="0 0 ${W_} ${H}" style="max-width:100%">
    ${[0, 25, 50, 75, 100].map(r => `<line x1="${padL}" x2="${W_ - padR}" y1="${Y(r)}" y2="${Y(r)}" stroke="var(--line)" ${r === 50 ? 'stroke-dasharray="3 4" stroke="var(--line2)"' : ""}/><text x="4" y="${Y(r) + 4}" font-size="10" fill="var(--muted)">${r}</text>`).join("")}
    ${yrs.map(y => `<text x="${X(y)}" y="${H - 6}" font-size="10" fill="var(--muted)" text-anchor="middle">${y}</text>`).join("")}
    ${g0 && g0 >= x0 && g0 <= x1 ? `<rect x="${X(g0 - 0.5)}" y="10" width="${W_ - padR - X(g0 - 0.5)}" height="${H - padB - 10}" fill="var(--mine)"/>
      <line x1="${X(g0 - 0.5)}" x2="${X(g0 - 0.5)}" y1="10" y2="${H - padB}" stroke="var(--mineLine)" stroke-dasharray="3 3"/>
      <text x="${X(g0 - 0.5) + 6}" y="22" font-size="10" fill="var(--accentText)">GAME</text>` : ""}
    ${paths}</svg><div class="legend">${legend}</div>`;
  const groups = $$(".ser", el), items = $$(".lg", el);
  const focus = i => {
    groups.forEach(g => {
      const on = i == null || g.dataset.i === String(i);
      g.style.opacity = i == null ? g.dataset.op : on ? 1 : 0.08;
      $(".vis", g).setAttribute("stroke-width", i != null && on ? Math.max(3, +g.dataset.sw) : g.dataset.sw);
    });
    items.forEach(it => it.classList.toggle("on", i != null && it.dataset.i === String(i)));
  };
  groups.forEach(g => { g.onmouseenter = () => focus(g.dataset.i); g.onmouseleave = () => focus(null); });
  items.forEach(it => { it.onmouseenter = () => focus(it.dataset.i); it.onmouseleave = () => focus(null); });
}

// ── one stats vocabulary for every view (player page, scouting, leaderboards) ───────────────────────────────
// Every number comes from the server's stats engine (webapp/stats.py); these are only the column definitions.
const LEVEL_OPTS = [["", "All formats"], ["multi", "All multi-day"], ["test", "Test"], ["fc", "First-class"], ["oneday", "All one-day"], ["odi", "ODI"],
  ["lista", "List A"], ["t20s", "All T20"], ["t20i", "T20I"], ["t20", "T20 (domestic & leagues)"]];
const FAMILY_LEVELS = { multi: ["test", "fc"], oneday: ["odi", "lista"], t20s: ["t20i", "t20"] };
const SKILL_FAMILY = { test: "multi", odi: "oneday", t20: "t20s" };
const EST_TIP = "Real season tables (no match detail) count with Impact and Match Factor estimated from their averages, strike rates and the season's scoring";
const STAT_TIP = {
  cvap: "Impact (CVAP): runs added above what an average player would add in the same situations (real T20 / ODI ball-by-ball data, and every limited-overs match in the game)",
  imp: "Batting impact, in runs: in limited overs runs added above an average player in the same situations (CVAP); in multi-day cricket runs above the match's top-6 average for the dismissals used",
  imp_m: "Batting impact per match",
  cvap_pd: "Impact per dismissal: batting value added per time out (limited overs)",
  potm: "Player of the match awards in the game: the highest Impact in limited overs; in multi-day cricket runs plus wickets at the match's par, winners first",
  mf: "Match Factor: runs per dismissal against the top-6 average of the same matches, his own innings left out (1.00 = an average top-6 batter)",
  bcvap: "Bowling impact (CVAP): runs saved and wicket value above an average bowler in the same situations (limited overs)",
  bimp: "Bowling impact, in runs: in limited overs runs saved and wicket value above an average bowler in the same situations (CVAP); in multi-day cricket wickets x the match's top-6 average less runs conceded",
  bimp_m: "Bowling impact per match",
  bcvap_ov: "Bowling impact per over (limited overs)",
  bmf: "Bowling Match Factor: wickets x the match's top-6 batting average, per run conceded (above 1 = better than par)",
};
const STAT_COLS = {
  bat: [["m", "M"], ["potm", "PoM", "potm"], ["inns", "Inns"], ["no", "NO"], ["runs", "Runs"], ["hs", "HS"], ["avg", "Avg"], ["sr", "SR"], ["hundreds", "100"], ["fifties", "50"],
    ["fours", "4s"], ["sixes", "6s"], ["imp", "Impact"], ["imp_m", "Impact/m"], ["cvap_pd", "Impact/dis", "cvap"], ["mf", "MF", "mf"]],
  bowl: [["m", "M"], ["bb", "Overs"], ["br", "Runs"], ["bwk", "Wkts"], ["best", "Best"], ["bavg", "Avg"], ["econ", "Econ"], ["bsr", "SR"], ["five", "5w"],
    ["bimp", "Impact"], ["bimp_m", "Impact/m"], ["bcvap_ov", "Impact/ov", "cvap"], ["bmf", "Bowl MF", "mf"]],
};
const DERIVED = new Set(["cvap", "cvap_pd", "mf", "bcvap", "bcvap_ov", "bmf", "imp", "imp_m", "bimp", "bimp_m"]);
// ≈: the number counts real season tables, estimated from their totals (webapp/estimates.py)
const estMark = (s, k) => s.est_m && DERIVED.has(k) ? `<span class="sub2" title="${esc(`${s.est_m === s.m ? "Estimated" : `${s.est_m} of ${s.m} matches estimated`} from season totals. ${EST_TIP}`)}">≈</span>` : "";
function statCell(s, k) {
  const v = s[k];
  if (k === "bb") return s.bb ? ov(s.bb) : `<span class="dash">–</span>`;
  if (v == null || v === "" || (k === "potm" && !v)) return `<span class="dash">–</span>`;
  if (k === "mf" || k === "bmf") return `${estMark(s, k)}<span class="dv ${v >= 1.05 ? "pos" : v <= 0.95 ? "neg" : ""}">${v.toFixed(2)}</span>`;
  if (DERIVED.has(k)) return `${estMark(s, k)}<span class="dv ${v > 0 ? "pos" : v < 0 ? "neg" : ""}">${v > 0 ? "+" : ""}${v}</span>`;
  return v;
}
const statCols = (kind, show) => STAT_COLS[kind].filter(([, , need]) => !need || !show || show[need]);
const statHead = (cols, extra = "") => `<thead><tr>${extra}${cols.map(([k, l]) => `<th class="num ${DERIVED.has(k) ? "derived" : ""}" ${STAT_TIP[k] ? `title="${esc(STAT_TIP[k])}"` : ""}>${l}</th>`).join("")}</tr></thead>`;
const showFor = lvl => { const ls = !lvl ? null : FAMILY_LEVELS[lvl] || [lvl]; return { cvap: !ls || ls.some(l => ["odi", "lista", "t20i", "t20"].includes(l)), mf: !ls || ls.some(l => ["test", "fc"].includes(l)), potm: true }; };
function levelSelect(id, cur, present) {
  const ok = k => !present || !k || (FAMILY_LEVELS[k] ? FAMILY_LEVELS[k].some(l => present.includes(l)) : present.includes(k));
  return `<select id="${id}">${LEVEL_OPTS.filter(([k]) => ok(k)).map(([k, l]) => `<option value="${k}" ${k === cur ? "selected" : ""}>${FAMILY_LEVELS[k] ? "▸ " : k ? " " : ""}${l}</option>`).join("")}</select>`;
}

// The stats explorer: one player's record, any source / level / tournament / opponent / season, grouped any way.
// The player page's summary and its Career tab both use it, so they always agree.
const PS_DEF = { src: "all", fmt: "", comp: "", opp: "", season: "", host: "", group: "fmt", kind: "bat" };
const PS_GROUPS = [["fmt", "Format"], ["season", "Year"], ["comp", "Tournament"], ["host", "Host country"], ["opp", "Opponent"], ["team", "Team"], ["result", "Result"], ["match", "Match"]];
async function statsExplorer(el, pid, compact = false) {
  const S = compact ? { ...PS_DEF } : vstate("pstats", PS_DEF);
  const draw = async () => {
    const q = new URLSearchParams({ src: S.src, fmt: S.fmt, comp: S.comp, opp: S.opp, season: S.season, host: S.host || "", group: S.group });
    const d = await api(`/api/pstats/${encodeURIComponent(pid)}?${q}`);
    const o = d.options;
    if (S.comp && !o.comps.includes(S.comp)) S.comp = "";
    if (S.opp && !o.opps.includes(S.opp)) S.opp = "";
    if (S.host && S.host !== "~" && !(o.hosts || []).includes(S.host)) S.host = "";
    const kinds = ["bat", "bowl"].filter(k => k === "bat" || d.total.bb);
    const head = compact ? "" : `<div class="toolbar">
        ${seg("psSrc", [["all", "All"], ["real", "Real"], ["game", "In game"]], S.src)}
        ${levelSelect("psFmt", S.fmt, o.levels)}
        <select id="psComp"><option value="">All tournaments</option>${o.comps.map(c => `<option ${c === S.comp ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>
        <select id="psOpp"><option value="">Any opponent</option>${o.opps.map(c => `<option value="${esc(c)}" ${c === S.opp ? "selected" : ""}>v ${esc(c)}</option>`).join("")}</select>
        <select id="psSeason"><option value="">All seasons</option>${o.seasons.map(y => `<option ${String(y) === String(S.season) ? "selected" : ""}>${y}</option>`).join("")}</select>
        <select id="psHost"><option value="">Anywhere</option>${(o.hosts || []).map(c => `<option value="${esc(c)}" ${c === S.host ? "selected" : ""}>in ${esc(c)}</option>`).join("")}${S.host === "~" ? `<option value="~" selected>Country not known</option>` : ""}</select>
        <span class="grow"></span><a class="linkBtn" id="psReset">Reset</a></div>
      <div class="toolbar"><span class="sub2">Group by</span>${seg("psGroup", PS_GROUPS, S.group)}
        <span class="grow"></span>${seg("psKind", kinds.map(k => [k, k === "bat" ? "Batting" : "Bowling"]), kinds.includes(S.kind) ? S.kind : "bat")}</div>`;
    const tables = (compact ? kinds : [kinds.includes(S.kind) ? S.kind : "bat"]).map(kind => {
      const KEY = { bat: ["m", "runs", "avg", "sr", "hundreds", "imp_m", "cvap_pd", "mf"], bowl: ["m", "bwk", "bavg", "econ", "bimp_m", "bcvap_ov", "bmf"] };   // compact: the headline columns
      const cols = statCols(kind, d.show).filter(([k]) => !compact || KEY[kind].includes(k)), rows = d.groups.filter(g => kind === "bat" ? g.inns || g.m : g.bb);
      const label = Object.fromEntries(PS_GROUPS)[compact ? "fmt" : S.group] || "Format";
      return `${compact ? `<div class="ph" style="margin:14px 0 8px">${kind === "bat" ? "Batting" : "Bowling"}</div>` : ""}<div class="tableWrap flat ${compact ? "" : "keepScroll"}" style="${compact ? "" : "max-height:62vh"}"><table class="t">
        ${statHead(cols, `<th>${label}</th>`)}<tbody>
        ${rows.map(g => `<tr class="${compact || ["team", "result"].includes(S.group) ? "" : "click"}" data-g="${esc(g.key)}"><td class="${g.label.endsWith("game") ? "pname" : ""}">${esc(g.label)}</td>${cols.map(([k]) => `<td class="num">${statCell(g, k)}</td>`).join("")}</tr>`).join("")
          || `<tr><td colspan="${cols.length + 1}" class="empty">No ${kind === "bat" ? "innings" : "bowling"} in this selection.</td></tr>`}
        ${rows.length > 1 ? `<tr class="totRow"><td>Total</td>${cols.map(([k]) => `<td class="num">${statCell(d.total, k)}</td>`).join("")}</tr>` : ""}</tbody></table></div>`;
    }).join("");
    el.innerHTML = head + tables + (compact ? "" : `<p class="note">${["<b>Impact</b>: runs added above an average player in the same situations (CVAP: real T20 / ODI ball-by-ball data and every limited-overs match in the game); in multi-day cricket runs against the match's top-6 average",
      d.show.potm && "<b>PoM</b>: player of the match awards in the game",
      d.show.mf && "<b>MF</b>: Match Factor, runs per dismissal against the top-6 average of the same matches (1.00 = par)",
      (d.total.est_m || d.groups.some(g => g.est_m)) && `<b>≈</b>: ${EST_TIP}`].filter(Boolean).join(" · ")}.
      Click a row to drill in. Real records: Cricsheet ball-by-ball (Tests from 2016, first-class and List A where covered), the T20 / ODI CVAP data and season tables.</p>`);
    if (compact) return;
    const set = (k, v) => { S[k] = v; saveUI(); draw(); };
    bindSeg("psSrc", v => set("src", v));
    bindSeg("psGroup", v => set("group", v));
    bindSeg("psKind", v => set("kind", v));
    $("#psFmt").onchange = e => { S.comp = ""; S.opp = ""; set("fmt", e.target.value); };
    $("#psComp").onchange = e => { S.opp = ""; set("comp", e.target.value); };
    $("#psOpp").onchange = e => set("opp", e.target.value);
    $("#psSeason").onchange = e => set("season", e.target.value);
    $("#psHost").onchange = e => set("host", e.target.value);
    $("#psReset").onclick = () => { Object.assign(S, PS_DEF); saveUI(); draw(); };
    $$("tr[data-g]", el).forEach(tr => tr.onclick = () => {      // drill down
      const k = tr.dataset.g;
      if (S.group === "fmt") Object.assign(S, { fmt: ["test", "fc", "odi", "lista", "t20i", "t20"][Number(k.split("|")[1])], src: k[0] === "0" ? "real" : "game", group: "season" });
      else if (S.group === "season") Object.assign(S, { season: k, group: "comp" });
      else if (S.group === "comp") Object.assign(S, { comp: k, group: "opp" });
      else if (S.group === "opp") Object.assign(S, { opp: k, group: "match" });
      else if (S.group === "host") Object.assign(S, { host: k, group: "season" });
      else if (S.group === "team" || S.group === "result") return;
      else { const fid = k.split("|")[1]; if (fid && fid.includes("-")) return go("match", { id: fid }); return; }
      saveUI(); draw();
    });
  };
  await draw();
}

// Impact of his last 20 matches: batting and bowling, in runs (CVAP in T20 / ODI; the Match Factor yardstick in multi-day).
const PM_DEF = { src: "real", fmt: "t20s" };
async function impactPanel(el, pid) {
  const S = vstate("pmatches", PM_DEF);
  const draw = async () => {
    const d = await api(`/api/pmatches/${encodeURIComponent(pid)}?src=${S.src}&fmt=${S.fmt}&n=20`);
    const ms = d.matches.slice().reverse();      // oldest first, left to right
    const unit = S.fmt === "multi" || ["test", "fc"].includes(S.fmt) ? "runs vs top-6 par" : "runs (CVAP)";
    el.innerHTML = `<div class="toolbar">${seg("pmFmt", [["t20s", "T20"], ["t20i", "T20I"], ["t20", "T20 domestic"], ["oneday", "One-day"], ["odi", "ODI"], ["multi", "Multi-day"], ["test", "Test"]], S.fmt)}
        <span class="grow"></span>${seg("pmSrc", [["real", "Real"], ["game", "In game"], ["all", "Both"]], S.src)}</div>
      <div class="chart" id="impChart"></div>
      <div class="tableWrap flat" style="margin-top:14px"><table class="t"><thead><tr><th>Date</th><th>Match</th><th></th><th class="num">Batting</th><th class="num">Bowling</th>
        <th class="num" title="Batting impact">Bat imp.</th><th class="num" title="Bowling impact">Bowl imp.</th></tr></thead><tbody>
        ${d.matches.map(m => `<tr class="${m.fixture ? "click" : ""}" ${m.fixture ? `data-match="${m.fixture}"` : ""}><td class="sub2">${m.date}</td>
          <td><span class="pname">v ${esc(m.opp)}</span> <span class="sub2">${esc(m.comp)}${m.src === "game" ? " · game" : ""}</span>${m.potm ? ` <span class="chip good" title="Player of the match">PoM</span>` : ""}</td>
          <td><span class="fr ${m.result}">${m.result}</span></td><td class="num">${m.bat.join(" & ") || `<span class="dash">dnb</span>`}</td>
          <td class="num">${m.bowl.join(" & ") || `<span class="dash">–</span>`}</td>
          <td class="num">${impCell(m.bat_imp)}</td><td class="num">${impCell(m.bowl_imp)}</td></tr>`).join("") || `<tr><td colspan="7" class="empty">No matches in this format.</td></tr>`}
        </tbody></table></div>
      <p class="note">Impact in runs: <b>T20 / ODI</b> = CVAP, the runs he added (batting) or saved (bowling) above an average player in the same situations.
        <b>Multi-day</b> = runs above the match's top-6 batting average for the dismissals he used, and for bowlers wickets × that average minus runs conceded.
        Real domestic one-day (List A) matches have no CVAP data, so no impact; every limited-overs match in the game has it. Season tables without match detail are not listed here.</p>`;
    bindSeg("pmFmt", v => { S.fmt = v; saveUI(); draw(); });
    bindSeg("pmSrc", v => { S.src = v; saveUI(); draw(); });
    impactChart($("#impChart"), ms, unit);
  };
  await draw();
}
const impCell = v => v == null ? `<span class="dash">–</span>` : `<span class="dv ${v > 0 ? "pos" : v < 0 ? "neg" : ""}">${v > 0 ? "+" : ""}${v.toFixed(1)}</span>`;
function impactChart(el, ms, unit) {
  if (!ms.length || ms.every(m => m.bat_imp == null && m.bowl_imp == null)) { el.innerHTML = `<div class="empty">No impact data for these matches.</div>`; return; }
  const W_ = 960, H = 240, padL = 40, padR = 10, padT = 12, padB = 30;
  const vals = ms.flatMap(m => [m.bat_imp, m.bowl_imp]).filter(v => v != null);
  const hi = Math.max(5, ...vals), lo = Math.min(-5, ...vals);
  const Y = v => padT + (hi - v) / (hi - lo) * (H - padT - padB), y0 = Y(0);
  const slot = (W_ - padL - padR) / 20, bw = Math.min(16, (slot - 6) / 2);
  const x0 = i => padL + (20 - ms.length + i) * slot + slot / 2;
  const COL = { bat: "#2340ff", bowl: "#ff6a13" };
  const bar = (x, v, c, i, k) => {
    if (v == null) return "";
    const top = Math.min(Y(v), y0), h = Math.max(1.5, Math.abs(Y(v) - y0)), r = Math.min(4, h / 2);
    // rounded only at the data end, anchored to the zero line
    const path = v >= 0 ? `M${x},${y0} V${top + r} Q${x},${top} ${x + r},${top} H${x + bw - r} Q${x + bw},${top} ${x + bw},${top + r} V${y0} Z`
      : `M${x},${y0} V${top + h - r} Q${x},${top + h} ${x + r},${top + h} H${x + bw - r} Q${x + bw},${top + h} ${x + bw},${top + h - r} V${y0} Z`;
    return `<path d="${path}" fill="${c}" data-i="${i}" data-k="${k}" class="ib"/>`;
  };
  const ticks = [], step = Math.pow(10, Math.floor(Math.log10((hi - lo) / 4))) * ([1, 2, 5].find(s => Math.pow(10, Math.floor(Math.log10((hi - lo) / 4))) * s * 4 >= (hi - lo)) || 10);
  for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) ticks.push(t);
  el.innerHTML = `<svg viewBox="0 0 ${W_} ${H}" style="max-width:100%">
    ${ticks.map(t => `<line x1="${padL}" x2="${W_ - padR}" y1="${Y(t)}" y2="${Y(t)}" stroke="${t === 0 ? "var(--line2)" : "var(--line)"}"/><text x="${padL - 6}" y="${Y(t) + 3.5}" font-size="10" fill="var(--muted)" text-anchor="end">${t > 0 ? "+" : ""}${Math.round(t * 10) / 10}</text>`).join("")}
    ${ms.map((m, i) => `<rect x="${x0(i) - slot / 2}" y="${padT}" width="${slot}" height="${H - padT - padB}" fill="transparent" class="hit" data-i="${i}"/>
      ${bar(x0(i) - bw - 1, m.bat_imp, COL.bat, i, "bat")}${bar(x0(i) + 1, m.bowl_imp, COL.bowl, i, "bowl")}
      <text x="${x0(i)}" y="${H - 16}" font-size="9.5" fill="var(--muted)" text-anchor="middle">${esc(teamCode(m.opp))}</text>
      <text x="${x0(i)}" y="${H - 5}" font-size="8.5" fill="var(--faint)" text-anchor="middle">${m.date.slice(2, 7).replace("-", "/")}</text>`).join("")}
    </svg>
    <div class="legend"><span class="lg"><i class="sw" style="background:${COL.bat}"></i>Batting impact</span><span class="lg"><i class="sw" style="background:${COL.bowl}"></i>Bowling impact</span>
      <span class="lg">${esc(unit)} · oldest left, latest right · hover a match</span></div>`;
  $$(".hit, .ib", el).forEach(r => {
    r.onmousemove = ev => { const m = ms[+r.dataset.i];
      tip(ev, `<b>v ${esc(m.opp)}</b> · ${esc(m.comp)}<br>${m.date} · ${m.result === "W" ? "won" : m.result === "L" ? "lost" : m.result === "D" ? "drawn" : m.result === "T" ? "tied" : "no result"}
        <br>Bat: ${m.bat.join(" & ") || "dnb"} ${m.bat_imp != null ? `(${m.bat_imp > 0 ? "+" : ""}${m.bat_imp})` : ""}<br>Bowl: ${m.bowl.join(" & ") || "–"} ${m.bowl_imp != null ? `(${m.bowl_imp > 0 ? "+" : ""}${m.bowl_imp})` : ""}`);
      $$(".ib", el).forEach(b => b.style.opacity = b.dataset.i === r.dataset.i ? 1 : 0.35); };
    r.onmouseleave = () => { hideTip(); $$(".ib", el).forEach(b => b.style.opacity = 1); };
  });
}

// ═══ STATS ═══════════════════════════════════════════════════════════════════════════════════════════════════
VIEWS.stats = { fn: stats };
async function stats(_, tk) {
  const S = vstate("stats", { type: "bat", fmt: "t20", lvl: "t20s", src: "game", comp: "", season: "", sort: "" }), F = FILTERS;
  if (!LEVEL_OPTS.some(o => o[0] === S.lvl) || !S.lvl) S.lvl = SKILL_FAMILY[S.fmt] || "t20s";
  crumbs(["Stats"]);
  $("#view").innerHTML = `<div class="pageHead"><div><h1>Leaderboards</h1><div class="sub">Real careers before the game, the game's own matches, or both, from the same stats engine as every player page.</div></div>
      <div class="right">${seg("lSrc", [["game", "In game"], ["real", "Real"], ["all", "Both"]], S.src)}</div></div>
    <div class="toolbar">${seg("lType", [["bat", "Batting"], ["bowl", "Bowling"]], S.type)}<span id="lLvlBox"></span>
      <select id="lComp"><option value="">All competitions</option>${F.competitions.map(c => `<option value="${c.id}" ${c.id === S.comp ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select>
      <select id="lSeason"></select><span class="grow"></span><label class="sub2">Rank by <select id="lSort"></select></label></div>
    <div id="lPod" class="grid" style="margin-bottom:16px"></div><div class="tableWrap"><table class="t" id="lT"></table></div><p class="note" id="lNote"></p>`;
  const load = async () => {
    saveUI();
    $("#lLvlBox").innerHTML = levelSelect("lLvl", S.lvl).replace('<option value="" >All formats</option>', "");
    $("#lLvl").onchange = e => { S.lvl = e.target.value; S.sort = ""; load(); };
    const bat = S.type === "bat", cols = statCols(S.type, showFor(S.lvl));
    const sortable = cols.filter(([k]) => !["m", "hs", "best", "no", "inns", "bb", "br"].includes(k));
    if (!sortable.some(([k]) => k === S.sort)) S.sort = bat ? "runs" : "bwk";
    $("#lSort").innerHTML = sortable.map(([k, l]) => `<option value="${k}" ${k === S.sort ? "selected" : ""}>${l}</option>`).join("");
    const d = await api(`/api/leaders?${new URLSearchParams({ type: S.type, lvl: S.lvl, src: S.src, comp: S.comp, season: S.season, sort: S.sort })}`);
    if (stale(tk)) return;
    $("#lSeason").innerHTML = `<option value="">All seasons</option>` + d.seasons.map(s => `<option ${String(s) === String(S.season) ? "selected" : ""}>${s}</option>`).join("");
    const rows = d.rows, main = S.sort, mainL = (cols.find(c => c[0] === main) || [main, main])[1];
    $("#lPod").innerHTML = rows.slice(0, 3).map((r, i) => `<div class="panel podCard p${i + 1} s4" data-player="${r.id}">
      <span class="podRank" title="${["Leader", "Second", "Third"][i]}">${i + 1}</span>
      <div class="podMain"><div class="podName">${esc(r.name)}</div><div class="sub2">${esc(r.nat)} · ${r.m} matches</div>
        <div class="pcRec">${bat ? `${r.runs} r · avg ${r.avg ?? "–"} · SR ${r.sr ?? "–"}` : `${r.bwk} w · avg ${r.bavg ?? "–"} · econ ${r.econ ?? "–"}`}</div></div>
      <div class="podVal"><b>${main === "bb" ? ov(r.bb) : r[main] ?? "–"}</b><span>${esc(mainL)}</span></div></div>`).join("")
      || `<div class="s12 panel pad empty">No matches in this selection yet.</div>`;
    $("#lT").innerHTML = statHead(cols, `<th>#</th><th>Player</th><th>Nat</th>`).replace(`>${mainL}</th>`, ` style="color:var(--accentText)">${mainL}</th>`) + "<tbody>" +
      rows.map((r, i) => `<tr class="click" data-player="${r.id}"><td class="rank">${i + 1}</td><td class="pname">${esc(r.name)}</td><td class="sub2">${esc(r.nat)}</td>
        ${cols.map(([k]) => `<td class="num">${k === main ? `<b>${statCell(r, k)}</b>` : statCell(r, k)}</td>`).join("")}</tr>`).join("") + "</tbody>";
    $("#lNote").innerHTML = (d.min ? `Ranked by ${esc(mainL)}: at least ${d.min[1]} ${{ inns: "innings", bf: "balls faced", bwk: "wickets", bb: "balls bowled" }[d.min[0]]}. ` : "") +
      (STAT_TIP[main] ? esc(STAT_TIP[main]) + "." : "");
  };
  bindSeg("lSrc", v => { S.src = v; S.season = ""; load(); });
  bindSeg("lType", v => { S.type = v; S.sort = ""; load(); });
  $("#lComp").onchange = e => { S.comp = e.target.value; load(); };
  $("#lSeason").onchange = e => { S.season = e.target.value; load(); };
  $("#lSort").onchange = e => { S.sort = e.target.value; load(); };
  await load();
}

// ═══ RESULTS ═════════════════════════════════════════════════════════════════════════════════════════════════
VIEWS.results = { fn: results };
async function results(p, tk) {
  const S = vstate("results", { team: "@me", comp: "", status: "played" }), F = FILTERS;
  if (p.status) { S.status = p.status; S.team = "@me"; saveUI(); consumeParams(); }
  crumbs(["Results"]);
  $("#view").innerHTML = `<div class="pageHead"><div><h1>${S.status === "played" ? "Results" : "Fixtures"}</h1><div class="sub">Any team, any competition. Click a match for the scorecard or preview.</div></div>
      <div class="right">${seg("rStatus", [["played", "Results"], ["scheduled", "Fixtures"]], S.status)}</div></div>
    <div class="toolbar"><select id="rTeam"><option value="">All teams</option><option value="@me" ${S.team === "@me" ? "selected" : ""}>★ ${esc(ST.team.name)}</option>
        ${F.teams.map(t => `<option value="${t.id}" ${t.id === S.team ? "selected" : ""}>${esc(t.name)}</option>`).join("")}</select>
      <select id="rComp"><option value="">All competitions</option>${F.competitions.map(c => `<option value="${c.id}" ${c.id === S.comp ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select>
      <span class="grow"></span><span class="count" id="rN"></span></div>
    <section class="panel pad keepScroll" id="rList"></section>`;
  const load = async () => {
    saveUI();
    $("h1", $("#view")).textContent = S.status === "played" ? "Results" : "Fixtures";
    const team = S.team === "@me" ? ST.team.id : S.team;
    const d = await api(`/api/fixtures?team=${team}&comp=${S.comp}&status=${S.status}&limit=200`);
    if (stale(tk)) return;
    $("#rN").textContent = `${d.total} matches${d.total > 200 ? " · showing 200" : ""}`;
    $("#rList").innerHTML = fxList(d.fixtures, ST.team.id, S.status === "played" ? "No results yet." : "No fixtures scheduled.", true);
  };
  bindSeg("rStatus", v => { S.status = v; load(); });
  $("#rTeam").onchange = e => { S.team = e.target.value; load(); };
  $("#rComp").onchange = e => { S.comp = e.target.value; load(); };
  await load();
}

// ═══ MATCH CENTRE ════════════════════════════════════════════════════════════════════════════════════════════
VIEWS.match = { fn: matchPage, parent: "results", nav: "results" };
async function matchPage(params, tk) {
  const m = await api(`/api/match/${encodeURIComponent(params.id)}`);
  if (stale(tk)) return;
  const f = m.fixture, r = f.result, bpo = m.bpo, me = ST.team.id;
  crumbs([["Results", "results"], `${f.home_name} v ${f.away_name}`]);
  const sc = t => m.card.filter(i => i.team === t).map(i => `${i.runs}${i.wkts < 10 ? "/" + i.wkts : ""}${i.declared ? "d" : ""}`).join(" & ");
  const ovs = t => m.card.filter(i => i.team === t).map(i => ov(i.balls, bpo)).join(" & ");
  const st = t => r && r.winner ? (r.winner === t ? "won" : "lost") : "";
  const mineCls = r && f.mine ? (r.winner === me ? "win" : r.winner ? "loss" : "") : "";
  let topBat = null, topBowl = null;
  m.card.forEach(i => { i.batting.forEach(b => { if (!topBat || b.runs > topBat.runs) topBat = b; }); i.bowling.forEach(b => { if (!topBowl || b.wkts > topBowl.wkts || (b.wkts === topBowl.wkts && b.runs < topBowl.runs)) topBowl = b; }); });
  const board = `<section class="panel board"><div class="heroTop">${fmtTag(m.format)}<span class="chip">${esc(f.comp_name)}</span><span class="chip">${esc(f.stage)}</span>
      ${groundChip(f)}<span class="when">${fmtDay(f.date)}${f.days > 1 ? ` · ${f.days} days` : ""}</span></div>
    <div style="margin-top:12px">${[f.home, f.away].map((t, i) => `<div class="boardRow ${st(t)}">${badge(t, i ? f.away_name : f.home_name, "md")}
      <div><div class="tname">${esc(i ? f.away_name : f.home_name)}</div>${t === me ? `<div class="sub2">Your side</div>` : ""}</div>
      <div class="scores">${sc(t) || (r ? "" : `<span class="sub2">yet to play</span>`)}${sc(t) ? `<small>${ovs(t)} ov</small>` : ""}</div></div>`).join("")}</div>
    <div class="resultBanner ${mineCls}">${r ? esc(r.text) : `Starts ${fmtDay(f.date)} · ${inDays(absDay(f.date) - absDay(ST.date))}`}</div>
    ${r && m.balls ? `<div class="choiceBtns" style="justify-content:center"><button class="go" id="mpReview">Ball by ball and charts ${icon("play")}</button></div>` : ""}
    ${r && (r.potm || topBat) ? `<div class="perfRow">${r.potm ? `<div class="perfCard potm"><span class="lab">Player of the match</span><a class="pname" data-player="${r.potm.id}">${esc(r.potm.name)}</a><span class="pcRec">${potmLine(r.potm)}</span></div>` : ""}
      ${topBat ? `<div class="perfCard"><span class="lab">Top score</span><a class="pname" data-player="${topBat.id}">${esc(topBat.name)}</a><span class="pcRec">${topBat.runs}${topBat.out ? "" : "*"} (${topBat.balls})</span></div>` : ""}
      ${topBowl ? `<div class="perfCard"><span class="lab">Best bowling</span><a class="pname" data-player="${topBowl.id}">${esc(topBowl.name)}</a><span class="pcRec">${topBowl.wkts}/${topBowl.runs} (${ov(topBowl.balls, bpo)})</span></div>` : ""}</div>` : ""}</section>`;
  const hasCv = m.card.some(i => i.batting.some(b => b.cvap != null)), hasMf = m.card.some(i => i.batting.some(b => b.mf != null));
  const dvHead = hasCv ? `<th class="num derived" title="${esc(STAT_TIP.cvap)}">Impact</th>` : hasMf ? `<th class="num derived" title="Match Factor of this innings: runs against the match's top-6 average, his own innings left out (* not out: at least this)">MF</th>` : "";
  const dvBat = b => hasCv ? `<td class="num">${cvCell(b.cvap)}</td>` : hasMf ? `<td class="num">${mfCell(b.mf, !b.out)}</td>` : "";
  const dvBowlHead = hasCv ? `<th class="num derived" title="${esc(STAT_TIP.bcvap)}">Impact</th>` : hasMf ? `<th class="num derived" title="${esc(STAT_TIP.bmf)}">MF</th>` : "";
  const dvBowl = b => hasCv ? `<td class="num">${cvCell(b.cvap)}</td>` : hasMf ? `<td class="num">${mfCell(b.mf)}</td>` : "";
  const inns = m.card.map(i => `<section class="panel pad s12"><div class="innHead">${badge(i.team, i.team_name, "sm")}<b>${esc(i.team_name)}</b><span class="muted">${ov(i.balls, bpo)} overs · extras ${i.extras}</span>
      <span class="tot">${i.runs}${i.wkts < 10 ? "/" + i.wkts : ""}${i.declared ? "d" : ""}</span></div>
    <div class="cols2" style="grid-template-columns:minmax(0,1.35fr) minmax(0,1fr)"><div class="tableWrap flat"><table class="t"><thead><tr><th>Batter</th><th></th><th class="num">R</th><th class="num">B</th><th class="num">4s</th><th class="num">6s</th><th class="num">SR</th>${dvHead}</tr></thead><tbody>
      ${i.batting.map(b => `<tr><td><a class="pname ${b === topBat ? "topPerf" : ""}" data-player="${b.id}">${esc(b.name)}</a>${r && r.potm && r.potm.id === b.id ? ` <span class="chip good" title="Player of the match">PoM</span>` : ""}</td><td class="dismissal">${b.out ? esc(b.how) : "not out"}</td>
        <td class="num"><b>${b.runs}</b></td><td class="num">${b.balls}</td><td class="num">${b.fours}</td><td class="num">${b.sixes}</td><td class="num">${b.balls ? (100 * b.runs / b.balls).toFixed(1) : "–"}</td>${dvBat(b)}</tr>`).join("")}</tbody></table></div>
    <div class="tableWrap flat"><table class="t"><thead><tr><th>Bowler</th><th class="num">O</th><th class="num">R</th><th class="num">W</th><th class="num">Econ</th>${dvBowlHead}</tr></thead><tbody>
      ${i.bowling.map(b => `<tr><td><a class="pname ${b === topBowl ? "topPerf" : ""}" data-player="${b.id}">${esc(b.name)}</a>${r && r.potm && r.potm.id === b.id && !m.card.some(c => c.batting.some(x => x.id === b.id)) ? ` <span class="chip good" title="Player of the match">PoM</span>` : ""}</td><td class="num">${ov(b.balls, bpo)}</td><td class="num">${b.runs}</td>
        <td class="num"><b>${b.wkts}</b></td><td class="num">${(b.runs / b.balls * bpo).toFixed(2)}</td>${dvBowl(b)}</tr>`).join("")}</tbody></table></div></div></section>`).join("");
  const c = m.conditions;
  const condP = `<section class="panel pad s4"><div class="ph">${c.kind === "actual" ? "The pitch" : "Expected conditions"}${c.venue_name ? " · " + esc(c.venue_name) : c.country ? " · " + esc(c.country) : ""}</div>
    <div class="sub2" style="margin-bottom:10px;color:var(--ink)">${condVerdict(c)}</div>${condBlock(c, true)}
    <p class="note">${c.kind === "actual" ? "How this pitch played against an average one." : condNote(c)}</p>
    ${courseBlock(c.course, c.kind === "typical" ? "Expected through the match" : "Through the match")}
    ${weatherBlock(c.weather, c.kind === "actual" ? "The weather" : "Forecast")}
    ${c.venue_name && c.country_profile ? `<div class="sub2" style="margin:12px 0 8px">Typical in ${esc(c.country)}: <span style="color:var(--ink)">${condVerdict(c.country_profile)}</span></div>${condBlock(c.country_profile)}` : ""}
    ${c.venue ? `<button class="sm ghost" style="margin-top:10px" data-nav="stadium" data-params='${esc(JSON.stringify({ venue: c.venue }))}'>About the ground</button>` : ""}</section>`;
  const xis = Object.entries(m.xi).map(([t, ps]) => `<section class="panel pad s4"><div class="ph">${esc(t === f.home ? f.home_name : f.away_name)} XI</div>
    ${ps.map((x, i) => `<div class="leader"><span class="rank">${i + 1}</span><a class="pname" data-player="${x.id}">${esc(x.name)}</a><span></span></div>`).join("")}</section>`).join("");
  const pv = !r && m.preview && m.preview.opp ? `<section class="panel pad s12"><div class="ph">Preview${m.perspective === me ? "" : ` · from ${esc(f.home_name)}'s side`}</div><div class="heroGrid">${previewMinis(m.preview, m.perspective === f.home ? f.home_name : f.away_name)}</div></section>` : "";
  $("#view").innerHTML = `<div class="grid">${`<div class="s12">${board}</div>`}${pv}${inns || (r ? `<section class="panel pad s12 empty">No scorecard kept for this match.</section>` : "")}
    ${r ? condP + xis : (pv ? "" : condP)}</div>`;
  if ($("#mpReview")) $("#mpReview").onclick = () => openLive(f.id, null, true);
}

// ═══ COMPETITIONS ════════════════════════════════════════════════════════════════════════════════════════════
const POINTS_FC = { first_class: "16 points a win, 8 a draw or tie. Level on points: the side that scored faster.", test: "12 points a win, 4 a draw or tie." };   // engine/fixtures.py POINTS
VIEWS.comps = { fn: comps };
async function comps(p, tk) {
  const S = vstate("comps", { source: "", q: "", tab: "table" });
  if (p.source) { S.source = p.source; S.tab = "table"; saveUI(); consumeParams(); }
  const list = await api("/api/competitions");
  if (stale(tk)) return;
  crumbs(["Competitions"]);
  const groupOf = c => c.mine ? "Your competitions" : c.kind === "domestic" ? `Domestic · ${c.board}` : c.kind === "league" ? "Franchise leagues" : c.kind === "icc" ? "ICC events" : "International tours";
  if (!S.source || !list.some(c => c.id === S.source)) S.source = (list.find(c => c.mine) || list[0] || {}).id || "";
  $("#view").innerHTML = `<div class="cols2" style="grid-template-columns:minmax(240px,320px) minmax(0,1fr)">
    <section class="panel pad"><div class="search" style="width:100%;margin-bottom:8px"><svg viewBox="0 0 24 24">${I.search}</svg><input id="cQ" placeholder="Find a competition" value="${esc(S.q)}" style="width:100%"></div>
      <div class="compList keepScroll" id="cList"></div></section>
    <section class="panel pad" id="compView"></section></div>`;
  const drawList = () => {
    const q = S.q.toLowerCase(), groups = {};
    list.filter(c => !q || c.name.toLowerCase().includes(q) || groupOf(c).toLowerCase().includes(q)).forEach(c => (groups[groupOf(c)] = groups[groupOf(c)] || []).push(c));
    const order = Object.keys(groups).sort((a, b) => (a === "Your competitions" ? -1 : b === "Your competitions" ? 1 : a.localeCompare(b)));
    $("#cList").innerHTML = order.map(g => `<h4>${esc(g)}</h4>` + groups[g].map(c => `<div class="compItem ${c.id === S.source ? "on" : ""}" data-src="${esc(c.id)}">
      <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(c.name)}</span><span class="prog">${c.played}/${c.n}</span>
      <span class="meter"><i style="width:${100 * c.played / Math.max(1, c.n)}%;--mc:${c.played === c.n ? "var(--faint)" : "var(--accent)"}"></i></span></div>`).join("")).join("") || `<div class="empty">No match.</div>`;
    $$("[data-src]", $("#cList")).forEach(a => a.onclick = () => { S.source = a.dataset.src; saveUI(); drawList(); openComp(); });
  };
  let qt; $("#cQ").oninput = e => { clearTimeout(qt); qt = setTimeout(() => { S.q = e.target.value; saveUI(); drawList(); }, 120); };
  const openComp = async () => {
    const c = list.find(x => x.id === S.source);
    if (!c) { $("#compView").innerHTML = `<div class="empty">Pick a competition.</div>`; return; }
    const d = await api(`/api/table/${encodeURIComponent(c.id)}`);
    if (stale(tk) || S.source !== c.id) return;
    const me = ST.team.id, played = d.fixtures.filter(f => f.status === "played").reverse(), sched = d.fixtures.filter(f => f.status !== "played");
    const fmt = (d.fixtures[0] || {}).fmt;
    const hasTable = !!d.event || Object.values(d.tables).some(rows => rows.length > 2);
    const tabsList = [...(hasTable ? [["table", "Table"]] : []), ["fixtures", `Fixtures <span class="n">${sched.length}</span>`], ["results", `Results <span class="n">${played.length}</span>`], ["leaders", "Leaders"]];
    if (!tabsList.some(([k]) => k === S.tab)) S.tab = tabsList[0][0];
    if (S.tab === "fixtures" && !sched.length) S.tab = "results";
    $("#compView").innerHTML = `<div class="compHead"><h2>${esc(c.name)}</h2>${fmtTag(fmt)}${c.mine ? `<span class="chip acc">You play in this</span>` : ""}<span class="sub2">${c.played} of ${c.n} played</span></div>
      <div class="tabsBar" id="cTabs">${tabsList.map(([k, l]) => `<button data-t="${k}" class="${k === S.tab ? "on" : ""}">${l}</button>`).join("")}</div><div id="cBody"></div>`;
    const body = {
      table: () => (d.event ? editionHead(d.event) : "") + Object.entries(d.tables).map(([g, rows]) => `${g ? `<div class="ph" style="margin-top:8px">${esc(g)}</div>` : ""}<div class="tableWrap flat"><table class="t"><thead><tr><th>#</th><th>Team</th>
        <th class="num">P</th><th class="num">W</th><th class="num">L</th><th class="num">${fmt === "test" ? "D" : "D/T"}</th><th class="num">Pts</th>${fmt === "test" ? "" : `<th class="num">NRR</th>`}<th>Form</th></tr></thead><tbody>${rows.map((r, i) => {
          const form = d.fixtures.filter(f => f.result && (f.home === r.team || f.away === r.team)).reverse().slice(0, 5)
            .map(f => ({ r: f.result.type === "abandoned" ? "A" : f.result.winner === r.team ? "W" : f.result.winner ? "L" : f.result.type === "draw" ? "D" : "T", text: f.result.text, opp: f.home === r.team ? f.away_name : f.home_name }));
          return `<tr class="${r.team === me ? "mine" : ""} ${c.kind === "league" && !g && i === 3 ? "cut" : ""}"><td class="rank">${i + 1}</td><td>${badge(r.team, r.name, "sm")} <span class="pname">${esc(r.name)}</span></td>
          <td class="num">${r.p}</td><td class="num">${r.w}</td><td class="num">${r.l}</td><td class="num">${r.d + r.t}</td><td class="num"><b>${r.pts}</b></td>${fmt === "test" ? "" : `<td class="num">${r.nrr.toFixed(3)}</td>`}<td>${formStrip(form, 5)}</td></tr>`; }).join("")}</tbody></table></div>`).join("")
        + (fmt === "test" && c.kind === "domestic" ? `<p class="note">${(POINTS_FC[d.fixtures[0].rules] || "")}</p>` : "")
        + (c.kind === "league" ? `<p class="note">The top four reach the playoffs (dashed line).</p>` : ""),
      fixtures: () => fxList(sched, me, "No fixtures left.", true),
      results: () => fxList(played, me, "No results yet.", true),
      leaders: async () => {
        if (!played.length) return `<div class="empty">No matches played yet.</div>`;
        const q = t => api(`/api/leaders?${new URLSearchParams({ type: t, source: c.id })}`);
        const [b, w] = await Promise.all([q("bat"), q("bowl")]);
        const ld = (rows, k, unit, extra) => rows.slice(0, 10).map((r, i) => `<div class="leader"><span class="rank">${i + 1}</span><span><a class="pname" data-player="${r.id}">${esc(r.name)}</a> <span class="sub2">${extra(r)}</span></span><span class="v">${r[k]}<span class="sub2"> ${unit}</span></span></div>`).join("") || `<div class="sub2">No matches yet.</div>`;
        const multi = fmt === "test";
        const batX = multi ? r => `${r.m} m · avg ${r.avg ?? "–"} · HS ${r.hs ?? "–"}${r.hundreds ? ` · ${r.hundreds}×100` : ""}` : r => `avg ${r.avg ?? "–"} · SR ${r.sr ?? "–"}`;
        const bowlX = multi ? r => `${r.m} m · avg ${r.bavg ?? "–"} · best ${r.best ?? "–"}${r.five ? ` · ${r.five}×5w` : ""}` : r => `avg ${r.bavg ?? "–"} · econ ${r.econ ?? "–"}`;
        return `<div class="cols2" style="grid-template-columns:1fr 1fr"><div><div class="ph">Most runs</div>${ld(b.rows, "runs", "runs", batX)}</div>
          <div><div class="ph">Most wickets</div>${ld(w.rows, "bwk", "wkts", bowlX)}</div></div>
          <p class="note">${c.kind === "icc" || c.kind === "tour" ? "This event's matches." : `This edition's matches${c.end !== c.season ? ` (${c.season}/${String(c.end).slice(2)})` : ""}.`}</p>`;
      },
    };
    const show = async t => {
      S.tab = t; saveUI();
      $$("#cTabs button").forEach(b => b.classList.toggle("on", b.dataset.t === t));
      $("#cBody").innerHTML = `<div class="loading"><span class="spinner"></span></div>`;
      const html = await body[t]();
      if (S.tab === t) $("#cBody").innerHTML = html;
    };
    $$("#cTabs button").forEach(b => b.onclick = () => show(b.dataset.t));
    await show(S.tab);
  };
  drawList();
  const on = $(".compItem.on"); if (on && !(history.state && history.state.inner)) on.scrollIntoView({ block: "center" });
  await openComp();
}

// ═══ RANKINGS ════════════════════════════════════════════════════════════════════════════════════════════════
const STAGE_TEXT = {
  super_six: "Two groups; the top three of each go into a Super Six, carrying their results against each other, then semi-finals and a final.",
  super_eight: "Four groups of five; the top two of each go into two Super 8 groups, then semi-finals and a final.",
  groups: "Groups; the top two of each go into the semi-finals, then a final.",
  regional: "A qualifier in each ICC region; the top sides of each go through.",
  final: "The top two of the World Test Championship table meet in a one-off final.",
};
const chips = (ts, me) => `<div style="display:flex;flex-wrap:wrap;gap:6px">${ts.map(t => `<span class="chip ${t.id === me ? "acc" : ""}">${badge(t.id, t.name, "sm")}${esc(t.name)}</span>`).join("")}</div>`;
function editionHead(e, me = ST.team.id) {
  const r = e.result || {};
  const out = r.champion ? `<p><b>${esc(r.champion.name)}</b> won${r.runner_up ? `, beating ${esc(r.runner_up.name)} in the final` : ""}.</p>`
    : r.shared ? `<p>The final was drawn: ${r.shared.map(t => esc(t.name)).join(" and ")} share the title.</p>` : "";
  const q = r.qualified && r.qualified.length ? `<div class="sub2" style="margin:8px 0 4px">Through to the ${e.qualifies_for === "t20_world_cup" ? "T20 World Cup" : "World Cup"}${e.qualifies_for === "odi_world_cup" ? " (best first, as many as it has places for)" : ""}</div>${chips(r.qualified, me)}` : "";
  const field = e.field.length ? `<div class="sub2" style="margin:8px 0 4px">The field${e.teams ? ` (${e.field.length} of ${e.teams})` : ""}, by ranking</div>${chips(e.field, me)}`
    : `<div class="sub2" style="margin:8px 0 4px">${e.stages === "final" ? "In contention" : "Kept free for it (the field is decided when it starts)"}</div>${chips(e.blocked, me)}`;
  const direct = e.direct.length ? `<div class="sub2" style="margin:8px 0 4px">Qualified directly (hosts and ranking), so not playing here</div>${chips(e.direct, me)}` : "";
  return `<div class="mini" style="margin-bottom:10px"><div class="sub2">${fmtDay(e.start)} · ${e.weeks} weeks · hosts ${e.hosts.map(h => esc(h.name)).join(", ")}</div>
    <p class="note" style="margin-top:6px">${STAGE_TEXT[e.stages] || ""}</p>${out}${field}${direct}${q}</div>`;
}
VIEWS.rankings = { fn: rankingsPage };
async function rankingsPage(p, tk) {
  const S = vstate("rankings", { tab: "t20" });
  if (p.tab) { S.tab = p.tab; saveUI(); consumeParams(); }
  const d = await api("/api/rankings");
  if (stale(tk)) return;
  crumbs(["Rankings"]);
  const tabs = [["test", "Test"], ["odi", "ODI"], ["t20", "T20I"], ["wtc", "World Test Championship"], ["events", "ICC events"]];
  $("#view").innerHTML = `<section class="panel pad"><div class="tabsBar" id="rTabs">${tabs.map(([k, l]) => `<button data-t="${k}" class="${k === S.tab ? "on" : ""}">${l}</button>`).join("")}</div><div id="rBody"></div></section>`;
  const me = d.me;
  const mv = m => m == null ? `<span class="sub2">new</span>` : m > 0 ? `<span class="win">▲${m}</span>` : m < 0 ? `<span class="loss">▼${-m}</span>` : `<span class="sub2">–</span>`;
  const row = (r, cells) => `<tr class="${r.team === me ? "mine" : ""}"><td class="rank">${r.rank}</td><td>${badge(r.team, r.name, "sm")} <span class="pname">${esc(r.name)}</span></td>${cells}</tr>`;
  const ranking = fmt => `<div class="tableWrap flat"><table class="t"><thead><tr><th>#</th><th>Team</th><th class="num">Matches</th><th class="num">Points</th><th class="num">Rating</th><th class="num">4 weeks</th></tr></thead>
    <tbody>${d.tables[fmt].map(r => row(r, `<td class="num">${r.matches}</td><td class="num">${r.points}</td><td class="num"><b>${Math.round(r.rating)}</b></td><td class="num">${mv(r.move)}</td>`)).join("")}</tbody></table></div>
    <p class="note">The ICC's method: each result earns points from the two sides' ratings before it (within 40 points: the opponent's rating ±50 for a win or loss; further apart the favourite gains little and loses a lot), and a rating is points per match.
    Counted: matches since ${fmtDay(d.window.start)}, those before ${fmtDay(d.window.full)} at half weight (the oldest year leaves each May).${fmt === "test" ? " A Test series of two or more also counts as one match for the side that won it." : ""}
    Listed with ${d.min_matches[fmt]} matches or more. Matches against sides the game does not have are left out.</p>`;
  const wtc = () => {
    const w = d.wtc, fin = w.final;
    return `<div class="ph">World Test Championship ${w.cycle - 2}-${String(w.cycle).slice(2)}</div>
      <div class="tableWrap flat"><table class="t"><thead><tr><th>#</th><th>Team</th><th class="num">Series</th><th class="num">P</th><th class="num">W</th><th class="num">L</th><th class="num">D</th><th class="num">T</th><th class="num">Pts</th><th class="num">PCT</th></tr></thead>
      <tbody>${w.rows.map((r, i) => `<tr class="${r.team === me ? "mine" : ""} ${i === 1 ? "cut" : ""}"><td class="rank">${r.rank}</td><td>${badge(r.team, r.name, "sm")} <span class="pname">${esc(r.name)}</span></td>
        <td class="num">${r.series}</td><td class="num">${r.p}</td><td class="num">${r.w}</td><td class="num">${r.l}</td><td class="num">${r.d}</td><td class="num">${r.t}</td><td class="num">${r.pts}</td><td class="num"><b>${r.pct.toFixed(2)}</b></td></tr>`).join("")}</tbody></table></div>
      <p class="note">Every Test between the nine WTC sides in a series of two or more counts: 12 points a win, 6 a tie, 4 a draw. Sides are ranked on the percentage of the points they played for; the top two (above the dashed line) meet in the final${fin ? `, ${fmtDay(fin.start)} in ${esc(fin.hosts.map(h => h.name).join(", "))}` : ""}.</p>
      ${fin && (fin.result.champion || fin.result.shared) ? editionHead(fin, me) : ""}`;
  };
  const events = () => {
    const today = absDay(ST.date);
    const eds = d.events.slice().sort((a, b) => absDay(a.start) - absDay(b.start));
    return eds.map(e => {
      const done = e.result && (e.result.champion || e.result.shared || e.result.qualified), live = !done && absDay(e.start) <= today;
      return `<div style="margin-bottom:14px"><div class="compHead"><h3 style="margin:0">${esc(e.name)} ${e.start.season}</h3>${fmtTag(e.format)}
        ${done ? `<span class="chip">finished</span>` : live ? `<span class="chip good">under way</span>` : ""}
        ${e.field.length || done ? `<button class="sm ghost" data-nav="comps" data-params='${esc(JSON.stringify({ source: e.id }))}'>Tables and fixtures</button>` : ""}</div>${editionHead(e, me)}</div>`;
    }).join("") || `<div class="empty">No ICC events in the published programme.</div>`;
  };
  const show = t => {
    S.tab = t; saveUI();
    $$("#rTabs button").forEach(b => b.classList.toggle("on", b.dataset.t === t));
    $("#rBody").innerHTML = t === "wtc" ? wtc() : t === "events" ? events() : ranking(t);
  };
  $$("#rTabs button").forEach(b => b.onclick = () => show(b.dataset.t));
  show(S.tab);
}

// ═══ CALENDAR ════════════════════════════════════════════════════════════════════════════════════════════════
VIEWS.calendar = { fn: calendar };
const COLOR = { test: "var(--test)", odi: "var(--odi)", t20: "var(--t20)" };
async function calendar(p, tk) {
  const S = vstate("calendar", { team: "@me", tab: "programme" });
  if (p.tab) { S.tab = p.tab; saveUI(); consumeParams(); }
  const team = S.team === "@me" ? ST.team.id : S.team;
  const P = await api(`/api/calendar?team=${encodeURIComponent(team)}`);
  if (stale(tk)) return;
  crumbs(["Calendar"]);
  const arranging = team === ST.team.id && P.boards.some(b => b.id === team);
  $("#view").innerHTML = `<div class="pageHead"><div><h1>Calendar</h1><div class="sub">Future Tours Programme ${P.cycle.start}–${P.cycle.end}, ICC events and franchise league windows.</div></div>
      <div class="right">${seg("cTab", [["programme", "Programme"], ["team", "Team schedule"]], S.tab)}
      <select id="cTeam"><option value="@me" ${S.team === "@me" ? "selected" : ""}>★ ${esc(ST.team.name)}</option>${FILTERS.teams.map(t => `<option value="${t.id}" ${t.id === S.team ? "selected" : ""}>${esc(t.name)}</option>`).join("")}</select></div></div>
    <div id="cBody"></div>`;
  $("#cTeam").onchange = e => { S.team = e.target.value; saveUI(); go("calendar", {}, { replace: true }); };
  bindSeg("cTab", v => { S.tab = v; saveUI(); draw(); });
  const draw = () => S.tab === "team" ? calSchedule(P, team) : calProgramme(P, team, arranging);
  draw();
}
function calProgramme(P, team, arranging) {
  $("#cBody").innerHTML = `<div class="lgd"><span><i class="sw" style="background:var(--test)"></i>Test / first-class</span><span><i class="sw" style="background:var(--odi)"></i>ODI / List A</span>
      <span><i class="sw" style="background:var(--t20)"></i>T20</span><span><i class="sw bar away" style="position:static;background-color:var(--test)"></i>away</span>
      <span><i class="sw" style="background:var(--icc)"></i>ICC event</span><span><i class="sw" style="background:var(--league)"></i>franchise league</span>
      <span><i class="sw" style="background:var(--block)"></i>window the board won't play in</span><span><i class="sw" style="background:var(--accent)"></i>today</span></div>
    ${arranging ? `<p class="note" style="margin:0 0 8px">To arrange an extra series, drag across free weeks on your row.</p>` : ""}
    <div class="timelineWrap keepScroll"><div class="timeline" id="timeline"></div></div><div class="grid" style="margin-top:16px"><section class="panel pad s12" id="cDetail"></section></div>`;
  const c0 = absDay({ season: P.cycle.start, week: 1 }), span = (P.cycle.end - P.cycle.start + 1) * 364;
  const pct = d => ((Math.max(d, c0) - c0) / span * 100).toFixed(3) + "%";
  const w = (a, b) => ((Math.min(b, c0 + span) - Math.max(a, c0)) / span * 100).toFixed(3) + "%";
  const years = []; for (let y = P.cycle.start; y <= P.cycle.end; y++) years.push(y);
  const lines = years.map(y => `<div class="yearLine" style="left:${pct(absDay({ season: y, week: 1 }))}"></div>`).join("") + `<div class="todayLine" style="left:${pct(absDay(P.today))}"></div>`;
  let html = `<div class="axis"><div></div><div class="tlTrack">${years.map(y => ["Jan", "Apr", "Jul", "Oct"].map((m, i) =>
    `<span style="left:${pct(c0 + (y - P.cycle.start) * 364 + i * 91)}">${i ? m : "<b>" + y + "</b>"}</span>`).join("")).join("")}</div></div>`;
  const edBy = {}; P.editions.forEach(e => (edBy[e.league] = edBy[e.league] || []).push(e));
  const boardRow = (b, pin) => {
    let bars = "";
    for (const lg of P.hard_blocks[b.id] || []) for (const e of edBy[lg] || []) bars += `<div class="block" style="left:${pct(absDay(e.start))};width:${w(absDay(e.start), absDay(e.end) + 1)}"></div>`;
    for (const e of P.events) if ((e.field || e.participants).includes(b.id)) { const a = absDay(e.start); bars += `<div class="bar icc ${e.reservation === "soft" ? "soft" : ""}" data-k="event" data-id="${e.id}" style="left:${pct(a)};width:${w(a, a + e.weeks * 7)}"></div>`; }
    for (const t of P.tours) if (t.teams.includes(b.id)) for (const s of t.series) { const a = absDay(s.start), z = absDay(s.end) + 1;
      bars += `<div class="bar ${t.host === b.id ? "" : "away"}" data-k="tour" data-id="${t.id}" style="left:${pct(a)};width:${w(a, z)};background-color:${COLOR[s.format]}"></div>`; }
    return `<div class="tlRow ${pin ? "pin" : ""}"><div class="tlLabel">${badge(b.id, b.name, "sm")}${esc(b.name)}</div><div class="tlTrack ${pin && arranging ? "pick" : ""}">${lines}${bars}</div></div>`;
  };
  const pinned = P.boards.find(b => b.id === team);
  if (pinned) html += boardRow(pinned, true);
  else {
    const bars = P.team_fixtures.map(f => { const a = absDay(f.date); return `<div class="bar dot" data-k="fixture" data-id="${f.id}" style="left:${pct(a)};width:${w(a, a + f.days)};background-color:${COLOR[f.fmt] || "var(--league)"}"></div>`; }).join("");
    html += `<div class="tlRow pin"><div class="tlLabel">${badge(team, P.team_name, "sm")}${esc(P.team_name)}</div><div class="tlTrack">${lines}${bars}</div></div>`;
  }
  P.boards.filter(b => b.id !== team).forEach(b => html += boardRow(b, false));
  Object.entries(edBy).forEach(([, eds], i) => {
    html += `<div class="tlRow ${i ? "" : "sep"}"><div class="tlLabel">${esc(eds[0].name)}</div><div class="tlTrack">${lines}${eds.map(e =>
      `<div class="bar lg" data-k="edition" data-id="${e.id}" style="left:${pct(absDay(e.start))};width:${w(absDay(e.start), absDay(e.end) + 1)}"></div>`).join("")}</div></div>`;
  });
  $("#timeline").innerHTML = html;
  const find = (k, id) => k === "tour" ? P.tours.find(t => t.id === id) : k === "event" ? P.events.find(e => e.id === id) : k === "edition" ? P.editions.find(e => e.id === id) : P.team_fixtures.find(f => f.id === id);
  $$(".bar", $("#timeline")).forEach(el => {
    el.onmousemove = ev => { const x = find(el.dataset.k, el.dataset.id);
      tip(ev, el.dataset.k === "tour" ? `<b>${esc(x.name)}</b><br>${x.series.map(s => `${s.matches} ${FMT[s.format]}: ${fmtShort(s.start)} – ${fmtShort(s.end)}`).join("<br>")}`
        : el.dataset.k === "event" ? `<b>${esc(x.name)}</b><br>${fmtShort(x.start)} · ${x.weeks} weeks` : el.dataset.k === "edition" ? `<b>${esc(x.name)} ${x.season}</b><br>${fmtShort(x.start)} – ${fmtShort(x.end)}`
        : `<b>${esc(x.home_name)} v ${esc(x.away_name)}</b><br>${esc(x.comp_name)} · ${fmtShort(x.date)}`); };
    el.onmouseleave = hideTip;
    el.onclick = () => calDetail(el.dataset.k, find(el.dataset.k, el.dataset.id), P);
  });
  if (arranging) bindWeekPick($(".tlTrack.pick"), c0, span);
  const mine = P.team_fixtures.filter(f => f.status === "scheduled").sort((a, b) => absDay(a.date) - absDay(b.date)).slice(0, 10);
  $("#cDetail").innerHTML = `<div class="ph">${esc(P.team_name)} · next matches</div>${fxList(mine, team, "None scheduled in the next weeks.")}
    <p class="note">Click any bar for details. Domestic and league fixtures are added as their season approaches; tours come from the published FTP.</p>`;
  const tw = $(".timelineWrap"), todayEl = $(".todayLine");
  if (tw && todayEl && !(history.state && history.state.inner)) tw.scrollLeft = Math.max(0, todayEl.offsetLeft - 200);
}

// ── arranging an extra series: drag over weeks on your row, then the menu ──────────────────────────────────────
function bindWeekPick(track, c0, span) {
  const weekAt = x => { const r = track.getBoundingClientRect(); return Math.floor((c0 + Math.max(0, Math.min(1, (x - r.left) / r.width)) * span) / 7); };
  const sel = document.createElement("div"); sel.className = "weekSel"; track.appendChild(sel);
  const show = (a, b) => { const lo = Math.min(a, b), hi = Math.max(a, b) + 1;
    sel.style.left = ((lo * 7 - c0) / span * 100) + "%"; sel.style.width = ((hi - lo) * 7 / span * 100) + "%"; sel.style.display = "block";
    sel.textContent = `${hi - lo} wk`; };
  let from = null;
  track.onmousedown = ev => { if (ev.button || ev.target.classList.contains("bar")) return; ev.preventDefault(); from = weekAt(ev.clientX); show(from, from); };
  track.onmousemove = ev => { if (from === null && !ev.target.classList.contains("bar")) { const k = weekAt(ev.clientX), d = { season: Math.floor(k / 52), week: k % 52 + 1 };
    tip(ev, `Week of ${fmtDay(d)}<br><span class="faint">Drag across free weeks to arrange a series</span>`); } };
  track.onmouseleave = () => { if (from === null) hideTip(); };
  const move = ev => { if (from !== null) { show(from, weekAt(ev.clientX)); hideTip(); } };
  const up = ev => { if (from === null) return; const to = weekAt(ev.clientX), lo = Math.min(from, to), n = Math.min(16, Math.abs(to - from) + 1); from = null;
    arrangeSeries({ season: Math.floor(lo / 52), week: lo % 52 + 1 }, n).finally(() => sel.style.display = "none"); };
  document.addEventListener("mousemove", move); document.addEventListener("mouseup", up);
  const off = () => { if (!document.body.contains(track)) { document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up); clearInterval(t); } };
  const t = setInterval(off, 2000);
}
function seriesDays(L, n) {        // the engine's layout: series in order, gaps between them
  let day = 0, any = false;
  for (const f of L.order) { if (!n[f]) continue; if (any) day += L.series_gap_days;
    day += (n[f] - 1) * (L.match_days[f] + L.days_between_matches[f]) + L.match_days[f]; any = true; }
  return day;
}
async function arrangeSeries(start, weeks) {
  let P;
  try { P = await api(`/api/org/series_plan?season=${start.season}&week=${start.week}&weeks=${weeks}`); } catch (e) { toast(esc(e.message)); return; }
  const me = ST.team.id;
  const A = { host: me, n: { test: 0, odi: 3, t20: 3 }, sw: 0, opp: (P.partners.find(p => p.free) || {}).id };
  const chance = p => Math.min(.95, Math.max(.05, p.chance[A.host === me ? me : p.id] + A.sw * P.sweetener_per_point));
  const net = (m, host) => FMTS.reduce((s, f) => s + A.n[f] * m[host][f].net, 0);
  const hostOf = p => A.host === me ? me : p.id;
  const draw = () => {
    const days = seriesDays(P.layout, A.n), total = FMTS.reduce((s, f) => s + A.n[f], 0), fits = days <= P.days;
    const p = P.partners.find(x => x.id === A.opp);
    const cost = p ? p.cost[hostOf(p)] : P.cost;
    const afford = P.influence >= cost + A.sw;
    const can = P.ok && p && p.free && total > 0 && fits && afford;
    const why = !P.ok ? "These weeks don't work for your side." : !p ? "Pick a board." : !p.free ? `${esc(p.name)} can't play then.` : !total ? "Add at least one match."
      : !fits ? `The series needs ${Math.ceil(days / 7)} weeks; you selected ${P.weeks}.` : !afford ? `You need ◆${cost + A.sw} influence and have ◆${P.influence}.` : "";
    $("#modalBody").innerHTML = `<div class="ph">Arrange a series</div>
      <div class="compHead"><h2>${fmtDay(P.start)} – ${fmtDay(P.end)}</h2></div>
      <p class="sub2">${P.weeks} week${P.weeks > 1 ? "s" : ""} (${P.days} days). Your side plays ${P.my_weeks} international weeks in ${P.start.season}; the board aims for ${P.my_target}. Influence ◆${P.influence}.</p>
      ${P.problems.map(x => `<div class="chip bad" style="margin:2px 0;white-space:normal">${esc(x)}</div>`).join("")}
      <div class="form arr"><label>Host ${seg("aHost", [["me", "We host"], ["them", "We tour"]], A.host === me ? "me" : "them")}</label>
        ${FMTS.map(f => `<label>${FMT[f]}s <input type="number" data-n="${f}" min="0" max="${P.max_per_format[f]}" value="${A.n[f]}"></label>`).join("")}
        <label>Sweetener ◆<input type="number" id="aSw" min="0" max="30" value="${A.sw}"></label></div>
      <p class="sub2">Series length ${days} days <span class="chip ${fits ? "good" : "bad"}">${fits ? "fits the window" : `needs ${Math.ceil(days / 7)} weeks`}</span> · starts ${fmtDay(P.start)}. The sweetener raises their answer by ${Math.round(P.sweetener_per_point * 100)} points per ◆ and is paid only if they agree.</p>
      <table class="t arrT"><thead><tr><th></th><th>Board</th><th>Available</th><th class="num">Chance</th><th class="num" title="Your net from the whole series: gate, match fees, travel">Your net</th><th class="num" title="Their net from the whole series">Their net</th></tr></thead><tbody>
      ${P.partners.map(x => `<tr data-opp="${x.id}" class="${x.id === A.opp ? "on" : ""} ${x.free ? "" : "off"}"><td><input type="radio" name="aOpp" ${x.id === A.opp ? "checked" : ""} ${x.free ? "" : "disabled"}></td>
        <td>${badge(x.id, x.name, "sm")}${esc(x.name)}</td><td>${x.free ? `<span class="chip good">free</span>` : `<span class="sub2">${esc(x.why)}</span>`}</td>
        <td class="num"><b>${Math.round(chance(x) * 100)}%</b></td><td class="num ${net(x.money, hostOf(x)) < 0 ? "loss" : "win"}">${money(net(x.money, hostOf(x)))}</td>
        <td class="num faint">${money(net(x.their_money, hostOf(x)))}</td></tr>`).join("")}</tbody></table>
      ${p ? `<div class="grid" style="margin-top:10px">${FMTS.filter(f => A.n[f]).map(f => { const m = p.money[hostOf(p)][f];
        return `<div class="mini s4"><div class="k">${A.n[f]} × ${FMT[f]}</div><div class="sub2">Gate ${money(m.gate * A.n[f])}<br>Match fees ${money(m.fees * A.n[f])}<br>Travel ${money(m.travel * A.n[f])}<br><b>Net ${money(m.net * A.n[f])}</b></div></div>`; }).join("")}</div>
        <p class="note">Why ${Math.round(chance(p) * 100)}%: ${esc(p.name)} ${p.room > 0 ? `has room for ${p.room} more international weeks` : `is ${-p.room} weeks over its target`} this season; relations ×${p.affinity.toFixed(2)}; your commercial weight and ${A.host === me ? "their away share" : "hosting you"} count for them.
          Influence ◆${cost}: more the less likely they are to agree${p.sensitive.length ? `, and more again because the window is sensitive (${esc(p.sensitive.join(", "))})` : ""}.</p>` : ""}
      <div style="display:flex;gap:10px;align-items:center;margin-top:12px"><button class="go" id="aGo" ${can ? "" : "disabled"}>Spend ◆${cost} influence${A.sw ? ` (+◆${A.sw} if agreed)` : ""} · propose${p ? ` to ${esc(p.name)}` : ""}</button>
        <span class="sub2">${why}</span></div>`;
    bindSeg("aHost", v => { A.host = v === "me" ? me : "them"; draw(); });
    $$("[data-n]", $("#modalBody")).forEach(i => i.onchange = () => { A.n[i.dataset.n] = Math.max(0, Math.min(5, +i.value || 0)); draw(); });
    $("#aSw").onchange = e => { A.sw = Math.max(0, Math.min(30, +e.target.value || 0)); draw(); };
    $$("tr[data-opp]", $("#modalBody")).forEach(r => r.onclick = () => { const x = P.partners.find(q => q.id === r.dataset.opp); if (x.free) { A.opp = x.id; draw(); } });
    $("#aGo").onclick = async () => {
      $("#aGo").disabled = true;
      try {
        const r = await api("/api/org/series_arrange", { opponent: p.id, host: A.host === me ? me : p.id, tests: A.n.test, odis: A.n.odi, t20is: A.n.t20,
          start, weeks: P.weeks, sweetener: A.sw });
        const t = r.tour;
        $("#modalBody").innerHTML = `<div class="ph">Arrange a series</div><div class="compHead"><h2>${t ? `${esc(r.opponent_name)} agreed` : `${esc(r.opponent_name)} ${r.status === "lapsed" ? "could not fit it in" : "declined"}`}</h2></div>
          <p class="sub2">The chance was ${Math.round(r.chance * 100)}%. Influence left ◆${r.influence}.</p>
          ${t ? `<p><b>${esc(t.name)}</b>, ${fmtDay(t.series[0].start)} to ${fmtDay(t.series.at(-1).end)}</p><div class="grid">${t.series.map(s => `<div class="mini s4"><div class="k">${s.matches} × ${FMT[s.format]}</div><div class="sub2">${s.match_dates.map((m, i) => `${i + 1}. ${fmtDay(m.date)}`).join("<br>")}</div></div>`).join("")}</div>` : ""}
          <div style="margin-top:12px"><button class="go" id="aDone">${t ? "See it in the calendar" : "Close"}</button></div>`;
        $("#aDone").onclick = () => { closeModal(); go("calendar", {}, { replace: true }); };
      } catch (e) { toast(esc(e.message)); draw(); }
    };
  };
  modal(""); draw();
}

// ── the team's own schedule: every tour, event and competition in date order, by month ─────────────────────────
function calSchedule(P, team) {
  const today = absDay(P.today), N = P.names, byId = {};
  P.team_fixtures.forEach(f => (byId[f.source.id] = byId[f.source.id] || []).push(f));
  const items = [];
  for (const t of P.tours) if (t.teams.includes(team)) {
    const opp = t.teams.filter(x => x !== team);
    items.push({ id: t.id, a: absDay(t.series[0].start), z: absDay(t.series.at(-1).end), title: t.name, opp, venue: t.venue, home: t.host === team,
      fmts: t.series.map(s => [s.format, s.matches]), planned: t.series.flatMap(s => s.match_dates.map((m, i) => ({ date: m.date, fmt: s.format, label: `${FMT[s.format]} ${i + 1}`, teams: m.teams }))),
      fx: byId[t.id] || [], kind: t.kind === "tri_series" ? "Tri-series" : t.extra ? "Extra series" : "Bilateral" });
    delete byId[t.id];
  }
  for (const e of P.events) if ((e.field || e.participants).includes(team)) {
    const a = absDay(e.start);
    const soft = e.reservation === "soft";      // only the qualifiers play (WTC final)
    items.push({ id: e.id, a, z: soft ? a + 4 : a + e.weeks * 7 - 1, title: e.name, opp: [], venue: e.hosts.map(h => N[h] || h).join(", "), home: e.hosts.includes(team),
      fmts: [[e.format, null]], planned: [], fx: byId[e.id] || [], kind: soft ? "ICC event, if they qualify" : "ICC event", icc: true, soft });
    delete byId[e.id];
  }
  for (const [sid, fs] of Object.entries(byId)) {
    fs.sort((x, y) => absDay(x.date) - absDay(y.date));
    items.push({ id: sid, a: absDay(fs[0].date), z: absDay(fs.at(-1).date) + fs.at(-1).days - 1, title: fs[0].comp_name, opp: [], venue: fs[0].country || "",
      fmts: [[fs[0].fmt, fs.length]], planned: [], fx: fs, kind: fs[0].source.kind === "league" ? "League" : fs[0].source.kind === "domestic" ? "Domestic" : "Matches" });
  }
  items.sort((x, y) => x.a - y.a || x.title.localeCompare(y.title));
  const S = vstate("calendar", {});
  const past = S.past ? items : items.filter(x => x.z >= today);
  // months strip: playing days per format for the next 12 months
  const m0 = realDate(P.today); const months = [];
  for (let i = 0; i < 12; i++) months.push(new Date(Date.UTC(m0.getUTCFullYear(), m0.getUTCMonth() + i, 1)));
  const busy = months.map(() => ({ test: 0, odi: 0, t20: 0, icc: 0 }));
  const mIdx = d => { const r = realDate({ season: Math.floor(d / 364), week: Math.floor((d % 364) / 7) + 1, day: d % 7 + 1 }); return (r.getUTCFullYear() - m0.getUTCFullYear()) * 12 + r.getUTCMonth() - m0.getUTCMonth(); };
  for (const it of items) {
    if (it.soft && !it.fx.length) continue;
    const days = it.fx.length ? it.fx.flatMap(f => Array.from({ length: f.days }, (_, k) => [absDay(f.date) + k, f.fmt]))
      : it.planned.length ? it.planned.flatMap(m => Array.from({ length: m.fmt === "test" ? 5 : 1 }, (_, k) => [absDay(m.date) + k, m.fmt]))
      : Array.from({ length: it.z - it.a + 1 }, (_, k) => [it.a + k, it.icc ? "icc" : it.fmts[0][0]]);
    for (const [d, f] of days) { const i = mIdx(d); if (i >= 0 && i < 12 && busy[i][f] !== undefined) busy[i][f]++; }
  }
  const strip = months.map((m, i) => { const b = busy[i], tot = b.test + b.odi + b.t20 + b.icc;
    return `<div class="mCell" data-m="${i}"><div class="mName">${MON[m.getUTCMonth()]}${m.getUTCMonth() === 0 || i === 0 ? ` <span class="faint">${m.getUTCFullYear()}</span>` : ""}</div>
      <div class="mBar">${["test", "odi", "t20", "icc"].map(f => b[f] ? `<i style="flex:${b[f]};background:${f === "icc" ? "var(--icc)" : COLOR[f]}"></i>` : "").join("")}</div>
      <div class="mDays">${tot ? `${tot} days` : `<span class="faint">free</span>`}</div></div>`; }).join("");
  let last = null, list = "";
  for (const it of past) {
    const d = realDate({ season: Math.floor(it.a / 364), week: Math.floor((it.a % 364) / 7) + 1, day: it.a % 7 + 1 });
    const mk = `${MON[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
    if (mk !== last) { list += `<div class="dayHead">${mk}</div>`; last = mk; }
    const played = it.fx.filter(f => f.result), w = played.filter(f => f.result.winner === team).length, l = played.filter(f => f.result.winner && f.result.winner !== team).length;
    const now = it.a <= today && today <= it.z, done = it.z < today;
    const sd = x => fmtShort({ season: Math.floor(x / 364), week: Math.floor((x % 364) / 7) + 1, day: x % 7 + 1 });
    list += `<div class="schItem ${now ? "now" : ""} ${done ? "done" : ""}" data-it="${esc(it.id)}">
      <div class="schDate"><b>${sd(it.a)}</b><span>${it.z > it.a ? "– " + sd(it.z) : ""}</span></div>
      <div class="schMain"><div class="schTitle">${it.opp.map(o => badge(o, N[o], "sm")).join("")}<b>${esc(it.title)}</b></div>
        <div class="fxMeta">${it.fmts.map(([f, n]) => `${fmtTag(f)}${n ? `<span>${n}</span>` : ""}`).join(" ")}<span>${esc(it.kind)}${it.venue ? " · " + esc(it.venue) : ""}</span>
          ${it.opp.length ? `<span class="chip">${it.home ? "home" : "away"}</span>` : ""}</div></div>
      <div class="schSide">${now ? `<span class="chip good">now</span>` : done ? "" : `<span class="sub2">${inDays(it.a - today)}</span>`}
        ${played.length ? `<span class="sub2">W${w} L${l}${played.length - w - l ? ` D${played.length - w - l}` : ""}</span>` : ""}</div></div>
      <div class="schMatches hidden" data-for="${esc(it.id)}"></div>`;
  }
  $("#cBody").innerHTML = `<section class="panel pad"><div class="ph">${esc(P.team_name)} · the next 12 months</div><div class="mStrip">${strip}</div>
      <div class="lgd" style="margin-top:8px"><span><i class="sw" style="background:var(--test)"></i>Test / first-class</span><span><i class="sw" style="background:var(--odi)"></i>ODI / List A</span><span><i class="sw" style="background:var(--t20)"></i>T20</span><span><i class="sw" style="background:var(--icc)"></i>ICC event</span></div></section>
    <section class="panel pad" style="margin-top:14px"><div style="display:flex;justify-content:space-between;align-items:center"><div class="ph">Schedule</div>
      <label class="sub2"><input type="checkbox" id="schPast" ${S.past ? "checked" : ""}> show finished</label></div>
      ${list || `<div class="empty">Nothing scheduled.</div>`}
      <p class="note">Click a series for its matches. Domestic and league fixtures appear as their season approaches.</p></section>`;
  $("#schPast").onchange = e => { S.past = e.target.checked; saveUI(); calSchedule(P, team); };
  $$(".mCell").forEach(c => c.onclick = () => { const m = months[+c.dataset.m], mk = `${MON[m.getUTCMonth()]} ${m.getUTCFullYear()}`;
    const h = $$(".dayHead", $("#cBody")).find(x => x.textContent === mk); if (h) h.scrollIntoView({ behavior: "smooth", block: "start" }); });
  $$(".schItem").forEach(el => el.onclick = () => {
    const it = past.find(x => x.id === el.dataset.it), box = $(`.schMatches[data-for="${CSS.escape(it.id)}"]`);
    if (!box.classList.contains("hidden")) { box.classList.add("hidden"); return; }
    const have = new Set(it.fx.map(f => absDay(f.date) + f.fmt));
    const planned = it.planned.filter(m => !have.has(absDay(m.date) + m.fmt));
    box.innerHTML = fxList(it.fx.slice().sort((x, y) => absDay(x.date) - absDay(y.date)), team, "")
      + planned.map(m => `<div class="fx planned"><div class="fxDate"><b>${realDate(m.date).getUTCDate()}</b><span>${MON[realDate(m.date).getUTCMonth()]}</span></div>
        <div class="fxTeams"><div class="ln">${esc(m.teams ? m.teams.map(x => N[x] || x).join(" v ") : it.opp.length ? `v ${it.opp.map(o => N[o]).join(", ")}` : "")}</div>
        <div class="fxMeta">${fmtTag(m.fmt)}<span>${esc(m.label)} · fixture published nearer the date</span></div></div><div class="fxSide"><span class="txt muted">${fmtDow(m.date)}</span></div></div>`).join("")
      + (it.icc && !it.fx.length ? `<div class="empty">Groups and fixtures are drawn when the event starts.</div>` : "");
    box.classList.remove("hidden");
  });
}
function calDetail(k, x, P) {
  const N = P.names, el = $("#cDetail");
  if (k === "tour") {
    el.innerHTML = `<div class="ph">Tour</div><div class="compHead"><h2>${esc(x.name)}</h2></div><p class="sub2">${esc(x.venue)} · ${fmtDay(x.series[0].start)} to ${fmtDay(x.series.at(-1).end)} · ${x.days} days (${x.weeks} weeks)</p>
      <div class="grid" style="margin-top:10px">${x.series.map(s => `<div class="mini s4"><div class="k">${s.matches} × ${FMT[s.format]}</div><div class="sub2">${s.match_dates.map((m, i) => `${i + 1}. ${fmtDay(m.date)}${m.venue_name ? ` · <a data-nav="stadium" data-params='${esc(JSON.stringify({ venue: m.venue }))}'>${esc(m.venue_name)}</a>` : ""}`).join("<br>")}</div>
        ${s.conditions ? `<div class="sub2" style="margin:10px 0 6px">Typical ${FMT[s.format]} pitch in ${esc(x.venue)}: <span style="color:var(--ink)">${condVerdict(s.conditions)}</span></div>${condBlock(s.conditions)}` : ""}</div>`).join("")}</div>
      <p class="note">Conditions by country for the tour as a whole; each ground has its own (open a ground, or a match once it is scheduled).</p>
      <p class="note">Placed with score ${x.score} (${Object.entries(x.parts || {}).filter(([q]) => !["value", "weeks"].includes(q)).map(([q, v]) => `${q.replace(/_/g, " ")} ×${v}`).join(", ")}).</p>`;
  } else if (k === "event") {
    el.innerHTML = `<div class="ph">ICC event</div><div class="compHead"><h2>${esc(x.name)}</h2></div><p>${fmtDay(x.start)} · ${x.weeks} weeks · hosts ${x.hosts.map(h => esc(N[h] || h)).join(", ")}</p>
      <p class="sub2">${x.field ? "The field" : x.reservation === "soft" ? "In contention (the top two of the WTC table play the final)" : "Sides kept free for it (the field is decided by the rankings and qualifiers before it starts)"}</p>
      <div style="display:flex;flex-wrap:wrap;gap:6px">${(x.field || x.participants).map(p => `<span class="chip">${badge(p, N[p], "sm")}${esc(N[p] || p)}</span>`).join("")}</div>
      <button class="sm" style="margin-top:10px" data-nav="rankings" data-params='{"tab":"events"}'>ICC events and rankings</button>`;
  } else if (k === "edition") {
    el.innerHTML = `<div class="ph">Franchise league</div><div class="compHead"><h2>${esc(x.name)} ${x.season}</h2></div><p>${fmtDay(x.start)} – ${fmtDay(x.end)} · ${x.matches} matches · ${esc(x.reason)}</p>
      <p class="sub2">NOCs: ${Object.entries(x.noc_counts).map(([s, n]) => `${s} ${n}`).join(", ") || "not decided yet"}</p><button class="sm" data-nav="comps" data-params='{"source":"${esc(x.id)}"}'>Table and fixtures</button>`;
  } else el.innerHTML = fxRow(x, P.team);
}

// ═══ INBOX ═══════════════════════════════════════════════════════════════════════════════════════════════════
VIEWS.inbox = { fn: inboxView };
const ORG_KINDS = { board: ["objectives_set", "objective_result", "objective_changed", "influence_earned", "confidence_warning", "change_of_direction",
  "board_ultimatum", "ultimatum_final", "ultimatum_lifted", "manager_sacked", "proposal_open",
  "proposal_result", "vote_cast", "vote_lobbied", "tour_proposed", "tour_proposal_result", "domestic_level", "noc_policy_set", "noc_override_set"],
  finances: ["budget_set", "debt_warning", "debt_crisis"],
  contracts: ["contracts_settled", "offer_made", "offer_accepted", "offer_rejected", "player_released", "renewal_choice", "central_contracts",
    "central_contract_declined", "retention_window", "retentions_done", "retain_set", "player_demand", "demand_resolved",
    "captain_set", "loan_agreed", "loan_ended"],
  market: ["auction_open", "draft_open", "market_closed"], stadium: ["stadium_started", "stadium_cancelled", "stadium_done"],
  trades: ["trade_offer", "trade_done"],
  domestic: ["prospects_scouted", "prospects_signed", "domestic_setup_started", "domestic_founded"] };
const orgView = k => Object.keys(ORG_KINDS).find(v => ORG_KINDS[v].includes(k)) || (k.endsWith("_rejected") ? "board" : null);
const INBOX_KIND = k => k === "match_result" ? ["res", "ball", "results"] : ["squad_needed", "squad_set", "note"].includes(k) ? ["sq", "squad", "squads"]
  : ["player_retired", "player_retired_format", "player_franchise_only", "training_set"].includes(k) ? ["pl", "user", "players"] : orgView(k) ? ["pl", orgView(k), "org"] : ["cal", "globe", "world"];
function inboxItem(m, isNew) {
  const [cls, ic] = INBOX_KIND(m.kind);
  const link = m.data && m.data.fixture ? `data-match="${m.data.fixture}"` : m.kind === "squad_needed" && m.data && m.data.format ? `data-nav="squad" data-params='{"fmt":"${m.data.format}"}'`
    : (m.kind === "auction_open" || m.kind === "draft_open") ? `data-nav="room"` : orgView(m.kind) ? `data-nav="${orgView(m.kind)}"` : "";
  return `<div class="inboxItem ${isNew ? "new" : ""}" ${link} style="${link ? "cursor:pointer" : ""}"><span class="ic ${cls}">${icon(ic)}</span>
    <div><time>${fmtShort(m)}</time><div class="tx">${esc(m.text)}</div></div></div>`;
}
async function inboxView(_, tk) {
  const S = vstate("inbox", { filter: "all" });
  const d = await api("/api/inbox");
  if (stale(tk)) return;
  crumbs(["Inbox"]);
  const seen = store.get(seenKey(), 0), total = d.total, fresh = Math.max(0, Math.min(d.items.length, total - seen));
  store.set(seenKey(), total); ST.inbox_n = total; header();
  $("#view").innerHTML = `<div class="pageHead"><div><h1>Inbox</h1><div class="sub">${fresh ? `${fresh} new since you last looked.` : "You're up to date."}</div></div>
      <div class="right">${seg("ibF", [["all", "All"], ["results", "Results"], ["squads", "Squads"], ["players", "Players"], ["org", "Organisation"], ["world", "World"]], S.filter)}</div></div>
    <section class="panel pad keepScroll" id="ibList"></section>`;
  const draw = () => {
    let last = null, out = "";
    d.items.forEach((m, i) => {
      if (S.filter !== "all" && INBOX_KIND(m.kind)[2] !== S.filter) return;
      const k = fmtDay(m);
      if (k !== last) { out += `<div class="dayHead">${k}</div>`; last = k; }
      out += inboxItem(m, i < fresh);
    });
    $("#ibList").innerHTML = out || `<div class="empty">Nothing here.</div>`;
  };
  bindSeg("ibF", v => { S.filter = v; saveUI(); draw(); });
  draw();
}

// ═══ CHALLENGES: a real match taken up at a chosen moment, played from the launcher (webapp/challenges.py) ════
const OUTCOME = { win: "Won", draw: "Drawn", tie: "Tied", loss: "Lost" };
const chStars = (n, max = 3, cls = "") => `<span class="chStars ${cls}" title="${n} of ${max} stars">${Array.from({ length: max }, (_, i) => `<i class="${i < n ? "on" : ""}">★</i>`).join("")}</span>`;
const chScore = c => `${esc(c.team)} ${c.runs}${c.wkts < 10 ? "/" + c.wkts : ""}${c.declared ? "d" : ""}`;
const chIso = s => { const d = new Date(s + "T00:00:00Z"); return isNaN(d) ? s : d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }); };
const chCloses = c => { const d = c.closes && new Date(c.closes); return d && !isNaN(d) && c.status === "today" ? `Closes ${d.toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })} your time` : ""; };
let CHD = null;
async function drawChallenges() {
  const box = $("#chBody");
  box.innerHTML = `<div class="loading"><span class="spinner"></span></div>`;
  try { CHD = WEB ? await api("/api/challenges", { history: chHistPost() }) : await fresh("/api/challenges"); } catch (e) { box.innerHTML = `<div class="empty">Challenges didn't load: ${esc(e.message)}</div>`; return; }
  const d = CHD, S = d.summary, t = d.today;
  const sideBtns = c => (c.playable || c.teams).map(tm => `<button class="go chSide" data-chplay="${esc(c.id)}|${esc(tm)}">${badge(tm, c.team_names[tm], "sm")}
      <span><b>Play as ${esc(c.team_names[tm])}</b><small>${esc(c.sides[tm].goal || "")}</small></span></button>`).join("");
  const rec = c => c.record ? `<span class="sub2">${c.record.attempts} attempt${c.record.attempts === 1 ? "" : "s"} · best ${chStars(c.record.best)}</span>` : `<span class="sub2">Not tried yet</span>`;
  const story = c => c.intro ? `<details class="chMore"><summary>The story so far</summary><p>${esc(c.intro)}</p>${c.real ? `<p class="sub2">${esc(c.real)}</p>` : ""}
      ${c.notes ? `<p class="sub2">${esc(c.notes)}</p>` : ""}${(c.sources || []).length ? `<p class="sub2">Sources: ${c.sources.map((u, i) => `<a href="${esc(u)}" target="_blank" rel="noopener">${i + 1}</a>`).join(" ")}</p>` : ""}</details>` : "";
  const today = t ? `<div class="chToday">
      <div class="chKicker">Today's challenge · ${chIso(d.date)}${chCloses(t) ? ` · ${chCloses(t)}` : ""}</div>
      <h3>${esc(t.title)}</h3><div class="sub2">${esc(t.subtitle || "")}</div>
      <div class="chScores">${t.score.map(chScore).join(" · ")}</div>
      <p class="chSit">${esc(t.situation || "")}</p>${story(t)}
      <div class="chSides">${sideBtns(t)}</div>
      <div class="chRec">${rec(t)}<span class="sub2">Each attempt is a fresh match: new weather, new luck.</span></div>${chGlobalLine(d.today_global, t)}</div>`
    : `<div class="empty">No challenge today.${d.next_daily ? ` The next opens ${chIso(d.next_daily)}.` : ""}</div>`;
  const others = d.all.filter(c => !t || c.id !== t.id);
  const item = c => `<div class="chItem ${c.can_play ? "" : "locked"}">
      <div class="chItemHead"><b>${esc(c.title)}</b> ${c.status === "upcoming" ? `<span class="chip">Opens ${chIso(c.daily)}</span>` : c.status === "past" && !c.record ? `<span class="chip">Missed</span>` : rec(c)}</div>
      <div class="sub2">${esc(c.subtitle || "")}${c.daily && c.status !== "upcoming" ? ` · daily challenge ${chIso(c.daily)}` : ""}${chCloses(c) ? ` · ${chCloses(c)}` : ""}</div>
      ${c.status === "upcoming" && !d.unlocked ? "" : `<div class="sub2">${c.score.map(chScore).join(" · ")}</div>${story(c)}`}
      ${c.can_play ? `<div class="chSides sm">${sideBtns(c)}</div>` : ""}
      ${d.board && c.status !== "upcoming" ? `<button class="ghost sm chBoardBtn" data-chboard="${esc(c.id)}">Leaderboard</button>` : ""}</div>`;
  const group = (title, cs) => cs.length ? `<div class="ph" style="margin-top:22px">${title}</div><div class="chList">${cs.map(item).join("")}</div>` : "";
  const list = group("Coming up", others.filter(c => c.status === "upcoming"))
    + group("Any day", others.filter(c => c.status === "open"))
    + group("Past daily challenges", others.filter(c => c.status === "past").reverse());
  const hist = d.recent.length ? `<div class="ph" style="margin-top:22px">Your history</div><div class="tableWrap flat"><table class="t chHist"><thead><tr><th>Played</th><th>Challenge</th><th>As</th><th>Result</th><th>Stars</th><th></th></tr></thead><tbody>
      ${d.recent.map((r, i) => `<tr><td class="sub2">${esc(r.at)}</td><td>${esc(r.title)}</td><td>${esc(r.side_name)}</td><td><span class="fr ${r.outcome === "win" ? "W" : r.outcome === "loss" ? "L" : "D"}" title="${OUTCOME[r.outcome] || esc(r.outcome)}">${(r.outcome || "?")[0].toUpperCase()}</span> <span class="sub2">${esc(r.result)}</span></td>
        <td>${chStars(r.stars, r.max_stars)}</td><td>${r.card ? `<button class="ghost sm" data-chhist="${i}">Share</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="sub2" style="margin-top:22px">Your finished challenges are kept ${WEB ? "in this browser" : "on this computer"} and listed here.</div>`;
  const dl = WEB && WEB_SHARE.download_url;
  const full = dl ? `<div class="chFull"><div class="ph">The full game</div>
      <p>These challenges come from The World of Cricket, a free cricket management game for Windows. You take charge of any side
        in the world, from a Test nation to a T20 franchise or a domestic club, and run it day by day for as long as you like.
        You pick the squads, sign players, bid at the auctions and keep the board happy, while every other side is run by the AI.</p>
      <p>Any of your matches can be played ball by ball as captain, just as you play these, or simulated when you'd rather get on.</p>
      <a class="btnGo" href="${esc(dl)}" target="_blank" rel="noopener">Download it free</a></div>` : "";
  box.innerHTML =`${d.unlocked ? `<div class="chTest">Test mode: every challenge is open (CRICKET_UNLOCK_CHALLENGES)${d.date ? ` · today is ${chIso(d.date)}` : ""}</div>` : ""}<div class="chStats"><div><b>${S.attempts}</b><span>played</span></div><div><b>${S.wins}</b><span>won</span></div>
      <div><b>${S.stars}</b><span>stars</span></div><div><b>${S.streak}</b><span>day streak</span></div></div>
      ${d.board ? `<div class="chBoardBar"><button class="ghost sm" data-chboard="">Global leaderboard</button></div>` : ""}${today}${list}${hist}${full}`;
  $$("[data-chplay]", box).forEach(b => b.onclick = () => { const [id, side] = b.dataset.chplay.split("|"); chPlay(id, side); });
  $$("[data-chhist]", box).forEach(b => b.onclick = () => chShare(d.recent[+b.dataset.chhist].card));
  $$("[data-chboard]", box).forEach(b => b.onclick = () => chBoard(b.dataset.chboard || null));
  if (WEB) setTimeout(() => { if (!$("#startChallenges").classList.contains("hidden")) tour("web"); }, 400);
}
// the web version: everyone's results on today's card, and the leaderboards (webapp/challenge_board.py)
function chGlobalLine(g, t) {
  if (!g) return "";
  if (!g.players) return `<div class="chGlobal"><span class="sub2">Nobody has finished it yet today. Be the first on the leaderboard.</span>
      <button class="ghost sm" data-chboard="${esc(t.id)}">Leaderboard</button></div>`;
  const sides = Object.values(g.sides).filter(s => s.win_pct != null).map(s => `${esc(s.name)} won ${s.win_pct}%`).join(" · ");
  return `<div class="chGlobal"><span class="sub2"><b>${g.players}</b> player${g.players === 1 ? "" : "s"}, <b>${g.attempts}</b> attempt${g.attempts === 1 ? "" : "s"}${sides ? ` · ${sides}` : ""}${g.me ? ` · you're <b>#${g.me.rank}</b>` : ""}</span>
      <button class="ghost sm" data-chboard="${esc(t.id)}">Leaderboard</button></div>`;
}
async function chBoard(id) {
  modal(`<div class="loading"><span class="spinner"></span></div>`);
  let g;
  try { g = await fresh(`/api/challenges/global${id ? `?id=${encodeURIComponent(id)}` : ""}`); }
  catch (e) { $("#modalBody").innerHTML = `<div class="empty">The leaderboard didn't load: ${esc(e.message)}</div>`; return; }
  const me = g.me, nm = g.name || "";
  const head = g.kind === "overall"
    ? `<div class="ph">Global leaderboard</div><div class="sub2">Each player's best stars in every daily challenge, played on its day, added up. Ties go to more challenges won, then fewer attempts.</div>`
    : `<div class="ph">${esc(g.title)}</div><div class="sub2">${esc(g.subtitle || "")}${g.daily ? ` · daily challenge ${chIso(g.daily)}` : ""}</div>`;
  let body = "";
  if (g.kind === "challenge") {
    const oc = s => ["win", "tie", "draw", "loss"].filter(o => s.outcomes[o]);
    const sides = Object.values(g.sides).map(s => `<div class="chSideStat"><b>${esc(s.name)}</b>
        ${s.attempts ? `<span class="chBarRow">${oc(s).map(o => `<i class="o-${o}" style="flex:${s.outcomes[o]}" title="${OUTCOME[o]}: ${s.outcomes[o]}"></i>`).join("")}</span>
        <span class="sub2">${s.attempts} attempt${s.attempts === 1 ? "" : "s"} · won ${s.win_pct}% · ${oc(s).map(o => `${OUTCOME[o].toLowerCase()} ${s.outcomes[o]}`).join(", ")} · ${s.stars} stars on average</span>`
        : `<span class="sub2">Not played yet</span>`}</div>`).join("");
    const dist = Object.entries(g.best_stars), top = g.leaderboard[0] ? g.leaderboard[0].max_stars : 3;
    body = `<div class="chStats sm"><div><b>${g.players}</b><span>players</span></div><div><b>${g.attempts}</b><span>attempts</span></div>
        <div><b>${g.ranked}</b><span>on the board</span></div>
        <div><b>${me ? "#" + me.rank : "–"}</b><span>your place</span></div></div>
      <div class="chSideStats">${sides}</div>
      ${dist.length ? `<div class="sub2 chDist">Best result per player: ${dist.map(([k, v]) => `${chStars(+k, top)} ${v}`).join(" &nbsp; ")}</div>` : ""}`;
  }
  const rows = g.leaderboard.slice();
  if (me && !rows.some(r => r.me)) rows.push(Object.assign({ gap: true }, me));
  const cls = r => `${r.me ? "me" : ""}${r.gap ? " gap" : ""}`;
  const table = !rows.length ? `<div class="empty">No results yet${g.kind === "challenge" && g.daily ? " on its day" : ""}.</div>`
    : g.kind === "overall"
      ? `<table class="t chBoard"><thead><tr><th>#</th><th>Player</th><th>Stars</th><th>Won</th><th>Played</th><th>Attempts</th></tr></thead><tbody>
        ${rows.map(r => `<tr class="${cls(r)}"><td>${r.rank}</td><td>${esc(r.name)}${r.me ? " (you)" : ""}</td><td><b>${r.stars}</b> ★</td><td>${r.won}</td><td>${r.played}</td><td>${r.attempts}</td></tr>`).join("")}</tbody></table>`
      : `<table class="t chBoard"><thead><tr><th>#</th><th>Player</th><th>Best</th><th>As</th><th title="The attempt that first reached the best">On try</th><th>Attempts</th></tr></thead><tbody>
        ${rows.map(r => `<tr class="${cls(r)}"><td>${r.rank}</td><td>${esc(r.name)}${r.me ? " (you)" : ""}</td><td>${chStars(r.stars, r.max_stars)}</td><td>${esc(r.side || "")}</td><td>${r.tries}</td><td>${r.attempts}</td></tr>`).join("")}</tbody></table>`;
  const rule = g.kind === "challenge" ? `<div class="sub2">Ranked by best stars, then the fewest attempts to reach them, then who got there first.${g.daily ? " Only attempts on the challenge's own day count." : ""}</div>` : "";
  $("#modalBody").innerHTML = `${head}${body}<div class="tableWrap flat chBoardWrap">${table}</div>${rule}
    <div class="chName"><label>Your name on the leaderboards <input id="chNameIn" maxlength="20" value="${esc(nm)}"></label><button class="go sm" id="chNameSave">Save</button></div>
    <div class="chBoardNav">${g.kind === "challenge" ? `<button class="ghost sm" data-chboard="">Global leaderboard</button>` : ""}
      ${g.kind === "overall" && CHD && CHD.today ? `<button class="ghost sm" data-chboard="${esc(CHD.today.id)}">Today's challenge</button>` : ""}</div>`;
  $("#chNameSave").onclick = async () => {
    try { await api("/api/challenges/name", { name: $("#chNameIn").value }); toast("Name saved."); chBoard(id); }
    catch (e) { toast(`<b>Name:</b> ${esc(e.message)}`); }
  };
  $$("#modalBody [data-chboard]").forEach(b => b.onclick = () => chBoard(b.dataset.chboard || null));
}
async function chPlay(id, side, replace = null) {
  try {
    const d = await lvPost("/api/challenge/start", replace ? { id, side, replace } : { id, side });
    closeModal();
    openLive(d.fixture.id, d);
  } catch (e) { toast(`<b>Challenge:</b> ${esc(e.message)}`); }
}
// the share image (1200 x 675, light): the challenge, the result and stars, each innings, the attempt's best batters
// and bowlers, and where to get the game (data/challenges/config.json share). The share panel sends it with the link.
const CH_TONE = { win: ["WON", "#15803d", "#dcfce7"], draw: ["DRAWN", "#475569", "#e2e8f0"], tie: ["TIED", "#b45309", "#fef3c7"], loss: ["LOST", "#b91c1c", "#fee2e2"] };
const CH_FONT = (w, px) => `${w} ${px}px "Segoe UI Variable Display", "Segoe UI", system-ui, -apple-system, sans-serif`;
function chCanvas(card, share) {
  const W = 1200, H = 675, P = 64, cv = document.createElement("canvas"), x = cv.getContext("2d");
  cv.width = W; cv.height = H;
  const text = (t, X, Y, f, c, align = "left") => { x.font = f; x.fillStyle = c; x.textAlign = align; x.textBaseline = "alphabetic"; x.fillText(t, X, Y); return x.measureText(t).width; };
  const fit = (t, f, maxW) => { x.font = f; let s = String(t || ""); if (x.measureText(s).width <= maxW) return s; while (s.length > 4 && x.measureText(s + "…").width > maxW) s = s.slice(0, -1); return s.trimEnd() + "…"; };
  const size = (t, w, px, minPx, maxW) => { let n = px; x.font = CH_FONT(w, n); while (n > minPx && x.measureText(t).width > maxW) { n -= 2; x.font = CH_FONT(w, n); } return n; };
  const rr = (X, Y, w, h, r) => { x.beginPath(); x.moveTo(X + r, Y); x.arcTo(X + w, Y, X + w, Y + h, r); x.arcTo(X + w, Y + h, X, Y + h, r); x.arcTo(X, Y + h, X, Y, r); x.arcTo(X, Y, X + w, Y, r); x.closePath(); };
  const star = (cx, cy, R, fill) => {
    x.beginPath();
    for (let i = 0; i < 10; i++) { const a = -Math.PI / 2 + i * Math.PI / 5, r = i % 2 ? R * 0.46 : R; x.lineTo(cx + r * Math.cos(a), cy + r * Math.sin(a)); }
    x.closePath(); x.fillStyle = fill; x.fill();
  };
  const score = c => `${c.runs}${c.wkts < 10 ? "/" + c.wkts : ""}${c.declared ? "d" : ""}`;
  const [word, tone, wash] = CH_TONE[card.outcome] || CH_TONE.draw;

  // the ground: warm paper, a faint ball seam in the corner, a pitch-green rule along the bottom
  x.fillStyle = "#f7f4ee"; x.fillRect(0, 0, W, H);
  x.save(); x.globalAlpha = 0.06; x.strokeStyle = "#c8102e"; x.lineWidth = 3;
  x.beginPath(); x.arc(W - 70, 40, 230, 0, Math.PI * 2); x.stroke();
  x.setLineDash([10, 9]); x.beginPath(); x.arc(W - 70 + 205, 40, 260, Math.PI * 0.72, Math.PI * 1.22); x.stroke(); x.beginPath(); x.arc(W - 70 + 230, 40, 260, Math.PI * 0.72, Math.PI * 1.22); x.stroke();
  x.restore();

  // the brand and the kind of challenge
  const bx = P + 18, by = 62;
  const g = x.createRadialGradient(bx - 6, by - 6, 2, bx, by, 18); g.addColorStop(0, "#ff6b6b"); g.addColorStop(0.5, "#c8102e"); g.addColorStop(1, "#6d0715");
  x.fillStyle = g; x.beginPath(); x.arc(bx, by, 18, 0, Math.PI * 2); x.fill();
  x.save(); x.strokeStyle = "rgba(255,240,220,.9)"; x.lineWidth = 1.6; x.setLineDash([3, 3]);
  x.beginPath(); x.moveTo(bx - 9, by + 15); x.lineTo(bx + 1, by - 16); x.stroke(); x.beginPath(); x.moveTo(bx - 3, by + 17); x.lineTo(bx + 7, by - 14); x.stroke(); x.restore();
  x.save(); x.font = CH_FONT(800, 17); x.fillStyle = "#1b1f24"; x.textAlign = "left"; x.textBaseline = "middle";
  if ("letterSpacing" in x) x.letterSpacing = "3px";
  x.fillText((share.game_name || "The World of Cricket").toUpperCase(), bx + 32, by + 1); x.restore();
  const tag = card.daily ? `DAILY CHALLENGE · ${new Date(card.daily + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).toUpperCase()}` : "CHALLENGE";
  x.font = CH_FONT(700, 14); const tw = x.measureText(tag).width + 32;
  rr(W - P - tw, by - 17, tw, 34, 17); x.strokeStyle = "#1b1f24"; x.lineWidth = 2; x.stroke();
  text(tag, W - P - tw / 2, by + 5, CH_FONT(700, 14), "#1b1f24", "center");

  // the challenge
  const tpx = size(card.title, 800, 52, 36, W - 2 * P);
  text(card.title, P, 160, CH_FONT(800, tpx), "#0f172a");
  text(fit(card.subtitle || "", CH_FONT(500, 21), W - 2 * P), P, 196, CH_FONT(500, 21), "#64748b");

  // the result card
  const cy = 226, ch = 176;
  x.save(); x.shadowColor = "rgba(15,23,42,.10)"; x.shadowBlur = 30; x.shadowOffsetY = 10;
  rr(P, cy, W - 2 * P, ch, 22); x.fillStyle = "#ffffff"; x.fill(); x.restore();
  rr(P, cy, W - 2 * P, ch, 22); x.strokeStyle = "#ebe5d9"; x.lineWidth = 1.5; x.stroke();
  x.font = CH_FONT(800, 16); const pw = x.measureText(word).width + 30;
  rr(P + 32, cy + 30, pw, 32, 16); x.fillStyle = wash; x.fill();
  text(word, P + 32 + pw / 2, cy + 52, CH_FONT(800, 16), tone, "center");
  text(`as ${card.side}`, P + 32 + pw + 14, cy + 52, CH_FONT(600, 19), "#475569");
  const starsW = 3 * 62;
  const rpx = size(card.result, 800, 44, 30, W - 2 * P - 64 - starsW - 30);
  text(card.result, P + 32, cy + 112, CH_FONT(800, rpx), "#0f172a");
  if (card.line) text(fit(card.line, CH_FONT(500, 20), W - 2 * P - 64 - starsW - 30), P + 32, cy + 148, CH_FONT(500, 20), "#475569");
  for (let i = 0; i < card.max_stars; i++) star(W - P - 40 - (card.max_stars - 1 - i) * 62, cy + 86, 27, i < card.stars ? "#f5b301" : "#e7e1d4");
  text(`${card.stars} of ${card.max_stars} stars`, W - P - 40 - (card.max_stars - 1) * 31, cy + 140, CH_FONT(700, 15), "#94a3b8", "center");

  // the innings: a chip each, then the attempt's best players
  const inns = card.innings || [];
  let cx = P, sy = 430;
  inns.forEach(c => {
    const t = `${c.team} ${score(c)}`;
    x.font = CH_FONT(700, 17); const w = x.measureText(t).width + 28;
    if (cx + w > W - P) return;
    rr(cx, sy, w, 36, 18);
    x.fillStyle = c.played ? "#0f172a" : "#ece7dc"; x.fill();
    text(t, cx + w / 2, sy + 24, CH_FONT(700, 17), c.played ? "#ffffff" : "#334155", "center");
    cx += w + 10;
  });
  const shown = inns.filter(c => c.played).slice(-2), colW = (W - 2 * P) / 2;
  shown.forEach((c, k) => {
    const X = P + k * colW, y0 = 506;
    text(`${c.team} ${score(c)}`, X, y0, CH_FONT(800, 20), "#0f172a");
    const bat = (c.bat || []).map(b => `${b[0]} ${b[1]}${b[3] ? "*" : ""}${b[2] != null ? ` (${b[2]})` : ""}`).join("   ·   ");
    const bowl = (c.bowl || []).filter(b => b[1] > 0).map(b => `${b[0]} ${b[1]}/${b[2]}`).join("   ·   ");
    if (bat) text(fit(bat, CH_FONT(500, 18), colW - 24), X, y0 + 32, CH_FONT(500, 18), "#334155");
    if (bowl) text(fit(bowl, CH_FONT(500, 18), colW - 24), X, y0 + 60, CH_FONT(500, 18), "#64748b");
  });

  // where to get it
  x.fillStyle = "#e6dfd1"; x.fillRect(P, 598, W - 2 * P, 1.5);
  const link = share.link_text || (share.download_url || "").replace(/^https?:\/\//, "");
  let room = W - 2 * P;
  if (link) {
    const lead = (share.call || "Get the game") + "  →";
    x.font = CH_FONT(600, 13); const lw = x.measureText(lead).width;
    x.font = CH_FONT(800, 19); const uw = x.measureText(link).width;
    const bw = Math.max(lw, uw) + 44, bxx = W - P - bw;
    rr(bxx, 612, bw, 54, 14); x.fillStyle = "#0f172a"; x.fill();
    text(lead, bxx + 22, 632, CH_FONT(600, 13), "#cbd5e1");
    text(link, bxx + 22, 655, CH_FONT(800, 19), "#ffd000");
    room = bxx - P - 24;
  }
  text(fit(share.tagline || "Rewrite cricket history.", CH_FONT(600, 19), room), P, 644, CH_FONT(600, 19), "#334155");
  return cv;
}
function chShareText(card, share) {
  const stars = "★".repeat(card.stars) + "☆".repeat(Math.max(0, card.max_stars - card.stars));
  const tags = (share.hashtags || []).map(h => "#" + h).join(" ");
  const day = card.daily ? new Date(card.daily + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : "";
  const head = `${share.game_name || "The World of Cricket"} ${day ? `daily challenge, ${day}` : "challenge"}: ${card.title}`;
  return `${head}\nI captained ${card.side}. ${String(card.result || "").replace(/\.$/, "")}. ${stars}\n${share.call || "Get the game"}${tags ? "\n" + tags : ""}`;
}
// the web version's footer for the card and the post: what the challenge is and where to play it, said plainly
const CH_WEB_SHARE = {
  tagline: "Daily challenge: take over a real match and try to change the result.",
  call: "Play the daily challenge",
};
async function chShare(card) {
  if (!card) return toast("Nothing to share yet.");
  const base = (LV.d && LV.d.challenge && LV.d.challenge.share) || (CHD && CHD.share) || {};
  const share = WEB ? Object.assign({}, base, CH_WEB_SHARE, { download_url: location.origin + "/", link_text: location.host }) : base;
  const cv = chCanvas(card, share), png = cv.toDataURL("image/png"), url = share.download_url || "";
  const blob = await new Promise(r => cv.toBlob(r, "image/png"));
  const name = `world-of-cricket-${(card.title || "result").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")}.png`;
  const file = blob && typeof File !== "undefined" ? new File([blob], name, { type: "image/png" }) : null;
  const msg = chShareText(card, share), full = url ? `${msg}\n${url}` : msg;
  const canNative = !!(navigator.share && file && navigator.canShare && navigator.canShare({ files: [file] }));
  const enc = encodeURIComponent;
  const social = url ? [
    ["X", `https://x.com/intent/post?text=${enc(msg)}&url=${enc(url)}`],
    ["WhatsApp", `https://wa.me/?text=${enc(full)}`],
    ["Facebook", `https://www.facebook.com/sharer/sharer.php?u=${enc(url)}`],
    ["Reddit", `https://www.reddit.com/submit?url=${enc(url)}&title=${enc(`${card.title}: ${card.result}`)}`],
  ] : [];
  modal(`<h2 style="margin:0 0 4px">Share your result</h2>
    <div class="sub2" style="margin-bottom:12px">${url ? `Every share links to <a href="${esc(url)}" target="_blank" rel="noopener">${esc(share.link_text || url)}</a>. Attach the image where you post it.` : "Save the image and post it anywhere."}</div>
    <img src="${png}" alt="Result card" class="chShot">
    <div class="shareRow">
      ${canNative ? `<button class="go" id="chNative">Share…</button>` : ""}
      ${social.map(([n, u]) => `<a class="shareBtn" href="${esc(u)}" target="_blank" rel="noopener">${n}</a>`).join("")}
    </div>
    <div class="shareRow">
      <button class="go" id="chCopyImg">${url ? "Copy image with link" : "Copy image"}</button>
      <a class="shareBtn" href="${png}" download="${esc(name)}">Save image</a>
      ${url ? `<button class="ghost" id="chCopyLink">Copy link</button>` : ""}
      <button class="ghost" id="chCopyTxt">Copy text</button>
    </div>`);
  if (canNative) $("#chNative").onclick = async () => {
    try { await navigator.share({ files: [file], title: card.title, text: msg, url: url || undefined }); }
    catch (e) { if (e && e.name !== "AbortError") toast("Couldn't open sharing here: use the buttons below."); }
  };
  // the image wrapped in its link (rich editors: email, docs), the image alone (image-only apps) and the text with the
  // link (chat apps): each app pastes the richest form it understands
  $("#chCopyImg").onclick = async () => {
    const html = url ? `<a href="${esc(url)}"><img src="${png}" width="600" alt="${esc(`${card.title}: ${card.result}`)}"></a><br>`
      + `<a href="${esc(url)}">${esc(share.call || "Get the game")}: ${esc(share.link_text || url)}</a>` : null;
    const items = { "image/png": blob };
    if (html) Object.assign(items, { "text/html": new Blob([html], { type: "text/html" }), "text/plain": new Blob([full], { type: "text/plain" }) });
    try {
      await navigator.clipboard.write([new ClipboardItem(items)]);
      toast(url ? "Copied. In email and documents the image links to the game; in chats the link comes with it." : "Image copied.");
    } catch (e) {
      try { await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]); toast("Image copied (without the link): add the link when you post."); }
      catch (e2) { toast("Couldn't copy here: save the image instead."); }
    }
  };
  if ($("#chCopyLink")) $("#chCopyLink").onclick = async () => { try { await navigator.clipboard.writeText(url); toast("Link copied."); } catch (e) { toast("Couldn't copy."); } };
  $("#chCopyTxt").onclick = async () => { try { await navigator.clipboard.writeText(full); toast("Text copied."); } catch (e) { toast("Couldn't copy."); } };
}

// ═══ TOURS: a short guided tour the first time a player reaches each part of the game ══════════════════════
// Each step points at an element (skipped if it is not on screen) or, without one, sits in the middle. A tour runs
// once (localStorage cm.tour.<name>); Settings > "Show the tours again" clears them.
const TOURS = {
  web: [
    { title: "Welcome to The World of Cricket", text: "Every day there's a new challenge: a real match, taken up at the moment it turned. You're the captain, and your job is to change how it ended." },
    { el: "#chBody .chToday .chSides", title: "Pick your side", text: "Choose the side you'll captain. Every attempt is a fresh match with new weather and new luck, so you can try again as often as you like." },
    { el: "#chBody .chStats", title: "Your record", text: "Your wins, stars and daily streak are kept in this browser. Win each day's challenge to build your streak." },
    { el: "#lnGetGame", title: "The full game", text: "The World of Cricket is also a full cricket management game, free for Windows. You can run any side in world cricket for a whole career and captain its matches the way you do here." },
  ],
  launcher: [
    { title: "Welcome to The World of Cricket", text: "A cricket world that plays itself, one day at a time. Take charge of any side for a whole career, or jump into a real match and change how it ended. Here's a quick look around." },
    { el: "#startTabs [data-t=challenges]", title: "Daily challenge", text: "A real match every day, taken up at the moment it turned. Captain a side and try to rewrite history. Every attempt is a fresh match, your results and stars are kept, and you can share a result card." },
    { el: "#startTabs [data-t=new]", title: "New game", text: "Start a career with any national side, franchise or domestic club. The preview shows how strong they are, their money, their history and how hard the job will be." },
    { el: "#startTabs [data-t=saves]", title: "Load game", text: "Your saved careers. The game saves itself as you play; you can keep several careers going." },
    { el: "#startTabs [data-t=settings]", title: "Settings", text: "Light or dark screens, where your saves and files are kept, the game's version, and these tours again." },
    { el: "#bugLink", title: "Report a bug or idea", text: "This is a beta. If something looks wrong, or you have an idea, tell us here: the report is saved as a file for you to send." },
  ],
  game: [
    { title: "Your first day in charge", text: "The world moves one day at a time. Every other team is run by the AI, and the game stops whenever you're needed." },
    { el: "#advanceBtn", title: "Continue", text: "Plays on until something needs you: a match day, a squad to pick, an offer to answer. Next day plays a single day." },
    { el: "#teamCard", title: "Your team", text: "Your club's home: what's coming up, recent results and the news that matters." },
    { el: "#menu [data-nav=squad]", title: "Squad", text: "Pick the XI and batting order for each format and see every player's ratings and record. On match day you can play the match yourself as captain." },
    { el: "#menu [data-nav=training]", title: "Training", text: "Choose what each player works on: a skill, a format, or the batting position he's learning." },
    { el: "#menu [data-nav=inbox]", title: "Inbox", text: "Results, injuries, offers and players who want a word. The number shows what's new." },
    { el: "#menu [data-nav=board]", title: "Organisation", text: "Your board and its objectives, the money, contracts, retentions, the player market, your domestic game and your stadium. The board judges you on its objectives." },
    { el: "#menu [data-nav=scouting]", title: "The world", text: "Scouting finds players. Stats, Results, Competitions, Rankings and the Calendar cover every match being played around the world." },
    { el: ".lensBox", title: "Ratings or stats", text: "Choose what the rating chips show everywhere: ability, ability with form, form, prime, or Stats only, to judge players on their numbers alone." },
    { el: "#bugLinkGame", title: "Report a bug", text: "Something not right? Report it here. You can include your save, which helps with bugs deep into a career." },
  ],
  match: [
    { title: "You're the captain", text: "Every call for your side is yours: who bowls, the field, who comes in, how hard each batter goes. Nothing happens until you play." },
    { el: "#lvCtl", title: "Playing the match", text: "Next ball (Space) or End of over (O) plays it out ball by ball; Simulate over (S) lands it at once. Both stop at a wicket. Autoplay (A) lets the AI make your calls for a while." },
    { el: "#lvCrease", title: "At the crease", text: "When you bat, set each batter's aggression from 1 to 10. The figures show what each level is likely to bring against this bowler and field, and the meter shows how set he is." },
    { el: "#lvBowler", title: "Bowling", text: "When you bowl, choose the bowler for each over, keep an eye on his stamina, and set a field for him (or for one batter)." },
    { el: "#lvTabs", title: "Scorecards and charts", text: "Scorecards, the worm, partnerships, spells, matchups and every ball, as the match goes." },
    { el: "#lvCtl [data-lmenu]", title: "Match centre", text: "The pitch, the weather, the toss and the full scorecard. You can report a bug from there too." },
  ],
};
const TOUR = { name: null, i: 0, steps: [] };
const tourSeen = n => { try { return localStorage.getItem(`cm.tour.${n}`) === "1"; } catch (e) { return true; } };
const tourMark = n => { try { localStorage.setItem(`cm.tour.${n}`, "1"); } catch (e) { /* ignore */ } };
function tourVisible(sel) {
  const el = sel && $(sel);
  if (!el) return null;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0 ? el : null;
}
function tour(name, force = false) {
  if (TOUR.name || (!force && tourSeen(name))) return;
  const steps = TOURS[name].filter(s => !s.el || tourVisible(s.el));
  if (!steps.length) return;
  Object.assign(TOUR, { name, i: 0, steps });
  let el = $("#tour");
  if (!el) {
    el = document.createElement("div"); el.id = "tour";
    el.innerHTML = `<div class="tourShade"></div><div class="tourSpot"></div><div class="tourCard" role="dialog" aria-live="polite"></div>`;
    document.body.appendChild(el);
    el.onclick = e => {
      const b = e.target.closest("[data-tour]");
      if (!b) return;
      const k = b.dataset.tour;
      if (k === "next") TOUR.i < TOUR.steps.length - 1 ? (TOUR.i++, tourDraw()) : tourEnd();
      else if (k === "back") { TOUR.i = Math.max(0, TOUR.i - 1); tourDraw(); }
      else tourEnd();
    };
    addEventListener("resize", () => TOUR.name && tourDraw());
    document.addEventListener("keydown", e => {
      if (!TOUR.name) return;
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); tourEnd(); }
      else if (e.key === "Enter" || e.key === "ArrowRight") { e.preventDefault(); e.stopPropagation(); $("#tour [data-tour=next]").click(); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); e.stopPropagation(); $("#tour [data-tour=back]").click(); }
    }, true);
  }
  el.classList.remove("hidden");
  tourDraw();
}
function tourDraw() {
  const s = TOUR.steps[TOUR.i], el = s.el && tourVisible(s.el), spot = $("#tour .tourSpot"), card = $("#tour .tourCard");
  const last = TOUR.i === TOUR.steps.length - 1;
  card.innerHTML = `<div class="tourStep">${TOUR.i + 1} of ${TOUR.steps.length}</div><h3>${esc(s.title)}</h3><p>${esc(s.text)}</p>
    <div class="tourBtns"><button class="ghost sm" data-tour="skip">${last ? "Close" : "Skip the tour"}</button><span></span>
      ${TOUR.i ? `<button class="ghost" data-tour="back">Back</button>` : ""}<button class="go" data-tour="next">${last ? "Done" : "Next"}</button></div>`;
  $("#tour .tourShade").classList.toggle("on", !el);
  if (!el) {
    spot.classList.add("hidden");
    Object.assign(card.style, { left: "50%", top: "50%", transform: "translate(-50%, -50%)" });
    return;
  }
  el.scrollIntoView({ block: "nearest" });
  const r = el.getBoundingClientRect(), pad = 6;
  spot.classList.remove("hidden");
  Object.assign(spot.style, { left: `${r.left - pad}px`, top: `${r.top - pad}px`, width: `${r.width + 2 * pad}px`, height: `${r.height + 2 * pad}px` });
  const cw = Math.min(360, innerWidth - 24), ch = card.offsetHeight || 180;
  let left = r.right + 16, top = r.top;                        // to its right, else below, else above
  if (left + cw > innerWidth - 12) { left = Math.min(Math.max(12, r.left), innerWidth - cw - 12); top = r.bottom + 14; }
  if (top + ch > innerHeight - 12) top = Math.max(12, r.top - ch - 14);
  Object.assign(card.style, { left: `${left}px`, top: `${Math.max(12, top)}px`, transform: "none" });
}
function tourEnd() {
  if (TOUR.name) tourMark(TOUR.name);
  TOUR.name = null;
  const el = $("#tour"); if (el) el.classList.add("hidden");
}
function tourReset() { Object.keys(TOURS).forEach(n => { try { localStorage.removeItem(`cm.tour.${n}`); } catch (e) { /* ignore */ } }); }

// ═══ SUPPORT: bug reports and ideas, about the game, the update notice (webapp/support.py) ═════════════════
async function openReport() {
  const about = await api("/api/about").catch(() => ({}));
  const inMatch = !!(LV.fid && LV.d);
  modal(`<h2 style="margin:0 0 4px">Report a bug or share an idea</h2>
    <div class="sub2">${WEB ? "Your report goes straight to the developer." : "The report is saved on this computer as a zip file. Nothing is sent until you send it."}</div>
    <div class="rpForm">
      ${seg("rpKind", [["bug", "Something went wrong"], ["idea", "An idea or suggestion"]], "bug")}
      <label>What happened? <textarea id="rpText" rows="5" placeholder="What you saw, and what you expected instead"></textarea></label>
      <label>How did you get there? <span class="sub2">(optional)</span><textarea id="rpSteps" rows="3" placeholder="The steps, if you remember them"></textarea></label>
      ${inMatch ? `<div class="sub2">The match you're in goes with it (its seed and your calls), so it can be played again exactly.</div>` : ""}
      ${about.has_game ? `<label class="rpCheck"><input type="checkbox" id="rpSave"> Include my saved game (makes the file much larger, but helps with bugs in a career)</label>` : ""}
      <div class="sub2">${WEB ? "Also included: the game's version, your browser, the screen you're on and recent errors." : "Also included: the game's version, your system, the screen you're on, recent errors and the game's log (folder names have your user folder hidden)."}</div>
      <div class="choiceBtns"><button class="go" id="rpSend">${WEB ? "Send the report" : "Save the report"}</button><button class="ghost" id="rpCancel">Cancel</button></div>
    </div>`);
  let kind = "bug";
  bindSeg("rpKind", v => { kind = v; });
  $("#rpCancel").onclick = closeModal;
  $("#rpSend").onclick = async () => {
    const text = $("#rpText").value.trim();
    if (!text) { toast("Say what happened first."); return $("#rpText").focus(); }
    $("#rpSend").disabled = true; $("#rpSend").textContent = WEB ? "Sending…" : "Saving…";
    const context = { view: location.hash, screen: `${innerWidth}x${innerHeight}`, ua: navigator.userAgent,
      live: inMatch ? { fid: LV.fid, pos: LV.d.pos, current: LV.d.current, mode: LV.d.mode, done: LV.d.done, error: LV.d.error,
        challenge: LV.d.challenge ? LV.d.challenge.id : null } : null, launcher: !$("#start").classList.contains("hidden") ? START.tab : null };
    try {
      const r = await api("/api/report", { kind, text, steps: $("#rpSteps").value, include_save: !!($("#rpSave") && $("#rpSave").checked), context, errors: ERRS });
      reportSaved(r, text);
    } catch (e) { toast(`<b>Couldn't ${WEB ? "send" : "save"} the report:</b> ${esc(e.message)}`); $("#rpSend").disabled = false; $("#rpSend").textContent = WEB ? "Send the report" : "Save the report"; }
  };
}
function reportSaved(r, text) {
  if (r.web) {
    modal(`<h2 style="margin:0 0 6px">Report sent, thank you</h2><p>It has gone to the developer${LV.fid ? ", with the match you're in" : ""}.</p>
      <div class="choiceBtns"><button class="go" id="rpClose">Close</button></div>`);
    $("#rpClose").onclick = closeModal;
    return;
  }
  const sp = r.support || {}, size = r.size >= 1e6 ? `${(r.size / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(r.size / 1e3))} KB`;
  const mail = sp.email ? `mailto:${encodeURIComponent(sp.email)}?subject=${encodeURIComponent(r.summary)}&body=${encodeURIComponent(`${text}\n\n(The report file is attached: ${r.name})`)}` : null;
  modal(`<h2 style="margin:0 0 6px">Report saved, thank you</h2>
    <div class="rpDone"><div class="sub2">File (${size})</div><code>${esc(r.path)}</code></div>
    <p>${sp.email || sp.issues_url ? `Send it ${sp.email ? `by email to <b>${esc(sp.email)}</b>` : ""}${sp.email && sp.issues_url ? " or " : ""}${sp.issues_url ? "on the issues page" : ""}, with the file attached.`
      : "Send the file to whoever gave you the game."}</p>
    <div class="choiceBtns"><button class="go" id="rpOpen">Show the file</button>
      ${mail ? `<a class="btnGo" href="${mail}">Write the email</a>` : ""}${sp.issues_url ? `<a class="btnGo" href="${esc(sp.issues_url)}" target="_blank" rel="noopener">Open the issues page</a>` : ""}
      <button class="ghost" id="rpCopy">Copy a summary</button><button class="ghost" id="rpClose">Close</button></div>`);
  $("#rpOpen").onclick = () => api("/api/report/open", { name: r.name }).catch(e => toast(esc(e.message)));
  $("#rpCopy").onclick = async () => { try { await navigator.clipboard.writeText(`${r.summary}\n\n${text}\n\nReport file: ${r.name}`); toast("Copied."); } catch (e) { toast("Couldn't copy."); } };
  $("#rpClose").onclick = closeModal;
}
async function drawAbout() {
  const box = $("#aboutBox");
  if (!box) return;
  try {
    const a = await fresh("/api/about"), sp = a.support || {};
    if (a.web) {
      const dl = WEB_SHARE.download_url;
      box.innerHTML = `<div class="lnSetting"><div><b>The World of Cricket · ${esc(a.version)}</b><div class="sub2">Daily challenges in your browser. Your history and streak are kept in this browser.</div></div>
          <button class="go" id="aboutBug">Report a bug or idea</button></div>
        ${dl ? `<div class="lnSetting"><div><b>The full game</b><div class="sub2">A free cricket management game for Windows, in which you run any side in world cricket for a whole career. Download it at <a href="${esc(dl)}" target="_blank" rel="noopener">${esc(WEB_SHARE.link_text || dl)}</a>.</div></div></div>` : ""}
        ${sp.email ? `<div class="lnSetting"><div><b>Support</b><div class="sub2">Email: ${esc(sp.email)}</div></div></div>` : ""}
        <div class="lnSetting"><div><b>Credits</b>${(a.credits || []).map(c => `<div class="sub2">${esc(c)}</div>`).join("")}</div></div>`;
      $("#aboutBug").onclick = openReport;
      return;
    }
    box.innerHTML = `<div class="lnSetting"><div><b>The World of Cricket · ${esc(a.version)}</b><div class="sub2">${esc(a.system.platform)}${a.system.packaged ? "" : " · running from source"}</div></div>
        <button class="go" id="aboutBug">Report a bug or idea</button></div>
      <div class="lnSetting"><div><b>Your files</b><div class="sub2">Saves and challenge history: <code>${esc(a.saves)}</code><br>Log: <code>${esc(a.logs)}</code><br>Bug reports: <code>${esc(a.reports)}</code></div></div></div>
      ${sp.email || sp.issues_url ? `<div class="lnSetting"><div><b>Support</b><div class="sub2">${sp.email ? `Email: ${esc(sp.email)}` : ""}${sp.email && sp.issues_url ? " · " : ""}${sp.issues_url ? `<a href="${esc(sp.issues_url)}" target="_blank" rel="noopener">Issues page</a>` : ""}</div></div></div>` : ""}
      <div class="lnSetting"><div><b>Credits</b>${(a.credits || []).map(c => `<div class="sub2">${esc(c)}</div>`).join("")}</div></div>`;
    $("#aboutBug").onclick = openReport;
  } catch (e) { box.innerHTML = ""; }
}
async function drawUpdate() {
  const el = $("#lnUpdate");
  if (!el) return;
  try {
    const u = await api("/api/update");
    if (!u.available) return el.classList.add("hidden");
    el.classList.remove("hidden");
    el.innerHTML = `<b>${esc(u.available.version)} is out</b>${u.available.notes ? `<div class="sub2">${esc(u.available.notes)}</div>` : ""}
      ${u.available.url ? `<a href="${esc(u.available.url)}" target="_blank" rel="noopener">Download it</a>` : ""}<div class="sub2">You have ${esc(u.current)}. Your saves carry over.</div>`;
  } catch (e) { el.classList.add("hidden"); }
}

boot();
