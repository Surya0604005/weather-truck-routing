import { useEffect } from "react";
import { CircleMarker, MapContainer, Marker, Polyline, Popup, TileLayer, useMap } from "react-leaflet";
import L from "leaflet";
import { LEVELS, ROUTE_COLORS } from "../risk";
import { formatTime } from "../format";
import HeatLayer from "./HeatLayer.jsx";

// Leaflet's default marker images break with Vite, so Start/End are small HTML labels instead.
const startIcon = L.divIcon({ className: "pin", html: "<span>Start</span>", iconSize: [48, 24], iconAnchor: [24, 12] });
const endIcon = L.divIcon({ className: "pin", html: "<span>End</span>", iconSize: [48, 24], iconAnchor: [24, 12] });

// Zoom the map to fit all routes whenever a NEW plan arrives.
function FitToRoutes({ plan }) {
  const map = useMap();
  useEffect(() => {
    if (!plan) return;
    const everyPoint = plan.routes.flatMap((route) => route.path);
    map.fitBounds(L.latLngBounds(everyPoint), { padding: [50, 50] });
  }, [plan, map]);
  return null;
}

function CheckpointMarker({ checkpoint }) {
  const level = LEVELS[checkpoint.level];
  return (
    <CircleMarker
      center={[checkpoint.lat, checkpoint.lon]}
      radius={6}
      pathOptions={{ color: "#FFFFFF", weight: 2, fillColor: level.color, fillOpacity: 1 }}
    >
      <Popup>
        <div className="popup">
          <strong>
            Mile {Math.round(checkpoint.mile)}: {level.label}
          </strong>
          <div>ETA {formatTime(checkpoint.eta)}</div>
          <div>Wind {checkpoint.wind_mph.toFixed(0)} mph</div>
          <div>Rain {checkpoint.rain_in_hr.toFixed(2)} in/hr</div>
          <div>Snow {checkpoint.snow_in_hr.toFixed(2)} in/hr</div>
          {checkpoint.reasons.map((reason) => (
            <div key={reason} className="popup-reason">
              {reason}
            </div>
          ))}
        </div>
      </Popup>
    </CircleMarker>
  );
}

export default function MapView({ plan, selectedId, onSelect, heatPoints, showAllCheckpoints }) {
  // Draw the selected route LAST so it sits on top of the others.
  const routes = plan ? [...plan.routes].sort((a, b) => (a.id === selectedId) - (b.id === selectedId)) : [];

  return (
    // preferCanvas = draw lines and dots on one canvas instead of hundreds of SVG elements (faster)
    <MapContainer center={[39.5, -98.35]} zoom={4} preferCanvas className="map">
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />

      {plan && <FitToRoutes plan={plan} />}
      <HeatLayer points={heatPoints} />

      {routes.map((route) => {
        const selected = route.id === selectedId;
        return (
          <Polyline
            key={route.id}
            positions={route.path}
            pathOptions={{
              color: ROUTE_COLORS[route.id % ROUTE_COLORS.length],
              weight: selected ? 7 : 4,
              opacity: selected ? 0.95 : 0.55,
            }}
            eventHandlers={{ click: () => onSelect(route.id) }}
          />
        );
      })}

      {/* Checkpoints: only the selected route by default so the map stays readable */}
      {routes
        .filter((route) => showAllCheckpoints || route.id === selectedId)
        .flatMap((route) =>
          route.checkpoints.map((cp) => <CheckpointMarker key={`${route.id}-${cp.index}`} checkpoint={cp} />)
        )}

      {plan && <Marker position={[plan.origin.lat, plan.origin.lon]} icon={startIcon} />}
      {plan && <Marker position={[plan.destination.lat, plan.destination.lon]} icon={endIcon} />}
    </MapContainer>
  );
}
