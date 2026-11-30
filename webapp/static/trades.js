"use strict";
// Trades (Organisation > Trades). The trade table: your squad on the left, theirs on the right, the deal between them.
// As the deal changes the server answers with the other side's verdict as a list of factors that add up (each signed,
// in points), each player's answer, your analysts' view and anything that stops it; a deal they accept goes through
// at once. Also the offers other sides make you, the trade block (players who want out, what each side is looking for)
// and the trades done. The deal being built is kept with the page's saved state. Loaded after auction.js.

Object.assign(I, { trades: '<path d="M7 4L3 8l4 4"/><path d="M3 8h14"/><path d="M17 20l4-4-4-4"/><path d="M21 16H7"/>' });
(() => {
  const g = MENU.find(m => m[0] === "Organisation");
  if (g && !g[1].some(x => x[0] === "trades")) g[1].splice(g[1].findIndex(x => x[0] === "market") + 1, 0, ["trades", "Trades"]);
})();

const TR = { d: null, S: null, ev: null, seq: 0, t: null, tk: null, last: null };
const TR_RK = { keeper: "wk", ar: "ar", pace: "pace", spin: "spin", bat: "bat" };
const trChip = x => { const k = TR_RK[x.rk] || "bat"; return `<span class="rc r-${k}">${ROLE_CHIP[k]}</span>`; };
const sg = v => `${v > 0 ? "+" : v < 0 ? "−" : "±"}${Math.abs(v)}`;
const trBy = () => Object.fromEntries([...TR.d.mine, ...TR.d.theirs].map(x => [x.id, x]));
const trDeal = () => ({ partner: TR.S.partner, give: TR.S.give, get: TR.S.get, fee: TR.S.fee || 0 });

async function tradesView(params, tk) {
  const S = vstate("trades", { tab: "table", partner: null, give: [], get: [], fee: 0, ours: false, q: "" });
  if (params.partner && params.partner !== S.partner) Object.assign(S, { partner: params.partner, give: [], get: [], fee: 0 });
  if (params.get) Object.assign(S, { get: [params.get], tab: "table" });
  if (params.tab) S.tab = params.tab;
  if (params.partner || params.get || params.tab) history.replaceState(history.state, "", "#/trades");
  TR.S = S; TR.tk = tk;
  await trLoad(tk);
}

async function trLoad(tk = TR.tk) {
  const S = TR.S, seq = TR.load = (TR.load || 0) + 1;
  let d;
  try { d = await api(`/api/org/trades${S.partner ? `?partner=${encodeURIComponent(S.partner)}` : ""}`); } catch (e) {
    if (stale(tk) || seq !== TR.load) return;
    crumbs(["Trades"]);
    $("#view").innerHTML = `<div class="pageHead"><div><h1>Trades</h1></div></div><section class="panel pad"><div class="empty">${esc(e.message)}.
      National sides pick from their country's players and do not trade.</div></section>`;
    return;
  }
  if (stale(tk) || seq !== TR.load) return;              // a newer load (another side picked) is on its way
  crumbs(["Trades"]);
  INR_PER_USD = d.rate || INR_PER_USD;
  if (S.partner !== d.partner) Object.assign(S, { partner: d.partner, get: [], fee: S.give.length ? S.fee : 0 });
  const mine = new Set(d.mine.map(x => x.id)), theirs = new Set(d.theirs.map(x => x.id));
  S.give = S.give.filter(x => mine.has(x));
  S.get = S.get.filter(x => theirs.has(x));
  saveUI();
  TR.d = d;
  ST.trades = Object.assign({}, ST.trades || {}, { offers: d.offers.filter(o => o.status === "open").length, open: d.window.open });
  orgHeader();
  trDraw();
}

