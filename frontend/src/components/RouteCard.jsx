import { LEVELS, ROUTE_COLORS } from "../risk";
import { formatDuration, formatMiles, formatTime } from "../format";
import RiskBar from "./RiskBar.jsx";

export default function RouteCard({ route, selected, onSelect }) {
  const worst = LEVELS[route.stats.worst_level];
  const color = ROUTE_COLORS[route.id % ROUTE_COLORS.length];

  return (
    <button
      type="button"
      className={`route-card${selected ? " selected" : ""}`}
      onClick={onSelect}
      aria-pressed={selected}
    >
      <div className="route-head">
        <span className="route-badge" style={{ background: color }}>
          {route.name.slice(-1)}
        </span>
        <div className="route-title">
          <strong>{route.name}</strong>
          {route.via.length > 0 && <span className="via">via {route.via.join(", ")}</span>}
        </div>
        {route.recommended && <span className="tag-best">Recommended</span>}
      </div>

      <div className="route-numbers">
        <div>
          <b>{formatMiles(route.distance_miles)}</b>
          <span>distance</span>
        </div>
        <div>
          <b>{formatDuration(route.duration_s)}</b>
          <span>driving time</span>
        </div>
        <div>
          <b>{formatTime(route.arrival)}</b>
          <span>arrival</span>
        </div>
      </div>

      <RiskBar milesByLevel={route.stats.miles_by_level} />

      <div className="route-risk">
        <span>
          Severe or worse <b>{formatMiles(route.stats.severe_miles)}</b>
        </span>
        <span>
          High <b>{formatMiles(route.stats.high_miles)}</b>
        </span>
        <span>
          Average risk <b>{route.stats.avg_risk.toFixed(2)}</b>
        </span>
        <span className="chip" style={{ background: worst.color, color: worst.textColor }}>
          Worst: {worst.label}
        </span>
      </div>
    </button>
  );
}
