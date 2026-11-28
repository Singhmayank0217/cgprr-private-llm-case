/* Counsellor Assist & Hirrx Match — local demo UI.
   Plain JS, no build step, no dependencies. Every figure on screen comes from
   the Python API on 127.0.0.1; nothing here calls the internet. */
"use strict";

// ------------------------------------------------------------------ utils
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
const throttle = (fn, ms) => { let last = 0, t; return (...a) => {
  const now = Date.now(); clearTimeout(t);
  if (now - last >= ms) { last = now; fn(...a); } else t = setTimeout(() => { last = Date.now(); fn(...a); }, ms - (now - last));
}; };
const inr = (x) => "₹" + Math.round(x).toLocaleString("en-IN");
const fmt = (x, d = 0) => Number(x).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
const pct = (x) => (x * 100).toFixed(1) + "%";
const store = {
  get(k, d) { try { const v = localStorage.getItem("cgprr." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("cgprr." + k, JSON.stringify(v)); } catch { /* private mode */ } },
  sget(k, d) { try { const v = sessionStorage.getItem("cgprr." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  sset(k, v) { try { sessionStorage.setItem("cgprr." + k, JSON.stringify(v)); } catch { /* ignore */ } },
};
// Filters and tabs live in the query string, so a filtered view can be shared or bookmarked.
const qp = {
  get(k, d = "") { return new URLSearchParams(location.search).get(k) ?? d; },
  set(obj) {
    const u = new URL(location.href);
    for (const [k, v] of Object.entries(obj)) (v === "" || v == null) ? u.searchParams.delete(k) : u.searchParams.set(k, v);
    const next = u.pathname + u.search;
    if (next !== location.pathname + location.search) history.replaceState({}, "", next);
  },
};
const LANG = { en: "English", "hi-Latn": "Hindi · Roman", "bn-Latn": "Bengali · Roman" };

// ------------------------------------------------------------------ API with graceful recovery
class ApiError extends Error { constructor(msg, status, detail) { super(msg); this.status = status; this.detail = detail; } }

let inflight = 0, busyT = null;
function busy(delta) {
  inflight = Math.max(0, inflight + delta);
  const bar = $("#busy");
  if (inflight && !busyT && !bar.classList.contains("on")) busyT = setTimeout(() => { busyT = null; if (inflight) bar.classList.add("on"); }, 120);
  if (!inflight) { clearTimeout(busyT); busyT = null; bar.classList.remove("on"); }
}
async function api(path, opts = {}) {
  busy(+1);
  try { return await apiRaw(path, opts); } finally { busy(-1); }
}
async function apiRaw(path, { method = "GET", body, retries = method === "GET" ? 1 : 0, timeout = 20000 } = {}) {
  for (let attempt = 0; ; attempt++) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), timeout);
    try {
      const res = await fetch(path, {
        method, signal: ctl.signal,
        headers: body ? { "Content-Type": "application/json" } : undefined,
        body: body ? JSON.stringify(body) : undefined,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new ApiError(data.error || res.statusText, res.status, data.detail);
      hideBanner();
      return data;
    } catch (e) {
      const network = !(e instanceof ApiError);
      if (network && attempt < retries) { await new Promise((r) => setTimeout(r, 400 * (attempt + 1))); continue; }
      if (network) showBanner("Can't reach the local server. Is `python run_demo.py --serve` still running?");
      throw e;
    } finally { clearTimeout(timer); }
  }
}

let bannerRetry = null;
function showBanner(msg) {
  const b = $("#banner");
  b.innerHTML = `<span>${esc(msg)}</span><button class="btn small" type="button">Retry</button>`;
  b.hidden = false;
  $("button", b).onclick = () => { hideBanner(); (bannerRetry || render)(); };
  setHealth(false);
}
function hideBanner() { $("#banner").hidden = true; }
function setHealth(ok, text) {
  $("#health-dot").className = "dot " + (ok ? "ok" : "bad");
  $("#health-text").textContent = text || (ok ? "Local server OK" : "Server unreachable");
}

// ------------------------------------------------------------------ toasts, modal, drawer
function toast(msg, { action, onAction, ms = 5000 } = {}) {
  const t = document.createElement("div");
  t.className = "toast";
  t.innerHTML = `<span>${esc(msg)}</span>${action ? `<button type="button">${esc(action)}</button>` : ""}`;
  $("#toasts").append(t);
  const kill = () => t.remove();
  if (action) $("button", t).onclick = () => { kill(); onAction?.(); };
  setTimeout(kill, ms);
}

let lastFocus = null;
// Overlays: unhide, then add .open next frame so the CSS transition runs from the
// current value (interruptible). Closing removes .open and hides after the exit time.
function showLayer(el) {
  clearTimeout(el._hideT);
  el.hidden = false;
  void el.offsetWidth;                       // commit the closed state first
  el.classList.add("open");
}
function hideLayer(el, ms = 130) {
  el.classList.remove("open");
  clearTimeout(el._hideT);
  el._hideT = setTimeout(() => { if (!el.classList.contains("open")) el.hidden = true; }, ms);
}
// Origin awareness: the dialog grows out of the control that opened it.
function originFrom(trigger, box) {
  if (!trigger || !trigger.getBoundingClientRect || trigger === document.body) { box.style.transformOrigin = "50% 0"; return; }
  const t = trigger.getBoundingClientRect(), b = box.getBoundingClientRect();
  box.style.transformOrigin = `${t.left + t.width / 2 - b.left}px ${t.top + t.height / 2 - b.top}px`;
}
function confirmDialog({ title, body, confirmLabel = "Confirm", danger = false, typeToConfirm = null }) {
  return new Promise((resolve) => {
    const wrap = $("#modal"), m = $(".modal", wrap);
    lastFocus = document.activeElement;
    m.innerHTML = `
      <h2 id="modal-title">${esc(title)}</h2>
      <div class="small">${body}</div>
      ${typeToConfirm ? `<label class="field" style="margin-top:14px">Type <code>${esc(typeToConfirm)}</code> to confirm
        <input type="text" id="ttc" autocomplete="off" spellcheck="false"></label>` : ""}
      <div class="actions">
        <button class="btn ghost" data-r="0" type="button">Cancel</button>
        <button class="btn ${danger ? "danger solid" : "primary"}" data-r="1" type="button" ${typeToConfirm ? "disabled" : ""}>${esc(confirmLabel)}</button>
      </div>`;
    showLayer(wrap); originFrom(lastFocus, m);
    const ok = $('[data-r="1"]', m), input = $("#ttc", m);
    if (input) { input.oninput = () => { ok.disabled = input.value.trim() !== typeToConfirm; }; input.focus(); }
    else ok.focus();
    const done = (v) => { hideLayer(wrap); wrap.onclick = null; document.removeEventListener("keydown", key, true); lastFocus?.focus?.(); resolve(v); };
    const key = (e) => { if (e.key === "Escape") { e.stopPropagation(); done(false); }
      if (e.key === "Enter" && !ok.disabled && document.activeElement !== $('[data-r="0"]', m)) { e.preventDefault(); done(true); } };
    document.addEventListener("keydown", key, true);
    m.onclick = (e) => { const r = e.target.closest("[data-r]"); if (r) done(r.dataset.r === "1"); };
    wrap.onclick = (e) => { if (e.target === wrap) done(false); };
  });
}
function chooseDialog(title, body, options) {
  return new Promise((resolve) => {
    const wrap = $("#modal"), m = $(".modal", wrap);
    m.innerHTML = `<h2 id="modal-title">${esc(title)}</h2><p class="small muted">${esc(body)}</p>
      <div class="grid" style="gap:8px">${options.map((o, i) =>
        `<button class="btn" data-i="${i}" type="button" style="justify-content:space-between">${esc(o.label)}<small class="muted">${esc(o.hint)}</small></button>`).join("")}</div>
      <div class="actions"><button class="btn ghost" data-i="-1" type="button">Skip</button></div>`;
    showLayer(wrap); originFrom(document.activeElement, m);
    $("button", m).focus();
    const done = (v) => { hideLayer(wrap); resolve(v); };
    m.onclick = (e) => { const b = e.target.closest("[data-i]"); if (b) done(+b.dataset.i < 0 ? null : options[+b.dataset.i]); };
  });
}

function openDrawer(title, html) {
  lastFocus = document.activeElement;
  $("#drawer-title").textContent = title;
  $("#drawer-body").innerHTML = html;
  showLayer($("#drawer")); showLayer($("#scrim"));
  $("#drawer [data-close]").focus();
}
function closeDrawer() {
  if (!$("#drawer").classList.contains("open")) return false;
  hideLayer($("#drawer")); hideLayer($("#scrim")); lastFocus?.focus?.();
  return true;
}
$("#drawer").addEventListener("click", (e) => { if (e.target.closest("[data-close]")) closeDrawer(); });
$("#scrim").addEventListener("click", () => { closeDrawer(); closeMenu(); });
(function drawerDrag() {
  const d = $("#drawer"), SIZE = 60;
  let x0 = null, dx = 0;
  const band = (v) => (1 - 1 / (v * 0.55 / SIZE + 1)) * SIZE;     // resistance past the edge
  d.addEventListener("pointerdown", (e) => {
    if (e.pointerType === "mouse" || e.target.closest("button, a, input, select, textarea")) return;
    x0 = e.clientX; dx = 0; d.classList.add("dragging");
  });
  d.addEventListener("pointermove", (e) => {
    if (x0 == null) return;
    dx = e.clientX - x0;
    d.style.transform = `translateX(${dx >= 0 ? dx : -band(-dx)}px)`;
  });
  const end = () => {
    if (x0 == null) return;
    x0 = null; d.classList.remove("dragging"); d.style.transform = "";
    if (dx > 110) closeDrawer();                                      // flung far enough
  };
  d.addEventListener("pointerup", end); d.addEventListener("pointercancel", end);
})();

const NUM_RE = /(?:Rs\.?\s?|₹\s?)?\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|(?:Rs\.?\s?|₹\s?)\d+(?:\.\d+)?(?:\s?(?:lakh|crore))?|\b\d+(?:\.\d+)?\s?(?:lakh|crore|years?)\b/gi;
const hlNums = (text) => esc(text).replace(NUM_RE, (m) => `<span class="num-hl">${m}</span>`);

// ------------------------------------------------------------------ reusable table
/* columns: [{key, label, render?(row), sort?(row) -> value, num?, cls?}]
   opts: {selectable, rowId, onRow, empty, rowClass} */
function Table(el, columns, rows, opts = {}) {
  let sortKey = opts.sortKey || null, dir = 1;
  const selected = opts.selected || new Set();
  let first = true;
  const draw = () => {
    let data = rows.slice();
    if (sortKey) {
      const c = columns.find((x) => x.key === sortKey);
      const val = c.sort || ((r) => r[c.key]);
      data.sort((a, b) => { const x = val(a), y = val(b); return (x > y ? 1 : x < y ? -1 : 0) * dir; });
    }
    if (!data.length) { el.innerHTML = opts.empty || `<div class="empty"><h2 class="sub">Nothing here</h2></div>`; return; }
    const allOn = opts.selectable && data.every((r) => selected.has(opts.rowId(r)));
    el.innerHTML = `<div class="table-wrap"><table class="t"><thead><tr>
      ${opts.selectable ? `<th style="width:34px"><input type="checkbox" aria-label="Select all" data-all ${allOn ? "checked" : ""}></th>` : ""}
      ${columns.map((c) => `<th class="${c.num ? "num " : ""}${c.cls || ""}" ${sortKey === c.key ? `aria-sort="${dir > 0 ? "ascending" : "descending"}"` : ""}>
        ${c.nosort ? esc(c.label) : `<button type="button" data-sort="${c.key}">${esc(c.label)}${sortKey === c.key ? (dir > 0 ? " ↑" : " ↓") : ""}</button>`}</th>`).join("")}
      </tr></thead><tbody class="${first && opts.stagger ? "stagger" : ""}">
      ${data.map((r) => `<tr class="${opts.onRow ? "clickable " : ""}${opts.rowClass ? opts.rowClass(r) : ""}" data-id="${esc(opts.rowId ? opts.rowId(r) : "")}">
        ${opts.selectable ? `<td><input type="checkbox" aria-label="Select ${esc(opts.rowId(r))}" data-sel ${selected.has(opts.rowId(r)) ? "checked" : ""}></td>` : ""}
        ${columns.map((c) => `<td class="${c.num ? "num " : ""}${c.cls || ""}">${c.render ? c.render(r) : esc(r[c.key])}</td>`).join("")}
      </tr>`).join("")}
      </tbody></table></div>`;
    first = false;
  };
  el.onclick = (e) => {
    const s = e.target.closest("[data-sort]");
    if (s) { dir = sortKey === s.dataset.sort ? -dir : 1; sortKey = s.dataset.sort; draw(); return; }
    if (e.target.matches("[data-all]")) {
      rows.forEach((r) => e.target.checked ? selected.add(opts.rowId(r)) : selected.delete(opts.rowId(r)));
      draw(); opts.onSelect?.(selected); return;
    }
    if (e.target.matches("[data-sel]")) {
      const id = e.target.closest("tr").dataset.id;
      e.target.checked ? selected.add(id) : selected.delete(id);
      opts.onSelect?.(selected); draw(); return;
    }
    if (e.target.closest("button, a, input")) return;
    const tr = e.target.closest("tbody tr");
    if (tr && opts.onRow) opts.onRow(rows.find((r) => opts.rowId(r) === tr.dataset.id));
  };
  draw();
  return { redraw: (newRows) => { if (newRows) { rows = newRows; first = true; } draw(); }, selected };
}

// trail: [["NEET.info", "/ask"], ["Sources"]] -> breadcrumb nav (also emitted as JSON-LD)
function crumbs(trail) {
  const items = [["Home", "/"], ...trail];
  setBreadcrumbLd(items);
  return `<nav class="crumbs" aria-label="Breadcrumb">${items.map(([t, href], i) => i === items.length - 1
    ? `<span aria-current="page">${esc(t)}</span>` : `${href ? `<a href="${href}">${esc(t)}</a>` : `<span>${esc(t)}</span>`}<span aria-hidden="true">/</span>`).join("")}</nav>`;
}
const skeleton = (n = 4) => `<div class="card">${Array.from({ length: n }, (_, i) =>
  `<div class="sk line" style="width:${90 - i * 12}%"></div>`).join("")}</div><div class="card"><div class="sk block"></div></div>`;
const head = (trail, title, lede, right = "") => `<div class="page-head"><div>${crumbs(trail)}<h1>${title}</h1>
  ${lede ? `<p class="lede">${lede}</p>` : ""}</div>${right}</div>`;

// ================================================================== VIEWS
// ------------------------------------------------------------------ Ask
const EXAMPLES = [
  ["hi-Latn", "Haryana private college bond kitna hai?"],
  ["bn-Latn", "SMC-te hostal-er phees koto lagbe?"],
  ["en", "What is the hostel fee at DPIMS Pune for 2026-27?"],
  ["hi-Latn", "Pichhle saal AHMC ki padhai ki fees kitni thi?"],
  ["bn-Latn", "Gato bochor KCMC-r tuition fee koto chhilo?"],
  ["en", "What is the tuition fee at AIIMS Delhi?"],
  ["hi-Latn", "GVIMS mein MBBS ka total kharcha kitna hoga?"],
];
let thread = store.sget("thread", []);

function sentenceHtml(s) {
  const docs = [...new Set(s.cites.map((c) => c.split("#")[0]))];
  return `${hlNums(s.text)} ${docs.map((d) => `<button class="cite" type="button" data-chunk="${esc(s.cites.find((c) => c.startsWith(d)))}" data-doc="${esc(d)}">${esc(d)}</button>`).join(" ")}`;
}

function answerCard(a, i) {
  if (a.pending) return `<div class="a-card" aria-busy="true"><div class="sk line" style="width:40%"></div><div class="sk line" style="width:92%"></div><div class="sk line" style="width:70%"></div></div>`;
  if (a.error) return `<div class="a-card refused"><p>${esc(a.error)}</p><button class="btn small" data-retry="${i}" type="button">Try again</button></div>`;
  const nums = a.sentences.reduce((n, s) => n + (s.text.match(NUM_RE) || []).length, 0);
  const guard = a.refused
    ? `<span class="badge warn">Refused · ${esc(a.reason)}</span>`
    : `<span class="badge ok" title="Every figure appears in the chunk its sentence cites"><svg class="check" viewBox="0 0 12 12" aria-hidden="true"><path d="M2 6.5l2.5 2.5L10 3.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>Numeric guard · ${nums} figure${nums === 1 ? "" : "s"} matched to source</span>`;
  const p = a.pilot;
  return `<div class="a-card ${a.refused ? "refused" : ""} ${a._fresh ? "enter" : ""}">
    <div class="a-meta"><span class="badge">${esc(LANG[a.language] || a.language)}</span>
      <span class="badge navy" title="How the session year was decided">Session ${esc(a.session)} · ${esc(a.session_source)}</span>
      <span class="badge">${esc(a.intent)}</span>${a.college ? `<span class="badge">${esc(a.college)}</span>` : ""}</div>
    <div class="a-text">${a.refused ? esc(a.answer) : a.sentences.map(sentenceHtml).join(" ")}</div>
    <div class="a-foot">${guard}</div>
    <details class="more"><summary>What the October pilot would have said</summary>
      <div class="pilot"><strong class="${p.guard_passed ? "" : "muted"}">Pilot pipeline</strong>
        <p style="margin:.3em 0">${hlNums(p.answer)}</p>
        ${p.guard_passed ? `<span class="badge">guard: no unsupported figure</span>` :
          `<span class="badge bad">Blocked by guard</span> <span class="small">${p.violations.map((v) =>
            `“${esc(v.number)}” is not in ${esc(v.cited[0].split("#")[0])}`).join("; ")}</span>`}</div></details>
    <details class="more"><summary>Retrieved chunks (${a.retrieved.length}) · hybrid BM25 + dense, RRF, metadata re-rank</summary>
      <div class="table-wrap" style="margin-top:8px"><table class="t"><thead><tr><th>Chunk</th><th class="num">Score</th><th class="hide-sm">BM25 / dense rank</th><th>Why</th></tr></thead><tbody>
      ${a.retrieved.map((h) => `<tr><td class="mono">${esc(h.chunk)}</td><td class="num">${h.score.toFixed(2)}</td>
        <td class="hide-sm">${h.bm25_rank ?? "–"} / ${h.dense_rank ?? "–"}</td><td class="small">${esc(h.why.join(", ") || "–")}</td></tr>`).join("")}
      </tbody></table></div></details>
  </div>`;
}

function viewAsk(main) {
  main.innerHTML = head([["NEET.info"], ["Counsellor Assist"]], "Ask about fees, bonds and seats",
    "Answers come only from official notices for the session you ask about. Every figure is copied from a cited row and checked by the numeric guard; if it can't be, the assistant says so.") +
  `<div class="ask-layout">
    <section aria-label="Conversation"><div class="thread" id="thread"></div>
      <div class="composer"><form id="ask-form" novalidate>
        <label for="q" class="visually-hidden">Your question</label>
        <textarea id="q" rows="1" maxlength="300" placeholder="Ask in English, Hinglish or Banglish…" aria-describedby="q-meta"></textarea>
        <button class="btn primary" type="submit" id="send">Ask</button>
      </form>
      <div class="composer-meta" id="q-meta"><span id="q-msg">Enter to send · Shift+Enter for a new line · draft is saved</span><span id="q-count">0/300</span></div></div>
    </section>
    <aside class="side-panel">
      <div class="card"><h2 class="sub">Try these</h2><p class="small muted">Includes the Incident 1 replay and two that must be refused.</p>
        <div class="examples">${EXAMPLES.map(([l, q]) => `<button class="chip" type="button" data-q="${esc(q)}"><span class="lang">${l}</span>${esc(q)}</button>`).join("")}</div></div>
      <div class="card small"><h2 class="sub">How an answer is made</h2><ol style="padding-left:18px;margin:8px 0 0">
        <li>Detect language, college, state, session (“pichhle saal” → 2025-26).</li>
        <li>Hard filters: session, official source, not superseded.</li>
        <li>BM25 + dense, fused with RRF, re-ranked on metadata.</li>
        <li>Copy the figure from the matching table row.</li>
        <li>Guard: drop any sentence whose number isn't in the chunk it cites.</li></ol></div>
      ${thread.length ? `<button class="btn ghost small" id="clear-thread" type="button">Clear conversation</button>` : ""}
    </aside></div>`;

  const q = $("#q"), form = $("#ask-form");
  q.value = store.get("draft", "");
  // Grow with the text, never with the placeholder; measure only when there is text.
  const autosize = () => {
    q.style.height = "";
    if (q.value) q.style.height = Math.min(160, Math.max(44, q.scrollHeight)) + "px";
  };
  window.addEventListener("resize", throttle(autosize, 150));
  const saveDraft = debounce((v) => store.set("draft", v), 300);
  const validate = () => {
    const n = q.value.trim().length;
    $("#q-count").textContent = `${q.value.length}/300`;
    const bad = n > 0 && n < 3;
    q.setAttribute("aria-invalid", bad);
    $("#q-msg").textContent = bad ? "A little more, please — at least 3 characters." : "Enter to send · Shift+Enter for a new line · draft is saved";
    $("#q-msg").className = bad ? "field-error" : "";
    return n >= 3;
  };
  q.addEventListener("input", () => { autosize(); validate(); saveDraft(q.value); });
  q.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } });
  autosize(); validate();

  const drawThread = () => {
    const t = $("#thread");
    if (!t) return;
    t.innerHTML = thread.length ? thread.map((m, i) => `<div class="q-bubble">${esc(m.q)}</div>${answerCard(m.a, i)}`).join("")
      : `<div class="empty card"><h2 class="sub">No questions yet</h2><p>Pick an example on the right, or type a question the way a parent would.<br>Press <kbd>/</kbd> to jump to the box.</p></div>`;
  };
  const ask = async (text, idx = null) => {
    const i = idx ?? thread.push({ q: text, a: { pending: true } }) - 1;
    thread[i].a = { pending: true };
    drawThread(); window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
    try { thread[i].a = await api("/api/ask", { method: "POST", body: { q: text } }); thread[i].a._fresh = true; }
    catch (e) { thread[i].a = { error: e.detail || "The server didn't answer. Your question is kept — try again." }; }
    store.sset("thread", thread.filter((m) => !m.a.pending).map((m) => ({ q: m.q, a: { ...m.a, _fresh: false } }))); drawThread();
    thread[i].a._fresh = false;
  };
  form.onsubmit = (e) => {
    e.preventDefault();
    if (!validate() || !q.value.trim()) {
      const box = form; box.classList.remove("shake"); void box.offsetWidth; box.classList.add("shake");
      if (!q.value.trim()) { $("#q-msg").textContent = "Type a question first, or pick one of the examples."; $("#q-msg").className = "field-error"; }
      q.focus(); return;
    }
    const text = q.value.trim(); q.value = ""; store.set("draft", ""); autosize(); validate();
    const send = $("#send"); send.classList.remove("windup"); void send.offsetWidth; send.classList.add("windup");
    ask(text);
  };
  main.onclick = (e) => {
    const chip = e.target.closest("[data-q]");
    if (chip) { ask(chip.dataset.q); return; }
    const r = e.target.closest("[data-retry]");
    if (r) { ask(thread[+r.dataset.retry].q, +r.dataset.retry); return; }
    const c = e.target.closest(".cite");
    if (c) {
      const m = thread.find((t) => t.a.chunk_text && t.a.chunk_text[c.dataset.chunk]);
      const text = m ? m.a.chunk_text[c.dataset.chunk] : "";
      openDrawer(c.dataset.doc, `<p class="small muted">Cited chunk <code>${esc(c.dataset.chunk)}</code>. Highlighted figures are what the guard matched against.</p>
        <div class="card">${hlNums(text)}</div>
        <p style="margin-top:14px"><a href="/sources?doc=${encodeURIComponent(c.dataset.doc)}">Open the full document in Sources →</a></p>`);
      return;
    }
    if (e.target.id === "clear-thread") { thread = []; store.sset("thread", []); viewAsk(main); }
  };
  drawThread();
  const pending = store.sget("pendingAsk", null);
  if (pending) { store.sset("pendingAsk", null); ask(pending); }
}

