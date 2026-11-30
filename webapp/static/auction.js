"use strict";
// The auction room (Market > Room). The manager's XI is in the middle of it: his squad as an XI in batting order, the
// gaps it still has, where the player on the block would go. The block plays the bidding out bid by bid: the server
// sends the AI teams' bids from here as a tape and the room plays it; his bid cuts in (the bids he has watched stand,
// then his), then the hammer: going once, going twice, sold. Every other team is on the right (click one for its squad,
// XI and gaps), the sets and the unsold players below. Drafts keep the pick screen in org.js. Loaded after org.js.

const AU = { d: null, S: null, play: null, busy: false, tk: null, xi: null, xiT: null, pick: null, keys: false, paused: false, held: null };
// bid: ms between bids; a long bidding war quickens to no faster than min, aiming at about total for the lot; the last
// few bids always come at the bid pace
const SPEEDS = {
  slow: { bid: 1500, min: 900, total: 45000, going: 1300, sold: 2600 },
  normal: { bid: 950, min: 500, total: 26000, going: 950, sold: 1900 },
  fast: { bid: 480, min: 220, total: 11000, going: 550, sold: 1100 },
  instant: { bid: 0, min: 0, total: 0, going: 110, sold: 600 },
};
const spd = () => SPEEDS[(UI.prefs || {}).auSpeed] || SPEEDS.normal;
const GAP = { bat: "batter", keeper: "keeper", pace: "quick", spin: "spinner", open: "open place" };
const SET_ROLE_S = { BA: "batters", AL: "all-rounders", WK: "wicketkeepers", FA: "fast bowlers", SP: "spinners" };
function setLabel(c) {
  if (!c) return "";
  if (/^ACC\d*$/.test(c)) return `Accelerated round${c.length > 3 ? " " + c.slice(3) : ""}`;
  if (c === "ACC") return "Accelerated round";
  if (c === "R2") return "Second round";
  if (/^M\d+$/.test(c)) return `Marquee set ${c.slice(1)}`;
  const m = c.match(/^([CU])-(OS|IN)-([A-Z]{2})(\d+)$/);
  if (!m) return c;
  return `${m[1] === "C" ? "Capped" : "Uncapped"} ${m[2] === "OS" ? "overseas" : "home"} ${SET_ROLE_S[m[3]] || ""} ${m[4]}`;
}
const tname = t => ((AU.d && AU.d.books.find(b => b.team === t)) || {}).name || t || "";
const tb = (t, size = "sm") => t ? badge(t, tname(t), size) : "";
const roleKey = x => x.keeper && !(x.bowl_r >= 50 && x.bowl_r > x.bat) ? "wk"
  : (x.bowl === "pace" || x.bowl === "spin") && x.bat >= 50 && x.bowl_r >= 50 && Math.abs(x.bat - x.bowl_r) <= 15 ? "ar"
  : (x.bowl === "pace" || x.bowl === "spin") && x.bowl_r >= x.bat - 5 ? x.bowl : "bat";
const ROLE_CHIP = { wk: "WK", ar: "AR", pace: "PACE", spin: "SPIN", bat: "BAT" };
const mono = nm => esc(String(nm || "?").split(/\s+/).filter(Boolean).map(w => w[0]).slice(0, 2).join("").toUpperCase());

async function auctionView(_, tk) {
  const S = vstate("room", { q: "", tab: "sets", set: null });
  const d = (await api("/api/org/room")).room;
  if (stale(tk)) return;
  crumbs([["Market", "market"], "Auction room"]);
  if (!d) { $("#view").innerHTML = `<section class="panel pad"><div class="empty">No market room is open.</div></section>`; return; }
  if (d.kind !== "auction") return drawRoom(d, S);
  AU.S = S; AU.tk = tk; AU.xi = null;
  auDraw(d);
}

// ── layout ──────────────────────────────────────────────────────────────────────────────────────────────────
function auDraw(d) {
  auStop();
  if (d.lots === undefined && AU.d) d.lots = AU.d.lots;
  AU.d = d;
  ST.room = d.status === "live" ? d.id : null; orgHeader();
  INR_PER_USD = d.rate || INR_PER_USD;
  if (!AU.xi || !d.xi_mine) AU.xi = (d.xi || []).map(s => ({ id: s.id || null, gap: s.gap || null }));
  const me = d.books.find(b => b.team === d.team) || {};
  const R_ = d.rules, c = d.cur;
  const where = c ? `${c.set ? esc(setLabel(c.set)) + " · " : ""}lot ${c.lot_no}` : d.nominate ? `Nominations · round ${d.nominate.round}` : d.status === "live" ? "" : "Closed";
  $("#view").innerHTML = `<div class="au">
    <div class="auTop panel">
      <div class="auTitle"><h1>${esc(d.league_name)} ${d.mega ? "mega " : ""}auction</h1>
        <div class="sub">${where}${d.phase !== "main" ? ` · <b>${d.phase === "accelerated" ? `accelerated round ${d.round} of ${d.rounds}` : "second round"}</b>` : ""} · ${d.remaining} lots left</div></div>
      <div class="auMoney">
        <div class="kpi"><div class="k">Purse</div><div class="v">${money(me.purse)}</div><div class="purseBar"><i style="width:${Math.max(0, Math.min(100, 100 * me.purse / me.cap))}%"></i></div></div>
        <div class="kpi"><div class="k">Squad</div><div class="v">${me.count}<small>/${R_.squad_max}</small></div><div class="sub2">min ${R_.squad_min}</div></div>
        <div class="kpi"><div class="k">Overseas</div><div class="v">${me.overseas}<small>/${R_.overseas_squad}</small></div><div class="sub2">${R_.overseas_xi} in an XI</div></div>
        <div class="kpi"><div class="k">Max bid</div><div class="v">${money(me.max_bid)}</div></div>
        ${d.mega ? `<div class="kpi"><div class="k">RTM cards</div><div class="v">${me.rtm || 0}</div></div>` : ""}
      </div>
      <div class="auCtl">${curToggle()}
        <button class="sm ${AU.paused ? "go" : "ghost"}" id="auPause" title="Esc: pause or resume the bidding">${AU.paused ? "Resume" : "Pause"}</button>
        <div class="seg" id="auSpeed" title="How fast the bidding plays">${["slow", "normal", "fast", "instant"].map(k =>
          `<button data-v="${k}" class="${((UI.prefs || {}).auSpeed || "normal") === k ? "on" : ""}">${k[0].toUpperCase() + k.slice(1)}</button>`).join("")}</div></div>
    </div>
    <div class="auMain">
      <section class="panel auXI" id="auXI"></section>
      <section class="panel auStage" id="auStage"></section>
      <section class="panel auTeams" id="auTeams"></section>
    </div>
    <section class="panel auSets" id="auSets"></section>
  </div>`;
  auXI(); auTeams(); auSets(); auStage();
  bindCur(() => auDraw(AU.d));
  bindSeg("auSpeed", v => { UI.prefs = Object.assign({}, UI.prefs || {}, { auSpeed: v }); saveUI(); if (AU.play && AU.play.timer) auTick(); });
  $("#auPause").onclick = auTogglePause;
  auKeys();
}

