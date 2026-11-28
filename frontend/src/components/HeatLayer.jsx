import { useEffect, useRef } from "react";
import { useMap } from "react-leaflet";
import "../leafletGlobal"; // must come first: it creates the global L that leaflet.heat needs
import "leaflet.heat";
import L from "leaflet";
import { HEAT_GRADIENT } from "../risk";

// A react-leaflet "layer" that draws the heat blobs.
// It renders nothing in React's own DOM - Leaflet draws on its own canvas.
export default function HeatLayer({ points }) {
  const map = useMap();
  const layerRef = useRef(null);

  // Create the layer once, remove it when this component goes away.
  useEffect(() => {
    layerRef.current = L.heatLayer([], {
      radius: 38,
      blur: 28,
      max: 1.0,
      minOpacity: 0.35,
      gradient: HEAT_GRADIENT,
    }).addTo(map);
    return () => {
      map.removeLayer(layerRef.current);
    };
  }, [map]);

  // When the slider moves we only swap the data - the layer itself stays, so it is fast.
  useEffect(() => {
    layerRef.current?.setLatLngs(points);
  }, [points]);

  return null;
}
