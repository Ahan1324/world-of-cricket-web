"use strict";
// Organisation views: Board (influence, objectives, proposals, tours, lobbying), Finances, Contracts, Market (and the live
// auction / draft room; trades are in trades.js), Domestic structure, Stadium, and the relationship panel on a player's page. Loaded after app.js and uses its
// helpers (api, vstate, crumbs, R, badge, modal, toast ...). Settings save as they change; actions with an outcome are queued
// and take effect on the next day (shown as pending, cancellable).

Object.assign(I, {
  board: '<path d="M3 21h18M5 21V10M19 21V10M9 21v-7M15 21v-7M2 10l10-7 10 7z"/>',
  finances: '<line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>',
  contracts: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/>',
  retentions: '<polyline points="9 11 12 14 22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>',
  market: '<path d="M14 4l6 6-9 9-6-6z"/><path d="M3 21l5-5"/><path d="M12 2l10 10"/>',
  domestic: '<polygon points="12 2 22 8.5 12 15 2 8.5 12 2"/><polyline points="2 15.5 12 22 22 15.5"/>',
  stadium: '<ellipse cx="12" cy="12" rx="10" ry="6"/><ellipse cx="12" cy="12" rx="5" ry="2.5"/><line x1="12" y1="9.5" x2="12" y2="14.5"/>',
});
MENU.splice(1, 0, ["Organisation", [["board", "Board"], ["finances", "Finances"], ["contracts", "Contracts"], ["retentions", "Retentions"], ["market", "Market"], ["domestic", "Domestic"], ["stadium", "Stadium"]]]);

// money is USD in the game; the viewer can show it in rupees instead (lakh / crore, rounded to the lakh like IPL prices)
let INR_PER_USD = 90;
const curPref = () => (UI.prefs || {}).cur === "inr" ? "inr" : "usd";
const money = v => { if (v == null) return "–"; const a = Math.abs(v), s = v < 0 ? "−" : "";
  if (curPref() === "inr") { const lakh = Math.round(a * INR_PER_USD / 1e5);
    return lakh >= 100 ? `${s}₹${lakh % 100 ? (lakh / 100).toFixed(2) : lakh / 100} Cr` : `${s}₹${lakh} L`; }
  return a >= 1e6 ? `${s}$${(a / 1e6).toFixed(a >= 1e8 ? 0 : 2)}M` : a >= 1e3 ? `${s}$${Math.round(a / 1e3)}k` : `${s}$${Math.round(a)}`; };
// an amount typed by the manager: crore in rupees, $k in dollars
const moneyUnit = () => curPref() === "inr" ? "₹ Cr" : "$k";
const toInput = v => curPref() === "inr" ? +(v * INR_PER_USD / 1e7).toFixed(2) : Math.round(v / 1000);
const fromInput = x => curPref() === "inr" ? x * 1e7 / INR_PER_USD : x * 1000;
const curToggle = () => `<div class="seg" id="curSeg" title="Show money in US dollars or Indian rupees">${[["usd", "$ USD"], ["inr", "₹ Crore"]].map(([k, l]) =>
  `<button data-v="${k}" class="${curPref() === k ? "on" : ""}">${l}</button>`).join("")}</div>`;
function bindCur(redraw) {
  bindSeg("curSeg", v => { UI.prefs = Object.assign({}, UI.prefs || {}, { cur: v }); saveUI(); orgHeader(); redraw(); });
}
const relChip = v => `<span class="chip ${v >= 40 ? "good" : v <= -30 ? "bad" : v < 0 ? "warn" : ""}" title="Relation with your side, −100 to 100">${v > 0 ? "+" : ""}${v}</span>`;
const DRIVERS = ["money", "opportunity", "stage", "status", "success"];
const DRV = { money: "Money", opportunity: "Opportunity", stage: "Stage", status: "Status", success: "Success" };
const drvBars = pts => `<span class="drv">${DRIVERS.map(k => { const v = (pts || {})[k] || 0, w = Math.min(100, Math.abs(v) * 2.5);
  return `<i title="${DRV[k]} ${v > 0 ? "+" : ""}${v.toFixed(1)}" class="${v < 0 ? "neg" : "pos"}"><b style="width:${w}%"></b></i>`; }).join("")}</span>`;
const issueChip = k => k ? `<span class="chip warn" title="The driver pulling his relationship down most">${DRV[k]}</span>` : `<span class="faint">–</span>`;
const MEM = { noc_granted: "NOC granted", noc_partial: "NOC with conditions", noc_refused: "NOC refused", released: "Released", not_renewed: "Not renewed",
  sidelined: "Sidelined", backed: "Backed publicly", criticised: "Criticised publicly", demand_accepted: "Terms met", demand_refused: "Terms refused",
  transfer_refused: "Move refused", compel_domestic: "Made to play domestic", captaincy_lost: "Lost the captaincy", broken_promise: "Promise broken",
  workload: "Overworked", extension: "New contract" };
function driverDetail(t) {
  const i = t.inputs || {}, P = t.points || {};
  const why = {
    money: i.worth ? `paid ${money(i.pay)} against his worth of ${money(i.worth)}${i.grade !== undefined ? ` (grade ${i.grade || "none"}, deserves ${i.expected_grade || "none"})` : ""}` : "no pay reference",
    opportunity: `${i.appearances ?? 0} appearances${i.omissions ? `, left out ${i.omissions}x while weaker ${esc(i.role || "")}s played${i.last_snub ? ` (last: ${esc(i.last_snub.over_name || "")}, ${i.last_snub.gap} rating points worse)` : ""}` : ""}${i.representing ? `; representing his country +${i.representing}` : ""}`,
    stage: `${(i.num_fans / 1e6).toFixed(1)}M fans against the ${(i.expected_fans / 1e6).toFixed(1)}M his ability expects`,
    status: `${i.captain ? "captain, " : ""}standing ${Math.round((i.standing || 0) * 100)}% in the side; stature ${(i.stature || 0).toFixed(2)}`,
    success: `win share ${Math.round((i.win_share ?? 0.5) * 100)}%${i.trophies ? `, ${i.trophies} trophies` : ""}`,
  };
  return `<table class="t"><tbody>${DRIVERS.map(k => `<tr><td>${DRV[k]}</td><td class="num ${(P[k] || 0) < 0 ? "loss" : "win"}">${(P[k] || 0) > 0 ? "+" : ""}${(P[k] || 0).toFixed(1)}</td><td class="sub2">${why[k]}</td></tr>`).join("")}
    <tr><td>Memory</td><td class="num ${t.memory_total < 0 ? "loss" : "win"}">${t.memory_total > 0 ? "+" : ""}${(t.memory_total || 0).toFixed(1)}</td><td class="sub2">${(t.memory || []).map(m => `${esc(MEM[m.reason] || m.reason)} ${m.points > 0 ? "+" : ""}${m.points}`).join(" · ") || "nothing he still holds on to"}</td></tr>
    </tbody></table><div class="sub2">Relationship ${t.relation > 0 ? "+" : ""}${t.relation} heading for ${t.target > 0 ? "+" : ""}${t.target}.</div>`;
}
const bar = (v, max = 100, col = "var(--accent)") => `<span class="meter" style="display:inline-block;width:110px;vertical-align:middle"><i style="width:${Math.max(0, Math.min(100, 100 * v / max))}%;--mc:${col}"></i></span>`;
const PEND = { contract_offer: "Offer", contract_release: "Release", central_contracts: "Central contracts", loan: "Loan",
  demand_reply: "Reply to terms", proposal: "Proposal", vote: "Vote", propose_tour: "Series proposal", tour_reply: "Series reply",
  objective_renegotiate: "Renegotiate objective", noc_override: "NOC ruling", ftp_lobby: "FTP lobby", stadium: "Stadium", domestic_setup: "Domestic game",
  retire_talk: "Retirement talk" };

async function order(kind, item, el) {
  try {
    const r = await api("/api/org/order", { kind, item });
    toast(r.applied ? `<b>Saved.</b>` : `<b>Queued:</b> takes effect tomorrow.`, 2500);
    if (el) { el.textContent = r.applied ? "Saved" : "Queued"; el.className = "saveState ok"; }
    ST.pending = (r.pending || []).length; orgHeader();
    return r;
  } catch (e) { toast(`<b>Not done:</b> ${esc(e.message)}`); if (el) { el.textContent = e.message; el.className = "saveState bad"; } }
}
function pendingPanel(list) {
  if (!list || !list.length) return "";
  return `<section class="panel pad" style="margin-bottom:16px"><div class="ph">Pending (takes effect tomorrow)</div>${list.map(p =>
    `<div class="row" style="display:flex;gap:8px;align-items:center;padding:3px 0"><span class="chip acc">${esc(PEND[p.kind] || p.kind)}</span>
      <span class="sub2">${esc(pendText(p))}</span><button class="sm ghost" data-cancel="${p.kind}|${p.i}" style="margin-left:auto">Cancel</button></div>`).join("")}</section>`;
}
function pendText(p) {
  const x = p.item || {};
  return x.venue ? `${x.cancel ? "stop work" : x.label || x.project}${x.name ? " · " + x.name : ""}` : x.format && x.board ? `${x.label || x.format}${x.clubs ? " · " + x.clubs + " clubs" : ""}` : x.action ? `${x.action}${x.player ? " · " + x.player : ""}` : x.rule ? `${x.rule} → ${x.value}` : x.answer ? x.answer
    : x.vote ? x.vote : x.wage ? `${money(x.wage)} · ${x.years || ""}y` : x.grades ? `${Object.keys(x.grades).length} grades` : x.opponent ? `v ${x.opponent}` : x.type || "";
}
function bindPending() {
  $$("[data-cancel]").forEach(b => b.onclick = async () => {
    const [kind, i] = b.dataset.cancel.split("|");
    await api("/api/org/order/cancel", { kind, i: +i }); refresh();
  });
}
function orgHeader() {
  if (!ST || !ST.org) return;
  let el = $("#orgChips");
  if (!el) { el = document.createElement("div"); el.id = "orgChips"; el.className = "orgChips"; $("#teamCard").after(el); }
  const o = ST.org;
  el.innerHTML = `<a data-nav="finances" class="chip ${o.cash < 0 ? "bad" : ""}" title="Cash (negative = debt)">${money(o.cash)}</a>
    <a data-nav="board" class="chip ${o.influence < 0 ? "bad" : "acc"}" title="Influence">◆ ${Math.round(o.influence)}</a>
    ${o.ultimatum ? `<a data-nav="board" class="chip bad" title="Influence below zero: get it back to 0 by the deadline or be sacked">Ultimatum · ${fmtDay(o.ultimatum)}</a>` : ""}
    <a data-nav="board" class="chip ${o.confidence < 25 ? "bad" : o.confidence < 45 ? "warn" : ""}" title="Board confidence">♥ ${Math.round(o.confidence)}</a>
    ${ST.pending ? `<span class="chip warn" title="Orders taking effect tomorrow">${ST.pending} pending</span>` : ""}
    ${ST.room ? `<a data-nav="room" class="chip bad">Market room open</a>` : ""}
    ${ST.trades && ST.trades.offers ? `<a data-nav="trades" data-params='{"tab":"offers"}' class="chip warn" title="Other sides have offered you trades">${ST.trades.offers} trade offer${ST.trades.offers > 1 ? "s" : ""}</a>` : ""}
    ${ST.retention && !ST.room ? `<a data-nav="retentions" class="chip ${ST.retention.submitted ? "good" : "warn"}" title="Retention deadline ${ST.retention.deadline ? fmtDay(ST.retention.deadline) : ""}">Retentions ${ST.retention.submitted ? "submitted" : "due"}</a>` : ""}`;
}

