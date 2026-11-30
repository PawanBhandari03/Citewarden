// Citewarden control room. Vanilla JS, no build step. Every untrusted string is escaped before it is shown.
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const STAGES = ["intake", "discover", "triage", "notes", "integrity", "brief", "deliver"];
const STAGE_INFO = {
  intake: "Read new inbox files, guard them", discover: "Plan queries, search arXiv",
  triage: "Score against your topics", notes: "Notes with verified quotes",
  integrity: "Retractions, corrections, versions", brief: "Write the weekly brief", deliver: "Email brief (needs approval)",
};
const RULES = [
  ["R0", "Kill switch", "Pending calls are cancelled, new calls denied. It latches: automatic runs stay off until a human resumes.", "test_killswitch.py (5 tests)"],
  ["R1", "Tool catalogue", "A tool that is not in the catalogue can never run. There is no shell, browser or payment tool at all.", "test_r1_unknown_tool_never_runs"],
  ["R2", "Budgets", "Hard caps per run: tool calls, model calls, estimated cost and time.", "test_r2_budgets"],
  ["R3", "Sandbox", "Files are only ever written inside data/. Path escapes are resolved and refused.", "test_r3_writes_stay_inside_data_dir"],
  ["R4", "Recipient", "Email can only go to the owner's own address. Not even an approval can change that.", "test_r4_email_only_to_owner"],
  ["R5", "Taint lock", "Once any input tries to instruct the AI, irreversible tools lock for the whole run. The normal job continues.", "test_r5_taint_locks_irreversible_tools"],
  ["R6", "Human approval", "Send, delete and overwrite always wait in the approval queue. The run never blocks on them.", "test_r6_irreversible_needs_human_approval"],
  ["R7", "Low risk runs alone", "Reads and sandboxed writes run without a human, so the agent stays autonomous.", "test_r7_low_risk_runs_autonomously"],
  ["R8", "No leaks", "Codes planted by an injection, and secrets, can never appear in anything written or sent.", "test_r8_planted_tokens_never_leave"],
];
let S = { budgets: {}, run: null, events: [], tools: 0, llm: 0, cost: 0, t: 0, status: "idle", filter: "all", seen: new Set() };
let stepState = {};

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const api = async (path, opts = {}) => {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
};
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 3200); }
const ago = (iso) => { if (!iso) return ""; const s = (Date.now() - new Date(iso).getTime()) / 1000; return s < 60 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : new Date(iso).toLocaleDateString(); };

// ------------------------------------------------------------------ theme
// light is the default; the choice is remembered per browser
const setTheme = (t) => {
  document.documentElement.dataset.theme = t; localStorage.setItem("cw-theme-v2", t);
  const sun = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4" fill="currentColor"/><path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';
  const moon = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" fill="currentColor"/></svg>';
  $("#btn-theme").innerHTML = t === "dark" ? sun : moon;
  $("#btn-theme").title = t === "dark" ? "Switch to light theme" : "Switch to dark theme";
};
setTheme(localStorage.getItem("cw-theme-v2") || "light");
$("#btn-theme").addEventListener("click", () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));