// ── the XI ──────────────────────────────────────────────────────────────────────────────────────────────────
function auXI() {
  const el = $("#auXI"); if (!el) return;
  const d = AU.d, sq = d.squad || [], by = Object.fromEntries(sq.map(x => [x.id, x]));
  const slots = AU.xi, inXi = new Set(slots.map(s => s.id).filter(Boolean));
  const bench = sq.filter(x => !inXi.has(x.id)).sort((a, b) => Math.max(b.bat, b.bowl_r) - Math.max(a.bat, a.bowl_r));
  const fit = d.cur && d.cur.fit, me = d.books.find(b => b.team === d.team) || {};
  let fitAt = -1;
  if (fit && fit.into) fitAt = slots.findIndex(s => s.id === fit.into);
  if (fit && fit.gap) fitAt = slots.findIndex(s => !s.id && (s.gap === fit.gap || s.gap === "open"));
  if (fit && fit.gap && fitAt < 0) fitAt = slots.findIndex(s => !s.id);
  const xs = slots.map(s => by[s.id]).filter(Boolean);
  const bowlers = xs.filter(p => TIER_N[p.tier] >= 2), pace = bowlers.filter(p => p.bowl === "pace").length, spin = bowlers.filter(p => p.bowl === "spin").length;
  const avg = a => a.length ? Math.round(a.reduce((x, y) => x + y, 0) / a.length) : null;
  const top6 = avg(xs.slice().sort((a, b) => b.bat - a.bat).slice(0, 6).map(p => p.bat));
  const attack = avg(xs.slice().sort((a, b) => b.bowl_r - a.bowl_r).slice(0, 5).map(p => p.bowl_r));
  const os = xs.filter(p => p.overseas).length, osMax = d.rules.overseas_xi, hasK = xs.some(p => p.keeper);
  const gaps = slots.filter(s => !s.id).length;
  el.innerHTML = `<div class="ph">Your XI <span class="chip ${me.rank === 1 ? "acc" : ""}" title="Your best XI against the other teams' (points above a replacement player; gaps count at replacement level)">#${me.rank || "–"} of ${d.books.length} · ${me.xi != null ? me.xi.toFixed(1) : "–"} pts</span>
      <button class="sm ghost" id="xiBest" style="margin-left:auto" title="Your scouts' best XI from the squad">${d.xi_mine ? "Scouts' XI" : "Scouts' pick"}</button></div>
    <div class="auBal">
      <span class="chip ${gaps ? "bad" : "good"}">${11 - gaps}/11${gaps ? ` · ${gaps} gap${gaps > 1 ? "s" : ""}` : ""}</span>
      <span class="chip ${hasK ? "good" : "warn"}">${hasK ? "Keeper" : "No keeper"}</span>
      <span class="chip ${bowlers.length >= 5 ? "" : "warn"}">${bowlers.length} bowlers · ${pace} pace · ${spin} spin</span>
      <span class="chip ${os > osMax ? "bad" : ""}">${os}/${osMax} overseas</span>
      <span class="chip" title="Average batting rating of the best six">Top-6 bat ${R(top6)}</span><span class="chip" title="Average bowling rating of the best five">Attack ${R(attack)}</span>
      ${(me.lacks || []).length ? `<span class="chip warn" title="What the scouts' best XI still lacks">Needs: ${esc(me.lacks.join(", "))}</span>` : ""}</div>
    <ol class="auSlots" id="auSlots">${slots.map((s, i) => {
      const p = by[s.id];
      const here = i === fitAt ? `<span class="fitTag" title="Where ${esc(d.cur.name)} would go in your best XI">${esc(d.cur.name.split(" ").slice(-1)[0])} ${fit.gain > 0 ? "+" + fit.gain.toFixed(2) : ""}</span>` : "";
      if (!p) return `<li class="auSlot gap ${i === fitAt ? "fit" : ""} ${AU.pick === i ? "on" : ""}" data-slot="${i}"><span class="sn">${i + 1}</span>
        <span class="pl"><b>Gap</b><span class="sub2">${esc(GAP[s.gap] || "open place")} · click to fill</span></span>${here}</li>`;
      const k = roleKey(p);
      return `<li class="auSlot ${i === fitAt ? "fit" : ""} ${AU.pick === i ? "on" : ""}" data-slot="${i}" draggable="true"><span class="sn">${i + 1}</span>
        <span class="rc r-${k}">${ROLE_CHIP[k]}</span>
        <span class="pl"><span class="ln1"><a class="pname" data-player="${p.id}">${esc(p.name)}</a>${p.overseas ? `<span class="os" title="Overseas">OS</span>` : ""}${p.new ? `<span class="chip good sm">new</span>` : ""}</span>
          <span class="sub2">${recLine(p.rec) || esc(p.role)}</span></span>
        <span class="rs">${lensR(p.bat, p.bat_prime, p.bat_play)}${p.bowl_r >= 20 ? lensR(p.bowl_r, p.bowl_prime, p.bowl_play) : ""}</span>${here}
        <a class="x noNav" data-clear="${i}" title="Take him out of the XI">${icon("x")}</a></li>`;
    }).join("")}</ol>
    ${AU.pick != null ? auPicker(bench, AU.pick) : ""}
    <div class="ph sm" style="margin-top:12px">Bench <span class="sub2">${bench.length}${fit && !fit.into && !fit.gap && fit.cover ? ` · ${esc(d.cur.name)} would be cover (+${fit.gain.toFixed(2)})` : ""}</span></div>
    <div class="auBench" id="auBench">${bench.map(p => `<div class="auB" draggable="true" data-bench="${p.id}"><span class="rc r-${roleKey(p)}">${ROLE_CHIP[roleKey(p)]}</span>
      <a class="pname" data-player="${p.id}">${esc(p.name)}</a>${p.overseas ? `<span class="os">OS</span>` : ""}${p.new ? `<span class="chip good sm">new</span>` : ""}
      <span class="rs">${lensR(p.bat, p.bat_prime, p.bat_play)}${p.bowl_r >= 20 ? lensR(p.bowl_r, p.bowl_prime, p.bowl_play) : ""}</span></div>`).join("") || `<div class="empty">Nobody on the bench.</div>`}</div>`;
  const root = $("#auSlots");
  $$("[data-slot]", root).forEach(li => {
    const i = +li.dataset.slot;
    li.onclick = e => { if (e.target.closest("a,button")) return; AU.pick = AU.pick === i ? null : i; auXI(); };
    li.ondragstart = e => e.dataTransfer.setData("text/plain", "slot:" + i);
    li.ondragover = e => { e.preventDefault(); li.classList.add("over"); };
    li.ondragleave = () => li.classList.remove("over");
    li.ondrop = e => {
      e.preventDefault(); li.classList.remove("over");
      const [kind, v] = e.dataTransfer.getData("text/plain").split(":");
      if (kind === "slot") { const j = +v; if (j !== i) [slots[i].id, slots[j].id] = [slots[j].id, slots[i].id]; }
      else if (kind === "bench") auPlace(v, i);
      auXiSave();
    };
  });
  $$("[data-bench]", el).forEach(r => r.ondragstart = e => e.dataTransfer.setData("text/plain", "bench:" + r.dataset.bench));
  const bz = $("#auBench");
  bz.ondragover = e => e.preventDefault();
  bz.ondrop = e => { e.preventDefault(); const [kind, v] = e.dataTransfer.getData("text/plain").split(":"); if (kind === "slot") { slots[+v].id = null; auXiSave(); } };
  $$("[data-clear]", el).forEach(a => a.onclick = e => { e.preventDefault(); e.stopPropagation(); slots[+a.dataset.clear].id = null; auXiSave(); });
  $$("[data-place]", el).forEach(b => b.onclick = () => { auPlace(b.dataset.place, AU.pick); AU.pick = null; auXiSave(); });
  $("#xiBest").onclick = async () => {
    AU.xi = null;
    try { const r = await api("/api/org/room", { action: "xi", xi: null, lite: 1 }); r.room.lots = AU.d.lots; AU.d = Object.assign(AU.d, { xi: r.room.xi, xi_mine: false, books: r.room.books });
      AU.xi = r.room.xi.map(s => ({ id: s.id || null, gap: s.gap || null })); auXI(); } catch (e) { toast(esc(e.message)); }
  };
}
function auPicker(bench, i) {
  const s = AU.xi[i], bowl = ["pace", "spin"].includes(s.gap), key = p => s.gap === "keeper" ? (p.keeper ? 1000 : 0) + p.bat : bowl ? (p.bowl === s.gap ? 1000 : 0) + p.bowl_r : Math.max(p.bat, p.bowl_r);
  const rows = bench.slice().sort((a, b) => key(b) - key(a));
  return `<div class="auPick mini"><div class="sub2" style="margin-bottom:6px">No. ${i + 1}${s.id ? "" : ` · ${esc(GAP[s.gap] || "open place")}`}: pick from the bench</div>
    ${rows.map(p => `<button class="sm ghost" data-place="${p.id}"><span class="rc r-${roleKey(p)}">${ROLE_CHIP[roleKey(p)]}</span>${esc(p.name)} ${lensR(p.bat, p.bat_prime, p.bat_play)}${p.bowl_r >= 20 ? lensR(p.bowl_r, p.bowl_prime, p.bowl_play) : ""}</button>`).join("") || `<div class="empty">Nobody on the bench to bring in.</div>`}</div>`;
}
function auPlace(pid, i) {           // into place i; whoever was there takes his old place (or the bench)
  const j = AU.xi.findIndex(s => s.id === pid);
  if (j >= 0 && j !== i) AU.xi[j].id = AU.xi[i].id;
  AU.xi[i].id = pid;
}
function auXiSave() {                // saves itself: the XI he builds is kept in the room
  AU.d.xi_mine = true; auXI();
  clearTimeout(AU.xiT);
  AU.xiT = setTimeout(async () => {
    try { await fetch("/api/org/room", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "xi", xi: AU.xi.map(s => s.id), lite: 1 }) }); }
    catch (e) { toast("Your XI could not be saved: " + esc(e.message)); }
  }, 400);
}

