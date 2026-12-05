/* Principal in a browser tab, with nothing behind it.
 *
 * The page is the interface a release ships (app/prebuilt), unchanged. What it would ask core for is answered here:
 * `fetch` to core's address is answered from a recording (demo-data.js), the event socket replays recorded turns,
 * and the desktop shell (`window.principal`) is a stub. Nothing leaves the page and no AI is asked anything.
 *
 * What can be done: look at every page, open any conversation, watch a role work (it starts by itself), say
 * something to anyone (the secretary and the working role have a turn of their own, the others one common turn),
 * stop a turn, approve or refuse the command that waits, answer the question that waits. Everything else that
 * would change something is refused with a line saying so. */
(() => {
  const D = window.__DEMO_DATA__;
  const now = () => Date.now() / 1000;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const clone = (v) => JSON.parse(JSON.stringify(v));
  // ?film: the page as it is filmed for the README's animation: nothing of the demo's own on screen, nothing
  // starts by itself, the background holds still (it would change every frame of the film). &pace=0.6: turns
  // played in that share of the time they took.
  const ASKED = new URLSearchParams(location.search);
  const FILM = ASKED.has("film");
  const paceNow = () => Number(window.__DEMO_PACE) || Number(ASKED.get("pace")) || 1;   // the film sets it scene by scene

  // Every time in the recording moves with the clock, so the lab always looks as it did when it was recorded:
  // "today", "a moment ago", "20 days in the role". (Times are seconds since 1970; nothing else is that large.)
  const isTime = (n) => n > D.recorded - 4e7 && n < D.recorded + 1e5;
  const moved = (v, by) => {
    if (typeof v === "number") return isTime(v) ? v + by : v;
    if (Array.isArray(v)) return v.map((x) => moved(x, by));
    if (v && typeof v === "object") { const o = {}; for (const k in v) o[k] = moved(v[k], by); return o; }
    return v;
  };

  const G = moved(D.get, now() - D.recorded);   // what core answers to a GET, by path
  const state = G["/api/state"];
  const rows = {};                               // each conversation's rows (some lie in the future: a turn being played)
  for (const key in state.sessions) rows[key] = (G[`/api/sessions/${key}/history`] || { rows: [] }).rows.slice();
  const WORK = "lab:grasp-vla:m2", SECRETARY = "secretary";
  const played = new Set();                      // the turns of their own that were shown already
  const playing = {};                            // key -> { timers }

  // ---- the event socket ----
  let seq = state.seq || 0;
  const socks = new Set();
  function emit(e) {
    e = { ...e, seq: ++seq };
    state.seq = seq;
    // what a later GET says follows what was announced
    if (e.type === "session_state" && state.sessions[e.key]) {
      Object.assign(state.sessions[e.key], { state: e.state, busy: e.state !== "idle", turn_started: e.started ?? null });
      for (const lab of G["/api/labs"]) for (const r of lab.roles) if (r.key === e.key) r.state = e.state;
    } else if (e.type === "approval") {
      state.approvals = e.status === "pending" ? [...state.approvals, { id: e.id, info: e.info, ts: e.ts }] : state.approvals.filter((a) => a.id !== e.id);
    } else if (e.type === "attention") state.attention = e.items || [];
    else if (e.type === "lab_event") (G[`/api/labs/${e.lab}/transcript`] ||= []).push(e.row);
    else if (e.type === "lab_tasks") G[`/api/labs/${e.lab}/tasks`] = e.tasks;
    else if (e.type === "lab_runs") G[`/api/labs/${e.lab}/runs`] = e.runs;
    else if (e.type === "session_updated" && state.sessions[e.key]) Object.assign(state.sessions[e.key], e.spec);
    for (const s of socks) s.deliver(JSON.stringify(e));
  }

  const RealSocket = window.WebSocket;
  class Socket {
    constructor(url) {
      if (!/^ws:\/\/127\.0\.0\.1:/.test(url)) return new RealSocket(url);
      this.url = url; this.readyState = 0; this.binaryType = "blob";
      setTimeout(() => {
        this.readyState = 1;
        this.onopen?.({});
        if (/\/ws\?/.test(url)) { socks.add(this); this.deliver(JSON.stringify({ type: "hello", boot: state.boot, seq, resync: false })); }
        else this.deliver(new TextEncoder().encode("\r\n  演示页里没有真的终端：装好 Principal 以后，这里是这个岗位自己的 CLI。\r\n").buffer);
      }, 30);
    }
    deliver(data) { if (this.readyState === 1) this.onmessage?.({ data }); }
    send() {}
    close() { socks.delete(this); this.readyState = 3; this.onclose?.({}); }
    addEventListener(type, f) { this["on" + type] = f; }
    removeEventListener(type) { this["on" + type] = null; }
  }
  Object.assign(Socket, { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 });
  window.WebSocket = Socket;

  // ---- recorded turns ----
  const roleOf = (key) => { for (const lab of G["/api/labs"]) for (const r of lab.roles) if (r.key === key) return { lab, role: r }; return null; };

  /** Play a recorded take now. `key`: the role it is played for (the one it was recorded with by default);
   *  `text`: what was really said, in place of what was said when it was recorded. */
  function play(name, { key, text, pace = 1 } = {}) {
    const take = D.takes[name];
    const from = Object.keys(take.rows)[0], to = key || from;
    const by = now() - take.t0;
    const at = (t) => take.t0 + (t - take.t0) * pace + by;          // a recorded moment, as played
    const fit = (v) => {                                             // times to now and to the pace; the role it is for
      if (typeof v === "number") return v >= take.t0 - 1 && v < take.t0 + 3600 ? at(v) : isTime(v) ? v + by : v;
      if (Array.isArray(v)) return v.map(fit);
      if (v && typeof v === "object") { const o = {}; for (const k in v) o[k] = k === "key" && v[k] === from ? to : fit(v[k]); return o; }
      return v;
    };
    const mine = roleOf(to);
    let said = false;
    const events = take.events.filter(([, e]) => !(e.type === "lab_event" && to !== from)).map(([dt, e]) => {
      e = fit(e);
      if (text != null && e.type === "message" && e.role === "user" && !said) { e.text = text; said = true; e.label = mine ? "用户直接指示 · 最高优先级" : null; }
      if (text != null && e.type === "lab_event" && e.row?.kind === "user") e.row.text = text;
      return [dt * pace, e];
    });
    if (to !== from && mine && text != null) events.splice(1, 0, [0.01, { type: "lab_event", ts: now(), lab: mine.lab.id, row: { ts: now(), kind: "user", to: mine.role.title, text } }]);
    let first = true;
    const mineRows = (take.rows[from] || []).filter((r) => r.role !== "system").map((r) => {
      r = fit(r);
      if (text != null && r.role === "user" && first) { r.text = text; first = false; }
      return r;
    });
    rows[to] = [...(rows[to] || []), ...mineRows];
    const timers = events.map(([dt, e]) => setTimeout(() => emit(e), dt * 1000));
    const last = events.length ? events[events.length - 1][0] : 0;
    timers.push(setTimeout(() => { delete playing[to]; emit({ type: "history_changed", ts: now(), key: to }); }, last * 1000 + 300));
    playing[to] = { timers };
  }

  function stop(key) {
    const p = playing[key];
    if (!p) return;
    p.timers.forEach(clearTimeout);
    delete playing[key];
    const t = now();
    rows[key] = rows[key].filter((r) => r.ts <= t);                  // what it had not done yet never happens
    rows[key].push({ role: "cancelled", text: "你叫停了这一轮。", ts: t });
    emit({ type: "session_state", ts: t, key, state: "idle", started: null, turn_id: "" });
    emit({ type: "message", ts: t, key, role: "cancelled", text: "你叫停了这一轮。" });
  }

  // ---- what core answers ----
  class Refused extends Error {}
  const NOT_HERE = "演示页里做不了这一步：这里没有连着任何 AI，也不会动任何文件。装好 Principal 以后才是真的。";

  function page(key, q) {
    const t = now() + 0.05, all = (rows[key] || []).filter((r) => r.ts <= t);
    if (q.has("after")) return { rows: all.filter((r) => r.ts >= Number(q.get("after"))), more: false };
    if (q.has("before")) return { rows: [], more: false };
    const limit = Number(q.get("limit") || 120);
    return { rows: all.slice(-limit), more: all.length > limit };
  }

  function say(key, text) {
    if (!state.sessions[key]) throw new Refused(NOT_HERE);
    if (playing[key] || state.sessions[key].state !== "idle") throw new Refused("演示页里它一次只接一句：等这一轮做完，或者先叫停。");
    const own = key === WORK ? "work" : key === SECRETARY ? "secretary" : null;
    if (own && !played.has(own)) { played.add(own); play(own, { text, pace: paceNow() }); }
    else play("generic", { key, text, pace: paceNow() });
    return { ok: true };
  }

  function decide(id, ok) {
    const a = state.approvals.find((x) => x.id === id);
    if (!a) throw new Refused("这条已经处理过了。");
    const [, e] = D.takes[ok ? "approve" : "deny"].events[0];
    emit({ ...e, id, info: a.info, ts: now() });
    return { ok: true };
  }

  function attend(id, body) {
    const item = state.attention.find((x) => x.id === id);
    if (!item) throw new Refused("这件事已经处理过了。");
    if (body.action === "answer" && item.kind === "question" && D.takes.answer.rows[item.key]) {
      const text = `（答复你的请示：${item.text}）\n${body.text}`;
      play("answer", { text, pace: paceNow() });
    } else emit({ type: "attention", ts: now(), items: state.attention.filter((x) => x.id !== id) });
    return { ok: true };
  }

  function answer(method, path, q, body) {
    let m;
    if (method === "GET") {
      if (path === "/api/state") return clone(state);
      if ((m = /^\/api\/sessions\/(.+)\/history$/.exec(path))) return page(m[1], q);
      if (/^\/api\/sessions\/.+\/commands$/.test(path)) return G["/api/sessions/*/commands"];
      if (/^\/api\/labs\/[^/]+\/(sessions\/[^/]+|roles\/[^/]+\/candidates)$/.test(path)) return [];
      if (path in G) return clone(G[path]);
      throw new Refused(NOT_HERE);
    }
    if ((m = /^\/api\/sessions\/(.+)\/message$/.exec(path))) return say(m[1], (body?.text || "").trim() || "（附件）");
    if ((m = /^\/api\/sessions\/(.+)\/cancel$/.exec(path))) { stop(m[1]); return { ok: true }; }
    if ((m = /^\/api\/sessions\/(.+)\/command$/.exec(path))) {
      if (/^\/stop\b/.test(body?.text || "")) { stop(m[1]); return { text: "已叫停。" }; }
      return { text: "演示页里没有接上这条命令。在真的 APP 里：`/usage` 看这家账号的额度，`/new` 换一位新人，`/stop` 叫停正在进行的一轮。" };
    }
    if ((m = /^\/api\/approval\/(.+)$/.exec(path))) return decide(m[1], !!body?.ok);
    if ((m = /^\/api\/attention\/(.+)$/.exec(path))) return attend(m[1], body || {});
    if (path === "/api/accounts/refresh") return clone(G["/api/accounts"]);
    if (path === "/api/resources/check") return { resources: clone(G["/api/resources"].resources) };
    if (path === "/api/labs/order") return { ok: true };
    if (method === "PATCH" && (m = /^\/api\/sessions\/([^/]+)$/.exec(path)) && state.sessions[m[1]]) {
      emit({ type: "session_updated", ts: now(), key: m[1], spec: { ...(body?.model ? { model: body.model } : {}), ...(body?.effort ? { effort: body.effort } : {}) } });
      return { ok: true };
    }
    throw new Refused(NOT_HERE);
  }

  const realFetch = window.fetch.bind(window);
  window.fetch = async (input, init = {}) => {
    const url = typeof input === "string" ? input : input.url;
    const m = /^http:\/\/127\.0\.0\.1:\d+(\/api\/[^?]*)(\?.*)?$/.exec(url);
    if (!m) return realFetch(input, init);
    const method = (init.method || "GET").toUpperCase();
    let body;
    try { body = typeof init.body === "string" ? JSON.parse(init.body) : undefined; } catch { /* a file being uploaded */ }
    await sleep(30 + Math.random() * 50);
    const reply = (v, status = 200) => new Response(JSON.stringify(v), { status, headers: { "Content-Type": "application/json" } });
    try { return reply(answer(method, decodeURIComponent(m[1]), new URLSearchParams(m[2] || ""), body)); }
    catch (e) {
      if (!(e instanceof Refused)) throw e;
      if (method !== "GET") note(e.message);
      return reply({ detail: e.message }, 503);
    }
  };

  // ---- the desktop shell ----
  window.principal = {
    coreInfo: async () => ({ port: 1, token: "demo", attached: true }),
    onCoreExit() {}, pickFolder: async () => { note(NOT_HERE); return null; }, relaunch: async () => location.reload(),
    attention() {}, onShow: () => () => {},
  };

  // ---- what tells the visitor this is a demo ----
  const css = `
    #demo-pill { position: fixed; top: 9px; left: 50%; transform: translateX(-50%); z-index: 60; height: 26px; padding: 0 5px 0 12px; display: flex; align-items: center; gap: 8px;
      border-radius: 13px; font: 500 12px/1 var(--sans, system-ui); color: var(--t2, #bbb); background: var(--glass, rgba(128,128,128,.16)); box-shadow: inset 0 0 0 1px var(--ln, rgba(128,128,128,.25)); white-space: nowrap; }
    #demo-pill i { width: 6px; height: 6px; border-radius: 50%; background: rgb(var(--acc, 150 130 255)); }
    #demo-pill button { height: 20px; padding: 0 9px; border-radius: 10px; font: inherit; color: var(--t1, #fff); background: var(--hover, rgba(128,128,128,.2)); cursor: pointer; }
    #demo-pill button:hover { background: var(--sel, rgba(128,128,128,.3)); }
    #demo-card { position: fixed; top: 42px; left: 50%; transform: translateX(-50%); z-index: 60; width: min(400px, 92vw); padding: 16px 18px 14px; border-radius: 16px;
      font: 13px/1.7 var(--sans, system-ui); color: var(--t2, #bbb); background: var(--pop, #1c1b22); box-shadow: 0 0 0 1px var(--ln, rgba(128,128,128,.25)), var(--shadow, 0 18px 50px rgba(0,0,0,.35)); animation: demo-in .25s ease both; }
    #demo-card b { color: var(--t1, #fff); font-weight: 600; }
    #demo-card ol { margin: 8px 0 10px; padding-left: 20px; list-style: decimal; }
    #demo-card li { margin: 2px 0; }
    #demo-card small { display: block; font-size: 12px; color: var(--t3, #888); }
    #demo-card .row2 { display: flex; gap: 8px; margin-top: 12px; }
    #demo-card button { height: 30px; padding: 0 14px; border-radius: 15px; font: 500 12.5px/1 var(--sans, system-ui); color: var(--t1, #fff); background: var(--hover, rgba(128,128,128,.2)); cursor: pointer; }
    #demo-card button.go { background: rgb(var(--acc, 150 130 255)); color: #fff; }
    #demo-note { position: fixed; bottom: 26px; left: 50%; transform: translateX(-50%); z-index: 70; max-width: min(560px, 90vw); padding: 10px 16px; border-radius: 14px;
      font: 13px/1.6 var(--sans, system-ui); color: var(--t1, #fff); background: var(--pop, #1c1b22); box-shadow: 0 0 0 1px var(--ln, rgba(128,128,128,.25)), var(--shadow, 0 18px 50px rgba(0,0,0,.35)); animation: demo-in .2s ease both; }
    @keyframes demo-in { from { opacity: 0; margin-top: -6px; } }
    @media (max-width: 860px) { #demo-pill span { display: none; } }`;
  let noteTimer;
  function note(text) {
    document.getElementById("demo-note")?.remove();
    const n = Object.assign(document.createElement("div"), { id: "demo-note", textContent: text });
    document.body.appendChild(n);
    clearTimeout(noteTimer);
    noteTimer = setTimeout(() => n.remove(), 4200);
  }
  function card(show) {
    document.getElementById("demo-card")?.remove();
    if (!show) return;
    const c = document.createElement("div");
    c.id = "demo-card";
    c.innerHTML = `<b>这是 Principal 的演示页。</b>界面是真的，后面没有连任何 AI：数据是虚构的，回答是预先录好的。随便点，试试这几件事：
      <ol><li>左边的<b>数据与训练</b>正在干活，点它看它一步步做</li>
          <li>在总部的输入框里跟<b>秘书</b>说句话</li>
          <li><b>需要你</b>里有两件事等着：一条删除命令，一个请示</li></ol>
      <small>终端、换模型、建实验室这些，要装好以后才有。</small>
      <div class="row2"><button class="go" data-do="close">知道了</button><button data-do="again">从头再来</button></div>`;
    c.addEventListener("click", (e) => {
      const what = e.target.dataset?.do;
      if (what === "close") card(false);
      if (what === "again") location.reload();
    });
    document.body.appendChild(c);
  }
  addEventListener("DOMContentLoaded", () => {
    document.title = "Principal · 演示";
    document.head.appendChild(Object.assign(document.createElement("style"), { textContent: FILM ? ".aurora i { animation-play-state: paused !important; }" : css }));
    if (FILM) return;
    const pill = document.createElement("div");
    pill.id = "demo-pill";
    pill.innerHTML = `<i></i><span>演示 · 数据是虚构的，回答是预先录好的</span><button>怎么玩</button>`;
    pill.querySelector("button").addEventListener("click", () => card(!document.getElementById("demo-card")));
    document.body.appendChild(pill);
    setTimeout(() => card(true), 2600);      // after the opening animation
  });

  // someone is at work when the visitor arrives: the long turn starts by itself, a little slower than it was recorded
  if (!FILM) setTimeout(() => { if (!played.has("work") && !playing[WORK]) { played.add("work"); play("work", { pace: 1.5 }); } }, 4200);
})();