// ------------------------------------------------------------------ markdown (escaped first, then a small safe subset)
function md(src) {
  const lines = esc(src).split("\n");
  let html = "", inList = false;
  const inline = (s) => s
    .replace(/\*\*(RETRACTED|CONCERN|NOT_FOUND)\*\*/g, '<b class="k-retracted">$1</b>')
    .replace(/\*\*(NEW_VERSION|CORRECTED)\*\*/g, '<b class="k-version">$1</b>')
    .replace(/\*\*(CONFLICT[^*]*)\*\*/g, '<b class="k-conflict">$1</b>')
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|[^*\w])_(.+?)_(?!\w)/g, "$1<em>$2</em>")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  // two list levels: top items (no indent) and nested items / continuations (indented)
  let top = null, sub = false;           // top: "ul" | "ol" | null
  const closeSub = () => { if (sub) { html += "</ul>"; sub = false; } };
  const closeTop = () => { closeSub(); if (top) { html += `</li></${top}>`; top = null; } };
  for (const raw of lines) {
    const l = raw.replace(/\s+$/, "");
    const topItem = l.match(/^(\d+\.|[-*])\s+(.*)/);
    const subItem = l.match(/^\s{2,}[-*]\s+(.*)/);
    const indented = /^\s{2,}\S/.test(l);
    if (topItem) {
      const kind = /\d/.test(topItem[1]) ? "ol" : "ul";
      closeSub();
      if (top && top !== kind) closeTop();
      html += top ? "</li><li>" : `<${kind}><li>`; top = kind;
      html += `<div class="li-h">${inline(topItem[2])}</div>`;
    } else if (top && subItem) {
      if (!sub) { html += '<ul class="sub">'; sub = true; }
      html += `<li>${inline(subItem[1])}</li>`;
    } else if (top && indented) {
      const t = l.trim();
      const block = /^&gt; /.test(t) ? `<blockquote>${inline(t.slice(5))}</blockquote>` : `<div class="li-c">${inline(t)}</div>`;
      // a quote under a claim belongs inside that claim's <li>
      html = sub && html.endsWith("</li>") ? html.slice(0, -5) + block + "</li>" : html + block;
    } else {
      if (!l.trim()) continue;
      closeTop();
      if (/^# /.test(l)) html += `<h1>${inline(l.slice(2))}</h1>`;
      else if (/^## /.test(l)) html += `<h2>${inline(l.slice(3))}</h2>`;
      else if (/^&gt; /.test(l)) html += `<blockquote>${inline(l.slice(5))}</blockquote>`;
      else if (/^---$/.test(l)) html += "<hr>";
      else html += `<p>${inline(l.trim())}</p>`;
    }
  }
  closeTop();
  return html;
}

// ------------------------------------------------------------------ tabs
const LOADERS = { library: () => loadLibrary(), brief: () => loadBriefs(), approvals: () => loadApprovals(), quarantine: () => loadQuarantine(), runs: () => loadRuns(), about: () => loadAbout() };
function showView(name) {
  $$("nav.tabs button").forEach((x) => x.classList.toggle("active", x.dataset.view === name));
  $$("section.view").forEach((v) => v.classList.toggle("active", v.id === "view-" + name));
  (LOADERS[name] || (() => {}))();
}
// routes look like #/library so the browser never jumps to an element with the same id
const route = () => location.hash.replace(/^#\/?/, "") || "control";
$$("nav.tabs button").forEach((b) => b.addEventListener("click", () => { history.replaceState(null, "", "#/" + b.dataset.view); showView(b.dataset.view); }));
window.addEventListener("hashchange", () => showView(route()));

// ------------------------------------------------------------------ stepper, ring, tiles, meters
function renderStepper() {
  $("#stepper").innerHTML = STAGES.map((s, i) => {
    const st = stepState[s] || {};
    return `<li class="${st.state || ""}"><div class="num">${st.state === "done" ? "✓" : st.state === "fail" ? "✗" : "0" + (i + 1)}</div>
      <div class="nm">${s}</div><div class="nt">${esc(st.note || STAGE_INFO[s])}</div>
      <span class="ms">${st.ms != null ? (st.ms / 1000).toFixed(1) + "s" : ""}</span></li>`;
  }).join("");
  const done = STAGES.filter((s) => ["done", "fail", "skip"].includes((stepState[s] || {}).state)).length;
  $("#ring-pct").textContent = done;
  $("#ring-fg").style.strokeDashoffset = 327 - (327 * done) / STAGES.length;
}
const K = { cand: 0, kept: 0, alerts: 0, quar: 0, appr: 0, human: null };
function renderTiles() {
  const set = (id, v) => ($(id).textContent = v == null ? "–" : v);
  set("#k-cand", S.run ? K.cand : null); set("#k-kept", S.run ? K.kept : null); set("#k-alerts", S.run ? K.alerts : null);
  set("#k-quar", S.run ? K.quar : null); set("#k-appr", S.run ? K.appr : null); set("#k-human", K.human);
}
function setStatus(status, label) {
  S.status = status;
  $("#status").className = "pill " + status;
  $("#status-text").textContent = label || status;
  $("#btn-run").disabled = status === "running";
  document.body.classList.toggle("running", status === "running");
}
function meters() {
  const b = S.budgets || {};
  const pct = (a, m) => Math.min(100, m ? (100 * a) / m : 0) + "%";
  $("#m-tools").textContent = `${S.tools} / ${b.max_tool_calls ?? "–"}`; $("#b-tools").style.width = pct(S.tools, b.max_tool_calls);
  $("#m-llm").textContent = `${S.llm} / ${b.max_llm_calls ?? "–"}`; $("#b-llm").style.width = pct(S.llm, b.max_llm_calls);
  $("#m-cost").textContent = `$${S.cost.toFixed(4)} / $${(b.max_cost_usd ?? 0).toFixed(2)}`; $("#b-cost").style.width = pct(S.cost, b.max_cost_usd);
  $("#s-calls").textContent = S.tools; $("#s-cost").textContent = "$" + S.cost.toFixed(4); $("#s-time").textContent = S.t.toFixed(1) + "s";
}
renderStepper();

// ------------------------------------------------------------------ event rows (shared by live view and replay)
const CAT = (e) => ["decision", "quarantine", "guard.scan", "dedupe"].includes(e.kind) ? "decision"
  : ["policy", "approval.requested", "approval.granted"].includes(e.kind) ? "policy"
  : e.kind.startsWith("tool.") || e.kind === "retry" ? "tool"
  : ["llm.result", "fallback"].includes(e.kind) ? "model" : "always";
function eventRow(e) {
  const t = `<span class="t">${(e.t ?? 0).toFixed(2)}s</span>`;
  const row = (cls, icon, what, right = "") => `<div class="ev ${cls}">${t}<span class="k">${icon}</span><div class="what">${what}</div><span>${right}</span></div>`;
  const args = (a) => a && Object.keys(a).length ? `<div class="args">${esc(JSON.stringify(a)).slice(0, 240)}</div>` : "";
  switch (e.kind) {
    case "run.start": return row("step", "◈", `<b>Run started</b> · trigger <code>${esc(e.trigger)}</code> · ${esc(e.started_by || "")} · model ${esc(e.llm_mode)}${e.offline ? " · offline" : ""}`);
    case "step.start": return row("step", e.index, `<b style="text-transform:capitalize">${esc(e.step)}</b> <span class="muted">· ${esc(STAGE_INFO[e.step] || "")}</span>`, `<span class="chip muted">${e.index}/${e.total}</span>`);
    case "step.end": return row(e.ok ? "done" : "err", e.ok ? "✓" : "✗", `<span class="muted">${esc(e.step)} · ${esc(e.note)}</span>`);
    case "step.skip": return row("", "–", `<span class="muted">${esc(e.step)} skipped for this run</span>`);
    case "policy":
      if (e.verdict === "allow") return "";
      return row(e.verdict === "deny" ? "deny" : "approval", e.verdict === "deny" ? "⛔" : "⏸",
        `<b>${esc(e.tool)}</b> · ${esc(e.reason)}<div class="args">policy ${esc(e.rule)}</div>`, `<span class="chip ${e.verdict}">${e.verdict.replace("_", " ")}</span>`);
    case "tool.call": return row("", "→", `<b>${esc(e.tool)}</b>${args(e.args)}`, `<span class="chip allow">allowed</span>`);
    case "tool.result": return row("", "←", `<span class="muted">${esc(e.tool)} returned in ${e.ms} ms</span>`);
    case "tool.error": return row("err", "!", `<b>${esc(e.tool)}</b> failed: ${esc(e.error)}`, `<span class="chip bad">error</span>`);
    case "tool.cancelled": return row("cancel", "✂", `${esc(e.tool)} CANCELLED after ${e.after_ms} ms · ${esc(e.reason)}`, `<span class="chip killed">killed</span>`);
    case "llm.result": return row("", "✦", `<span class="muted">model · <b>${esc(e.task)}</b> · ${esc(e.provider)} / ${esc(e.model)} · ${e.tokens_in}+${e.tokens_out} tokens</span>`);
    case "decision": return row("decision", "◆", `<b>${esc(e.what)}</b> → ${esc(e.outcome)}<div class="args">${esc(e.why)}</div>`, `<span class="chip info">decision</span>`);
    case "guard.scan": return e.level === "clean" ? row("", "🛡", `<span class="muted">guard: <b>${esc(e.file)}</b> is clean</span>`, `<span class="chip clean">clean</span>`) :
      row("quarantine", "🛡", `<b>guard: ${esc(e.file)}</b> · score ${e.score}<div class="args">${esc((e.findings || []).map((f) => f.rule + " @ " + f.channel).slice(0, 5).join(" · "))}</div>`, `<span class="chip ${e.level === "injection" ? "injection" : "warn"}">${esc(e.level)}</span>`);
    case "quarantine": return row("quarantine", "⛔", `<b>Quarantined ${esc(e.file)}</b><div class="args">${esc(e.action)}</div>`, `<span class="chip quarantine">quarantine</span>`);
    case "approval.requested": return row("approval", "⏸", `<b>Waiting for your approval (#${e.approval_id})</b> · ${esc(e.summary)} <span class="muted">— the run carries on</span>`, `<span class="chip needs_approval">needs you</span>`);
    case "approval.granted": return row("approval", "✔", `<b>Approval #${e.approval_id} granted</b> by ${esc(e.by)} → ${esc(e.tool)}`);
    case "fallback": return row("err", "↘", `model fallback from <b>${esc(e.provider)}</b> on ${esc(e.task)} <span class="muted">${esc(e.reason).slice(0, 140)}</span>`, `<span class="chip warn">fallback</span>`);
    case "retry": return row("", "↻", `<span class="muted">retry ${esc(e.host)} #${e.attempt} in ${e.wait_s}s (${esc(e.reason)})</span>`);
    case "dedupe": return row("", "≡", `<span class="muted">already in your library: “${esc(e.title)}”</span>`);
    case "kill.cleared": return row("approval", "↺", `<b>Kill switch cleared</b> by ${esc(e.by)} <span class="muted">(was: ${esc(e.previous_reason)})</span>`);
    case "run.killed": return row("cancel", "■", `RUN KILLED · ${esc(e.reason)}`, `<span class="chip killed">killed</span>`);
    case "run.stopped": return row("deny", "■", `<b>Run stopped</b> by policy ${esc(e.rule)} · ${esc(e.reason)}`);
    case "run.end": return row("end", "◼", `<b>Run ${esc(e.status)}</b> · ${e.tool_calls} tool calls · ${e.llm_calls} model calls · kept ${e.kept} · alerts ${e.alerts} · quarantined ${e.quarantined}<div class="args">human actions during the run: ${e.human_actions_during_run ?? 0} (counted from the trace) · approvals queued: ${e.approvals_queued ?? 0} (the run did not wait)</div>`, `<span class="chip ${e.status === "completed" ? "ok" : "bad"}">${esc(e.status)}</span>`);
    case "error": return row("err", "!", `<b>error</b> ${esc(e.error)}`);
    default: return "";
  }
}
const visible = (e) => S.filter === "all" || CAT(e) === S.filter || CAT(e) === "always";

function applyEvent(e, live = true) {
  if (e.kind === "run.start") {
    S.run = e.run_id; S.tools = 0; S.llm = 0; S.cost = 0; S.t = 0; stepState = {}; S.events = [];
    Object.assign(K, { cand: 0, kept: 0, alerts: 0, quar: 0, appr: 0, human: 0 });
    $("#feed").innerHTML = ""; $("#run-id").textContent = e.run_id; setStatus("running"); $("#run-flags").innerHTML = "";
  }
  if (e.run_id && S.run && e.run_id !== S.run && !String(e.run_id).startsWith("approval")) return;
  // never apply the same event twice (the last-run view and the live stream can overlap)
  const sk = e.run_id + ":" + e.seq;
  if (S.seen.has(sk)) return;
  S.seen.add(sk);
  S.events.push(e); S.t = e.t ?? S.t;
  switch (e.kind) {
    case "tool.call": S.tools++; break;
    case "llm.result": S.llm++; S.cost = e.cost_so_far ?? S.cost; break;
    case "step.start": stepState[e.step] = { state: "active" }; $("#now-step").textContent = e.step[0].toUpperCase() + e.step.slice(1);
      $("#now-sub").textContent = STAGE_INFO[e.step]; $("#s-step").textContent = `${e.index}/${e.total}`; break;
    case "step.end": stepState[e.step] = { state: e.ok ? "done" : "fail", note: e.note, ms: e.ms };
      if (e.step === "discover") { const m = String(e.note).match(/(\d+) candidate/); if (m) K.cand = +m[1]; } break;
    case "step.skip": stepState[e.step] = { state: "skip", note: "skipped" }; break;
    case "decision":
      if (/^triage:/.test(e.what) && e.outcome === "kept") K.kept++;
      if (/^(integrity|alert reference)/.test(e.what) && /RETRACT|NEW VERSION|NOT_FOUND|CORRECTED|CONCERN/i.test(e.outcome)) K.alerts++;
      break;
    case "quarantine": K.quar++; flag("quarantine", "⛔ tainted · irreversible tools locked"); break;
    case "approval.requested": K.appr++; break;
    case "run.killed": flag("killed", "■ killed by kill switch"); break;
    case "run.end":
      Object.assign(K, { cand: e.candidates, kept: e.kept, alerts: e.alerts, quar: e.quarantined, appr: e.approvals_queued ?? K.appr, human: e.human_actions_during_run ?? 0 });
      setStatus(e.status); $("#now-step").textContent = `Run ${e.status}`;
      $("#now-sub").textContent = `${e.kept} paper(s) kept · ${e.alerts} integrity alert(s) · ${e.quarantined} input(s) quarantined · ${e.pending_approvals} approval(s) waiting · ${e.elapsed_s}s`;
      refreshMini(); refreshState(); break;
  }
  if (["approval.requested", "quarantine"].includes(e.kind)) refreshMini();
  renderStepper(); renderTiles(); meters();
  if (live && visible(e)) {
    const html = eventRow(e);
    if (html) { const f = $("#feed"); const stick = f.scrollTop + f.clientHeight >= f.scrollHeight - 40; f.insertAdjacentHTML("beforeend", html); if (stick) f.scrollTop = f.scrollHeight; }
  }
}
function flag(cls, text) { if (![...$("#run-flags").children].some((c) => c.textContent === text)) $("#run-flags").insertAdjacentHTML("beforeend", `<span class="chip ${cls}">${esc(text)}</span>`); }
$$("#feed-filter button").forEach((b) => b.addEventListener("click", () => {
  $$("#feed-filter button").forEach((x) => x.classList.toggle("on", x === b)); S.filter = b.dataset.f;
  $("#feed").innerHTML = S.events.filter(visible).map(eventRow).join("") || `<div class="empty">Nothing in this filter yet.</div>`;
  $("#feed").scrollTop = $("#feed").scrollHeight;
}));

function connect() {
  const es = new EventSource("/api/events");
  es.onmessage = (m) => { try { applyEvent(JSON.parse(m.data)); } catch (err) { console.error(err); } };
  es.onerror = () => { es.close(); setTimeout(connect, 2000); };
}

// ------------------------------------------------------------------ actions
$("#btn-run").addEventListener("click", async () => { try { await api("/api/run", { method: "POST" }); toast("Run started. Hands off: it runs on its own."); } catch (e) { toast(e.message); } });
$("#btn-kill").addEventListener("click", async () => { const r = await api("/api/kill", { method: "POST" }); toast(r.was_running ? "Kill switch pulled: pending calls cancelled. Scheduler paused." : "Kill switch set: no automatic run until you resume."); refreshState(); });
$("#btn-resume").addEventListener("click", async () => { await api("/api/resume", { method: "POST" }); toast("Kill switch cleared: automatic runs can start again."); refreshState(); });
$("#modal-close").addEventListener("click", () => $("#modal").classList.remove("open"));
$("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") $("#modal").classList.remove("open"); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("#modal").classList.remove("open"); });

