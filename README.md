# Weather-aware truck routing

A React + Django web app that helps a truck driver pick the safest of three routes, based on the
weather the truck will actually meet (at its estimated arrival time at each point), the weight of the load,
and the travel time.

**What it does**

1. You enter an origin, destination, departure time and load weight.
2. The backend finds up to **3 different routes**.
3. It places **checkpoints every 10 / 25 / 50 miles** (your choice) and works out the truck's **ETA** at each one.
4. It asks Open-Meteo for the forecast **for the hour of that ETA** and classifies the risk with the provided rules
   (including the load rules).
5. It **recommends** a route and explains why.
6. The map shows every route, every checkpoint (coloured by risk, with ETA and weather in a popup), and a
   **weather heatmap with a 0 to 48 hour slider**.

---

## File structure

```
weather-truck-routing/
├── README.md
├── docs/
│   └── LOOM_SCRIPT.md              talking points for the walkthrough video
│
├── backend/                        Django + Django REST framework
│   ├── manage.py
│   ├── requirements.txt
│   ├── .env.example                every setting, all optional
│   ├── config/                     Django project (settings, urls, wsgi)
│   └── trips/                      the one app
│       ├── urls.py                 /api/health/  /api/plan/  /api/heatmap/
│       ├── views.py                thin: validate -> call planner -> return JSON
│       ├── serializers.py          input validation
│       ├── services/               <- all the real logic lives here
│       │   ├── risk.py             thresholds + load rules -> risk level of ONE checkpoint
│       │   ├── recommend.py        route statistics + ranking + "why this route" text
│       │   ├── geo.py              distances, checkpoints, overlap check, line simplifying
│       │   ├── geocoding.py        place name -> coordinates (Nominatim, Open-Meteo backup)
│       │   ├── routing.py          3 routes from OSRM or HERE (+ detour logic)
│       │   ├── weather.py          Open-Meteo hourly forecast, batching, caching, units
│       │   ├── planner.py          ties it all together (plan_trip, plan_heatmap)
│       │   └── errors.py           errors that know their own HTTP status
│       └── tests/                  82 tests
│
└── frontend/                       React (Vite) + Leaflet
    ├── package.json  vite.config.js  index.html  .env.example
    └── src/
        ├── main.jsx  App.jsx       state + layout
        ├── api.js                  all calls to the backend
        ├── risk.js  format.js      colours/levels and text formatting
        ├── leafletGlobal.js        tiny shim that leaflet.heat needs
        ├── styles.css
        └── components/
            ├── TripForm.jsx        the input form
            ├── RouteCard.jsx       summary card for one route
            ├── RiskBar.jsx         stacked "miles at each risk level" bar
            ├── CheckpointTable.jsx table of checkpoints for the selected route
            ├── MapView.jsx         map, route lines, checkpoint dots
            ├── HeatLayer.jsx       the heatmap layer
            └── HeatControls.jsx    time slider + toggles
```

---

## Run it on your computer

You need **Python 3.10+** and **Node 18+**. No API keys are required.

### 1. Backend (terminal 1)

```bash
cd backend
python -m venv venv

# activate it:
#   Windows:      venv\Scripts\activate
#   Mac / Linux:  source venv/bin/activate

pip install -r requirements.txt
python manage.py runserver
```

Check it: open http://localhost:8000/api/health/ , you should see `{"status": "ok"}`.

### 2. Frontend (terminal 2)

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 and press **Compare routes**. The Vite dev server forwards `/api` requests to
Django, so there is nothing to configure.

### 3. Run the tests

```bash
cd backend
python manage.py test          # all 82 tests
python -m unittest trips.tests.test_risk -v      # just the risk rules
```

### Optional: real truck routing with HERE

By default the app uses the free OSRM server, which is a **car** router. For true truck routing:

1. Create a free account at https://platform.here.com and make an API key.
2. Copy `backend/.env.example` to `backend/.env` and set `HERE_API_KEY=your-key`.
3. Restart Django. The provider switches to HERE automatically and the "car router" warning disappears.

---

## Settings (environment variables)

| Variable | Default | What it does |
|---|---|---|
| `HERE_API_KEY` | empty | If set, HERE truck routing is used instead of OSRM |
| `ROUTING_PROVIDER` | auto | Force `osrm` or `here` |
| `CAR_TO_TRUCK_TIME_FACTOR` | `1.15` | OSRM drive times are multiplied by this (trucks are slower than cars) |
| `NOMINATIM_USER_AGENT` | demo name | Nominatim asks apps to identify themselves; add your project name and email |
| `WIND_METRIC` | `wind_speed_10m` | Use `wind_gusts_10m` for a stricter (gust-based) wind risk |
| `DJANGO_SECRET_KEY` / `DJANGO_DEBUG` / `DJANGO_ALLOWED_HOSTS` | dev values | Set these on the server |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173` | Frontend URL(s) allowed to call the API |
| `VITE_API_URL` (frontend) | empty | Backend URL for the deployed frontend |

---

## API

### `POST /api/plan/`
```json
{ "origin": "Dallas, TX", "destination": "Denver, CO",
  "departure": "2026-11-28T15:00:00Z", "load_lbs": 42000, "interval_miles": 25 }