// ═══ BOARD ═══════════════════════════════════════════════════════════════════════════════════════════════════════════
const STATUS_CHIP = s => `<span class="chip ${s === "met" || s === "passed" || s === "accepted" ? "good" : s === "failed" || s === "declined" || s === "lapsed" ? "bad" : "warn"}">${esc(s)}</span>`;
async function boardView(_, tk) {
  const S = vstate("board", { tab: "overview" });
  const d = await api("/api/org/board");
  if (stale(tk)) return;
  crumbs(["Board"]);
  const tabs = [["overview", "Overview"], ["captains", "Captaincy"], ["proposals", "Governance"]].concat(d.kind === "national" ? [["tours", "Extra series"], ["lobby", "FTP lobbying"]] : []);
  $("#view").innerHTML = `<div class="pageHead"><div><h1>Board</h1><div class="sub">Influence is earned by winning series and titles (worth more away, against strong sides, in formats your public loves)
      and spent on moves that override normal expectations. There is no limit to how much you hold. Your commercial weight
      ×${d.weight.toFixed(2)} scales what you earn, and (less than one for one) what each move costs.</div></div></div>
    ${pendingPanel(d.pending)}
    <section class="panel pad" style="margin-bottom:16px"><div class="kpis">
      <div class="kpi"><div class="k">Influence</div><div class="v ${d.influence < 0 ? "loss" : ""}">◆${d.influence.toFixed(0)}</div><div class="sub2">this season <span class="win">+${d.earned.toFixed(0)}</span> earned, <span class="loss">−${d.spent.toFixed(0)}</span> spent</div></div>
      <div class="kpi"><div class="k">Board confidence</div><div class="v">${d.confidence.toFixed(0)}</div>${bar(d.confidence, 100, d.confidence < d.conf_warn ? "var(--bad)" : "var(--good)")}</div>
      <div class="kpi"><div class="k">Board satisfaction</div><div class="v">${d.satisfaction > 0 ? "+" : ""}${d.satisfaction.toFixed(2)}</div>${bar(d.satisfaction + 1, 2, d.satisfaction < 0 ? "var(--bad)" : "var(--good)")}<div class="sub2">as things stand; at season end ♥${(d.payout.confidence * d.satisfaction).toFixed(0)} ◆${(d.payout.influence * d.weight * d.satisfaction).toFixed(1)}</div></div>
      <div class="kpi"><div class="k">Key players</div><div class="v">${d.key_relation > 0 ? "+" : ""}${d.key_relation.toFixed(0)}</div><div class="sub2">their relationship with your side (all players ${d.reputation > 0 ? "+" : ""}${d.reputation.toFixed(0)})</div></div>
    </div>${d.crisis ? `<div class="chip bad" style="margin-top:8px;white-space:normal">Public crisis (${esc(d.crisis.why)}): influence earns ×${d.crisis_rate} until ${fmtDay(d.crisis.until)}.</div>` : ""}
    ${d.displeasure ? `<div class="chip warn" style="margin-top:8px;white-space:normal">The board's displeasure costs ◆${d.displeasure} a year while confidence stays at or below ♥${d.conf_warn}.</div>` : ""}
    ${d.ultimatum ? `<div class="panel pad" style="margin-top:10px;border-color:var(--bad)"><b class="loss">Ultimatum.</b> Influence is below zero. Get it back to 0 or more by
      ${fmtDay(d.ultimatum.until)} (${d.ultimatum.weeks_left} week${d.ultimatum.weeks_left === 1 ? "" : "s"} left) or the board sacks you and you move to a smaller side.
      Win series and titles, keep the dressing room happy, and avoid debt and anything that costs influence.</div>`
      : d.sackable ? `<div class="sub2" style="margin-top:8px">If influence falls below zero the board gives you a year to restore it, or you lose the job.</div>` : ""}</section>
    <div class="tabsBar" id="bTabs">${tabs.map(([k, l]) => `<button data-t="${k}" class="${k === S.tab ? "on" : ""}">${l}</button>`).join("")}</div><div id="bBody"></div>`;
  const T = {
    overview: () => {
      const why = o => [o.neglect > 0.15 ? "neglected before" : o.neglect < -0.15 ? "delivered before" : "", o.need > 1.05 ? "pressing now" : "",
        d.eased === o.id ? "eased off" : ""].filter(Boolean).map(x => `<span class="chip ${x === "delivered before" || x === "eased off" ? "" : "warn"}">${x}</span>`).join(" ");
      const score = o => o.active ? `<span class="mono ${o.score < 0 ? "loss" : "win"}">${o.score > 0 ? "+" : ""}${o.score.toFixed(2)}</span>` : `<span class="faint">–</span>`;
      $("#bBody").innerHTML = `<div class="grid"><section class="panel pad s7"><div class="ph">The board's priorities</div>
        <table class="t"><thead><tr><th>Priority</th><th>As things stand</th><th class="num" title="-1 well short of what the board expects, +1 well beyond">Score</th><th class="num" title="How much it counts now (share of the season's verdict)">Weight</th><th></th><th></th></tr></thead><tbody>
        ${d.priorities.map(o => `<tr class="${o.active ? "" : "off"}"><td>${esc(o.label)}</td><td class="sub2">${esc(o.progress || "")}</td><td class="num">${score(o)}</td>
          <td class="num">${o.active ? `${Math.round(o.weight * 100)}%` : `<span class="faint">${Math.round(o.pull * 100)}%</span>`}</td><td>${why(o)}</td>
          <td>${!d.renegotiated && d.eased !== o.id ? `<button class="sm ghost" data-reneg="${o.id}" title="Costs ${d.renegotiate_cost} influence, once a season: this priority counts much less for the rest of the season">Ease off</button>` : ""}</td></tr>`).join("")
          || `<tr><td colspan="6" class="empty">The board sets out its priorities in week 1.</td></tr>`}</tbody></table>
        <p class="sub2" style="margin-top:10px">The board always cares about all of these; what changes is how much. Priorities that fell short in past seasons weigh more,
        ones you delivered weigh less, and the situation adds pressure (an old side that is losing wants young players; debt wants the books fixed).
        Results are judged against what your side has been achieving, so a play-off run raises the bar. At season end the weighted score moves confidence (♥)
        and pays or costs a little influence (◆). At or below ♥${d.conf_warn} the board warns you and its displeasure costs influence every week;
        if confidence collapses (♥${d.conf_crisis}) it forces a change of direction. Influence below zero puts you on a one-year ultimatum.</p>
        ${d.past ? `<div class="ph" style="margin-top:12px">Last season's verdict (${d.past.season})</div><p class="sub2">Satisfaction ${d.past.satisfaction > 0 ? "+" : ""}${d.past.satisfaction.toFixed(2)}: ♥${d.past.confidence > 0 ? "+" : ""}${d.past.confidence} ◆${d.past.influence > 0 ? "+" : ""}${d.past.influence}.
          ${Object.values(d.past.dims).map(v => `${esc(v.label)} ${v.score > 0 ? "+" : ""}${v.score.toFixed(2)}`).join(" · ")}</p>` : ""}</section>
        <section class="panel pad s5"><div class="ph">Influence log</div>${d.log.map(l => `<div style="display:flex;gap:8px;padding:2px 0"><span class="mono ${l[2] < 0 ? "loss" : "win"}" style="width:52px;text-align:right">${l[2] > 0 ? "+" : ""}${l[2].toFixed(1)}</span><span class="sub2">${esc(l[3])}</span><span class="faint" style="margin-left:auto">${l[0]} wk ${l[1]}</span></div>`).join("") || `<div class="empty">Nothing yet.</div>`}</section></div>`;
      $$("[data-reneg]").forEach(b => b.onclick = () => order("objective_renegotiate", { team: d.team, id: b.dataset.reneg }).then(refresh));
    },
    captains: () => {
      const national = d.kind === "national";
      $("#bBody").innerHTML = `<section class="panel pad"><div class="ph">Captains <span class="saveState" id="capSave"></span></div>
        <p class="sub2">${national ? "One captain per format, from that format's squad or its open shortlist. A captain cannot be dropped from a squad: change him here first." : "One captain per format, from your registered players."}
        A change takes effect at once and the old captain remembers it.</p>
        <table class="t"><thead><tr><th>Format</th><th>Captain</th></tr></thead><tbody>
        ${d.captains.map(c => `<tr><td><b>${FMT[c.format]}</b></td><td><select data-cap="${c.format}">${c.captain ? "" : `<option value="" selected>No captain</option>`}${c.options.map(o => `<option value="${o.id}" ${o.id === c.captain ? "selected" : ""}>${esc(o.name)} · ${esc(o.role)}</option>`).join("")}</select></td></tr>`).join("")}
        </tbody></table></section>`;
      $$("[data-cap]").forEach(s => s.onchange = () => { if (s.value) order("captain", { player: s.value, format: s.dataset.cap }, $("#capSave")); });
    },
    proposals: () => {
      const open = d.proposals.filter(p => p.status === "open"), past = d.proposals.filter(p => p.status !== "open");
      const other = d.scopes.filter(s => !s.scope.startsWith("domestic:")), dom = d.scopes.some(s => s.scope.startsWith("domestic:"));
      const sure = c => c == null ? "" : c < 0.34 ? "open to persuasion" : c < 0.67 ? "leaning" : "firm";
      const motion = p => {
        const S = vstate("motion" + p.id, { all: false });
        const rows = S.all ? p.members : p.members.slice(0, 14);
        return `<section class="panel pad" style="margin-bottom:14px"><div class="compHead"><h3 style="margin:0">${esc(p.text)}</h3>${STATUS_CHIP(p.status)}</div>
        <div class="sub2">${esc(p.body)} · raised by ${esc(p.proposer_name)} · decided at the start of next season · needs more than ${Math.round(p.need * 100)}% of the vote</div>
        <div class="bar2" style="display:flex;height:10px;border-radius:6px;overflow:hidden;margin:10px 0 4px;background:var(--raise)">
          <i style="width:${100 * p.yes}%;background:var(--accent)"></i><i style="flex:1"></i><i style="width:${100 * p.no}%;background:var(--orange)"></i></div>
        <div class="sub2">Yes ${Math.round(100 * p.yes)}% · No ${Math.round(100 * p.no)}% · ${p.chance >= 0.5 ? "passing" : "failing"} as it stands</div>
        ${p.can_vote ? `<div style="margin:8px 0">Your vote: <button class="sm ${p.my_vote === "yes" ? "" : "ghost"}" data-vote="${p.id}|yes">Yes</button> <button class="sm ${p.my_vote === "no" ? "" : "ghost"}" data-vote="${p.id}|no">No</button></div>` : ""}
        <table class="t" style="margin-top:6px"><thead><tr><th>Member</th><th class="num">Vote share</th><th>Vote</th><th>How sure</th><th>Lobby</th></tr></thead><tbody>
        ${rows.map(m => `<tr class="${m.id === d.team ? "mine" : ""}"><td>${esc(m.name)}${m.proposer ? ` <span class="faint">proposer</span>` : ""}${m.lobbied.length ? ` <span class="faint">lobbied</span>` : ""}</td>
          <td class="num">${(100 * m.share).toFixed(1)}%</td><td>${m.vote ? `<span class="${m.vote === "yes" ? "win" : "loss"}">${m.vote}</span>` : `<span class="faint">abstains</span>`}</td>
          <td class="sub2">${m.managed ? "a manager's side" : esc(sure(m.certainty))}</td>
          <td>${m.lobby_cost != null ? `<button class="sm ghost" data-lobby="${p.id}|${m.id}|${m.vote === "yes" ? "no" : "yes"}">Turn to ${m.vote === "yes" ? "no" : "yes"} ◆${m.lobby_cost}</button>` : ""}</td></tr>`).join("")}</tbody></table>
        ${p.members.length > 14 ? `<button class="sm ghost" data-allm="${p.id}">${S.all ? "Show fewer" : `Show all ${p.members.length} members`}</button>` : ""}</section>`;
      };
      $("#bBody").innerHTML = `<div class="grid"><div class="s7">${open.map(motion).join("") || `<section class="panel pad empty">No open motions in your bodies.</section>`}
        <section class="panel pad"><div class="ph">Decided</div><table class="t"><thead><tr><th>Motion</th><th>Body</th><th class="num">Vote</th><th>Result</th></tr></thead><tbody>
        ${past.map(p => `<tr><td>${esc(p.text)}</td><td class="sub2">${esc(p.body)}</td><td class="num">${p.support != null ? Math.round(p.support * 100) + "%" : ""}</td><td>${STATUS_CHIP(p.status)}</td></tr>`).join("")
          || `<tr><td colspan="4" class="empty">Nothing decided yet.</td></tr>`}</tbody></table></section></div>
        <section class="panel pad s5"><div class="ph">Raise a motion</div>
          <p class="sub2">Cricket's rules are decided by its bodies: the ICC (every board; the Big Three's votes count most), each board's domestic game (the board holds half the vote, its clubs share the rest) and each league (its board and franchises).
          A motion is raised in the first ${d.open_weeks} weeks of the season and decided at the start of the next by weighted vote. Lobby members to turn their votes: the surer they are and the bigger their vote, the more it costs.</p>
          ${dom ? `<p class="sub2">Your domestic game's rules are changed on the <a data-nav="domestic">Domestic</a> page's control panel.</p>` : ""}
          ${!d.motions_open ? `<div class="empty">Motions open again at the start of next season (this is week ${d.season_week} of the season).</div>` : other.length || !dom ? proposeForm(other) : ""}</section></div>`;
      $$("[data-vote]").forEach(b => b.onclick = () => { const [id, v] = b.dataset.vote.split("|"); order("vote", { team: d.team, id, vote: v }).then(refresh); });
      $$("[data-lobby]").forEach(b => b.onclick = () => { const [id, target, side] = b.dataset.lobby.split("|"); order("lobby", { team: d.team, id, target, side }).then(refresh); });
      $$("[data-allm]").forEach(b => b.onclick = () => { const S = vstate("motion" + b.dataset.allm, { all: false }); S.all = !S.all; saveUI(); T.proposals(); });
      if (d.motions_open) bindProposeForm({ ...d, scopes: other });
    },
    tours: () => {
      $("#bBody").innerHTML = `<div class="grid"><section class="panel pad s7"><div class="ph">Series proposals</div>
        <table class="t"><thead><tr><th>Series</th><th>Matches</th><th>Starts</th><th>Status</th><th></th></tr></thead><tbody>
        ${d.tours.map(t => `<tr><td>${esc(t.opponent_name)} ${t.host === t.opponent ? "host" : "visit"} ${t.mine ? "(your proposal)" : `<span class="faint">proposed by ${esc(t.proposer_name)}</span>`}</td>
          <td class="sub2">${["test", "odi", "t20"].filter(f => t.counts[f]).map(f => `${t.counts[f]} ${FMT[f]}`).join(", ")}</td><td>${fmtShort(t.start)} ${t.start.season}</td>
          <td>${STATUS_CHIP(t.status)}${t.chance != null && t.status === "open" && t.mine ? ` <span class="faint">${Math.round(t.chance * 100)}%</span>` : ""}</td>
          <td>${t.status === "open" && !t.mine ? `<button class="sm" data-treply="${t.id}|yes">Accept</button> <button class="sm ghost" data-treply="${t.id}|no">Decline</button>` : ""}</td></tr>`).join("")
          || `<tr><td colspan="5" class="empty">No series proposed.</td></tr>`}</tbody></table></section>
        <section class="panel pad s5"><div class="ph">Arrange an extra series</div>
          <p class="sub2">Open the Calendar and drag across free weeks on your row. You see which boards are free then, what the series
          would earn or cost, and how likely they are to agree. It costs from ◆${d.tour_cost} influence, more if the other board is
          reluctant or the window is sensitive (a franchise league, an ICC event, a crowded year), and they answer at once.</p>
          ${d.kind === "national" ? `<button class="go" data-nav="calendar" data-params='{"tab":"programme"}'>Open the calendar</button>` : `<div class="empty">Only national boards arrange series.</div>`}</section></div>`;
      $$("[data-treply]").forEach(b => b.onclick = () => { const [id, a] = b.dataset.treply.split("|"); order("tour_reply", { board: d.team, id, answer: a }).then(refresh); });
    },
    lobby: () => {
      const L = d.lobby;
      $("#bBody").innerHTML = `<section class="panel pad"><div class="ph">Lobby for the next Future Tours Programme</div>
        <p class="sub2">Each lobby is resolved when the next cycle is generated. Failed disruptive lobbies cost goodwill with the other boards.</p>
        <div class="form"><label>Type <select id="lbT">${Object.entries(L.costs).map(([k, c]) => `<option value="${k}">${k.replace(/_/g, " ")} (◆${c})</option>`).join("")}</select></label>
        <label>Opponent <select id="lbO">${d.boards.map(b => `<option value="${b.id}">${esc(b.name)}</option>`).join("")}</select></label>
        <label>Format <select id="lbF">${FMTS.map(f => `<option value="${f}">${FMT[f]}</option>`).join("")}</select></label>
        <label>Event <select id="lbE">${L.events.map(e => `<option value="${e.id}">${esc(e.name)}</option>`).join("")}</select></label>
        <label>Weeks <input id="lbW" placeholder="30-36"></label><button class="go" id="lbGo">Lobby</button></div>
        <div class="ph" style="margin-top:14px">Pending lobbies</div>${L.pending.map(l => `<div class="sub2">${esc(JSON.stringify(l))}</div>`).join("") || `<div class="empty">None.</div>`}</section>`;
      $("#lbGo").onclick = () => {
        const t = $("#lbT").value, o = $("#lbO").value, lb = { board: d.team, type: t };
        if (t === "request_series") Object.assign(lb, { home: d.team, away: o, tests: 3, odis: 3, t20is: 3 });
        if (t === "block_tour") Object.assign(lb, { home: d.team, away: o });
        if (t === "format_bias") Object.assign(lb, { format: $("#lbF").value, factor: 1.5 });
        if (t === "host_event") lb.event = $("#lbE").value;
        if (t === "protect_window") { const [a, b] = ($("#lbW").value || "30-36").split("-").map(Number); lb.weeks = [[a, b || a]]; }
        order("ftp_lobby", lb).then(refresh);
      };
    },
  };
  const draw = () => (T[S.tab] || T.overview)();
  $$("#bTabs button").forEach(b => b.onclick = () => { S.tab = b.dataset.t; saveUI(); $$("#bTabs button").forEach(x => x.classList.toggle("on", x === b)); draw(); });
  bindPending(); draw();
}
function proposeForm(scopes, pre = {}) {
  if (!scopes.length) return `<div class="empty">Your side has no say over any rules.</div>`;
  return `<div class="form"><label>Rules of <select id="pScope">${scopes.map(s => `<option value="${s.scope}" ${s.scope === pre.scope ? "selected" : ""}>${esc(s.label)}</option>`).join("")}</select></label>
    <label>Rule <select id="pRule"></select></label><label>New value <span id="pValBox"></span></label>
    <div class="sub2" id="pCost"></div><button class="go" id="pGo">Propose</button></div>`;
}
function bindProposeForm(d, pre = {}) {
  if (!$("#pScope")) return;
  const scope = () => d.scopes.find(s => s.scope === $("#pScope").value);
  const rule = () => scope().rules.find(r => r.rule === $("#pRule").value);
  const drawRules = () => { $("#pRule").innerHTML = scope().rules.map(r => `<option value="${r.rule}" ${r.rule === pre.rule ? "selected" : ""}>${esc(r.label || r.rule)} (now ${esc(String(r.current))})</option>`).join(""); drawVal(); };
  const drawVal = () => {
    const r = rule(), s = scope();
    $("#pValBox").innerHTML = r.options ? `<select id="pVal">${r.options.map(o => `<option value='${JSON.stringify(o)}'>${esc(String((r.labels || {})[o] ?? o))}</option>`).join("")}</select>`
      : `<input id="pVal" type="number" ${r.min != null ? `min="${r.min}"` : ""} ${r.max != null ? `max="${r.max}"` : ""} value="${r.current ?? 0}">`;
    showCost(r.cost, r.cost);
    $("#pVal").onchange = $("#pVal").oninput = priceIt;
    priceIt();
  };
  const showCost = (c, full, lean, need) => { const s = scope();
    $("#pCost").innerHTML = `Raising it costs ◆${c} (bigger changes cost more). Your side holds ${(100 * s.my_share).toFixed(1)}% of the vote in ${esc(s.label)} (${s.members} members).`
      + (lean != null ? ` As things stand about ${Math.round(100 * lean)}% would back it; it needs more than ${Math.round(100 * need)}%.` : ""); };
  let seq = 0;
  const priceIt = async () => {
    const r = rule(), raw = $("#pVal").value, my = ++seq;
    const value = r.options ? raw : JSON.stringify(Number(raw));
    try { const c = await api(`/api/org/proposal_cost?scope=${encodeURIComponent(scope().scope)}&rule=${encodeURIComponent(r.rule)}&value=${encodeURIComponent(value)}`);
      if (my === seq) showCost(c.cost, c.cost_full_support, c.lean_yes, c.need); } catch (e) { if (my === seq) $("#pCost").textContent = e.message; }
  };
  $("#pScope").onchange = drawRules; $("#pRule").onchange = drawVal; drawRules();
  $("#pGo").onclick = () => {
    const r = rule(), raw = $("#pVal").value, value = r.options ? JSON.parse(raw) : Number(raw);
    order("proposal", { team: d.team, scope: scope().scope, rule: r.rule, value }).then(refresh);
  };
}

// ═══ FINANCES ════════════════════════════════════════════════════════════════════════════════════════════════════════
const LEVER = { staff: ["Coaching staff", "Training gains"], facilities: ["Facilities", "Player development"], academy: ["Academy", "Quality of the youth intake"],
  marketing: ["Marketing", "Fan growth"], domestic_grants: ["Grants to domestic clubs", "Clubs' budgets and the domestic level"], wages: ["Wage budget", "A ceiling the board expects you to keep to"] };
async function financesView(_, tk) {
  const d = await api("/api/org/finances");
  if (stale(tk)) return;
  crumbs(["Finances"]);
  const cats = Object.entries(d.ledger), inc = cats.filter(([, v]) => v > 0), exp = cats.filter(([, v]) => v < 0);
  const total = xs => xs.reduce((a, [, v]) => a + v, 0);
  const rows = [...Object.keys(d.levers), ...Object.keys(d.extra), "wages"];
  const scale = d.scale > 1.005 ? `spending ${Math.round((d.scale - 1) * 100)}% over the defaults while cash is above it` : d.scale < 0.995 ? `spending ${Math.round((1 - d.scale) * 100)}% under the defaults until cash is back up to it` : "spending the defaults";
  const pilot = d.autopilot
    ? `<div class="sub2" style="margin-bottom:10px"><span class="chip acc">Autopilot on</span> The finance director sets the budget each season from what you earn, keeping a reserve of ${money(d.reserve)} (${scale}). Change any line to take over.</div>`
    : `<div class="sub2" style="margin-bottom:10px;display:flex;gap:8px;align-items:center"><span class="chip">Autopilot off</span> You set the budget. <button class="sm" id="budAuto" style="margin-left:auto">Hand it back to autopilot</button></div>`;
  $("#view").innerHTML = `<div class="pageHead"><div><h1>Finances</h1><div class="sub">Season ${d.season}-${String((d.season + 1) % 100).padStart(2, "0")}, week ${d.week} of 52. Budgets are yearly amounts and save as you change them.</div></div></div>
    <section class="panel pad" style="margin-bottom:16px"><div class="kpis">
      <div class="kpi"><div class="k">Cash</div><div class="v ${d.cash < 0 ? "loss" : ""}">${money(d.cash)}</div><div class="sub2">${d.cash < 0 ? "debt (interest charged)" : "in the bank"}</div></div>
      <div class="kpi"><div class="k">Normal revenue</div><div class="v">${money(d.normal)}</div><div class="sub2">your size: ${money(d.earned)} earned this season</div></div>
      <div class="kpi"><div class="k">Wage bill</div><div class="v">${money(d.wage_bill)}</div><div class="sub2">budget ${money(d.budget.wages)}</div></div>
      <div class="kpi"><div class="k">Fans</div><div class="v">${d.fans.toFixed(0)}</div><div class="sub2">${d.fans >= d.fans_start ? "+" : ""}${(d.fans - d.fans_start).toFixed(1)} since the start</div></div>
    </div></section>
    <div class="grid"><section class="panel pad s7"><div class="ph">Budget <span class="saveState" id="budSave"></span></div>${pilot}
      <table class="t"><thead><tr><th>Line</th><th class="num" title="What was spent at the start: it holds a level at 50">Start</th><th class="num" title="What the autopilot would spend this season">Autopilot</th><th>Yearly ($M)</th><th>Level</th><th>Feeds</th></tr></thead><tbody>
      ${rows.map(k => { const L = d.levers[k] || d.extra[k] || { spend: d.budget.wages, auto: d.auto_wages };
        return `<tr><td>${LEVER[k][0]}</td><td class="num sub2">${L.start != null ? money(L.start) : "–"}</td><td class="num sub2">${L.auto != null ? money(L.auto) : "–"}</td>
          <td><input type="number" step="0.01" min="0" data-bud="${k}" value="${(L.spend / 1e6).toFixed(2)}" style="width:96px"></td>
          <td>${L.level != null ? `${bar(L.level)} <span class="mono">${L.level.toFixed(0)}</span><span class="faint"> → ${L.target.toFixed(0)}</span>` : L.target != null ? `<span class="faint">target ${L.target.toFixed(0)}</span>` : ""}</td>
          <td class="sub2">${LEVER[k][1]}</td></tr>`; }).join("")}</tbody></table>
      <p class="sub2" style="margin-top:8px">A lever's 50 is what was spent on it at the start; double that and the level heads for 100, about a quarter of the way each season.
      Normal revenue follows what you earn, and the autopilot's budget follows normal revenue, so a side that grows (fans, a bigger ground, titles, full membership) builds its levels up.
      Facilities change development by up to ±${Math.round(d.effects.facilities_dev * 100)}%, coaching staff training by ±${Math.round(d.effects.staff_training * 100)}%.</p></section>
    <section class="panel pad s5"><div class="ph">This season</div>
      <table class="t"><tbody>${inc.map(([k, v]) => `<tr><td>${esc(k.replace(/_/g, " "))}</td><td class="num win">${money(v)}</td></tr>`).join("")}
      <tr><td><b>Income</b></td><td class="num"><b>${money(total(inc))}</b></td></tr>
      ${exp.map(([k, v]) => `<tr><td>${esc(k.replace(/_/g, " "))}</td><td class="num loss">${money(v)}</td></tr>`).join("")}
      <tr><td><b>Expenses</b></td><td class="num"><b>${money(total(exp))}</b></td></tr><tr><td><b>Result</b></td><td class="num"><b class="${total(cats) < 0 ? "loss" : "win"}">${money(total(cats))}</b></td></tr></tbody></table></section>
    <section class="panel pad s12"><div class="ph">History</div><table class="t"><thead><tr><th>Season</th><th class="num">Revenue</th><th class="num">Expenses</th><th class="num">Result</th><th class="num">Cash</th><th class="num">Fans</th><th class="num">Won</th><th class="num">Influence</th><th class="num">Confidence</th></tr></thead><tbody>
      ${d.history.slice().reverse().map(h => `<tr><td>${h.season}</td><td class="num">${money(h.revenue)}</td><td class="num">${money(h.expenses)}</td><td class="num ${h.profit < 0 ? "loss" : "win"}">${money(h.profit)}</td>
        <td class="num">${money(h.cash)}</td><td class="num">${h.fans.toFixed(0)}</td><td class="num">${h.won}/${h.played}</td><td class="num">${h.influence.toFixed(0)}</td><td class="num">${h.confidence.toFixed(0)}</td></tr>`).join("")
        || `<tr><td colspan="9" class="empty">The first season's accounts close in week 52.</td></tr>`}</tbody></table></section></div>`;
  let t = null;
  const persist = async () => {
    clearTimeout(t); FLUSH.delete(persist);
    const b = {}; $$("[data-bud]").forEach(i => b[i.dataset.bud] = Math.round(+i.value * 1e6));
    await order("budget", b, $("#budSave"));
    if (d.autopilot) refresh();                      // taking over switches autopilot off: show it
  };
  $$("[data-bud]").forEach(i => i.oninput = () => { $("#budSave").textContent = "Saving…"; $("#budSave").className = "saveState"; clearTimeout(t); FLUSH.add(persist); t = setTimeout(persist, 600); });
  if ($("#budAuto")) $("#budAuto").onclick = async () => { await order("budget", { autopilot: true }, $("#budSave")); refresh(); };
}

// ═══ CONTRACTS ═══════════════════════════════════════════════════════════════════════════════════════════════════════
const DEMAND = { pay_rise: "a pay rise", regular_place: "a regular place", captaincy: "the captaincy", investment: "investment in facilities" };
async function contractsView(_, tk) {
  const S = vstate("contracts", { sort: "standing", dir: -1 });
  const d = await api("/api/org/contracts");
  if (stale(tk)) return;
  crumbs(["Contracts"]);
  const nat = d.kind === "national";
  const dem = d.demands.length ? `<section class="panel pad" style="margin-bottom:16px"><div class="ph">Renewal terms</div>
    <p class="sub2">Each will sign only on his terms. For a contract ending this season: refused or unanswered by the end of the season, he leaves. For an extension: refused or unanswered within 4 weeks, he stays on his current contract.</p>${d.demands.map(x =>
    `<div style="display:flex;gap:8px;align-items:center;padding:4px 0"><a class="pname" data-player="${x.player}">${esc(x.name)}</a><span class="sub2">${x.extension ? `to extend (${x.extension.years} yr${x.extension.years > 1 ? "s" : ""} at ${money(x.extension.wage)})` : "to renew"} wants ${DEMAND[x.kind] || x.kind}${x.kind === "pay_rise" && x.wage ? ` (${money(x.wage)} a season)` : ""}</span>
      <span style="margin-left:auto"></span><button class="sm" data-dem="${x.id}|accept">Accept</button><button class="sm ghost" data-dem="${x.id}|appease" title="${x.extension ? "Spend influence to talk him into signing the extension as offered" : "Spend influence to talk him into signing on the usual terms"}">Appease</button>
      <button class="sm ghost" data-dem="${x.id}|refuse" title="${x.extension ? "He stays on his current contract" : "He leaves when his contract ends"}">Refuse</button></div>`).join("")}</section>` : "";
  const RWHY = { age: "feels his age", opportunity: "has lost his place", workload: "wants to manage his workload",
    money: "is drawn to franchise cricket", relation: "has fallen out with the board", high: "wants to go out on a high" };
  const RFMT = { test: "Test", odi: "ODI", t20: "T20I" };
  const ret = nat && d.retire_talks && d.retire_talks.length ? `<section class="panel pad" style="margin-bottom:16px"><div class="ph">Thinking of retiring</div>
    <p class="sub2">Each decides at the end of the season. You can answer each once: the answer that meets his reason works best; a talk (influence) cuts any reason and mends a soured relationship.</p>${d.retire_talks.map(x =>
    `<div style="display:flex;gap:8px;align-items:center;padding:4px 0;flex-wrap:wrap"><a class="pname" data-player="${x.player}">${esc(x.name)}</a><span class="sub2">from ${RFMT[x.format]}s: he ${RWHY[x.reason] || x.reason} (${Math.round(100 * x.chance)}% likely)</span>
      <span style="margin-left:auto"></span>${x.contracted ? `<button class="sm${x.reason === "money" ? "" : " ghost"}" data-ret="${x.id}|pay_rise" title="Raise his central contract retainer">Pay rise</button>` : ""}
      <button class="sm${x.reason === "workload" ? "" : " ghost"}" data-ret="${x.id}|rest" title="He skips bilateral ${RFMT[x.format]}s next season and plays the ICC events">Workload deal</button>
      <button class="sm${x.reason === "opportunity" ? "" : " ghost"}" data-ret="${x.id}|place" title="Promise him a place in the ${RFMT[x.format]} squad">Promise a place</button>
      <button class="sm${["age", "relation", "high"].includes(x.reason) ? "" : " ghost"}" data-ret="${x.id}|talk" title="Spend influence to talk him round">Talk</button>
      <button class="sm ghost" data-ret="${x.id}|let_go" title="Leave the decision to him">Let him decide</button></div>`).join("")}</section>` : "";
  let head = "";
  if (nat) {
    head = `<section class="panel pad" style="margin-bottom:16px"><div class="ph">Central contracts</div><div class="kpis">${d.grades.map(g => {
      const used = d.players.filter(p => p.grade === g.grade).length;
      return `<div class="kpi"><div class="k">Grade ${g.grade}</div><div class="v">${used}<small> / ${g.n}</small></div><div class="sub2">${money(g.retainer)} a year</div></div>`; }).join("")}</div>
      <p class="sub2" style="margin-top:8px">Players compare their grade with what they think they deserve. Uncontracted players feel less pull to national duty. ${d.declined.length ? `Declined this season: ${d.declined.length}.` : ""}</p>
      ${d.real ? `<p class="sub2">Starting list: the real ${esc(d.real.period)} contracts. Pay is ${esc(d.real.pay)}: ${esc(d.real.note)}</p>` : `<p class="sub2">No reliable real list was found for this board, so its contracts are generated by the game.</p>`}</section>
      <section class="panel pad" style="margin-bottom:16px"><div class="ph">NOC policy <span class="saveState" id="nocSave"></span></div><div class="form">
      ${d.leagues.map(lg => `<label>${esc(lg.toUpperCase())} <select data-noc="${lg}">${["always", "no_clash", "core_no_clash", "never"].map(p => `<option ${(d.noc[lg] || d.noc.default) === p ? "selected" : ""}>${p}</option>`).join("")}</select></label>`).join("")}
      <label>Max foreign leagues <input type="number" id="nocMax" min="0" max="12" value="${d.noc.max_foreign_leagues ?? 3}"></label></div></section>`;
  } else if (d.kind === "franchise") {
    const R = d.rules, bk = d.book || {};
    head = `<section class="panel pad" style="margin-bottom:16px"><div class="ph">${esc(d.league.toUpperCase())} ${d.edition}: ${esc(R.mechanism)}${d.mega ? " (mega year)" : ""} · market stage ${esc(d.market)}</div>
      <div class="kpis"><div class="kpi"><div class="k">Purse left</div><div class="v">${money(bk.purse)}</div><div class="sub2">of ${money(R.purse)}</div></div>
      <div class="kpi"><div class="k">Squad</div><div class="v">${bk.count}<small> / ${R.squad_max}</small></div><div class="sub2">minimum ${R.squad_min}</div></div>
      <div class="kpi"><div class="k">Overseas</div><div class="v">${bk.overseas}<small> / ${R.overseas_squad}</small></div><div class="sub2">${R.overseas_xi} in the XI</div></div>
      <div class="kpi"><div class="k">Retentions</div><div class="v" style="font-size:18px">${d.retention ? (d.retention.submitted ? "Submitted" : "Due") : "Closed"}</div>
        <div class="sub2">${d.retention && d.retention.deadline ? `by ${esc(d.retention.deadline)} · ` : ""}<a data-nav="retentions">open Retentions</a></div></div></div></section>`;
  }
  const cols = nat ? [["name", "Player"], ["age", "Age", "num"], ["role", "Role"], ["z", "z", "num"], ["", "Expected"], ["grade", "Grade"], ["wage", "Salary", "num"], ["relation", "Relation"], ["", "Drivers"], ["", "Main issue"]]
    : [["name", "Player"], ["age", "Age", "num"], ["role", "Role"], ["wage", "Wage", "num"], ["value", "Worth", "num"], ["until", "Until", "num"], ["relation", "Relation"], ["", "Drivers"], ["", "Main issue"], ["", d.kind === "franchise" ? "" : "At expiry"], ["", ""]];
  $("#view").innerHTML = `<div class="pageHead"><div><h1>Contracts</h1><div class="sub">${nat ? "Central contracts and NOCs." : `Wage bill ${money(d.wage_bill)} of a ${money(d.wage_budget)} budget.`}</div></div></div>
    ${pendingPanel(d.pending)}${dem}${ret}${head}<div class="tableWrap"><table class="t" id="ctT"></table></div>`;
  const val = (p, k) => p[k];
  const draw = () => {
    const rows = d.players.slice().sort((a, b) => S.dir * cmp(val(a, S.sort), val(b, S.sort)));
    $("#ctT").innerHTML = sortHead(cols, S) + "<tbody>" + rows.map(p => {
      const name = `<a class="pname" data-player="${p.id}">${esc(p.name)}</a>${p.captain.length ? ` <span class="chip acc" title="Captain">C</span>` : ""}${p.demands.length ? ` <span class="chip warn" title="Has named his terms for a new contract">terms</span>` : ""}`
        + (p.rec && p.rec.m ? `<div class="pcRec">${FMT[p.rec_fmt]} ${recLine(p.rec)}</div>` : "");
      if (nat) return `<tr><td>${name}</td><td class="num">${num(p.age)}</td><td class="sub2">${esc(p.role)}</td><td class="num">${p.z.toFixed(2)}</td>
        <td class="sub2">${d.expected[p.id] || "–"}</td><td><select data-grade="${p.id}">${["", ...d.grades.map(x => x.grade)].map(g => `<option value="${g}" ${(p.grade || "") === g ? "selected" : ""}>${g || "—"}</option>`).join("")}</select></td><td class="num">${p.grade ? money(p.wage) : `<span class="faint">–</span>`}</td>
        <td>${relChip(p.relation)}</td><td>${drvBars(p.drivers)}</td><td>${issueChip(p.issue)}${p.wants ? ` <span class="chip" title="Wants an NOC">${esc(p.wants.toUpperCase())}</span>` : ""}${p.quit_risk ? ` <span class="chip bad">may quit</span>` : ""}</td></tr>`;
      const exp = p.until != null && p.until <= d.season;
      const adv = d.advice[p.id];
      const atExp = d.kind === "franchise" ? ""
        : exp ? `<select data-renew="${p.id}"><option value="renew" ${(p.renewal || (adv ? "renew" : "release")) === "renew" ? "selected" : ""}>Renew${adv ? " (advised)" : ""}</option><option value="release" ${(p.renewal || (adv ? "renew" : "release")) === "release" ? "selected" : ""}>Let go${adv === false ? " (advised)" : ""}</option></select>` : `<span class="faint">–</span>`;
      return `<tr><td>${name}</td><td class="num">${num(p.age)}</td><td class="sub2">${esc(p.role)}</td><td class="num">${money(p.wage)}${p.short ? ` <span class="faint">short</span>` : ""}</td>
        <td class="num ${p.value > (p.wage || 0) * 1.2 ? "win" : ""}">${money(p.value)}</td><td class="num">${num(p.until)}</td><td>${relChip(p.relation)}</td><td>${drvBars(p.drivers)}</td>
        <td>${issueChip(p.issue)}</td><td>${atExp}</td><td><button class="sm ghost" data-ext="${p.id}">Extend</button></td></tr>`;
    }).join("") + "</tbody>";
    bindSort($("#ctT"), S, draw, { name: 1, role: 1 });
    $$("[data-grade]").forEach(s => s.onchange = () => order("central_contracts", { board: d.team, grades: { [s.dataset.grade]: s.value || null } }));
    $$("[data-renew]").forEach(s => s.onchange = () => order("renewal", { player: s.dataset.renew, choice: s.value }));
    $$("[data-ext]").forEach(b => b.onclick = () => offerModal(d.players.find(p => p.id === b.dataset.ext), d.team, true));
  };
  $$("[data-ret]").forEach(b => b.onclick = () => { const [id, a] = b.dataset.ret.split("|"); order("retire_talk", { id, answer: a }).then(refresh); });
  $$("[data-dem]").forEach(b => b.onclick = () => { const [id, a] = b.dataset.dem.split("|"); order("demand_reply", { id, answer: a }).then(refresh); });
  $$("[data-noc]").forEach(s => s.onchange = () => order("noc_policy", { league: s.dataset.noc, policy: s.value }, $("#nocSave")));
  if ($("#nocMax")) $("#nocMax").onchange = e => order("noc_policy", { max_foreign_leagues: +e.target.value }, $("#nocSave"));
  bindPending(); draw();
}
function offerModal(p, team, extension = false) {
  modal(`<div class="ph">${extension ? "Extend" : "Offer a contract to"} ${esc(p.name)}</div>
    <p class="sub2">Worth about ${money(p.value)} a season to you. Players weigh the money (against their worth), their chance of a regular place, your stage and recent success, their relationship with you and your reputation as an employer.</p>
    <div class="form"><label>Wage ($k a season) <input type="number" id="ofW" value="${Math.round((p.value || 10000) / 1000)}" min="1"></label>
    <label>Years <input type="number" id="ofY" value="2" min="1" max="5"></label><button class="go" id="ofGo">${extension ? "Offer extension" : "Make offer"}</button></div>`);
  $("#ofGo").onclick = () => { order("contract_offer", { team, player: p.id, wage: +$("#ofW").value * 1000, years: +$("#ofY").value }); closeModal(); };
}

// ═══ RETENTIONS (a franchise before its league's market) ══════════════════════════════════════════════════════════════
// Everyone is kept until the manager unticks him (in a mega year: his scouts' advice, within the limits). Each change
// saves at once and is checked against the league's rules; the list is confirmed with Submit before the deadline.
const RET_ATTRS = ["ability", "tempo", "power", "rotation", "vs_pace", "vs_spin", "attack", "control", "phase_pp", "phase_mid", "phase_death"];
const statOr = (v, d = 0) => v == null ? `<span class="dash">–</span>` : typeof v === "number" ? (Number.isInteger(v) ? v : v.toFixed(d)) : esc(v);
async function retentionsView(_, tk) {
  const S = vstate("retain", { show: "stats", sort: "value", dir: -1 });
  let d;
  try { d = await api("/api/org/retentions"); } catch (e) {
    crumbs(["Retentions"]);
    $("#view").innerHTML = `<div class="pageHead"><div><h1>Retentions</h1></div></div><section class="panel pad"><div class="empty">${esc(e.message)}. Retentions are for franchises before their league's auction or draft.</div></section>`;
    return;
  }
  if (stale(tk)) return;
  INR_PER_USD = d.rate || INR_PER_USD;
  crumbs([["Contracts", "contracts"], "Retentions"]);
  const editable = ["pending", "window"].includes(d.stage);
  const keep = new Set(d.keep);
  const draw = () => {
    const kept = d.players.filter(p => keep.has(p.id) || !p.covered);
    const os = kept.filter(p => p.overseas).length, capped = d.players.filter(p => keep.has(p.id) && p.capped).length;
    const nKeep = d.players.filter(p => keep.has(p.id)).length;
    const rule = d.mega
      ? `Mega auction year: every contract ends. Keep up to ${d.max}${d.max_capped != null ? ` (at most ${d.max_capped} capped, ${d.max_uncapped} uncapped)` : ""}.
         ${d.costs.length ? `Retention slabs ${d.costs.map(money).join(", ")}${d.uncapped_cost ? `; uncapped players ${money(d.uncapped_cost)} each` : ""}: the most valuable player takes the first slab.` : ""}
         ${d.rtm ? `Each retention you do not use becomes a right-to-match card in the auction.` : ""}`
      : d.open ? `Keep anyone you like on his current contract. Anyone you untick is released into the auction, at no cost to you.`
      : `Players whose contracts end can be kept (up to ${d.max}); the rest of the squad stays under contract.`;
    const when = d.deadline ? `Submit by <b>${esc(d.deadline)}</b>${d.market ? ` · the ${esc(d.league_name)} auction is in the week of ${esc(d.market)}` : ""}.`
      : editable ? `The retention window opens ${d.weeks.window} weeks before the ${esc(d.league_name)}; the deadline is ${d.weeks.retention} weeks before it and the auction ${d.weeks.market}.`
      : "The deadline has passed.";
    $("#view").innerHTML = `<div class="pageHead"><div><h1>Retentions</h1><div class="sub">${esc(d.league_name)} ${d.edition} · ${d.mega ? "mega auction" : d.open ? "mini auction" : "market"} · ${esc(d.stage === "window" ? "window open" : d.stage)}</div></div>
        <div class="right">${curToggle()}</div></div>
      ${pendingPanel(d.pending)}
      <section class="panel pad" style="margin-bottom:16px;${editable && !d.submitted ? "border-color:var(--mineLine)" : ""}">
        <div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap"><div class="ph" style="margin:0">${when}</div>
          <span style="margin-left:auto"></span>
          ${editable ? `<span class="chip ${d.submitted ? "good" : "warn"}">${d.submitted ? "Submitted" : "Not submitted"}</span>
            <button class="go" id="retSubmit" ${d.error ? "disabled" : ""}>${d.submitted ? "Submitted ✓" : "Submit retentions"}</button>` : ""}</div>
        <p class="sub2" style="margin:8px 0 0">${rule}${editable && d.submitted ? " You can still change the list until the deadline." : ""}</p>
        ${d.error ? `<p class="loss" style="margin:6px 0 0">${esc(d.error)}</p>` : ""}
        <div class="kpis" style="margin-top:12px">
          <div class="kpi"><div class="k">Kept</div><div class="v">${nKeep}<small>${d.max != null ? ` / ${d.max}` : ` of ${d.players.filter(p => p.covered).length}`}</small></div><div class="sub2">${d.max_capped != null ? `${capped} capped, ${nKeep - capped} uncapped` : `${d.players.filter(p => p.covered).length - nKeep} released`}</div></div>
          <div class="kpi"><div class="k">Purse after</div><div class="v ${d.purse - d.cost < 0 ? "loss" : ""}">${money(d.purse - d.cost)}</div><div class="sub2">of ${money(d.purse)} · ${money(d.cost)} committed</div></div>
          <div class="kpi"><div class="k">Squad</div><div class="v">${d.count}<small> / ${d.squad_max}</small></div><div class="sub2">${Math.max(0, d.squad_max - d.count)} places to fill · min ${d.squad_min}</div></div>
          <div class="kpi"><div class="k">Overseas</div><div class="v ${os > d.overseas_squad ? "loss" : ""}">${os}<small> / ${d.overseas_squad}</small></div><div class="sub2">${Math.max(0, d.overseas_squad - os)} overseas places</div></div>
          ${d.mega && d.rtm != null ? `<div class="kpi"><div class="k">RTM cards</div><div class="v">${d.rtm}</div><div class="sub2">right to match</div></div>` : ""}
        </div>
        ${editable ? `<div class="toolbar" style="margin-top:12px">${d.open ? `<button class="ghost sm" id="retAll">Keep everyone</button>` : ""}
          <button class="ghost sm" id="retAdvice" title="Your scouts' list: the best value for what each player costs">Take the scouts' advice</button>
          ${d.mega ? `<button class="ghost sm" id="retNone">Release everyone</button>` : ""}</div>` : ""}
      </section>
      <div class="toolbar">${seg("retShow", [["stats", "T20 stats"], ["ratings", "T20 ratings"]], S.show)}${numsBox()}
        <span class="sub2" style="margin-left:auto">Stats: all T20 cricket, real and in the game, and in the ${esc(d.league_name)} · ratings 1-99, dashed where the scouts are unsure</span></div>
      <div class="tableWrap"><table class="t" id="retT"></table></div>`;
    const lead = [["", editable ? "Keep" : "Kept"], ["name", "Player", "sticky"], ["age", "Age", "num"], ["role", "Role"], ["wage", "Wage", "num"]];
    if (d.mega) lead.push(["slab", "If kept", "num"]);
    lead.push(["value", "Worth", "num"]);
    const ratingCols = [["bat", "Bat", "num"], ["bowl_r", "Bowl", "num"], ...RET_ATTRS.map(a => [a, ATTR[a], "num"])];
    const statColsR = [["t20.m", "M", "num"], ["t20.runs", "Runs", "num"], ["t20.avg", "Avg", "num"], ["t20.sr", "SR", "num"], ["t20.bwk", "Wkts", "num"],
      ["t20.econ", "Econ", "num"], ["t20.cvap_pd", "Impact/dis", "num"], ["league.m", `${d.league.toUpperCase()} M`, "num"], ["league.runs", "Runs", "num"],
      ["league.sr", "SR", "num"], ["league.bwk", "Wkts", "num"], ["league.econ", "Econ", "num"]];
    const cols = [...lead, ...(S.show === "stats" ? statColsR : ratingCols), ["", ""]];
    const get = (p, k) => k.includes(".") ? (p[k.split(".")[0]] || {})[k.split(".")[1]] : k in p ? p[k] : (p.ratings || {})[k];
    const rows = d.players.slice().sort((a, b) => S.dir * cmp(get(a, S.sort), get(b, S.sort)));
    $("#retT").innerHTML = sortHead(cols, S) + "<tbody>" + rows.map(p => {
      const box = !p.covered ? `<span class="faint" title="Under contract: not part of this decision">contract</span>`
        : editable ? `<input type="checkbox" data-keep="${p.id}" ${keep.has(p.id) ? "checked" : ""}>` : keep.has(p.id) ? "✓" : `<span class="faint">released</span>`;
      const tags = `${p.keeper ? ` <span class="wk">WK</span>` : ""}${p.overseas ? ` <span class="chip" title="Overseas player">OS</span>` : ""}${!p.capped ? ` <span class="chip" title="Has not played international cricket">uncapped</span>` : ""}`;
      const wage = `${money(p.wage)}${p.charge > p.wage + 1 ? ` <span class="faint" title="Bought for ${money(p.charge)}; overseas players in a mini auction earn at most the top retention slab, the purse pays the full price">(${money(p.charge)})</span>` : ""}`;
      const ratings = S.show === "stats" ? statColsR.map(([k]) => `<td class="num">${statOr(get(p, k), k.endsWith("cvap_pd") ? 2 : 1)}</td>`).join("")
        : `<td class="num">${batR(p)}</td><td class="num">${bowlR(p)}</td>` +
          RET_ATTRS.map(a => `<td class="num">${attrR(p, a)}</td>`).join("");
      return `<tr class="${p.covered && !keep.has(p.id) ? "dim" : ""}"><td>${box}</td><td class="sticky"><a class="pname" data-player="${p.id}">${esc(p.name)}</a>${tags}</td>
        <td class="num">${num(p.age)}</td><td class="sub2">${esc(p.role)}</td><td class="num">${wage}</td>${d.mega ? `<td class="num">${p.slab ? money(p.slab) : "–"}</td>` : ""}
        <td class="num ${p.value >= (p.charge || 0) ? "win" : ""}">${money(p.value)}</td>${ratings}
        <td>${p.covered && p.advice !== keep.has(p.id) ? `<span class="chip warn" title="Your scouts would ${p.advice ? "keep" : "release"} him">scouts: ${p.advice ? "keep" : "release"}</span>` : ""}</td></tr>`;
    }).join("") + "</tbody>";
    bindSort($("#retT"), S, draw, { name: 1, role: 1, age: 1 });
    bindSeg("retShow", v => { S.show = v; saveUI(); draw(); });
    bindCur(draw); bindNums(); bindPending();
    const save = async (ids, extra = {}) => {
      const r = await order("retain", Object.assign({ players: ids }, extra));
      if (r) { d = await api("/api/org/retentions"); keep.clear(); d.keep.forEach(x => keep.add(x)); }
      draw();
      ST.retention = ST.retention && Object.assign({}, ST.retention, { submitted: d.submitted }); orgHeader();
    };
    $$("[data-keep]").forEach(c => c.onchange = () => save($$("[data-keep]").filter(x => x.checked).map(x => x.dataset.keep)));
    if ($("#retAll")) $("#retAll").onclick = () => save(d.players.filter(p => p.covered).map(p => p.id));
    if ($("#retNone")) $("#retNone").onclick = () => save([]);
    if ($("#retAdvice")) $("#retAdvice").onclick = () => save(d.players.filter(p => p.covered && p.advice).map(p => p.id));
    if ($("#retSubmit")) $("#retSubmit").onclick = () => save([...keep], { submit: true });
  };
  draw();
}