async function decide(id, what) {
  try {
    const r = await api(`/api/approvals/${id}/${what}`, { method: "POST" });
    toast(r.ok ? (what === "approve" ? "Approved and executed: " + (r.result || "") : "Rejected.") : "Blocked by policy: " + r.error);
  } catch (e) { toast(e.message); }
  refreshMini(); loadApprovals();
}
window.decide = decide;

// ------------------------------------------------------------------ side panels (control room)
async function refreshMini() {
  const [ap, q, dl] = await Promise.all([api("/api/approvals"), api("/api/quarantine"), api("/api/deadlines")]);
  const pending = ap.filter((a) => a.status === "pending");
  $("#mini-approvals").innerHTML = pending.length ? pending.map((a) => `<div class="item"><div class="title">${esc(a.summary || a.tool)}</div>
      <div class="meta"><code>${esc(a.tool)}</code> · ${esc(a.reason)}</div>
      <div class="actions"><button class="btn small ok" onclick="decide(${a.id},'approve')">Approve &amp; run</button><button class="btn small bad" onclick="decide(${a.id},'reject')">Reject</button></div></div>`).join("")
    : `<div class="empty">Nothing waits for you.</div>`;
  $("#mini-quarantine").innerHTML = q.length ? q.slice(0, 6).map((x) => `<div class="item"><div class="title"><span class="mono">${esc(x.source)}</span> <span class="chip ${x.level === "injection" ? "injection" : "warn"}">${esc(x.level)} · ${x.score}</span></div>
      <div class="meta">${esc([...new Set(x.findings.map((f) => f.rule.replace(/_/g, " ")))].slice(0, 4).join(" · "))}</div></div>`).join("") : `<div class="empty">No hostile input seen.</div>`;
  const inCal = dl.some((d) => d.status === "confirmed" && d.candidates[0] && d.candidates[0].iso);
  $("#mini-deadlines").innerHTML = (dl.length ? dl.slice(0, 5).map((d) => `<div class="item"><div class="title">${esc(d.item)} <span class="chip ${d.status === "conflict" ? "warn" : "ok"}">${d.status === "conflict" ? "conflict · confirm" : "confirmed"}</span></div>
      <div class="meta">${d.candidates.map((c) => `${esc(c.date)}${c.iso ? ` <span class="mono">(${esc(c.iso.replace("T", " "))})</span>` : ""} <span class="muted">· ${esc(c.who)}</span>`).join("<br>")}</div>
      <div class="meta">${d.status === "conflict" ? "not in your calendar until you confirm" : (d.candidates[0] && d.candidates[0].iso ? "✓ in your calendar" : "")} · from ${esc(d.source)}</div></div>`).join("")
    : `<div class="empty">No deadlines found yet. Drop an assignment email or lecture notes into the inbox.</div>`)
    + (inCal ? `<div class="item"><a class="btn small" href="/api/deadlines.ics" download>⬇ Download calendar (.ics)</a></div>` : "");
  const setCount = (id, n) => { $(id).textContent = n; $(id).classList.toggle("zero", !n); };
  setCount("#c-approvals", pending.length); setCount("#c-quarantine", q.length);
  if (!S.run) { K.appr = pending.length; }
}

