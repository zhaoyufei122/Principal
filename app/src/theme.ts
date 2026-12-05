import { useEffect, useState } from "react";

export type Theme = "light" | "dark" | "system";

const KEY = "principal.theme";

function load(): Theme {
  try {
    const v = localStorage.getItem(KEY);
    if (v === "light" || v === "dark" || v === "system") return v;
  } catch { /* storage unavailable */ }
  return "system";
}

/** Theme choice is a per-viewer convenience, so localStorage is fine; it falls back to the system theme. */
export function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(load);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () => {
      const dark = theme === "dark" || (theme === "system" && mq.matches);
      document.documentElement.classList.toggle("dark", dark);
      document.documentElement.classList.toggle("light", !dark);  // src/j.css: dark is its default
    };
    apply();
    mq.addEventListener("change", apply);
    try { localStorage.setItem(KEY, theme); } catch { /* ignore */ }
    return () => mq.removeEventListener("change", apply);
  }, [theme]);
  return [theme, setTheme];
}
