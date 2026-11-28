import { HEAT_GRADIENT } from "../risk";

// The floating panel on the map: heatmap on/off, the 0-48 hour slider, and a colour key.
export default function HeatControls({
  status,
  error,
  hour,
  onHourChange,
  sliderTime,
  showHeat,
  onToggleHeat,
  showAllCheckpoints,
  onToggleCheckpoints,
  onRetry,
}) {
  const gradient = `linear-gradient(90deg, ${Object.values(HEAT_GRADIENT).join(", ")})`;

  return (
    <div className="heat-panel">
      <div className="heat-toggles">
        <label>
          <input type="checkbox" checked={showHeat} onChange={(e) => onToggleHeat(e.target.checked)} />
          Weather heatmap
        </label>
        <label>
          <input
            type="checkbox"
            checked={showAllCheckpoints}
            onChange={(e) => onToggleCheckpoints(e.target.checked)}
          />
          Checkpoints on all routes
        </label>
      </div>

      {status === "loading" && <p className="heat-status">Loading the 48 hour forecast grid.</p>}

      {status === "error" && (
        <p className="heat-status heat-error" role="alert">
          {error}{" "}
          <button type="button" className="link" onClick={onRetry}>
            Try again
          </button>
        </p>
      )}

      {status === "ready" && (
        <>
          <div className="slider-head">
            <span>
              Forecast <b>{hour === 0 ? "at departure" : `+${hour} h after departure`}</b>
            </span>
            <span>{sliderTime}</span>
          </div>
          <input
            type="range"
            min="0"
            max="48"
            step="1"
            value={hour}
            onChange={(e) => onHourChange(Number(e.target.value))}
            aria-label="Hours after departure"
            disabled={!showHeat}
          />
          <div className="heat-key">
            <span>Calm</span>
            <i style={{ background: gradient }} />
            <span>Dangerous for this load</span>
          </div>
        </>
      )}
    </div>
  );
}
