/** The left column: people. The secretary, what waits for you, each lab with whoever in it is at work or waiting
 *  (the idle fold away), robots and servers, and at the bottom you: version, settings, feedback, appearance. */
import { memo, useEffect, useMemo, useRef, useState } from "react";
import logo from "../assets/logo.png";
import { api } from "../api";
import { act, moodOf, needCount, SECRETARY, shallow, useStore } from "../store";
import { useSecretaryState } from "../secretary";
import type { Lab, Role, Task } from "../types";
import { isOpen } from "../taskReview";
import type { Theme } from "../theme";
import { PROVIDER_ICON } from "../util";
import { I, SecHead, StateTail, Tile } from "./atoms";
import { feedback } from "./Update";

/** The provider's mark on a white tile, in the sizes the older dialogs use. */
export function ProviderIcon({ provider, size = "md" }: { provider: string; size?: "sm" | "md" | "lg" }) {
  const box = { sm: "h-6 w-6 rounded-md", md: "h-8 w-8 rounded-[10px]", lg: "h-11 w-11 rounded-xl" }[size];
  const img = { sm: "h-3.5 w-3.5", md: "h-[18px] w-[18px]", lg: "h-6 w-6" }[size];
  const src = PROVIDER_ICON[provider];
  return (
    <div className={`${box} grid shrink-0 place-items-center border border-black/5 bg-white shadow-sm`}>
      {src ? <img src={src} className={`${img} object-contain`} alt="" /> : <span className="text-xs font-semibold text-neutral-700">{provider[0]?.toUpperCase()}</span>}
    </div>
  );
}

export const THEMES: { id: Theme; label: string; Icon: (p: { className?: string }) => JSX.Element }[] = [
  { id: "light", label: "浅色", Icon: I.sun },
  { id: "dark", label: "深色", Icon: I.moon },
  { id: "system", label: "跟随系统", Icon: I.auto },
];

const FOLD = "principal.rail";
function loadFold(): Record<string, boolean> {
  try { return JSON.parse(localStorage.getItem(FOLD) || "{}") || {}; } catch { return {}; }
}

/** Mood, activity line and start of one role: each row follows its own, so a busy role re-renders one row. */
function useRole(key: string, state: string | undefined) {
  return useStore((s) => ({
    mood: moodOf(s, key, state ?? s.sessions[key]?.state),
    act: s.turns[key]?.activity ?? null,
    since: s.turns[key]?.started ?? s.sessions[key]?.turn_started ?? null,
    on: s.pane === "chat" && s.target === key,
  }), shallow);
}

const Member = memo(function Member({ role }: { role: Role }) {
  const r = useRole(role.key, role.state);
  // at rest, the model it runs on: several roles of a lab are often all called 复核, and differ in that alone
  const model = useStore((s) => s.catalog[role.provider]?.models.find((m) => m.id === role.model)?.name ?? role.model);
  return (
    <div className={`mem ${r.mood} ${r.on ? "on" : ""}`} onClick={() => act.pick(role.key)}>
      <Tile provider={role.provider} />
      <span className="nm">{role.title}</span>
      <span className="act">{r.mood === "work" ? r.act ?? (role.state === "external" ? "终端里在用" : "") : r.mood === "idle" ? role.suspended ? "已停用" : model : ""}</span>
      <StateTail mood={r.mood} since={r.since} />
    </div>
  );
});

const Group = memo(function Group({ lab, closed, onFold }: { lab: Lab; closed: boolean; onFold: () => void }) {
  const [showIdle, setShowIdle] = useState(false);
  const cur = useStore((s) => s.pane === "page" && s.view === lab.id);  // its page is what the window shows
  const moods = useStore((s) => lab.roles.map((r) => (s.pane === "chat" && s.target === r.key ? "on" : moodOf(s, r.key, r.state))), shallow);
  const shown = lab.roles.filter((_r, i) => moods[i] !== "idle" || showIdle);
  const hidden = lab.roles.length - shown.length;
  const idle = moods.filter((m) => m === "idle").length;
  const quiet = !shown.length;  // nobody to show: the lab is one line, with how many are in it
  return (
    <div className={`grp ${closed ? "closed" : ""} ${cur ? "cur" : ""}`}>
      <div className="grp-h" onClick={() => act.openLab(lab.id)} data-tip={`打开${lab.name}`}>
        <span className="tw" onClick={(e) => { e.stopPropagation(); onFold(); }}><I.chev /></span>
        <span className="lname">{lab.name}</span>
        {closed && moods.includes("wait") && <i className="dot wait" />}
        {(quiet || closed) && (
          <button className="n-idle num" data-tip={quiet ? `${lab.roles.length} 位都空闲 · 点开看` : `${lab.roles.length} 位成员 · 点开看`}
                  onClick={(e) => { e.stopPropagation(); if (closed) onFold(); setShowIdle(true); }}>{lab.roles.length}</button>
        )}
      </div>
      <div className="members">
        {shown.map((r) => <Member key={r.key} role={r} />)}
        {hidden > 0 && !quiet ? <button className="more-idle" onClick={() => setShowIdle(true)}>+{hidden} 位空闲</button>
          : showIdle && idle > 0 ? <button className="more-idle" onClick={() => setShowIdle(false)}>收起空闲的</button> : null}
      </div>
    </div>
  );
});

