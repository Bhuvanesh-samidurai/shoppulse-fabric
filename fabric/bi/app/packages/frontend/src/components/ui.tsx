import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Robot } from './Robot';

export const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

export const pct = (v: number | null) => (v === null ? 'n/a' : `${(v * 100).toFixed(1)}%`);
export const num = (v: number | null, digits = 0) =>
  v === null ? 'n/a' : v.toLocaleString('en-GB', { minimumFractionDigits: digits, maximumFractionDigits: digits });

/** Tooltip next to a chart point; x and y are shares (0 to 1) of the plot. It turns left near the right edge. */
export function Tip({ x, y, title, value }: { x: number; y: number; title: string; value: string }) {
  return (
    <div className={`chart-tip${x > 0.6 ? ' left' : ''}`} style={{ left: `${x * 100}%`, top: `${y * 100}%` }} role="status">
      <span>{title}</span>
      <strong>{value}</strong>
    </div>
  );
}

/** The plot's real size in pixels, so a chart is drawn at that size and its text stays readable. */
export function usePlotSize(width: number, height: number) {
  const [el, ref] = useState<HTMLDivElement | null>(null);
  const [size, setSize] = useState({ W: width, H: height });
  useEffect(() => {
    if (!el) return;
    const observer = new ResizeObserver(() => {
      if (el.clientWidth && el.clientHeight) setSize({ W: el.clientWidth, H: el.clientHeight });
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [el]);
  return { ref, ...size };
}

export function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="stat">
      <span className="stat-value">{value}</span>
      <span className="stat-label">{label}</span>
    </div>
  );
}

/** Helper character that explains a panel from the data. An explainer, not a live model. */
export function Agent({ name, children }: { name: string; children: ReactNode }) {
  return (
    <aside className="agent">
      <Robot size={72} label={`${name}, a helper character`} />
      <div className="bubble">
        <strong>{name}</strong> <span className="muted">explainer, not live AI</span>
        <div>{children}</div>
      </div>
    </aside>
  );
}

/** Progress animation shown while a save call runs. The steps name what really happens. */
export function useProcessing() {
  const [steps, setSteps] = useState<string[] | null>(null);
  const [step, setStep] = useState(0);
  const timers = useRef<number[]>([]);
  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  function run<T>(labels: string[], call: () => Promise<T>, done: (result: T) => void, fail: (e: Error) => void) {
    const wait = reducedMotion() ? 0 : 650;
    setSteps(labels);
    setStep(0);
    call().then(
      (result) => {
        labels.forEach((_, i) => timers.current.push(window.setTimeout(() => setStep(i + 1), wait * (i + 1))));
        timers.current.push(window.setTimeout(() => { setSteps(null); done(result); }, wait * labels.length + 200));
      },
      (e: Error) => { setSteps(null); fail(e); },
    );
  }

  const overlay = steps && (
    <div className="processing" role="status" aria-live="polite">
      <svg viewBox="0 0 120 120" width="96" height="96" aria-hidden="true">
        <circle cx="60" cy="60" r="20" fill="var(--indigo)" />
        <g className="orbit">
          {[0, 1, 2, 3, 4, 5].map((i) => {
            const a = (i / 6) * Math.PI * 2;
            return (
              <g key={i}>
                <line x1="60" y1="60" x2={60 + 46 * Math.cos(a)} y2={60 + 46 * Math.sin(a)} stroke="var(--peri)" strokeWidth="1.5" />
                <circle cx={60 + 46 * Math.cos(a)} cy={60 + 46 * Math.sin(a)} r="7" fill="var(--peri)" />
              </g>
            );
          })}
        </g>
      </svg>
      <ol>
        {steps.map((s, i) => (
          <li key={s} className={i < step ? 'done' : i === step ? 'active' : ''}>{i < step ? '✓ ' : ''}{s}</li>
        ))}
      </ol>
    </div>
  );
  return { run, overlay, busy: steps !== null };
}