// ------------------------------------------------------------------ Sources
async function viewSources(main) {
  main.innerHTML = head([["NEET.info", "/ask"], ["Sources"]], "Sources",
    "Everything the assistant may cite. Unofficial pages are stored but never retrieved; a superseded notice is retired, not deleted, so an audit can still see what was said and when.",
    `<span class="badge" id="src-count"></span>`) + `<div id="src-tools"></div><div id="bulk"></div><div id="src-table">${skeleton(6)}</div>`;
  bannerRetry = () => viewSources(main);
  let data;
  try { data = await api("/api/docs"); } catch { $("#src-table").innerHTML = `<div class="empty card"><h2 class="sub">Couldn't load the registry</h2><p>Use Retry above.</p></div>`; return; }
  const docs = data.docs;
  const f = Object.fromEntries(["q", "kind", "session", "status", "official"].map((k) => [k, qp.get(k)]));
  const opt = (key, vals, label, names = {}) => `<select data-f="${key}" aria-label="${label}"><option value="">${label}: all</option>
    ${vals.map((v) => `<option ${String(f[key]) === String(v) ? "selected" : ""} value="${esc(v)}">${esc(names[v] || v)}</option>`).join("")}</select>`;
  const uniq = (k) => [...new Set(docs.map((d) => d[k]).filter((v) => v != null))].sort();
  $("#src-tools").innerHTML = `<div class="table-tools">
    <input type="search" placeholder="Filter by id, title, college, state…" value="${esc(f.q)}" data-f="q" aria-label="Filter documents">
    ${opt("kind", uniq("kind"), "Type")}${opt("session", uniq("session"), "Session")}${opt("status", ["active", "superseded"], "Status")}
    ${opt("official", ["true", "false"], "Source", { true: "Official only", false: "Unofficial only" })}
    <button class="btn ghost small" id="clear-f" type="button">Clear filters</button></div>`;
  const selected = new Set();
  const filtered = () => docs.filter((d) => {
    const hay = `${d.id} ${d.title} ${d.college || ""} ${d.state || ""}`.toLowerCase();
    return (!f.q || hay.includes(f.q.toLowerCase())) && (!f.kind || d.kind === f.kind) && (!f.session || d.session === f.session)
      && (!f.status || d.status === f.status) && (!f.official || String(d.official) === f.official);
  });
  const statusBadge = (d) => !d.official ? `<span class="badge bad">not retrievable</span>`
    : d.status === "active" ? `<span class="badge ok">active</span>` : `<span class="badge warn">superseded</span>`;
  const table = Table($("#src-table"), [
    { key: "id", label: "Document", render: (d) => `<div class="mono">${esc(d.id)}</div><div class="small muted">${esc(d.title)}</div>` },
    { key: "kind", label: "Type", cls: "hide-sm" },
    { key: "session", label: "Session", render: (d) => esc(d.session || "–") },
    { key: "state", label: "State", cls: "hide-sm", render: (d) => esc(d.state || "–") },
    { key: "status", label: "Status", render: statusBadge, sort: (d) => (d.official ? "" : "z") + d.status },
    { key: "chunks", label: "Chunks", num: true, cls: "hide-sm" },
  ], filtered(), {
    selectable: true, rowId: (d) => d.id, selected, stagger: true,
    rowClass: (d) => (d.status !== "active" || !d.official ? "dim" : ""),
    onSelect: () => drawBulk(), onRow: (d) => showDoc(d),
    empty: `<div class="empty card"><h2 class="sub">No documents match</h2><p>Try a broader filter.</p><button class="btn small" type="button" id="clear-f2">Clear filters</button></div>`,
  });
  const refresh = () => { table.redraw(filtered()); $("#src-count").textContent = `${filtered().length} of ${docs.length} documents`; qp.set(f); };
  const onFilter = debounce((k, v) => { f[k] = v; refresh(); }, 180);
  $("#src-tools").addEventListener("input", (e) => { const k = e.target.dataset.f; if (k) onFilter(k, e.target.value); });
  const clear = () => { Object.keys(f).forEach((k) => (f[k] = "")); qp.set(f); viewSources(main); };
  main.addEventListener("click", (e) => { if (e.target.id === "clear-f" || e.target.id === "clear-f2") clear(); });

  function drawBulk() {
    const ids = [...selected];
    const b = $("#bulk");
    if (!ids.length) { b.innerHTML = ""; return; }
    b.innerHTML = `<div class="bulkbar"><span>${ids.length} selected</span>
      <button class="btn small" data-bulk="superseded" type="button">Retire</button>
      <button class="btn small" data-bulk="active" type="button">Restore</button>
      <button class="btn small ghost" data-bulk="none" type="button" style="margin-left:auto;border:0">Clear selection</button></div>`;
  }
  $("#bulk").onclick = async (e) => {
    const act = e.target.closest("[data-bulk]")?.dataset.bulk;
    if (!act) return;
    if (act === "none") { selected.clear(); drawBulk(); table.redraw(); return; }
    const ids = [...selected];
    if (act === "superseded") {
      const ok = await confirmDialog({ title: `Retire ${ids.length} document${ids.length > 1 ? "s" : ""}?`, danger: true, confirmLabel: "Retire",
        body: `<p>Retired documents stop being retrieved immediately. They stay in the registry for audit and can be restored.</p><p class="mono">${ids.map(esc).join("<br>")}</p>` });
      if (!ok) return;
    }
    await setStatus(ids, act);
  };
  async function setStatus(ids, status, quiet = false) {
    const before = new Map(docs.filter((d) => ids.includes(d.id)).map((d) => [d.id, d.status]));
    docs.forEach((d) => { if (ids.includes(d.id)) d.status = status; });          // optimistic
    selected.clear(); drawBulk(); refresh();
    try {
      const r = await api("/api/docs/status", { method: "POST", body: { ids, status } });
      if (!quiet) toast(`${r.changed.length} document${r.changed.length === 1 ? "" : "s"} ${status === "active" ? "restored" : "retired"}`,
        { action: "Undo", ms: 7000, onAction: () => setStatus(ids, status === "active" ? "superseded" : "active", true) });
    } catch {
      docs.forEach((d) => { if (before.has(d.id)) d.status = before.get(d.id); });   // roll back
      refresh(); toast("Couldn't save that change — nothing was modified.");
    }
  }
  function showDoc(d) {
    openDrawer(d.id, `<div class="a-meta">${statusBadge(d)}<span class="badge">${esc(d.kind)}</span>
      ${d.session ? `<span class="badge navy">Session ${esc(d.session)}</span>` : ""}${d.issued ? `<span class="badge">Issued ${esc(d.issued)}</span>` : ""}</div>
      <h2 class="sub" style="margin:10px 0">${esc(d.title)}</h2>
      ${d.superseded_by ? `<p class="small">Replaced by <code>${esc(d.superseded_by)}</code>. Kept for audit; never retrieved.</p>` : ""}
      ${d.supersedes ? `<p class="small">Replaces <code>${esc(d.supersedes)}</code>.</p>` : ""}
      ${!d.official ? `<p class="small" style="color:var(--bad)">Not an official source. Stored so we can show families why we ignore it.</p>` : ""}
      <div class="card">${d.lines.map((l) => `<div class="doc-line">${hlNums(l)}</div>`).join("")}</div>
      <p class="small muted" style="margin-top:10px">Tables are chunked one row per chunk, with this header repeated in each, so a figure never loses its college and session.</p>`);
  }
  refresh();
  const want = new URLSearchParams(location.search).get("doc");
  if (want) { const d = docs.find((x) => x.id === want); if (d) showDoc(d); }
}

