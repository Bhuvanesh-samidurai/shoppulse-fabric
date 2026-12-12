import { useEffect, useRef, useState, type ReactNode } from 'react';

export const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

export const pct = (v: number | null) => (v === null ? 'n/a' : `${(v * 100).toFixed(1)}%`);
export const num = (v: number | null, digits = 0) =>
  v === null ? 'n/a' : v.toLocaleString('en-GB', { minimumFractionDigits: digits, maximumFractionDigits: digits });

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
      <svg viewBox="0 0 48 56" width="44" height="52" role="img" aria-label={`${name}, a helper character`}>
        <line x1="24" y1="4" x2="24" y2="12" stroke="var(--indigo)" strokeWidth="2" />
        <circle cx="24" cy="4" r="3" fill="var(--peri)" className="blink" />
        <rect x="6" y="12" width="36" height="28" rx="10" fill="var(--indigo)" />
        <circle cx="17" cy="25" r="4" fill="var(--cream)" className="eye" />
        <circle cx="31" cy="25" r="4" fill="var(--cream)" className="eye" />
        <path d="M17 33 q7 5 14 0" stroke="var(--cream)" strokeWidth="2" fill="none" />
        <rect x="14" y="42" width="20" height="12" rx="4" fill="var(--peri)" />
      </svg>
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
