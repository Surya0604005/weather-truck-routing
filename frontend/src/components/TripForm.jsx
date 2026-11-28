import { useState } from "react";
import { toLocalInputValue } from "../format";

// Default departure = the next full hour, so the form is valid straight away.
function defaultDeparture() {
  const next = new Date();
  next.setHours(next.getHours() + 1, 0, 0, 0);
  return toLocalInputValue(next);
}

const INTERVALS = [10, 25, 50];

export default function TripForm({ onSubmit, loading }) {
  // Each input is "controlled": React state holds its value.
  const [origin, setOrigin] = useState("Dallas, TX");
  const [destination, setDestination] = useState("Denver, CO");
  const [departure, setDeparture] = useState(defaultDeparture);
  const [load, setLoad] = useState(42000);
  const [interval, setInterval] = useState(25);

  function handleSubmit(event) {
    event.preventDefault(); // stop the browser from reloading the page
    onSubmit({
      origin: origin.trim(),
      destination: destination.trim(),
      // <input type="datetime-local"> has no timezone. new Date(...) reads it as the
      // user's local time and toISOString() converts it to UTC for the server.
      departure: new Date(departure).toISOString(),
      load_lbs: Number(load),
      interval_miles: interval,
    });
  }

  return (
    <form className="trip-form" onSubmit={handleSubmit}>
      <label>
        Origin
        <input value={origin} onChange={(e) => setOrigin(e.target.value)} required placeholder="City, state or address" />
      </label>

      <label>
        Destination
        <input value={destination} onChange={(e) => setDestination(e.target.value)} required placeholder="City, state or address" />
      </label>

      <div className="form-row">
        <label>
          Departure
          <input type="datetime-local" value={departure} onChange={(e) => setDeparture(e.target.value)} required />
        </label>

        <label>
          Load weight (lb)
          <input
            type="number"
            min="0"
            max="200000"
            step="500"
            value={load}
            onChange={(e) => setLoad(e.target.value)}
            required
          />
        </label>
      </div>

      <fieldset className="interval">
        <legend>Check the weather every</legend>
        <div className="segmented">
          {INTERVALS.map((miles) => (
            <label key={miles} className={interval === miles ? "active" : ""}>
              <input
                type="radio"
                name="interval"
                value={miles}
                checked={interval === miles}
                onChange={() => setInterval(miles)}
              />
              {miles} miles
            </label>
          ))}
        </div>
      </fieldset>

      <button type="submit" className="primary" disabled={loading}>
        {loading ? "Analysing routes and weather" : "Compare routes"}
      </button>
    </form>
  );
}
