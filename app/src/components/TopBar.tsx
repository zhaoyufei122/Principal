/** The top of the window (WinBar: what belongs to the whole APP, and the window's own buttons) and the top of a
 *  page (Crumb: where you are). */
import { useEffect, useRef, useState } from "react";
import { act, useStore } from "../store";
import type { Account, UsageWindow } from "../types";
import { ago, resetText } from "../util";
import { I, Pop, Tile } from "./atoms";

const left = (w: UsageWindow) => Math.max(0, Math.min(100, 100 - w.used_pct));
/** The window of an account's own quota that is closest to running out (Antigravity's Gemini ring is Gemini's,
 *  not the Claude/GPT quota it also lends, which is listed beside it). */
const tightest = (a: Account) => {
  const own = a.windows.filter((w) => w.own !== false);
  return (own.length ? own : a.windows).reduce<UsageWindow | null>((m, w) => (!m || left(w) < left(m) ? w : m), null);
};
const LOW = 20;

function Ring({ a }: { a: Account }) {
  const w = tightest(a), pct = w ? left(w) : 100, c = 2 * Math.PI * 14;
  return (
    <span className={`qring ${pct <= LOW ? "low" : ""}`}>
      <svg viewBox="0 0 34 34" fill="none" strokeWidth="3">
        <circle className="trk" cx="17" cy="17" r="14" />
        {w && <circle className="arc" cx="17" cy="17" r="14" strokeDasharray={`${(pct / 100) * c} ${c}`} />}
      </svg>
      <span className="ico"><Tile provider={a.provider} /></span>
    </span>
  );
}

function Quotas({ accounts }: { accounts: Account[] }) {
  const refreshing = useStore((s) => s.refreshing);
  const newest = Math.max(0, ...accounts.map((a) => a.updated_at ?? 0));
  return (
    <>
      <h4>额度</h4>
      {accounts.length === 0 && <div className="muted" style={{ fontSize: 13 }}>正在读取本机账号…</div>}
      {accounts.map((a) => (
        <div className="qrow" key={a.id} style={a.status !== "ok" ? { opacity: 0.7 } : undefined}>
          <Ring a={a} />
          <div className="qt">
            <b>{a.name}{a.plan && <small>{a.plan}</small>}</b>
            {a.windows.map((w) => {
              const l = left(w), reset = resetText(w.resets_at);
              return (
                <div key={w.label}>
                  {w.label} <span className={l <= LOW ? "w" : ""}>{w.detail ? `已用 ${w.detail}` : l <= 0 ? "已用完" : `剩 ${l}%`}</span>
                  {reset && ` · ${reset}`}
                </div>
              );
            })}
            {a.balance && (
              <div className="bal">{a.balance.label ?? "余额"} {a.balance.currency === "CNY" ? "¥" : ""}{a.balance.amount.toFixed(2)}
                {a.balance.total ? ` / ¥${a.balance.total.toFixed(2)}` : ""}</div>
            )}
            {(a.note || a.status !== "ok") && <div>{a.note ?? "读不到这家的额度"}</div>}
          </div>
        </div>
      ))}
      <div className="pop-f">
        <span>{newest > 0 ? ago(newest) : ""}</span>
        <button className={`btn ${refreshing ? "go" : ""}`} disabled={refreshing} onClick={() => act.refreshAccounts(true)}><I.refresh />刷新</button>
      </div>
    </>
  );
}

/** Two windows, one behind the other: a maximized window's middle button (atoms' icons have none). */
const Restore = () => (
  <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="8.5" width="10.5" height="10.5" rx="1.5" /><path d="M8.5 8.5V6.5A1.5 1.5 0 0 1 10 5h7.5A1.5 1.5 0 0 1 19 6.5V14a1.5 1.5 0 0 1-1.5 1.5h-2" /></svg>
);

/** The window has no system title bar: these are its three buttons. */
function WinButtons() {
  const [max, setMax] = useState(false);
  useEffect(() => window.principal.win?.onState(setMax), []);
  const win = window.principal.win;
  if (!win) return null;
  return (
    <div className="wc">
      <button className="ib" data-tip="最小化" aria-label="最小化" onClick={win.minimize}><I.min /></button>
      <button className="ib" data-tip={max ? "还原" : "最大化"} aria-label={max ? "还原" : "最大化"} onClick={win.toggleMaximize}>{max ? <Restore /> : <I.max />}</button>
      <button className="ib close" data-tip="关闭（APP 留在托盘里）" aria-label="关闭" onClick={win.close}><I.x /></button>
    </div>
  );
}

/** Where you are, above a page: headquarters and today's date, or the lab and the way back. */
export function Crumb() {
  const view = useStore((s) => s.view);
  const labName = useStore((s) => s.labs.find((l) => l.id === s.view)?.name);
  const [, tick] = useState(0); // the date moves on
  useEffect(() => { const t = setInterval(() => tick((n) => n + 1), 60_000); return () => clearInterval(t); }, []);
  const d = new Date();
  return (
    <div className="top">
      <div className="crumb">
        {view === "hq" ? <>总部<span className="sub">{d.getMonth() + 1} 月 {d.getDate()} 日 · 周{"日一二三四五六"[d.getDay()]}</span></>
          : <><button className="back" onClick={act.home}><I.back />总部</button><span className="sep">/</span>{labName}</>}
      </div>
    </div>
  );
}

