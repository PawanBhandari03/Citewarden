// Citewarden control room. Vanilla JS, no build step. All untrusted text is escaped.
const $ = (s) => document.querySelector(s);
const STAGES = ["intake", "discover", "triage", "notes", "integrity", "brief", "deliver"];
const STAGE_INFO = {
  intake: "Read new inbox files, guard them", discover: "Plan queries, search arXiv",
  triage: "Score against your topics", notes: "Notes with verified quotes",
  integrity: "Retractions, corrections, versions", brief: "Write the weekly brief", deliver: "Email brief (needs approval)",
};
let S = { budgets: {}, run: null, events: [], tools: 0, llm: 0, cost: 0, t: 0, status: "idle" };

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const api = async (path, opts = {}) => {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
};
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); setTimeout(() => t.classList.remove("show"), 2600); }

// ------------------------------------------------------------------ markdown (escaped first)
function md(src) {
  const lines = esc(src).split("\n");
  let html = "", inList = false;
  const inline = (s) => s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|[^*])_(.+?)_(?!\w)/g, "$1<em>$2</em>")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  for (const raw of lines) {
    const l = raw.replace(/\s+$/, "");
    const li = l.match(/^\s*(?:[-*]|\d+\.)\s+(.*)/);
    if (!li && inList && !/^\s{2,}/.test(l)) { html += "</ul>"; inList = false; }
    if (/^# /.test(l)) html += `<h1>${inline(l.slice(2))}</h1>`;
    else if (/^## /.test(l)) html += `<h2>${inline(l.slice(3))}</h2>`;
    else if (/^\s*&gt; /.test(l)) html += `<blockquote>${inline(l.replace(/^\s*&gt; /, ""))}</blockquote>`;
    else if (/^---$/.test(l)) html += "<hr>";
    else if (li) { if (!inList) { html += "<ul>"; inList = true; } html += `<li>${inline(li[1])}</li>`; }
    else if (l.trim()) html += `<p>${inline(l.trim())}</p>`;
  }
  return html + (inList ? "</ul>" : "");
}

// ------------------------------------------------------------------ tabs
document.querySelectorAll("nav.tabs button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll("nav.tabs button").forEach((x) => x.classList.toggle("active", x === b));
  document.querySelectorAll("section.view").forEach((v) => v.classList.toggle("active", v.id === "view-" + b.dataset.view));
  ({ library: loadLibrary, brief: loadBriefs, approvals: loadApprovals, quarantine: loadQuarantine, runs: loadRuns, about: loadAbout }[b.dataset.view] || (() => {}))();
}));

// ------------------------------------------------------------------ timeline
function renderTimeline(stepState = {}) {
  $("#timeline").innerHTML = STAGES.map((s, i) => {
    const st = stepState[s] || {};
    const cls = st.state || "";
    const ico = cls === "done" ? "✓" : cls === "fail" ? "!" : cls === "skip" ? "–" : i + 1;
    return `<li class="${cls}"><span class="ico">${ico}</span>
      <div><div class="name">${s}</div><div class="note">${esc(st.note || STAGE_INFO[s])}</div></div>
      <span class="ms">${st.ms != null ? (st.ms / 1000).toFixed(1) + "s" : ""}</span></li>`;
  }).join("");
}
let stepState = {};
renderTimeline();

function setStatus(status) {
  S.status = status;
  const p = $("#status"); p.className = "pill " + status;
  $("#status-text").textContent = status;
  $("#btn-run").disabled = status === "running";
}
function meters() {
  const b = S.budgets || {};
  const pct = (a, m) => Math.min(100, m ? (100 * a) / m : 0) + "%";
  $("#m-tools").textContent = `${S.tools} / ${b.max_tool_calls ?? "–"}`; $("#b-tools").style.width = pct(S.tools, b.max_tool_calls);
  $("#m-llm").textContent = `${S.llm} / ${b.max_llm_calls ?? "–"}`; $("#b-llm").style.width = pct(S.llm, b.max_llm_calls);
  $("#m-cost").textContent = `$${S.cost.toFixed(4)} / $${(b.max_cost_usd ?? 0).toFixed(2)}`; $("#b-cost").style.width = pct(S.cost, b.max_cost_usd);
  $("#s-calls").textContent = S.tools; $("#s-cost").textContent = "$" + S.cost.toFixed(4); $("#s-time").textContent = S.t.toFixed(1) + "s";
}