// ═══ MARKET ══════════════════════════════════════════════════════════════════════════════════════════════════════════
async function marketView(_, tk) {
  const S = vstate("market", { q: "", sort: "value", dir: -1 });
  const d = await api("/api/org/market");
  if (stale(tk)) return;
  crumbs(["Market"]);
  const I_ = d.info;
  let info = "";
  if (I_.kind === "league") {
    const R = I_.rules, bk = I_.book || {};
    info = `<section class="panel pad" style="margin-bottom:16px"><div class="ph">${esc(I_.league_name)} ${I_.edition}: ${esc(R.mechanism)}${I_.mega ? " · mega year" : ""} · stage ${esc(I_.stage)}</div>
      <div class="sub2">Purse ${money(R.purse)} (left ${money(bk.purse)}) · squad ${R.squad_min}-${R.squad_max} (now ${bk.count}) · overseas ${R.overseas_squad} in the squad, ${R.overseas_xi} in the XI ·
      ${R.retentions} retentions in a mega year · contracts ${R.contract_years} year(s)${R.calendar ? ` · retention deadline ${R.calendar.retention} and auction ${R.calendar.market} weeks before the edition` : ` · the market opens ${R.market_lead_weeks} weeks before the edition`}.</div>
      ${R.mechanism === "signing" ? `<p class="sub2">This league signs players directly: make offers below.</p>` : `<p class="sub2">Players join through the ${esc(R.mechanism)}. Direct offers only to replace players while below ${R.squad_min}.</p>`}
      ${d.history.map(h => `<div class="sub2">${esc(h.id)}: ${h.signed} signed, ${money(h.spent)}. Top: ${h.top.slice(0, 3).map(t => `${esc(t[0])} ${money(t[2])}`).join(", ")}</div>`).join("")}</section>`;
  } else if (I_.kind === "free_agency") {
    info = `<section class="panel pad" style="margin-bottom:16px"><div class="ph">Free agents</div><p class="sub2">Players without a club in this domestic game. Offers are answered within a week;
      most sign in the first ${I_.window_weeks} weeks of the season, and contracts end in the last week.</p></section>`;
  } else {
    info = `<section class="panel pad"><div class="ph">National boards do not sign players</div><p class="sub2">Your players are tied to you by nationality; manage them with central contracts and NOCs in Contracts.</p></section>`;
  }
  const room = d.room ? `<section class="panel pad" style="margin-bottom:16px;border-color:var(--mineLine)"><div class="ph">The ${esc(d.room.league.toUpperCase())} ${esc(d.room.kind)} is live</div><button class="go" data-nav="room">Enter the room</button></section>` : "";
  $("#view").innerHTML = `<div class="pageHead"><div><h1>Market</h1></div></div>${pendingPanel(d.pending)}${room}${info}
    ${d.offers.length ? `<section class="panel pad" style="margin-bottom:16px"><div class="ph">Your open offers</div>${d.offers.map(o => `<div class="sub2">${esc(o.name)}: ${money(o.wage)} × ${o.years}</div>`).join("")}</section>` : ""}
    ${I_.kind !== "national" ? `<div class="toolbar"><div class="search"><svg viewBox="0 0 24 24">${I.search}</svg><input id="mkQ" placeholder="Search players" value="${esc(S.q)}"></div></div><div class="tableWrap"><table class="t" id="mkT"></table></div>` : ""}`;
  if (I_.kind === "national") return bindPending();
  const cols = [["name", "Player"], ["age", "Age", "num"], ["role", "Role"], ["nat", "Country"], ["", "Record"], ["z", "Scouts z", "num"], ["value", "Worth", "num"], ["relation", "Relation"], ["", ""]];
  const draw = () => {
    const q = S.q.toLowerCase();
    const rows = d.players.filter(p => !q || p.name.toLowerCase().includes(q)).sort((a, b) => S.dir * cmp(a[S.sort], b[S.sort]));
    $("#mkT").innerHTML = sortHead(cols, S) + "<tbody>" + rows.map(p => `<tr><td><a class="pname" data-player="${p.id}">${esc(p.name)}</a>${p.overseas ? ` <span class="faint">overseas</span>` : ""}</td>
      <td class="num">${num(p.age)}</td><td class="sub2">${esc(p.role)}</td><td class="sub2">${esc(p.nat)}</td><td class="recCell">${p.rec && p.rec.m ? `${FMT[p.rec_fmt]} ${recLine(p.rec)}` : `<span class="dash">–</span>`}</td><td class="num">${p.z.toFixed(2)}</td><td class="num">${money(p.value)}</td>
      <td>${relChip(p.relation)}</td><td><button class="sm" data-offer="${p.id}">Offer</button></td></tr>`).join("") + "</tbody>";
    bindSort($("#mkT"), S, draw, { name: 1 });
    $$("[data-offer]").forEach(b => b.onclick = () => offerModal(d.players.find(p => p.id === b.dataset.offer), ST.team.id));
  };
  let qt; $("#mkQ").oninput = e => { clearTimeout(qt); qt = setTimeout(() => { S.q = e.target.value; saveUI(); draw(); }, 150); };
  bindPending(); draw();
}

