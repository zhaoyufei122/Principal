import React from "react";
import ReactDOM from "react-dom/client";
import { AvatarPreview } from "./components/AvatarPreview";
import { THEMES } from "./components/Sidebar";
import { TooltipLayer } from "./components/Tooltip";
import { useTheme } from "./theme";
import "./index.css";

/** avatar.html: the secretary's states and cores on a page of their own (npm run dev → /avatar.html, or open
 *  dist/avatar.html after a build). Needs no core running. */
function Page() {
  const [theme, setTheme] = useTheme();
  return (
    <div className="min-h-full px-4 py-7">
      <div className="mx-auto max-w-[980px]">
        <header className="mb-5 flex items-end justify-between gap-4">
          <div>
            <h1 className="text-[20px] font-semibold tracking-tight">秘书形象预览</h1>
            <p className="mt-0.5 text-[12px] text-muted">Principal Secretary Visual System V1 · 八种状态、五种 AI Core。APP 里的秘书只随真实事件变化。</p>
          </div>
          <div className="flex rounded-lg bg-sunken p-0.5">
            {THEMES.map(({ id, label, Icon }) => (
              <button key={id} title={label} onClick={() => setTheme(id)}
                      className={`rounded-md p-1.5 ${theme === id ? "bg-panel text-ink shadow-sm" : "text-muted hover:text-ink"}`}>
                <Icon className="h-3.5 w-3.5" />
              </button>
            ))}
          </div>
        </header>
        <div className="rounded-2xl bg-panel p-5 shadow-card ring-1 ring-line"><AvatarPreview /></div>
      </div>
      <TooltipLayer />
    </div>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(<React.StrictMode><Page /></React.StrictMode>);
