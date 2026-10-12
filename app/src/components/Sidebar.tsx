import { useEffect, useState } from "react";
import logo from "../assets/logo.png";
import type { Account, UsageWindow } from "../types";
import { ago, PROVIDER_ICON, resetText } from "../util";
import { AlertIcon, AutoIcon, MoonIcon, RefreshIcon, SunIcon, GearIcon } from "./icons";
import type { Theme } from "../theme";

export function ProviderIcon({ provider, size = "md" }: { provider: string; size?: "sm" | "md" | "lg" }) {
  const box = { sm: "h-6 w-6 rounded-md", md: "h-8 w-8 rounded-[10px]", lg: "h-11 w-11 rounded-xl" }[size];
  const img = { sm: "h-3.5 w-3.5", md: "h-[18px] w-[18px]", lg: "h-6 w-6" }[size];
  const src = PROVIDER_ICON[provider];
  return (
    // White tile in both themes: some vendor marks are black-on-transparent.
    <div className={`${box} grid shrink-0 place-items-center border border-black/5 bg-white shadow-sm`}>
      {src ? <img src={src} className={`${img} object-contain`} alt="" /> : <span className="text-xs font-semibold text-neutral-700">{provider[0]?.toUpperCase()}</span>}
    </div>
  );
}

/** Remaining quota as a fill; severity is carried by fill color plus an icon and words, never color alone. */
function Meter({ w }: { w: UsageWindow }) {
  const left = Math.max(0, Math.min(100, 100 - w.used_pct));
  const out = left <= 0;
  const low = !out && left <= 20;
  const reset = resetText(w.resets_at);
  const fill = out ? "bg-critical" : low ? "bg-serious" : "bg-accent";
  const track = out ? "bg-critical/15" : low ? "bg-serious/15" : "bg-accent-soft";
  const right = w.detail ? `已用 ${w.detail}` : out ? "已用完" : `剩 ${left}%`;
  return (
    <div>
      <div className="flex items-center justify-between gap-2 text-[11.5px] leading-4">
        <span className="truncate text-ink2">{w.label}</span>
        <span className="flex shrink-0 items-center gap-1 tabular-nums text-ink2">
          {(low || out) && <AlertIcon className={`h-3 w-3 ${out ? "text-critical" : "text-serious"}`} />}
          {right}
        </span>
      </div>
      <div className={`mt-1 h-1.5 overflow-hidden rounded-full ${track}`}>
        <div className={`h-full rounded-full ${fill} transition-[width] duration-500`} style={{ width: `${left}%` }} />
      </div>
      {reset && <div className={`mt-1 text-[10.5px] leading-3 ${out ? "text-ink2" : "text-muted"}`}>{reset}</div>}
    </div>
  );
}

function AccountCard({ a }: { a: Account }) {
  const stale = a.status !== "ok";
  return (
    <div className="rounded-xl px-3 py-3 transition-colors hover:bg-sunken/70">
      <div className="flex items-center gap-2.5">
        <ProviderIcon provider={a.provider} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="shrink-0 text-[13.5px] font-medium">{a.name}</span>
            {a.plan && (
              <span className="truncate rounded-md bg-panel px-1.5 py-px text-[10.5px] font-medium text-ink2 ring-1 ring-line">
                {a.plan}
              </span>
            )}
          </div>
        </div>
        <span title={stale ? a.note ?? "" : "正常"}
              className={`h-2 w-2 shrink-0 rounded-full ${stale ? "bg-muted/50" : "bg-good"}`} />
      </div>

      {a.windows.length > 0 && (
        <div className={`mt-2.5 space-y-2 ${stale ? "opacity-60" : ""}`}>
          {a.windows.map((w) => <Meter key={w.label} w={w} />)}
        </div>
      )}
      {a.balance && (
        <div className="mt-2.5 flex items-baseline justify-between">
          <span className="text-[11.5px] text-ink2">{a.balance.label ?? "余额"}</span>
          <span className="text-[15px] font-semibold">
            {a.balance.currency === "CNY" ? "¥" : ""}{a.balance.amount.toFixed(2)}
            {a.balance.total ? <span className="ml-1 text-[11px] font-normal text-muted">/ ¥{a.balance.total.toFixed(2)}</span> : null}
          </span>
        </div>
      )}
      {(a.note || stale) && <div className="mt-2 text-[10.5px] leading-4 text-muted">{a.note}</div>}
    </div>
  );
}

export const THEMES: { id: Theme; label: string; Icon: (p: { className?: string }) => JSX.Element }[] = [
  { id: "light", label: "浅色", Icon: SunIcon },
  { id: "dark", label: "深色", Icon: MoonIcon },
  { id: "system", label: "跟随系统", Icon: AutoIcon },
];

export function Sidebar(props: {
  accounts: Account[]; refreshing: boolean; onRefresh: () => void; theme: Theme; setTheme: (t: Theme) => void;
  onSettings: () => void; footer?: React.ReactNode;
}) {
  const newest = Math.max(0, ...props.accounts.map((a) => a.updated_at ?? 0));
  const [, tick] = useState(0); // "1 小时 18 分后重置" moves on between refreshes
  useEffect(() => { const t = setInterval(() => tick((n) => n + 1), 60_000); return () => clearInterval(t); }, []);
  return (
    <aside className="flex min-h-0 flex-1 flex-col bg-panel">
      <header className="drag flex h-16 shrink-0 items-center gap-2.5 px-5">
        <img src={logo} className="h-8 w-8" alt="" />
        <div className="leading-tight">
          <div className="text-[15px] font-semibold tracking-tight">Principal</div>
          <div className="text-[10.5px] text-muted">One principal. Many agents.</div>
        </div>
      </header>

      <div className="flex shrink-0 items-center justify-between px-5 pb-2 pt-1">
        <span className="text-[11px] font-medium tracking-wider text-muted">员工 · {props.accounts.length}</span>
        <button onClick={props.onRefresh} disabled={props.refreshing} title="刷新额度"
                className="rounded-md p-1 text-muted hover:bg-sunken hover:text-ink disabled:opacity-60">
          <RefreshIcon className={`h-3.5 w-3.5 ${props.refreshing ? "animate-spin" : ""}`} />
        </button>
      </div>

      <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 pb-3">
        {props.accounts.length === 0 && <div className="px-2 py-6 text-center text-xs text-muted">正在读取本机账号…</div>}
        {props.accounts.map((a) => <AccountCard key={a.id} a={a} />)}
        {newest > 0 && <div className="pt-1 text-center text-[10.5px] text-muted">{ago(newest)}</div>}
      </div>

      <footer className="flex shrink-0 items-center gap-1 px-4 py-2.5">
        <button onClick={props.onSettings} title="设置" className="rounded-md p-1.5 text-muted hover:bg-sunken hover:text-ink">
          <GearIcon className="h-4 w-4" />
        </button>
        {props.footer}
        <div className="flex-1" />
        <div className="flex rounded-lg bg-sunken p-0.5">
          {THEMES.map(({ id, label, Icon }) => (
            <button key={id} title={label} onClick={() => props.setTheme(id)}
                    className={`rounded-md p-1.5 ${props.theme === id ? "bg-panel text-ink shadow-sm" : "text-muted hover:text-ink"}`}>
              <Icon className="h-3.5 w-3.5" />
            </button>
          ))}
        </div>
      </footer>
    </aside>
  );
}
