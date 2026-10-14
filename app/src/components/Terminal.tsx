import { type MutableRefObject, useEffect, useRef, useState } from "react";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import { WebglAddon } from "@xterm/addon-webgl";
import "@xterm/xterm/css/xterm.css";
import { api, consoleUrl } from "../api";
import type { ConsoleInfo } from "../types";

// A terminal looks like a terminal in either appearance; the cursor is amber because the one typing is you.
const THEME = {
  background: "#111318", foreground: "#e3e6eb", cursor: "#f59e0b", cursorAccent: "#111318",
  selectionBackground: "rgba(96, 156, 255, 0.35)",
  black: "#1d2026", red: "#e06c75", green: "#98c379", yellow: "#e5c07b", blue: "#61afef", magenta: "#c678dd",
  cyan: "#56b6c2", white: "#dcdfe4", brightBlack: "#5c6370", brightRed: "#f08088", brightGreen: "#b5e890",
  brightYellow: "#f0d197", brightBlue: "#82c1ff", brightMagenta: "#d79bea", brightCyan: "#7fd1dc", brightWhite: "#ffffff",
};

/** A tab on a program core keeps in a pseudo-terminal (core/console.py, core/shells.py): its output in, your keys
 *  and the tab's size out. `control` gets a way to send core other messages; `onMessage` hears core's own. */