// ── the page ────────────────────────────────────────────────────────────────────────────────────────────────
function trDraw() {
  const d = TR.d, S = TR.S, W = d.window, R_ = d.rules;
  const nOffers = d.offers.filter(o => o.status === "open").length;
  const nBlock = d.block.filter(x => x.team !== d.team).length;
  const win = W.open ? `<span class="trWin on"><i></i>Window open${W.closes ? ` · closes ${esc(W.closes)}` : ""}</span>`
    : `<span class="trWin"><i></i>Window shut${W.opens ? ` · opens ${esc(W.opens)}` : ""}</span>`;
  const tabs = [["table", "Trade table"], ["offers", `Offers${nOffers ? ` <b class="cnt">${nOffers}</b>` : ""}`],
    ["block", `Trade block${nBlock ? ` <b class="cnt soft">${nBlock}</b>` : ""}`], ["history", "Done deals"]];
  $("#view").innerHTML = `<div class="tr">
    <div class="trTop panel">
      <div class="auTitle"><h1>Trades</h1><div class="sub">${esc(d.league_name)} · ${win}${!W.open && W.why ? ` <span class="sub2">${esc(W.why)}</span>` : ""}</div></div>
      <div class="auMoney">
        <div class="kpi"><div class="k">Squad</div><div class="v">${d.mine.length}<small>/${R_.squad_max}</small></div>${R_.squad_min ? `<div class="sub2">min ${R_.squad_min}</div>` : ""}</div>
        <div class="kpi"><div class="k">Overseas</div><div class="v">${d.my_overseas}<small>/${R_.overseas}</small></div></div>
        <div class="kpi"><div class="k">${R_.cap ? "Salary cap" : "Wage bill"}</div><div class="v">${money(d.my_wages)}</div>${R_.cap ? `<div class="purseBar"><i style="width:${Math.min(100, 100 * d.my_wages / R_.purse)}%"></i></div><div class="sub2">of ${money(R_.purse)} (${R_.season})</div>` : ""}</div>
        <div class="kpi"><div class="k">Cash</div><div class="v ${d.my_cash < 0 ? "loss" : ""}">${money(d.my_cash)}</div><div class="sub2">pays fees</div></div>
      </div>
      <div class="auCtl">${curToggle()}</div>
    </div>
    <div class="tabsBar" id="trTabs">${tabs.map(([k, l]) => `<button data-t="${k}" class="${k === S.tab ? "on" : ""}">${l}</button>`).join("")}</div>
    <div id="trBody"></div></div>`;
  $$("#trTabs button").forEach(b => b.onclick = () => { S.tab = b.dataset.t; saveUI(); trDraw(); });
  bindCur(trDraw);
  ({ table: trTable, offers: trOffers, block: trBlock, history: trHistory }[S.tab] || trTable)();
}

// ── the trade table ─────────────────────────────────────────────────────────────────────────────────────────
function trTable() {
  $("#trBody").innerHTML = `<div class="trGrid">
    <section class="panel trSide" id="trMine"></section>
    <section class="panel trDeal" id="trDeal"></section>
    <section class="panel trSide" id="trTheirs"></section></div>`;
  trSquads(); trDealDraw(); trEval(true);
}

