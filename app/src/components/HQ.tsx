/** Headquarters: what waits for you comes first (approvals, questions, turns that failed), then the labs, each in
 *  one card with one line of what is going on in it, then the equipment. */
import { memo, useEffect, useRef, useState } from "react";
import { api, errorText } from "../api";
import { act, draftKey, moodOf, needCount, SECRETARY, shallow, useStore } from "../store";
import { CORE_LABEL, CORE_OF, STATE_LABEL, useSecretaryState } from "../secretary";
import type { Approval, Attention, Lab, Task } from "../types";
import { boardStatus, flagged, isHistory, isOpen } from "../taskReview";
import { SecretaryBrief } from "./SecretaryBrief";
import { clock } from "../util";
import { Glyph, I, SecHead, Tile, Timer } from "./atoms";
import { AvatarPreview } from "./AvatarPreview";
import { CreateLabModal } from "./Labs";
import { ResourcesSection } from "./Resources";
import { RobotsSection } from "./Robots";
import { STATE_ART } from "./SecretaryAvatar";
import { Button, Modal } from "./ui";

/** A command a role may not run without your yes. 1 and 2 answer it while the card has the focus. */
export function ApprovalCard({ a, who, onDecide, compact = false, here = false }: {
  a: Approval; who: string; onDecide: (ok: boolean) => void; compact?: boolean;
  here?: boolean;   // shown in this person's own conversation: no need to name them, or to offer to open it
}) {
  const [sel, setSel] = useState(0);
  const opts = ["确认执行", "拒绝，让它换个做法"];
  return (
    <div className="appr in" data-need-key={a.info.session_key} tabIndex={0}
         onKeyDown={(e) => {
           if (e.key === "1") onDecide(true);
           else if (e.key === "2") onDecide(false);
           else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setSel((n) => 1 - n); }
           else if (e.key === "Enter") onDecide(sel === 0);
         }}>
      <div className="appr-h" onClick={here ? undefined : () => act.pick(a.info.session_key)} data-tip={here ? undefined : "打开它的对话"}>
        <i className="dot wait" /><span>{!here && <><b>{who}</b> </>}想执行一条命令{a.info.label ? ` · ${a.info.label}` : ""}</span>
        <span className="when num">{clock(a.ts)}</span>
      </div>
      <div className="cmd" style={compact ? { maxHeight: 96 } : undefined}><span className="p">$</span>{a.info.command}</div>
      {a.info.why && <div className="why">{a.info.why}</div>}
      <div className="opts">
        {opts.map((o, i) => (
          <button key={o} className={`opt ${sel === i ? "on" : ""}`} onMouseEnter={() => setSel(i)} onClick={() => onDecide(i === 0)}>
            <span className="car">❯</span><span className="k">{i + 1}.</span>{o}
          </button>
        ))}
      </div>
    </div>
  );
}

