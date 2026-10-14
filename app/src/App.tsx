import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { api, connectEvents, initApi } from "./api";
import { ChatPanel, type ChatHandle, type Target } from "./components/ChatPanel";
import { HQ } from "./components/HQ";
import { AdoptModal, LabView } from "./components/Labs";
import { DeviceTerminal } from "./components/Robots";
import { SwitchModal, type Brain } from "./components/ui";
import { Sidebar } from "./components/Sidebar";
import { Splash } from "./components/Splash";
import { SettingsModal } from "./components/Settings";
import { TooltipLayer } from "./components/Tooltip";
import { NewPersonModal } from "./components/NewPerson";
import { tenure } from "./util";
import { UpdateModal, VersionBar } from "./components/Update";
import { Divider, usePanes } from "./panes";
import { initialState, reducer } from "./store";
import { useTheme } from "./theme";
import { WindowControls } from "./components/WindowControls";
import type { CoreInfo, Msg, UpdateInfo } from "./types";

const SECRETARY = "secretary";
const labOfKey = (key: string) => (key.startsWith("lab:") ? key.split(":")[1] : null);

export default function App() {
  const [info, setInfo] = useState<CoreInfo | null>(null);
  const [s, dispatch] = useReducer(reducer, initialState);
  const [theme, setTheme] = useTheme();
  const [view, setView] = useState<string>("hq");         // "hq" or a lab id
  const [target, setTarget] = useState<string>(SECRETARY); // whose conversation the right column shows
  const [viewing, setViewing] = useState<string | null>(null); // an old session of the target
  const [oldMessages, setOldMessages] = useState<Msg[]>([]);
  const [adopting, setAdopting] = useState(false);
  const [switching, setSwitching] = useState<Brain | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [replacing, setReplacing] = useState<string | null>(null); // a role getting a new person (session)
  const [update, setUpdate] = useState<UpdateInfo | null>(null);
  const [updateOpen, setUpdateOpen] = useState(false);
  const [limit, setLimit] = useState(300); // history rows fetched
  const [exchanges, setExchanges] = useState(10); // conversation rounds shown; "加载更早" adds 10
  const [reloadTick, setReloadTick] = useState(0); // bump to refetch the shown conversation
  const targetRef = useRef(target);
  targetRef.current = target;
  const viewRef = useRef(view);
  viewRef.current = view;
  const tasksTimer = useRef<ReturnType<typeof setTimeout>>();
  const chat = useRef<ChatHandle>(null);
  const lastAccountsRefresh = useRef(0);
  const panes = usePanes();

  useEffect(() => { initApi().then(setInfo).catch((e) => setInfo({ error: String(e) })); }, []);
  // a fresh install opens the settings as a welcome
  useEffect(() => {
    if (info && !("error" in info)) {
      api.settings().then((v) => v.first_run && setSettingsOpen(true)).catch(() => {});
      api.update().then(setUpdate).catch(() => {});
    }
  }, [info]);

  // the startup animation plays at least once through, then fades out over the app
  const [minDone, setMinDone] = useState(false);
  const [splashGone, setSplashGone] = useState(false);
  useEffect(() => { const t = setTimeout(() => setMinDone(true), 1700); return () => clearTimeout(t); }, []);
  const ready = minDone && !!info && !("error" in info);
  useEffect(() => {
    if (!ready) return;
    const t = setTimeout(() => setSplashGone(true), 360);
    return () => clearTimeout(t);
  }, [ready]);

  const refreshAccounts = useCallback(async (force = false) => {
    lastAccountsRefresh.current = Date.now();
    dispatch({ type: "refreshing", value: true });
    try { dispatch({ type: "accounts", accounts: await api.refreshAccounts(force) }); }
    catch { /* keep last numbers */ }
    finally { dispatch({ type: "refreshing", value: false }); }
  }, []);

  const syncState = useCallback(() => api.state().then((data) => dispatch({ type: "state", data })).catch(() => {}), []);

  useEffect(() => {
    if (!info || "error" in info) return;
    const resync = async () => {
      try {
        await syncState();
        dispatch({ type: "labs", labs: await api.labs() });
        api.resources().then((r) => dispatch({ type: "resources", resources: r.resources })).catch(() => {});
        dispatch({ type: "catalog", catalog: await api.providers() });
        dispatch({ type: "accounts", accounts: await api.accounts() });
      } catch { /* core restarting; the socket will retry */ }
    };
    const stop = connectEvents(
      (event) => {
        dispatch({ type: "event", event });
        if (event.type === "labs") syncState(); // a role was added or removed: its session spec is new
        if (event.type === "history_changed" && event.key === targetRef.current) setReloadTick((n) => n + 1);
        if (event.type === "update") setUpdate(event.info);
        // the task board says what open tasks wait for; that moves with the roles' state and approvals
        if ((event.type === "session_state" || event.type === "approval") && viewRef.current !== "hq") {
          clearTimeout(tasksTimer.current);
          const lab = viewRef.current;
          tasksTimer.current = setTimeout(() => api.labTasks(lab).then((tasks) => dispatch({ type: "labTasks", lab, tasks })).catch(() => {}), 400);
        }
        if (event.type === "catalog") api.providers().then((catalog) => dispatch({ type: "catalog", catalog })).catch(() => {});
        // a finished turn may have run tools: refetch so they show up folded in the history
        if (event.type === "session_state" && event.state === "idle" && event.key === targetRef.current) {
          setReloadTick((n) => n + 1);
        }
        // quota moves after every turn; refresh at most once a minute
        if (event.type === "session_state" && event.state === "idle" && Date.now() - lastAccountsRefresh.current > 60_000) {
          refreshAccounts();
        }
      },
      () => { dispatch({ type: "live", value: true }); resync(); },
      () => dispatch({ type: "live", value: false }),
    );
    const poll = setInterval(syncState, 15_000);
    return () => { stop(); clearInterval(poll); };
  }, [info, refreshAccounts, syncState]);

  // history of the conversation shown on the right (current session, or an old one being read)
  const currentSession = s.sessions[target]?.session_id;
  useEffect(() => { setLimit(300); setExchanges(10); }, [target, viewing]);
  useEffect(() => {
    if (!info || "error" in info) return;
    if (viewing) {
      api.history(target, viewing, limit).then(setOldMessages).catch(() => setOldMessages([]));
    } else {
      api.history(target, target === SECRETARY ? undefined : currentSession, limit)
        .then((rows) => dispatch({ type: "history", key: target, rows })).catch(() => {});
    }
  }, [info, target, viewing, currentSession, limit, reloadTick]);

  // an open lab's feed and task board
  useEffect(() => {
    if (!info || "error" in info || view === "hq") return;
    api.labTranscript(view).then((rows) => dispatch({ type: "labRows", lab: view, rows })).catch(() => {});
    api.labTasks(view).then((tasks) => dispatch({ type: "labTasks", lab: view, tasks })).catch(() => {});
    api.labRuns(view).then((runs) => dispatch({ type: "labRuns", lab: view, runs })).catch(() => {});
  }, [info, view]);

  // a lab that was removed elsewhere
  useEffect(() => {
    if (view !== "hq" && s.labs.length && !s.labs.some((l) => l.id === view)) setView("hq");
  }, [s.labs, view]);

  const targets: Target[] = useMemo(() => [
    { key: SECRETARY, label: "秘书", group: "总部" },
    ...s.labs.flatMap((l) => l.roles.map((r) => ({ key: r.key, label: `${l.name} · ${r.title}`, group: l.name }))),
  ], [s.labs]);

  const pickTarget = (key: string) => {
    setTarget(key);
    setViewing(null);
    const lab = labOfKey(key);
    if (lab) setView(lab);
  };

  const coreError = info && "error" in info ? info.error : undefined;

  const lab = s.labs.find((l) => l.id === view);
  const targetLab = labOfKey(target);
  const targetRole = targetLab ? target.split(":")[2] : null;
  const roleObj = s.labs.find((l) => l.id === targetLab)?.roles.find((r) => r.id === targetRole);
  const robotLab = s.labs.find((l) => l.id === targetLab && l.kind === "robot");
  const robot = robotLab ? s.resources.find((r) => r.id === robotLab.robot) : undefined;

  // only the last few rounds are on screen; everything else is one click away
  // while a turn runs, the CLI file already holds part of it: show that part only once, in the live block
  const turn = s.turns[target];
  const raw = viewing ? oldMessages : s.messages[target] ?? [];
  const started = turn?.started ?? (s.sessions[target]?.state === "working" ? s.sessions[target]?.turn_started : null);
  const all = !viewing && started ? raw.filter((m) => m.role === "user" || m.ts < started - 1) : raw;
  const userAt = all.flatMap((m, i) => (m.role === "user" ? [i] : []));
  const cut = userAt.length > exchanges ? userAt[userAt.length - exchanges] : 0;
  const shown = { rows: all.slice(cut), more: cut > 0 || all.length >= limit, enoughLoaded: userAt.length > exchanges + 10 || all.length < limit };

  // one Splash element throughout (same position in the tree), so it fades out instead of restarting
  return (
    <>
    {ready && (
    <div className="flex h-screen bg-bg text-ink">
      <div style={{ width: panes.widths.left }} className="flex min-h-0 shrink-0 flex-col">
        <Sidebar accounts={s.accounts} refreshing={s.refreshing} onRefresh={() => refreshAccounts(true)} theme={theme} setTheme={setTheme}
                 onSettings={() => setSettingsOpen(true)}
                 footer={<VersionBar info={update} onOpen={() => setUpdateOpen(true)} />} />
      </div>
      <Divider onDrag={panes.dragLeft} onEnd={panes.commit} onReset={panes.resetLeft} />
      <div className="relative flex min-h-0 min-w-0 flex-1 flex-col">
        <div className="drag absolute inset-x-0 top-0 z-10 h-6" /> {/* the strip above the page moves the window */}
        {lab ? (
          <LabView lab={lab} catalog={s.catalog} target={target} activity={s.activity} resources={s.resources}
                   rows={s.labRows[lab.id] ?? []} tasks={s.labTasks[lab.id] ?? []} runs={s.labRuns[lab.id] ?? []}
                   onBack={() => setView("hq")} onSelect={pickTarget}
                   onDeviceTerminal={() => { const k = `lab:${lab.id}:pi`; pickTarget(k); chat.current?.show("dev", k); }} />
        ) : (
          <HQ sessions={s.sessions} messages={s.messages} activity={s.activity} approvals={s.approvals}
              channels={s.channels} live={s.live} phase={s.phase} turnEnd={s.turnEnd} resources={s.resources} labs={s.labs} catalog={s.catalog} target={target}
              onDecide={(id, ok) => api.decide(id, ok).catch(() => {})}
              onOpenLab={(id) => { setView(id); pickTarget(`lab:${id}:pi`); }}
              onSelect={pickTarget}
              onReorder={(ids) => dispatch({ type: "labs", labs: [...ids.map((id) => s.labs.find((l) => l.id === id)!).filter(Boolean),
                                                                ...s.labs.filter((l) => !ids.includes(l.id))] })} />
        )}
      </div>
      <Divider onDrag={panes.dragRight} onEnd={panes.commit} onReset={panes.resetRight} />
      <div style={{ width: panes.widths.right }} className="flex min-h-0 shrink-0 flex-col">
        <ChatPanel ref={chat} sessionKey={target} session={s.sessions[target]} catalog={s.catalog} targets={targets}
                   messages={shown.rows}
                   activity={s.activity[target] ?? null} approvals={s.approvals} viewing={viewing}
                   live={s.turns[target]?.steps}
                   onTarget={pickTarget} onView={setViewing}
                   onRotate={() => setReplacing(target)}
                   onAdopt={targetLab && targetRole ? () => setAdopting(true) : undefined}
                   onLoadMore={shown.more ? () => {
                     setExchanges((n) => n + 10);
                     if (!shown.enoughLoaded) setLimit((n) => n + 300);
                   } : undefined}
                   onSend={async (t, att) => { await api.send(target, t, att); }}
                   onCancel={() => api.cancel(target).catch(() => {})}
                   onPatch={(b) => api.patch(target, b).catch(() => {})}
                   onSwitch={setSwitching}
                   onDecide={(id, ok) => api.decide(id, ok).catch(() => {})}
                   device={robot && <DeviceTerminal r={robot} all={s.resources} />} />
      </div>
      {settingsOpen && <SettingsModal onClose={() => setSettingsOpen(false)} />}
      {replacing && s.sessions[replacing] && (
        <NewPersonModal sessionKey={replacing} n={tenure(s.sessions[replacing]).n} onClose={() => setReplacing(null)}
                        who={replacing === SECRETARY ? "秘书" : s.sessions[replacing].label ?? replacing} />
      )}
      {updateOpen && <UpdateModal info={update} onChecked={setUpdate} onClose={() => setUpdateOpen(false)} />}
      {adopting && targetLab && roleObj && <AdoptModal lab={targetLab} role={roleObj} onClose={() => setAdopting(false)} />}
      {switching && s.sessions[target] && (
        <SwitchModal who={target === SECRETARY ? "秘书" : roleObj?.title ?? "这个岗位"} catalog={s.catalog} to={switching}
                     from={{ provider: s.sessions[target].provider, model: s.sessions[target].model, effort: s.sessions[target].effort }}
                     onClose={() => setSwitching(null)}
                     onConfirm={async (handoff) => {
                       await api.switchVendor(target, { ...switching, handoff }).catch(() => {});
                       setSwitching(null);
                       syncState();
                     }} />
      )}
    </div>
    )}
    <TooltipLayer />
    {!splashGone && <Splash leaving={ready} error={coreError} />}
    <WindowControls />
    </>
  );
}