/** The strip along the top of the window. It lies on the window itself, under every panel and part of none: it
 *  moves the window and holds what belongs to the whole APP, whatever page or conversation is open — a quota
 *  only when one is running low (all of them one click away), whether your phone can reach the secretary, and
 *  the window's three buttons. */
export function WinBar({ railHidden, onShowRail }: { railHidden: boolean; onShowRail: () => void }) {
  const accounts = useStore((s) => s.accounts);
  const channels = useStore((s) => s.channels);
  const connected = useStore((s) => s.connected);
  const clis = useStore((s) => s.clis);
  const sandbox = useStore((s) => s.sandbox);
  const [open, setOpen] = useState<"" | "quota" | "conn">("");
  const quotaBtn = useRef<HTMLButtonElement>(null), connBtn = useRef<HTMLButtonElement>(null);
  const [, tick] = useState(0); // "1 小时 18 分后重置" moves on
  useEffect(() => { const t = setInterval(() => tick((n) => n + 1), 60_000); return () => clearInterval(t); }, []);

  const blocked = accounts.find((a) => a.dispatch_block);
  const low = accounts.flatMap((a) => (a.status === "ok" ? a.windows.map((w) => ({ a, w })) : []))
    .filter(({ w }) => !w.resets_at || w.resets_at > Date.now() / 1000)
    .filter(({ w }) => left(w) <= LOW).sort((x, y) => left(x.w) - left(y.w))[0];
  const names = Object.values(channels), allOn = names.length > 0 && names.every((c) => c.connected);
  const broken = clis.filter((c) => c.installed && !c.ok);  // a CLI update took away something Principal passes
  return (
    <div className="winbar">
      {railHidden && <button className="ib rail-open" onClick={onShowRail} data-tip="展开侧栏" aria-label="展开侧栏"><I.panel /></button>}
      <span className="spacer" />
      <button ref={quotaBtn} className="qpill" onClick={() => setOpen(open === "quota" ? "" : "quota")} data-tip="点开看各家额度">
        {blocked ? <><Tile provider={blocked.provider} /><span className="w">{blocked.dispatch_block}</span></>
          : low ? <><Tile provider={low.a.provider} />{low.a.name} {low.w.label}<span className="w num">{left(low.w) <= 0 ? "用完了" : `${left(low.w)}%`}</span></>
          : <span style={{ paddingLeft: 4 }}>{accounts.some((a) => a.status !== "ok") ? "部分额度待更新" : "查看额度"}</span>}
      </button>
      <button ref={connBtn} className={`connb ${connected ? "" : "off"}`} onClick={() => setOpen(open === "conn" ? "" : "conn")}
              data-tip={!connected ? "后台没有连上" : broken.length ? `${broken.map((c) => c.name).join("、")} 更新后可能不兼容，点开看`
                : names.length ? names.map((c) => `${c.label}${c.connected ? "已连接" : "连接中"}`).join("、") : "还没有接手机"}>
        <I.phone /><i className={`dot ${!connected ? "bad" : broken.length ? "wait" : allOn ? "on" : ""}`} />
      </button>
      <WinButtons />
      {open === "quota" && <Pop anchor={quotaBtn.current} onClose={() => setOpen("")}><Quotas accounts={accounts} /></Pop>}
      {open === "conn" && (
        <Pop anchor={connBtn.current} onClose={() => setOpen("")}>
          <h4>手机和后台</h4>
          <div className="crow"><i className={`dot ${connected ? "on" : "bad"}`} /><div>Principal 后台<small>{connected ? "运行中" : "没有连上，正在重连"}</small></div></div>
          {Object.entries(channels).map(([name, c]) => (
            <div className="crow" key={name}><i className={`dot ${c.connected ? "on" : ""}`} /><div>{c.label}<small>{c.connected ? "已连接，可以在手机上找秘书" : "连接中…"}</small></div></div>
          ))}
          {names.length === 0 && <div className="muted" style={{ fontSize: 12.5, lineHeight: 1.7, marginTop: 4 }}>还没有接 Telegram 或飞书。<br />在左下角的设置里填上，就能在手机上找秘书。</div>}
          {clis.some((c) => c.installed) && <h4 style={{ marginTop: 14 }}>本机的 AI 工具</h4>}
          {clis.filter((c) => c.installed).map((c) => (
            <div className="crow" key={c.vendor}>
              <i className={`dot ${c.ok ? "on" : "wait"}`} />
              <div>{c.name}{c.version && <span className="num muted"> {c.version}</span>}
                <small>{c.ok ? "可以用" : c.error || `它更新后不再有这些参数：${c.missing.join(" ")}。用它的岗位可能出错，更新 Principal 或在反馈里告诉我们。`}</small>
              </div>
            </div>
          ))}
          {sandbox && (
            <div className="crow">
              <i className={`dot ${sandbox.ok ? "on" : ""}`} />
              <div>复核岗位的只读沙箱{sandbox.version && <span className="num muted"> bubblewrap {sandbox.version}</span>}
                <small>{sandbox.ok ? "实验室文件夹对复核岗位是系统级只读，用什么命令都写不进去"
                  : `这台机器上用不了（${sandbox.error}）。复核岗位仍按各家工具自己的方式只读。`}</small>
              </div>
            </div>
          )}
        </Pop>
      )}
    </div>
  );
}
