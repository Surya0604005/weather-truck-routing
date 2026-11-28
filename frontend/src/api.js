// All talking to the Django backend happens in this file.

// Empty in development (the Vite proxy forwards /api). On Vercel it is the backend URL.
const BASE_URL = import.meta.env.VITE_API_URL || "";

// The backend answers validation problems like {"details": {"load_lbs": ["..."]}}.
// This flattens that into one readable sentence.
function describeError(data, status) {
  if (!data) return `The server had a problem (HTTP ${status}).`;
  if (data.details) {
    return Object.entries(data.details)
      .map(([field, messages]) => `${field.replace(/_/g, " ")}: ${[].concat(messages).join(" ")}`)
      .join("  ");
  }
  return data.error || `The server had a problem (HTTP ${status}).`;
}

async function post(path, body, signal) {
  let response;
  try {
    response = await fetch(`${BASE_URL}/api${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error.name === "AbortError") throw error; // we cancelled it on purpose, let the caller ignore it
    throw new Error("Could not reach the server. Check that the backend is running.");
  }

  let data = null;
  try {
    data = await response.json();
  } catch {
    // the body wasn't JSON - describeError handles data === null
  }
  if (!response.ok) throw new Error(describeError(data, response.status));
  return data;
}

export const planTrip = (values, signal) => post("/plan/", values, signal);
export const fetchHeatmap = (values, signal) => post("/heatmap/", values, signal);