// ── the other teams ─────────────────────────────────────────────────────────────────────────────────────────
function auTeams() {
  const el = $("#auTeams"); if (!el) return;
  const d = AU.d, P = AU.play;
  const inLot = new Set((d.cur ? d.cur.bids.map(b => b[0]) : []).concat(P ? P.tape.slice(0, P.k).map(b => b[0]) : []));
  const lead = P ? P.leader : d.cur && d.cur.leader;
  const rows = d.books.slice().sort((a, b) => (b.team === d.team) - (a.team === d.team) || a.name.localeCompare(b.name));
  el.innerHTML = `<div class="ph">Teams <span class="sub2">click for squad</span></div>${rows.map(b => `
    <div class="auTeam ${b.team === d.team ? "me" : ""} ${inLot.has(b.team) ? "in" : ""} ${lead === b.team ? "lead" : ""}" data-team="${b.team}">
      <span class="paddle">${tb(b.team, "md")}</span>
      <div class="tm"><div class="ln1"><b>${esc(b.name)}</b>${b.rank ? `<span class="chip sm" title="Best XI rank (points above a replacement player)">#${b.rank}</span>` : ""}</div>
        <div class="purseBar"><i style="width:${Math.max(0, Math.min(100, 100 * b.purse / b.cap))}%"></i></div>
        <div class="sub2">${money(b.purse)} · ${b.count}/${d.rules.squad_max} · ${b.overseas}/${d.rules.overseas_squad} os${d.mega ? ` · RTM ${b.rtm}` : ""}</div>
        ${(b.lacks || []).length ? `<div class="lacks">needs ${esc(b.lacks.join(", "))}</div>` : ""}</div></div>`).join("")}`;
  $$("[data-team]", el).forEach(r => r.onclick = e => { if (e.target.closest("a")) return; auTeamModal(r.dataset.team); });
}
async function auTeamModal(tid) {
  let t;
  try { t = (await api(`/api/org/room/team/${encodeURIComponent(tid)}`)).team; } catch (e) { return toast(esc(e.message)); }
  const by = Object.fromEntries(t.squad.map(x => [x.id, x]));
  const row = x => `<tr><td><span class="rc r-${roleKey(x)}">${ROLE_CHIP[roleKey(x)]}</span> <a class="pname" data-player="${x.id}">${esc(x.name)}</a>${x.overseas ? ` <span class="os">OS</span>` : ""}${x.new ? ` <span class="chip good sm">bought</span>` : ""}</td>
    <td class="sub2">${esc(x.role)}</td><td class="num">${num(x.age)}</td><td class="recCell">${recLine(x.rec) || `<span class="dash">–</span>`}</td><td class="num">${batR(x)}</td><td class="num">${bowlR(x)}</td><td class="num">${money(x.price)}</td></tr>`;
  modal(`<div class="auModal"><div class="ph">${tb(t.team, "lg")} <span>${esc(t.name)}</span></div>
    <div class="kpis"><div class="kpi"><div class="k">Purse</div><div class="v">${money(t.purse)}</div></div><div class="kpi"><div class="k">Squad</div><div class="v">${t.count}<small>/${t.rules.squad_max}</small></div></div>
      <div class="kpi"><div class="k">Overseas</div><div class="v">${t.overseas}<small>/${t.rules.overseas_squad}</small></div></div><div class="kpi"><div class="k">Max bid</div><div class="v">${money(t.max_bid)}</div></div>
      ${AU.d.mega ? `<div class="kpi"><div class="k">RTM</div><div class="v">${t.rtm}</div></div>` : ""}<div class="kpi"><div class="k">XI points</div><div class="v">${t.score != null ? t.score.toFixed(1) : "–"}</div></div></div>
    ${t.lacks.length ? `<p><span class="chip warn">Needs: ${esc(t.lacks.join(", "))}</span></p>` : `<p><span class="chip good">A full XI</span></p>`}
    <div><div class="ph sm">Best XI</div><ol class="auMiniXI">${t.xi.map(s => s.id && by[s.id] ? `<li><span class="rc r-${roleKey(by[s.id])}">${ROLE_CHIP[roleKey(by[s.id])]}</span> ${esc(by[s.id].name)} ${by[s.id].overseas ? `<span class="os">OS</span>` : ""}</li>`
      : `<li class="gap">Gap · ${esc(GAP[s.gap] || "open place")}</li>`).join("")}</ol></div>
    <div><div class="ph sm" style="margin-top:12px">Squad</div><div class="tableWrap" style="max-height:420px"><table class="t"><thead><tr><th>Player</th><th>Role</th><th class="num">Age</th><th>T20 record</th><th class="num">Bat</th><th class="num">Bowl</th><th class="num">Price</th></tr></thead>
      <tbody>${t.squad.slice().sort((a, b) => b.new - a.new || (b.price || 0) - (a.price || 0)).map(row).join("")}</tbody></table></div></div></div></div>`);
}

