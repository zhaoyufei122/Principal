import { useEffect, useRef, useState } from "react";
import { CORE_GLOW, STATE_LABEL, type CoreModel, type SecState } from "../secretary";

const urls = (files: Record<string, string>) =>
  Object.fromEntries(Object.entries(files).map(([path, url]) => [path.split("/").pop()!.replace(".webp", ""), url]));
export const STATE_ART = urls(import.meta.glob("../assets/secretary/states/*.webp", { eager: true, query: "?url", import: "default" })) as Record<SecState, string>;
export const CORE_ART = urls(import.meta.glob("../assets/secretary/cores/*.webp", { eager: true, query: "?url", import: "default" })) as Record<CoreModel, string>;

/** Where the core floats, as its centre in the character's 2:3 frame: just outside her left shoulder (our
 *  right), clear of what each pose holds out. Moving between states it glides; the animations are in index.css (.sa-*). */
const CORE_AT: Record<SecState, [number, number]> = {
  idle: [0.96, 0.42], thinking: [0.96, 0.42], working: [0.96, 0.4], searching: [0.97, 0.4], delegating: [0.96, 0.42],
  waiting_approval: [0.96, 0.42], completed: [0.96, 0.44], error: [0.99, 0.28],
};
const CORE_SIZE = 0.19; // of the frame's width

let preloaded = false;
function preload() {
  if (preloaded) return;
  preloaded = true;
  for (const url of [...Object.values(STATE_ART), ...Object.values(CORE_ART)]) new Image().src = url;
}

/** A state shown for at least `min` ms, so a burst of quick steps does not make her flicker. */
function useSteady<T>(value: T, min: number): T {
  const [shown, setShown] = useState(value);
  const since = useRef(Date.now());
  useEffect(() => {
    if (value === shown) return;
    const t = setTimeout(() => { setShown(value); since.current = Date.now(); }, Math.max(since.current + min - Date.now(), 0));
    return () => clearTimeout(t);
  }, [value, shown, min]);
  return shown;
}

/** Old pictures fade out under the new one, then are dropped. */
function useLayers<T>(value: T): { v: T; id: number }[] {
  const [layers, setLayers] = useState([{ v: value, id: 0 }]);
  useEffect(() => {
    setLayers((ls) => (ls[ls.length - 1].v === value ? ls : [...ls.slice(-1), { v: value, id: ls[ls.length - 1].id + 1 }]));
  }, [value]);
  useEffect(() => {
    if (layers.length < 2) return;
    const t = setTimeout(() => setLayers((ls) => ls.slice(-1)), 520);
    return () => clearTimeout(t);
  }, [layers]);
  return layers;
}

/** The secretary in one of her eight states, with the AI Core of the model she runs on floating beside her.
 *  The two are separate pictures: changing the model swaps only the core. `size` is her height in px. */
export function SecretaryAvatar({ state, core, size = 160, className = "" }: {
  state: SecState; core: CoreModel; size?: number; className?: string;
}) {
  useEffect(preload, []);
  const shown = useSteady(state, 650);
  const figures = useLayers(shown);
  const cores = useLayers(core);
  const [x, y] = CORE_AT[shown];
  const glow = shown === "error" ? "#ef4444" : CORE_GLOW[core];
  return (
    <div className={`sa relative shrink-0 select-none ${className}`} data-state={shown}
         style={{ width: Math.round((size * 2) / 3), height: size }}>
      <div className="sa-shadow" />
      {figures.map((f, i) => (
        <img key={f.id} src={STATE_ART[f.v]} alt={i === figures.length - 1 ? `秘书 · ${STATE_LABEL[f.v]}` : ""} draggable={false}
             className={`sa-figure ${i < figures.length - 1 ? "sa-out" : figures.length > 1 ? "sa-in" : ""}`} />
      ))}
      <div className="sa-core" style={{ left: `${(x - CORE_SIZE / 2) * 100}%`, top: `calc(${y * 100}% - ${(CORE_SIZE / 2) * 100 * (2 / 3)}%)`,
                                        width: `${CORE_SIZE * 100}%`, ["--glow" as string]: glow }}>
        <div className="sa-core-glow" />
        <div className="sa-core-body">
          {cores.map((c, i) => (
            <img key={c.id} src={CORE_ART[c.v]} alt={i === cores.length - 1 ? `${c.v} core` : ""} draggable={false}
                 className={i < cores.length - 1 ? "sa-out" : cores.length > 1 ? "sa-in" : ""} />
          ))}
          <div className="sa-core-scan" style={{ ["--core" as string]: `url("${CORE_ART[core]}")` }} />
        </div>
      </div>
    </div>
  );
}
