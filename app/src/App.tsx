import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { api, connectEvents, initApi } from "./api";
import { ChatPanel, type ChatHandle } from "./components/ChatPanel";
import { HQ } from "./components/HQ";
import { Sidebar } from "./components/Sidebar";
import logo from "./assets/logo.png";
import { Divider, usePanes } from "./panes";
import { initialState, reducer } from "./store";
import { useTheme } from "./theme";
import type { CoreInfo } from "./types";

const SECRETARY = "secretary";

function Splash({ error }: { error?: string }) {
  return (
    <div className="grid h-screen place-items-center bg-bg text-ink">
      <div className="flex max-w-xl flex-col items-center gap-4 px-6 text-center">
        <img src={logo} className={`h-16 w-16 ${error ? "" : "animate-pulse"}`} alt="" />
        {error ? (
          <>
            <div className="text-[15px] font-semibold">后台没能启动</div>
            <pre className="max-h-72 w-full overflow-auto rounded-xl bg-sunken p-3 text-left font-mono text-[11.5px] text-ink2">{error}</pre>
          </>
        ) : (
          <div className="text-[13px] text-muted">正在启动…</div>
        )}
      </div>
    </div>
  );
}

export default function App() {
  const [info, setInfo] = useState<CoreInfo | null>(null);
  const [s, dispatch] = useReducer(reducer, initialState);
  const [theme, setTheme] = useTheme();
  const chat = useRef<ChatHandle>(null);
  const lastAccountsRefresh = useRef(0);
  const panes = usePanes();

  useEffect(() => { initApi().then(setInfo).catch((e) => setInfo({ error: String(e) })); }, []);

  const refreshAccounts = useCallback(async () => {
    lastAccountsRefresh.current = Date.now();
    dispatch({ type: "refreshing", value: true });
    try { dispatch({ type: "accounts", accounts: await api.refreshAccounts() }); }
    catch { /* keep last numbers */ }
    finally { dispatch({ type: "refreshing", value: false }); }
  }, []);

  useEffect(() => {
    if (!info || "error" in info) return;
    const resync = async () => {
      try {
        dispatch({ type: "state", data: await api.state() });
        dispatch({ type: "history", key: SECRETARY, rows: await api.history(SECRETARY) });
        dispatch({ type: "accounts", accounts: await api.accounts() });
      } catch { /* core restarting; the socket will retry */ }
    };
    const stop = connectEvents(
      (event) => {
        dispatch({ type: "event", event });
        // quota moves after every turn; refresh at most once a minute
        if (event.type === "session_state" && event.state === "idle" && Date.now() - lastAccountsRefresh.current > 60_000) {
          refreshAccounts();
        }
      },
      () => { dispatch({ type: "live", value: true }); resync(); },
      () => dispatch({ type: "live", value: false }),
    );
    const poll = setInterval(() => api.state().then((data) => dispatch({ type: "state", data })).catch(() => {}), 15_000);
    return () => { stop(); clearInterval(poll); };
  }, [info, refreshAccounts]);

  if (!info) return <Splash />;
  if ("error" in info) return <Splash error={info.error} />;

  return (
    <div className="flex h-screen bg-bg text-ink">
      <div style={{ width: panes.widths.left }} className="flex min-h-0 shrink-0 flex-col">
        <Sidebar accounts={s.accounts} refreshing={s.refreshing} onRefresh={refreshAccounts} theme={theme} setTheme={setTheme} />
      </div>
      <Divider onDrag={panes.dragLeft} onEnd={panes.commit} onReset={panes.resetLeft} />
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <HQ sessions={s.sessions} messages={s.messages} activity={s.activity} approvals={s.approvals}
            telegram={s.telegram} live={s.live}
            onDecide={(id, ok) => api.decide(id, ok).catch(() => {})} />
      </div>
      <Divider onDrag={panes.dragRight} onEnd={panes.commit} onReset={panes.resetRight} />
      <div style={{ width: panes.widths.right }} className="flex min-h-0 shrink-0 flex-col">
      <ChatPanel ref={chat} sessionKey={SECRETARY} title="秘书" session={s.sessions[SECRETARY]}
                 messages={s.messages[SECRETARY] ?? []} activity={s.activity[SECRETARY] ?? null}
                 approvals={s.approvals}
                 onSend={async (t) => { await api.send(SECRETARY, t); }}
                 onCancel={() => api.cancel(SECRETARY).catch(() => {})}
                 onPatch={(b) => api.patch(SECRETARY, b).catch(() => {})}
                 onDecide={(id, ok) => api.decide(id, ok).catch(() => {})} />
      </div>
    </div>
  );
}