// ── the block ───────────────────────────────────────────────────────────────────────────────────────────────
function auStage() {
  const el = $("#auStage"); if (!el) return;
  const d = AU.d, c = d.cur;
  if (c && c.rtm) { el.innerHTML = auBlock(c) + `<div class="auRtm">${rtmPanel(d)}</div>`; return auBindRtm(); }
  if (c) { el.innerHTML = auBlock(c) + auControls(c); auBindControls(); return auPlay(); }
  if (d.nominate) return auNominate();
  const mine = d.mine || [];
  el.innerHTML = `<div class="auDone"><div class="hammer big">${icon("market")}</div><h2>${d.status === "live" ? "Waiting" : "The auction is over"}</h2>
    <p class="sub2">${d.status === "live" ? "" : "Your signings join the squad tomorrow. Continue to go on."}</p>
    <div class="kpis"><div class="kpi"><div class="k">Signed</div><div class="v">${mine.length}</div></div><div class="kpi"><div class="k">Spent</div><div class="v">${money(mine.reduce((a, x) => a + x.price, 0))}</div></div></div>
    ${mine.map(x => `<div class="sub2"><a class="pname" data-player="${x.id}">${esc(x.name)}</a> ${money(x.price)}</div>`).join("")}</div>`;
}
function auBlock(c) {
  const x = c.card || {}, d = AU.d, fit = c.fit;
  const fitTxt = !fit ? "" : fit.into ? `Into your XI for <b>${esc(fit.into_name)}</b> (+${fit.gain.toFixed(2)})` : fit.gap ? `Fills a gap: <b>${esc(GAP[fit.gap] || fit.gap)}</b> (+${fit.gain.toFixed(2)})`
    : fit.cover ? `Bench cover (+${fit.gain.toFixed(2)})` : `Adds nothing to your squad`;
  return `<div class="auLot">
    <div class="auSet">${c.set ? `<span class="chip">${esc(setLabel(c.set))}</span>` : ""}<span class="sub2">Lot ${c.lot_no}</span>
      ${c.last_team_name ? `<span class="chip ${d.mega && c.last_team === d.team && (d.books.find(b => b.team === d.team) || {}).rtm ? "acc" : ""}" title="${d.mega ? "His last team may use a right-to-match card" : "His last team"}">last: ${esc(c.last_team_name)}${d.mega ? " · RTM" : ""}</span>` : ""}</div>
    <div class="auWho"><span class="mono">${mono(c.name)}</span><div><h2><a class="pname" data-player="${c.player}">${esc(c.name)}</a></h2>
      <div class="sub2">${esc(x.role || "")} · ${esc(x.nat || "")}${c.overseas ? " · overseas" : ""} · ${c.capped ? "capped" : "uncapped"} · ${x.age ?? "?"}${x.style ? " · " + esc(x.style) : ""}</div></div></div>
    ${roomCard(x, d.league_name)}
    <div class="auBoard"><div class="auPriceBox"><div class="k">Current bid</div><div class="auPrice" id="auPrice">${money(c.leader ? c.price : c.base)}</div><div class="sub2" id="auBase">base ${money(c.base)}</div></div>
      <div class="auLead" id="auLead"></div>
      <div class="auTimer" id="auTimer"><svg viewBox="0 0 44 44"><circle cx="22" cy="22" r="19" class="trk"/><circle cx="22" cy="22" r="19" class="arc" id="auArc"/></svg><span id="auGoing"></span></div></div>
    <div class="auScout"><span title="What your scouts would pay: his gain to your XI at the money you can expect to spend">Scouts' value to you <b>${c.scout != null ? money(c.scout) : "–"}</b></span><span class="sub2">· worth ${money(c.value)} on the market curve</span><br><span class="fitLine">${fitTxt}</span></div>
    <div class="auFeed" id="auFeed"></div>
    <div class="auStamp hidden" id="auStamp"></div></div>`;
}
function auControls(c) {
  const d = AU.d;
  return `<div class="auCtrls">
    <button class="go auBidBtn" id="auBid" title="Space or B">Bid <span id="auNext">${money(c.next)}</span></button>
    <button class="ghost" id="auPass" title="P: you are out; the bidding runs on to the hammer">Pass</button>
    <div class="auAuto"><label class="sub2">Bid for me up to (${moneyUnit()})</label><input type="number" id="auMax" step="${curPref() === "inr" ? 0.25 : 10}" value="${toInput(c.auto || c.scout || c.value)}"><button class="ghost" id="auAutoBtn">Paddle up</button></div>
    <div class="auSkip"><button class="sm ghost" id="auSkip" title="Let lots go until the next player on your shortlist (★)">Skip to ★</button>
      <button class="sm ghost" id="auAll" title="Your scouts take over: they bid, answer RTM questions and nominate">Let the AI finish</button></div></div>`;
}