// ------------------------------------------------------------------ Evaluation
async function viewEval(main) {
  main.innerHTML = head([["NEET.info", "/ask"], ["Evaluation"]], "Evaluation", "Same questions, same index: the consultant's pilot pipeline against this prototype. 17 questions are Hindi or Bengali typed in Roman script; 8 have no answer in the sources.") + `<div id="ev">${skeleton(5)}</div>`;
  bannerRetry = () => viewEval(main);
  let r;
  try { r = await api("/api/eval"); } catch { $("#ev").innerHTML = `<div class="empty card"><h2 class="sub">Evaluation didn't load</h2><p>Use Retry above.</p></div>`; return; }
  const keys = Object.keys(r.prototype);
  const gate = { "recall@5": 0.90, MRR: 0.80, "citation precision": 0.98, "numeric faithfulness": 1.0, "refusal accuracy": 0.95, "answer accuracy": 0.90 };
  const langs = Object.keys(r.recall_by_language.prototype);
  $("#ev").innerHTML = `<div class="grid three">
      <div class="card stat"><span class="v">${pct(r.prototype["answer accuracy"])}</span><span class="k">answer accuracy (pilot ${pct(r.pilot["answer accuracy"])})</span></div>
      <div class="card stat"><span class="v">${pct(r.prototype["numeric faithfulness"])}</span><span class="k">numeric faithfulness (pilot ${pct(r.pilot["numeric faithfulness"])})</span></div>
      <div class="card stat"><span class="v">${pct(r.prototype["citation precision"])}</span><span class="k">citation precision (pilot ${pct(r.pilot["citation precision"])})</span></div></div>
    <div class="card" style="margin-top:16px"><div class="metric-row metric-head"><span>Metric · release gate</span><span>Pilot</span><span>Prototype</span></div>
    ${keys.map((k) => `<div class="metric-row"><span>${esc(k)} <span class="muted small">≥ ${gate[k]}</span></span>
      <span class="pair"><span>${r.pilot[k].toFixed(3)}</span><span class="bar gold" style="flex:1"><i style="width:${r.pilot[k] * 100}%"></i></span></span>
      <span class="pair"><span>${r.prototype[k].toFixed(3)}</span><span class="bar" style="flex:1"><i style="width:${r.prototype[k] * 100}%"></i></span>
      ${r.prototype[k] >= gate[k] ? `<span class="badge ok">pass</span>` : `<span class="badge bad">below gate</span>`}</span></div>`).join("")}
    <p class="small muted" style="margin:10px 0 0">recall@5 by language: ${langs.map((l) => `${esc(LANG[l])} ${r.recall_by_language.pilot[l].toFixed(2)} → <strong>${r.recall_by_language.prototype[l].toFixed(2)}</strong>`).join(" · ")}</p></div>
    ${r.failures.map((fl) => `<div class="card note-card"><h2 class="sub">The failure I didn't fix: ${esc(fl.id)}</h2>
      <p style="margin-top:6px"><em>${esc(fl.q)}</em></p>
      <p class="small">The honest answer needs arithmetic: tuition × 4.5 years + hostel + deposit. No source states that total, so any computed figure fails the numeric guard — by design. I could special-case the guard, but then the one rule that stopped Incident 1 has an exception. The production fix is a calculator tool whose output cites its inputs and shows the working, switched on only after counsellors sign off its wording.</p></div>`).join("")}
    <div class="card"><h2 class="sub">All 40 questions</h2><div class="table-tools" style="margin-top:10px">
      <select id="ev-lang" aria-label="Language"><option value="">Language: all</option>${Object.entries(LANG).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select>
      <select id="ev-out" aria-label="Outcome"><option value="">Outcome: all</option><option value="pass">pass</option><option value="fail">fail</option><option value="refused">refused</option></select></div>
      <div id="ev-table"></div><p class="small muted" style="margin-top:8px">These are my own questions against my own lexicon, so the scores are optimistic. The number that matters is the same table on a counsellor-written golden set.</p></div>`;
  const failIds = new Set(r.failures.map((x) => x.id));
  const rows = r.rows.map((x) => ({ ...x, outcome: failIds.has(x.id) ? "fail" : "pass" }));
  const t = Table($("#ev-table"), [
    { key: "id", label: "#", render: (x) => `<span class="mono">${esc(x.id)}</span>` },
    { key: "lang", label: "Lang", cls: "hide-sm", render: (x) => `<span class="badge">${esc(x.lang)}</span>` },
    { key: "q", label: "Question" },
    { key: "outcome", label: "Result", render: (x) => (x.outcome === "fail" ? `<span class="badge bad">fail</span>` : x.refused ? `<span class="badge warn">refused ✓</span>` : `<span class="badge ok">pass</span>`) },
    { key: "citations", label: "Cites", cls: "hide-sm", render: (x) => x.citations.map((c) => `<span class="mono small">${esc(c)}</span>`).join("<br>") || "–" },
  ], rows, { rowId: (x) => x.id, stagger: true, onRow: (x) => openDrawer(x.id, `<p><em>${esc(x.q)}</em></p>
      <h2 class="sub">Prototype</h2><div class="card">${hlNums(x.answer)}</div>${x.reason ? `<p class="small muted">Refusal reason: ${esc(x.reason)}</p>` : ""}
      <h2 class="sub" style="margin-top:14px">Pilot</h2><div class="card">${hlNums(x.pilot_answer)}</div>
      <p class="small muted">Top-5 documents retrieved: ${x.top5.map((d) => `<code>${esc(d)}</code>`).join(", ")}</p>`) });
  const apply = () => {
    const l = $("#ev-lang").value, o = $("#ev-out").value;
    qp.set({ lang: l, outcome: o });
    t.redraw(rows.filter((x) => (!l || x.lang === l) && (!o || (o === "refused" ? x.refused : x.outcome === o))));
  };
  $("#ev-lang").value = qp.get("lang"); $("#ev-out").value = qp.get("outcome");
  $("#ev-lang").onchange = apply; $("#ev-out").onchange = apply;
  if (qp.get("lang") || qp.get("outcome")) apply();
}