// ═══ LIVE ROOM (auction / draft) ═════════════════════════════════════════════════════════════════════════════════════
async function roomView(_, tk) {
  const S = vstate("room", { q: "" });
  const d = (await api("/api/org/room")).room;
  if (stale(tk)) return;
  crumbs([["Market", "market"], "Room"]);
  if (!d) { $("#view").innerHTML = `<section class="panel pad"><div class="empty">No market room is open.</div></section>`; return; }
  drawRoom(d, S);
}
const SET_ROLE = { BA: "batters", AL: "all-rounders", WK: "wicketkeepers", FA: "fast bowlers", SP: "spinners" };
const setName = c => { if (!c) return ""; if (/^ACC\d*$/.test(c)) return `Accelerated round ${c.slice(3)}`.trim(); if (c === "R2") return "Second round"; if (/^M\d/.test(c)) return `Marquee set ${c.slice(1)}`;
  const m = c.match(/^([CU])-(OS|IN)-([A-Z]{2})(\d+)$/); if (!m) return c;
  return `${m[1] === "C" ? "Capped" : "Uncapped"} ${m[2] === "OS" ? "overseas" : "Indian"} ${SET_ROLE[m[3]] || ""} · set ${m[4]}`; };
const CARD_ATTRS = ["ability", "tempo", "power", "vs_pace", "vs_spin", "attack", "control", "phase_pp", "phase_death"];
function roomCard(x, lgName) {
  const t = x.t20 || {}, l = x.league || {}, f = (v, d = 1) => v == null ? "–" : Number.isInteger(v) ? v : v.toFixed(d);
  const rates = `<div class="lvRates" style="margin-top:10px"><span>Bat ${batR(x)}</span><span>Bowl ${bowlR(x)}</span>
      ${CARD_ATTRS.filter(a => (x.ratings || {})[a] != null).map(a => `<span>${ATTR[a]} ${attrR(x, a)}</span>`).join("")}</div>`;
  return `<table class="t" style="margin-top:10px"><thead><tr><th></th><th class="num">M</th><th class="num">Runs</th><th class="num">Avg</th><th class="num">SR</th><th class="num">Wkts</th><th class="num">Econ</th><th class="num">Bowl avg</th></tr></thead><tbody>
      ${[["All T20", t], [lgName, l]].map(([k, v]) => `<tr><td class="sub2">${esc(k)}</td><td class="num">${f(v.m)}</td><td class="num">${f(v.runs)}</td><td class="num">${f(v.avg)}</td><td class="num">${f(v.sr)}</td><td class="num">${f(v.bwk)}</td><td class="num">${f(v.econ, 2)}</td><td class="num">${f(v.bavg)}</td></tr>`).join("")}</tbody></table>${rates}`;
}
// the manager's squad in the room, with an XI he can try out (kept in the view state) to see what he still needs
function squadPanel(d, S) {
  const sq = d.squad || [], ids = new Set(sq.map(x => x.id));
  S.xi = (S.xi || []).filter(x => ids.has(x));
  if (!S.xi.length) S.xi = sq.slice().sort((a, b) => Math.max(b.bat, b.bowl_r) - Math.max(a.bat, a.bowl_r)).slice(0, 11).map(x => x.id);
  const xi = sq.filter(x => S.xi.includes(x.id));
  const bowlers = xi.filter(x => x.bowl_r >= 50), pace = bowlers.filter(x => x.bowl === "pace").length, spin = bowlers.filter(x => x.bowl === "spin").length;
  const bats = xi.map(x => x.bat).sort((a, b) => b - a).slice(0, 7), os = xi.filter(x => x.overseas).length, osMax = d.rules.overseas_xi;
  const need = [xi.length !== 11 && `${xi.length} picked`, !xi.some(x => x.keeper) && "no keeper", bowlers.length < 5 && `${bowlers.length} front-line bowlers`,
    pace < 3 && "pace", spin < 1 && "spin", os > osMax && `${os} overseas (max ${osMax})`,
    bats.length && bats.reduce((a, b) => a + b, 0) / bats.length < 55 && "batting depth"].filter(Boolean);
  return `<section class="panel pad s5"><div class="ph">Your XI <span class="sub2">tick to try one out</span></div>
    <div class="sub2" style="margin-bottom:6px">Top-7 batting ${bats.length ? Math.round(bats.reduce((a, b) => a + b, 0) / bats.length) : "–"} · bowlers ${bowlers.length} (${pace} pace, ${spin} spin) · overseas ${os}/${osMax}
      ${need.length ? `<br><span class="warn">Needs: ${esc(need.join(", "))}</span>` : `<br><span class="win">Balanced</span>`}</div>
    <div class="tableWrap" style="max-height:340px"><table class="t"><tbody>${sq.slice().sort((a, b) => (S.xi.includes(b.id) - S.xi.includes(a.id)) || (b.bat + b.bowl_r - a.bat - a.bowl_r)).map(x =>
      `<tr class="${S.xi.includes(x.id) ? "" : "dim"}"><td><input type="checkbox" data-xi="${x.id}" ${S.xi.includes(x.id) ? "checked" : ""}></td>
        <td><a class="pname" data-player="${x.id}">${esc(x.name)}</a>${x.keeper ? ` <span class="wk">WK</span>` : ""}${x.overseas ? ` <span class="faint">os</span>` : ""}${x.new ? ` <span class="chip good">new</span>` : ""}</td>
        <td class="sub2">${esc(x.role)}</td><td class="recCell">${recLine(x.t20) || `<span class="dash">–</span>`}</td><td class="num">${batR(x)}</td><td class="num">${bowlR(x)}</td></tr>`).join("")}</tbody></table></div></section>`;
}
function rtmPanel(d) {
  const c = d.cur, rt = c.rtm, nm = esc(c.name);
  if (rt.stage === "offer") return `<div class="ph">Right to match</div><p>${esc(rt.winner_name)} have bought ${nm} for <b>${money(rt.price)}</b>. He was yours: use a right-to-match card?
      ${esc(rt.winner_name)} may then raise once, and you match that or let him go.</p>
    <div class="toolbar"><button class="go" data-rtm="use">Use RTM at ${money(rt.price)}</button><button class="ghost" data-rtm="decline">Let him go</button></div>`;
  if (rt.stage === "match") return `<div class="ph">Right to match</div><p>${esc(rt.winner_name)} raised their final bid for ${nm} to <b>${money(rt.price)}</b>. Match it?</p>
    <div class="toolbar"><button class="go" data-rtm="use">Match ${money(rt.price)}</button><button class="ghost" data-rtm="decline">Let him go</button></div>`;
  return `<div class="ph">Right to match</div><p>${esc(rt.holder_name)}, his last team, used a right-to-match card on ${nm} at <b>${money(rt.price)}</b>.
      Raise once (your final bid; they match it or he is yours), or let them have him at ${money(rt.price)}.</p>
    <div class="toolbar"><label class="sub2">Final bid (${moneyUnit()}) <input type="number" id="rtmAmt" style="width:100px" step="${curPref() === "inr" ? 0.2 : 10}" value="${toInput(rt.next)}"></label>
      <button class="go" data-rtm="raise">Raise</button><button class="ghost" data-rtm="decline">Don't raise</button></div>`;
}
let ROOM_BUSY = false;
function drawRoom(d, S) {
  ST.room = d.status === "live" ? d.id : null; orgHeader();
  INR_PER_USD = d.rate || INR_PER_USD;
  const me = d.books.find(b => b.team === d.team) || {};
  const closed = d.status !== "live";
  const c = d.cur;
  const curHtml = d.kind === "auction" && c ? `<section class="panel pad s7"><div class="ph">${c.set ? `${esc(setName(c.set))} · ` : ""}Lot ${c.lot_no}</div>
      <h2 style="margin:4px 0"><a class="pname" data-player="${c.player}">${esc(c.name)}</a></h2>
      <div class="sub2">${esc(c.role)} · ${esc(c.nat)}${c.overseas ? " (overseas)" : ""} · ${c.capped ? "capped" : "uncapped"} · ${c.age ?? "?"} · worth about ${money(c.value)} · base ${money(c.base)}${c.last_team_name ? ` · last team ${esc(c.last_team_name)}` : ""}</div>
      ${c.card ? roomCard(c.card, d.league_name) : ""}
      ${c.rtm ? `<div style="margin-top:12px">${rtmPanel(d)}</div>` : `<div class="kpis" style="margin-top:12px"><div class="kpi"><div class="k">Price</div><div class="v">${money(c.price)}</div></div>
        <div class="kpi"><div class="k">Leading</div><div class="v" style="font-size:20px">${c.leader ? esc(c.leader_name) : "No bid"}</div></div></div>
      <div class="toolbar" style="margin-top:12px"><button class="go" id="rBid" ${c.can_bid && c.leader !== d.team ? "" : "disabled"}>Bid ${money(c.next)}</button>
        <button class="ghost" id="rPass" ${c.leader === d.team ? "disabled" : ""}>Pass</button>
        <label class="sub2">Bid up to (${moneyUnit()}) <input type="number" id="rMax" style="width:90px" step="${curPref() === "inr" ? 0.2 : 10}" value="${toInput(c.value)}"></label><button class="ghost" id="rAuto">Auto-bid</button>
        <button class="ghost" id="rSkip" title="Let lots go until the next player on your shortlist">Skip to shortlist</button><button class="ghost" id="rAll">Let the AI finish</button></div>`}</section>`
    : d.kind === "draft" && d.turn ? `<section class="panel pad s7"><div class="ph">Pick ${d.turn.pick}</div><div class="v">${d.turn.team === d.team ? "Your pick" : "Waiting"} · salary band ${money(d.turn.band)}</div>
      <button class="ghost" id="rAutoPick">Pick the best for us</button></section>` : `<section class="panel pad s7"><div class="ph">${closed ? "The market is closed" : "Waiting"}</div>
      <p class="sub2">${closed ? "Your signings are written into the squad tomorrow. Continue to go on." : ""}</p></section>`;
  const phase = d.kind !== "auction" ? "" : d.phase === "accelerated" ? " · accelerated round: the unsold players a team nominated (yours: your shortlist)"
    : " · in sets; unsold players on any team's list (yours: your shortlist ★) come back in the accelerated round";
  $("#view").innerHTML = `<div class="pageHead"><div><h1>${esc(d.league_name)} ${d.mega ? "mega " : ""}${esc(d.kind)}</h1><div class="sub">${d.remaining} players left${phase} · ${closed ? "closed" : "live"}</div></div>
      <div class="right">${curToggle()}</div></div>
    <div class="grid">${curHtml}
    <section class="panel pad s5"><div class="ph">Your book</div><div class="kpis"><div class="kpi"><div class="k">Purse</div><div class="v">${money(me.purse)}</div></div>
      <div class="kpi"><div class="k">Squad</div><div class="v">${me.count}<small> / ${d.rules.squad_max}</small></div></div><div class="kpi"><div class="k">Overseas</div><div class="v">${me.overseas}<small> / ${d.rules.overseas_squad}</small></div></div>
      <div class="kpi"><div class="k">Max bid</div><div class="v">${money(me.max_bid)}</div></div>${d.mega ? `<div class="kpi"><div class="k">RTM cards</div><div class="v">${me.rtm || 0}</div></div>` : ""}</div>
      <div class="ph" style="margin-top:12px">Signed</div>${d.mine.map(x => `<div class="sub2"><a class="pname" data-player="${x.id}">${esc(x.name)}</a> ${money(x.price)}</div>`).join("") || `<div class="empty">Nobody yet.</div>`}</section>
    ${squadPanel(d, S)}
    <section class="panel pad s7"><div class="ph">Pool</div><div class="toolbar"><div class="search"><svg viewBox="0 0 24 24">${I.search}</svg><input id="rQ" placeholder="Search" value="${esc(S.q)}"></div></div>
      <div class="tableWrap" style="max-height:460px"><table class="t" id="rT"></table></div></section>
    <section class="panel pad s5"><div class="ph">Recent</div>${d.recent.map(x => `<div class="sub2">${esc(x.name)} → ${esc(x.team_name)} ${money(x.price)}${x.rtm ? " (RTM)" : ""}</div>`).join("") || `<div class="empty">–</div>`}
      <div class="ph" style="margin-top:12px">Teams</div><table class="t"><tbody>${d.books.map(b => `<tr><td>${badge(b.team, b.name, "sm")} ${esc(b.name)}</td><td class="num">${b.count}</td><td class="num">${money(b.purse)}</td>${d.mega ? `<td class="num" title="RTM cards">${b.rtm || 0}</td>` : ""}</tr>`).join("")}</tbody></table></section></div>`;
  const act = async body => {           // one request at a time: buttons stay off until the room answers
    if (ROOM_BUSY) return;
    ROOM_BUSY = true; $$("#view button").forEach(b => b.disabled = true);
    if (c && ["bid", "pass", "rtm"].includes(body.action)) body.lot = c.lot_no - 1;
    try { const r = await api("/api/org/room", body); ROOM_BUSY = false; drawRoom(r.room, S); }
    catch (e) { ROOM_BUSY = false; toast(esc(e.message)); drawRoom(d, S); }
  };
  $$("[data-xi]").forEach(x => x.onchange = () => { S.xi = $$("[data-xi]").filter(y => y.checked).map(y => y.dataset.xi); saveUI(); drawRoom(d, S); });
  const drawPool = () => {
    const q = S.q.toLowerCase();
    $("#rT").innerHTML = `<thead><tr><th>${d.kind === "auction" ? "★" : ""}</th><th>Player</th><th>Role</th>${d.kind === "auction" ? "<th>Set</th>" : ""}<th>T20 record</th><th class="num">Scouts z</th><th class="num">Worth</th><th class="num">Base</th><th>Sold</th></tr></thead><tbody>` +
      d.lots.filter(l => !q || l.name.toLowerCase().includes(q)).map(l => `<tr><td>${d.kind === "auction" ? `<input type="checkbox" data-sl="${l.id}" ${l.shortlist ? "checked" : ""}>`
        : !l.sold && d.turn && d.turn.team === d.team && !closed ? `<button class="sm" data-pick="${l.id}">Pick</button>` : ""}</td>
        <td><a class="pname" data-player="${l.id}">${esc(l.name)}</a>${l.overseas ? ` <span class="faint">os</span>` : ""}${l.capped === false ? ` <span class="faint">uncapped</span>` : ""}</td><td class="sub2">${esc(l.role)}</td>
        ${d.kind === "auction" ? `<td class="sub2" title="${esc(setName(l.set))}">${esc(l.set || "")}</td>` : ""}<td class="recCell">${recLine(l.rec) || `<span class="dash">–</span>`}</td><td class="num">${l.z.toFixed(2)}</td>
        <td class="num">${money(l.value)}</td><td class="num">${money(l.base)}</td><td class="sub2">${l.sold ? `${esc(l.sold[1] || "unsold")} ${l.sold[0] ? money(l.sold[2]) : ""}` : l.up ? "" : "unsold"}</td></tr>`).join("") + "</tbody>";
    $$("[data-sl]").forEach(c => c.onchange = () => act({ action: "shortlist", ids: $$("[data-sl]").filter(x => x.checked).map(x => x.dataset.sl) }));
    $$("[data-pick]").forEach(b => b.onclick = () => act({ action: "pick", player: b.dataset.pick }));
  };
  let qt; $("#rQ").oninput = e => { clearTimeout(qt); qt = setTimeout(() => { S.q = e.target.value; saveUI(); drawPool(); }, 150); };
  drawPool();
  bindCur(() => drawRoom(d, S));
  if ($("#rBid")) $("#rBid").onclick = () => act({ action: "bid" });
  if ($("#rPass")) $("#rPass").onclick = () => act({ action: "pass" });
  if ($("#rAuto")) $("#rAuto").onclick = () => act({ action: "bid", max: fromInput(+$("#rMax").value) });
  if ($("#rSkip")) $("#rSkip").onclick = () => act({ action: "skip", to_shortlist: true });
  if ($("#rAll")) $("#rAll").onclick = () => { if (confirm("Let the AI teams take every remaining lot? Your scouts answer any right-to-match question.")) act({ action: "skip", to_shortlist: false }); };
  if ($("#rAutoPick")) $("#rAutoPick").onclick = () => act({ action: "pick" });
  $$("[data-rtm]").forEach(b => b.onclick = () => act({ action: "rtm", answer: b.dataset.rtm, amount: $("#rtmAmt") ? fromInput(+$("#rtmAmt").value) : null }));
}

