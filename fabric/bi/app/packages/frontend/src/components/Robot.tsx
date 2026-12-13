/** The app's helper robot: own drawing (squircle head, halo, visor, floating body), animated in CSS. */
export function Robot({ size = 64, thinking = false, label }: { size?: number; thinking?: boolean; label?: string }) {
  return (
    <svg viewBox="0 0 120 132" width={size} height={size * 1.1} className={thinking ? 'robot thinking' : 'robot'}
      role={label ? 'img' : undefined} aria-label={label} aria-hidden={label ? undefined : true}>
      <defs>
        <linearGradient id="bot-shell" x1="0" y1="0" x2="0.4" y2="1">
          <stop offset="0" stopColor="#ffffff" />
          <stop offset="1" stopColor="#b9c0ee" />
        </linearGradient>
        <linearGradient id="bot-visor" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#2b2d6e" />
          <stop offset="1" stopColor="#0b0d26" />
        </linearGradient>
      </defs>
      <ellipse cx="60" cy="126" rx="26" ry="4" className="bot-shadow" />
      <g className="bot-float">
        <ellipse cx="60" cy="12" rx="20" ry="5" className="bot-halo" />
        <rect x="14" y="46" width="10" height="24" rx="5" fill="#6c7ae0" />
        <rect x="96" y="46" width="10" height="24" rx="5" fill="#6c7ae0" />
        <rect x="20" y="24" width="80" height="62" rx="26" fill="url(#bot-shell)" />
        <rect x="30" y="35" width="60" height="38" rx="17" fill="url(#bot-visor)" />
        <path d="M38 41 q9 -5 22 -4" className="bot-gloss" />
        <g className="bot-eyes">
          <rect x="44" y="47" width="8" height="13" rx="4" />
          <rect x="68" y="47" width="8" height="13" rx="4" />
        </g>
        <path d="M52 66 q8 5 16 0" className="bot-mouth" />
        <path d="M34 92 H86 L74 118 Q60 124 46 118 Z" fill="url(#bot-shell)" />
        <circle cx="60" cy="103" r="8" fill="#2b2d6e" />
        <circle cx="60" cy="103" r="4" className="bot-core" />
        <circle cx="22" cy="101" r="7" fill="url(#bot-shell)" className="bot-hand" />
        <circle cx="98" cy="101" r="7" fill="url(#bot-shell)" className="bot-hand second" />
      </g>
    </svg>
  );
}
