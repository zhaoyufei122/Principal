import { useEffect, useRef, useState } from "react";
import { api, errorText, shellUrl } from "../api";
import type { Catalog, Lab, Resource } from "../types";
import { placed, VENDOR_ICON } from "../util";
import { PlusIcon, RefreshIcon, RobotIcon, TerminalIcon } from "./icons";
import { ProviderIcon } from "./Sidebar";
import { XTerm } from "./Terminal";
import { ago, factsLine, ResourceModal, SectionHead, span, SshFields, useKeys, where, why } from "./Resources";
import { BrainPicker, Button, Field, inputCls, Modal, type Brain } from "./ui";

/** Robots: a device with its own keeper, an agent that builds the robot's interfaces in a folder of its own and
 *  uses them for whoever asks (you through the secretary, or a lab). The keeper lives in a lab of kind "robot". */

const modelName = (catalog: Catalog, p: { provider: string; model: string }) =>
  catalog[p.provider]?.models.find((m) => m.id === p.model)?.name ?? p.model;

function Dot({ r, className = "" }: { r: Resource; className?: string }) {
  const online = r.status?.online;
  return <span title={online ? "在线" : online === false ? "离线" : "还没检查"}
               className={`h-2.5 w-2.5 rounded-full ${online ? "bg-good" : online === false ? "bg-muted" : "bg-line"} ${className}`} />;
}

export function RobotsSection({ resources, labs, catalog, onOpenLab }: {
  resources: Resource[]; labs: Lab[]; catalog: Catalog; onOpenLab: (id: string) => void;
}) {
  const [form, setForm] = useState<Resource | "new" | null>(null);
  const robots = resources.filter((r) => r.kind === "robot");
  return (
    <section className="mt-8">
      <SectionHead title="机器人" note="各有一位负责人，你跟秘书说，秘书交给它" ids={robots.map((r) => r.id)} />
      <div className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(230px,1fr))] gap-3">
        {robots.map((r) => {
          const lab = labs.find((l) => l.id === r.agent);
          return <RobotCard key={r.id} r={r} lab={lab} all={resources} catalog={catalog}
                            onOpen={() => (lab ? onOpenLab(lab.id) : setForm(r))} />;
        })}
        <button onClick={() => setForm("new")}
                className="flex h-32 flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-line text-muted hover:border-accent/40 hover:text-ink">
          <PlusIcon />
          <span className="text-[12.5px]">添加机器人</span>
        </button>
      </div>
      {form && <RobotForm edit={form === "new" ? undefined : form} catalog={catalog} onClose={() => setForm(null)}
                          onDone={(id) => { setForm(null); if (id) onOpenLab(id); }} />}
    </section>
  );
}