// ═══ DOMESTIC ════════════════════════════════════════════════════════════════════════════════════════════════════════
// a board building its own domestic game (associates): the competitions it can start, the work under way, its case for Test status
function setupPanel(s) {
  if (!s || !s.founder) return "";
  const pr = s.project;
  const opts = s.options.map(o => `<tr><td><b>${esc(o.label)}</b><div class="sub2">${o.first ? `new clubs: ${money(o.base)} + ${money(o.per_club)} a club` : "for the clubs you have"}</div></td>
    <td class="num">◆${o.influence}</td><td class="num">${o.weeks} wk</td>
    <td>${s.can_act ? `<button class="sm" data-found="${o.format}" ${pr ? "disabled" : ""}>Start</button>` : ""}</td></tr>`).join("");
  const c = s.candidacy;
  const cand = c ? `<div class="sub2" style="margin-top:12px"><b style="color:var(--ink)">Test status</b> ·
      ${s.eligible ? esc(s.eligible) + "." : "eligible: any ICC member can raise it in the first weeks of the season (Board > Governance)."}
      The members judge mostly results: ${c.rank ? `${c.format.toUpperCase()} rank ${c.rank} of ${c.of}` : "unranked"}, ${c.wins} wins in ${c.games} matches against full members (4 years).</div>
    <table class="t" style="margin-top:6px"><tbody>${[["Results", c.results], ["Commercial weight", c.commercial], ["Readiness", c.readiness]].map(([l, v]) =>
      `<tr><td>${l}</td><td>${bar(v, 1)} ${Math.round(v * 100)}%</td></tr>`).join("")}<tr><td>First-class seasons run</td><td class="num">${c.fc_seasons}</td></tr></tbody></table>` : "";
  return `<section class="panel pad s12"><div class="ph">Build the domestic game</div>
    ${pr ? `<div class="mini" style="margin-bottom:12px"><div class="k">Under way · ${esc(pr.label)} <span>${pr.weeks - pr.left} of ${pr.weeks} weeks</span></div>
      ${bar(pr.weeks - pr.left, pr.weeks)} <span class="sub2">${money(pr.week)} a week · ${pr.clubs} clubs</span></div>` : ""}
    ${opts ? `<table class="t"><thead><tr><th>Competition</th><th class="num">Influence</th><th class="num">Takes</th><th></th></tr></thead><tbody>${opts}</tbody></table>
      ${s.can_act && s.options.some(o => o.first) ? `<label class="sub2">Clubs <input id="fClubs" type="number" min="${s.clubs[0]}" max="${s.clubs[1]}" value="${s.default_clubs}" style="width:60px"></label>` : ""}
      <p class="note">The influence is paid when work starts, the money weekly (cash ${money(s.cash)}). When it is done the clubs exist, your players are spread over them, the rest of each squad is new young players, and the competition starts with the new year.</p>`
      : `<div class="empty">${pr ? "One project at a time." : "Every competition is running."}</div>`}${cand}</section>`;
}
function bindSetup(s) {
  $$("[data-found]").forEach(btn => btn.onclick = () => {
    const o = s.options.find(x => x.format === btn.dataset.found), n = o.first && $("#fClubs") ? +$("#fClubs").value : null;
    if (!confirm(`${o.label}${n ? ` with ${n} clubs` : ""}: ◆${o.influence} now and ${money(o.base + o.per_club * (n || 0))} over ${o.weeks} weeks?`)) return;
    order("domestic_setup", { board: ST.team.id, format: o.format, clubs: n, label: o.label }).then(() => refresh());
  });
}
// a club's scouted youngsters: tick the ones to sign at the season's end (saved at once)
function scoutingPanel(sc) {
  if (!sc) return "";
  if (!sc.rows.length) return `<section class="panel pad s12"><div class="ph">Scouting</div><div class="empty">Your scouts report in week ${sc.week} of the season (early January); this is week ${sc.now}.</div></section>`;
  return `<section class="panel pad s12"><div class="ph">Scouting · next season's prospects</div>
    <p class="sub2">Tick the players to sign on rookie contracts at the end of the season (room for ${Math.max(0, sc.room)}, at most ${Math.max(0, sc.max_room)}). Those not signed go elsewhere. ${sc.chosen ? "" : "Choose none and the club signs its scouts' picks."}</p>
    <table class="t"><thead><tr><th></th><th>Player</th><th class="num">Age</th><th>Role</th><th class="num">Batting</th><th class="num">Bowling</th><th class="num">Worth</th></tr></thead><tbody>
    ${sc.rows.map(r => `<tr><td><input type="checkbox" data-pros="${r.id}" ${r.picked ? "checked" : ""}></td><td>${esc(r.name)}</td><td class="num">${r.age}</td>
      <td>${esc(r.role)}</td><td class="num">${r.bat}</td><td class="num">${r.bowl_type ? r.bowl : "–"}</td><td class="num">${money(r.value)}</td></tr>`).join("")}</tbody></table>
    <span class="saveState" id="prosState"></span></section>`;
}
function bindScouting() {
  $$("[data-pros]").forEach(cb => cb.onchange = () => {
    const ids = $$("[data-pros]").filter(x => x.checked).map(x => x.dataset.pros);
    order("prospects", { team: ST.team.id, players: ids }, $("#prosState"));
  });
}
async function domesticView(_, tk) {
  const d = await api("/api/org/domestic");
  if (stale(tk)) return;
  crumbs(["Domestic"]);
  if (!d.board) { $("#view").innerHTML = `<section class="panel pad"><div class="empty">Franchises have no domestic game to run.</div></section>`; return; }
  if (d.none) {
    $("#view").innerHTML = `${pendingPanel((await api("/api/org/board")).pending)}<div class="pageHead"><div><h1>${esc(d.board_name)} domestic game</h1><div class="sub">There is no domestic game yet: until there is, new players come straight into the national pool.</div></div></div>
      <div class="grid">${setupPanel(d.setup)}</div>`;
    bindPending(); bindSetup(d.setup); return;
  }
  const b = await api("/api/org/board");
  if (stale(tk)) return;
  $("#view").innerHTML = `${pendingPanel(b.pending)}<div class="pageHead"><div><h1>${esc(d.board_name)} domestic game</h1><div class="sub">${d.mine ? "Changes are motions: you hold half the vote, your clubs share the rest; raised in the first weeks of the season, decided at the start of the next." : "Run by the board with its clubs: raise a motion in the first weeks of the season; the board holds half the vote, the clubs share the rest."}</div></div></div>
    <div class="grid">${scoutingPanel(d.scouting)}<section class="panel pad s12" id="domRules"></section>
    ${setupPanel(d.setup)}
    <section class="panel pad s12"><div class="ph">Clubs</div>${d.placeholders ? `<p class="sub2"><span class="chip warn">Stand-ins</span> ${d.placeholders} players are temporary stand-ins for domestic players the data do not have yet (weak, generated); they leave when the data are added.</p>` : ""}
      <table class="t"><thead><tr><th>Club</th><th class="num">Players</th><th class="num">Stand-ins</th><th class="num">Cash</th><th>Facilities</th><th>Academy</th><th class="num">Fans</th></tr></thead><tbody>
      ${d.clubs.map(c => `<tr><td>${badge(c.id, c.name, "sm")} ${esc(c.name)}</td><td class="num">${c.players}</td><td class="num">${c.placeholders || ""}</td><td class="num ${c.cash < 0 ? "loss" : ""}">${money(c.cash)}</td>
        <td>${bar(c.facilities)} ${c.facilities}</td><td>${bar(c.academy)} ${c.academy}</td><td class="num">${c.fans?.toFixed ? c.fans.toFixed(0) : c.fans}</td></tr>`).join("")}</tbody></table></section></div>`;
  bindPending(); bindSetup(d.setup); bindScouting();
  rulesPanel(d, b);
}

