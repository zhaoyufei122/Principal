/** Colors are CSS variables (see src/index.css) so light/dark are separate, hand-picked themes. */
const v = (name) => `rgb(var(--${name}) / <alpha-value>)`;
/** A glass surface: its own opacity (--name-a) times whatever the class asks for. */
const g = (name) => `rgb(var(--${name}) / calc(<alpha-value> * var(--${name}-a)))`;
module.exports = {
  content: ["./index.html", "./avatar.html", "./src/**/*.{ts,tsx}"],
  darkMode: ["class"],
  theme: {
    extend: {
      colors: {
        bg: v("bg"), panel: g("panel"), sunken: g("sunken"), line: g("line"), pop: v("popc"),
        ink: v("ink"), ink2: v("ink2"), muted: v("muted"),
        accent: v("accent"), "accent-soft": v("accent-soft"),
        human: v("human"), "human-soft": v("human-soft"),
        serious: v("serious"), critical: v("critical"), good: v("good"),
      },
      borderRadius: { xl: "14px", "2xl": "18px" },
      boxShadow: { card: "0 1px 2px rgb(0 0 0 / 0.04), 0 4px 16px rgb(0 0 0 / 0.04)" },
      fontFamily: {
        sans: ["Geist", "Noto Sans CJK SC", "Noto Sans SC", "PingFang SC", "system-ui", "sans-serif"],
        mono: ["GeistMono", "DejaVu Sans Mono", "Noto Sans Mono CJK SC", "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};