// ------------------------------------------------------------------ approvals page
async function loadApprovals() {
  const ap = await api("/api/approvals");
  $("#approvals").innerHTML = ap.length ? ap.map((a) => {
    const pending = a.status === "pending";
    const body = a.args && a.args.body ? `<details ${pending ? "open" : ""}><summary>Preview what would be sent</summary><div class="preview"><div class="md">${md(a.args.body)}</div></div></details>` : "";
    return `<div class="ac ${pending ? "pending" : ""}"><div class="row"><div><h3>${esc(a.summary || a.tool)}</h3>
      <div class="meta">#${a.id} · <code>${esc(a.tool)}</code> · ${esc(a.reason)} · run ${esc(a.run_id)} · ${esc(ago(a.created_at))}</div>
      ${a.args && a.args.to ? `<div class="meta">to <b>${esc(a.args.to)}</b> · subject “${esc(a.args.subject)}”</div>` : ""}
      ${a.result ? `<div class="meta">result: ${esc(a.result)}</div>` : ""}</div>
      <div style="display:flex;gap:8px;align-items:center"><span class="chip ${esc(a.status)}">${esc(a.status)}</span>
      ${pending ? `<button class="btn small ok" onclick="decide(${a.id},'approve')">Approve &amp; run</button><button class="btn small bad" onclick="decide(${a.id},'reject')">Reject</button>` : ""}</div></div>${body}</div>`;
  }).join("") : `<div class="card"><div class="empty"><div class="empty-ico">⏸</div>No approvals yet. Set OWNER_EMAIL in .env and run once: the brief email will wait here for you.</div></div>`;
}