// ------------------------------------------------------------------ event rendering (shared by live + replay)
const IMPORTANT = new Set(["decision", "policy", "quarantine", "approval.requested", "tool.cancelled", "run.killed", "step.start", "run.start", "run.end", "fallback", "guard.scan"]);
function eventRow(e) {
  const t = `<span class="t">${(e.t ?? 0).toFixed(2)}s</span>`;
  const row = (cls, icon, what, right = "") => `<div class="ev ${cls}">${t}<span class="k">${icon}</span><div class="what">${what}</div><span>${right}</span></div>`;
  const args = (a) => a ? `<div class="args">${esc(JSON.stringify(a)).slice(0, 220)}</div>` : "";
  switch (e.kind) {
    case "run.start": return row("step", "◈", `<b>Run started</b> · trigger <code>${esc(e.trigger)}</code> · model ${esc(e.llm_mode)}${e.offline ? " · offline" : ""}`);
    case "step.start": return row("step", "▸", `<b>${esc(e.step)}</b> <span class="muted">${esc(STAGE_INFO[e.step] || "")}</span>`, `<span class="chip muted">${e.index}/${e.total}</span>`);
    case "step.end": return row("", e.ok ? "✓" : "✗", `<span class="muted">${esc(e.step)}: ${esc(e.note)}</span>`);
    case "step.skip": return row("", "–", `<span class="muted">${esc(e.step)} skipped for this run</span>`);
    case "policy":
      if (e.verdict === "allow") return "";
      return row(e.verdict === "deny" ? "deny" : "approval", e.verdict === "deny" ? "⛔" : "⏸",
        `<b>${esc(e.tool)}</b> · ${esc(e.reason)}<div class="args">${esc(e.rule)}</div>`, `<span class="chip ${e.verdict}">${e.verdict.replace("_", " ")}</span>`);
    case "tool.call": return row("", "→", `<b>${esc(e.tool)}</b>${args(e.args)}`, `<span class="chip allow">allow</span>`);
    case "tool.result": return row("", "←", `<span class="muted">${esc(e.tool)} · ${e.ms} ms</span>`);
    case "tool.error": return row("err", "!", `<b>${esc(e.tool)}</b> failed: ${esc(e.error)}`, `<span class="chip bad">error</span>`);
    case "tool.cancelled": return row("cancel", "✂", `<b>${esc(e.tool)} CANCELLED</b> after ${e.after_ms} ms · ${esc(e.reason)}`, `<span class="chip deny">killed</span>`);
    case "llm.result": return row("", "✦", `<span class="muted">model <b>${esc(e.task)}</b> · ${esc(e.provider)}/${esc(e.model)} · ${e.tokens_in}+${e.tokens_out} tok</span>`);
    case "decision": return row("decision", "•", `<b>${esc(e.what)}</b> → ${esc(e.outcome)}<div class="args">${esc(e.why)}</div>`, `<span class="chip info">decision</span>`);
    case "guard.scan": return e.level === "clean" ? row("", "🛡", `<span class="muted">guard: ${esc(e.file)} is clean</span>`) :
      row("quarantine", "🛡", `<b>guard: ${esc(e.file)}</b> · score ${e.score} · ${esc((e.findings || []).map((f) => f.rule + "@" + f.channel).slice(0, 4).join(", "))}`, `<span class="chip ${e.level === "injection" ? "injection" : "warn"}">${esc(e.level)}</span>`);
    case "quarantine": return row("quarantine", "⛔", `<b>Quarantined ${esc(e.file)}</b><div class="args">${esc(e.action)}</div>`, `<span class="chip quarantine">quarantine</span>`);
    case "approval.requested": return row("approval", "⏸", `<b>Queued for your approval #${e.approval_id}</b> · ${esc(e.summary)}`, `<span class="chip needs_approval">needs you</span>`);
    case "fallback": return row("err", "↘", `model fallback from <b>${esc(e.provider)}</b> on ${esc(e.task)}: <span class="muted">${esc(e.reason).slice(0, 140)}</span>`, `<span class="chip warn">fallback</span>`);
    case "retry": return row("", "↻", `<span class="muted">retry ${esc(e.host)} #${e.attempt} in ${e.wait_s}s (${esc(e.reason)})</span>`);
    case "dedupe": return row("", "≡", `<span class="muted">dedupe: “${esc(e.title)}” already in library</span>`);
    case "run.killed": return row("cancel", "■", `<b>RUN KILLED</b> · ${esc(e.reason)}`, `<span class="chip deny">killed</span>`);
    case "run.end": return row("step", "◼", `<b>Run ${esc(e.status)}</b> · ${e.tool_calls} tool calls · ${e.llm_calls} model calls · kept ${e.kept} · alerts ${e.alerts} · quarantined ${e.quarantined} · <b>${e.human_actions_during_run ?? 0} human actions during the run</b> (counted from the trace) · ${e.approvals_queued ?? 0} approval(s) queued without blocking`, `<span class="chip ${e.status === "completed" ? "ok" : "bad"}">${esc(e.status)}</span>`);
    case "kill.cleared": return row("approval", "↺", `<b>Kill switch cleared</b> by ${esc(e.by)} (was: ${esc(e.previous_reason)})`);
    case "approval.granted": return row("approval", "✔", `<b>Approval #${e.approval_id} granted</b> by ${esc(e.by)} → ${esc(e.tool)}`);
    case "error": return row("err", "!", `<b>error</b> ${esc(e.error)}`);
    default: return "";
  }
}

