import { useCallback, useEffect, useRef, useState } from "react";

const KEY = "principal.panes";
const DEFAULT = 248;
const LIMITS = [220, 420] as const;
const MAIN_MIN = 480;  // what is beside the rail (a page or a conversation) stays usable

function load(): number {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || "null");
    if (v && typeof v.left === "number") return v.left;
  } catch { /* storage unavailable: use the default */ }
  return DEFAULT;
}

/** Within its limits, and never so wide that the rest of the window gets too narrow. */
const fit = (w: number) => Math.max(LIMITS[0], Math.min(LIMITS[1], w, window.innerWidth - MAIN_MIN));

/** The rail's width is a per-viewer convenience, so it lives in localStorage. */
export function usePanes() {
  const [left, setLeft] = useState(() => fit(load()));
  const save = useCallback((v: number) => { try { localStorage.setItem(KEY, JSON.stringify({ left: v })); } catch { /* ignore */ } }, []);

  useEffect(() => {
    const onResize = () => setLeft((cur) => fit(cur));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  return {
    left,
    drag: (dx: number) => setLeft((cur) => fit(cur + dx)),
    reset: () => { const v = fit(DEFAULT); setLeft(v); save(v); },
    commit: () => save(left),
  };
}

/** 1px line with a wider invisible grab area; drag to resize, double-click to restore the default. */
export function Divider({ onDrag, onEnd, onReset }: { onDrag: (dx: number) => void; onEnd: () => void; onReset: () => void }) {
  const last = useRef<number | null>(null);
  const [active, setActive] = useState(false);
  return (
    <div role="separator" aria-orientation="vertical" data-tip="拖动调整宽度，双击恢复"
         className={`divider ${active ? "dragging" : ""}`}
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
         onDoubleClick={onReset} />
  );
}