function SecretaryRow() {
  const r = useRole(SECRETARY, undefined);
  const sec = useStore((s) => s.sessions[SECRETARY]);
  const phase = useStore((s) => s.turns[SECRETARY]?.phase ?? null);
  const approvals = useStore((s) => s.approvals);
  const end = useStore((s) => s.turnEnd[SECRETARY]);
  const look = useSecretaryState(sec, phase, approvals, end);
  return (
    <div className={`row ${r.on ? "on" : ""}`} onClick={() => act.pick(SECRETARY)}>
      <SecHead state={look} />
      <b>秘书</b>
      <span className="act">{r.mood === "work" ? r.act ?? "" : ""}</span>
      <StateTail mood={r.mood} since={r.since} />
    </div>
  );
}

function Robot({ lab }: { lab: Lab }) {
  const pi = lab.roles.find((r) => r.kind === "pi") ?? lab.roles[0];
  const r = useRole(pi?.key ?? "", pi?.state);
  if (!pi) return null;
  return (
    <div className={`dev ${r.on ? "on" : ""}`} onClick={() => act.pick(pi.key)} data-tip={`${lab.name} 的负责人`}>
      <I.robot /><span className="nm">{lab.name}</span><StateTail mood={r.mood} since={r.since} />
    </div>
  );
}

export function Sidebar({ theme, setTheme, onSettings, onUpdate, onNewLab, onHide, onNeed, onFind }: {
  theme: Theme; setTheme: (t: Theme) => void; onSettings: () => void; onUpdate: () => void; onNewLab: () => void;
  onHide: () => void; onNeed: () => void; onFind: () => void;
}) {
  const labs = useStore((s) => s.labs);
  const resources = useStore((s) => s.resources);
  const need = useStore(needCount);
  const update = useStore((s) => s.update);
  const connected = useStore((s) => s.connected);
  const atHome = useStore((s) => s.pane === "page" && s.view === "hq");
  const [fold, setFold] = useState(loadFold);
  const toggle = (id: string) => setFold((f) => {
    const v = { ...f, [id]: !f[id] };
    try { localStorage.setItem(FOLD, JSON.stringify(v)); } catch { /* ignore */ }
    return v;
  });
  const own = labs.filter((l) => l.kind !== "robot"), robots = labs.filter((l) => l.kind === "robot");
  const servers = resources.filter((r) => !r.parent && r.kind !== "robot" && !r.agent);
  return (
    <>
      <div className="rail-head">
        <img src={logo} alt="" /><span className="brand">Principal</span>
        <button className="ib" onClick={onHide} data-tip="收起侧栏"><I.panel /></button>
      </div>
      <button className="search" onClick={onFind} data-tip="Ctrl+K"><I.search /><span>搜索成员、任务</span><kbd>Ctrl K</kbd></button>
      {!connected && <div className="offline"><i className="dot bad" />后台没有连上，正在重连…</div>}
      <div className="rail-scroll">
        <div className={`row ${atHome ? "on" : ""}`} onClick={act.home}><I.home /><span>总部</span></div>
        <SecretaryRow />
        <div className="row" onClick={onNeed}><I.shield /><span>需要你</span>{need > 0 && <span className="badge num">{need}</span>}</div>
        <div className="sect">实验室<button className="ib" onClick={onNewLab} data-tip="新建实验室"><I.plus /></button></div>
        {own.length === 0 && <div className="rail-empty">还没有实验室。点右边的 + 建第一个。</div>}
        {own.map((l) => <Group key={l.id} lab={l} closed={!!fold[l.id]} onFold={() => toggle(l.id)} />)}
        {(robots.length > 0 || servers.length > 0) && <div className="sect">机器人 · 服务器</div>}
        {robots.map((l) => <Robot key={l.id} lab={l} />)}
        {servers.map((r) => {
          const gpu = r.status?.facts?.gpus?.[0];
          const online = r.status?.online;
          return (
            <div key={r.id} className="dev" onClick={() => { act.home(); setTimeout(() => document.getElementById("equipment")?.scrollIntoView({ behavior: "smooth" }), 80); }}
                 data-tip={`${r.name}${gpu ? ` · ${gpu.name}` : ""}${online === false ? " · 离线" : ""}${r.leases.length ? ` · ${r.leases.map((l) => l.who).join("、")} 在用` : ""}${r.queue.length ? ` · 排队 ${r.queue.length}` : ""}`}>
              <I.server /><span className="nm">{gpu?.name?.replace(/^NVIDIA\s+(GeForce\s+)?/i, "") ?? r.name}</span>
              {gpu ? <><span className="bar"><i style={{ width: `${gpu.util}%` }} /></span><span className="r num">{Math.round(gpu.util)}%</span></>
                : online === false ? <span className="r">离线</span> : null}
            </div>
          );
        })}
      </div>
      <div className="rail-foot">
        <div className="me">
          <span className="av">老</span>
          <span>老板
            <span className="ver" onClick={onUpdate} data-tip={update?.newer ? `有新版本 v${update.latest} · 点开看更新内容` : "检查更新"}>
              {update?.current ? `v${update.current}` : "检查更新"} {update?.newer && <i>●</i>}
            </span>
          </span>
        </div>
        <button className="ib" onClick={onSettings} data-tip="设置"><I.gear /></button>
        <button className="ib" onClick={feedback} data-tip="反馈问题或建议（打开 GitHub）"><I.msg /></button>
        <div className="seg" role="radiogroup" aria-label="外观">
          {THEMES.map(({ id, label, Icon }) => (
            <button key={id} className={theme === id ? "on" : ""} onClick={() => setTheme(id)} data-tip={label} aria-label={label}><Icon /></button>
          ))}
        </div>
      </div>
    </>
  );
}

