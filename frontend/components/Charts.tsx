export function BarList({ title, rows, orange }: {
  title: string;
  rows: { label: string; value: number }[];
  orange?: boolean;
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <div>
      <h3>{title}</h3>
      {rows.length === 0 && <p className="muted">No data yet.</p>}
      {rows.map((r) => (
        <div key={r.label} className="bar-row">
          <span>{r.label}</span>
          <div className="bar-track">
            <div className={`bar-fill${orange ? " orange" : ""}`}
              style={{ width: `${Math.round((r.value / max) * 100)}%` }} />
          </div>
          <b>{r.value}</b>
        </div>
      ))}
    </div>
  );
}
