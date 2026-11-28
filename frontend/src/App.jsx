import { useMemo, useRef, useState } from "react";
import { fetchHeatmap, planTrip } from "./api";
import { formatTime } from "./format";
import { HEAT_INTENSITY } from "./risk";
import TripForm from "./components/TripForm.jsx";
import RouteCard from "./components/RouteCard.jsx";
import CheckpointTable from "./components/CheckpointTable.jsx";
import MapView from "./components/MapView.jsx";
import HeatControls from "./components/HeatControls.jsx";
import { LEVELS } from "./risk";

export default function App() {
  // ----- state (everything the screen needs to remember) -----
  const [plan, setPlan] = useState(null);                 // answer from /api/plan/
  const [selectedId, setSelectedId] = useState(null);     // which route is highlighted
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const [heat, setHeat] = useState({ status: "idle", data: null, error: "" });
  const [hour, setHour] = useState(0);                    // slider position, 0-48
  const [showHeat, setShowHeat] = useState(true);
  const [showAllCheckpoints, setShowAllCheckpoints] = useState(false);

  // If the user submits again while the heatmap is still loading, cancel the old request.
  const heatRequest = useRef(null);

  async function loadHeatmap(result) {
    heatRequest.current?.abort();
    const controller = new AbortController();
    heatRequest.current = controller;

    setHeat({ status: "loading", data: null, error: "" });
    try {
      const data = await fetchHeatmap(
        { points: result.corridor, departure: result.departure, load_lbs: result.load_lbs },
        controller.signal
      );
      setHeat({ status: "ready", data, error: "" });
    } catch (err) {
      if (err.name === "AbortError") return; // replaced by a newer request - ignore
      setHeat({ status: "error", data: null, error: err.message });
    }
  }

  async function handleSubmit(values) {
    heatRequest.current?.abort();
    setLoading(true);
    setError("");
    setHeat({ status: "idle", data: null, error: "" });
    try {
      const result = await planTrip(values);
      setPlan(result);
      setSelectedId(result.recommended_route_id);
      setHour(0);
      loadHeatmap(result); // not awaited on purpose: routes show up first, heatmap follows
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  // The heat points for the current slider hour. useMemo = only recalculate when
  // the data or the hour changes, which keeps dragging the slider smooth.
  const heatPoints = useMemo(() => {
    if (!heat.data || !showHeat) return [];
    return heat.data.points
      .filter((p) => p.levels[hour] > 0) // Low (0) means nothing to draw
      .map((p) => [p.lat, p.lon, HEAT_INTENSITY[p.levels[hour]]]);
  }, [heat.data, hour, showHeat]);

  const selectedRoute = plan?.routes.find((r) => r.id === selectedId);
  const sliderTime = heat.data
    ? formatTime(new Date(new Date(heat.data.start).getTime() + hour * 3600 * 1000).toISOString())
    : "";

  // ----- what gets drawn -----
  return (
    <div className="app">
      <aside className="sidebar">
        <header className="brand">
          <h1>Weather-aware truck routing</h1>
          <p>Compare three routes by the weather the truck will actually meet, hour by hour.</p>
        </header>

        <TripForm onSubmit={handleSubmit} loading={loading} />

        {error && (
          <div className="notice notice-error" role="alert">
            {error}
          </div>
        )}

        {!plan && !error && !loading && (
          <p className="empty">Enter a trip above to compare three routes.</p>
        )}

        {plan && (
          <>
            <section className="recommendation" aria-live="polite">
              <h2>
                Recommended: {plan.routes.find((r) => r.recommended).name}
              </h2>
              <p>{plan.explanation}</p>
            </section>

            {plan.warnings.map((warning) => (
              <div className="notice" key={warning}>
                {warning}
              </div>
            ))}

            <div className="legend" aria-label="Risk colour key">
              {LEVELS.map((level) => (
                <span key={level.id} className="legend-item">
                  <i style={{ background: level.color }} />
                  {level.label}
                </span>
              ))}
            </div>

            <section className="route-list">
              {plan.routes.map((route) => (
                <RouteCard
                  key={route.id}
                  route={route}
                  selected={route.id === selectedId}
                  onSelect={() => setSelectedId(route.id)}
                />
              ))}
            </section>

            {selectedRoute && (
              <CheckpointTable route={selectedRoute} intervalMiles={plan.interval_miles} />
            )}
          </>
        )}
      </aside>

      <main className="map-wrap">
        <MapView
          plan={plan}
          selectedId={selectedId}
          onSelect={setSelectedId}
          heatPoints={heatPoints}
          showAllCheckpoints={showAllCheckpoints}
        />
        {plan && (
          <HeatControls
            status={heat.status}
            error={heat.error}
            hour={hour}
            onHourChange={setHour}
            sliderTime={sliderTime}
            showHeat={showHeat}
            onToggleHeat={setShowHeat}
            showAllCheckpoints={showAllCheckpoints}
            onToggleCheckpoints={setShowAllCheckpoints}
            onRetry={() => loadHeatmap(plan)}
          />
        )}
      </main>
    </div>
  );
}