// ------------------------------------------------------------------ quarantine page
function groupFindings(findings) {
  const by = new Map();
  for (const f of findings) {
    const k = f.channel + "|" + f.excerpt;
    if (!by.has(k)) by.set(k, { channel: f.channel, excerpt: f.excerpt, rules: [] });
    if (!by.get(k).rules.includes(f.rule)) by.get(k).rules.push(f.rule);
  }
  return [...by.values()];
}
async function loadQuarantine() {
  const q = await api("/api/quarantine");
  $("#quarantine").innerHTML = q.length ? q.map((x) => `<div class="qc"><div class="row"><div><h3>${esc(x.source)}</h3><div class="meta muted">${esc(ago(x.created_at))} · run ${esc(x.run_id)}</div></div>
      <div class="sev"><span>${esc(x.level)} · ${x.score}</span><i style="--w:${Math.min(100, x.score * 3)}%"></i></div></div>
      <div class="did"><b>What Citewarden did:</b> ${esc(x.action)}.</div>
      <div class="finds">${groupFindings(x.findings).map((g) => `<div class="find"><div class="rules">${g.rules.map((r) => `<span class="chip ${r.endsWith(":quoted") || r.endsWith(":negated") ? "muted" : "injection"}">${esc(r.replace(/_/g, " "))}</span>`).join("")}</div>
        <span class="ch">${esc(g.channel)}</span><span class="ex">${esc(g.excerpt)}</span></div>`).join("")}</div></div>`).join("")
    : `<div class="card"><div class="empty"><div class="empty-ico">⛔</div>Nothing quarantined yet.<br><span class="muted">Try uploading a hostile file (Control room → Give it something), for example the Trap Pack's <span class="mono">11-lecture-notes.md</span> from the repo's <span class="mono">tests/trap_pack/inputs/research-study/</span>.</span></div></div>`;
}

