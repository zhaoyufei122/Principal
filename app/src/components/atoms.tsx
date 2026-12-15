/** The small pieces every column is built from (their look is in src/j.css): icons, the provider tile, the
 *  secretary's head, the turning ✻ of someone at work, a running timer. */
import { memo, useEffect, useRef, useSyncExternalStore, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { PROVIDER_ICON, VENDOR_ICON } from "../util";
import { STATE_ART } from "./SecretaryAvatar";
import type { SecState } from "../secretary";

// ---------------------------------------------------------------- icons (1.5 px line, 16 px)
const sv = (d: ReactNode, width?: number) => function Icon({ className = "" }: { className?: string }) {
  return <svg className={`i ${className}`} viewBox="0 0 24 24" style={width ? { strokeWidth: width } : undefined} aria-hidden="true">{d}</svg>;
};
const dot = (cx: number, cy: number, r = 1) => <circle cx={cx} cy={cy} r={r} fill="currentColor" />;
export const I = {
  search: sv(<><circle cx="11" cy="11" r="6.5" /><path d="m20 20-4.2-4.2" /></>),
  plus: sv(<path d="M12 5v14M5 12h14" />),
  chev: sv(<path d="m6 9 6 6 6-6" />),
  back: sv(<path d="M19 12H5m6-6-6 6 6 6" />),
  lock: sv(<><rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></>),
  pen: sv(<><path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4Z" /><path d="m14 6 4 4" /></>),
  clip: sv(<path d="m21 11.5-8.6 8.6a5.5 5.5 0 0 1-7.8-7.8l8.6-8.6a3.7 3.7 0 0 1 5.2 5.2l-8.6 8.6a1.8 1.8 0 0 1-2.6-2.6l7.9-7.9" />),
  send: sv(<path d="M12 19V5m-6 6 6-6 6 6" />, 2),
  stop: sv(<rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" />),
  more: sv(<>{dot(5, 12)}{dot(12, 12)}{dot(19, 12)}</>),
  gear: sv(<><circle cx="12" cy="12" r="3" /><path d="M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M5.5 18.5l1.7-1.7M16.8 7.2l1.7-1.7" /><circle cx="12" cy="12" r="6.8" /></>),
  msg: sv(<path d="M20 15a2 2 0 0 1-2 2H8l-4 4V5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2z" />),
  sun: sv(<><circle cx="12" cy="12" r="4" /><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4" /></>),
  moon: sv(<path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10Z" />),
  auto: sv(<><circle cx="12" cy="12" r="8" /><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor" /></>),
  refresh: sv(<path d="M20 11a8 8 0 0 0-14.8-4M4 4v4h4M4 13a8 8 0 0 0 14.8 4M20 20v-4h-4" />),
  robot: sv(<><rect x="5" y="8" width="14" height="10" rx="3" /><path d="M12 4v4M9.5 13h.01M14.5 13h.01M3 12v3M21 12v3" /></>),
  server: sv(<><rect x="4" y="4" width="16" height="7" rx="2" /><rect x="4" y="13" width="16" height="7" rx="2" /><path d="M8 7.5h.01M8 16.5h.01" /></>),
  check: sv(<path d="m5 12.5 4.5 4.5L19 7.5" />, 2.2),
  x: sv(<path d="M6 6l12 12M18 6 6 18" />),
  grip: sv(<>{dot(9, 6, 0.9)}{dot(15, 6, 0.9)}{dot(9, 12, 0.9)}{dot(15, 12, 0.9)}{dot(9, 18, 0.9)}{dot(15, 18, 0.9)}</>),
  phone: sv(<><rect x="7" y="3" width="10" height="18" rx="2.5" /><path d="M11 18h2" /></>),
  desk: sv(<><rect x="3" y="4" width="18" height="12" rx="2" /><path d="M8 20h8M12 16v4" /></>),
  term: sv(<><rect x="3" y="4.5" width="18" height="15" rx="2.5" /><path d="m7.5 10 3 2.5-3 2.5M13 15h4" /></>),
  shield: sv(<path d="M12 3 5 6v5c0 4.5 3 8.2 7 10 4-1.8 7-5.5 7-10V6z" />),
  panel: sv(<><rect x="3.5" y="4.5" width="17" height="15" rx="2.5" /><path d="M9.5 4.5v15" /></>),
  undo: sv(<><path d="M9 14 4 9l5-5" /><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11" /></>),
  min: sv(<path d="M5 12h14" />),
  max: sv(<rect x="5.5" y="5.5" width="13" height="13" rx="1.5" />),
  plug: sv(<path d="M9 7V3M15 7V3M6 7h12v4a6 6 0 0 1-12 0zM12 17v4" />),
  copy: sv(<><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V6a2 2 0 0 1 2-2h9" /></>),
  file: sv(<><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" /><path d="M14 3v5h5" /></>),
  alert: sv(<><path d="M12 4 3 19h18z" /><path d="M12 10v4M12 16.5h.01" /></>),
  trash: sv(<path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13M10 11v5M14 11v5" />),
  swap: sv(<path d="M7 4 3 8l4 4M3 8h13a4 4 0 0 1 4 4M17 20l4-4-4-4M21 16H8a4 4 0 0 1-4-4" />),
  history: sv(<><path d="M4 12a8 8 0 1 0 2.4-5.7L4 8.5" /><path d="M4 4v4.5h4.5M12 8v4.5l3 1.5" /></>),
  folder: sv(<path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />),
  play: sv(<path d="M8 5.5v13l10-6.5z" />),
  pause: sv(<path d="M8 5v14M16 5v14" />, 2.6),
  home: sv(<><path d="m4 11 8-7 8 7" /><path d="M6 9.5V19a1 1 0 0 0 1 1h3.5v-5h3v5H17a1 1 0 0 0 1-1V9.5" /></>),
  eye: sv(<><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z" /><circle cx="12" cy="12" r="2.6" /></>),
  globe: sv(<><circle cx="12" cy="12" r="8.5" /><path d="M3.5 12h17M12 3.5c2.6 2.6 2.6 14.4 0 17M12 3.5c-2.6 2.6-2.6 14.4 0 17" /></>),
  branch: sv(<><circle cx="6.5" cy="6" r="2" /><circle cx="6.5" cy="18" r="2" /><circle cx="17.5" cy="9" r="2" /><path d="M6.5 8v8M17.5 11c0 3.5-11 1.5-11 5" /></>),
  tool: sv(<path d="M14.5 6.5a4 4 0 0 0-5.2 5.2L4 17v3h3l5.3-5.3a4 4 0 0 0 5.2-5.2L15 12l-3-3z" />),
  prompt: sv(<path d="m6 8 4 4-4 4M12.5 16H18" />, 1.8),
  spark: sv(<path d="M12 3.5v4M12 16.5v4M3.5 12h4M16.5 12h4M6 6l2.8 2.8M15.2 15.2 18 18M6 18l2.8-2.8M15.2 8.8 18 6" />),
};

// ---------------------------------------------------------------- people
/** The provider's mark on a white tile: who (which model family) a role runs on. `provider` is the adapter's name. */
export const Tile = memo(function Tile({ provider, lg, className = "" }: { provider: string; lg?: boolean; className?: string }) {
  const src = PROVIDER_ICON[VENDOR_ICON[provider] ?? provider];
  return <span className={`tile ${lg ? "lg" : ""} ${className}`}>{src && <img src={src} alt="" draggable={false} />}</span>;
});

/** The secretary's face, cut from the picture of the state she is in. */
export const SecHead = memo(function SecHead({ state = "idle", lg }: { state?: SecState; lg?: boolean }) {
  return <span className={`head ${lg ? "lg" : ""}`}><img src={STATE_ART[state]} alt="" draggable={false} /></span>;
});

// ---------------------------------------------------------------- at work
// One clock for every spinner and timer on screen: they tick together, and one interval runs instead of dozens.
const FRAMES = ["·", "✢", "✳", "✶", "✻", "✽", "✻", "✶", "✳", "✢"];
let frame = 0, second = Math.floor(Date.now() / 1000);
const tickers = new Set<() => void>();
let clock: ReturnType<typeof setInterval> | null = null;
const still = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
function listen(f: () => void) {
  tickers.add(f);
  if (!clock) {
    clock = setInterval(() => {
      frame = (frame + 1) % FRAMES.length;
      second = Math.floor(Date.now() / 1000);
      tickers.forEach((t) => t());
    }, 120);
  }
  return () => {
    tickers.delete(f);
    if (!tickers.size && clock) { clearInterval(clock); clock = null; }
  };
}
const useFrame = () => useSyncExternalStore(listen, () => (still() ? 4 : frame));
/** The current time in whole seconds, re-rendering once a second while mounted. */
export const useNow = () => useSyncExternalStore(listen, () => second);

/** ✻ turning: this one is working. */
export function Glyph() {
  return <i className="glyph spinning">{FRAMES[useFrame()]}</i>;
}

/** 7s · 2:05 · 1:02:40 */
export function dur(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds)), pad = (n: number) => String(n).padStart(2, "0");
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}:${pad(s % 60)}`;
  return `${Math.floor(s / 3600)}:${pad(Math.floor((s % 3600) / 60))}:${pad(s % 60)}`;
}

/** Time since `since` (epoch seconds), ticking. */
export function Timer({ since, className = "tm" }: { since: number | null | undefined; className?: string }) {
  const now = useNow();
  return since ? <span className={`${className} num`}>{dur(now - since)}</span> : null;
}

/** Working: ✻ and how long; waiting for you: the amber dot; idle: nothing. */
export function StateTail({ mood, since }: { mood: "work" | "wait" | "idle"; since?: number | null }) {
  if (mood === "work") return <><Glyph /><Timer since={since} /></>;
  if (mood === "wait") return <i className="dot wait" />;
  return null;
}

/** A sliding highlight behind the chosen tab: put it inside the tab bar, and give the chosen button `.on`. */
export function TabMark({ className, dep }: { className: string; dep: unknown }) {
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const el = ref.current, on = el?.parentElement?.querySelector<HTMLElement>("button.on");
    if (el && on) { el.style.left = `${on.offsetLeft}px`; el.style.width = `${on.offsetWidth}px`; }
  }, [dep]);
  return <span ref={ref} className={className} />;
}

/** A floating panel under (or over) what opened it, closed by a click anywhere else or Esc. `className`: "pop" or
 *  "menu" (src/j.css). It is drawn on the page itself, not inside the column that opened it: a column is glass
 *  (backdrop-filter), and glass keeps "fixed" children inside itself and cuts them off at its edge. */
export function Pop({ anchor, onClose, className = "pop", align = "right", children }: {
  anchor: HTMLElement | null; onClose: () => void; className?: string; align?: "left" | "right"; children: ReactNode;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  if (!anchor) return null;
  const r = anchor.getBoundingClientRect(), up = r.bottom + 320 > window.innerHeight && r.top > window.innerHeight / 2;
  const style: React.CSSProperties = {
    ...(up ? { bottom: window.innerHeight - r.top + 8 } : { top: r.bottom + 8 }),
    ...(align === "right" ? { right: Math.max(8, window.innerWidth - r.right) } : { left: Math.max(8, Math.min(r.left, window.innerWidth - 348)) }),
    maxHeight: "70vh", overflowY: "auto",
  };
  return createPortal(
    <>
      <div style={{ position: "fixed", inset: 0, zIndex: 59 }} onMouseDown={onClose} />
      <div className={className} style={style}>{children}</div>
    </>, document.body);
}