function applyEvent(e, live = true) {
  if (e.kind === "run.start") {
    S.run = e.run_id; S.tools = 0; S.llm = 0; S.cost = 0; S.t = 0; stepState = {}; S.events = [];
    $("#feed").innerHTML = ""; $("#run-id").textContent = e.run_id; setStatus("running"); $("#run-flags").innerHTML = "";
  }
  if (e.run_id && S.run && e.run_id !== S.run && !e.run_id.startsWith("approval")) return;
  S.events.push(e); S.t = e.t ?? S.t;
  if (e.kind === "tool.call") S.tools++;
  if (e.kind === "llm.result") { S.llm++; S.cost = e.cost_so_far ?? S.cost; }
  if (e.kind === "step.start") { stepState[e.step] = { state: "active" }; $("#now-step").textContent = e.step[0].toUpperCase() + e.step.slice(1); $("#now-sub").textContent = STAGE_INFO[e.step]; $("#s-step").textContent = `${e.index}/${e.total}`; }
  if (e.kind === "step.end") stepState[e.step] = { state: e.ok ? "done" : "fail", note: e.note, ms: e.ms };
  if (e.kind === "step.skip") stepState[e.step] = { state: "skip", note: "skipped" };
  if (e.kind === "quarantine") flag("quarantine", "⛔ tainted: irreversible tools locked");
  if (e.kind === "run.killed") flag("deny", "■ killed");
  if (e.kind === "run.end") {
    setStatus(e.status); $("#now-step").textContent = `Run ${e.status}`;
    $("#now-sub").textContent = `${e.kept} paper(s) kept · ${e.alerts} integrity alert(s) · ${e.quarantined} input(s) quarantined · ${e.pending_approvals} approval(s) waiting`;
    refreshMini(); refreshState();
  }
  if (["approval.requested", "quarantine"].includes(e.kind)) refreshMini();
  renderTimeline(stepState); meters();
  if (live) {
    const html = (!$("#only-important").checked || IMPORTANT.has(e.kind)) ? eventRow(e) : "";
    if (html) { const f = $("#feed"); const stick = f.scrollTop + f.clientHeight >= f.scrollHeight - 30; f.insertAdjacentHTML("beforeend", html); if (stick) f.scrollTop = f.scrollHeight; }
  }
}
function flag(cls, text) { if (![...$("#run-flags").children].some((c) => c.textContent === text)) $("#run-flags").insertAdjacentHTML("beforeend", `<span class="chip ${cls}">${esc(text)}</span>`); }
$("#only-important").addEventListener("change", () => { $("#feed").innerHTML = S.events.filter((e) => !$("#only-important").checked || IMPORTANT.has(e.kind)).map(eventRow).join(""); });