// ------------------------------------------------------------------ Hirrx
async function viewHirrx(main) {
  main.innerHTML = head([["Hirrx"], ["Match and fairness"]], "Rank, explain, audit",
    "Eligibility is a rule check; the score uses experience, skills, text similarity and, for faculty posts, publications. Name, the synthetic group label, college and career breaks are never read.",
    `<button class="btn small" id="reset" type="button">Reset demo data</button>`) +
    `<div class="table-tools" id="jobs" role="tablist" aria-label="Jobs"></div><div id="job-desc" class="small muted" style="margin-bottom:12px"></div>
     <label class="switch" style="margin-bottom:10px"><input type="checkbox" id="show-inel" role="switch"><span class="track"><span class="knob"></span></span>Show ineligible candidates</label>
     <div id="rank">${skeleton(5)}</div><h2 style="margin:28px 0 12px">Fairness and the maternity-gap check</h2><div id="fair">${skeleton(3)}</div>`;
  bannerRetry = () => viewHirrx(main);
  let jobs;
  try { jobs = (await api("/api/jobs")).jobs; } catch { $("#rank").innerHTML = `<div class="empty card"><h2 class="sub">Couldn't load jobs</h2></div>`; return; }
  let current = jobs.some((j) => j.id === qp.get("job")) ? qp.get("job") : "J1", showInel = false, rows = [];
  $("#jobs").innerHTML = jobs.map((j) => `<button class="chip" role="tab" type="button" data-job="${j.id}" aria-selected="${j.id === current}">${esc(j.id)} · ${esc(j.title)}</button>`).join("");
  const markTabs = () => $$("#jobs [data-job]").forEach((b) => { const on = b.dataset.job === current; b.setAttribute("aria-selected", on); b.style.borderColor = on ? "var(--navy)" : ""; b.style.color = on ? "var(--navy)" : ""; });
  const table = Table($("#rank"), [
    { key: "rank", label: "#", num: true },
    { key: "name", label: "Candidate", render: (s) => `<strong>${esc(s.name)}</strong> <span class="mono small muted">${esc(s.resume_id)}</span><div class="small muted">${esc(s.pg)}${s.has_break ? ` · <span title="Shown here for the demo only; the scorer never reads it">has a career break</span>` : ""}</div>` },
    { key: "score", label: "Score", render: (s) => `<div style="display:flex;gap:8px;align-items:center"><span style="width:36px">${s.score.toFixed(2)}</span><span class="bar" style="flex:1"><i style="width:${s.score * 100}%"></i></span></div>` },
    { key: "explanation", label: "Why (two lines, generated from score parts only)", nosort: true, render: (s) => `<div>${esc(s.explanation[0])}</div><div class="small muted">${esc(s.explanation[1])}</div>` },
    { key: "act", label: "", nosort: true, render: (s) => `<button class="btn small danger" type="button" data-erase="${esc(s.resume_id)}" aria-label="Erase ${esc(s.resume_id)} (simulated DPDP request)" title="Simulate a DPDP erasure request">Erase…</button>` },
  ], [], { rowId: (s) => s.resume_id, stagger: true, rowClass: (s) => (s.eligible ? "" : "dim"),
    empty: `<div class="empty card"><h2 class="sub">No eligible candidates for this post</h2><p>Tick “Show ineligible” to see why each was filtered out.</p></div>` });
  const load = async () => {
    markTabs(); qp.set({ job: current === "J1" ? "" : current });
    const j = jobs.find((x) => x.id === current);
    $("#job-desc").innerHTML = `${esc(j.employer)} — ${esc(j.text)} <br>Needs PG in ${esc(j.pg_required.join(" / "))}; target ${j.min_years}+ yrs in ${esc(j.domains.join("/"))}.`;
    $("#rank").innerHTML = skeleton(5);
    try { rows = (await api(`/api/match?job=${current}`)).rows; } catch { $("#rank").innerHTML = `<div class="empty card"><h2 class="sub">Ranking failed to load</h2></div>`; return; }
    table.redraw(rows.filter((s) => showInel || s.eligible));
  };
  $("#jobs").onclick = (e) => { const b = e.target.closest("[data-job]"); if (b) { current = b.dataset.job; load(); } };
  $("#show-inel").onchange = (e) => { const k = $(".switch .knob", main); k.classList.remove("squash"); void k.offsetWidth; k.classList.add("squash"); showInel = e.target.checked; table.redraw(rows.filter((s) => showInel || s.eligible)); };
  main.addEventListener("click", async (e) => {
    const er = e.target.closest("[data-erase]");
    if (er) {
      const id = er.dataset.erase;
      const ok = await confirmDialog({ title: `Erase ${id}?`, danger: true, confirmLabel: "Erase permanently", typeToConfirm: id,
        body: `<p>This simulates a DPDP Act erasure request. It removes the resume, its embedding vector, cached scores and cached explanations, and writes a receipt that holds only a salted hash.</p><p>In this demo, <em>Reset demo data</em> brings it back. In production nothing would.</p>` });
      if (!ok) return;
      try {
        const rc = await api("/api/erase", { method: "POST", body: { id, ref: "DPDP-REQ-" + Date.now().toString().slice(-6) } });
        openDrawer("Erasure receipt", `<p><span class="badge ${rc.verified_absent ? "ok" : "bad"}">${rc.verified_absent ? "Verified absent from store, vectors and caches" : "Verification failed"}</span></p>
          <div class="card mono small">${Object.entries(rc).filter(([k]) => k !== "removed" && k !== "pending").map(([k, v]) => `${esc(k)}: ${esc(v)}`).join("<br>")}
          <br>removed: ${Object.entries(rc.removed).map(([k, v]) => `${esc(k)}=${esc(v)}`).join(", ")}</div>
          <h2 class="sub" style="margin-top:14px">Still to do (and why)</h2><ul class="small">${rc.pending.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>`);
        toast(`${id} erased`); load(); loadFair();
      } catch (err) { toast(err.detail || "Erasure failed — nothing changed."); }
    }
    if (e.target.id === "reset") {
      if (!(await confirmDialog({ title: "Reset demo data?", body: "<p>Restores erased candidates and retired documents to the shipped data set.</p>", confirmLabel: "Reset" }))) return;
      await api("/api/reset", { method: "POST" }); toast("Demo data restored"); load(); loadFair();
    }
  });
  const fairCard = (f, title) => `<div class="card"><div style="display:flex;justify-content:space-between;gap:8px;align-items:center"><h2 class="sub">${title}</h2>
      <span class="badge ${f.verdict === "PASS" ? "ok" : f.verdict === "REVIEW" ? "bad" : "warn"}">${esc(f.verdict)}</span></div>
      <div class="table-wrap" style="margin:10px 0"><table class="t"><thead><tr><th>Value</th><th class="num">Eligible</th><th class="num">Top-10</th><th class="num">Rate</th><th class="num">Exposure</th></tr></thead><tbody>
      ${f.rows.map((r) => `<tr><td>${esc(r.value)}</td><td class="num">${r.eligible}</td><td class="num">${r.shortlisted}</td><td class="num">${r.rate_eligible.toFixed(2)}</td><td class="num">${r.exposure.toFixed(3)}</td></tr>`).join("")}</tbody></table></div>
      <p class="small">Selection-rate ratio <strong>${f.selection_rate_ratio.toFixed(2)}</strong> · exposure ratio <strong>${f.exposure_ratio.toFixed(2)}</strong> · permutation p = <strong>${f.p_value.toFixed(2)}</strong> · threshold ${f.threshold}</p>
      <p class="small muted">${f.verdict === "INSUFFICIENT DATA" ? "Below 0.8, but a gap this size appears by chance in " + Math.round(f.p_value * 100) + "% of random relabellings of 30 people. Keep monitoring; don't ‘fix’ noise." : f.verdict === "REVIEW" ? "Unlikely to be chance — investigate which feature drives it before the next release." : "Within threshold."}</p></div>`;
  const loadFair = async () => {
    let f;
    try { f = await api("/api/fairness"); } catch { $("#fair").innerHTML = `<div class="empty card"><h2 class="sub">Fairness report unavailable</h2></div>`; return; }
    const g = f.gap;
    $("#fair").innerHTML = `<div class="grid two">${fairCard(f.group, "By synthetic group attribute")}${fairCard(f.top_college, "By ‘top-12 college’ flag")}</div>
      <div class="card">${g ? `<h2 class="sub">Incident 2 check: ${esc(g.resume)}, ${esc(g.breaks[0].reason)} ${esc(g.breaks[0].start)} → ${esc(g.breaks[0].end)}</h2>
        <div class="table-wrap" style="margin:10px 0"><table class="t"><thead><tr><th>Job</th><th class="num">As filed</th><th class="num">Break removed</th><th class="num">Relabelled “unexplained gap”</th><th></th></tr></thead><tbody>
        ${g.per_job.map((o) => `<tr><td>${esc(o.job)}</td><td class="num">${o.as_filed.toFixed(4)}</td><td class="num">${o.break_removed.toFixed(4)}</td><td class="num">${o.relabelled.toFixed(4)}</td><td>${o.equal ? `<span class="badge ok">equal</span>` : `<span class="badge bad">differs</span>`}</td></tr>`).join("")}</tbody></table></div>
        <p class="small">A “continuous employment” feature would have scored her <strong>${g.naive_tenure_penalty.naive_continuity}</strong> (${g.naive_tenure_penalty.years_worked} years worked over a ${g.naive_tenure_penalty.career_span_years}-year span). The matcher has no such feature, and the explanation is built only from score parts, so it cannot mention the gap.</p>`
        : `<div class="empty"><h2 class="sub">R07 has been erased</h2><p>The maternity-gap check needs her record. Reset demo data to bring it back.</p></div>`}</div>`;
  };
  load(); loadFair();
}

