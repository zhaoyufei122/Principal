import type { Approval, Msg, SessionInfo } from "../types";
import { clock, modelName } from "../util";
import { CheckIcon, FlaskIcon, PlusIcon, SendPlaneIcon, XIcon } from "./icons";
import { ProviderIcon } from "./Sidebar";

const WHO: Record<string, string> = { secretary: "秘书" };

export function ApprovalCard({ a, onDecide, compact = false }: { a: Approval; onDecide: (ok: boolean) => void; compact?: boolean }) {
  return (
    <div className="rounded-xl border border-human/40 bg-human-soft px-4 py-3">
      <div className="flex items-center justify-between gap-3">
        <div className="text-[13px]">
          <span className="font-semibold">{WHO[a.info.session_key] ?? a.info.session_key}</span>
          <span className="text-ink2"> 请求执行 · {a.info.label}</span>
        </div>
        <span className="text-[11px] text-muted">{clock(a.ts)}</span>
      </div>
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

function SecretaryCard({ s, activity, last, onOpen }: { s?: SessionInfo; activity: string | null; last?: Msg; onOpen: () => void }) {
  const working = s?.state === "working";
  return (
    <div className="rounded-2xl border border-line bg-panel p-5 shadow-card">
      <div className="flex items-start gap-4">
        <div className="relative">
          <ProviderIcon provider={s?.provider ?? "claude"} size="lg" />
          {working && <span className="absolute -right-0.5 -top-0.5 h-3 w-3 animate-pulse rounded-full bg-accent ring-2 ring-panel" />}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-3">
            <div>
              <div className="text-[16px] font-semibold">秘书</div>
              <div className="text-[12.5px] text-ink2">
                {s ? `${modelName(s.model)} · ${s.effort}` : "未就绪"}
              </div>
            </div>
            <span className={`rounded-full px-2.5 py-1 text-[11.5px] font-medium ${working ? "bg-accent-soft text-accent" : "bg-sunken text-ink2"}`}>
              {working ? "工作中" : "空闲"}
            </span>
          </div>
          <p className="mt-3 text-[13px] leading-6 text-ink2">
            接你的话，汇报各处状态，把指示交给对应的人；需要你拍板的事，会第一时间报给你。
          </p>
        </div>
      </div>

      <div className="mt-4 rounded-xl bg-sunken/70 px-4 py-3">
        {working ? (
          <div className="flex items-center gap-2 text-[13px] text-ink2">
            <span className="flex gap-0.5">
              {[0, 1, 2].map((i) => <span key={i} className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent" style={{ animationDelay: `${i * 120}ms` }} />)}
            </span>
            <span className="truncate">{activity ?? "思考中…"}</span>
          </div>
        ) : last ? (
          <>
            <div className="text-[11px] text-muted">最近一次回复 · {clock(last.ts)}</div>
            <div className="mt-1 line-clamp-2 text-[13px] leading-6">{last.text}</div>
          </>
        ) : (
          <div className="text-[13px] text-muted">还没有对话。在右侧或 Telegram 里给秘书发条消息吧。</div>
        )}
      </div>

      <div className="mt-4 flex justify-end">
        <button onClick={onOpen} className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[12.5px] font-medium text-accent hover:bg-accent-soft">
          <SendPlaneIcon className="h-3.5 w-3.5" /> 和秘书说话
        </button>
      </div>
    </div>
  );
}

export function HQ(props: {
  sessions: Record<string, SessionInfo>;
  messages: Record<string, Msg[]>;
  activity: Record<string, string | null>;
  approvals: Approval[];
  telegram: { enabled: boolean; connected: boolean };
  live: boolean;
  onDecide: (id: string, ok: boolean) => void;
  onOpenChat: () => void;
}) {
  const sec = props.sessions.secretary;
  const last = [...(props.messages.secretary ?? [])].reverse().find((m) => m.role === "assistant");
  return (
    <main className="min-h-0 overflow-y-auto">
      <div className="mx-auto max-w-[860px] px-8 py-7">
        <header className="flex items-end justify-between gap-4">
          <div>
            <h1 className="text-[22px] font-semibold tracking-tight">总部</h1>
            <p className="mt-1 text-[13px] text-muted">你只管拍板，其余交给团队。</p>
          </div>
          <div className="flex gap-2">
            <Pill ok={props.telegram.connected}>{props.telegram.enabled ? (props.telegram.connected ? "Telegram 已连接" : "Telegram 连接中") : "Telegram 未启用"}</Pill>
            <Pill ok={props.live}>{props.live ? "后台运行中" : "后台未连接"}</Pill>
          </div>
        </header>

        {props.approvals.length > 0 && (
          <section className="mt-6">
            <h2 className="mb-2 flex items-center gap-2 text-[13px] font-semibold">
              <span className="h-2 w-2 rounded-full bg-human" /> 待你批准 · {props.approvals.length}
            </h2>
            <div className="space-y-2">
              {props.approvals.map((a) => <ApprovalCard key={a.id} a={a} onDecide={(ok) => props.onDecide(a.id, ok)} />)}
            </div>
          </section>
        )}

        <section className="mt-6">
          <SecretaryCard s={sec} activity={props.activity.secretary ?? null} last={last} onOpen={props.onOpenChat} />
        </section>

        <section className="mt-8">
          <div className="flex items-center justify-between">
            <h2 className="text-[13px] font-semibold">实验室</h2>
            <span className="text-[11.5px] text-muted">v0.2 开放</span>
          </div>
          <div className="mt-3 grid grid-cols-2 gap-3 xl:grid-cols-3">
            <div className="flex h-36 flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-line text-muted">
              <span className="grid h-9 w-9 place-items-center rounded-full bg-sunken"><PlusIcon /></span>
              <span className="text-[12.5px]">新建实验室</span>
            </div>
            <div className="col-span-1 flex h-36 flex-col justify-center rounded-2xl bg-sunken/60 px-5 xl:col-span-2">
              <div className="flex items-center gap-2 text-[13px] font-medium text-ink2"><FlaskIcon /> 实验室是什么</div>
              <p className="mt-1.5 text-[12.5px] leading-6 text-muted">
                一个实验室就是一个项目文件夹，由一位 PI 负责，下面可以有几位成员。岗位长期存在，模型可以随时换；秘书会把你的指示交给对应的 PI。
              </p>
            </div>
          </div>
        </section>
      </div>
    </main>
  );
}