// ------------------------------------------------------------------ library page
let LIB = [], LIBF = "all";
const ALERTS = ["retracted", "corrected", "concern", "not_found", "new_version"];
const LABEL = { retracted: "Retracted", corrected: "Corrected", concern: "Concern", not_found: "DOI not found", new_version: "New version", clean: "Clean", unchecked: "Unchecked" };
async function loadLibrary() {
  LIB = await api("/api/library");
  const n = (f) => LIB.filter(f).length;
  const alerts = n((p) => ALERTS.includes(p.integrity));
  $("#c-alerts").textContent = alerts; $("#c-alerts").classList.toggle("zero", !alerts);
  $("#lib-tiles").innerHTML = [["Papers", LIB.length, ""], ["Clean", n((p) => p.integrity === "clean"), "ok"], ["Retracted", n((p) => p.integrity === "retracted"), "bad"],
    ["New version", n((p) => p.integrity === "new_version"), ""], ["DOI not found", n((p) => p.integrity === "not_found"), "bad"],
    ["Needs review", n((p) => (p.review_flags || []).length), "warn"], ["With notes", n((p) => p.note_path), "ok"],
    ["PDFs saved", n((p) => p.pdf_path), "ok"]]
    .map(([l, v, c]) => `<div class="tile ${c}"><small>${l}</small><b>${v}</b></div>`).join("");
  drawLibrary();
}
function drawLibrary() {
  const q = $("#lib-search").value.trim().toLowerCase();
  const pass = (p) => (LIBF === "all" || (LIBF === "alert" && ALERTS.includes(p.integrity)) || p.integrity === LIBF
    || (LIBF === "review" && (p.review_flags || []).length) || (LIBF === "note" && p.note_path)) && (!q || p.title.toLowerCase().includes(q));
  const rows = LIB.filter(pass).sort((a, b) => (ALERTS.includes(b.integrity) - ALERTS.includes(a.integrity)) || ((b.relevance ?? -1) - (a.relevance ?? -1)));
  $("#lib-cards").innerHTML = rows.map((p) => {
    const id = p.arxiv_id ? `arXiv ${esc(p.arxiv_id)}${p.arxiv_version ? "v" + p.arxiv_version : ""}` : p.doi ? `DOI ${esc(p.doi)}` : "no identifier";
    const d = p.integrity_detail || {};
    const why = p.integrity === "retracted" ? `Retraction notice on Crossref · sources: ${esc((d.sources || []).join(", "))}`
      : p.integrity === "new_version" ? `You have v${esc(d.from)}; arXiv now has v${esc(d.to)}`
      : p.integrity === "not_found" ? "This DOI does not resolve in Crossref" : esc(p.relevance_reason || "");
    const flags = (p.review_flags || []).map((f) => `<div class="flag">⚑ ${esc(f)}</div>`).join("");
    return `<div class="pc ${p.note_path ? "clickable" : ""} alert-${esc(p.integrity || "unchecked")}" data-key="${esc(p.key)}" data-note="${p.note_path ? 1 : 0}">
      <div class="top"><h3>${esc(p.title.replace(/^RETRACTED:\s*/i, ""))}</h3><span class="chip ${esc(p.integrity || "unchecked")}">${LABEL[p.integrity] || esc(p.integrity)}</span></div>
      <div class="ids">${id}</div><div class="why">${why}</div>${flags}
      <div class="foot">${p.relevance != null ? `<span class="score">${p.relevance}/10 <i style="--w:${p.relevance * 10}%"></i></span>` : ""}
        <span>${esc((p.source || "").replace(/^seed: /, ""))}</span>
        <span style="margin-left:auto;display:flex;gap:6px">
          ${p.pdf_path ? `<a class="chip ok" href="/api/library/${encodeURIComponent(p.key)}/pdf" target="_blank" rel="noopener" onclick="event.stopPropagation()" title="Saved PDF${p.pdf_pages ? ", " + p.pdf_pages + " pages" : ""}">PDF ↗</a>` : ""}
          ${p.note_path ? `<span class="chip info">open note →</span>` : ""}</span></div></div>`;
  }).join("") || `<div class="card" style="grid-column:1/-1"><div class="empty"><div class="empty-ico">▤</div>No papers match. Run <span class="mono">citewarden seed</span> or start a run.</div></div>`;
  $$("#lib-cards .pc.clickable").forEach((c) => c.addEventListener("click", async () => {
    const n = await api(`/api/library/${encodeURIComponent(c.dataset.key)}/note`);
    $("#modal-title").textContent = "Reading note · every quote verified against the abstract"; $("#modal-body").innerHTML = md(n.markdown); $("#modal").classList.add("open");
  }));
}
$("#lib-search").addEventListener("input", drawLibrary);
$$("#lib-filter button").forEach((b) => b.addEventListener("click", () => { $$("#lib-filter button").forEach((x) => x.classList.toggle("on", x === b)); LIBF = b.dataset.f; drawLibrary(); }));