/** A question a role put to you, or a turn that failed: answered, retried or put away right here. */
export const AttentionCard = memo(function AttentionCard({ item, onSettled, here, said }: {
  item: Attention; onSettled?: (text: string, detail: string) => void;
  here?: boolean;   // shown in this person's own conversation: no need to name them, or to offer to open it
  said?: string;    // what the conversation says right above the card: not repeated in it
}) {
  const provider = useStore((s) => s.sessions[item.key]?.provider ?? "");
  const [writing, setWriting] = useState(false);
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const answer = async (t: string) => {
    if (!t.trim() || busy) return;
    setBusy(t);
    try { await act.answer(item.id, t.trim()); onSettled?.(`已答复 ${item.who}`, t.trim()); } catch (e) { setError(errorText(e)); setBusy(""); }
  };
  const retry = async () => {
    if (busy) return;
    setBusy("retry");
    try {
      await act.retry(item.id);
      onSettled?.(item.task != null ? `任务 #${item.task} 已重新派给 ${item.who}` : `已让 ${item.who} 接着做`, "");
    } catch (e) { setError(errorText(e)); setBusy(""); }
  };
  const failed = item.kind === "failed";
  return (
    <div data-need-key={item.key} className={`ask in ${failed ? "failed" : ""}`}>
      {item.key === SECRETARY ? <SecHead lg /> : <Tile provider={provider} lg />}
      <div className="qq" onClick={here ? undefined : () => act.pick(item.key)} data-tip={here ? undefined : "打开它的对话"}>
        <div className="who">{here ? "" : `${item.who} ${failed ? "· " : ""}`}{failed ? (item.task != null ? "任务被打断了" : item.cut ? "这一轮被打断了" : "这一轮出错了") : "请示你"} · <span className="num">{clock(item.ts)}</span></div>
        {!(here && said === item.text) && (
          <div className={`q1 ${open ? "open" : ""}`} onClick={(e) => { if (item.text.length > 120) { e.stopPropagation(); setOpen(!open); } }}>{item.text}</div>
        )}
      </div>
      <div className="quick">
        {failed ? <>
          <button className="qr" disabled={!!busy} onClick={retry}>{item.task != null ? "重新派出去" : "让它接着做"}</button>
          <button className="qr ghost" onClick={() => act.dismiss(item.id)}>知道了</button>
        </> : <>
          {(item.options ?? []).map((o) => (
            <button key={o} className={`qr ${busy === o ? "picked" : ""}`} disabled={!!busy} onClick={() => answer(o)}>{o}</button>
          ))}
          <button className="qr ghost" onClick={() => setWriting(!writing)}>{item.options?.length ? "自己写…" : "回复…"}</button>
          {!item.options?.length && <button className="qr ghost" onClick={() => act.dismiss(item.id)}>知道了</button>}
        </>}
      </div>
      {writing && !failed && (
        <div className="reply">
          <input autoFocus value={text} placeholder={`答复 ${item.who}，回车发送`} onChange={(e) => setText(e.target.value)}
                 onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) answer(text); else if (e.key === "Escape") setWriting(false); }} />
          <button className="btn pri" disabled={!text.trim() || !!busy} onClick={() => answer(text)}>发送</button>
        </div>
      )}
      {error && <div className="reply" style={{ color: "rgb(var(--red))", fontSize: 12.5 }}>{error}</div>}
    </div>
  );
});

/** Everything that waits for you, oldest first; what you just settled stays a moment as one quiet line. */
export function NeedList({ only, said, hideEmpty }: { only?: string; said?: string; hideEmpty?: boolean }) {
  const approvals = useStore((s) => (only ? s.approvals.filter((a) => a.info.session_key === only) : s.approvals), shallow);
  const attention = useStore((s) => (only ? s.attention.filter((a) => a.key === only) : s.attention), shallow);
  const labels = useStore((s) => Object.fromEntries(approvals.map((a) => [a.id, s.sessions[a.info.session_key]?.label ?? a.info.session_key])), shallow);
  const [done, setDone] = useState<{ id: string; ok: boolean; text: string; cmd: string }[]>([]);
  const settled = (id: string, ok: boolean, text: string, cmd: string) => {  // one quiet line for a few seconds
    setDone((l) => [...l.filter((x) => x.id !== id), { id, ok, text, cmd }]);
    setTimeout(() => setDone((l) => l.filter((x) => x.id !== id)), 6000);
  };
  const decide = (a: Approval, ok: boolean) => {
    act.decide(a.id, ok);
    settled(a.id, ok, ok ? `已批准，${labels[a.id]} 继续执行` : `已拒绝，${labels[a.id]} 会换个做法`, a.info.command.split("\n")[0].slice(0, 60));
  };
  if (!approvals.length && !attention.length && !done.length) return only || hideEmpty ? null : <div className="alldone">没有等你的事。有人请示、要批准命令或者出了错，会出现在这里。</div>;
  return (
    <div className="need">
      {done.map((d) => <div className="resolved" key={d.id}><span className="ck">{d.ok ? <I.check /> : <I.x />}</span>{d.text}{d.cmd && <code>{d.cmd}</code>}</div>)}
      {approvals.map((a) => <ApprovalCard key={a.id} a={a} who={labels[a.id]} here={!!only} onDecide={(ok) => decide(a, ok)} />)}
      {attention.map((item) => <AttentionCard key={item.id} item={item} here={!!only} said={said} onSettled={(text, detail) => settled(item.id, true, text, detail)} />)}
    </div>
  );
}

