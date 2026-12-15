/** The window: the aurora, and on it two glass panels. The rail on the left (people and places), and beside it
 *  one panel that shows either a place (headquarters, one lab) or one conversation, never both: opening someone's
 *  conversation takes the place of the page, and its head leads back. Along the top, on the window itself and on
 *  no panel, the strip that moves the window and holds its buttons. Data lives in store.ts; this file arranges. */
import { useEffect, useRef, useState } from "react";
import logo from "./assets/logo.png";
import { ChatPanel, type ChatHandle } from "./components/ChatPanel";
import { HQ } from "./components/HQ";
import { AdoptModal, LabView } from "./components/Labs";
import { NewPersonModal } from "./components/NewPerson";
import { DeviceTerminal } from "./components/Robots";
import { SettingsModal } from "./components/Settings";
import { Finder, Sidebar } from "./components/Sidebar";
import { Splash } from "./components/Splash";
import { TooltipLayer } from "./components/Tooltip";
import { Crumb, WinBar } from "./components/TopBar";
import { SwitchModal, type Brain } from "./components/ui";
import { UpdateModal } from "./components/Update";
import { WindowControls } from "./components/WindowControls";
import { api } from "./api";
import { Divider, usePanes } from "./panes";
import { act, getState, labOfKey, SECRETARY, startStore, useStore } from "./store";
import { useTheme } from "./theme";
import { tenure } from "./util";
import "./shell.css";

/** The tray icon with an amber dot: drawn here, because only the page can draw. */
function trayIcon(): Promise<string | undefined> {
  return new Promise((done) => {
    const img = new Image();
    img.onload = () => {
      const c = document.createElement("canvas");
      c.width = c.height = 64;
      const g = c.getContext("2d");
      if (!g) return done(undefined);
      g.drawImage(img, 4, 4, 56, 56);
      g.fillStyle = "#f6b84c"; g.strokeStyle = "#1a1205"; g.lineWidth = 3;
      g.beginPath(); g.arc(49, 15, 12, 0, Math.PI * 2); g.fill(); g.stroke();
      done(c.toDataURL("image/png"));
    };
    img.onerror = () => done(undefined);
    img.src = logo;
  });
}

/** The tray and the desktop follow what waits for you; a new item is announced once. */
function useAttentionBridge() {
  const approvals = useStore((s) => s.approvals);
  const attention = useStore((s) => s.attention);
  const synced = useStore((s) => s.synced);
  const known = useRef<Set<string> | null>(null);
  const icon = useRef<string>();
  useEffect(() => {
    if (!synced) return;  // nothing is known yet: an empty list now would make everything look new a moment later
    const label = (key: string) => getState().sessions[key]?.label ?? "有人";
    const items = [
      ...approvals.map((a) => ({ id: `a${a.id}`, title: `${label(a.info.session_key)} 想执行一条命令`, body: a.info.command.slice(0, 160) })),
      ...attention.map((a) => ({ id: `t${a.id}`, title: a.cut ? `${a.who} 的工作已中断` : a.kind === "failed" ? `${a.who} 出错了` : `${a.who} 请示你`, body: a.text.slice(0, 160) })),
    ];
    const first = known.current === null;  // what was already waiting when the APP opened is not news
    const fresh = first ? undefined : items.find((i) => !known.current!.has(i.id));
    known.current = new Set(items.map((i) => i.id));
    const send = (ic?: string) => window.principal.attention?.({ count: items.length, icon: ic, notice: fresh && { title: fresh.title, body: fresh.body } });
    if (items.length && !icon.current) trayIcon().then((ic) => { icon.current = ic; send(ic); });
    else send(icon.current);
  }, [approvals, attention, synced]);
}

const RAIL = "principal.rail.hidden";

