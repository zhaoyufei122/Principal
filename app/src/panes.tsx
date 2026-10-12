import { useCallback, useEffect, useRef, useState } from "react";

const KEY = "principal.panes";
const DEFAULTS = { left: 272, right: 440 }; // the right column's header also holds the window buttons
const LIMITS = { left: [220, 420], right: [320, 760] } as const;
const CENTER_MIN = 420;

type Widths = { left: number; right: number };

function load(): Widths {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || "null");
    if (v && typeof v.left === "number" && typeof v.right === "number") return v;
  } catch { /* storage unavailable: use defaults */ }
  return DEFAULTS;
}

const clampTo = (v: number, [lo, hi]: readonly [number, number]) => Math.max(lo, Math.min(hi, v));

/** Keep the center column usable: shrink the side being dragged, never below its own minimum. */
function fit(w: Widths, prefer: "left" | "right"): Widths {
  let { left, right } = { left: clampTo(w.left, LIMITS.left), right: clampTo(w.right, LIMITS.right) };
  const over = left + right + CENTER_MIN - window.innerWidth;
  if (over > 0) {
    if (prefer === "left") left = Math.max(LIMITS.left[0], left - over);
    else right = Math.max(LIMITS.right[0], right - over);
  }
  return { left, right };
}

/** Column widths are a per-viewer convenience, so they live in localStorage. */
export function usePanes() {
  const [w, setW] = useState<Widths>(() => fit(load(), "right"));
  const save = useCallback((v: Widths) => { try { localStorage.setItem(KEY, JSON.stringify(v)); } catch { /* ignore */ } }, []);

  useEffect(() => {
    const onResize = () => setW((cur) => fit(cur, "right"));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const drag = (side: "left" | "right") => (dx: number) =>
    setW((cur) => fit(side === "left" ? { ...cur, left: cur.left + dx } : { ...cur, right: cur.right - dx }, side));
  const reset = (side: "left" | "right") => () => setW((cur) => { const v = fit({ ...cur, [side]: DEFAULTS[side] }, side); save(v); return v; });
  return { widths: w, dragLeft: drag("left"), dragRight: drag("right"), resetLeft: reset("left"), resetRight: reset("right"), commit: () => save(w) };
}

/** 1px line with a wider invisible grab area; drag to resize, double-click to restore the default. */
export function Divider({ onDrag, onEnd, onReset }: { onDrag: (dx: number) => void; onEnd: () => void; onReset: () => void }) {
  const last = useRef<number | null>(null);
  const [active, setActive] = useState(false);
  return (
    <div role="separator" aria-orientation="vertical" title="拖动调整宽度，双击恢复"
         className="group relative z-20 w-px shrink-0 cursor-col-resize bg-line"
         onPointerDown={(e) => {
           last.current = e.clientX;
           e.currentTarget.setPointerCapture(e.pointerId);
           setActive(true);
           document.body.classList.add("resizing");
         }}
         onPointerMove={(e) => {
           if (last.current === null) return;
           onDrag(e.clientX - last.current);
           last.current = e.clientX;
         }}
         onPointerUp={(e) => e.currentTarget.releasePointerCapture(e.pointerId)}
         onLostPointerCapture={() => {
           // fires after pointerup and also when the drag is interrupted, so the divider never stays "stuck"
           last.current = null;
           setActive(false);
           document.body.classList.remove("resizing");
           onEnd();
         }}
         onDoubleClick={onReset}>
      <div className="absolute inset-y-0 -left-1.5 -right-1.5" />
      <div className={`absolute inset-y-0 -left-px w-[3px] rounded-full transition-colors ${active ? "bg-accent" : "group-hover:bg-accent/60"}`} />
    </div>
  );
}
