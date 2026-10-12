import { useEffect, useState } from "react";

type Tip = { text: string; x: number; y: number; above: boolean };

/** Hover hints drawn like the rest of the APP (rounded, themed) instead of the system's square black box.
 *  Any element's `title` works as before: on first hover it moves to `data-tip`, so the native one never shows. */
export function TooltipLayer() {
  const [tip, setTip] = useState<Tip | null>(null);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let current: HTMLElement | null = null;
    const hide = () => { current = null; clearTimeout(timer); setTip(null); };
    const over = (e: MouseEvent) => {
      const el = (e.target as Element | null)?.closest?.("[title], [data-tip]") as HTMLElement | null;
      if (!el) return;
      const title = el.getAttribute("title");
      if (title !== null) { // take over the native hint
        if (title) el.setAttribute("data-tip", title);
        el.removeAttribute("title");
      }
      if (el === current) return;
      hide();
      current = el;
      timer = setTimeout(() => {
        const text = el.getAttribute("data-tip");
        if (!text || !el.isConnected) return;
        const r = el.getBoundingClientRect();
        const above = r.bottom + 44 > window.innerHeight;
        const x = Math.min(Math.max(r.left + r.width / 2, 120), window.innerWidth - 120);
        setTip({ text, x, y: above ? r.top - 6 : r.bottom + 6, above });
      }, 450);
    };
    const out = (e: MouseEvent) => {
      if (current && !current.contains(e.relatedTarget as Node | null)) hide();
    };
    document.addEventListener("mouseover", over);
    document.addEventListener("mouseout", out);
    document.addEventListener("mousedown", hide, true);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("blur", hide);
    return () => {
      hide();
      document.removeEventListener("mouseover", over);
      document.removeEventListener("mouseout", out);
      document.removeEventListener("mousedown", hide, true);
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("blur", hide);
    };
  }, []);
  if (!tip) return null;
  return (
    <div style={{ left: tip.x, top: tip.y }}
         className={`pointer-events-none fixed z-[100] max-w-[260px] -translate-x-1/2 whitespace-pre-line rounded-lg bg-ink px-2.5 py-1 text-[11.5px] leading-[1.45] text-panel shadow-lg ${tip.above ? "-translate-y-full" : ""}`}>
      {tip.text}
    </div>
  );
}