const trNeeds = (ns, lead) => ns.length ? `<div class="trNeeds"><span class="sub2">${lead}</span>${ns.map(n => `<span class="need" title="What a good one would add to the squad">${esc(n.text)} <b>+${n.pts}</b></span>`).join("")}</div>` : "";
function trRow(x, side, on) {
  const tags = (x.impact ? `<span class="reg imp" title="The Impact Player the scouts would bring on">IMP</span>`
      : x.regular ? `<span class="reg" title="In the XI the scouts would pick">XI</span>` : "")
    + (x.wants === "unhappy" ? `<span class="flag sad" title="Unhappy here (relationship ${x.relation})">unhappy</span>` : "")
    + (x.listed ? `<span class="flag blk" title="On the trade block">on the block</span>` : "") + (x.loan ? `<span class="flag" title="On loan: cannot be traded">loan</span>` : "");
  return `<div class="trRow ${on ? "on" : ""} ${x.loan ? "off" : ""} ${side === "give" ? "" : "noBlk"}" data-pick="${side}|${x.id}" title="${on ? "Take him out of the deal" : side === "give" ? "Offer him" : "Ask for him"}">
    ${trChip(x)}
    <div class="pl"><div class="ln1">${x.bat_no ? `<span class="batNo" title="Batting order">${x.bat_no}</span>` : x.impact ? `<span class="batNo imp" title="Impact Player">12</span>` : ""}<a class="pname" data-player="${x.id}">${esc(x.name)}</a>${x.overseas ? `<span class="os">OS</span>` : ""}${x.captain ? `<span class="capt" title="Captain">C</span>` : ""}</div>
      <div class="sub2">${x.age ?? "?"} · ${money(x.wage)}${x.until ? ` to ${x.until}` : ""}${x.rec && x.rec.m ? ` · ${recLine(x.rec)}` : ""}</div></div>
    <div class="tags">${tags}</div>
    <div class="rs">${lensR(x.bat, x.bat_prime, x.bat_play)}${x.bowl_r >= 20 ? lensR(x.bowl_r, x.bowl_prime, x.bowl_play) : `<span class="r none"></span>`}</div>
    ${side === "give" ? `<button class="blkBtn ${x.listed ? "on" : ""}" data-blk="${x.id}" title="${x.listed ? "Take him off the trade block" : "Put him on the trade block: sides looking for his role will ask"}">${icon("market")}</button>` : ""}
    <span class="add">${on ? "✓" : "+"}</span></div>`;
}
function trList(rows, side, sel) {
  const reg = rows.filter(x => x.regular), rest = rows.filter(x => !x.regular);
  return (reg.length ? `<div class="trGroup">${reg.some(x => x.impact) ? "XI in batting order + Impact Player" : "XI in batting order"}</div>${reg.map(x => trRow(x, side, sel.includes(x.id))).join("")}` : "")
    + (rest.length ? `<div class="trGroup">Squad</div>${rest.map(x => trRow(x, side, sel.includes(x.id))).join("")}` : "");
}
function trSquads() {
  const d = TR.d, S = TR.S;
  const P = d.teams.find(t => t.id === S.partner);
  $("#trMine").innerHTML = `<div class="trSideHead">${badge(d.team, d.team_name, "lg")}<div><h3>${esc(d.team_name)}</h3><div class="sub2">Your squad · click to offer</div></div></div>
    ${trNeeds(d.my_needs, "You could use")}<div class="trScroll">${trList(d.mine, "give", S.give)}</div>`;
  const pick = d.teams.length <= 12
    ? `<div class="trPick">${d.teams.map(t => `<button class="tp ${t.id === S.partner ? "on" : ""}" data-tp="${t.id}" title="${esc(t.name)}${t.unhappy ? ` · ${t.unhappy} want out` : ""}">${badge(t.id, t.name)}${t.unhappy ? `<i class="dot"></i>` : ""}</button>`).join("")}</div>`
    : `<select id="trSel" class="trSel">${d.teams.map(t => `<option value="${t.id}" ${t.id === S.partner ? "selected" : ""}>${esc(t.name)}${t.unhappy ? ` (${t.unhappy} want out)` : ""}</option>`).join("")}</select>`;
  $("#trTheirs").innerHTML = P ? `${pick}<div class="trSideHead">${badge(P.id, P.name, "lg")}<div><h3>${esc(P.name)}</h3>
      <div class="sub2">${P.count} players · ${P.overseas} overseas · ${money(P.wages)} wages${P.manager ? " · another manager" : ""}</div></div></div>
    ${trNeeds(P.needs, "Looking for")}<div class="trScroll">${trList(d.theirs, "get", S.get)}</div>` : `<div class="empty">No other side to trade with.</div>`;
  $$("#trMine [data-pick], #trTheirs [data-pick]").forEach(el => el.onclick = e => {
    if (e.target.closest(".pname, [data-blk]")) return;
    const [side, id] = el.dataset.pick.split("|"), x = trBy()[id];
    if (!x || x.loan) return;
    const L = S[side], i = L.indexOf(id);
    if (i >= 0) L.splice(i, 1);
    else if (L.length >= d.rules.max_players) return toast(`At most ${d.rules.max_players} players a side.`);
    else L.push(id);
    TR.last = i >= 0 ? null : id;
    saveUI(); trSquads(); trDealDraw(); trEval();
  });
  $$("[data-tp]").forEach(b => b.onclick = () => trPartner(b.dataset.tp));
  if ($("#trSel")) $("#trSel").onchange = e => trPartner(e.target.value);
  $$("[data-blk]").forEach(b => b.onclick = async e => {
    e.stopPropagation();
    const x = trBy()[b.dataset.blk];
    try { await api("/api/org/trade", { action: "list", player: x.id, on: !x.listed }); } catch (err) { return toast(esc(err.message)); }
    x.listed = !x.listed;
    toast(x.listed ? `<b>${esc(x.name)}</b> is on the trade block: see who is interested on the Trade block tab.` : `<b>${esc(x.name)}</b> is off the block.`, 2500);
    trSquads(); trLoad();
  });
}
function trPartner(tid) {
  const S = TR.S;
  if (tid === S.partner) return;
  Object.assign(S, { partner: tid, get: [] });
  saveUI(); trLoad();
}