// the tape: each AI bid in turn, his bid cuts in, then the hammer
function auPlay() {
  const c = AU.d.cur;
  AU.play = { lot: c.lot_no - 1, v: c.v, tape: c.tape, k: 0, price: c.leader ? c.price : null, leader: c.leader, timer: null, going: 0, done: false };
  auFeed(); auShow(); auTick();
}
function auStop() { if (AU.play && AU.play.timer) clearTimeout(AU.play.timer); AU.play = null; }
function auAlive() { return AU.play && !stale(AU.tk) && $("#auStage"); }
function auTick() {                 // schedules the next bid or the next "going"; paused, schedules nothing
  const P = AU.play, s = spd();
  if (!auAlive()) return auStop();
  clearTimeout(P.timer); P.timer = null;
  if (AU.paused) return auGoing();
  if (P.k < P.tape.length) {
    const n = P.tape.length, left = n - P.k;
    const wait = s.bid === 0 ? 0 : left <= 4 || n <= 10 ? s.bid : Math.max(s.min, Math.min(s.bid, s.total / n));
    if (wait === 0) { while (P.k < P.tape.length) auStep(true); auShow(); auFeed(); return auTick(); }
    P.timer = setTimeout(() => { P.timer = null; if (AU.paused || !auAlive()) return; auStep(); auTick(); }, wait);
    return;
  }
  auGoing();
  P.timer = setTimeout(() => {
    P.timer = null;
    if (AU.paused || !auAlive()) return;
    P.going++;
    if (P.going >= 3) { auGoing(); return auHammer(); }
    SFX.ui("going");
    auTick();
  }, s.going);
}
function auTogglePause() {
  if (!$("#auStage")) return;
  AU.paused = !AU.paused;
  const b = $("#auPause");
  if (b) { b.textContent = AU.paused ? "Resume" : "Pause"; b.className = `sm ${AU.paused ? "go" : "ghost"}`; }
  if (AU.paused) { if (AU.play) auTick(); return; }
  if (AU.held) { const r = AU.held; AU.held = null; return auDraw(r); }
  if (AU.play && !AU.play.timer && !AU.busy && AU.play.going < 3) auTick();
}
function auStep(quiet) {
  const P = AU.play, [t, price] = P.tape[P.k];
  P.k++; P.price = price; P.leader = t;
  if (!quiet) { auShow(true); auFeed(); SFX.ui("bid", { n: P.k, mine: t === AU.d.team }); }
}
function auShow(flash) {
  const P = AU.play, d = AU.d, c = d.cur;
  if (!P || !$("#auPrice")) return;
  const mine = P.leader === d.team;
  $("#auPrice").textContent = money(P.leader ? P.price : c.base);
  $("#auPrice").className = "auPrice" + (mine ? " mine" : P.leader ? " them" : "") + (flash ? " pop" : "");
  $("#auLead").innerHTML = P.leader ? `${tb(P.leader, "lg")}<div><div class="k">${mine ? "You lead" : "Leading"}</div><b>${esc(tname(P.leader))}</b></div>` : `<div class="sub2">No bid yet${P.tape.length ? "" : " · nobody has raised a paddle"}</div>`;
  const nxt = P.leader ? null : c.base;
  if ($("#auNext")) $("#auNext").textContent = money(nxt != null ? nxt : auNextBid(P.price));
  const can = c.can_bid && !mine;
  if ($("#auBid")) { $("#auBid").disabled = !can || AU.busy; $("#auBid").classList.toggle("outbid", !!(P.leader && !mine && c.bids.concat(P.tape.slice(0, P.k)).some(b => b[0] === d.team))); }
  $$(".auTeam").forEach(r => { r.classList.toggle("lead", r.dataset.team === P.leader); if (P.tape.slice(0, P.k).some(b => b[0] === r.dataset.team)) r.classList.add("in"); });
  if (flash && P.leader) { const r = $(`.auTeam[data-team="${P.leader}"] .paddle`); if (r) { r.classList.remove("up"); void r.offsetWidth; r.classList.add("up"); } }
}
function auNextBid(price) {          // the next step on the ladder (as engine/market/league_market.bid_after)
  const d = AU.d, k = d.currency === "INR" && d.rules.increments ? d.rate : null;
  if (k == null) return Math.round((price + Math.max(5000, Math.round(price * 0.05 / 1000) * 1000)) / 100) * 100;
  const x = Math.round(price * k / 1000) * 1000, inc = d.rules.increments.find(([u]) => u == null || x < u)[1];
  return (x + inc) / k;
}
function auFeed() {
  const P = AU.play, d = AU.d; if (!P || !$("#auFeed")) return;
  const all = d.cur.bids.concat(P.tape.slice(0, P.k)).slice(-9).reverse();
  $("#auFeed").innerHTML = all.map((b, i) => `<div class="fb ${b[0] === d.team ? "mine" : ""} ${i === 0 ? "top" : ""}">${tb(b[0])}<span>${esc(tname(b[0]))}</span><b>${money(b[1])}</b></div>`).join("")
    || `<div class="sub2">The auctioneer opens at ${money(d.cur.base)}…</div>`;
}
function auGoing() {
  const P = AU.play, s = spd(); if (!P || !$("#auGoing")) return;
  const txt = ["", "Going once…", "Going twice…", "Sold!"][P.going] || "";
  $("#auGoing").textContent = AU.paused && P.going < 3 ? "Paused" : P.leader ? txt : (["", "Any bid?", "Last call…", "Unsold"][P.going] || "");
  const arc = $("#auArc"), len = 2 * Math.PI * 19;
  arc.style.strokeDasharray = len; arc.style.transition = "none"; arc.style.strokeDashoffset = len * (P.going / 3);
  if (!AU.paused && P.k >= P.tape.length) requestAnimationFrame(() => { arc.style.transition = `stroke-dashoffset ${s.going}ms linear`; arc.style.strokeDashoffset = len * Math.min(1, (P.going + 1) / 3); });
  $("#auTimer").classList.toggle("on", P.going > 0 || AU.paused);
}
async function auAct(body, after) {
  if (AU.busy) return;
  AU.busy = true; $$("#auStage button").forEach(b => b.disabled = true);
  const P = AU.play;
  if (P) { clearTimeout(P.timer); P.timer = null; }
  try {
    const r = await api("/api/org/room", Object.assign({ lite: 1 }, body));
    AU.busy = false;
    after ? after(r.room) : auDraw(r.room);
  } catch (e) { AU.busy = false; toast(esc(e.message)); auDraw(AU.d); }
}
function auBid() {
  const P = AU.play; if (!P || AU.busy || P.leader === AU.d.team || !AU.d.cur.can_bid) return;
  auAct({ action: "bid", lot: P.lot, v: P.v, seen: P.k }, auNextTape);
}
function auNextTape(room) {          // same lot, a new tape: carry on playing without redrawing the room
  if (room.lots === undefined) room.lots = AU.d.lots;
  if (!room.cur || room.cur.lot_no - 1 !== AU.play.lot || room.cur.rtm) return auSold(room);
  AU.d = room;
  const keep = $("#auStage");
  if (!keep) return auDraw(room);
  auTeams(); auXI();
  $("#auStage").innerHTML = auBlock(room.cur) + auControls(room.cur); auBindControls(); auPlay();
}
function auHammer() { const P = AU.play; auAct({ action: "hammer", lot: P.lot, v: P.v }, auSold); }
function auSold(room) {              // the stamp on the lot just gone, then the next
  const L = room.last, P = AU.play, s = spd();
  if (room.lots === undefined) room.lots = AU.d.lots;
  if (!L || !P || L.i !== P.lot || !$("#auStamp")) return auDraw(room);
  const mine = L.team === room.team;
  SFX.ui("hammer");
  setTimeout(() => SFX.ui(L.team ? mine ? "yours" : "sold" : "unsold"), 220);
  $("#auStamp").className = `auStamp ${L.team ? mine ? "mine" : "sold" : "unsold"}`;
  $("#auStamp").innerHTML = L.team ? `<div class="big">${mine ? "Yours!" : "Sold"}</div>${badge(L.team, L.team_name, "md")}<div><b>${esc(L.team_name)}</b><br>${money(L.price)}${L.rtm ? " · right to match" : ""}</div>`
    : `<div class="big">Unsold</div><div class="sub2">${room.rounds && room.phase !== "second" ? "He may come back in an accelerated round" : ""}</div>`;
  if (mine) toast(`<b>${esc(L.name)}</b> is yours for ${money(L.price)}.`, 2500, "none");
  setTimeout(() => { if (stale(AU.tk) || !$("#auStage")) return; if (AU.paused) AU.held = room; else auDraw(room); }, s.sold);
}
function auBindControls() {
  const c = AU.d.cur, P = () => AU.play;
  if ($("#auBid")) $("#auBid").onclick = auBid;
  if ($("#auPass")) $("#auPass").onclick = () => P() && auAct({ action: "pass", lot: P().lot, v: P().v }, auSold);
  if ($("#auAutoBtn")) $("#auAutoBtn").onclick = () => P() && auAct({ action: "auto", lot: P().lot, v: P().v, seen: P().k, max: fromInput(+$("#auMax").value) }, auNextTape);
  if ($("#auSkip")) $("#auSkip").onclick = () => auAct({ action: "skip", to_shortlist: true });
  if ($("#auAll")) $("#auAll").onclick = () => { if (confirm("Let the AI finish the auction? Your scouts bid for you only where you set a paddle, answer right-to-match questions and nominate in the accelerated rounds.")) auAct({ action: "skip", to_shortlist: false }); };
  if (c && $("#auBid")) $("#auBid").disabled = !c.can_bid;
}
function auBindRtm() {
  $$("[data-rtm]").forEach(b => b.onclick = () => auAct({ action: "rtm", answer: b.dataset.rtm, amount: $("#rtmAmt") ? fromInput(+$("#rtmAmt").value) : null }));
}
function auKeys() {
  if (AU.keys) return;
  AU.keys = true;
  document.addEventListener("keydown", e => {
    if (!$("#auStage") || e.target.closest("input, select, textarea") || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === " " || e.key === "b" || e.key === "B") { e.preventDefault(); auBid(); }
    else if ((e.key === "p" || e.key === "P") && $("#auPass")) $("#auPass").click();
    else if (e.key === "Escape") { e.preventDefault(); auTogglePause(); }
  });
}

