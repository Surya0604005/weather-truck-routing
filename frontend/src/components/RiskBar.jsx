import { LEVELS } from "../risk";

// A stacked bar: each coloured section is as wide as the miles at that risk level.
export default function RiskBar({ milesByLevel }) {
  const total = milesByLevel.reduce((sum, miles) => sum + miles, 0) || 1;

  // Text version for screen readers, e.g. "Low 80 miles, High 20 miles"
  const description = LEVELS.filter((l) => milesByLevel[l.id] > 0)
    .map((l) => `${l.label} ${Math.round(milesByLevel[l.id])} miles`)
    .join(", ");

  return (
    <div className="risk-bar" role="img" aria-label={description}>
      {LEVELS.map((level) =>
        milesByLevel[level.id] > 0 ? (
          <span
            key={level.id}
            style={{ width: `${(milesByLevel[level.id] / total) * 100}%`, background: level.color }}
            title={`${level.label}: ${Math.round(milesByLevel[level.id])} mi`}
          />
        ) : null
      )}
    </div>
  );
}
