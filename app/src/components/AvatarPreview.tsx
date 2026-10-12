import { useEffect, useState } from "react";
import { CORE_LABEL, CORES, SEC_STATES, STATE_LABEL, type CoreModel, type SecState } from "../secretary";
import { CORE_ART, SecretaryAvatar } from "./SecretaryAvatar";

/** Try every state and core by hand. In the APP the secretary only changes with real events; this is for looking. */
export function AvatarPreview() {
  const [state, setState] = useState<SecState>("idle");
  const [core, setCore] = useState<CoreModel>("claude");
  const [size, setSize] = useState(300);
  const [auto, setAuto] = useState(false);
  useEffect(() => {
    if (!auto) return;
    const t = setInterval(() => setState((s) => SEC_STATES[(SEC_STATES.indexOf(s) + 1) % SEC_STATES.length]), 2600);
    return () => clearInterval(t);
  }, [auto]);
  const chip = (on: boolean) =>
    `rounded-lg px-2.5 py-1.5 text-[12px] ring-1 transition ${on ? "bg-accent-soft text-accent ring-accent/40" : "text-ink2 ring-line hover:bg-sunken"}`;

  return (
    <div className="space-y-5">
      <div className="grid gap-5 md:grid-cols-[minmax(0,1fr)_250px]">
        <div className="sa-stage relative flex min-h-[360px] items-end justify-center overflow-hidden rounded-2xl bg-sunken/50 px-4 pb-4 pt-10 ring-1 ring-line">
          <span className="absolute left-4 top-3.5 text-[11.5px] text-muted">{STATE_LABEL[state]} · {CORE_LABEL[core]} Core</span>
          <SecretaryAvatar state={state} core={core} size={size} />
        </div>
        <div className="space-y-4 text-[12px]">
          <div>
            <div className="mb-1.5 font-medium text-ink2">状态</div>
            <div className="grid grid-cols-2 gap-1.5">
              {SEC_STATES.map((s) => (
                <button key={s} onClick={() => { setAuto(false); setState(s); }} className={chip(s === state)}>{STATE_LABEL[s]}</button>
              ))}
            </div>
          </div>
          <div>
            <div className="mb-1.5 font-medium text-ink2">AI Core</div>
            <div className="flex flex-wrap gap-1.5">
              {CORES.map((c) => (
                <button key={c} onClick={() => setCore(c)} title={CORE_LABEL[c]} className={`${chip(c === core)} flex items-center gap-1.5 px-2`}>
                  <img src={CORE_ART[c]} alt="" className="h-5 w-5" /> {CORE_LABEL[c]}
                </button>
              ))}
            </div>
          </div>
          <label className="block">
            <div className="mb-1.5 flex justify-between font-medium text-ink2"><span>大小</span><span className="text-muted">{size}px</span></div>
            <input type="range" min={96} max={420} value={size} onChange={(e) => setSize(+e.target.value)} className="w-full accent-[rgb(var(--accent))]" />
          </label>
          <label className="flex items-center gap-2 text-ink2">
            <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} className="accent-[rgb(var(--accent))]" />
            自动轮播八种状态
          </label>
        </div>
      </div>

      <div>
        <div className="mb-2 text-[12px] font-medium text-ink2">全部状态（点一个切到上面）</div>
        <div className="grid grid-cols-4 gap-2">
          {SEC_STATES.map((s) => (
            <button key={s} onClick={() => { setAuto(false); setState(s); }}
                    className={`flex flex-col items-center rounded-xl pb-2 pt-3 ring-1 transition ${s === state ? "bg-accent-soft/60 ring-accent/40" : "bg-sunken/40 ring-line hover:bg-sunken"}`}>
              <SecretaryAvatar state={s} core={core} size={132} />
              <span className="mt-1 text-[11.5px] text-ink2">{STATE_LABEL[s]}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