// The domestic game's rules as a control panel. Every control starts at the rule as it stands; what the manager changes
// is a plan (kept in the UI state, so it survives leaving the page) that is raised as motions, one a rule, in one go.
const DOM_COMPS = [["fc", "First-class"], ["la", "List A"], ["t20", "T20"]];
const NOC_LABEL = { always: "Always", no_clash: "No clash", core_no_clash: "Core: no clash", never: "Never" };
const NOC_TIP = { always: "every player may go", no_clash: "only if he misses no national duty",
  core_no_clash: "core players only if they miss no national duty, the rest always", never: "no one goes" };
const FINALS_LABEL = { none: "League only", final: "Final", semis: "Semis and final" };
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const weekMonth = w => MONTHS[Math.min(11, Math.floor((w - 1) * 7 / 30.44))];
function domRuleLabel(rule, d) {
  const [a, k] = rule.split(".");
  const comp = Object.fromEntries(DOM_COMPS)[k];
  if (a === "matches") return `${comp}: matches a club`;
  if (a === "finals") return `${comp}: finals`;
  if (a === "start") return `${comp}: first week`;
  if (a === "end") return `${comp}: last week`;
  if (a === "noc") return `NOCs for the ${d.league_names[k] || k.toUpperCase()}`;
  return { clubs: "Clubs", squad_size: "Professional contracts a club", overseas_slots: "Overseas places a club",
    pathway_min_domestic: "Selection pathway", max_foreign_leagues: "Foreign leagues a player",
    plays_during_home_league: "Internationals during the home league", "match.format": "T20: format",
    "match.impact_player": "T20: Impact Player" }[rule] || rule;
}
function domRuleShow(rule, v) {
  const a = rule.split(".")[0];
  if (a === "matches") return v ? `${v} matches` : "off";
  if (a === "finals") return FINALS_LABEL[v] || v;
  if (a === "start" || a === "end") return `week ${v} (${weekMonth(v)})`;
  if (a === "noc") return NOC_LABEL[v] || v;
  if (rule === "plays_during_home_league") return v ? "allowed" : "not allowed";
  if (rule === "match.impact_player") return v ? "on" : "off";
  if (rule === "match.format") return v === "hundred" ? "100 balls" : "20 overs";
  if (rule === "pathway_min_domestic") return v ? `${v} matches` : "none";
  return String(v);
}
const PRICES = new Map();
function rulesPanel(d, b) {
  const box = $("#domRules"), sid = "domestic:" + d.board;
  const scope = (b.scopes || []).find(s => s.scope === sid);
  const R = Object.fromEntries((scope ? scope.rules : []).map(r => [r.rule, r]));
  const S = vstate("domrules-" + d.board, { draft: {} });
  const same = (x, y) => JSON.stringify(x) === JSON.stringify(y);
  const cur = rule => R[rule] ? R[rule].current : undefined;
  const val = rule => rule in S.draft ? S.draft[rule] : cur(rule);
  const open = Object.fromEntries(b.proposals.filter(p => p.status === "open" && p.scope === sid).map(p => [p.rule, p]));
  const queued = Object.fromEntries((b.pending || []).filter(p => p.kind === "proposal" && p.item.scope === sid).map(p => [p.item.rule, p.item]));
  const busy = rule => !R[rule] || open[rule] || queued[rule];
  for (const r of Object.keys(S.draft)) if (busy(r) || same(S.draft[r], cur(r))) delete S.draft[r];   // the world moved on since it was planned
  PRICES.clear();
  const on = k => (val("matches." + k) || 0) > 0;
  const off = rule => { const k = rule.split(".")[1]; return /^(finals|start|end)\./.test(rule) && !on(k) || rule.startsWith("match.") && !on("t20"); };
  const dis = rule => !scope || busy(rule) || off(rule) ? "disabled" : "";
  const key = rule => `${rule}|${JSON.stringify(val(rule))}`;

  const sw = (rule, isOn, to) => `<button class="sw ${isOn ? "on" : ""}" role="switch" aria-checked="${isOn}" data-set="${rule}" data-v='${JSON.stringify(to)}' ${dis(rule)}><i></i><span>${isOn ? "On" : "Off"}</span></button>`;
  const seg = (rule, opts, labels, tips = {}) => `<div class="seg segSm">${opts.map(o => `<button data-set="${rule}" data-v='${JSON.stringify(o)}' class="${same(o, val(rule)) ? "on" : ""}" title="${esc(tips[o] || "")}" ${dis(rule)}>${esc(labels[o] ?? String(o))}</button>`).join("")}</div>`;
  const step = (rule, fmt = v => v) => { const r = R[rule] || {}, v = val(rule);
    return `<span class="stepper"><button data-step="${rule}" data-d="-1" ${dis(rule) || (v <= r.min ? "disabled" : "")} aria-label="less">−</button><b>${fmt(v)}</b><button data-step="${rule}" data-d="1" ${dis(rule) || (v >= r.max ? "disabled" : "")} aria-label="more">+</button></span>`; };
  const note = rule => {
    if (open[rule]) { const p = open[rule]; return `<span class="chip warn" title="Decided at the start of next season">Vote under way: ${esc(domRuleShow(rule, p.value))} · ${Math.round(100 * p.yes)}% yes</span>`; }
    if (queued[rule]) return `<span class="chip acc">Raised tomorrow: ${esc(domRuleShow(rule, queued[rule].value))}</span>`;
    if (!(rule in S.draft)) return "";
    const pr = PRICES.get(key(rule));
    return `<span class="was">now ${esc(domRuleShow(rule, cur(rule)))}</span>
      ${!pr ? `<span class="faint">pricing…</span>` : pr.err ? `<span class="loss">${esc(pr.err)}</span>`
        : `<span class="mono">◆${Math.round(pr.cost)}</span><span class="sub2">about ${Math.round(100 * pr.lean)}% would back it${pr.lean > pr.need ? "" : `; it needs more than ${Math.round(100 * pr.need)}%`}</span>`}
      <button class="sm ghost" data-undo="${rule}">Undo</button>`;
  };
  const row = (rule, control, hint = "") => R[rule] || open[rule] ? `<div class="ctl ${rule in S.draft ? "chg" : ""} ${off(rule) ? "dim" : ""}">
    <div class="cl">${esc(domRuleLabel(rule, d))}${hint ? `<div class="sub2">${hint}</div>` : ""}</div><div class="cc">${control}</div>
    ${note(rule) ? `<div class="cn">${note(rule)}</div>` : ""}</div>` : "";

  const compCard = ([k, name]) => {
    const w = d.windows[k], moved = ["start." + k, "end." + k].some(r => r in S.draft);
    const when = on(k) ? (moved ? `weeks ${val("start." + k)}–${val("end." + k)} from next year` : `${w.first} – ${w.last}`) : "not played";
    const matches = "matches." + k, typ = d.typical[k] || Math.round((R[matches]?.max || 10) / 2);
    return `<div class="compCard ${on(k) ? "" : "isOff"}"><div class="ch"><div><b>${name}</b><div class="sub2">${esc(when)}${d.founded[k] ? ` · founded ${d.founded[k]}` : ""}</div></div>
        ${R[matches] ? sw(matches, on(k), on(k) ? 0 : typ) : ""}</div>
      ${row(matches, step(matches, v => v || "off"))}
      ${k !== "fc" ? row("finals." + k, seg("finals." + k, R["finals." + k]?.options || [], FINALS_LABEL)) : ""}
      ${row("start." + k, step("start." + k, v => `wk ${v} · ${weekMonth(v)}`))}
      ${row("end." + k, step("end." + k, v => `wk ${v} · ${weekMonth(v)}`))}
      ${k === "t20" ? row("match.format", seg("match.format", ["t20", "hundred"], { t20: "20 overs", hundred: "100 balls" }))
        + row("match.impact_player", sw("match.impact_player", !!val("match.impact_player"), !val("match.impact_player"))) : ""}</div>`;
  };
  const clubStrip = () => {   // the clubs as planned: new ones added, the likeliest to close (fewest fans) marked
    const now = d.clubs.length, to = val("clubs") ?? now;
    const closing = [...d.clubs].sort((x, y) => (x.fans || 0) - (y.fans || 0)).slice(0, Math.max(0, now - to)).map(c => c.id);
    return d.clubs.map(c => `<span class="clubChip ${closing.includes(c.id) ? "closing" : ""}" title="${closing.includes(c.id) ? "Likely to close (the newest club closes first, else the one with fewest fans); its players become free agents" : ""}">${badge(c.id, c.name, "sm")} ${esc(c.name)}</span>`).join("")
      + Array.from({ length: Math.max(0, to - now) }, (_, i) => `<span class="clubChip new">+ New club ${i + 1}</span>`).join("");
  };
  const draw = () => {
    const ch = Object.keys(S.draft), pr = ch.map(r => PRICES.get(key(r))), errs = pr.filter(p => p && p.err).length;
    const clubsTo = val("clubs") ?? d.clubs.length;
    const total = pr.reduce((s, p) => s + (p && !p.err ? p.cost : 0), 0), ready = ch.length && pr.every(p => p) && !errs;
    box.innerHTML = `<div class="ph">Rules of the domestic game ${scope ? `<span class="sub2">your vote ${(100 * scope.my_share).toFixed(1)}% of ${scope.members} members</span>` : ""}</div>
      <p class="sub2">Flip a switch, pick an option or step a number to plan a change. Each change is raised as its own motion, decided by vote at the start of next season and in force from then on (dates and clubs from the next calendar year).
      ${b.motions_open ? `Motions can be raised until week ${b.open_weeks} of the season (this is week ${b.season_week}).` : `Motions open again at the start of next season (this is week ${b.season_week}); your plan is kept until then.`}
      Domestic level ${d.level.toFixed(3)} (started at ${d.level_start.toFixed(3)}) · grants to clubs ${money(d.grants)}, set in <a data-nav="finances">Finances</a>.</p>
      ${scope ? "" : `<div class="empty">Your side has no vote in this domestic game.</div>`}
      <div class="ctlHead">Competitions</div><div class="compCards">${DOM_COMPS.map(compCard).join("")}</div>
      <div class="ctlCols"><div><div class="ctlHead">Clubs</div>
          ${row("clubs", `${step("clubs")} <button class="sm ghost" data-step="clubs" data-d="1" ${dis("clubs") || (clubsTo >= (R.clubs?.max ?? 99) ? "disabled" : "")}>Add a club</button>`, d.clubs_target != null ? `${d.clubs_target} from the new year` : "new clubs get a generated squad; the newest club, else the one with fewest fans, closes")}
          <div class="clubStrip">${clubStrip()}</div>
          ${row("squad_size", step("squad_size"), "the intake keeps clubs at this size")}
          ${row("overseas_slots", step("overseas_slots"))}</div>
        <div><div class="ctlHead">Players and the national side</div>
          ${row("pathway_min_domestic", step("pathway_min_domestic", v => v || "none"), "domestic matches last season before a national debut")}
          ${row("plays_during_home_league", sw("plays_during_home_league", !!val("plays_during_home_league"), !val("plays_during_home_league")), "whether national duty may clash with the home franchise league")}
          ${row("max_foreign_leagues", step("max_foreign_leagues"), "franchise leagues abroad a player may play in a year")}
          ${d.leagues.map(lg => row("noc." + lg, seg("noc." + lg, R["noc." + lg]?.options || [], NOC_LABEL, NOC_TIP))).join("")}</div></div>
      <div class="ctlBar ${ch.length ? "live" : ""}"><div>${ch.length ? `<b>${ch.length} change${ch.length > 1 ? "s" : ""}</b> · ◆${Math.round(total)} to raise (you hold ◆${Math.round(b.influence)})${errs ? ` · <span class="loss">${errs} cannot be raised as set</span>` : ""}`
        : `<span class="sub2">No changes planned.</span>`}</div>
        <button class="ghost" id="drDiscard" ${ch.length ? "" : "disabled"}>Discard</button>
        <button class="go" id="drGo" ${ready && b.motions_open && total <= b.influence ? "" : "disabled"}>${ch.length > 1 ? `Raise ${ch.length} motions` : "Raise the motion"}</button></div>`;
    bind();
  };
  const set = (rule, v) => {
    if (same(v, cur(rule))) delete S.draft[rule]; else S.draft[rule] = v;
    if (rule.startsWith("matches.") && !v) for (const r of Object.keys(S.draft)) if (off(r)) delete S.draft[r];   // nothing to change in a competition switched off
    saveUI(); draw(); price();
  };
  const bind = () => {
    $$("#domRules [data-set]").forEach(x => x.onclick = () => set(x.dataset.set, JSON.parse(x.dataset.v)));
    $$("#domRules [data-step]").forEach(x => x.onclick = () => { const r = R[x.dataset.step];
      set(r.rule, Math.max(r.min, Math.min(r.max, (val(r.rule) || 0) + +x.dataset.d))); });
    $$("#domRules [data-undo]").forEach(x => x.onclick = () => set(x.dataset.undo, cur(x.dataset.undo)));
    $("#drDiscard").onclick = () => { S.draft = {}; saveUI(); draw(); };
    $("#drGo").onclick = raise;
  };
  const price = () => Object.keys(S.draft).forEach(async rule => {
    const k = key(rule);
    if (PRICES.has(k)) return;
    PRICES.set(k, null);
    try { const c = await api(`/api/org/proposal_cost?scope=${encodeURIComponent(sid)}&rule=${encodeURIComponent(rule)}&value=${encodeURIComponent(JSON.stringify(val(rule)))}`);
      PRICES.set(k, { cost: c.cost, lean: c.lean_yes, need: c.need }); } catch (e) { PRICES.set(k, { err: e.message }); }
    if (key(rule) === k) draw();
  });
  const raise = async () => {
    const bad = [];
    $("#drGo").disabled = true;
    for (const [rule, value] of Object.entries(S.draft)) {
      try { await api("/api/org/order", { kind: "proposal", item: { team: b.team, scope: sid, rule, value } }); delete S.draft[rule]; }
      catch (e) { bad.push(`${domRuleLabel(rule, d)}: ${e.message}`); }
    }
    saveUI();
    toast(bad.length ? `<b>Not all raised:</b> ${esc(bad.join("; "))}` : `<b>Queued:</b> the motions are raised tomorrow.`, 3500);
    refresh();
  };
  draw(); price();
}

