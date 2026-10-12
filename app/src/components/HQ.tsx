import { useState } from "react";
import type { Approval, Catalog, Lab, Msg, SessionInfo } from "../types";
import { api } from "../api";
import { clock, VENDOR_ICON } from "../util";
import { CheckIcon, PlusIcon, XIcon } from "./icons";
import { CreateLabModal, LabCard } from "./Labs";
import { ProviderIcon } from "./Sidebar";

export function ApprovalCard({ a, who, onDecide, compact = false }: { a: Approval; who: string; onDecide: (ok: boolean) => void; compact?: boolean }) {
  return (
    <div className="rounded-xl border border-human/40 bg-human-soft px-4 py-3">
      <div className="flex items-center justify-between gap-3">
        <div className="text-[13px]">
          <span className="font-semibold">{who}</span>
          <span className="text-ink2"> 请求执行 · {a.info.label}</span>
        </div>
        <span className="text-[11px] text-muted">{clock(a.ts)}</span>
      </div>
      {a.info.why && <div className="mt-1.5 text-[12.5px] text-ink2">它的说明：{a.info.why}</div>}
      <pre className={`mt-2 overflow-x-auto rounded-lg bg-panel/80 px-3 py-2 font-mono text-[12px] leading-5 ring-1 ring-line ${compact ? "max-h-24" : "max-h-40"}`}>
        {a.info.command}
      </pre>
      <div className="mt-2.5 flex justify-end gap-2">
        <button onClick={() => onDecide(false)}
                className="flex items-center gap-1 rounded-lg px-3 py-1.5 text-[12.5px] font-medium text-ink2 ring-1 ring-line hover:bg-panel">
          <XIcon className="h-3.5 w-3.5" /> 拒绝
        </button>
        <button onClick={() => onDecide(true)}
                className="flex items-center gap-1 rounded-lg bg-human px-3 py-1.5 text-[12.5px] font-semibold text-neutral-900 hover:brightness-105">
          <CheckIcon className="h-3.5 w-3.5" /> 确认执行
        </button>
      </div>
    </div>
  );
}

function Pill({ ok, children }: { ok: boolean; children: React.ReactNode }) {
  return (
    <span className="flex items-center gap-1.5 rounded-full bg-panel px-2.5 py-1 text-[11.5px] text-ink2 ring-1 ring-line">
      <span className={`h-1.5 w-1.5 rounded-full ${ok ? "bg-good" : "bg-critical"}`} />
      {children}
    </span>
  );
}