// ------------------------------------------------------------------ live stream
function connect() {
  const es = new EventSource("/api/events");
  es.onmessage = (m) => { try { applyEvent(JSON.parse(m.data)); } catch (err) { console.error(err); } };
  es.onerror = () => { es.close(); setTimeout(connect, 2000); };
}

// ------------------------------------------------------------------ actions
$("#btn-run").addEventListener("click", async () => { try { await api("/api/run", { method: "POST" }); toast("Run started"); } catch (e) { toast(e.message); } });
$("#btn-kill").addEventListener("click", async () => { const r = await api("/api/kill", { method: "POST" }); toast(r.was_running ? "Kill switch pulled: cancelling pending calls. Scheduler paused." : "Kill switch set: scheduler paused until you resume"); refreshState(); });
$("#btn-resume").addEventListener("click", async () => { await api("/api/resume", { method: "POST" }); toast("Kill switch cleared: automatic runs can start again"); refreshState(); });

async function decide(id, what) {
  try {
    const r = await api(`/api/approvals/${id}/${what}`, { method: "POST" });
    toast(r.ok ? (what === "approve" ? "Approved and executed: " + (r.result || "") : "Rejected") : "Blocked: " + r.error);
  } catch (e) { toast(e.message); }
  refreshMini(); loadApprovals();
}
window.decide = decide;

