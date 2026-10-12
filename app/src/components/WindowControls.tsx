import { useEffect, useState } from "react";

/** The window has no system title bar (Electron frame: false): these three thin buttons sit in the top-right
 *  corner instead, in the APP's own colors, and the top of each column moves the window (.drag in index.css). */
export function WindowControls() {
  const [max, setMax] = useState(false);
  useEffect(() => window.principal.win?.onState(setMax), []);
  if (!window.principal.win) return null;
  const { minimize, toggleMaximize, close } = window.principal.win;
  const btn = "grid h-8 w-8 place-items-center rounded-lg text-muted transition hover:bg-sunken hover:text-ink";
  const svg = { width: 11, height: 11, viewBox: "0 0 11 11", fill: "none", stroke: "currentColor", strokeWidth: 1.2 };
  return (
    <div className="fixed right-2.5 top-3 z-[70] flex items-center gap-0.5 [-webkit-app-region:no-drag]">
      <button onClick={minimize} title="最小化" className={btn}>
        <svg {...svg}><path d="M1.5 5.5h8" /></svg>
      </button>
      <button onClick={toggleMaximize} title={max ? "还原" : "最大化"} className={btn}>
        {max ? <svg {...svg}><rect x="1.5" y="3.5" width="6" height="6" rx="1" /><path d="M3.5 3.5V2.5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1h-1" /></svg>
             : <svg {...svg}><rect x="1.5" y="1.5" width="8" height="8" rx="1.2" /></svg>}
      </button>
      <button onClick={close} title="关闭（APP 留在托盘里）" className={`${btn} hover:!bg-critical hover:!text-white`}>
        <svg {...svg}><path d="M2 2l7 7M9 2l-7 7" /></svg>
      </button>
    </div>
  );
}