/** One compact row: who the secretary is, what it is doing; click to talk to it. */
function SecretaryCard({ s, activity, last, catalog, selected, onSelect }: {
  s?: SessionInfo; activity: string | null; last?: Msg; catalog: Catalog; selected: boolean; onSelect: () => void;
}) {
  const working = s?.state === "working";
  const model = s ? catalog[s.provider]?.models.find((m) => m.id === s.model)?.name ?? s.model : "";
  return (
    <button onClick={onSelect}
            className={`flex w-full items-center gap-3 rounded-2xl border bg-panel px-4 py-3 text-left shadow-card transition ${
              selected ? "border-accent ring-2 ring-accent/25" : "border-line hover:border-accent/40"}`}>
      <div className="relative">
        <ProviderIcon provider={VENDOR_ICON[s?.provider ?? "claude"] ?? "claude"} />
        {working && <span className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 animate-pulse rounded-full bg-accent ring-2 ring-panel" />}
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-2">
          <span className="text-[14px] font-semibold">秘书</span>
          <span className="truncate text-[11.5px] text-muted">{s ? `${model} · ${s.effort}` : "未就绪"}</span>
        </div>
        <div className="truncate text-[12.5px] text-ink2">
          {working ? <span className="text-accent">{activity ?? "思考中…"}</span>
            : last ? last.text.replace(/\s+/g, " ") : "还没有对话，点这里开始"}
        </div>
      </div>
      <span className="shrink-0 text-[11px] text-muted">{last && !working ? clock(last.ts) : ""}</span>
      <span className="shrink-0 text-muted">›</span>
    </button>
  );
}

export function HQ(props: {
  sessions: Record<string, SessionInfo>;
  messages: Record<string, Msg[]>;
  activity: Record<string, string | null>;
  approvals: Approval[];
  telegram: { enabled: boolean; connected: boolean };
  live: boolean;
  labs: Lab[];
  catalog: Catalog;
  target: string;
  onDecide: (id: string, ok: boolean) => void;
  onOpenLab: (id: string) => void;
  onSelect: (key: string) => void;
  onReorder: (ids: string[]) => void;
}) {
  const [creating, setCreating] = useState(false);
  // drag to reorder lab cards: the list rearranges while you drag, the order is saved on drop
  const [order, setOrder] = useState<string[] | null>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  const labs = order ? order.map((id) => props.labs.find((l) => l.id === id)!).filter(Boolean) : props.labs;
  const moveTo = (over: string) => {
    if (!dragging || dragging === over) return;
    const ids = labs.map((l) => l.id).filter((id) => id !== dragging);
    ids.splice(ids.indexOf(over), 0, dragging);
    setOrder(ids);
  };
  const drop = () => {
    if (order) { props.onReorder(order); api.labOrder(order).catch(() => {}); }
    setOrder(null);
    setDragging(null);
  };
  const sec = props.sessions.secretary;
  const last = [...(props.messages.secretary ?? [])].reverse().find((m) => m.role === "assistant");
  return (
    <main className="min-h-0 overflow-y-auto">
      <div className="mx-auto max-w-[860px] px-8 py-7">
        <header className="flex items-end justify-between gap-4">
          <div>
            <h1 className="text-[22px] font-semibold tracking-tight">总部</h1>
          </div>
          <div className="flex gap-2">
            <Pill ok={props.telegram.connected}>{props.telegram.enabled ? (props.telegram.connected ? "Telegram 已连接" : "Telegram 连接中") : "Telegram 未启用"}</Pill>
            {!props.live && <Pill ok={false}>后台未连接</Pill>}
          </div>
        </header>

        {props.approvals.length > 0 && (
          <section className="mt-6">
            <h2 className="mb-2 flex items-center gap-2 text-[13px] font-semibold">
              <span className="h-2 w-2 rounded-full bg-human" /> 待你批准 · {props.approvals.length}
            </h2>
            <div className="space-y-2">
              {props.approvals.map((a) => (
                <ApprovalCard key={a.id} a={a} who={props.sessions[a.info.session_key]?.label ?? a.info.session_key}
                              onDecide={(ok) => props.onDecide(a.id, ok)} />
              ))}
            </div>
          </section>
        )}

        <section className="mt-6">
          <SecretaryCard s={sec} activity={props.activity.secretary ?? null} last={last} catalog={props.catalog}
                         selected={props.target === "secretary"} onSelect={() => props.onSelect("secretary")} />
        </section>

        <section className="mt-8">
          <div className="flex items-baseline justify-between">
            <h2 className="text-[13px] font-semibold">实验室</h2>
            {props.labs.length > 1 && <span className="text-[11px] text-muted">拖动卡片可以调整顺序</span>}
          </div>
          <div className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(230px,1fr))] gap-3">
            {labs.map((l) => (
              <div key={l.id} draggable
                   onDragStart={(e) => { setDragging(l.id); setOrder(props.labs.map((x) => x.id)); e.dataTransfer.effectAllowed = "move"; }}
                   onDragEnter={() => moveTo(l.id)}
                   onDragOver={(e) => e.preventDefault()}
                   onDrop={(e) => { e.preventDefault(); drop(); }}
                   onDragEnd={drop}
                   className={`min-w-0 transition-opacity ${dragging === l.id ? "opacity-40" : ""}`}>
                <LabCard lab={l} catalog={props.catalog} onOpen={() => props.onOpenLab(l.id)} />
              </div>
            ))}
            <button onClick={() => setCreating(true)}
                    className="flex h-32 flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-line text-muted hover:border-accent/40 hover:text-ink">
              <PlusIcon />
              <span className="text-[12.5px]">新建实验室</span>
            </button>
          </div>
          {creating && <CreateLabModal catalog={props.catalog} onClose={() => setCreating(false)}
                                       onCreated={(l) => { setCreating(false); props.onOpenLab(l.id); }} />}
        </section>
      </div>
    </main>
  );
}