function reviewLabel(reviews: Task[]) {
  return reviews.every((t) => t.by?.endsWith(":pi")) ? `${reviews.length} 项等 PI 验收` : `${reviews.length} 项待验收`;
}

function showNeed(key?: string) {
  const card = key && Array.from(document.querySelectorAll<HTMLElement>(".page [data-need-key]")).find((el) => el.dataset.needKey === key);
  (card || document.getElementById("need"))?.scrollIntoView({ behavior: "smooth", block: "center" });
}

const LabCard = memo(function LabCard({ lab, dragging, handlers }: { lab: Lab; dragging: boolean; handlers: React.HTMLAttributes<HTMLDivElement> }) {
  // one line for the whole lab: whoever is at work (a worker before the PI), else that it is quiet
  const line = useStore((s) => {
    const busy = lab.roles.filter((r) => moodOf(s, r.key, r.state) === "work");
    const w = busy.find((r) => r.kind !== "pi") ?? busy[0];
    return { key: w?.key ?? "", title: w?.title ?? "", act: w ? s.turns[w.key]?.activity ?? (w.state === "external" ? "终端里在用" : "在干活") : "",
             since: w ? s.turns[w.key]?.started ?? null : null,
             waiting: lab.roles.find((r) => moodOf(s, r.key, r.state) === "wait")?.key };
  }, shallow);
  const question = useStore((s) => s.attention.find((a) => a.lab === lab.id && a.kind === "question"));
  const tasks = useStore((s) => s.labTasks[lab.id]);
  const total = tasks?.filter((t) => !isHistory(t)).length ?? 0, finished = tasks?.filter((t) => boardStatus(t) === "done").length ?? 0;
  const review = tasks?.filter((t) => boardStatus(t) === "review") ?? [];
  const unverified = tasks?.filter((t) => t.unverified).length ?? 0;
  const pending = tasks?.filter(isOpen).length ?? lab.open_tasks;
  const interrupted = tasks?.filter((t) => t.interrupted).length ?? 0;
  const status = question ? "等待你的答复" : interrupted ? `${interrupted} 项任务中断` : line.waiting ? "需要你处理"
    : review.length ? reviewLabel(review) : unverified ? `${unverified} 项回执未核实` : pending ? `${pending} 项未完成` : !total ? "暂无任务"
    : total === finished ? "全部完成" : "暂无进行中的任务";
  const members = `${lab.roles.length} 位成员`;
  return (
    <div className={`lab ${dragging ? "dragging" : ""}`} draggable {...handlers} onClick={() => act.openLab(lab.id)}>
      <span className="grip" data-tip="拖动调整顺序"><I.grip /></span>
      <div className="lab-h">
        <b title={lab.name}>{lab.name}</b>
        {line.waiting ? <button className="lab-link" onClick={(e) => { e.stopPropagation(); showNeed(question?.key ?? line.waiting); }}>
          {question ? "查看请示" : "去处理"} →</button>
          : tasks?.length || pending ? <button className="lab-link" onClick={(e) => { e.stopPropagation(); act.openLab(lab.id, { review: !!review.length }); }}>
            查看任务 →</button> : <span className="member-count">{members}</span>}
      </div>
      {line.key && !line.waiting ? <div className="ln"><Glyph /><span className="what"><span style={{ color: "var(--t1)" }}>{line.title}</span>&nbsp;&nbsp;{line.act}</span><Timer since={line.since} /></div>
        : <div className="ln"><span className="what">{status}</span></div>}
      <div className="prog">
        {total > 0 ? <><span className="track"><i style={{ width: `${(finished / total) * 100}%` }} /></span><span className="num">已完成 {finished} / {total}</span></>
          : line.waiting || pending ? members : null}
      </div>
    </div>
  );
});

