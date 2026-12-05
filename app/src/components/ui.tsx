import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { PROVIDER_ICON } from "../util";
import type { Catalog } from "../types";
import { XIcon } from "./icons";

export function Modal({ title, onClose, children, footer, wide = false }: { title: string; onClose: () => void; children: ReactNode; footer: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  // on the page itself, not inside the glass column that opened it (a backdrop-filter keeps "fixed" children in)
  return createPortal(
    <div className="scrim p-6" style={{ zIndex: 50 }} onMouseDown={onClose}>
      <div className={`w-full ${wide ? "max-w-[900px]" : "max-w-[520px]"} rounded-[20px] bg-pop/95 shadow-2xl ring-1 ring-line`}
           style={{ animation: "rise .3s var(--ease) both" }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 pb-1 pt-4">
          <h3 className="text-[15px] font-semibold">{title}</h3>
          <button onClick={onClose} className="rounded-md p-1 text-muted hover:bg-sunken hover:text-ink"><XIcon /></button>
        </div>
        <div className="max-h-[70vh] space-y-4 overflow-y-auto px-5 py-3">{children}</div>
        <div className="flex justify-end gap-2 border-t border-line px-5 py-3">{footer}</div>
      </div>
    </div>, document.body);
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block">
      <div className="mb-1.5 text-[12px] font-medium text-ink2">{label}</div>
      {children}
      {hint && <div className="mt-1 text-[11px] text-muted">{hint}</div>}
    </label>
  );
}

export const inputCls =
  "w-full rounded-lg bg-sunken px-3 py-2 text-[13px] text-ink outline-none ring-1 ring-line placeholder:text-muted focus:ring-accent";
export const selectCls =
  "rounded-lg bg-sunken px-2 py-1 text-[12px] text-ink outline-none ring-1 ring-line focus:ring-accent";

export function Button({ kind = "plain", ...p }: { kind?: "plain" | "primary" | "danger" } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  const cls = {
    plain: "text-ink2 ring-1 ring-line hover:bg-sunken",
    primary: "bg-accent/20 text-accent hover:bg-accent/30",
    danger: "text-critical ring-1 ring-critical/40 hover:bg-critical/10",
  }[kind];
  return <button {...p} className={`rounded-lg px-3.5 py-1.5 text-[12.5px] font-medium disabled:opacity-50 ${cls} ${p.className ?? ""}`} />;
}

export type Brain = { provider: string; model: string; effort: string };

export type Opt = { value: string; label: string; hint?: string; group?: string; icon?: string };

/** Rounded dropdown (native <select> popups are drawn by the system and look out of place). */
export function Select({ value, options, onChange, compact = false, up = false, title, className = "", buttonClass }: {
  value: string; options: Opt[]; onChange: (v: string) => void; compact?: boolean; up?: boolean;
  title?: string; className?: string; buttonClass?: string;
}) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<React.CSSProperties>({});
  const btnRef = useRef<HTMLButtonElement>(null);
  const toggle = () => {
    // fixed position from the button, so scrolling containers (dialogs, panels) never clip the list
    const r = btnRef.current?.getBoundingClientRect();
    if (r) {
      const upward = up || r.bottom + 300 > window.innerHeight;
      setPos({ position: "fixed", left: Math.min(r.left, window.innerWidth - 310), minWidth: r.width,
               ...(upward ? { bottom: window.innerHeight - r.top + 6 } : { top: r.bottom + 6 }) });
    }
    setOpen(!open);
  };
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  const cur = options.find((o) => o.value === value);
  const groups = [...new Set(options.map((o) => o.group ?? ""))];
  const btn = buttonClass ?? (compact
    ? "rounded-md px-1.5 py-0.5 text-[11.5px] text-ink2 hover:bg-panel hover:text-ink"
    : "rounded-lg bg-sunken px-2.5 py-1 text-[12px] text-ink ring-1 ring-line hover:ring-accent/50");
  return (
    <div className={`relative ${className}`}>
      <button ref={btnRef} type="button" title={title} onClick={toggle}
              className={`flex max-w-full items-center gap-1 truncate ${btn} ${open ? "ring-accent/60" : ""}`}>
        {cur?.icon && <img src={cur.icon} className="h-3.5 w-3.5 shrink-0" alt="" />}
        <span className="truncate">{cur?.label ?? value}</span>
        <svg viewBox="0 0 12 12" className={`h-2.5 w-2.5 shrink-0 opacity-60 transition-transform ${open ? "rotate-180" : ""}`}>
          <path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      {open && (
        <>
          {/* preventDefault: inside a <label> (form fields), a click on empty space is passed on to the label's
              first button, which is this one, and would open the list again right after closing it */}
          <div className="fixed inset-0 z-40" onMouseDown={(e) => e.preventDefault()} onClick={(e) => { e.preventDefault(); setOpen(false); }} />
          <div style={pos} onClick={(e) => e.preventDefault()}
               className="z-50 max-h-72 w-max max-w-[300px] overflow-y-auto rounded-xl bg-pop p-1 shadow-2xl ring-1 ring-line">
            {groups.map((g) => (
              <div key={g}>
                {g && <div className="px-2.5 pb-0.5 pt-1.5 text-[10.5px] font-medium text-muted">{g}</div>}
                {options.filter((o) => (o.group ?? "") === g).map((o) => (
                  <button key={o.value} type="button" onClick={() => { setOpen(false); if (o.value !== value) onChange(o.value); }}
                          className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12.5px] hover:bg-sunken ${o.value === value ? "font-medium text-ink" : "text-ink2"}`}>
                    {o.icon && <img src={o.icon} className="h-4 w-4 shrink-0" alt="" />}
                    <span className="min-w-0 flex-1">
                      <span className="block truncate">{o.label}</span>
                      {o.hint && <span className="block truncate text-[10.5px] font-normal text-muted">{o.hint}</span>}
                    </span>
                    {o.value === value && <svg viewBox="0 0 12 12" className="h-3 w-3 shrink-0 text-accent"><path d="M2.5 6.5 5 9l4.5-6" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>}
                  </button>
                ))}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

/** Nearest effort a model supports: the same one, else the closest by rank. */
export function fitEffort(effort: string, allowed: string[]): string {
  if (!allowed.length || allowed.includes(effort)) return effort;
  const rank = ["low", "medium", "high", "xhigh", "max", "ultra"];
  const want = rank.indexOf(effort);
  return [...allowed].sort((a, b) => Math.abs(rank.indexOf(a) - want) - Math.abs(rank.indexOf(b) - want))[0];
}

/** Provider + model + effort pickers. Changing provider picks that provider's first model. */
export function BrainPicker({ catalog, value, onChange, lockProvider = false, compact = false, up = false }: {
  catalog: Catalog; value: Brain; onChange: (b: Brain) => void; lockProvider?: boolean; compact?: boolean; up?: boolean;
}) {
  const prov = catalog[value.provider];
  const effortsOf = (pid: string, mid: string) => {
    const p = catalog[pid];
    const m = p?.models.find((x) => x.id === mid);
    return m?.efforts?.length ? m.efforts : p?.efforts ?? [];
  };
  const efforts = effortsOf(value.provider, value.model);
  const models: Opt[] = (prov?.models ?? []).map((m) => ({ value: m.id, label: m.name }));
  if (!models.some((m) => m.value === value.model)) models.push({ value: value.model, label: value.model });
  return (
    <div className={`flex flex-wrap items-center ${compact ? "gap-0.5" : "gap-1.5"}`}>
      {!lockProvider && (
        <Select compact={compact} up={up} title="厂商" value={value.provider}
                options={Object.entries(catalog).map(([id, p]) => ({ value: id, label: p.name, icon: PROVIDER_ICON[p.icon] }))}
                onChange={(pid) => {
                  const m = catalog[pid]?.models[0];
                  onChange({ provider: pid, model: m?.id ?? "", effort: fitEffort(value.effort, effortsOf(pid, m?.id ?? "")) });
                }} />
      )}
      <Select compact={compact} up={up} title="模型" value={value.model} options={models}
              onChange={(mid) => onChange({ ...value, model: mid, effort: fitEffort(value.effort, effortsOf(value.provider, mid)) })} />
      <Select compact={compact} up={up} title="effort" value={value.effort}
              options={(efforts.includes(value.effort) ? efforts : [...efforts, value.effort]).map((x) => ({ value: x, label: x }))}
              onChange={(e) => onChange({ ...value, effort: e })} />
    </div>
  );
}

/** Moving a conversation to another vendor starts a new session; offer a handoff summary first. */
export function SwitchModal({ who, from, to, catalog, onClose, onConfirm }: {
  who: string; from: Brain; to: Brain; catalog: Catalog; onClose: () => void; onConfirm: (handoff: boolean) => Promise<void>;
}) {
  const [handoff, setHandoff] = useState(true);
  const [busy, setBusy] = useState(false);
  const name = (b: Brain) => `${catalog[b.provider]?.name ?? b.provider} · ${catalog[b.provider]?.models.find((m) => m.id === b.model)?.name ?? b.model}`;
  return (
    <Modal title={`把${who}换成 ${name(to)}？`} onClose={busy ? () => {} : onClose}
           footer={<><Button onClick={onClose} disabled={busy}>取消</Button>
             <Button kind="primary" disabled={busy} onClick={async () => { setBusy(true); try { await onConfirm(handoff); } finally { setBusy(false); } }}>
               {busy ? (handoff ? "交接中…" : "切换中…") : "切换"}</Button></>}>
      <p className="text-[12.5px] leading-6 text-ink2">
        现在是 {name(from)}。换厂商会开一个<b className="font-medium text-ink">新会话</b>：新的一位看不到之前的对话，之前的历史仍然保留，随时可以翻看。
      </p>
      <label className="flex cursor-pointer items-start gap-2.5 rounded-xl bg-sunken px-3 py-2.5 ring-1 ring-line">
        <input type="checkbox" checked={handoff} onChange={(e) => setHandoff(e.target.checked)} className="mt-1 accent-[rgb(var(--accent))]" />
        <span className="text-[12.5px] leading-5">
          <span className="font-medium">先让现在的这位写一份交接摘要</span>
          <span className="block text-muted">正在做的事、待办、你的偏好，都会交给新的一位。要多跑一轮，可能要等一会儿。</span>
        </span>
      </label>
    </Modal>
  );
}