function trDealDraw() {
  const d = TR.d, S = TR.S, by = trBy();
  const P = d.teams.find(t => t.id === S.partner);
  const tile = (id, side) => { const x = by[id]; if (!x) return "";
    return `<div class="trTile ${id === TR.last ? "pop" : ""}" data-pick="${side}|${id}"><span class="mono">${mono(x.name)}</span>
      <div class="pl"><b>${esc(x.name)}</b><div class="sub2">${trChip(x)} ${x.age ?? "?"} · ${money(x.wage)}${x.overseas ? ` <span class="os">OS</span>` : ""}</div></div>
      <span class="x" title="Take him out">×</span></div>`; };
  const dir = S.fee < 0 ? "get" : "pay";
  $("#trDeal").innerHTML = `
    <div class="trVs">${badge(d.team, d.team_name, "lg")}<span class="vsArrows">${icon("trades")}</span>${P ? badge(P.id, P.name, "lg") : ""}</div>
    <div class="trTrays">
      <div class="trTray give"><div class="k">You give</div>${S.give.map(x => tile(x, "give")).join("") || `<div class="trEmpty">Pick from your squad</div>`}</div>
      <div class="trTray get"><div class="k">You get</div>${S.get.map(x => tile(x, "get")).join("") || `<div class="trEmpty">Pick from ${esc(P ? P.name : "theirs")}</div>`}</div>
    </div>
    <div class="trFee"><span class="k">Cash</span>${seg("trFeeDir", [["pay", "You pay"], ["get", "They pay"]], dir)}
      <label class="feeIn"><input type="number" id="trFeeV" min="0" step="any" value="${S.fee ? toInput(Math.abs(S.fee)) : ""}" placeholder="0"> <span class="sub2">${moneyUnit()}</span></label>
      ${S.fee ? `<button class="ghost sm" id="trFee0">No fee</button>` : ""}</div>
    ${S.fee && d.rules.cap ? `<div class="feeNote sub2">The fee comes off ${S.fee > 0 ? "your" : "their"} ${d.rules.season} salary cap and frees as much of ${S.fee > 0 ? "theirs" : "yours"}.</div>` : ""}
    <div id="trVerdict" class="trVerdict"></div>
    <div class="trActs"><button class="go big" id="trGo" disabled>Propose trade</button>
      <button id="trAsk" title="They fill the deal in with what they would want (or, if you only offer, what they would give)">What would they want?</button>
      <button class="ghost sm" id="trClear">Clear</button></div>`;
  $$("#trDeal [data-pick]").forEach(el => el.onclick = () => {
    const [side, id] = el.dataset.pick.split("|");
    S[side] = S[side].filter(x => x !== id);
    TR.last = null; saveUI(); trSquads(); trDealDraw(); trEval();
  });
  const setFee = () => {
    const v = Math.max(0, +$("#trFeeV").value || 0), sgn = $("#trFeeDir .on").dataset.v === "get" ? -1 : 1;
    S.fee = Math.round(sgn * fromInput(v) / 100) * 100; saveUI(); trEval();
  };
  bindSeg("trFeeDir", setFee);
  $("#trFeeV").oninput = setFee;
  if ($("#trFee0")) $("#trFee0").onclick = () => { S.fee = 0; saveUI(); trDealDraw(); trEval(true); };
  $("#trClear").onclick = () => { Object.assign(S, { give: [], get: [], fee: 0 }); TR.last = null; saveUI(); trSquads(); trDealDraw(); trEval(true); };
  $("#trAsk").onclick = trAsk;
  $("#trGo").onclick = trPropose;
  trVerdict();
}