/** Ctrl+K: jump to a person, a lab or a task by typing a few letters of it. */
export function Finder({ onClose }: { onClose: () => void }) {
  const labs = useStore((s) => s.labs);
  const [q, setQ] = useState("");
  const [at, setAt] = useState(0);
  const [tasks, setTasks] = useState<{ lab: Lab; t: Task }[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => { input.current?.focus(); }, []);
  useEffect(() => { // every lab's task board, read once when the finder opens
    let alive = true;
    Promise.all(labs.map((lab) => api.labTasks(lab.id).then((ts) => ts.map((t) => ({ lab, t }))).catch(() => [])))
      .then((all) => alive && setTasks(all.flat()));
    return () => { alive = false; };
  }, [labs]);
  const items = useMemo(() => {
    const has = (text: string) => !q.trim() || text.toLowerCase().includes(q.trim().toLowerCase());
    const people = [
      ...(has("秘书 secretary") ? [{ id: SECRETARY, group: "成员", label: "秘书", hint: "总部", provider: "", go: () => act.pick(SECRETARY) }] : []),
      ...labs.flatMap((l) => l.roles.filter((r) => has(`${l.name} ${r.title} ${r.id} ${r.duty}`))
        .map((r) => ({ id: r.key, group: "成员", label: r.title, hint: l.name, provider: r.provider, go: () => act.pick(r.key) }))),
    ];
    const rooms = labs.filter((l) => has(`${l.name} ${l.path}`))
      .map((l) => ({ id: `lab ${l.id}`, group: l.kind === "robot" ? "机器人" : "实验室", label: l.name, hint: l.path, provider: "", go: () => act.openLab(l.id) }));
    const work = tasks.filter(({ lab, t }) => (q.trim() ? has(`#${t.id} ${t.title} ${lab.name}`) : isOpen(t))).slice(0, 30)
      .map(({ lab, t }) => ({ id: `task ${lab.id} ${t.id}`, group: "任务", label: `#${t.id} ${t.title}`, hint: lab.name, provider: "",
                              go: () => act.openLab(lab.id, { id: t.id }) }));
    return [...people, ...rooms, ...work];
  }, [q, labs, tasks]);
  useEffect(() => {
    list.current?.querySelector(".it.on")?.scrollIntoView({ block: "nearest" });
  }, [at, items.length, q]);
  const run = (i: number) => { const it = items[i]; if (it) { it.go(); onClose(); } };
  return (
    <div className="scrim" style={{ placeItems: "start center" }} onMouseDown={onClose}>
      <div className="finder" onMouseDown={(e) => e.stopPropagation()}>
        <div className="fin">
          <I.search />
          <input ref={input} value={q} placeholder="搜索成员、实验室、任务" onChange={(e) => { setQ(e.target.value); setAt(0); }}
                 onKeyDown={(e) => {
                   if (e.nativeEvent.isComposing) return;
                   if (e.key === "Escape") onClose();
                   else if (e.key === "Enter") run(at);
                   else if (e.key === "ArrowDown") { e.preventDefault(); setAt((n) => Math.max(0, Math.min(n + 1, items.length - 1))); }
                   else if (e.key === "ArrowUp") { e.preventDefault(); setAt((n) => Math.max(n - 1, 0)); }
                 }} />
          <kbd>Esc</kbd>
        </div>
        <div className="list" ref={list}>
          {items.length === 0 && <div className="none">没有找到</div>}
          {items.map((it, i) => (
            <div key={it.id}>
              {(i === 0 || items[i - 1].group !== it.group) && <div className="lbl">{it.group}</div>}
              <button className={`it ${i === at ? "on" : ""}`} onMouseMove={() => setAt(i)} onClick={() => run(i)}>
                {it.id === SECRETARY ? <SecHead /> : it.provider ? <Tile provider={it.provider} /> : it.group === "任务" ? <I.check /> : <I.folder />}
                <span>{it.label}</span><small>{it.hint}</small>
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