// ------------------------------------------------------------------ Capacity
const CAP_INPUTS = [
  ["vram_gb", "GPU memory (GB)", 24, 192, 8, 48],
  ["chats_result_day", "Result-day chats", 10000, 150000, 5000, 60000],
  ["chats_season", "Season chats / day", 5000, 60000, 1000, 22000],
  ["opt_prompt_tokens", "Prompt tokens (redesigned)", 800, 3200, 100, 1600],
  ["opt_prefix_hit", "Prefix-cache hit share", 0, 0.8, 0.05, 0.40],
  ["deterministic_share", "Turns answered from tables", 0, 0.8, 0.05, 0.40],
  ["p95_output_tokens", "p95 answer length (tokens)", 200, 600, 20, 400],
  ["tariff_inr_kwh", "Tariff (₹/kWh)", 6, 16, 0.2, 9.8],
  ["my_ctc_month_inr", "My cost to company (₹/month)", 50000, 300000, 5000, 100000],
];
async function viewCapacity(main) {
  const saved = store.get("capInputs", {});
  const slider = ([k, l, mn, mx, st, def]) => { const v = saved[k] ?? def; return `<label class="field"><span class="row"><span>${l}</span><output id="o-${k}">${fmt(v, st < 1 ? 2 : 0)}</output></span>
        <input type="range" min="${mn}" max="${mx}" step="${st}" value="${v}" data-k="${k}" aria-label="${l}"></label>`; };
  main.innerHTML = head([["Platform"], ["Capacity and cost"]], "Capacity and cost",
    "The panel will change one number and ask for a new plan. Move a slider: the Python model re-runs (debounced) and every figure below updates.") +
    `<div class="cap-layout"><aside class="cap-inputs card" aria-label="Inputs">
      <span class="tag">The numbers the panel is most likely to change</span>
      ${CAP_INPUTS.slice(0, 3).concat([CAP_INPUTS[7]]).map(slider).join("")}
      <details class="more-inputs" ${store.get("capMore", false) ? "open" : ""}><summary>More assumptions (5)</summary>
        <div style="display:flex;flex-direction:column;gap:14px">${CAP_INPUTS.slice(3, 7).concat([CAP_INPUTS[8]]).map(slider).join("")}</div></details>
      <button class="btn small" id="cap-reset" type="button">Reset to case data</button>
      <p class="small muted" style="margin:0">Your CTC is a placeholder; set it to your real figure. Same model on the CLI: <code>python -m capacity.model --vram 96</code></p>
    </aside><section id="cap-out">${skeleton(6)}</section></div>`;
  bannerRetry = () => viewCapacity(main);
  $("details.more-inputs", main).addEventListener("toggle", (e) => store.set("capMore", e.target.open));
  const values = () => Object.fromEntries($$("[data-k]", main).map((i) => [i.dataset.k, +i.value]));
  let seq = 0;
  const run = async () => {
    const my = ++seq, v = values();
    store.set("capInputs", v);
    $("#cap-out").style.opacity = .55;
    try { const r = await api("/api/capacity", { method: "POST", body: { overrides: v } }); if (my === seq) drawCap(r); }
    catch { if (my === seq) $("#cap-out").innerHTML = `<div class="empty card"><h2 class="sub">Model didn't run</h2><p>Use Retry above.</p></div>`; }
    finally { if (my === seq) $("#cap-out").style.opacity = 1; }
  };
  const runSoon = debounce(run, 250);
  main.addEventListener("input", (e) => {
    const k = e.target.dataset.k; if (!k) return;
    const st = +e.target.step; $("#o-" + k).textContent = fmt(+e.target.value, st < 1 ? 2 : 0); runSoon();
  });
  $("#cap-reset").onclick = () => { CAP_INPUTS.forEach(([k, , , , st, d]) => { const i = $(`[data-k="${k}"]`, main); i.value = d; $("#o-" + k).textContent = fmt(d, st < 1 ? 2 : 0); }); run(); };
  run();
}
function drawCap(r) {
  const s = r.B2_serving, m = s.M_opt_with_encoders, c = r.B2_cards_needed_M, f = r.F1;
  const card = (v, k, tone = "") => `<div class="card stat"><span class="v" style="${tone}">${v}</span><span class="k">${k}</span></div>`;
  const trig = r.B4_second_gpu_trigger_gpu_s_per_chat;
  $("#cap-out").innerHTML = `<div class="grid three">
      ${card(`${c.season.expected.toFixed(2)}–${c.season.conservative.toFixed(2)}`, "cards of Model M for the season worst hour (expected – conservative)", c.season.expected > 1 ? "color:var(--bad)" : "color:var(--ok)")}
      ${card(`${c.result_day.expected.toFixed(1)}–${c.result_day.conservative.toFixed(1)}`, "cards for result day — no purchase fixes this; result-day mode does", "color:var(--bad)")}
      ${card(`${trig.toFixed(2)} s`, `GPU-seconds per chat above which I ask for GPU #2 (model: ${m.gpu_s_per_chat_overlap.toFixed(2)}–${m.gpu_s_per_chat.toFixed(2)} s)`)}</div>
    <div class="card" style="margin-top:16px"><h2 class="sub">B1 · KV cache and concurrency (3,500-token chats, 10% of VRAM reserved)</h2>
      <div class="table-wrap" style="margin-top:10px"><table class="t"><thead><tr><th>Model</th><th>KV</th><th class="num">KiB / token</th><th class="num">GB / chat</th><th class="num">Free GB</th><th class="num">Concurrent chats</th></tr></thead><tbody>
      ${r.B1.map((x) => `<tr><td>${esc(x.model)}</td><td>${x.kv_bits}-bit</td><td class="num">${fmt(x.kv_kib_per_token)}</td><td class="num">${x.kv_gb_per_seq.toFixed(3)}</td><td class="num">${x.free_gb.toFixed(1)}</td><td class="num"><strong>${x.sequences}</strong></td></tr>`).join("")}</tbody></table></div>
      <p class="small muted" style="margin-top:8px">KV bytes/token = 2 (K,V) × layers × KV heads × head dim × bytes. Model L: 2×64×8×128×2 = 262,144 B.</p></div>
    <div class="card"><h2 class="sub">B2 · worst hour (70% of the day in 7–11 PM, 6 turns, 3,200 + 280 tokens)</h2>
      <div class="table-wrap" style="margin-top:10px"><table class="t"><thead><tr><th>Day</th><th class="num">Chats / hour</th><th class="num">Requests / s</th><th class="num">Prompt tok / s</th><th class="num">Output tok / s</th></tr></thead><tbody>
      ${Object.entries(r.B2_load).map(([k, x]) => `<tr><td>${esc(k.replace("_", " "))}</td><td class="num">${fmt(x.chats_per_hour)}</td><td class="num">${x.requests_per_s.toFixed(2)}</td><td class="num">${fmt(x.prompt_tok_s)}</td><td class="num">${fmt(x.output_tok_s)}</td></tr>`).join("")}</tbody></table></div>
      <p class="small" style="margin-top:8px">Result-day prefill alone on Model L needs <strong>${fmt(r.B2_prefill_result_day.L.needed_tflops)} TFLOPS</strong> against ~${fmt(r.B2_prefill_result_day.L.available_tflops)} usable: ${r.B2_prefill_result_day.L.ratio.toFixed(1)}× short.</p></div>
    <div class="card"><h2 class="sub">Serving capacity per card under the p95 targets</h2>
      <div class="table-wrap" style="margin-top:10px"><table class="t"><thead><tr><th>Config</th><th class="num">Batch</th><th>p95 SLO</th><th class="num">p95 answer at batch 1</th><th class="num">Chats / hour</th></tr></thead><tbody>
      ${Object.entries(s).map(([k, x]) => `<tr class="${x.meets_latency_slo ? "" : "dim"}"><td class="mono small">${esc(k)}</td><td class="num">${x.batch}</td>
        <td>${x.meets_latency_slo ? `<span class="badge ok">meets</span>` : `<span class="badge bad">fails at any batch</span>`}</td>
        <td class="num">${x.p95_answer_s_at_batch1.toFixed(1)} s</td><td class="num">${x.meets_latency_slo ? `${fmt(x.chats_per_hour_capacity)}–${fmt(x.chats_per_hour_overlap)}` : "0"}</td></tr>`).join("")}</tbody></table></div>
      <p class="small muted" style="margin-top:8px">“spec” = the brief's 3,200-token prompt, FP16 KV; “opt” = my redesign (shorter prompt, prefix cache, FP8 KV, table answers). Range = no overlap vs. chunked prefill.</p></div>
    <div class="card"><h2 class="sub">B3 · Hirrx backlog on the same card</h2><p class="small" style="margin-top:6px">${fmt(r.B3.backlog.total_h, 1)} GPU-hours with Model S as extractor
      (extraction ${fmt(r.B3.backlog.extraction_h, 1)} h, embeddings ${fmt(r.B3.backlog.embedding_h, 2)} h, re-rank ${fmt(r.B3.backlog.rerank_h, 2)} h) → <strong>${r.B3.backlog.nights} nights</strong> inside 11 PM–7 AM. New resumes then need ${fmt(r.B3.nightly.total_h * 60)} GPU-minutes a night.</p></div>
    <div class="card"><h2 class="sub">F1 · three-year cost of ownership</h2>
      <div class="table-wrap" style="margin-top:10px"><table class="t"><thead><tr><th>Plan</th><th class="num">Infra / tokens</th><th class="num">People</th><th class="num">Total, 3 yrs</th><th class="num">₹ / 1,000 chats</th></tr></thead><tbody>
      <tr><td>On-prem, 1 GPU</td><td class="num">${inr(f.onprem_1gpu.infra_only)}</td><td class="num">${inr(f.onprem_1gpu.people)}</td><td class="num"><strong>${inr(f.onprem_1gpu.total)}</strong></td><td class="num">${inr(f.unit_1gpu.inr_per_1000_chats)}</td></tr>
      <tr><td>On-prem, 2 GPUs</td><td class="num">${inr(f.onprem_2gpu.infra_only)}</td><td class="num">${inr(f.onprem_2gpu.people)}</td><td class="num"><strong>${inr(f.onprem_2gpu.total)}</strong></td><td class="num">${inr(f.unit_2gpu.inr_per_1000_chats)}</td></tr>
      <tr><td>Cloud, brief's token budget</td><td class="num">${inr(f.cloud_as_specified.tokens)}</td><td class="num">${inr(f.cloud_as_specified.people)}</td><td class="num"><strong>${inr(f.cloud_as_specified.total)}</strong></td><td class="num">${inr(f.cloud_as_specified.inr_per_1000_chats)}</td></tr>
      <tr><td>Cloud, redesigned prompts</td><td class="num">${inr(f.cloud_optimised.tokens)}</td><td class="num">${inr(f.cloud_optimised.people)}</td><td class="num"><strong>${inr(f.cloud_optimised.total)}</strong></td><td class="num">${inr(f.cloud_optimised.inr_per_1000_chats)}</td></tr>
      </tbody></table></div>
      <p class="small" style="margin-top:8px">Break-even against cloud tokens: <strong>${fmt(f.breakeven_chats_per_day.workstation_sunk)} chats/day</strong> treating the workstation as sunk (${fmt(f.breakeven_chats_per_day.incl_workstation)} if we count it). Forecast average: ${fmt(f.annual_chats / 365)} chats/day. Cost per resume ranked (fully loaded): ₹${f.unit_1gpu.inr_per_resume.toFixed(2)}.</p></div>
    <div class="card"><h2 class="sub">F2 · renting night hours</h2><p class="small" style="margin-top:6px">${fmt(r.F2.spare_hours_year)} spare hours a year at ${fmt(r.F2.price_inr_h)} ₹/h and ${pct(r.inputs.rent_occupancy)} occupancy ≈ <strong>${inr(r.F2.revenue_inr)}</strong> a year. Not worth putting outside code on the box that holds student and doctor data.</p></div>`;
}

// ------------------------------------------------------------------ About / 404
function viewAbout(main) {
  main.innerHTML = head([["Platform"], ["What is real"]], "What is real, what is stubbed",
    "So nobody has to guess what this prototype proves.") + `<div class="grid two">
    <div class="card"><h2 class="sub">Real</h2><ul class="small">
      <li>Hybrid retrieval: own BM25 + a dense character-n-gram embedder, fused with reciprocal rank fusion, then a metadata re-ranker.</li>
      <li>Hard filters for session year, official source and superseded status.</li>
      <li>Row-level table chunking with the header repeated.</li>
      <li>Numeric guard at sentence level, with unit tests.</li>
      <li>Refusals, Roman-script Hindi/Bengali handling, 40-question evaluation.</li>
      <li>Hirrx eligibility rules, scoring, explanations, fairness audit with a permutation test, DPDP erasure across store, vectors and caches.</li>
      <li>The capacity and cost model behind every number in the note.</li></ul></div>
    <div class="card"><h2 class="sub">Stubbed</h2><ul class="small">
      <li>No LLM. Fee, bond and seat answers are template + copied row (the production fast path anyway); open questions are extractive. The guard doesn't care who wrote the sentence.</li>
      <li>Dense side is a hashing embedder, not bge-m3 — chosen so this runs offline in seconds.</li>
      <li>Resumes arrive pre-parsed as JSON; no OCR.</li>
      <li>Eligibility rules are synthetic, shaped like NMC norms but not copied from them.</li>
      <li>All data is synthetic.</li></ul></div></div>
    <div class="card"><h2 class="sub">Keyboard</h2><div class="grid three small" style="margin-top:8px">
      <span><kbd>Ctrl</kbd> <kbd>K</kbd> command palette</span><span><kbd>/</kbd> ask a question</span><span><kbd>?</kbd> all shortcuts</span>
      <span><kbd>g</kbd> <kbd>a</kbd> Ask</span><span><kbd>g</kbd> <kbd>s</kbd> Sources</span><span><kbd>g</kbd> <kbd>e</kbd> Evaluation</span>
      <span><kbd>g</kbd> <kbd>h</kbd> Hirrx</span><span><kbd>g</kbd> <kbd>c</kbd> Capacity</span><span><kbd>Esc</kbd> close panels</span></div></div>`;
}
// ------------------------------------------------------------------ Overview (bento)
async function viewOverview(main) {
  main.innerHTML = head([["Overview"]], "Two products, one GPU, no guessing",
    "NEET.info Counsellor Assist and Hirrx Match on a single RTX 6000 in Rajarhat. The case findings at a glance; every tile opens the working.") +
    `<div class="bento" id="bento">${'<div class="tile"><div class="sk line" style="width:50%"></div><div class="sk block" style="height:60px"></div></div>'.repeat(6)}</div>`;
  bannerRetry = () => viewOverview(main);
  let cap, ev, fair;
  try { [cap, ev, fair] = await Promise.all([api("/api/capacity"), api("/api/eval"), api("/api/fairness")]); }
  catch { $("#bento").innerHTML = `<div class="empty card tile w12"><h2 class="sub">The overview needs the local server</h2><p>Use Retry above.</p></div>`; return; }
  const m = cap.B2_serving.M_opt_with_encoders, L = cap.B2_serving.L_opt, c = cap.B2_cards_needed_M, f1 = cap.F1;
  const gap = fair.gap, g = fair.group;
  const crore = (x) => "₹" + (x / 1e5).toFixed(1) + " L";
  $("#bento").innerHTML = `
    <a class="tile hero w7 tall" href="/capacity" data-tilt>
      <span class="label">Recommendation</span>
      <span class="big">Model M, 4-bit, FP8 KV</span>
      <span class="sub2">Model L can't meet the 9-second p95 answer on this card at any batch size (${L.p95_answer_s_at_batch1.toFixed(1)} s with the card to itself). Model M meets it at batch ${m.batch} and serves ${fmt(m.chats_per_hour_capacity)}–${fmt(m.chats_per_hour_overlap)} chats an hour per card, once fee figures come from tables instead of the model.</span>
      <span class="sub2">Season evening peak: ${c.season.expected.toFixed(1)}–${c.season.conservative.toFixed(1)} cards. Measure in April; buy GPU #2 only if a chat costs more than ${cap.B4_second_gpu_trigger_gpu_s_per_chat.toFixed(2)} GPU-seconds.</span>
      <span class="go">Re-plan with your own numbers →</span></a>
    <a class="tile w5" href="/ask" data-tilt data-replay>
      <span class="label">Incident 1, replayed</span>
      <div class="compare"><div><span class="lbl" style="color:var(--bad)">Pilot</span>“Rs 5 lakh”, citing the Haryana notice. <strong>Blocked</strong> by the numeric guard.</div>
        <div><span class="lbl" style="color:var(--ok)">Prototype</span>₹10,00,000 from <span class="mono">BOND-HR-2026-27</span>, row 2.</div></div>
      <span class="go">Ask it yourself →</span></a>
    <a class="tile w5" href="/eval" data-tilt>
      <span class="label">Answer accuracy, 40 questions</span>
      <span class="big">${pct(ev.prototype["answer accuracy"])}</span>
      <span class="sub2">Pilot pipeline: ${pct(ev.pilot["answer accuracy"])}. Numeric faithfulness ${pct(ev.prototype["numeric faithfulness"])}, citation precision ${pct(ev.prototype["citation precision"])}.</span>
      <span class="go">See all 40 →</span></a>
    <a class="tile w4" href="/capacity" data-tilt>
      <span class="label">Three-year cost, one GPU</span>
      <span class="big">${crore(f1.onprem_1gpu.total)}</span>
      <span class="sub2">${Math.round(f1.onprem_1gpu.people / f1.onprem_1gpu.total * 100)}% of it is people. ${inr(f1.unit_1gpu.inr_per_1000_chats)} per 1,000 chats, fully loaded.</span></a>
    <a class="tile w4" href="/capacity" data-tilt>
      <span class="label">Result day, worst hour</span>
      <span class="big">${fmt(cap.B2_load.result_day.chats_per_hour)}/h</span>
      <span class="sub2">Needs ${c.result_day.expected.toFixed(1)}–${c.result_day.conservative.toFixed(1)} cards. No purchase fixes that; result-day mode does.</span></a>
    <a class="tile w4" href="/capacity" data-tilt>
      <span class="label">Hirrx backlog, 2,40,000 resumes</span>
      <span class="big">${cap.B3.backlog.nights} nights</span>
      <span class="sub2">${cap.B3.backlog.total_h.toFixed(1)} GPU-hours. Then ${Math.round(cap.B3.nightly.total_h * 60)} minutes a night for new resumes.</span></a>
    <a class="tile w6" href="/hirrx" data-tilt>
      <span class="label">Incident 2: maternity leave</span>
      <span class="big">${gap && gap.all_equal ? "Score unchanged" : "Check needed"}</span>
      <span class="sub2">Same doctor, break shown, removed or relabelled: identical score for all 5 jobs. Explanations are built from score parts, so they can't mention a break.</span></a>
    <a class="tile w6" href="/hirrx" data-tilt>
      <span class="label">Fairness, top-10 among eligible</span>
      <span class="big">${g.selection_rate_ratio.toFixed(2)} ratio</span>
      <span class="sub2">Verdict: ${esc(g.verdict.toLowerCase())} (permutation p = ${g.p_value.toFixed(2)}). Below 0.80 on 30 synthetic resumes, but within chance, so we keep watching rather than “fix” noise.</span></a>
    <div class="tile w12"><span class="label">What I'm asking the founder to decide this week</span>
      <ol class="decisions">
        <li><b>The model never states a figure it didn't copy</b> from a cited row.</li>
        <li><b>Hold the second GPU</b> until April–May traffic is measured.</li>
        <li><b>Pick a result-day policy</b>: waiting room, or anonymised cloud overflow.</li>
        <li><b>Two counsellors for three weeks</b> to build the 500-question golden set.</li>
        <li><b>Remove the 2025-26 fee PDFs</b> and answer the DPDP request now.</li></ol></div>`;
  $("[data-replay]", main).addEventListener("click", (e) => { e.preventDefault(); askFromAnywhere("Haryana private college bond kitna hai?"); });
  enableTilt(main);
}

// Solid drawing: tiles lean up to 4 degrees toward the pointer. Mouse only,
// one rAF per frame, and nothing at all under reduced motion.
function enableTilt(root) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches || !matchMedia("(hover: hover) and (pointer: fine)").matches) return;
  $$("[data-tilt]", root).forEach((el) => {
    let raf = 0;
    el.addEventListener("pointermove", (e) => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const r = el.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - 0.5, y = (e.clientY - r.top) / r.height - 0.5;
        el.style.transform = `perspective(1000px) rotateX(${(-y * 4).toFixed(2)}deg) rotateY(${(x * 4).toFixed(2)}deg) translateY(-2px)`;
      });
    });
    el.addEventListener("pointerleave", () => { cancelAnimationFrame(raf); el.style.transform = ""; });
  });
}

// ------------------------------------------------------------------ Refer a family
/* Onboarding data capture done the DPDP way: purpose stated first, the minimum
   fields, consent as an explicit unticked box, and nothing leaves this machine
   in the demo. The draft autosaves locally so a parent can come back to it. */
function viewRefer(main) {
  const d = Object.assign({ name: "", phone: "", state: "", lang: "", note: "", consent: false }, store.get("referDraft", {}));
  main.innerHTML = head([["NEET.info", "/ask"], ["Refer a family"]], "Refer a family",
    "Know a family preparing for NEET counselling? Send them to us. The session is free, we never sell seats, and no college pays us for a referral.") +
  `<div class="grid two"><form class="card" id="refer" novalidate>
      <h2 class="sub">The family's details</h2>
      <p class="small muted">We only ask for what we need to call them back. Fields marked * are required.</p>
      <div class="form-grid">
        <label class="field">Parent or student name *<input type="text" name="name" autocomplete="off" maxlength="60" value="${esc(d.name)}"></label>
        <label class="field">Mobile number *<input type="text" name="phone" inputmode="tel" autocomplete="off" maxlength="14" placeholder="10-digit mobile" value="${esc(d.phone)}"></label>
        <label class="field">Home state *<select name="state">${["", "Bihar", "West Bengal", "Odisha", "Haryana", "Maharashtra", "Madhya Pradesh", "Other"].map((x) =>
          `<option value="${x}" ${d.state === x ? "selected" : ""}>${x || "Choose a state"}</option>`).join("")}</select></label>
        <label class="field">Preferred language<select name="lang">${["", "English", "Hindi", "Bengali", "Odia"].map((x) =>
          `<option value="${x}" ${d.lang === x ? "selected" : ""}>${x || "No preference"}</option>`).join("")}</select></label>
        <label class="field full">Anything we should know? <span class="field-hint">Optional. Please don't include marks, rank or health details.</span>
          <textarea name="note" maxlength="280" rows="3">${esc(d.note)}</textarea></label>
        <label class="consent full"><input type="checkbox" name="consent" ${d.consent ? "checked" : ""}>
          <span>The family has agreed that NEET.info may call them about counselling. We use these details only for that call, keep them on our own servers, and delete them after 90 days unless they become a client. They can ask us to delete them at any time.</span></label>
      </div>
      <div id="refer-errors" class="field-error" role="alert" style="margin-top:12px"></div>
      <div style="display:flex;gap:8px;align-items:center;margin-top:16px">
        <button class="btn primary" type="submit">Send referral</button>
        <span class="small muted" id="refer-saved">Draft saves as you type</span></div>
    </form>
    <div class="card"><h2 class="sub">What happens next</h2>
      <ol class="small" style="padding-left:18px;margin-top:8px">
        <li>A counsellor calls within two working days, in the family's language.</li>
        <li>The first session is free. Paid plans are optional and the price is on the website.</li>
        <li>We never ask a family to pay a broker, and we never take money from a college.</li></ol>
      <p class="small muted" style="margin-top:12px">Demo note: this form is stored only in this browser. In production it would go to the CRM on our own servers after the consent tick, with a deletion date attached. <a href="/affiliates">Read our affiliate policy</a>.</p></div></div>`;
  const form = $("#refer"), errs = $("#refer-errors");
  const read = () => { const fd = new FormData(form); return { name: fd.get("name").trim(), phone: fd.get("phone").replace(/\D/g, ""),
    state: fd.get("state"), lang: fd.get("lang"), note: fd.get("note").trim(), consent: fd.get("consent") === "on" }; };
  const check = (v, touchedOnly) => {
    const e = {};
    if (!v.name || v.name.length < 2) e.name = "Add a name so the counsellor knows who to ask for.";
    if (!/^[6-9]\d{9}$/.test(v.phone.slice(-10)) || v.phone.length < 10) e.phone = "Enter a 10-digit Indian mobile number.";
    if (!v.state) e.state = "Choose the family's home state; fees and quotas depend on it.";
    if (!v.consent) e.consent = "Tick the consent box. We don't call anyone who hasn't agreed.";
    for (const n of ["name", "phone", "state"]) {
      const el = form.elements[n];
      el.setAttribute("aria-invalid", (!touchedOnly || el.dataset.touched) && e[n] ? "true" : "false");
    }
    return e;
  };
  const save = debounce(() => { store.set("referDraft", read()); $("#refer-saved").textContent = "Draft saved"; }, 400);
  form.addEventListener("input", (ev) => { ev.target.dataset.touched = 1; check(read(), true); $("#refer-saved").textContent = "Saving…"; save(); });
  form.addEventListener("focusout", (ev) => { if (ev.target.name) { ev.target.dataset.touched = 1; check(read(), true); } });
  form.onsubmit = (ev) => {
    ev.preventDefault();
    const v = read(), e = check(v, false);
    if (Object.keys(e).length) {
      errs.innerHTML = Object.values(e).map(esc).join("<br>");
      form.classList.remove("shake"); void form.offsetWidth; form.classList.add("shake");
      const firstBad = ["name", "phone", "state", "consent"].find((n) => e[n]);
      form.elements[firstBad]?.focus();
      return;
    }
    store.set("referDraft", {});
    form.outerHTML = `<div class="card"><div class="success"><svg width="36" height="36" viewBox="0 0 28 28" aria-hidden="true">
      <circle cx="14" cy="14" r="12" fill="none" stroke="var(--ok)" stroke-width="2"/><path d="M8.5 14.5l3.5 3.5 7.5-8" fill="none" stroke="var(--ok)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>
      <div><h2 class="sub">Thank you. ${esc(v.name.split(" ")[0])}'s family is on our list.</h2>
      <p class="small muted" style="margin:4px 0 0">A counsellor will call in ${esc(v.lang || "their preferred language")} within two working days. Nothing was sent anywhere in this demo.</p></div></div>
      <p style="margin-top:16px"><a class="btn" href="/refer">Refer another family</a> <a class="btn ghost" href="/ask">Back to Counsellor Assist</a></p></div>`;
  };
}

// ------------------------------------------------------------------ Affiliate policy
function viewAffiliates(main) {
  main.innerHTML = head([["NEET.info", "/ask"], ["Affiliate policy"]], "We don't run a college affiliate programme",
    "Most counselling sites are paid by the colleges they recommend. NEET.info isn't, and this page says what that means in practice.") +
  `<div class="grid two policy">
    <div class="card"><h2 class="sub">What we never do</h2><ul class="small">
      <li>Take money, commission or gifts from any medical college, deemed university or its agents.</li>
      <li>Sell, reserve or "guarantee" a seat. Seats are allotted only through MCC and state counselling.</li>
      <li>Pay or accept referral fees from brokers. If someone asks a family for a "booking amount", they are not us.</li>
      <li>Rank colleges because someone paid for the position.</li></ul></div>
    <div class="card"><h2 class="sub">What partners may do</h2><ul class="small">
      <li>Schools and coaching centres may point families to us. They receive no per-family or per-admission payment.</li>
      <li>Families who refer another family get nothing in return either; the referral form exists only to make the hand-off easy.</li>
      <li>If we ever work with a paid partner (for example, a bank offering education loans), it is named on this page with what they pay and for what.</li></ul></div></div>
  <div class="card"><h2 class="sub">How the assistant stays neutral</h2>
    <p class="small">Counsellor Assist answers only from official notices (fee committees, MCC, state counselling bodies). Advertisements and portal comparison sheets are stored so we can show why we ignore them, and are never retrieved. See the <a href="/sources?official=false">unofficial documents we exclude</a>.</p>
    <p class="small muted">Current paid partners: none. Last reviewed 27 November 2026.</p></div>`;
}

function view404(main) {
  main.innerHTML = `<div class="nf"><div class="code">404</div><h1>No page at <code>${esc(location.pathname)}</code></h1>
    <p class="lede" style="margin-top:10px">Same rule as the assistant: if it isn't in the sources, we say so instead of guessing.</p>
    <p style="margin-top:18px;display:flex;gap:8px;flex-wrap:wrap"><a class="btn primary" href="/ask">Go to Counsellor Assist</a><a class="btn" href="/sources">Browse sources</a>
    <button class="btn ghost" type="button" onclick="openPalette()">Search everything <kbd>Ctrl K</kbd></button></p></div>`;
}

// ================================================================== router
const ROUTES = { "/": viewOverview, "/overview": viewOverview, "/ask": viewAsk, "/sources": viewSources, "/eval": viewEval, "/hirrx": viewHirrx,
  "/capacity": viewCapacity, "/about": viewAbout, "/refer": viewRefer, "/affiliates": viewAffiliates };
const META = {
  "/": ["Overview", "Private LLM on one GPU: the findings at a glance | CGPRR",
    "One RTX 6000, two products: the model choice, capacity, cost in rupees, evaluation and fairness results for NEET.info and Hirrx."],
  "/ask": ["Counsellor Assist", "MBBS fee and bond answers, every figure cited | NEET.info",
    "Ask about MBBS fees, bonds and seats in English, Hinglish or Banglish. Every figure comes from an official notice and is checked before it is shown."],
  "/sources": ["Sources", "Official fee notices and bond rules we cite | NEET.info",
    "The registry of official notices the assistant may cite, by session year, with superseded and unofficial documents kept out of answers."],
  "/eval": ["Evaluation", "Counsellor Assist evaluation: 40 questions, 6 metrics",
    "Recall, MRR, citation precision, numeric faithfulness and refusal accuracy for the prototype against the October pilot."],
  "/hirrx": ["Hirrx Match", "Hirrx Match: doctor ranking with a fairness audit trail",
    "Rule-based eligibility, explainable scores and a fairness report for doctor and faculty hiring. Career breaks never lower a score."],
  "/capacity": ["Capacity & cost", "One-GPU capacity and three-year cost planner, in rupees",
    "KV-cache memory, worst-hour throughput, latency limits and three-year cost of ownership for the private LLM, recalculated live."],
  "/about": ["What is real", "What the prototype really does, and what is stubbed",
    "A plain list of what is implemented, what is simulated, and how to run the private LLM prototype from one command."],
  "/refer": ["Refer a family", "Refer a family to a free NEET.info counselling session",
    "Refer a family for a free counselling session. Consent first, no payment from colleges, and the data stays on our own servers."],
  "/affiliates": ["Affiliate policy", "Why NEET.info runs no college affiliate programme",
    "NEET.info never takes money from colleges or brokers. What partners may and may not do, and how we disclose it."],
};
const TITLES = Object.fromEntries(Object.entries(META).map(([k, v]) => [k, v[0]]));
function setMeta(path, is404) {
  const m = META[path === "/overview" ? "/" : path];
  document.title = is404 ? "Page not found | NEET.info private LLM prototype" : m[1];
  $('meta[name="description"]').setAttribute("content", is404 ? "This page does not exist." : m[2]);
  $('link[rel="canonical"]').setAttribute("href", location.origin + (path === "/overview" ? "/" : path));
}
function setBreadcrumbLd(items) {
  const el = $("#ld-crumbs");
  if (!el) return;
  el.textContent = JSON.stringify({ "@context": "https://schema.org", "@type": "BreadcrumbList",
    itemListElement: items.map(([name, href], i) => ({ "@type": "ListItem", position: i + 1, name,
      ...(href ? { item: location.origin + href } : (i === items.length - 1 ? { item: location.origin + location.pathname } : {})) })) });
}
function render() {
  const path = location.pathname.replace(/\/+$/, "") || "/";
  const main = $("#main");
  main.onclick = null;
  const fresh = main.cloneNode(false); main.replaceWith(fresh);   // drop old listeners
  bannerRetry = null;
  const v = ROUTES[path] || view404;
  setMeta(path, v === view404);
  const here = path === "/overview" ? "/" : path;
  $$("#sidebar nav a").forEach((a) => a.getAttribute("href") === here ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  v(fresh);
  fresh.focus({ preventScroll: true });
}
function go(path) { if (path !== location.pathname + location.search) history.pushState({}, "", path); closeMenu(); closeDrawer(); render(); window.scrollTo(0, 0); }
document.addEventListener("click", (e) => {
  const a = e.target.closest("a[href^='/']");
  if (!a || e.ctrlKey || e.metaKey || e.shiftKey || a.target) return;
  e.preventDefault(); go(a.getAttribute("href"));
});
window.addEventListener("popstate", render);

// ------------------------------------------------------------------ mobile menu
function closeMenu() { $("#sidebar").classList.remove("open"); $("#menu-btn").setAttribute("aria-expanded", "false"); if (!$("#drawer").classList.contains("open")) hideLayer($("#scrim")); }
$("#menu-btn").onclick = () => { const open = !$("#sidebar").classList.contains("open"); $("#sidebar").classList.toggle("open", open); $("#menu-btn").setAttribute("aria-expanded", open); open ? showLayer($("#scrim")) : hideLayer($("#scrim")); };

// ------------------------------------------------------------------ command palette
const COMMANDS = [
  ...["/", "/ask", "/sources", "/eval", "/hirrx", "/capacity", "/about"].map((p) => ({ label: META[p][0], hint: "Go to page", run: () => go(p) })),
  { label: "Refer a family", hint: "Go to page", run: () => go("/refer") },
  { label: "Affiliate policy", hint: "Go to page", run: () => go("/affiliates") },
  { label: "Replay Incident 1 (Haryana bond)", hint: "Ask", run: () => askFromAnywhere("Haryana private college bond kitna hai?") },
  { label: "What if the card had 96 GB?", hint: "Capacity", run: () => { store.set("capInputs", { ...store.get("capInputs", {}), vram_gb: 96 }); go("/capacity"); } },
  { label: "Show keyboard shortcuts", hint: "Help", run: () => showShortcuts() },
  { label: "Change my start page", hint: "Settings", run: () => onboarding(true) },
  { label: "Reset demo data", hint: "Danger", run: async () => { if (await confirmDialog({ title: "Reset demo data?", body: "<p>Restores erased candidates and retired documents.</p>", confirmLabel: "Reset" })) { await api("/api/reset", { method: "POST" }); toast("Demo data restored"); render(); } } },
];
function askFromAnywhere(q) { store.sset("pendingAsk", q); go("/ask"); }
let palIndex = 0, palItems = [];
function openPalette() {
  lastFocus = document.activeElement;
  $("#palette").hidden = false; const i = $("#palette-input"); i.value = ""; drawPalette(""); i.focus();
}
function closePalette() { if ($("#palette").hidden) return false; $("#palette").hidden = true; lastFocus?.focus?.(); return true; }
function drawPalette(q) {
  const s = q.trim().toLowerCase();
  palItems = COMMANDS.filter((c) => !s || c.label.toLowerCase().includes(s) || c.hint.toLowerCase().includes(s));
  if (s.length >= 3) palItems.push({ label: `Ask: “${q.trim()}”`, hint: "Counsellor Assist", run: () => askFromAnywhere(q.trim()) });
  palIndex = 0;
  $("#palette-list").innerHTML = palItems.length ? palItems.map((c, i) => `<li role="option" id="pal-${i}" data-i="${i}" aria-selected="${i === 0}">${esc(c.label)}<small>${esc(c.hint)}</small></li>`).join("")
    : `<li class="muted">No matches</li>`;
}
$("#palette-input").addEventListener("input", (e) => drawPalette(e.target.value));
$("#palette-input").addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault(); palIndex = (palIndex + (e.key === "ArrowDown" ? 1 : -1) + palItems.length) % Math.max(1, palItems.length);
    $$("#palette-list li").forEach((li, i) => li.setAttribute("aria-selected", i === palIndex));
    $(`#pal-${palIndex}`)?.scrollIntoView({ block: "nearest" });
  }
  if (e.key === "Enter" && palItems[palIndex]) { e.preventDefault(); const c = palItems[palIndex]; closePalette(); c.run(); }
});
$("#palette-list").addEventListener("click", (e) => { const li = e.target.closest("[data-i]"); if (li) { const c = palItems[+li.dataset.i]; closePalette(); c.run(); } });
$("#palette").addEventListener("click", (e) => { if (e.target.id === "palette") closePalette(); });
$("#palette-trigger").onclick = openPalette;
window.openPalette = openPalette;