function RobotCard({ r, lab, all, catalog, onOpen }: { r: Resource; lab?: Lab; all: Resource[]; catalog: Catalog; onOpen: () => void }) {
  const keeper = lab?.roles.find((x) => x.kind === "pi");
  const working = lab?.roles.some((x) => x.state === "working" || x.state === "external");
  const using = r.leases[0];
  const f = r.status?.facts;
  const cams = f ? f.cameras.length + (f.csi ? 1 : 0) : 0;
  const facts = r.status?.online === false ? `离线 · ${why(r.status.error)}`
    : f ? `${f.cpus} 核 · 内存余 ${(f.mem_free / 1024).toFixed(1)}G · ${cams ? `摄像头 ${cams}` : "没有摄像头"}${f.serial.length ? ` · 串口 ${f.serial.length}` : ""}` : "";
  return (
    <button onClick={onOpen}
            className="flex h-32 w-full min-w-0 flex-col justify-between rounded-2xl border border-line bg-panel p-4 text-left shadow-card transition hover:-translate-y-0.5 hover:border-accent/40">
      <div className="flex w-full min-w-0 items-center gap-3">
        <div className="relative grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-sunken text-ink2">
          <RobotIcon className="h-[18px] w-[18px]" />
          <Dot r={r} className="absolute -right-0.5 -top-0.5 ring-2 ring-panel" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <span className="truncate text-[14px] font-semibold">{r.name}</span>
            {working && <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-accent" title="负责人在工作" />}
          </div>
          <div className="truncate text-[11px] text-muted">{where(r, all)}</div>
        </div>
      </div>
      <div className={`w-full truncate text-[11.5px] ${r.status?.online === false ? "text-muted" : "text-ink2"}`}>
        {using ? <span className="text-accent">{using.who} 在用：{using.purpose} · {span(using.since)}</span> : facts || "还没检查"}
      </div>
      <div className="flex w-full items-center gap-2 text-[11px]">
        {keeper ? (
          <>
            <ProviderIcon provider={VENDOR_ICON[keeper.provider] ?? keeper.provider} size="sm" />
            <span className="min-w-0 flex-1 truncate text-muted">负责人 · {modelName(catalog, keeper)}</span>
            {r.queue.length > 0 && <span className="shrink-0 rounded-full bg-human-soft px-1.5 text-[10.5px] text-human">排队 {r.queue.length}</span>}
          </>
        ) : (
          <span className="rounded-full bg-human-soft px-2 py-0.5 text-human">还没有负责人 · 点这里安排</span>
        )}
      </div>
    </button>
  );
}

/** Add a robot with its keeper; give one that has no keeper yet a keeper; or change how to reach it. */
export function RobotForm({ edit, catalog, onClose, onDone }: {
  edit?: Resource; catalog: Catalog; onClose: () => void; onDone: (labId: string | null) => void;
}) {
  const needsKeeper = !edit?.agent;
  const [name, setName] = useState(edit?.name ?? "");
  const [how, setHow] = useState<"ssh" | "local">(edit && !edit.ssh ? "local" : "ssh");
  const [host, setHost] = useState(edit?.ssh ? `${edit.ssh.user ? `${edit.ssh.user}@` : ""}${edit.ssh.host}` : "");
  const [port, setPort] = useState(String(edit?.ssh?.port ?? 22));
  const [key, setKey] = useState(edit?.ssh?.key ?? "");
  const keys = useKeys((k) => { if (!edit) setKey((cur) => cur || k); });
  const [note, setNote] = useState(edit?.note ?? "");
  const [brain, setBrain] = useState<Brain>(() => placed(catalog, { provider: "claude", model: "claude-sonnet-5-5", effort: "high" }));
  useEffect(() => setBrain((b) => placed(catalog, b)), [catalog]);
  const [mode, setMode] = useState<"new" | "import">("new");
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [result, setResult] = useState<Resource | null>(null);
  const pick = async () => {
    const p = await window.principal.pickFolder();
    if (p) setPath(p);
  };
  const save = async () => {
    setBusy(true); setErr(""); setResult(null);
    try {
      const saved = await api.saveRobot({
        id: edit?.id, name, note,
        ssh: how === "ssh" ? { host, port: Number(port) || 22, key } : null,
        parent: how === "local" ? "local" : null,
        ...(needsKeeper ? { agent: brain, mode, path: mode === "import" ? path : undefined } : {}),
      });
      const after = (await api.checkResources(saved.id)).resources.find((r) => r.id === saved.id) ?? null;
      setResult(after);
      if (after?.status?.online) setTimeout(() => onDone(needsKeeper ? saved.agent ?? null : null), 1200);
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  const title = !edit ? "添加机器人" : needsKeeper ? `给「${edit.name}」安排负责人` : `修改：${edit.name}`;
  return (
    <Modal title={title} onClose={onClose}
           footer={<><Button onClick={() => (result ? onDone(needsKeeper ? result.agent ?? null : null) : onClose())}>{result ? "好" : "取消"}</Button>
                     <Button kind="primary" onClick={save} disabled={busy || !name.trim() || (mode === "import" && needsKeeper && !path)}>
                       {busy ? "连接中…" : result ? "再试一次" : needsKeeper ? "保存并安排负责人" : "保存并连接"}</Button></>}>
      <div className="space-y-3">
        {needsKeeper && (
          <p className="text-[12px] leading-5 text-muted">
            每台机器人有一位负责人：专门照管它的 AI，有自己的开发目录。它给机器人开发接口（相机、雷达、机械臂……），
            也替别人用它。你跟秘书说"让它拍张照"，秘书会交给负责人去做。
          </p>
        )}
        <Field label="名字" hint="大家叫它的名字，比如「家里的树莓派」「桌上的机械臂」。">
          <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="家里的树莓派" autoFocus={!edit} />
        </Field>
        <div className="flex gap-1.5 text-[12px]">
          {(["ssh", "local"] as const).map((h) => (
            <button key={h} onClick={() => setHow(h)}
                    className={`rounded-lg px-2.5 py-1 ring-1 ${how === h ? "bg-accent-soft text-accent ring-accent/40" : "text-ink2 ring-line hover:bg-sunken"}`}>
              {h === "ssh" ? "用 SSH 连（树莓派、机器人上的电脑）" : "接在这台电脑上（USB、CAN）"}
            </button>
          ))}
        </div>
        {how === "ssh" && <SshFields host={host} setHost={setHost} port={port} setPort={setPort} keyPath={key} setKey={setKey} keys={keys} />}
        <Field label="说明（可选）"><input className={inputCls} value={note} onChange={(e) => setNote(e.target.value)} placeholder="比如：家里，ZeroTier 局域网；接了 USB 摄像头" /></Field>
        {needsKeeper && (
          <>
            <Field label="负责人用谁" hint="之后可以随时换">
              <BrainPicker catalog={catalog} value={brain} onChange={setBrain} />
            </Field>
            <Field label="开发目录" hint={mode === "new" ? `放在 Principal 里面（data/robots/${name || "名字"}），不占桌面；接口代码和笔记都在这里` : "已有的代码会保留，负责人会先读一遍"}>
              <div className="flex rounded-lg bg-sunken p-0.5 text-[12.5px]">
                {(["new", "import"] as const).map((m) => (
                  <button key={m} onClick={() => setMode(m)}
                          className={`flex-1 rounded-md py-1.5 ${mode === m ? "bg-panel font-medium shadow-sm" : "text-muted"}`}>
                    {m === "new" ? "Principal 里新建" : "用已有的文件夹"}
                  </button>
                ))}
              </div>
              {mode === "import" && (
                <div className="mt-2 flex gap-2">
                  <input className={inputCls} value={path} onChange={(e) => setPath(e.target.value)} placeholder="~/projects/pi-camera" />
                  <Button onClick={pick}>选择…</Button>
                </div>
              )}
            </Field>
          </>
        )}
        {result && (
          <div className={`rounded-lg px-3 py-2 text-[12px] ${result.status?.online ? "bg-good/10 text-good" : "bg-sunken text-ink2"}`}>
            {result.status?.online ? `连上了：${factsLine(result)}` : `保存了，但${why(result.status?.error)}`}
          </div>
        )}
        {err && <div className="text-[12px] text-critical">{err}</div>}
      </div>
    </Modal>
  );
}

/** On a robot's page: the device itself, whether it is up, what it has, who is using it. */
export function DevicePanel({ r, all, catalog, onTerminal }: { r: Resource; all: Resource[]; catalog: Catalog; onTerminal?: () => void }) {
  const [checking, setChecking] = useState(false);
  const [open, setOpen] = useState<"details" | "edit" | null>(null);
  const check = async () => {
    setChecking(true);
    try { await api.checkResources(r.id); } finally { setChecking(false); }
  };
  const online = r.status?.online;
  const f = r.status?.facts;
  const cams = f ? [...f.cameras.map((c) => c.name), ...(f.csi ? ["排线摄像头"] : [])] : [];
  return (
    <section className="mt-5 rounded-2xl border border-line bg-panel px-4 py-3 shadow-card">
      <div className="flex items-center gap-3">
        <div className="relative grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-sunken text-ink2">
          <RobotIcon className="h-[18px] w-[18px]" />
          <Dot r={r} className="absolute -right-0.5 -top-0.5 ring-2 ring-panel" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-[12.5px]">
            <span className="font-medium">{online ? "在线" : online === false ? "离线" : "还没检查"}</span>
            <span className="text-muted"> · {where(r, all)}{r.status ? ` · ${ago(r.status.checked)}检查` : ""}</span>
          </div>
          <div className="truncate text-[11.5px] text-ink2">
            {online === false ? why(r.status?.error)
              : f ? [f.os && `${f.os} · ${f.arch}`, `${f.cpus} 核`, `内存余 ${(f.mem_free / 1024).toFixed(1)}G`, `摄像头：${cams.join("、") || "没有"}`,
                     f.serial.length ? `串口 ${f.serial.join("、")}` : ""].filter(Boolean).join(" · ")
              : "还没检查"}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {onTerminal && (
            <button onClick={onTerminal} title="你自己直接连到它上面操作（ssh），不经过 AI，适合手动测试"
                    className="flex items-center gap-1 rounded-md px-2 py-1 text-[11.5px] text-muted hover:bg-sunken hover:text-ink">
              <TerminalIcon className="h-3.5 w-3.5" /> 直连
            </button>
          )}
          <button onClick={check} disabled={checking} title="现在检查它在不在线、有什么"
                  className="flex items-center gap-1 rounded-md px-2 py-1 text-[11.5px] text-muted hover:bg-sunken hover:text-ink disabled:opacity-60">
            <RefreshIcon className={`h-3 w-3 ${checking ? "animate-spin" : ""}`} /> {checking ? "检查中…" : "检查"}
          </button>
          <button onClick={() => setOpen("details")} className="rounded-md px-2 py-1 text-[11.5px] text-muted hover:bg-sunken hover:text-ink">详情</button>
        </div>
      </div>
      {(r.leases.length > 0 || r.queue.length > 0) && (
        <div className="mt-2 space-y-1 border-t border-line pt-2 text-[11.5px]">
          {r.leases.map((l, i) => <div key={i} className="truncate text-accent">{l.who} 在用：{l.purpose} · {span(l.since)}</div>)}
          {r.queue.map((q, i) => <div key={`q${i}`} className="truncate text-ink2">排队 {i + 1}：{q.who} · {q.purpose}</div>)}
        </div>
      )}
      {open === "details" && <ResourceModal r={r} all={all} onClose={() => setOpen(null)} onEdit={() => setOpen("edit")} />}
      {open === "edit" && <RobotForm edit={r} catalog={catalog} onClose={() => setOpen(null)} onDone={() => setOpen(null)} />}
    </section>
  );
}

/** 直连: your own shell on the robot (ssh; a shell here, in its folder, for one plugged into this computer), with no
 *  agent in between (core/shells.py). For quick tests by hand, where a model's turn is too slow. */
export function DeviceTerminal({ r, all }: { r: Resource; all: Resource[] }) {
  const [up, setUp] = useState<boolean | null>(null);
  const control = useRef<((m: object) => boolean) | null>(null);
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 items-center gap-2 px-4 pt-2.5 text-[11.5px]">
        <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${up ? "bg-good" : up === false ? "bg-line" : "animate-pulse bg-accent"}`} />
        <span className="min-w-0 flex-1 truncate text-ink2" title="命令直接在机器人上执行：不经过 AI，也不用确认">
          {up ? "已连上" : up === false ? "没连着" : "连接中…"}
          <span className="text-muted"> · {r.ssh ? `ssh ${where(r, all)}` : "这台电脑上，开发目录里"} · 你直接操作，不经过 AI</span>
        </span>
        <button onClick={() => control.current?.({ type: up ? "stop" : "start" })}
                className="shrink-0 rounded-md px-2 py-0.5 text-muted hover:bg-sunken hover:text-ink">
          {up ? "断开" : "连接"}
        </button>
      </div>
      <div className="min-h-0 flex-1 p-2.5">
        <div className="h-full overflow-hidden rounded-xl bg-[#111318] px-2 py-1.5 ring-1 ring-black/20">
          <XTerm url={shellUrl(r.id)} control={control} onMessage={(m) => { if (m.type === "state") setUp(!!m.up); }} />
        </div>
      </div>
    </div>
  );
}
