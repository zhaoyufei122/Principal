import { useEffect, type ReactNode } from "react";
import type { Catalog } from "../types";
import { XIcon } from "./icons";

export function Modal({ title, onClose, children, footer }: { title: string; onClose: () => void; children: ReactNode; footer: ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-6" onMouseDown={onClose}>
      <div className="w-full max-w-[520px] rounded-2xl bg-panel shadow-2xl ring-1 ring-line" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 pb-1 pt-4">
          <h3 className="text-[15px] font-semibold">{title}</h3>
          <button onClick={onClose} className="rounded-md p-1 text-muted hover:bg-sunken hover:text-ink"><XIcon /></button>
        </div>
        <div className="max-h-[70vh] space-y-4 overflow-y-auto px-5 py-3">{children}</div>
        <div className="flex justify-end gap-2 border-t border-line px-5 py-3">{footer}</div>
      </div>
    </div>
  );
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
    primary: "bg-accent text-white hover:brightness-105",
    danger: "text-critical ring-1 ring-critical/40 hover:bg-critical/10",
  }[kind];
  return <button {...p} className={`rounded-lg px-3.5 py-1.5 text-[12.5px] font-medium disabled:opacity-50 ${cls} ${p.className ?? ""}`} />;
}

export type Brain = { provider: string; model: string; effort: string };

/** Provider + model + effort pickers. Changing provider picks that provider's first model. */
export function BrainPicker({ catalog, value, onChange, lockProvider = false, compact = false }: {
  catalog: Catalog; value: Brain; onChange: (b: Brain) => void; lockProvider?: boolean; compact?: boolean;
}) {
  // compact: borderless chips that sit inside the chat input, like the desktop apps' model picker
  const cls = compact
    ? "cursor-pointer rounded-md bg-transparent px-1.5 py-0.5 text-[11.5px] text-ink2 outline-none hover:bg-panel"
    : selectCls;
  const prov = catalog[value.provider];
  const model = prov?.models.find((m) => m.id === value.model);
  const efforts = model?.efforts?.length ? model.efforts : prov?.efforts ?? [];
  return (
    <div className={`flex flex-wrap items-center ${compact ? "gap-0.5" : "gap-1.5"}`}>
      {!lockProvider && (
        <select className={cls} value={value.provider} title="厂商"
                onChange={(e) => {
                  const p = catalog[e.target.value];
                  const m = p?.models[0];
                  const eff = m?.efforts?.includes(value.effort) || p?.efforts.includes(value.effort) ? value.effort : "high";
                  onChange({ provider: e.target.value, model: m?.id ?? "", effort: eff });
                }}>
          {Object.entries(catalog).map(([id, p]) => <option key={id} value={id}>{p.name}</option>)}
        </select>
      )}
      <select className={cls} value={value.model} title="模型" onChange={(e) => onChange({ ...value, model: e.target.value })}>
        {prov?.models.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        {!model && <option value={value.model}>{value.model}</option>}
      </select>
      <select className={cls} value={value.effort} title="effort" onChange={(e) => onChange({ ...value, effort: e.target.value })}>
        {efforts.map((x) => <option key={x} value={x}>{x}</option>)}
        {!efforts.includes(value.effort) && <option value={value.effort}>{value.effort}</option>}
      </select>
    </div>
  );
}
