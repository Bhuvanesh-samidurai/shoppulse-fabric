import { Agent, num, pct, Stat } from '../components/ui';
import type { AppData } from '../data/types';

/** A small worker. `path` is the CSS animation that walks them between stations. */
function Worker({ x, y, path, delay, carry }: { x: number; y: number; path: string; delay: number; carry?: boolean }) {
  return (
    <g transform={`translate(${x} ${y})`}>
      <g className={`worker ${path}`} style={{ animationDelay: `${delay}s` }}>
        <ellipse cx="0" cy="22" rx="11" ry="3" fill="#000" opacity=".12" />
        <path className="leg-a" d="M-3 10 L-6 21" stroke="#222" strokeWidth="4" strokeLinecap="round" />
        <path className="leg-b" d="M3 10 L6 21" stroke="#222" strokeWidth="4" strokeLinecap="round" />
        <rect x="-7" y="-6" width="14" height="18" rx="5" fill="var(--indigo)" />
        <rect x="-7" y="1" width="14" height="4" fill="#E69F00" />
        <circle cy="-13" r="7" fill="#f0c29b" />
        <path d="M-8 -15 a8 8 0 0 1 16 0 z" fill="#E69F00" />
        {carry && <rect x="4" y="-3" width="12" height="10" fill="#c9995f" stroke="#8a6534" />}
      </g>
    </g>
  );
}

const Box = ({ x, y }: { x: number; y: number }) => (
  <g transform={`translate(${x} ${y})`}>
    <rect width="18" height="15" fill="#c9995f" stroke="#8a6534" />
    <line x1="9" x2="9" y2="15" stroke="#8a6534" />
  </g>
);

export function WarehouseScene({ data, code, onBack }: { data: AppData; code: string; onBack: () => void }) {
  const w = data.warehouses.find((x) => x.code === code)!;
  const risk = data.riskOrders.filter((r) => r.warehouse === code);
  const highRisk = risk.filter((r) => r.riskBand === 'high').length;
  const reorder = data.reorder.filter((r) => r.warehouse === code && r.recommendedQty > 0);
  const stacked = (n: number, x: number, y: number) =>
    Array.from({ length: Math.min(n, 18) }, (_, i) => <Box key={i} x={x + (i % 6) * 21} y={y - Math.floor(i / 6) * 17} />);

  return (
    <div className="warehouse">
      <div className="toolbar">
        <button onClick={onBack}>← Back to the map</button>
        <h2>{w.name}</h2>
        <span className="muted">{w.city}</span>
      </div>
      <section className="card">
        <svg viewBox="0 0 960 470" className="floor enter" role="img"
          aria-label={`Inside ${w.name}: workers picking, packing and loading. ${w.in_warehouse} orders waiting, ${w.on_the_road} on the road.`}>
          <rect width="960" height="470" rx="14" fill="var(--cream)" />
          <rect y="300" width="960" height="170" fill="#e9dccf" />

          {/* display board */}
          <rect x="250" y="14" width="460" height="96" rx="10" fill="var(--indigo)" />
          <text x="480" y="36" textAnchor="middle" className="board-title">{w.name}</text>
          {[
            ['Orders', num(w.orders)], ['On time', pct(w.on_time_pct)], ['OTIF', pct(w.otif_pct)],
            ['Pick to ship', `${num(w.pick_to_ship_hours, 1)} h`], ['Stock units', num(w.stock_on_hand)],
          ].map(([label, value], i) => (
            <g key={label} transform={`translate(${296 + i * 92} 0)`}>
              <text y="72" textAnchor="middle" className="board-value">{value}</text>
              <text y="94" textAnchor="middle" className="board-label">{label}</text>
            </g>
          ))}

          {/* shelves */}
          {[40, 140].map((x) => (
            <g key={x}>
              <rect x={x} y="140" width="80" height="170" fill="none" stroke="#6b5b4d" strokeWidth="5" />
              {[180, 225, 270].map((y) => (
                <g key={y}><line x1={x} x2={x + 80} y1={y} y2={y} stroke="#6b5b4d" strokeWidth="4" />
                  <Box x={x + 8} y={y - 17} /><Box x={x + 34} y={y - 17} /><Box x={x + 56} y={y - 17} /></g>
              ))}
            </g>
          ))}
          <text x="130" y="135" textAnchor="middle" className="station">Picking shelves</text>

          {/* waiting orders */}
          <text x="330" y="258" textAnchor="middle" className="station">Waiting to ship: {w.in_warehouse}</text>
          {stacked(w.in_warehouse, 267, 292)}
          <rect x="260" y="308" width="140" height="10" fill="#6b5b4d" />

          {/* packing conveyor */}
          <rect x="430" y="300" width="270" height="22" rx="11" fill="#444" />
          <line x1="440" x2="690" y1="311" y2="311" stroke="#aaa" strokeWidth="6" strokeDasharray="10 12" className="belt" />
          {[0, 1, 2].map((i) => <g key={i} className="parcel" style={{ animationDelay: `${i * 2}s` }}><Box x={436} y={285} /></g>)}
          <text x="565" y="258" textAnchor="middle" className="station">Packing line</text>

          {/* dock and truck */}
          <rect x="730" y="130" width="200" height="190" fill="#cfd2ee" stroke="var(--indigo)" strokeWidth="4" />
          <g className="dock-truck">
            <rect x="760" y="230" width="110" height="70" rx="6" fill="#fff" stroke="var(--indigo)" strokeWidth="3" />
            <path d="M870 250 h30 l20 26 v24 h-50 z" fill="var(--indigo)" />
            <circle cx="786" cy="304" r="13" fill="#222" /><circle cx="892" cy="304" r="13" fill="#222" />
            <text x="815" y="272" textAnchor="middle" className="station">ShopPulse</text>
          </g>
          <text x="830" y="122" textAnchor="middle" className="station">Dock · on the road: {w.on_the_road}</text>

          <Worker x={130} y={340} path="walk-pick" delay={0} />
          <Worker x={150} y={400} path="walk-carry" delay={-3} carry />
          <Worker x={460} y={350} path="walk-pack" delay={-1} />
          <Worker x={610} y={350} path="walk-pack" delay={-2.5} />
          <Worker x={690} y={400} path="walk-load" delay={-2} carry />
        </svg>
        <p className="muted note">
          Figures on the board and counts are from the data up to {data.meta[0].lastOrderDate}. Workers and parcel movement are
          illustrative: there is no staff data. Warehouse events are simulated.
        </p>
      </section>
      <div className="row">
        <section className="card stats">
          <Stat label="Delivered orders" value={num(w.delivered)} />
          <Stat label="Open orders scored" value={num(risk.length)} />
          <Stat label="High late risk" value={num(highRisk)} />
          <Stat label="Products to reorder" value={num(reorder.length)} />
        </section>
        <Agent name="Floor helper">
          {highRisk > 0
            ? `${highRisk} open order${highRisk > 1 ? 's are' : ' is'} high risk here. Check the Risk orders tab.`
            : 'No open order is high risk here in the last batch score.'}{' '}
          {reorder.length} product{reorder.length === 1 ? '' : 's'} at or below the reorder point.
        </Agent>
      </div>
    </div>
  );
}
