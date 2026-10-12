/** Startup animation: the logo assembles itself — five seats drawn clockwise, then the principal's dot drops
 * into the gap at the top, then the name. It loops a gentle glow while the core is still starting. */

const SEATS = ["#327EFB", "#01B8DD", "#0CB888", "#8652FA", "#FB4698"]; // clockwise from top-right (BRAND.md)
const R = 32;

function arc(i: number): string {
  // five 44° seats with 20° gaps; the 60° gap left at the top is the principal's seat
  const a1 = ((-60 + i * 64) * Math.PI) / 180;
  const a2 = a1 + (44 * Math.PI) / 180;
  const p = (a: number) => `${(50 + R * Math.cos(a)).toFixed(2)} ${(50 + R * Math.sin(a)).toFixed(2)}`;
  return `M ${p(a1)} A ${R} ${R} 0 0 1 ${p(a2)}`;
}

export function Splash({ leaving = false, error }: { leaving?: boolean; error?: string }) {
  return (
    <div className={`splash drag fixed inset-0 z-50 grid place-items-center bg-bg text-ink ${leaving ? "splash-leave" : ""}`}>
      <div className="flex flex-col items-center">
        <svg viewBox="0 0 100 100" className="h-28 w-28 overflow-visible" aria-hidden="true">
          {SEATS.map((c, i) => (
            <path key={c} d={arc(i)} stroke={c} strokeWidth={9} strokeLinecap="round" fill="none"
                  pathLength={1} className="splash-seat" style={{ animationDelay: `${0.08 + i * 0.12}s` }} />
          ))}
          <circle cx={50} cy={50 - R + 1} r={7} fill="#FD9C00" className="splash-dot" />
        </svg>
        <div className="splash-name mt-6 text-center">
          <div className="text-[22px] font-semibold tracking-tight">Principal</div>
          <div className="mt-1 text-[12px] text-muted">One principal. Many agents.</div>
        </div>
        {error && (
          <div className="mt-8 w-[min(560px,90vw)] text-center">
            <div className="text-[14px] font-semibold">后台没能启动</div>
            <pre className="mt-2 max-h-64 overflow-auto rounded-xl bg-sunken p-3 text-left font-mono text-[11.5px] text-ink2">{error}</pre>
          </div>
        )}
      </div>
    </div>
  );
}