function showShortcuts() {
  confirmDialog({ title: "Keyboard shortcuts", confirmLabel: "Got it", body: `<div class="grid" style="gap:6px">
    <span><kbd>Ctrl</kbd>/<kbd>⌘</kbd> <kbd>K</kbd> — command palette (pages, commands, or type a question)</span>
    <span><kbd>/</kbd> — jump to the question box</span>
    <span><kbd>g</kbd> then <kbd>a</kbd> <kbd>s</kbd> <kbd>e</kbd> <kbd>h</kbd> <kbd>c</kbd> <kbd>w</kbd> — Ask, Sources, Evaluation, Hirrx, Capacity, What is real</span>
    <span><kbd>Enter</kbd> send · <kbd>Shift</kbd> <kbd>Enter</kbd> new line</span><span><kbd>Esc</kbd> — close drawer, dialog or palette</span></div>` });
}

// ------------------------------------------------------------------ keyboard
let gPending = 0;
document.addEventListener("keydown", (e) => {
  const typing = e.target.closest("input, textarea, select, [contenteditable]");
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); $("#palette").hidden ? openPalette() : closePalette(); return; }
  if (e.key === "Escape") { if (closePalette() || closeDrawer()) return; closeMenu(); return; }
  if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "/") { e.preventDefault(); const q = $("#q"); if (q) q.focus(); else go("/ask"); return; }
  if (e.key === "?") { e.preventDefault(); showShortcuts(); return; }
  if (e.key === "g") { gPending = Date.now(); return; }
  if (Date.now() - gPending < 1200) {
    const to = { o: "/", a: "/ask", s: "/sources", e: "/eval", r: "/refer", h: "/hirrx", c: "/capacity", w: "/about" }[e.key];
    gPending = 0; if (to) { e.preventDefault(); go(to); }
  }
});
window.addEventListener("scroll", throttle(() => $("#topbar").classList.toggle("scrolled", window.scrollY > 4), 100), { passive: true });

