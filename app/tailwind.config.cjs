/** Colors are CSS variables (see src/index.css) so light/dark are separate, hand-picked themes. */
const v = (name) => `rgb(var(--${name}) / <alpha-value>)`;
module.exports = {
  content: ["./index.html", "./avatar.html", "./src/**/*.{ts,tsx}"],
  darkMode: ["class"],
  theme: {
    extend: {
      colors: {
        bg: v("bg"), panel: v("panel"), sunken: v("sunken"), line: v("line"),
        ink: v("ink"), ink2: v("ink2"), muted: v("muted"),
        accent: v("accent"), "accent-soft": v("accent-soft"),
        human: v("human"), "human-soft": v("human-soft"),
        serious: v("serious"), critical: v("critical"), good: v("good"),
      },
      borderRadius: { xl: "14px", "2xl": "18px" },
      boxShadow: { card: "0 1px 2px rgb(0 0 0 / 0.04), 0 4px 16px rgb(0 0 0 / 0.04)" },
      fontFamily: {
        sans: ["Inter", "system-ui", "Noto Sans CJK SC", "Noto Sans SC", "PingFang SC", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "Noto Sans Mono CJK SC", "monospace"],
      },
    },
  },
  plugins: [],
};