// ── the verdict ─────────────────────────────────────────────────────────────────────────────────────────────
function trEval(now = false) {
  clearTimeout(TR.t);
  const S = TR.S;
  if (!S.partner || (!S.give.length && !S.get.length)) { TR.ev = null; return trVerdict(); }
  const el = $("#trVerdict"); if (el) el.classList.add("busy");
  const seq = ++TR.seq;
  TR.t = setTimeout(async () => {
    let r;
    try { r = await api("/api/org/trade", { action: "eval", deal: trDeal() }); } catch (e) { if (seq === TR.seq) { toast(esc(e.message)); if ($("#trVerdict")) $("#trVerdict").classList.remove("busy"); } return; }
    if (seq !== TR.seq || !$("#trVerdict")) return;
    const old = TR.ev && TR.ev.them ? TR.ev.them.score : null;
    TR.ev = r.eval; trVerdict(old);
  }, now ? 0 : 160);
}
const fxLine = f => `<div class="fx ${f.pts > 0 ? "pos" : "neg"}"><b>${sg(f.pts)}</b><span>${esc(f.label)}${f.amount ? ` <em>${money(f.amount)}</em>` : ""}</span></div>`;
function trVerdict(old = null) {
  const el = $("#trVerdict"); if (!el) return;
  el.classList.remove("busy");
  const e = TR.ev, d = TR.d, go_ = $("#trGo");
  if (!e) {
    el.innerHTML = `<div class="trHint"><b>Build a deal.</b> Pick players from either squad and add cash if you like. ${esc((d.teams.find(t => t.id === TR.S.partner) || {}).name || "They")}
      answer as you go: every factor in their decision, what each player thinks and what your analysts make of it.${d.window.open ? "" : " The window is shut: you can see how they would answer, but nothing can be signed until it opens."}</div>`;
    if (go_) go_.disabled = true;
    return;
  }
  const T = e.them, U = e.us;
  const changed = old != null && T && old !== T.score;
  const verdict = T ? `<div class="trCK ${T.accept ? "yes" : "no"} ${changed ? "bump" : ""}">
      <div class="ckHead">${badge(T.team, T.name)}<div class="ckWho"><div class="k">${esc(T.name)}</div><b>${T.accept ? "Will accept" : "Will refuse"}</b></div>
        <span class="ckScore">${sg(T.score)}</span></div>
      <div class="fxList">${T.factors.map(fxLine).join("") || `<div class="sub2">Nothing moves them either way.</div>`}</div>
      <div class="ckFoot"><span>They agree at 0 or more</span><span class="ckBar"><i style="left:${Math.max(0, Math.min(100, 50 + T.score * 1.5))}%"></i></span></div></div>` : "";
  const players = e.consent.map(c => `<div class="trCons ${c.ok ? "yes" : "no"}">
      <div class="consHead"><b>${esc(c.name)}</b><span class="sub2">${esc(c.from_name)} → ${esc(c.to_name)}</span><span class="cs">${c.ok ? "Willing" : "Unwilling"} ${sg(c.score)}</span></div>
      <div class="fxList sm">${c.factors.map(fxLine).join("")}</div>
      ${c.ok ? "" : `<div class="consNote">He can still be traded, but starts at ${esc(c.to_name)} unhappy: he will hold it against them (${sg(-c.grudge)} relationship, fading).</div>`}</div>`).join("");
  const ours = U ? `<details class="trOurs" id="trOurs" ${TR.S.ours ? "open" : ""}><summary><span>Your analysts</span>
      <b class="${U.score >= 0 ? "win" : "loss"}">${sg(U.score)}</b><span class="sub2">${U.score > 0 ? "good for you" : U.score < 0 ? "costs you" : "even"}</span></summary>
      <div class="fxList">${U.factors.map(fxLine).join("") || `<div class="sub2">No change worth noting.</div>`}</div></details>` : "";
  const probs = e.problems.length ? `<div class="trProbs">${e.problems.map(p => `<div><b>!</b> ${esc(p[0].toUpperCase() + p.slice(1))}</div>`).join("")}</div>` : "";
  el.innerHTML = probs + verdict + (players ? `<div class="trSub">The players</div><div class="trConsList">${players}</div>` : "") + ours;
  if ($("#trOurs")) $("#trOurs").ontoggle = ev => { TR.S.ours = ev.target.open; saveUI(); };
  if (go_) {
    go_.disabled = !e.ok;
    go_.textContent = e.ok ? "Propose trade" : e.problems.length ? "Cannot be done" : "They would say no";
  }
}