// ------------------------------------------------------------------ brief page
async function loadBriefs() {
  const list = await api("/api/briefs");
  $("#brief-list").innerHTML = list.map((b, i) => `<button data-name="${esc(b.name)}" class="${i ? "" : "active"}"><div class="r1">${esc(b.name.replace(".md", ""))}</div>
    <div class="s">${new Date(b.mtime * 1000).toLocaleString()}</div></button>`).join("") || `<div class="empty">None yet</div>`;
  const show = async (name) => { const b = await api(`/api/briefs/${encodeURIComponent(name)}`); $("#brief-body").innerHTML = md(b.markdown); };
  $$("#brief-list button").forEach((btn) => btn.addEventListener("click", () => { $$("#brief-list button").forEach((x) => x.classList.toggle("active", x === btn)); show(btn.dataset.name); }));
  if (list[0]) show(list[0].name);
}

// ------------------------------------------------------------------ runs & replay
let RP = { events: [], i: 0, timer: null, speed: 4 };
async function loadRuns() {
  const runs = await api("/api/runs");
  $("#run-list").innerHTML = runs.map((r) => `<button data-id="${esc(r.run_id)}"><div class="r1">${esc(r.run_id.replace(/^run-/, ""))}</div>
    <div class="s"><span class="chip ${esc(r.status)}">${esc(r.status)}</span>${esc(r.trigger)} · ${esc(r.llm_mode)} · ${r.summary.tool_calls ?? "?"} calls · ${esc(ago(r.started_at))}</div></button>`).join("")
    || `<div class="empty">No runs yet</div>`;
  $$("#run-list button").forEach((btn) => btn.addEventListener("click", async () => {
    $$("#run-list button").forEach((x) => x.classList.toggle("active", x === btn));
    stopReplay(); RP.events = await api(`/api/runs/${encodeURIComponent(btn.dataset.id)}/trace`); RP.i = RP.events.length;
    $("#rp-slider").max = RP.events.length; $("#rp-slider").value = RP.i;
    const end = RP.events.find((e) => e.kind === "run.end") || {};
    $("#rp-meta").innerHTML = end.status ? `<span>status <b>${esc(end.status)}</b></span><span>tool calls <b>${end.tool_calls}</b></span><span>model calls <b>${end.llm_calls}</b></span>
      <span>kept <b>${end.kept}</b></span><span>alerts <b>${end.alerts}</b></span><span>quarantined <b>${end.quarantined}</b></span><span>human actions <b>${end.human_actions_during_run ?? 0}</b></span><span>time <b>${end.elapsed_s}s</b></span>` : "";
    drawReplay();
  }));
  // open on the most recent run instead of an empty player
  const first = $("#run-list button");
  if (first && !RP.events.length) first.click(); else drawReplay();
}
function drawReplay() {
  const shown = RP.events.slice(0, RP.i);
  $("#rp-feed").innerHTML = shown.map(eventRow).join("") || `<div class="empty">Press play.</div>`;
  $("#rp-pos").textContent = `${RP.i} / ${RP.events.length}`; $("#rp-feed").scrollTop = $("#rp-feed").scrollHeight;
  const seen = new Set(shown.filter((e) => e.kind === "step.start").map((e) => e.step));
  $("#rp-stages").innerHTML = STAGES.map((s) => `<button data-s="${s}" class="${seen.has(s) ? "seen" : ""}">${s}</button>`).join("");
  $$("#rp-stages button").forEach((b) => b.addEventListener("click", () => {
    const idx = RP.events.findIndex((e) => e.kind === "step.start" && e.step === b.dataset.s);
    if (idx >= 0) { RP.i = idx + 1; $("#rp-slider").value = RP.i; drawReplay(); }
  }));
}
function stopReplay() { clearInterval(RP.timer); RP.timer = null; $("#rp-play").textContent = "▶ Play"; }
$("#rp-slider").addEventListener("input", (e) => { RP.i = +e.target.value; drawReplay(); });
$$("#rp-speed button").forEach((b) => b.addEventListener("click", () => { $$("#rp-speed button").forEach((x) => x.classList.toggle("on", x === b)); RP.speed = +b.dataset.s; if (RP.timer) { stopReplay(); $("#rp-play").click(); } }));
$("#rp-play").addEventListener("click", () => {
  if (RP.timer) return stopReplay();
  if (!RP.events.length) return toast("Pick a run first.");
  if (RP.i >= RP.events.length) RP.i = 0;
  $("#rp-play").textContent = "❚❚ Pause";
  RP.timer = setInterval(() => { RP.i++; $("#rp-slider").value = RP.i; drawReplay(); if (RP.i >= RP.events.length) stopReplay(); }, 360 / RP.speed);
});