function Hero({ hasFlags }: { hasFlags: boolean }) {
  const sec = useStore((s) => s.sessions[SECRETARY]);
  const turn = useStore((s) => s.turns[SECRETARY]);
  const approvals = useStore((s) => s.approvals);
  const end = useStore((s) => s.turnEnd[SECRETARY]);
  const busyLabs = useStore((s) => s.labs.filter((l) => l.kind !== "robot" && l.roles.some((r) => r.state !== "idle")).length);
  const labCount = useStore((s) => s.labs.filter((l) => l.kind !== "robot").length);
  const need = useStore(needCount);
  const questions = useStore((s) => s.attention.filter((a) => a.kind === "question").length);
  const reviews = useStore((s) => s.labs.filter((l) => l.kind !== "robot")
    .flatMap((l) => s.labTasks[l.id]?.filter((t) => boardStatus(t) === "review") ?? []), shallow);
  const look = useSecretaryState(sec, turn?.phase ?? null, approvals, end);
  const [preview, setPreview] = useState(false);
  const h = new Date().getHours();
  const hello = h < 5 ? "夜深了" : h < 11 ? "早上好" : h < 13 ? "中午好" : h < 18 ? "下午好" : "晚上好";
  const working = sec && sec.state !== "idle";
  return (
    <div className="hero">
      <button className="stage" onClick={() => setPreview(true)} data-tip={`秘书 · ${STATE_LABEL[look]}（点开看她的 8 种状态）`}>
        <div className="glow" /><img className="fig" src={STATE_ART[look]} alt="秘书" draggable={false} />
      </button>
      <div>
        <h1 className="greet">{hello}，老板</h1>
        <div className="liveln">
          {need > 0 && <button className="needs-you" onClick={() => showNeed()}>
            {need === questions ? `${need} 条请示等你答复` : `${need} 件事需要你处理`}</button>}
          {!!reviews.length && <span>{reviewLabel(reviews)}</span>}
          {working ? <button className="live-sec" onClick={() => act.pick(SECRETARY)}>
            <Glyph /><span>秘书 · {turn?.activity ?? "思考中…"}</span><Timer since={turn?.started} className="num" /></button>
            : busyLabs ? <span>{busyLabs} 个实验室在干活</span>
            : !need && !reviews.length && (hasFlags ? "有任务需要核对，详见秘书简报" : labCount ? "暂时没有需要你处理的事" : "还没有实验室，可以让秘书帮你建一个")}
        </div>
      </div>
      {preview && (
        <Modal wide title="秘书形象预览" onClose={() => setPreview(false)}
               footer={<><span className="mr-auto text-[11.5px] text-muted">这里可以手动切换；平时秘书只随真实事件变化。{sec ? `她现在用的是 ${CORE_LABEL[CORE_OF[sec.provider]] ?? sec.provider}。` : ""}</span>
                         <Button onClick={() => setPreview(false)}>关闭</Button></>}>
          <AvatarPreview />
        </Modal>
      )}
    </div>
  );
}

/** One line to the secretary, written at headquarters: when it has gone, her conversation opens and the answer
 *  comes there. Files, commands and the model are in the conversation's own box. */
function Ask({ openSecretary }: { openSecretary: (text?: string) => Promise<void> }) {
  const id = useStore((s) => draftKey(s, SECRETARY));
  const draft = useStore((s) => s.drafts[id]);
  const text = draft?.text ?? "", files = draft?.files?.length ?? 0;
  const [busy, setBusy] = useState(false);
  const [fail, setFail] = useState("");
  const [focus, setFocus] = useState(false);
  const can = !!text.trim() && !busy && !files;
  const go = async () => {
    if (!can) return;
    setBusy(true);
    setFail("");
    try { await openSecretary(text.trim()); act.setDraft(id, "", text); } catch (e) { setFail(errorText(e)); setBusy(false); }
  };
  return (
    <div className="askbox">
      <div className={`composer ${focus ? "focus" : ""}`}>
        <SecHead />
        <textarea rows={1} value={text} placeholder="有事直接跟秘书说…" aria-label="给秘书发消息" disabled={busy}
               onFocus={() => setFocus(true)} onBlur={() => setFocus(false)}
               onChange={(e) => { act.setDraft(id, e.target.value); if (fail) setFail(""); }}
               onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); go(); } }} />
        <button className="askopen" disabled={busy} onClick={() => openSecretary()} data-tip="打开和秘书的对话">{files ? `在对话中发送 · ${files} 个附件` : "看对话"}</button>
        <button className={`send ${can ? "" : "dim"}`} disabled={!can} aria-label="发送" data-tip="发送 (Enter)" onClick={go}><I.send /></button>
      </div>
      {fail && <div className="askfail">没发出去：{fail}</div>}
    </div>
  );
}