async function trAsk() {
  const S = TR.S;
  if (!S.give.length && !S.get.length) return toast("Pick a player first: ask for one of theirs, or offer one of yours.");
  let r;
  try { r = await api("/api/org/trade", { action: "counter", deal: trDeal() }); } catch (e) { return toast(esc(e.message)); }
  const dd = r.eval.deal, theirs = new Set(TR.d.theirs.map(x => x.id)), mine = new Set(TR.d.mine.map(x => x.id));
  const added = [...dd.give.filter(x => !S.give.includes(x)), ...dd.get.filter(x => !S.get.includes(x))];
  Object.assign(S, { give: dd.give.filter(x => mine.has(x)), get: dd.get.filter(x => theirs.has(x)), fee: dd.fee || 0 });
  TR.last = added[0] || null;
  saveUI(); trSquads(); trDealDraw();
  const old = TR.ev && TR.ev.them ? TR.ev.them.score : null;
  TR.ev = r.eval; trVerdict(old);
  toast(`<b>${esc(r.note[0].toUpperCase() + r.note.slice(1))}.</b>${r.eval.ok ? " They would sign this." : ""}`, 3500);
}

async function trPropose() {
  const btn = $("#trGo"); btn.disabled = true;
  let r;
  try { r = await api("/api/org/trade", { action: "propose", deal: trDeal() }); } catch (e) { btn.disabled = false; return toast(esc(e.message)); }
  if (!r.done) { TR.ev = r.eval; trVerdict(); return toast("<b>No deal.</b> Things changed: see their answer."); }
  const by = trBy(), d = TR.d, S = TR.S, P = d.teams.find(t => t.id === S.partner) || {};
  const names = ids => ids.map(x => esc((by[x] || {}).name || x)).join(", ") || "nothing";
  modal(`<div class="trDone"><div class="trStamp">Deal!</div>
    <div class="trVs">${badge(d.team, d.team_name, "lg")}<span class="vsArrows">${icon("trades")}</span>${badge(P.id, P.name, "lg")}</div>
    <p><b>You get</b> ${names(S.get)}<br><b>You give</b> ${names(S.give)}${S.fee ? `<br><b>${S.fee > 0 ? "You pay" : "They pay"}</b> ${money(Math.abs(S.fee))}` : ""}</p>
    <p class="sub2">Their contracts come with them. New arrivals are in your squad now.</p><button class="go" onclick="closeModal()">Done</button></div>`);
  Object.assign(S, { give: [], get: [], fee: 0 }); TR.ev = null; TR.last = null; saveUI();
  CACHE.clear(); trLoad();
}

// ── offers ──────────────────────────────────────────────────────────────────────────────────────────────────
function trOffers() {
  const d = TR.d;
  const people = xs => xs.map(x => `<a class="pname" data-player="${x.id}">${esc(x.name)}</a>`).join(", ") || `<span class="faint">nobody</span>`;
  const card = o => {
    const e = o.eval, U = e && e.us;
    const fee = o.fee ? `<div class="sub2">${o.fee < 0 ? "and they pay" : "and you pay"} <b>${money(Math.abs(o.fee))}</b></div>` : "";
    return `<section class="panel trOffer ${o.status}">
      <div class="ofHead">${badge(o.team, o.name, "lg")}<div><h3>${esc(o.name)}</h3><div class="sub2">${o.status === "open" ? `Open until ${esc(o.expires)}` : esc(o.status[0].toUpperCase() + o.status.slice(1))}</div></div>
        ${U ? `<span class="ofScore ${U.score >= 0 ? "win" : "loss"}" title="What your analysts make of it">${sg(U.score)}</span>` : ""}</div>
      <div class="ofDeal"><div><div class="k">They want</div>${people(o.get)}</div><span class="vsArrows">${icon("trades")}</span><div><div class="k">They give</div>${people(o.give)}${fee}</div></div>
      ${e ? `${e.problems.length ? `<div class="trProbs">${e.problems.map(p => `<div><b>!</b> ${esc(p)}</div>`).join("")}</div>` : ""}
        <div class="ofCols"><div><div class="trSub">Your analysts</div><div class="fxList sm">${U.factors.map(fxLine).join("") || `<div class="sub2">No change worth noting.</div>`}</div></div>
        <div><div class="trSub">The players</div>${e.consent.map(c => `<div class="consMini ${c.ok ? "yes" : "no"}"><b>${esc(c.name)}</b> ${c.ok ? "willing" : "unwilling, would join unhappy"} ${sg(c.score)}</div>`).join("")}</div></div>` : ""}
      ${o.status === "open" ? `<div class="trActs"><button class="go" data-of="${o.id}|accept" ${e && e.ok ? "" : "disabled"}>Accept</button>
        <button data-neg="${o.id}" title="Open it on the trade table and change it">Negotiate</button><button class="ghost" data-of="${o.id}|decline">Decline</button></div>` : ""}
    </section>`;
  };
  $("#trBody").innerHTML = d.offers.length ? `<div class="trOffers">${d.offers.map(card).join("")}</div>`
    : `<section class="panel pad"><div class="empty">No offers. While the window is open other sides offer trades, most often for players who want out or who would walk into their XI.</div></section>`;
  $$("[data-of]").forEach(b => b.onclick = async () => {
    const [id, answer] = b.dataset.of.split("|");
    let r;
    try { r = await api("/api/org/trade", { action: "reply", id, answer }); } catch (e) { return toast(esc(e.message)); }
    toast(r.done ? "<b>Deal done.</b> The players join tomorrow's squad." : answer === "decline" ? "Declined." : `<b>Off:</b> ${esc(r.message)}`);
    CACHE.clear(); trLoad();
  });
  $$("[data-neg]").forEach(b => b.onclick = () => {
    const o = d.offers.find(x => x.id === b.dataset.neg);
    Object.assign(TR.S, { tab: "table", partner: o.team, give: o.get.map(x => x.id), get: o.give.map(x => x.id), fee: o.fee });
    saveUI(); trLoad();
  });
}

