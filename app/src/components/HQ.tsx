import { useState } from "react";
import type { Approval, Catalog, Channels, Lab, Msg, Resource, SessionInfo } from "../types";
import { ResourcesSection } from "./Resources";
import { RobotsSection } from "./Robots";
import { CORE_OF, STATE_LABEL, useSecretaryState, type PhaseTrack, type SecState } from "../secretary";
import { AvatarPreview } from "./AvatarPreview";
import { SecretaryAvatar } from "./SecretaryAvatar";
import { Button, Modal } from "./ui";
import { api } from "../api";
import { clock } from "../util";
import { CheckIcon, PlusIcon, XIcon } from "./icons";
import { CreateLabModal, LabCard } from "./Labs";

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

const PILL: Record<SecState, string> = {
  idle: "bg-sunken text-muted", thinking: "bg-accent-soft text-accent", working: "bg-accent-soft text-accent",
  searching: "bg-accent-soft text-accent", delegating: "bg-accent-soft text-accent",
  waiting_approval: "bg-human-soft text-human", completed: "bg-good/10 text-good", error: "bg-critical/10 text-critical",
};
const BUSY = new Set<SecState>(["thinking", "working", "searching", "delegating"]);

/** The secretary herself: her state shown by the character, the model she runs on by the core beside her,
 *  what she is doing or last said. Click to talk to her; click her picture to see all her states. */
function SecretaryCard({ s, state, activity, last, catalog, selected, onSelect }: {
  s?: SessionInfo; state: SecState; activity: string | null; last?: Msg; catalog: Catalog; selected: boolean; onSelect: () => void;
}) {
  const [preview, setPreview] = useState(false);
  const working = s?.state === "working" || s?.state === "external";
  const model = s ? catalog[s.provider]?.models.find((m) => m.id === s.model)?.name ?? s.model : "";
  return (
    <div role="button" tabIndex={0} onClick={onSelect} onKeyDown={(e) => e.key === "Enter" && onSelect()}
         className={`flex w-full cursor-pointer items-center gap-4 rounded-2xl border bg-panel py-2 pl-3 pr-4 text-left shadow-card transition ${
           selected ? "border-accent ring-2 ring-accent/25" : "border-line hover:border-accent/40"}`}>
      <button onClick={(e) => { e.stopPropagation(); setPreview(true); }} title="看看秘书的各种状态"
              className="sa-stage relative shrink-0 rounded-xl px-3 pt-1 transition hover:bg-sunken/60">
        <SecretaryAvatar state={state} core={CORE_OF[s?.provider ?? "claude"] ?? "claude"} size={136} />
      </button>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="text-[15px] font-semibold">秘书</span>
          <span className={`flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${PILL[state]}`}>
            {BUSY.has(state) && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" />}
            {STATE_LABEL[state]}
          </span>
        </div>
        <div className="mt-0.5 truncate text-[11.5px] text-muted">{s ? `${model} · ${s.effort}` : "未就绪"}</div>
        <div className="mt-2 line-clamp-2 text-[12.5px] leading-5 text-ink2">
          {working ? <span className="text-accent">{activity ?? "思考中…"}</span>
            : last ? last.text.replace(/\s+/g, " ") : "还没有对话，点这里开始"}
        </div>
      </div>
      <div className="flex shrink-0 flex-col items-end gap-1 self-stretch py-2 text-[11px] text-muted">
        <span>{last && !working ? clock(last.ts) : ""}</span>
        <span className="mt-auto text-[13px]">›</span>
      </div>
      {preview && (
        <div onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()} className="cursor-default">
          <Modal wide title="秘书形象预览" onClose={() => setPreview(false)}
                 footer={<><span className="mr-auto text-[11.5px] text-muted">这里可以手动切换；平时秘书只随真实事件变化。</span>
                           <Button onClick={() => setPreview(false)}>关闭</Button></>}>
            <AvatarPreview />
          </Modal>
        </div>
      )}
    </div>
  );
}

export function HQ(props: {
  sessions: Record<string, SessionInfo>;
  messages: Record<string, Msg[]>;
  activity: Record<string, string | null>;
  approvals: Approval[];
  channels: Channels;
  live: boolean;
  phase: Record<string, PhaseTrack>;
  turnEnd: Record<string, { role: string; ts: number }>;
  resources: Resource[];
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
  const own = props.labs.filter((l) => l.kind !== "robot"); // robots' keepers show under 机器人
  const labs = order ? order.map((id) => own.find((l) => l.id === id)!).filter(Boolean) : own;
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
  const secState = useSecretaryState(sec, props.phase.secretary?.phase, props.approvals, props.turnEnd.secretary);
  const last = [...(props.messages.secretary ?? [])].reverse().find((m) => m.role === "assistant");
  return (
    <main className="min-h-0 overflow-y-auto">
      <div className="mx-auto max-w-[860px] px-8 py-7">
        <header className="flex items-end justify-between gap-4">
          <div>
            <h1 className="text-[22px] font-semibold tracking-tight">总部</h1>
          </div>
          <div className="flex gap-2">
            {Object.entries(props.channels).map(([name, c]) => (
              <Pill key={name} ok={c.connected}>{c.label} {c.connected ? "已连接" : "连接中"}</Pill>
            ))}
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
          <SecretaryCard s={sec} state={secState} activity={props.activity.secretary ?? null} last={last} catalog={props.catalog}
                         selected={props.target === "secretary"} onSelect={() => props.onSelect("secretary")} />
        </section>

        <section className="mt-8">
          <div className="flex items-baseline justify-between">
            <h2 className="text-[13px] font-semibold">实验室</h2>
            {own.length > 1 && <span className="text-[11px] text-muted">拖动卡片可以调整顺序</span>}
          </div>
          <div className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(230px,1fr))] gap-3">
            {labs.map((l) => (
              <div key={l.id} draggable
                   onDragStart={(e) => { setDragging(l.id); setOrder(own.map((x) => x.id)); e.dataTransfer.effectAllowed = "move"; }}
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

        <RobotsSection resources={props.resources} labs={props.labs} catalog={props.catalog} onOpenLab={props.onOpenLab} />
        <ResourcesSection resources={props.resources} />
      </div>
    </main>
  );
}