// ── accelerated rounds: the manager names the unsold players he wants back ─────────────────────────────────
function auNominate() {
  const d = AU.d, n = d.nominate, el = $("#auStage");
  const pick = new Set(n.players.filter(p => p.shortlist).map(p => p.id));
  el.innerHTML = `<div class="auNom"><div class="ph">Accelerated round ${n.round} <span class="sub2">of ${d.rounds}</span></div>
    <p class="sub2">Name the unsold players you want brought back. Every team nominates; each player named by anyone goes under the hammer again at his base, in a random order.
      Your shortlist (★) is ticked.</p>
    <div class="toolbar"><button class="go" id="nomGo">Nominate <span id="nomN">${pick.size}</span></button><button class="ghost" id="nomNone">None from us</button></div>
    <div class="tableWrap" style="max-height:440px"><table class="t"><thead><tr><th></th><th>Player</th><th>Role</th><th class="num">Age</th><th>T20 record</th><th class="num">Bat</th><th class="num">Bowl</th><th class="num">Base</th></tr></thead><tbody>
    ${n.players.map(p => `<tr><td><input type="checkbox" data-nom="${p.id}" ${pick.has(p.id) ? "checked" : ""}></td><td><a class="pname" data-player="${p.id}">${esc(p.name)}</a>${p.overseas ? ` <span class="os">OS</span>` : ""}</td>
      <td class="sub2">${esc(p.role)}</td><td class="num">${num(p.age)}</td><td class="recCell">${recLine(p.rec) || `<span class="dash">–</span>`}</td><td class="num">${batR(p)}</td><td class="num">${bowlR(p)}</td><td class="num">${money(p.base)}</td></tr>`).join("")}</tbody></table></div></div>`;
  $$("[data-nom]", el).forEach(c => c.onchange = () => { c.checked ? pick.add(c.dataset.nom) : pick.delete(c.dataset.nom); $("#nomN").textContent = pick.size; });
  $("#nomGo").onclick = () => auAct({ action: "nominate", ids: [...pick] });
  $("#nomNone").onclick = () => auAct({ action: "nominate", ids: [] });
}