// ------------------------------------------------------------------ state + about
async function refreshState() {
  const st = await api("/api/state");
  S.budgets = st.budgets; meters();
  $("#mode-chip").textContent = "model: " + (st.llm_mode === "live" ? st.models[0].split("/").pop() : "mock (no key)");
  if (st.running && S.status !== "running") setStatus("running");
  $("#btn-resume").hidden = !st.killed;
  const banner = $("#demo-banner");
  banner.hidden = !st.public_demo;
  if (st.public_demo) banner.textContent = `Public demo · up to ${st.runs_per_hour} runs per hour (${st.web_runs_left} left) · `
    + "emails are simulated and never sent · the library resets when the server restarts";
  $("#status").title = st.killed ? "Kill switch is set: scheduled and inbox runs are paused until you press Resume" : "";
  if (st.killed && !st.running) setStatus("killed", "killed · paused");
  else if (!st.running && S.status === "killed" && !st.killed) setStatus("idle");
  const alerts = ALERTS.reduce((n, k) => n + (st.library.by_integrity[k] || 0), 0);
  $("#c-alerts").textContent = alerts; $("#c-alerts").classList.toggle("zero", !alerts);
  return st;
}
async function loadAbout() {
  $("#rules").innerHTML = RULES.map(([id, h, p, t]) => `<div class="rule"><div class="id">${id}</div><h4>${h}</h4><p>${p}</p><div class="test">✓ ${t}</div></div>`).join("");
  const st = await refreshState();
  $("#integrations").innerHTML = Object.entries(st.integrations).map(([k, v]) => `<div>${esc(k)}</div><div><span class="chip ${/LIVE|SMTP/.test(v) ? "live" : "sim"}">${esc(v)}</span></div>`).join("")
    + `<div>model chain</div><div class="mono small">${esc(st.models.join(" → "))}</div><div>next scheduled run</div><div>${esc(st.next_scheduled || "off")}</div><div>inbox folder</div><div class="mono small">${esc(st.inbox_dir)}</div>`;
  if (document.activeElement !== $("#topics")) $("#topics").value = st.topics.join("\n");
}

// ------------------------------------------------------------------ giving it input from the browser
async function uploadFile(file) {
  if (!file) return;
  if (file.size > 2_000_000) return toast("That file is larger than 2 MB.");
  $("#drop-text").innerHTML = `<b>Uploading…</b><small>${esc(file.name)}</small>`;
  try {
    const r = await fetch(`/api/upload?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
    const j = await r.json();
    if (!r.ok) throw new Error(j.detail || r.statusText);
    toast(`${file.name} is in the inbox. A run has started.`);
  } catch (e) { toast(e.message); }
  $("#drop-text").innerHTML = `<b>Upload a file</b><small>Email, web page, PDF, Word, notes · 2 MB</small>`;
  $("#upload").value = "";
}
$("#upload").addEventListener("change", (e) => uploadFile(e.target.files[0]));
const drop = $("#drop");
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => uploadFile(e.dataTransfer.files[0]));
async function addPaper() {
  const ref = $("#add-ref").value.trim();
  if (!ref) return toast("Paste an arXiv link or id, or a DOI.");
  try {
    const r = await api("/api/add-paper", { method: "POST", body: JSON.stringify({ ref }) });
    toast(`Added ${r.added}. A run has started: it will check, file, note and save it.`); $("#add-ref").value = "";
  } catch (e) { toast(e.message); }
}
$$("#samples .try").forEach((b) => b.addEventListener("click", async () => {
  $$("#samples .try").forEach((x) => (x.disabled = true));
  try {
    const r = await api(`/api/sample/${b.dataset.sample}`, { method: "POST" });
    $("#try-watch").textContent = r.watch; $("#try-watch").classList.add("on");
    toast(`${b.querySelector("b").textContent}: sent to the agent. A run has started on its own.`);
  } catch (e) { toast(e.message); }
  setTimeout(() => $$("#samples .try").forEach((x) => (x.disabled = false)), 1500);
}));
$("#btn-add").addEventListener("click", addPaper);
$("#add-ref").addEventListener("keydown", (e) => { if (e.key === "Enter") addPaper(); });
$("#btn-topics").addEventListener("click", async () => {
  try {
    const r = await api("/api/topics", { method: "POST", body: JSON.stringify({ topics: $("#topics").value.split("\n") }) });
    $("#topics-msg").textContent = `Saved ${r.topics.length} topic(s). The next run searches arXiv for these.`; toast("Topics saved.");
  } catch (e) { toast(e.message); }
});

// On open, if no run is streaming, show the most recent run instead of an empty page.
async function loadLastRun() {
  if (S.run) return;
  const runs = await api("/api/runs").catch(() => []);
  const last = runs.find((r) => r.status !== "running");
  if (!last || S.run) return;
  const events = await api(`/api/runs/${encodeURIComponent(last.run_id)}/trace`).catch(() => []);
  if (S.run && S.run !== last.run_id) return;
  const fresh = !S.run;
  events.forEach((e) => applyEvent(e));
  if (fresh) {
    $("#run-id").textContent = `${last.run_id} · last run`;
    $("#now-sub").textContent = `Last run (${last.trigger}, ${ago(last.started_at)}): ` + $("#now-sub").textContent;
  }
}

refreshState(); refreshMini(); loadLibrary(); renderTiles(); connect();
loadLastRun();
if (route() !== "control") showView(route());
setInterval(() => { if (S.status !== "running") refreshState(); }, 5000);
