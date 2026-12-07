/** Soft plexus / constellation mesh behind the console. Decorative only. */
export function NetworkBackdrop() {
  return (
    <div
      className="pointer-events-none fixed inset-0 -z-10 overflow-hidden bg-white"
      aria-hidden
    >
      <svg
        className="h-full w-full opacity-[0.7]"
        xmlns="http://www.w3.org/2000/svg"
        preserveAspectRatio="xMidYMid slice"
      >
        <defs>
          <pattern
            id="tc-plexus"
            width="200"
            height="180"
            patternUnits="userSpaceOnUse"
          >
            <g stroke="#000000" strokeWidth="0.65" fill="#000000">
              <g strokeOpacity="0.18" fillOpacity="0.55">
                <line x1="12" y1="22" x2="48" y2="14" />
                <line x1="48" y1="14" x2="82" y2="42" />
                <line x1="82" y1="42" x2="40" y2="68" />
                <line x1="40" y1="68" x2="12" y2="22" />
                <line x1="82" y1="42" x2="128" y2="28" />
                <line x1="128" y1="28" x2="168" y2="58" />
                <line x1="168" y1="58" x2="142" y2="96" />
                <line x1="142" y1="96" x2="82" y2="42" />
                <line x1="40" y1="68" x2="72" y2="112" />
                <line x1="72" y1="112" x2="118" y2="132" />
                <line x1="118" y1="132" x2="142" y2="96" />
                <line x1="118" y1="132" x2="172" y2="152" />
                <line x1="12" y1="118" x2="40" y2="68" />
                <line x1="12" y1="118" x2="72" y2="112" />
                <line x1="168" y1="58" x2="192" y2="22" />
                <line x1="48" y1="14" x2="96" y2="6" />
                <line x1="96" y1="6" x2="128" y2="28" />
                <line x1="72" y1="112" x2="28" y2="152" />
                <line x1="28" y1="152" x2="72" y2="168" />
                <line x1="142" y1="96" x2="188" y2="108" />
                <line x1="188" y1="108" x2="172" y2="152" />
                <circle cx="12" cy="22" r="2" />
                <circle cx="48" cy="14" r="1.5" />
                <circle cx="82" cy="42" r="2.2" />
                <circle cx="40" cy="68" r="1.7" />
                <circle cx="128" cy="28" r="1.9" />
                <circle cx="168" cy="58" r="1.6" />
                <circle cx="142" cy="96" r="2" />
                <circle cx="72" cy="112" r="1.8" />
                <circle cx="118" cy="132" r="2.1" />
                <circle cx="172" cy="152" r="1.4" />
                <circle cx="12" cy="118" r="1.5" />
                <circle cx="192" cy="22" r="1.7" />
                <circle cx="96" cy="6" r="1.3" />
                <circle cx="28" cy="152" r="1.4" />
                <circle cx="72" cy="168" r="1.6" />
                <circle cx="188" cy="108" r="1.5" />
              </g>
              <g strokeOpacity="0.1" fillOpacity="0.35">
                <line x1="22" y1="158" x2="58" y2="142" />
                <line x1="58" y1="142" x2="96" y2="164" />
                <line x1="152" y1="10" x2="186" y2="44" />
                <line x1="6" y1="54" x2="30" y2="88" />
                <line x1="108" y1="70" x2="150" y2="78" />
                <line x1="64" y1="30" x2="100" y2="48" />
                <circle cx="22" cy="158" r="1.2" />
                <circle cx="58" cy="142" r="1.4" />
                <circle cx="96" cy="164" r="1.1" />
                <circle cx="152" cy="10" r="1.3" />
                <circle cx="186" cy="44" r="1.1" />
                <circle cx="6" cy="54" r="1.2" />
                <circle cx="30" cy="88" r="1" />
                <circle cx="108" cy="70" r="1.3" />
                <circle cx="150" cy="78" r="1.1" />
                <circle cx="64" cy="30" r="1.2" />
                <circle cx="100" cy="48" r="1" />
              </g>
            </g>
          </pattern>
        </defs>
        <rect width="100%" height="100%" fill="url(#tc-plexus)" />
      </svg>
      {/* Soft wash so the mesh stays behind content, not on top of it visually */}
      <div className="absolute inset-0 bg-gradient-to-b from-white/35 via-transparent to-white/60" />
    </div>
  );
}