// ── sets, unsold, sold ──────────────────────────────────────────────────────────────────────────────────────
function auSets() {
  const el = $("#auSets"); if (!el) return;
  const d = AU.d, S = AU.S, lots = d.lots || [];
  const groups = [];
  for (const l of lots) {
    const g = groups.at(-1);
    if (g && g.code === l.set) g.lots.push(l); else groups.push({ code: l.set, lots: [l] });
  }
  const cur = d.cur ? d.cur.lot_no - 1 : d.i;
  groups.forEach(g => { const lo = Math.min(...g.lots.map(l => l.n)), hi = Math.max(...g.lots.map(l => l.n));
    g.state = hi < cur ? "done" : lo > cur ? "next" : "now"; g.key = `${g.code}@${lo}`; });
  const now = groups.find(g => g.state === "now") || groups.find(g => g.state === "next") || groups.at(-1);
  if (!S.set || !groups.some(g => g.key === S.set) || S.follow !== false) S.set = now ? now.key : null;
  const unsold = lots.filter(l => !l.sold && !l.up), sold = lots.filter(l => l.sold).sort((a, b) => b.n - a.n), sl = new Set(d.shortlist || []);
  const tabs = [["sets", "Sets", groups.length], ["unsold", "Unsold", unsold.length], ["sold", "Sold", sold.length], ["short", "★ Shortlist", sl.size]];
  el.innerHTML = `<div class="auSetsHead"><div class="seg" id="auTab">${tabs.map(([k, l, n]) => `<button data-v="${k}" class="${S.tab === k ? "on" : ""}">${l} <span class="n">${n}</span></button>`).join("")}</div>
    <div class="search"><svg viewBox="0 0 24 24">${I.search}</svg><input id="auQ" placeholder="Find a player" value="${esc(S.q)}"></div></div>
    ${S.tab === "sets" ? `<div class="auSetStrip keepScroll">${groups.map(g => `<button class="setChip ${g.state} ${g.key === S.set ? "on" : ""}" data-set="${g.key}" title="${esc(setLabel(g.code))}">
      <b>${esc(g.code || "–")}</b><span>${g.lots.length}${g.state === "done" ? ` · ${g.lots.filter(l => l.sold).length} sold` : ""}</span></button>`).join("")}</div>` : ""}
    <div id="auSetBody"></div>`;
  const body = () => {
    const q = S.q.toLowerCase(), match = l => !q || l.name.toLowerCase().includes(q);
    let rows, note = "";
    if (S.tab === "sets") {
      const g = groups.find(x => x.key === S.set);
      if (!g) { $("#auSetBody").innerHTML = `<div class="empty">No sets.</div>`; return; }
      rows = g.lots.slice();
      if (g.state === "next") { rows.sort((a, b) => a.name.localeCompare(b.name)); note = "The order within the set is drawn when it comes up."; }
      note = `<div class="ph sm">${esc(setLabel(g.code))} <span class="sub2">${g.state === "done" ? "done" : g.state === "now" ? "on the block now" : "to come"}${note ? " · " + note : ""}</span></div>`;
    } else if (S.tab === "unsold") { rows = unsold; note = `<div class="sub2" style="margin:4px 0 8px">Unsold players can come back in the accelerated rounds: star them now and they are ticked when you nominate.</div>`; }
    else if (S.tab === "sold") rows = sold;
    else rows = lots.filter(l => sl.has(l.id));
    rows = rows.filter(match);
    $("#auSetBody").innerHTML = `${note}<div class="tableWrap" style="max-height:380px"><table class="t"><thead><tr><th>★</th><th>Player</th><th>Role</th><th class="num">Age</th><th>T20 record</th><th class="num">Bat</th><th class="num">Bowl</th><th class="num">Base</th><th>Result</th></tr></thead><tbody>
      ${rows.map(l => `<tr class="${d.cur && l.n === d.cur.lot_no - 1 ? "now" : ""}"><td><input type="checkbox" data-sl="${l.id}" ${sl.has(l.id) ? "checked" : ""}></td>
        <td><a class="pname" data-player="${l.id}">${esc(l.name)}</a>${l.overseas ? ` <span class="os">OS</span>` : ""}${l.capped === false ? ` <span class="faint">uncapped</span>` : ""}${l.last_team ? ` <span class="faint" title="Last team">${esc(teamCode(tname(l.last_team)))}</span>` : ""}</td>
        <td class="sub2">${esc(l.role)}</td><td class="num">${num(l.age)}</td><td class="recCell">${recLine(l.rec) || `<span class="dash">–</span>`}</td>
        <td class="num">${R(l.bat)}</td><td class="num">${l.bowl_r >= 20 ? R(l.bowl_r) : `<span class="dash">–</span>`}</td><td class="num">${money(l.base)}</td>
        <td>${l.sold ? `${tb(l.sold[0])} ${money(l.sold[2])}${l.sold[3] ? " · RTM" : ""}` : d.cur && l.n === d.cur.lot_no - 1 ? `<span class="chip acc">on the block</span>` : l.up ? `<span class="faint">to come</span>` : `<span class="chip">unsold</span>`}</td></tr>`).join("")
        || `<tr><td colspan="9"><div class="empty">Nobody here.</div></td></tr>`}</tbody></table></div>`;
    $$("[data-sl]", el).forEach(c => c.onchange = async () => {
      const ids = new Set(AU.d.shortlist || []); c.checked ? ids.add(c.dataset.sl) : ids.delete(c.dataset.sl);
      AU.d.shortlist = [...ids];
      try { await fetch("/api/org/room", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "shortlist", ids: [...ids], lite: 1 }) }); } catch (e) { toast(esc(e.message)); }
    });
  };
  bindSeg("auTab", v => { S.tab = v; saveUI(); auSets(); });
  $$("[data-set]", el).forEach(b => b.onclick = () => { S.set = b.dataset.set; S.follow = b.dataset.set === (now && now.key) ? true : false; saveUI(); auSets(); });
  let qt; $("#auQ").oninput = e => { clearTimeout(qt); qt = setTimeout(() => { S.q = e.target.value; saveUI(); body(); }, 150); };
  body();
  const on = $(".setChip.on"); if (on) on.scrollIntoView({ block: "nearest", inline: "center" });
}

VIEWS.room = { fn: auctionView, parent: "market", nav: "market" };