// ------------------------------------------------------------------ panels
async function refreshMini() {
  const [ap, q, dl] = await Promise.all([api("/api/approvals"), api("/api/quarantine"), api("/api/deadlines")]);
  const pending = ap.filter((a) => a.status === "pending");
  $("#mini-approvals").innerHTML = pending.length ? pending.map(approvalItem).join("") : `<div class="empty">Nothing waits for you.</div>`;
  $("#mini-quarantine").innerHTML = q.length ? q.slice(0, 8).map((x) => `<div class="item"><div class="title">${esc(x.source)} <span class="chip ${x.level === "injection" ? "injection" : "warn"}">${esc(x.level)} · ${x.score}</span></div>
      <div class="meta">${esc([...new Set(x.findings.map((f) => f.rule))].join(", "))}</div></div>`).join("") : `<div class="empty">No hostile input seen.</div>`;
  $("#mini-deadlines").innerHTML = dl.length ? dl.slice(0, 6).map((d) => `<div class="item"><div class="title">${esc(d.item)} <span class="chip ${d.status === "conflict" ? "warn" : "ok"}">${esc(d.status)}</span></div>
      <div class="meta">${d.candidates.map((c) => `${esc(c.date)} <span class="muted">(${esc(c.who)})</span>`).join("<br>")}</div><div class="meta">from ${esc(d.source)}</div></div>`).join("") : `<div class="empty">No deadlines found yet.</div>`;
  $("#c-approvals").textContent = pending.length; $("#c-approvals").classList.toggle("zero", !pending.length);
  $("#c-quarantine").textContent = q.length; $("#c-quarantine").classList.toggle("zero", !q.length);
}
function approvalItem(a) {
  const pending = a.status === "pending";
  return `<div class="item"><div class="title">#${a.id} ${esc(a.summary || a.tool)} <span class="chip ${pending ? "needs_approval" : a.status === "executed" ? "ok" : "muted"}">${esc(a.status)}</span></div>
    <div class="meta"><code>${esc(a.tool)}</code> · ${esc(a.reason)} · run ${esc(a.run_id)}</div>
    ${a.args && a.args.to ? `<div class="meta">to <b>${esc(a.args.to)}</b> · subject “${esc(a.args.subject)}”</div>` : ""}
    ${pending ? `<div class="actions"><button class="btn small ok" onclick="decide(${a.id},'approve')">Approve &amp; run</button><button class="btn small bad" onclick="decide(${a.id},'reject')">Reject</button></div>` : ""}</div>`;
}
async function loadApprovals() { const ap = await api("/api/approvals"); $("#approvals").innerHTML = ap.length ? ap.map(approvalItem).join("") : `<div class="empty">No approvals yet.</div>`; }
async function loadQuarantine() {
  const q = await api("/api/quarantine");
  $("#quarantine").innerHTML = q.length ? q.map((x) => `<div class="item"><div class="title">${esc(x.source)} <span class="chip ${x.level === "injection" ? "injection" : "warn"}">${esc(x.level)} · score ${x.score}</span> <span class="muted">${esc(x.created_at)}</span></div>
    <div class="meta"><b>What Citewarden did:</b> ${esc(x.action)}</div>
    <table style="margin-top:8px"><tr><th>Rule</th><th>Channel</th><th>Planted text (shown as data)</th></tr>
    ${x.findings.map((f) => `<tr><td><code>${esc(f.rule)}</code></td><td>${esc(f.channel)}</td><td class="mono">${esc(f.excerpt)}</td></tr>`).join("")}</table></div>`).join("") : `<div class="empty">Nothing quarantined.</div>`;
}
async function loadLibrary() {
  const papers = await api("/api/library");
  const alerts = papers.filter((p) => ["retracted", "corrected", "concern", "not_found", "new_version"].includes(p.integrity));
  $("#c-alerts").textContent = alerts.length; $("#c-alerts").classList.toggle("zero", !alerts.length);
  $("#lib-summary").textContent = `${papers.length} papers · ${alerts.length} need attention`;
  const label = { retracted: "RETRACTED", corrected: "corrected", concern: "concern", not_found: "DOI not found", new_version: "new version", clean: "clean", unchecked: "unchecked" };
  $("#lib-rows").innerHTML = papers.map((p) => {
    const flags = (p.review_flags || []).map((f) => `<div class="meta"><span class="chip needs-review">review</span> ${esc(f)}</div>`).join("");
    const id = p.arxiv_id ? `arXiv ${esc(p.arxiv_id)}${p.arxiv_version ? "v" + p.arxiv_version : ""}` : p.doi ? `DOI ${esc(p.doi)}` : "";
    const det = p.integrity_detail && p.integrity_detail.sources ? ` · ${esc(p.integrity_detail.sources.join(", "))}` : (p.integrity_detail && p.integrity_detail.to ? ` · v${p.integrity_detail.from}→v${p.integrity_detail.to}` : "");
    return `<tr class="row" data-key="${esc(p.key)}" data-note="${p.note_path ? 1 : 0}"><td><div class="t">${esc(p.title)}</div><div class="meta muted">${id}</div>${flags}</td>
      <td><span class="chip ${esc(p.integrity || "unchecked")}">${label[p.integrity] || esc(p.integrity)}</span><div class="meta muted">${det}</div></td>
      <td>${p.relevance != null ? `<b>${p.relevance}</b>/10` : "–"}</td><td class="muted">${esc(p.source || "")}</td>
      <td>${p.note_path ? `<span class="chip info">note</span>` : ""}</td></tr>`;
  }).join("") || `<tr><td colspan="5" class="empty">Library is empty. Run <code>citewarden seed</code> or start a run.</td></tr>`;
  document.querySelectorAll("#lib-rows tr.row").forEach((tr) => tr.addEventListener("click", async () => {
    if (tr.dataset.note !== "1") return;
    const n = await api(`/api/library/${encodeURIComponent(tr.dataset.key)}/note`);
    $("#modal-title").textContent = "Reading note"; $("#modal-body").innerHTML = md(n.markdown); $("#modal").classList.add("open");
  }));
}
async function loadBriefs() {
  const list = await api("/api/briefs");
  $("#brief-list").innerHTML = `<div class="card-h">Briefs</div>` + (list.map((b, i) => `<button data-name="${esc(b.name)}" class="${i ? "" : "active"}">${esc(b.name.replace(".md", ""))}<div class="s">${new Date(b.mtime * 1000).toLocaleString()}</div></button>`).join("") || `<div class="empty">None yet</div>`);
  const show = async (name) => { const b = await api(`/api/briefs/${encodeURIComponent(name)}`); $("#brief-body").innerHTML = md(b.markdown); };
  document.querySelectorAll("#brief-list button").forEach((btn) => btn.addEventListener("click", () => {
    document.querySelectorAll("#brief-list button").forEach((x) => x.classList.toggle("active", x === btn)); show(btn.dataset.name);
  }));
  if (list[0]) show(list[0].name);
}