// ── the trade block ─────────────────────────────────────────────────────────────────────────────────────────
function trBlock() {
  const d = TR.d;
  const why = x => x.wants === "unhappy" ? `<span class="flag sad">unhappy (${x.relation})</span>` : `<span class="flag blk">on the block</span>`;
  const rows = d.block.map(x => `<tr class="${x.team === d.team ? "mineRow" : ""}"><td>${trChip(x)} <a class="pname" data-player="${x.id}">${esc(x.name)}</a>${x.overseas ? `<span class="os">OS</span>` : ""}</td>
    <td>${badge(x.team, x.team_name)} <span class="sub2">${esc(x.team_name)}</span></td><td>${why(x)}</td><td class="num">${num(x.age)}</td>
    <td class="recCell">${x.rec && x.rec.m ? recLine(x.rec) : `<span class="dash">–</span>`}</td><td class="num">${batR(x)}</td><td class="num">${bowlR(x)}</td>
    <td class="num">${money(x.wage)}</td><td>${x.regular ? `<span class="reg">XI</span>` : ""}</td>
    <td>${x.team !== d.team ? `<button class="sm" data-ask="${x.team}|${x.id}">Ask for him</button>` : ""}</td></tr>`).join("");
  const needs = [{ id: d.team, name: d.team_name, needs: d.my_needs, mine: true }, ...d.teams].map(t => `<div class="needCard ${t.mine ? "mine" : ""}">
      <div class="nh">${badge(t.id, t.name)}<b>${esc(t.name)}</b>${t.mine ? `<span class="chip sm acc">you</span>` : ""}</div>
      ${t.needs.length ? t.needs.map(n => `<span class="need">${esc(n.text)} <b>+${n.pts}</b></span>`).join("") : `<span class="sub2">Well covered</span>`}</div>`).join("");
  const mine = d.block.filter(x => x.team === d.team);
  const interest = mine.length ? `<section class="panel pad" style="margin-bottom:16px"><div class="ph">Interest in your players</div>
      <p class="sub2" style="margin-top:-6px">The sides that want each player you have put on the block, keenest first: what he would add to their squad, and what they would offer.</p>
      ${mine.map(x => `<div class="intCard" id="int-${x.id}"><div class="intHead">${trChip(x)} <a class="pname" data-player="${x.id}">${esc(x.name)}</a>
        <span class="sub2">${x.age ?? "?"} · ${money(x.wage)}</span></div><div class="intRows"><div class="sub2">Asking around…</div></div></div>`).join("")}</section>` : "";
  $("#trBody").innerHTML = interest + `<section class="panel pad" style="margin-bottom:16px"><div class="ph">Who wants out</div>
      <p class="sub2" style="margin-top:-6px">Players who are unhappy where they are, and players their sides put on the block. Their sides let them go for less,
      and an unhappy player is readier to move.</p>
      ${rows ? `<div class="tableWrap"><table class="t"><thead><tr><th>Player</th><th>Side</th><th>Why</th><th class="num">Age</th><th>Record</th><th class="num">Bat</th><th class="num">Bowl</th><th class="num">Wage</th><th></th><th></th></tr></thead><tbody>${rows}</tbody></table></div>`
        : `<div class="empty">Nobody wants out right now.</div>`}</section>
    <section class="panel pad"><div class="ph">What each side is looking for</div><p class="sub2" style="margin-top:-6px">The roles where a good player would add most to the squad, in points as they count them.</p>
      <div class="needGrid">${needs}</div></section>`;
  mine.forEach(x => trInterest(x));
  $$("[data-ask]").forEach(b => b.onclick = () => {
    const [team, id] = b.dataset.ask.split("|");
    Object.assign(TR.S, { tab: "table", partner: team, get: [id], give: team === TR.S.partner ? TR.S.give : [], fee: 0 });
    TR.last = id; saveUI(); trLoad();
  });
}