```
Returns the three routes (path, checkpoints with ETA / weather / risk, statistics, rank), which route is
recommended and why, any warnings, and the `corridor` points the heatmap uses.

### `POST /api/heatmap/`
```json
{ "points": [[33.1, -96.9], ...], "departure": "2026-11-28T15:00:00Z", "load_lbs": 42000 }
```
Returns, for every point, the risk level (0 to 4) for each of the 49 hours from departure. The browser gets all
hours in one response, so dragging the slider never waits for the network.

Errors are `{"error": "readable message"}` with a fitting status (400 bad input, 404 place not found,
502 a routing / weather service is down).

---

## How the logic works

### Risk at a checkpoint (`risk.py`)
Wind, rain and snow are each classified Low / Moderate / High / Severe / No Travel using the thresholds from the
brief. The load rules then raise the **wind** level:

* 55 mph or more: No Travel for any load
* 45 to 54 mph and more than 30,000 lb: No Travel
* 35 to 44 mph and more than 40,000 lb: Severe

The checkpoint's risk is the **worst** of wind, rain and snow.

### Route statistics and recommendation (`recommend.py`)
Each checkpoint "owns" the stretch of road around it (half the gap to the previous checkpoint and half the gap to
the next), so the miles at each level add up exactly to the trip length. From that I compute Severe miles,
High miles, average risk (weighted by miles, scale 0 to 4) and driving time. Routes are sorted by:

1. fewest Severe miles
2. fewest High miles
3. lowest average risk
4. shortest travel time

### Decisions I made where the brief is open
* **Boundaries.** The brief's ranges overlap (0.25 in/hr is in both Moderate and High). A value exactly on a
  boundary goes to the **higher** level. The exceptions are where the brief itself says "greater than":
  exactly 1.00 in/hr rain and 3.0 in/hr snow are still Severe, and a load of exactly 30,000 / 40,000 lb does not
  trigger the load rules.
* **"Severe miles" includes No Travel miles**, because No Travel is worse than Severe.
* **A route with any No Travel miles ranks below every route without any.** No Travel means "do not drive there".
  If every route has some, the app warns the driver to consider another departure time.
* **ETA** assumes a constant average speed: `ETA = departure + (miles so far / total miles) x total driving time`.
* **Heatmap time** is hours after your departure (0 to 48), and the heat shows risk *for your load*, using the same
  rules as the routes, so the map and the route cards always agree.
* **Rain** is `rain + showers` from Open-Meteo, converted from mm to inches. **Snow** is converted from cm to inches.

### Getting three different routes (`routing.py`)
Providers often return only one or two alternatives, and OpenRouteService's public API only allows alternatives
under 100 km, which is useless for truck trips. So the code (1) asks the provider for alternatives, (2) removes any
route that shares more than 90% of its road with a route already kept, and (3) if fewer than 3 remain, routes
through a waypoint placed to the left and right of the middle of the fastest route, and keeps the results that are
different enough and not more than 60% slower.

### Keeping the map smooth
* Route lines are simplified (Ramer-Douglas-Peucker) from tens of thousands of points to a few hundred.
* Weather for all checkpoints of all routes is fetched in **one batched, parallel** request set and cached 30 minutes.
* The heatmap is fetched **once** (all 49 hours) after the routes are shown; the slider only swaps data in an
  existing heat layer.
* Leaflet draws on a canvas (`preferCanvas`), not hundreds of SVG elements.

---

## Known limitations (what I would do next)

* Driving time uses a constant average speed. No live traffic, no mandatory rest breaks (hours-of-service).
* OSRM is a car router: times are scaled by 1.15 and truck restrictions (low bridges, weight limits) are not
  respected. HERE mode fixes this for routing.
* Open-Meteo's free tier is limited (roughly 10,000 calls per day, and each location counts as a call), so a very
  busy public deployment would need a paid key or a Redis cache shared between servers.
* The cache lives in server memory, so it is per process and is lost on restart.
* Wind uses sustained 10 m wind speed. Gusts are what tip trucks; switch with `WIND_METRIC=wind_gusts_10m`.
* Heat blobs from nearby points add together, so a dense cluster of Moderate points can look hotter than any
  single point. The checkpoint colours and the route cards are the precise numbers, the heatmap is the overview.
* Times in the UI are shown in the viewer's own time zone, not the time zone of each checkpoint.

---

## Deploy

**Backend on Render** (free web service)
* New Web Service, connect the GitHub repo, **Root Directory** `backend`
* Build command: `pip install -r requirements.txt`
* Start command: `gunicorn config.wsgi --workers 2 --timeout 120`
  (the longer timeout leaves room for the detour logic on long trips)
* Environment: `DJANGO_DEBUG=0`, `DJANGO_SECRET_KEY=<long random text>`,
  `CORS_ALLOWED_ORIGINS=https://<your-frontend>.vercel.app`, `NOMINATIM_USER_AGENT=...`, optional `HERE_API_KEY`
* Render adds its own hostname to `ALLOWED_HOSTS` automatically. Free services sleep when idle, so the first
  request after a break can take about a minute.

**Frontend on Vercel**
* Import the repo, **Root Directory** `frontend` (the Vite preset is detected automatically)
* Environment variable: `VITE_API_URL=https://<your-backend>.onrender.com` (no trailing slash)
* Deploy, then put the Vercel URL into the backend's `CORS_ALLOWED_ORIGINS` and redeploy the backend.