// ------------------------------------------------------------------ onboarding (stays on this machine)
async function onboarding(force = false) {
  if (!force && store.get("role", null)) return false;
  const pick = await chooseDialog("Where would you like to start?", "Saved in this browser only, so the app opens on the page you use most. Change it any time from the command palette.", [
    { label: "I'm a counsellor", hint: "Ask", path: "/ask" },
    { label: "I hire for a hospital", hint: "Hirrx", path: "/hirrx" },
    { label: "I decide on budget", hint: "Capacity & cost", path: "/capacity" },
    { label: "I'm reviewing the case", hint: "Overview", path: "/" },
  ]);
  store.set("role", pick ? pick.path : "/ask");
  if (pick && (force || location.pathname === "/")) go(pick.path);
  return true;
}

// ------------------------------------------------------------------ boot
(async function boot() {
  const role = store.get("role", null);
  if (location.pathname === "/" && role && role !== "/") history.replaceState({}, "", role);
  render();
  const ping = async () => {
    try {
      const h = await apiRaw("/api/health", { retries: 0, timeout: 4000 });
      setHealth(true, `Live · ${h.docs} docs · ${h.resumes} resumes`);
      $("#health-dot").classList.add("pulse");
    } catch { setHealth(false); }
  };
  await ping();
  setInterval(() => { if (document.visibilityState === "visible") ping(); }, 15000);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") ping(); });
  onboarding();
})();