export function XTerm({ url, control, onMessage }: {
  url: string;
  control?: MutableRefObject<((m: object) => boolean) | null>;
  onMessage?: (m: { type: string; [k: string]: unknown }) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const heard = useRef(onMessage);
  heard.current = onMessage;

  useEffect(() => {
    if (!box.current) return;
    const term = new Terminal({
      fontFamily: '"DejaVu Sans Mono", "Noto Sans Mono CJK SC", monospace',
      fontSize: 12.5, lineHeight: 1.12, cursorBlink: true, scrollback: 4000, theme: THEME,
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(box.current);
    // GPU drawing puts every glyph in its own cell: Chinese (two cells each) and box-drawing lines come from
    // fallback fonts of other widths, which the default renderer let drift (spaced-out Chinese, short lines).
    // A lost GPU context (sleep, driver hiccup) would leave the default renderer in place: make a new one.
    let losses = 0;
    let glTimer: ReturnType<typeof setTimeout> | undefined;
    const gpu = () => {
      try {
        const gl = new WebglAddon();
        gl.onContextLoss(() => {
          gl.dispose();
          if (++losses <= 5) glTimer = setTimeout(() => { gpu(); size(true); }, 800);
        });
        term.loadAddon(gl);
      } catch { /* no WebGL: the default renderer */ }
    };
    gpu();
    // core answers "which terminal are you?" itself (the CLI runs even with no tab open): stay quiet here
    term.parser.registerCsiHandler({ final: "c" }, () => true);
    term.parser.registerCsiHandler({ prefix: ">", final: "c" }, () => true);
    term.parser.registerCsiHandler({ final: "n" }, () => true);
    term.parser.registerCsiHandler({ prefix: ">", final: "q" }, () => true);
    // copy and paste like a desktop terminal: Ctrl+C copies a selection, Ctrl+Shift+C / Ctrl+Shift+V
    term.attachCustomKeyEventHandler((e) => {
      if (e.type !== "keydown" || !e.ctrlKey) return true;
      const k = e.key.toLowerCase();
      if (k === "c" && (e.shiftKey || term.hasSelection())) {
        navigator.clipboard.writeText(term.getSelection()).catch(() => {});
        term.clearSelection();
        return false;
      }
      if (k === "v" && e.shiftKey) {
        navigator.clipboard.readText().then((t) => term.paste(t)).catch(() => {});
        return false;
      }
      return true;
    });

    let ws: WebSocket | null = null;
    let closed = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let resizeTimer: ReturnType<typeof setTimeout> | undefined;
    const send = (m: object) => {
      if (ws?.readyState !== WebSocket.OPEN) return false;
      ws.send(JSON.stringify(m));
      return true;
    };
    if (control) control.current = send;
    // The CLI draws at the size core last gave its pseudo-terminal. A resize can get lost (sent while the socket
    // was reconnecting, or measured mid-layout): then it draws at the old width inside a wider box. So core says
    // what size it has, and this tab corrects it whenever that differs from what the tab shows.
    let far = { cols: 0, rows: 0 };
    const size = (redraw = false) => {
      if (!box.current?.offsetWidth) return; // hidden: nothing to measure
      try { fit.fit(); } catch { /* not laid out yet */ }
      if ((redraw || term.cols !== far.cols || term.rows !== far.rows)
          && send({ type: "resize", cols: term.cols, rows: term.rows, redraw })) {
        far = { cols: term.cols, rows: term.rows };
      }
    };
    const connect = () => {
      ws = new WebSocket(url);
      ws.binaryType = "arraybuffer";
      ws.onopen = () => size(true); // the CLI redraws the whole screen at this size
      ws.onmessage = (m) => {
        if (m.data instanceof ArrayBuffer) { term.write(new Uint8Array(m.data)); return; }
        try {
          const s = JSON.parse(m.data);
          if (s.type === "size") { far = { cols: s.cols, rows: s.rows }; size(); }
          else heard.current?.(s);
        } catch { /* not ours */ }
      };
      ws.onclose = () => { if (!closed) retry = setTimeout(connect, 1500); };
    };
    connect();
    const input = term.onData((d) => send({ type: "input", data: d }));
    // while a divider is dragged the grid follows at once; the CLI hears the new size at most every 100 ms
    // (each one makes it redraw), and once more when the drag stops
    let told = 0;
    const ro = new ResizeObserver(() => {
      try { fit.fit(); } catch { /* not laid out yet */ }
      clearTimeout(resizeTimer);
      if (Date.now() - told > 100) { told = Date.now(); size(); }
      else resizeTimer = setTimeout(() => { told = Date.now(); size(); }, 100);
    });
    ro.observe(box.current);
    // and a look now and then, for changes no resize event reports (fonts arriving, coming back to the window)
    const check = setInterval(() => size(), 2000);
    const onFocus = () => size();
    window.addEventListener("focus", onFocus);
    document.fonts?.ready.then(() => size()).catch(() => {});
    term.focus();
    return () => {
      closed = true;
      clearTimeout(retry);
      clearTimeout(resizeTimer);
      clearTimeout(glTimer);
      clearInterval(check);
      window.removeEventListener("focus", onFocus);
      ro.disconnect();
      input.dispose();
      ws?.close();
      term.dispose();
      if (control) control.current = null;
    };
  }, [url, control]);

  return <div ref={box} className="h-full w-full" />;
}

/** The role's always-on CLI, live: what core runs in a pseudo-terminal (core/console.py). */
export function TerminalView({ sessionKey, info }: { sessionKey: string; info?: ConsoleInfo }) {
  const capable = !!info?.capable;
  // a terminal to show: running, or on its way up (otherwise a card says why not)
  const live = capable && (["starting", "ready", "busy"].includes(info!.state) || (info!.state === "off" && info!.enabled));

  if (!capable) {
    return <Note title="这个岗位还没有终端">常开终端目前支持 Claude 和 DeepSeek 担任的岗位，Codex、Kimi、Gemini 随后跟上。</Note>;
  }
  if (!live) return <Why sessionKey={sessionKey} info={info!} />;
  return (
    <div className="relative min-h-0 flex-1 p-2.5">
      <div className="h-full overflow-hidden rounded-xl bg-[#111318] px-2 py-1.5 ring-1 ring-black/20">
        <XTerm url={consoleUrl(sessionKey)} />
      </div>
      {info!.state !== "ready" && info!.state !== "busy" && (
        <div className="pointer-events-none absolute inset-x-0 top-5 flex justify-center">
          <span className="flex items-center gap-2 rounded-full bg-panel/90 px-3 py-1 text-[11.5px] text-ink2 shadow ring-1 ring-line">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" /> 终端启动中…
          </span>
        </div>
      )}
    </div>
  );
}

/** Why there is no terminal to show, and the button that starts one. */
function Why({ sessionKey, info }: { sessionKey: string; info: ConsoleInfo }) {
  const [busy, setBusy] = useState(false);
  const turnOn = async () => {
    setBusy(true);
    try { await api.console(sessionKey, true); } finally { setBusy(false); }
  };
  const card = {
    off: { title: "这个岗位没有常开终端", body: "现在它每来一条消息临时启动一次，答完就退出。打开常开终端后，它会一直开着：定时任务、后台监控、连接器和 / 命令都能用，你也可以在这里直接操作它。", action: "打开常开终端" },
    held: { title: "这个会话正开在你自己的终端里", body: `${info.error ?? ""}\n这期间发给它的消息会照旧一条一条处理。`, action: null },
    failed: { title: "终端没能启动", body: info.error ?? "", action: "重试" },
    stopped: { title: "终端已退出", body: info.error ?? "", action: "重新打开" },
  }[info.state as "off" | "held" | "failed" | "stopped"];
  if (!card) return null;
  return (
    <div className="grid flex-1 place-items-center p-6">
      <div className="max-w-[360px] rounded-2xl bg-sunken/60 p-5 text-center ring-1 ring-line">
        <div className={`text-[14px] font-semibold ${info.state === "held" ? "text-human" : "text-ink"}`}>{card.title}</div>
        <div className="mt-2 whitespace-pre-wrap text-[12.5px] leading-5 text-ink2">{card.body}</div>
        {card.action && (
          <button onClick={turnOn} disabled={busy}
                  className="mt-4 rounded-full bg-accent px-4 py-1.5 text-[12.5px] font-medium text-white hover:opacity-90 disabled:opacity-50">
            {busy ? "启动中…" : card.action}
          </button>
        )}
      </div>
    </div>
  );
}

function Note({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="grid flex-1 place-items-center p-6">
      <div className="max-w-[340px] text-center">
        <div className="text-[14px] font-semibold">{title}</div>
        <div className="mt-2 text-[12.5px] leading-5 text-ink2">{children}</div>
      </div>
    </div>
  );
}