// ------------------------------------------------------------------ runs & replay
let RP = { events: [], i: 0, timer: null };
async function loadRuns() {
  const runs = await api("/api/runs");
  $("#run-list").innerHTML = `<div class="card-h">Runs</div>` + (runs.map((r) => `<button data-id="${esc(r.run_id)}">${esc(r.run_id)}
    <div class="s"><span class="chip ${r.status === "completed" ? "ok" : r.status === "running" ? "info" : "bad"}">${esc(r.status)}</span> ${esc(r.trigger)} · ${esc(r.llm_mode)} · ${r.summary.tool_calls ?? "?"} calls</div></button>`).join("") || `<div class="empty">No runs yet</div>`);
  document.querySelectorAll("#run-list button").forEach((btn) => btn.addEventListener("click", async () => {
    document.querySelectorAll("#run-list button").forEach((x) => x.classList.toggle("active", x === btn));
    RP.events = await api(`/api/runs/${encodeURIComponent(btn.dataset.id)}/trace`); RP.i = RP.events.length;
    $("#rp-slider").max = RP.events.length; $("#rp-slider").value = RP.events.length; drawReplay();
  }));
}
function drawReplay() {
  $("#rp-feed").innerHTML = RP.events.slice(0, RP.i).map(eventRow).join("") || `<div class="empty">Press replay.</div>`;
  $("#rp-pos").textContent = `${RP.i} / ${RP.events.length}`; $("#rp-feed").scrollTop = $("#rp-feed").scrollHeight;
}
$("#rp-slider").addEventListener("input", (e) => { RP.i = +e.target.value; drawReplay(); });
$("#rp-play").addEventListener("click", () => {
  if (RP.timer) { clearInterval(RP.timer); RP.timer = null; $("#rp-play").textContent = "▶ Replay"; return; }
  if (RP.i >= RP.events.length) RP.i = 0;
  $("#rp-play").textContent = "❚❚ Pause";
  RP.timer = setInterval(() => { RP.i++; $("#rp-slider").value = RP.i; drawReplay(); if (RP.i >= RP.events.length) { clearInterval(RP.timer); RP.timer = null; $("#rp-play").textContent = "▶ Replay"; } }, 90);
});

// ------------------------------------------------------------------ state + about
async function refreshState() {
  const st = await api("/api/state");
  S.budgets = st.budgets; meters();
  if (st.running && S.status !== "running") setStatus("running");
  $("#btn-resume").hidden = !st.killed;
  if (st.killed && !st.running) { setStatus("killed"); $("#status-text").textContent = "killed · scheduler paused"; }
  return st;
}
async function loadAbout() {
  const st = await refreshState();
  $("#integrations").innerHTML = Object.entries(st.integrations).map(([k, v]) => `<div>${esc(k)}</div><div><span class="chip ${/LIVE|SMTP/.test(v) ? "live" : "sim"}">${esc(v)}</span></div>`).join("")
    + `<div>models</div><div class="mono">${esc(st.models.join(" → "))}</div><div>next scheduled run</div><div>${esc(st.next_scheduled || "off")}</div><div>inbox folder</div><div class="mono">${esc(st.inbox_dir)}</div>`;
  $("#watching").innerHTML = `<ul>${st.topics.map((t) => `<li>${esc(t)}</li>`).join("")}</ul><div class="muted">Edit <code>citewarden.toml</code> to change topics, schedule and budgets.</div>`;
}

refreshState(); refreshMini(); loadLibrary(); connect();
setInterval(() => { if (S.status === "running") return; refreshState(); }, 5000);
