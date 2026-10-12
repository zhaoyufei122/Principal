import { useEffect, useState } from "react";
import { api, errorText } from "../api";
import type { Catalog, Lab, LabRow, Role, Task } from "../types";
import { clock, VENDOR_ICON } from "../util";
import { PlusIcon, RefreshIcon, XIcon } from "./icons";
import { ProviderIcon } from "./Sidebar";
import { BrainPicker, Button, Field, inputCls, Modal, type Brain } from "./ui";

const KIND: Record<string, string> = { pi: "PI", worker: "执行", reviewer: "复核" };

function modelLabel(catalog: Catalog, r: { provider: string; model: string }) {
  return catalog[r.provider]?.models.find((m) => m.id === r.model)?.name ?? r.model;
}

const short = (p: string) => p.replace(/^\/home\/[^/]+/, "~");

// ------------------------------------------------------------------ HQ grid

export function LabCard({ lab, catalog, onOpen }: { lab: Lab; catalog: Catalog; onOpen: () => void }) {
  const pi = lab.roles.find((r) => r.kind === "pi");
  const working = lab.roles.filter((r) => r.state === "working" || r.state === "external").length;
  return (
    <button onClick={onOpen}
            className="flex h-32 w-full min-w-0 flex-col justify-between rounded-2xl border border-line bg-panel p-4 text-left shadow-card transition hover:-translate-y-0.5 hover:border-accent/40">
      <div className="w-full min-w-0">
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-[14.5px] font-semibold">{lab.name}</span>
          {working > 0 && <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-accent" title={`${working} 位在工作`} />}
        </div>
        <div className="mt-0.5 truncate text-[11px] text-muted">{short(lab.path)}</div>
      </div>
      <div className="flex items-end justify-between">
        <div className="flex -space-x-1.5">
          {lab.roles.map((r) => (
            <div key={r.id} title={`${r.title} · ${modelLabel(catalog, r)}`} className="rounded-[10px] ring-2 ring-panel">
              <ProviderIcon provider={VENDOR_ICON[r.provider] ?? r.provider} size="sm" />
            </div>
          ))}
        </div>
        <div className="text-right text-[11px] leading-4 text-muted">
          {pi && <div>PI · {modelLabel(catalog, pi)}</div>}
          <div>{lab.open_tasks > 0 ? `${lab.open_tasks} 个任务进行中` : `${lab.roles.length} 个岗位`}</div>
        </div>
      </div>
    </button>
  );
}

const TEMPLATES = [
  { id: "solo", name: "只有 PI", desc: "先让 PI 一个人干，之后随时加人" },
  { id: "lead_review", name: "主导 + 复核", desc: "PI 干活，复核员只读、只给意见（SmolVLA 的做法）" },
  { id: "lead_split", name: "主导 + 分工", desc: "PI 拆任务，两位执行员各做一块（DOA 的做法）" },
];

export function CreateLabModal({ catalog, onClose, onCreated }: { catalog: Catalog; onClose: () => void; onCreated: (l: Lab) => void }) {
  const [mode, setMode] = useState<"new" | "import">("new");
  const [name, setName] = useState("");
  const [path, setPath] = useState("");
  const [template, setTemplate] = useState("lead_review");
  const [pi, setPi] = useState<Brain>({ provider: "claude", model: "claude-opus-5-5", effort: "max" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const pick = async () => {
    const p = await window.principal.pickFolder();
    if (p) {
      setPath(p);
      if (!name) setName(p.split("/").pop() ?? "");
    }
  };
  const submit = async () => {
    setBusy(true);
    setErr("");
    try {
      onCreated(await api.createLab({ name, mode, path: mode === "import" ? path : undefined, template, pi }));
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title="新建实验室" onClose={onClose}
           footer={<><Button onClick={onClose}>取消</Button>
             <Button kind="primary" disabled={busy || !name.trim() || (mode === "import" && !path)} onClick={submit}>
               {busy ? "创建中…" : "创建"}</Button></>}>
      <div className="flex rounded-lg bg-sunken p-0.5 text-[12.5px]">
        {(["new", "import"] as const).map((m) => (
          <button key={m} onClick={() => setMode(m)}
                  className={`flex-1 rounded-md py-1.5 ${mode === m ? "bg-panel font-medium shadow-sm" : "text-muted"}`}>
            {m === "new" ? "新建文件夹" : "导入已有项目"}
          </button>
        ))}
      </div>
      {mode === "import" && (
        <Field label="项目文件夹">
          <div className="flex gap-2">
            <input className={inputCls} value={path} onChange={(e) => setPath(e.target.value)} placeholder="/home/yufei/Desktop/smolvla_realsense" />
            <Button onClick={pick}>选择…</Button>
          </div>
        </Field>
      )}
      <Field label="名字" hint={mode === "new" ? `会在 ~/Desktop/${name || "名字"} 新建文件夹` : undefined}>
        <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="SmolVLA" autoFocus />
      </Field>
      <Field label="一开始的岗位">
        <div className="space-y-1.5">
          {TEMPLATES.map((t) => (
            <button key={t.id} onClick={() => setTemplate(t.id)}
                    className={`block w-full rounded-lg px-3 py-2 text-left ring-1 ${template === t.id ? "bg-accent-soft ring-accent/50" : "ring-line hover:bg-sunken"}`}>
              <div className="text-[13px] font-medium">{t.name}</div>
              <div className="text-[11.5px] text-muted">{t.desc}</div>
            </button>
          ))}
        </div>
      </Field>
      <Field label="PI 用谁" hint="之后可以随时换">
        <BrainPicker catalog={catalog} value={pi} onChange={setPi} />
      </Field>
      {err && <div className="rounded-lg bg-critical/10 px-3 py-2 text-[12px] text-critical">{err}</div>}
    </Modal>
  );
}

export function AdoptModal({ lab, role, onClose }: { lab: string; role: Role; onClose: () => void }) {
  const [rows, setRows] = useState<{ id: string; title: string; updated: number; in_use: boolean }[] | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api.candidates(lab, role.id).then(setRows).catch((e) => setErr(errorText(e))); }, [lab, role.id]);
  const adopt = async (id: string, title: string) => {
    try {
      await api.adopt(lab, role.id, id, title);
      onClose();
    } catch (e) {
      setErr(errorText(e));
    }
  };
  return (
    <Modal title={`「${role.title}」接续已有会话`} onClose={onClose} footer={<Button onClick={onClose}>关闭</Button>}>
      <p className="text-[12.5px] leading-6 text-ink2">
        选一个你在这个文件夹里用 {role.provider === "codex" ? "Codex" : "Claude Code"} 开过的会话，岗位就接着它干，原来的上下文都还在。
        下一轮会先附上岗位说明。<b className="font-medium text-ink">接续后别在终端里同时用这个会话。</b>
      </p>
      {err && <div className="rounded-lg bg-critical/10 px-3 py-2 text-[12px] text-critical">{err}</div>}
      {!rows && !err && <div className="py-6 text-center text-[12.5px] text-muted">读取中…</div>}
      {rows && rows.length === 0 && <div className="py-6 text-center text-[12.5px] text-muted">这个文件夹里没有找到会话。</div>}
      <div className="space-y-1.5">
        {rows?.map((r) => (
          <div key={r.id} className="flex items-center gap-3 rounded-lg px-3 py-2 ring-1 ring-line">
            <div className="min-w-0 flex-1">
              <div className="truncate text-[12.5px]" title={r.title}>{r.title}</div>
              <div className="text-[10.5px] text-muted">{clock(r.updated)} · {r.id.slice(0, 8)}</div>
            </div>
            {r.in_use ? <span className="text-[11px] text-muted">使用中</span>
              : <Button onClick={() => adopt(r.id, r.title)}>接续</Button>}
          </div>
        ))}
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------ lab view

function RoleCard({ role, catalog, selected, activity, onSelect, onRotate, onRemove }: {
  role: Role; catalog: Catalog; selected: boolean; activity: string | null;
  onSelect: () => void; onRotate: () => void; onRemove?: () => void;
}) {
  const working = role.state === "working";
  const external = role.state === "external";
  const yours = external && role.by !== "auto"; // amber only when it is you at the terminal
  return (
    <div onClick={onSelect}
         className={`group relative w-[210px] cursor-pointer rounded-2xl border bg-panel p-3.5 shadow-card transition ${selected ? "border-accent ring-2 ring-accent/30" : "border-line hover:border-accent/40"}`}>
      <div className="flex items-center gap-2.5">
        <div className="relative">
          <ProviderIcon provider={VENDOR_ICON[role.provider] ?? role.provider} />
          {(working || external) && <span className={`absolute -right-0.5 -top-0.5 h-2.5 w-2.5 animate-pulse rounded-full ring-2 ring-panel ${yours ? "bg-human" : "bg-accent"}`} />}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-[13.5px] font-semibold">{role.title}</span>
            {role.kind !== "pi" && <span className="shrink-0 rounded bg-sunken px-1 text-[10px] text-ink2">{KIND[role.kind]}</span>}
          </div>
          <div className="truncate text-[11px] text-muted">{modelLabel(catalog, role)} · {role.effort}</div>
        </div>
      </div>
      <div className="mt-2 truncate text-[11.5px] text-ink2" title={role.duty}>
        {working ? <span className="text-accent">{activity ?? "工作中…"}</span>
          : external ? (yours ? <span className="text-human">你在终端里用它</span> : <span className="text-accent">定时任务运行中</span>)
          : role.duty || "—"}
      </div>
      <div className="absolute right-2 top-2 hidden gap-0.5 group-hover:flex">
        <button title="开新会话（旧会话保留）" onClick={(e) => { e.stopPropagation(); onRotate(); }}
                className="rounded-md p-1 text-muted hover:bg-sunken hover:text-ink"><RefreshIcon className="h-3.5 w-3.5" /></button>
        {onRemove && (
          <button title="移出实验室" onClick={(e) => { e.stopPropagation(); onRemove(); }}
                  className="rounded-md p-1 text-muted hover:bg-critical/10 hover:text-critical"><XIcon className="h-3.5 w-3.5" /></button>
        )}
      </div>
    </div>
  );
}

function AddRoleModal({ lab, catalog, onClose }: { lab: Lab; catalog: Catalog; onClose: () => void }) {
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState<"worker" | "reviewer">("reviewer");
  const [duty, setDuty] = useState("");
  const [brain, setBrain] = useState<Brain>({ provider: "codex", model: "gpt-6-astra", effort: "max" });
  const [err, setErr] = useState("");
  const submit = async () => {
    try {
      await api.addRole(lab.id, { title: title || KIND[kind], kind, duty, ...brain });
      onClose();
    } catch (e) {
      setErr(errorText(e));
    }
  };
  return (
    <Modal title={`给「${lab.name}」加岗位`} onClose={onClose}
           footer={<><Button onClick={onClose}>取消</Button><Button kind="primary" onClick={submit}>添加</Button></>}>
      <div className="flex rounded-lg bg-sunken p-0.5 text-[12.5px]">
        {(["reviewer", "worker"] as const).map((k) => (
          <button key={k} onClick={() => setKind(k)}
                  className={`flex-1 rounded-md py-1.5 ${kind === k ? "bg-panel font-medium shadow-sm" : "text-muted"}`}>
            {k === "reviewer" ? "复核（只读，只给意见）" : "执行（可以改文件）"}
          </button>
        ))}
      </div>
      <Field label="岗位名称"><input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} placeholder={kind === "reviewer" ? "复核" : "执行 P1"} autoFocus /></Field>
      <Field label="职责" hint="会写进这个岗位的说明里，PI 也会收到通知">
        <textarea className={`${inputCls} min-h-[72px] resize-y`} value={duty} onChange={(e) => setDuty(e.target.value)}
                  placeholder={kind === "reviewer" ? "审查 PI 的实验设计和结论，只给建议" : "负责数据处理部分"} />
      </Field>
      <Field label="由谁来做"><BrainPicker catalog={catalog} value={brain} onChange={setBrain} /></Field>
      {err && <div className="rounded-lg bg-critical/10 px-3 py-2 text-[12px] text-critical">{err}</div>}
    </Modal>
  );
}

const STATUS: Record<string, [string, string]> = {
  todo: ["待办", "bg-sunken text-ink2"], doing: ["进行中", "bg-accent-soft text-accent"],
  done: ["完成", "bg-good/15 text-good"], failed: ["失败", "bg-critical/10 text-critical"], cancelled: ["叫停", "bg-sunken text-muted"],
};

function TaskList({ tasks }: { tasks: Task[] }) {
  const [open, setOpen] = useState<number | null>(null);
  if (!tasks.length) return <div className="py-8 text-center text-[12.5px] text-muted">还没有任务。PI 用 lab assign 派任务后会出现在这里。</div>;
  return (
    <div className="divide-y divide-line">
      {[...tasks].reverse().map((t) => (
        <div key={t.id} className="cursor-pointer py-2.5" onClick={() => setOpen(open === t.id ? null : t.id)}>
          <div className="flex items-center gap-2 text-[12.5px]">
            <span className="w-7 shrink-0 text-muted">#{t.id}</span>
            <span className="min-w-0 flex-1 truncate">{t.title}</span>
            <span className="shrink-0 text-[11px] text-muted">{t.owner}</span>
            <span className={`shrink-0 rounded px-1.5 py-px text-[10.5px] ${STATUS[t.status]?.[1]}`}>{STATUS[t.status]?.[0] ?? t.status}</span>
          </div>
          {open === t.id && (
            <div className="ml-9 mt-1.5 space-y-1.5 text-[12px] leading-5 text-ink2">
              <div className="whitespace-pre-wrap">{t.detail}</div>
              {t.result && <div className="whitespace-pre-wrap rounded-lg bg-sunken px-2.5 py-1.5">{t.result}</div>}
              <div className="text-[10.5px] text-muted">{t.by_label} 派的 · {clock(t.created)}{t.finished ? ` · ${clock(t.finished)} 结束` : ""}</div>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function Feed({ rows }: { rows: LabRow[] }) {
  const verb: Record<string, string> = { ask: "问", reply: "答", assign: "派任务", task_done: "交回任务", tell: "留言", report: "上报", note: "记下决定", user: "你的指示" };
  if (!rows.length) return <div className="py-8 text-center text-[12.5px] text-muted">岗位之间的每一次沟通都会记在这里。</div>;
  return (
    <div className="space-y-2.5">
      {[...rows].reverse().slice(0, 150).map((r, i) => {
        const mine = r.kind === "user" || r.kind === "report"; // amber: things about you
        if (r.kind === "system") return <div key={i} className="text-center text-[11px] text-muted">{r.text} · {clock(r.ts)}</div>;
        return (
          <div key={i} className={`rounded-xl px-3 py-2 text-[12px] leading-5 ${mine ? "bg-human-soft ring-1 ring-human/25" : "bg-sunken/70"}`}>
            <div className="mb-0.5 flex items-center justify-between gap-2 text-[11px] text-muted">
              <span className="truncate">
                <b className="font-medium text-ink2">{r.kind === "user" ? "你" : r.from}</b>
                {r.to && <> → <b className="font-medium text-ink2">{r.to}</b></>} · {verb[r.kind] ?? r.kind}{r.task ? ` #${r.task}` : ""}
              </span>
              <span className="shrink-0">{clock(r.ts)}</span>
            </div>
            <div className="line-clamp-3 whitespace-pre-wrap text-ink" title={r.text}>{r.text}</div>
          </div>
        );
      })}
    </div>
  );
}

export function LabView({ lab, catalog, target, activity, rows, tasks, onBack, onSelect }: {
  lab: Lab; catalog: Catalog; target: string; activity: Record<string, string | null>;
  rows: LabRow[]; tasks: Task[]; onBack: () => void; onSelect: (key: string) => void;
}) {
  const [adding, setAdding] = useState(false);
  const [tab, setTab] = useState<"tasks" | "feed">("feed");
  const pi = lab.roles.find((r) => r.kind === "pi")!;
  const members = lab.roles.filter((r) => r.kind !== "pi");
  const rotate = (r: Role) => {
    if (confirm(`给「${r.title}」开一个新会话？\n旧会话会保留，随时可以翻看；新会话会先读实验室的 .lab/ 记忆。`)) api.rotate(lab.id, r.id);
  };
  const remove = (r: Role) => {
    if (confirm(`把「${r.title}」移出实验室？\n它的对话记录会保留在 data/ 里。`)) api.removeRole(lab.id, r.id);
  };
  const card = (r: Role) => (
    <RoleCard key={r.id} role={r} catalog={catalog} selected={target === r.key} activity={activity[r.key] ?? null}
              onSelect={() => onSelect(r.key)} onRotate={() => rotate(r)} onRemove={r.kind === "pi" ? undefined : () => remove(r)} />
  );

  return (
    <main className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto max-w-[900px] px-8 py-7">
        <button onClick={onBack} className="text-[12px] text-muted hover:text-ink">← 总部</button>
        <header className="mt-1">
          <h1 className="text-[22px] font-semibold tracking-tight">{lab.name}</h1>
          <div className="mt-0.5 text-[12px] text-muted">{short(lab.path)}</div>
        </header>

        {/* org chart: PI on top, roles below — same hierarchy as the logo */}
        <section className="mt-7 flex flex-col items-center">
          {card(pi)}
          <div className="h-6 w-px bg-line" />
          <div className="relative flex flex-wrap justify-center gap-3 pt-3 before:absolute before:left-[105px] before:right-[105px] before:top-0 before:h-px before:bg-line">
            {members.map(card)}
            <button onClick={() => setAdding(true)}
                    className="flex h-[98px] w-[210px] flex-col items-center justify-center gap-1.5 rounded-2xl border-2 border-dashed border-line text-muted hover:border-accent/40 hover:text-ink">
              <PlusIcon /><span className="text-[12px]">加岗位</span>
            </button>
          </div>
        </section>

        <section className="mt-9">
          <div className="flex gap-4 border-b border-line text-[13px]">
            {([["feed", "动态"], ["tasks", `任务${tasks.length ? ` · ${tasks.length}` : ""}`]] as const).map(([id, label]) => (
              <button key={id} onClick={() => setTab(id)}
                      className={`-mb-px border-b-2 pb-2 ${tab === id ? "border-accent font-medium text-ink" : "border-transparent text-muted hover:text-ink"}`}>
                {label}
              </button>
            ))}
          </div>
          <div className="pt-3">{tab === "tasks" ? <TaskList tasks={tasks} /> : <Feed rows={rows} />}</div>
        </section>
      </div>
      {adding && <AddRoleModal lab={lab} catalog={catalog} onClose={() => setAdding(false)} />}
    </main>
  );
}