// ═══ STADIUM ═════════════════════════════════════════════════════════════════════════════════════════════════════════
const FAMILY = { multiday: "Tests and first-class", odi: "One-day", t20: "T20" };
const WORK_KEY = { pace_wkt: "Pace wickets", pace_econ: "Runs off pace", spin_wkt: "Spin wickets", spin_econ: "Runs off spin",
  new_ball_pace: "New-ball seam", wear_spin: "Turn as it wears" };
const pct = v => `${v >= 0 ? "+" : "−"}${Math.abs(Math.round(v * 100))}%`;
async function stadiumView(params, tk) {
  const d = await api("/api/org/stadium" + (params.venue ? `?venue=${encodeURIComponent(params.venue)}` : ""));
  if (stale(tk)) return;
  const g = d.ground;
  crumbs(["Stadium"]);
  if (!g) { $("#view").innerHTML = `<section class="panel pad"><div class="empty">Your side has no home ground.</div></section>`; return; }
  const pr = g.project, busy = !!pr || d.pending.some(p => p.item.venue === g.id);
  const picks = d.mine.some(m => m.id === g.id) ? d.mine : [{ id: g.id, name: g.name }, ...d.mine];
  const fam = Object.entries(g.formats).map(([k, f]) => {
    const changed = Object.keys(f.now).some(q => Math.abs(f.now[q] - f.natural[q]) > 0.0005);
    return `<section class="panel pad s4"><div class="ph">${FAMILY[k]} <span class="faint">${g.balls[k] ? `${g.balls[k].toLocaleString()} balls of data` : "no data here"}</span></div>
      <div class="sub2" style="margin-bottom:10px;color:var(--ink)">${condVerdict(f.now)}${changed ? ` <span class="faint">· naturally ${condVerdict(f.natural).toLowerCase()}</span>` : ""}</div>${condBlock(f.now)}
      <div class="sub2" style="margin:12px 0 8px">Typical in ${esc(g.country)}: <span style="color:var(--ink)">${condVerdict(f.country)}</span></div>${condBlock(f.country)}</section>`;
  }).join("");
  const works = Object.entries(WORK_KEY).filter(([k]) => g.works[k]).map(([k, l]) => `<div class="cond" style="grid-template-columns:120px 1fr 40px"><span class="lab">${l}</span>
    <span class="track"><i style="${g.works[k] >= 0 ? "left:50%" : "right:50%"};width:${Math.min(50, 50 * Math.abs(g.works[k]) / d.max_shift)}%;background:${g.works[k] >= 0 ? "var(--cyan)" : "var(--warn)"}"></i></span>
    <span class="val">${pct(Math.exp(g.works[k]) - 1)}</span></div>`).join("");
  const full = k => k === "capacity" && g.size >= d.max_size - 1e-9;
  const projRows = Object.entries(d.projects).map(([k, p]) => `<tr><td><b>${esc(p.label)}</b><div class="sub2">${esc(p.what)}</div></td>
    <td class="num">${money(p.cost)}</td><td class="num">${p.weeks} wk</td>
    <td>${d.can_invest ? `<button class="sm" data-proj="${k}" ${busy || full(k) ? "disabled" : ""}>Start</button>` : ""}</td></tr>`).join("");
  const progress = pr ? `<div class="mini" style="margin-bottom:12px"><div class="k">Under way · ${esc(pr.label)} <span>${pr.weeks - pr.left} of ${pr.weeks} weeks</span></div>
    ${bar(pr.weeks - pr.left, pr.weeks)} <span class="sub2">${money(pr.cost_week)} a week, paid by ${esc(pr.payer_name)}</span>
    ${pr.mine ? `<div style="margin-top:8px"><button class="sm ghost" id="stopWork">Stop work</button> <span class="sub2">what is done so far stays; nothing is refunded</span></div>` : ""}</div>` : "";
  const sum = o => Object.values(o).reduce((a, b) => a + b, 0);
  $("#view").innerHTML = `${pendingPanel(d.pending)}<div class="pageHead"><div><h1>${esc(g.name)}</h1>
      <div class="sub">${esc(g.country || "")} · ${g.home_of.length ? `home of ${g.home_of.map(t => esc(t.name)).join(", ")}` : "no home side"} · owned by ${esc(g.owner_name || "nobody")}</div></div>
      ${picks.length > 1 ? `<select id="groundPick" title="Grounds you can work on">${picks.map(m => `<option value="${m.id}" ${m.id === g.id ? "selected" : ""}>${esc(m.name)}</option>`).join("")}</select>` : ""}</div>
    <section class="panel pad" style="margin-bottom:16px"><div class="kpis">
      <div class="kpi"><div class="k">Matches in the data</div><div class="v">${sum(g.matches)}</div><div class="sub2">${g.last ? `since 2012, last in ${g.last}` : "a ground without data"}</div></div>
      <div class="kpi"><div class="k">Internationals</div><div class="v">${sum(g.intl)}</div><div class="sub2">since 2018${sum(g.intl) ? " · " + Object.entries(g.intl).map(([f, n]) => `${n} ${FMT[f] || f}`).join(", ") : ""}</div></div>
      <div class="kpi"><div class="k">Size</div><div class="v">×${g.size.toFixed(2)}</div><div class="sub2">gate takings against a standard ground</div></div>
      <div class="kpi"><div class="k">Your cash</div><div class="v ${d.cash < 0 ? "loss" : ""}">${money(d.cash)}</div><div class="sub2">${pr ? esc(pr.label) + " under way" : "no project under way"}</div></div>
    </div></section>
    <div class="grid">${fam}
    <section class="panel pad s7"><div class="ph">Invest in the ground</div>${progress}
      <table class="t"><thead><tr><th>Project</th><th class="num">Cost</th><th class="num">Takes</th><th></th></tr></thead><tbody>${projRows}</tbody></table>
      <p class="note">${d.can_invest ? "One project at a time. The cost is paid weekly and the change comes in week by week, for every format played here. Work starts tomorrow."
        : "Only the sides whose home this is, and the national board, can invest here."}</p></section>
    <section class="panel pad s5"><div class="ph">Changes made</div>${works || `<div class="empty">The pitch is as the data learned it.</div>`}
      <p class="note">Against the ground's learned pitch; each can move up to ${pct(Math.exp(d.max_shift) - 1)} either way.</p></section>
    <section class="panel pad s12"><div class="ph">Recent matches here</div>${g.recent.length ? g.recent.map(f => fxRow(f, ST.team.id)).join("") : `<div class="empty">No matches here in the game yet.</div>`}</section></div>`;
  bindPending();
  if ($("#groundPick")) $("#groundPick").onchange = e => go("stadium", { venue: e.target.value });
  $$("[data-proj]").forEach(b => b.onclick = () => {
    const p = d.projects[b.dataset.proj];
    if (!confirm(`${p.label} at ${g.name}: ${money(p.cost)} over ${p.weeks} weeks?`)) return;
    order("stadium", { team: ST.team.id, venue: g.id, project: b.dataset.proj, label: p.label, name: g.name }).then(() => refresh());
  });
  if ($("#stopWork")) $("#stopWork").onclick = () => {
    if (confirm("Stop the work? Nothing is refunded.")) order("stadium", { team: ST.team.id, venue: g.id, cancel: true, name: g.name }).then(() => refresh());
  };
}

