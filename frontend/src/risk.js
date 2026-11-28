// Risk levels. The numbers match the backend (RiskLevel in risk.py): 0 = Low ... 4 = No Travel.
export const LEVELS = [
  { id: 0, label: "Low", color: "#2E9E5B", textColor: "#FFFFFF" },
  { id: 1, label: "Moderate", color: "#E3B505", textColor: "#1B1B1B" },
  { id: 2, label: "High", color: "#F08A24", textColor: "#1B1B1B" },
  { id: 3, label: "Severe", color: "#D6303F", textColor: "#FFFFFF" },
  { id: 4, label: "No Travel", color: "#4A1259", textColor: "#FFFFFF" },
];

// One colour per route, so a card and its line on the map match.
export const ROUTE_COLORS = ["#2563EB", "#8B5CF6", "#64748B"];

// How "hot" each level looks on the heatmap (0 to 1). Low is 0, so it draws nothing.
export const HEAT_INTENSITY = [0, 0.3, 0.55, 0.8, 1];

// Colours the heat layer blends through, from mild to dangerous.
export const HEAT_GRADIENT = {
  0.2: "#E3B505",
  0.45: "#F08A24",
  0.7: "#D6303F",
  1.0: "#4A1259",
};