async function trInterest(x) {
  const box = $(`#int-${x.id} .intRows`);
  let r;
  try { r = await api("/api/org/trade", { action: "interest", player: x.id }); } catch (e) { if (box) box.innerHTML = `<div class="sub2">${esc(e.message)}</div>`; return; }
  if (!box || !box.isConnected) return;
  const offer = t => {
    const back = t.back.map(b => esc(b.name)).join(", "), fee = t.deal.fee;
    const cash = fee ? `${money(Math.abs(fee))} ${fee < 0 ? "to you" : "from you"}` : "";
    return [back, cash].filter(Boolean).join(" + ") || "nothing back";
  };
  box.innerHTML = r.rows.length ? r.rows.map((t, i) => `<div class="intRow"><span class="intRank">${i + 1}</span>${badge(t.team, t.name)}
      <div class="pl"><b>${esc(t.name)}</b><div class="sub2">${esc(t.fit)}</div></div><span class="need" title="What he would add to their squad">adds <b>+${t.pts}</b></span>
      <div class="intOffer">${t.deal ? `<span class="k">Offer</span> ${offer(t)} <b class="${t.mine >= 0 ? "win" : "loss"}" title="What your analysts make of it">${sg(t.mine)}</b>` : `<span class="sub2">cannot fit him in (squad, overseas places or cap)</span>`}</div>
      ${t.deal ? `<button class="sm" data-intopen="${i}">Open</button>` : ""}</div>`).join("")
    : `<div class="sub2">Nobody is interested: he would not add to any squad.</div>`;
  box.querySelectorAll("[data-intopen]").forEach(b => b.onclick = () => {
    const dl = r.rows[+b.dataset.intopen].deal;
    Object.assign(TR.S, { tab: "table", partner: dl.partner, give: dl.give, get: dl.get, fee: dl.fee });
    TR.last = null; saveUI(); trLoad();
  });
}

// ── done deals ──────────────────────────────────────────────────────────────────────────────────────────────
function trHistory() {
  const d = TR.d;
  const rows = d.history.map(h => { const mine = h.a === d.team || h.b === d.team;
    return `<tr class="${mine ? "mineRow" : ""}"><td class="sub2">${esc(h.when)}</td><td>${badge(h.a, h.a_name)} ${esc(h.a_name)}</td><td>${esc(h.b_names.join(", ") || "–")}</td>
      <td class="vsCell">${icon("trades")}</td><td>${badge(h.b, h.b_name)} ${esc(h.b_name)}</td><td>${esc(h.a_names.join(", ") || "–")}</td>
      <td class="num">${h.fee ? `${money(Math.abs(h.fee))} <span class="sub2">from ${esc(h.fee > 0 ? h.a_name : h.b_name)}</span>` : "–"}</td></tr>`; }).join("");
  $("#trBody").innerHTML = `<section class="panel pad"><div class="ph">Done deals</div>${rows ? `<div class="tableWrap"><table class="t"><thead><tr><th>When</th><th>Side</th><th>Gets</th><th></th><th>Side</th><th>Gets</th><th class="num">Fee</th></tr></thead><tbody>${rows}</tbody></table></div>`
    : `<div class="empty">No trades yet.</div>`}</section>`;
}

VIEWS.trades = { fn: tradesView };