// ═══ PLAYER PAGE PANEL ═══════════════════════════════════════════════════════════════════════════════════════════════
async function orgPlayerPanel(pid) {
  const el = $("#orgPanel");
  if (!el) return;
  let d;
  try { d = await api(`/api/org/player/${encodeURIComponent(pid)}`); } catch (e) { return; }
  if (!d.player || !$("#orgPanel")) return;
  const contracts = d.contracts.map(c => `<span class="chip">${esc(c.team_name)} · ${c.grade ? `grade ${c.grade}` : money(c.wage)}${c.until ? ` to ${c.until}` : ""}</span>`).join("");
  const it = d.intent || {};
  const intent = it.league ? `<div class="sub2" style="margin:6px 0">${it.wants_noc ? `Wants an NOC for the <b>${esc(it.league.toUpperCase())}</b>` : it.prefers === "league" ? `Drawn to the ${esc(it.league.toUpperCase())}` : "Happy at home"}
    (league appeal ${it.appeal > 0 ? "+" : ""}${it.appeal}, desire ${Math.round(it.desire * 100)}% against national pull ${Math.round(it.pull * 100)}%)${it.quit_risk ? ` · <span class="loss">at risk of quitting international cricket</span>` : ""}</div>` : "";
  const S = vstate("orgPlayer", { team: null });
  const cur = d.teams.find(t => t.team === S.team) || d.teams[0];
  el.innerHTML = `<section class="panel pad" style="margin-bottom:16px"><div class="ph">Relationships</div>
    <div class="pTags">${d.teams.map(t => `<button class="sm ${cur && t.team === cur.team ? "" : "ghost"}" data-rt="${t.team}">${esc(t.name)} ${relChip(Math.round(t.relation))}</button>`).join("")}
      ${d.value != null ? `<span class="chip">worth ${money(d.value)}</span>` : ""} ${contracts}</div>
    ${intent}${cur ? driverDetail(cur) : `<div class="empty">No current teams.</div>`}
    ${d.left.length ? `<div class="sub2" style="margin-top:6px">Former teams: ${d.left.map(x => `${esc(x.name)} ${x.value > 0 ? "+" : ""}${x.value}`).join(", ")}</div>` : ""}
    ${d.actions && d.actions.length ? `<div class="toolbar" style="margin-top:10px">${d.actions.map(a => `<button class="sm ${a.action === "release" ? "ghost" : ""}" data-pact="${a.action}" ${a.format ? `data-fmt="${a.format}"` : ""} ${a.disabled ? `disabled title="${esc(a.disabled)}"` : `title="${a.note ? esc(a.note) + " · " : ""}${a.cost ? `◆${a.cost}` : "free"}"`}>${esc(a.label)}${a.cost ? ` ◆${a.cost}` : ""}</button>`).join("")}
      <label class="sub2"><input type="checkbox" id="pCush"> Cushion (◆${d.cushion}, halves the hit)</label></div>
      <div class="sub2">Public standing ${Math.round(d.relevance * 100)}% (standing in the side ${Math.round(d.standing * 100)}%, form ${d.form > 0 ? "+" : ""}${d.form.toFixed(2)}):
      moves against him cost more the bigger a name he is, and more again when he is already unhappy.</div>` : ""}
    ${!d.mine && d.value != null && ST.team.kind !== "national" ? `<button class="sm" id="pOffer" style="margin-top:8px">Offer a contract</button>` : ""}
    ${d.trade ? `<button class="sm" id="pTrade" style="margin-top:8px" title="Open the trade table with ${esc(d.trade.name)}">Ask ${esc(d.trade.name)} for him in a trade</button>` : ""}</section>`;
  $$("[data-rt]", el).forEach(b => b.onclick = () => { S.team = b.dataset.rt; saveUI(); orgPlayerPanel(pid); });
  $$("[data-pact]", el).forEach(b => b.onclick = () => {
    if (b.dataset.pact === "release" && !confirm("Release him now? The rest of his contract is paid out.")) return;
    order("contract_release", { team: ST.team.id, player: pid, now: true, cushion: $("#pCush") && $("#pCush").checked }).then(() => orgPlayerPanel(pid));
  });
  if ($("#pTrade")) $("#pTrade").onclick = () => go("trades", { partner: d.trade.team, get: pid });
  if ($("#pOffer")) $("#pOffer").onclick = () => offerModal({ id: pid, name: $(".pHero h1")?.textContent || pid, value: d.value }, ST.team.id);
}

Object.assign(VIEWS, {
  board: { fn: boardView }, finances: { fn: financesView }, contracts: { fn: contractsView }, market: { fn: marketView },
  room: { fn: roomView, parent: "market", nav: "market" }, domestic: { fn: domesticView }, retentions: { fn: retentionsView },
  stadium: { fn: stadiumView },
});