export function HQ({ creating, setCreating, openSecretary }: {
  creating: boolean; setCreating: (v: boolean) => void; openSecretary: (text?: string) => Promise<void>;
}) {
  const labs = useStore((s) => s.labs);
  const catalog = useStore((s) => s.catalog);
  const resources = useStore((s) => s.resources);
  const need = useStore(needCount);
  // drag to reorder lab cards: the list rearranges while you drag, the order is saved on drop
  const [order, setOrder] = useState<string[] | null>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  const own = labs.filter((l) => l.kind !== "robot"); // robots' keepers show under 机器人
  const shown = order ? order.map((id) => own.find((l) => l.id === id)!).filter(Boolean) : own;
  const live = useRef({ order, dragging });
  live.current = { order, dragging };
  const moveTo = (over: string) => {
    const { dragging: d } = live.current;
    if (!d || d === over) return;
    const ids = shown.map((l) => l.id).filter((id) => id !== d);
    ids.splice(ids.indexOf(over), 0, d);
    setOrder(ids);
  };
  const drop = () => {
    const { order: o } = live.current;
    if (o) { act.reorderLabs(o); api.labOrder(o).catch(() => {}); }
    setOrder(null);
    setDragging(null);
  };
  // the cards say how far each lab's tasks are: read the boards once, events keep them current afterwards
  const boards = useStore((s) => s.labTasks);
  const hasFlags = own.some((lab) => boards[lab.id]?.some((t) => flagged(t)));
  const asked = useRef(new Set<string>());
  useEffect(() => {
    for (const l of labs) {
      if (l.kind === "robot" || boards[l.id] || asked.current.has(l.id)) continue;
      asked.current.add(l.id);
      act.loadTasks(l.id).catch(() => {}).finally(() => asked.current.delete(l.id));
    }
  }, [labs, boards]);
  return (
    <>
      <Hero hasFlags={hasFlags} />
      <Ask openSecretary={openSecretary} />
      <div id="need">
        {(!hasFlags || need > 0) && <div className="h3"><b>需要你</b>{need > 0 && <span className="cnt num">{need}</span>}</div>}
        <NeedList hideEmpty={hasFlags} />
      </div>
      <SecretaryBrief labs={own} boards={boards} />
      <div className="h3"><b>实验室</b></div>
      <div className="labs">
        {shown.map((l) => (
          <LabCard key={l.id} lab={l} dragging={dragging === l.id} handlers={{
            onDragStart: (e) => { setDragging(l.id); setOrder(own.map((x) => x.id)); e.dataTransfer.effectAllowed = "move"; },
            onDragEnter: () => moveTo(l.id),
            onDragOver: (e) => e.preventDefault(),
            onDrop: (e) => { e.preventDefault(); drop(); },
            onDragEnd: drop,
          }} />
        ))}
        <div className="lab newlab" onClick={() => setCreating(true)}><div><I.plus />新建实验室</div></div>
      </div>
      {creating && <CreateLabModal catalog={catalog} onClose={() => setCreating(false)}
                                   onCreated={(l) => { setCreating(false); act.openLab(l.id); }} />}
      <div id="equipment" className="legacy">
        <RobotsSection resources={resources} labs={labs} catalog={catalog} onOpenLab={(id) => act.openLab(id)} />
        <ResourcesSection resources={resources} />
      </div>
    </>
  );
}