export default function App() {
  const info = useStore((s) => s.info);
  const view = useStore((s) => s.view);
  const pane = useStore((s) => s.pane);
  const target = useStore((s) => s.target);
  const labs = useStore((s) => s.labs);
  const catalog = useStore((s) => s.catalog);
  const resources = useStore((s) => s.resources);
  const update = useStore((s) => s.update);
  const session = useStore((s) => s.sessions[s.target]);
  const hasTarget = useStore((s) => !Object.keys(s.sessions).length || !!s.sessions[s.target]);
  const [theme, setTheme] = useTheme();
  const [adopting, setAdopting] = useState(false);
  const [switching, setSwitching] = useState<Brain | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [replacing, setReplacing] = useState<string | null>(null); // a role getting a new person (session)
  const [updateOpen, setUpdateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [finding, setFinding] = useState(false);
  const [railHidden, setRailHidden] = useState(() => { try { return localStorage.getItem(RAIL) === "1"; } catch { return false; } });
  const chat = useRef<ChatHandle>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const panes = usePanes();

  useEffect(() => startStore(), []);
  useAttentionBridge();
  const ok = !!info && !("error" in info);
  // a fresh install opens the settings as a welcome: asked once core has answered (it may still be starting when
  // the window knows its port), and asked again if that fails
  const synced = useStore((s) => s.synced);
  useEffect(() => {
    if (!synced) return;
    let gone = false, timer = 0;
    const ask = (wait: number) => api.settings().then((v) => { if (!gone && v.first_run) setSettingsOpen(true); })
      .catch(() => { if (!gone) timer = window.setTimeout(() => ask(Math.min(wait * 2, 8000)), wait); });
    ask(500);
    return () => { gone = true; clearTimeout(timer); };
  }, [synced]);

  // the startup animation plays at least once through, then fades out over the app
  const [minDone, setMinDone] = useState(false);
  const [splashGone, setSplashGone] = useState(false);
  useEffect(() => { const t = setTimeout(() => setMinDone(true), 1700); return () => clearTimeout(t); }, []);
  const ready = minDone && ok;
  useEffect(() => {
    if (!ready) return;
    const t = setTimeout(() => setSplashGone(true), 360);
    return () => clearTimeout(t);
  }, [ready]);

  const toNeed = () => {
    act.home();
    setTimeout(() => document.getElementById("need")?.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
  };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setFinding(true); }
    };
    window.addEventListener("keydown", onKey);
    const off = window.principal.onShow?.((what) => what === "need" && toNeed());
    return () => { window.removeEventListener("keydown", onKey); off?.(); };
  }, []);
  const hideRail = (v: boolean) => { setRailHidden(v); try { localStorage.setItem(RAIL, v ? "1" : "0"); } catch { /* ignore */ } };

  // a lab or a role that was removed elsewhere
  useEffect(() => { if (view !== "hq" && labs.length && !labs.some((l) => l.id === view)) act.home(); }, [labs, view]);
  useEffect(() => { if (!hasTarget) { act.pick(SECRETARY, false); if (getState().pane === "chat") act.home(); } }, [hasTarget]);
  useEffect(() => { scroll.current?.scrollTo({ top: 0 }); }, [view, pane]);

  const lab = labs.find((l) => l.id === view);
  const targetLab = labOfKey(target), targetRole = targetLab ? target.split(":")[2] : null;
  const roleObj = labs.find((l) => l.id === targetLab)?.roles.find((r) => r.id === targetRole);
  const robotLab = labs.find((l) => l.id === targetLab && l.kind === "robot");
  const robot = robotLab ? resources.find((r) => r.id === robotLab.robot) : undefined;
  const replacingSession = useStore((s) => (replacing ? s.sessions[replacing] : undefined));
  const cols = { ["--left" as string]: `${panes.left}px` };
  // a line written at headquarters: once it is sent, her conversation opens, where the answer comes
  const openSecretary = async (text?: string) => {
    if (text) await act.send(SECRETARY, text);
    act.pick(SECRETARY);
    chat.current?.show("chat", SECRETARY);
  };

  // one Splash element throughout (same position in the tree), so it fades out instead of restarting
  return (
    <>
      {ready && (
        <>
          <div className="aurora" aria-hidden="true"><i className="a1" /><i className="a2" /><i className="a3" /><i className="a4" /></div>
          <div id="app" className={railHidden ? "no-rail" : undefined} style={cols}>
            {!railHidden && (
              <>
                <nav className="col" id="rail">
                  <Sidebar theme={theme} setTheme={setTheme} onSettings={() => setSettingsOpen(true)} onUpdate={() => setUpdateOpen(true)}
                           onNewLab={() => { act.home(); setCreating(true); }} onHide={() => hideRail(true)} onNeed={toNeed}
                           onFind={() => setFinding(true)} />
                </nav>
                <Divider onDrag={panes.drag} onEnd={panes.commit} onReset={panes.reset} />
              </>
            )}
            <WinBar railHidden={railHidden} onShowRail={() => hideRail(false)} />
            <main className={`col main on-${pane}`} id="main">
              {pane === "page" && (
                <>
                  <Crumb />
                  <div className="scroll" id="cscroll" ref={scroll}>
                    <div className="page view-in" key={lab ? lab.id : "hq"}>
                      {lab ? <LabView labId={lab.id} onDeviceTerminal={() => { const k = `lab:${lab.id}:pi`; act.pick(k); chat.current?.show("dev", k); }} />
                           : <HQ creating={creating} setCreating={setCreating} openSecretary={openSecretary} />}
                    </div>
                  </div>
                </>
              )}
              {/* always there, so that what you were writing to someone is kept while you look at a page */}
              <ChatPanel ref={chat} shown={pane === "chat"} onRotate={() => setReplacing(target)}
                         onAdopt={targetLab && targetRole ? () => setAdopting(true) : undefined}
                         onSwitch={setSwitching}
                         device={robot && <DeviceTerminal r={robot} all={resources} />} />
            </main>
          </div>
          {finding && <Finder onClose={() => setFinding(false)} />}
          {settingsOpen && <SettingsModal onClose={() => setSettingsOpen(false)} />}
          {replacing && replacingSession && (
            <NewPersonModal sessionKey={replacing} n={tenure(replacingSession).n} onClose={() => setReplacing(null)}
                            who={replacing === SECRETARY ? "秘书" : replacingSession.label ?? replacing} />
          )}
          {updateOpen && <UpdateModal info={update} onChecked={act.setUpdate} onClose={() => setUpdateOpen(false)} />}
          {adopting && targetLab && roleObj && <AdoptModal lab={targetLab} role={roleObj} onClose={() => setAdopting(false)} />}
          {switching && session && (
            <SwitchModal who={target === SECRETARY ? "秘书" : roleObj?.title ?? "这个岗位"} catalog={catalog} to={switching}
                         from={{ provider: session.provider, model: session.model, effort: session.effort }}
                         onClose={() => setSwitching(null)}
                         onConfirm={async (handoff) => {
                           await api.switchVendor(target, { ...switching, handoff }).catch(() => {});
                           setSwitching(null);
                           act.syncSessions();
                         }} />
          )}
        </>
      )}
      <TooltipLayer />
      {!splashGone && <Splash leaving={ready} error={info && "error" in info ? info.error : undefined} />}
      {!ready && <WindowControls />}
    </>
  );
}
