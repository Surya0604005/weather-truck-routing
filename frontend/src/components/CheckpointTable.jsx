import { LEVELS } from "../risk";
import { formatTime } from "../format";

export default function CheckpointTable({ route, intervalMiles }) {
  return (
    <section className="checkpoints">
      <h2>
        {route.name} checkpoints, every {intervalMiles} miles
      </h2>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Mile</th>
              <th>ETA</th>
              <th>Wind</th>
              <th>Rain</th>
              <th>Snow</th>
              <th>Risk</th>
            </tr>
          </thead>
          <tbody>
            {route.checkpoints.map((cp) => {
              const level = LEVELS[cp.level];
              return (
                <tr key={cp.index} title={cp.reasons.join("\n")}>
                  <td>{Math.round(cp.mile)}</td>
                  <td>{formatTime(cp.eta)}</td>
                  <td>{cp.wind_mph.toFixed(0)} mph</td>
                  <td>{cp.rain_in_hr.toFixed(2)} in/h</td>
                  <td>{cp.snow_in_hr.toFixed(2)} in/h</td>
                  <td>
                    <span className="chip" style={{ background: level.color, color: level.textColor }}>
                      {level.label}
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
