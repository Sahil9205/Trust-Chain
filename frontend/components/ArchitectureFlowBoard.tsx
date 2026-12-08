/**
 * Board-game style S-path for the decision pipeline (Architecture page).
 * Decorative layout of real pipeline stages — labels match the engine, not filler.
 */

export type FlowTile = {
  step: string;
  title: string;
  out: string;
};

const TILE_TONES = [
  "bg-[#830000] text-white",
  "bg-[#5c2a1a] text-white",
  "bg-[#bc0202] text-white",
  "bg-[#1f6b45] text-white",
  "bg-[#1a0a08] text-white",
  "bg-[#830000] text-white",
  "bg-[#a01010] text-white",
  "bg-[#412d15] text-white",
  "bg-[#bc0202] text-white",
  "bg-[#1f6b45] text-white",
] as const;

function NodeDisk({ label }: { label: string }) {
  return (
    <div
      className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full border-2 border-foreground bg-foreground text-center text-[10px] font-bold leading-tight text-white sm:h-16 sm:w-16 sm:text-xs"
      aria-hidden
    >
      {label}
    </div>
  );
}

function Junction() {
  return (
    <div
      className="mx-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border-2 border-foreground bg-white sm:h-9 sm:w-9"
      aria-hidden
    >
      <span className="h-2 w-2 rounded-full bg-accent" />
    </div>
  );
}

function Tile({ item, tone }: { item: FlowTile; tone: string }) {
  return (
    <div
      className={`flex min-h-[4.5rem] min-w-0 flex-1 flex-col justify-center rounded-2xl px-3 py-2 sm:min-h-[5rem] sm:px-4 ${tone}`}
      title={`You get: ${item.out}`}
    >
      <p className="font-mono text-[10px] font-bold opacity-80 sm:text-xs">Step {item.step}</p>
      <p className="text-xs font-semibold leading-snug sm:text-sm">{item.title}</p>
    </div>
  );
}

function Row({
  items,
  reverse,
  toneOffset,
}: {
  items: FlowTile[];
  reverse?: boolean;
  toneOffset: number;
}) {
  return (
    <div
      className={`flex w-full items-center gap-1 sm:gap-1.5 ${reverse ? "flex-row-reverse" : "flex-row"}`}
    >
      {items.map((item, i) => (
        <div key={item.step} className="flex min-w-0 flex-1 items-center gap-1 sm:gap-1.5">
          {i > 0 ? <Junction /> : null}
          <Tile item={item} tone={TILE_TONES[(toneOffset + i) % TILE_TONES.length]} />
        </div>
      ))}
    </div>
  );
}

function Bend({ side }: { side: "right" | "left" }) {
  return (
    <div
      className={`flex ${side === "right" ? "justify-end pr-4" : "justify-start pl-4"}`}
      aria-hidden
    >
      <div className="flex h-10 w-16 items-center justify-center rounded-2xl border-2 border-foreground bg-[#f0e4e4] sm:h-12 sm:w-20">
        <span className="text-lg font-bold text-foreground">{side === "right" ? "↓" : "↓"}</span>
      </div>
    </div>
  );
}

export function ArchitectureFlowBoard({ tiles }: { tiles: readonly FlowTile[] }) {
  const list = [...tiles];
  const row1 = list.slice(0, 3);
  const row2 = list.slice(3, 6);
  const row3 = list.slice(6, 10);

  return (
    <div className="overflow-x-auto">
      <div className="min-w-[640px] space-y-2 p-1 sm:min-w-0 sm:p-2">
        {/* Tier 1 — left to right */}
        <div className="flex items-center gap-1 sm:gap-2">
          <NodeDisk label={"IN"} />
          <Junction />
          <div className="min-w-0 flex-1">
            <Row items={row1} toneOffset={0} />
          </div>
        </div>

        <Bend side="right" />

        {/* Tier 2 — right to left */}
        <div className="flex items-center gap-1 sm:gap-2">
          <div className="min-w-0 flex-1">
            <Row items={row2} reverse toneOffset={3} />
          </div>
          <Junction />
          <NodeDisk label={"ENG"} />
        </div>

        <Bend side="left" />

        {/* Tier 3 — left to right */}
        <div className="flex items-center gap-1 sm:gap-2">
          <NodeDisk label={"OUT"} />
          <Junction />
          <div className="min-w-0 flex-1">
            <Row items={row3} toneOffset={6} />
          </div>
          <Junction />
          <NodeDisk label={"END"} />
        </div>

        <div className="mt-4 grid gap-3 border-t border-border pt-4 sm:grid-cols-2">
          <p className="text-sm leading-relaxed text-muted">
            Path reads like a board: <span className="font-semibold text-foreground">IN</span>{" "}
            application → engine stages across the middle →{" "}
            <span className="font-semibold text-foreground">END</span> with a label, trace, and
            audit hash. Hover a tile for “You get…”.
          </p>
          <p className="text-sm leading-relaxed text-muted">
            Colours are TrustChain ink / maroon / refer / approve — not decorative filler. Detail
            for each step sits in the list below the board.
          </p>
        </div>
      </div>
    </div>
  );
}
