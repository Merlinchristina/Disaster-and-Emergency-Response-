# Stage 1 — Statewide GIS map

## Implementation

The dashboard now includes a reusable React Leaflet map workspace reachable through **Statewide map** in the sidebar. Its initial view covers Tamil Nadu rather than a single city, and the map supports pan, zoom, map-point selection, record search, and focus on a mapped record.

### Files created

- `frontend/src/components/StatewideMap.tsx` — map, real incident/resource markers, coordinate editor, visibility controls, legend, and manual GeoJSON risk overlay.
- `frontend/src/components/StatewideMap.css` — map workspace and responsive styling.
- `frontend/src/components/mapProviders.ts` — basemap URLs, attribution, statewide initial center, and coordinate bounds.
- `frontend/.env.example` — optional frontend API URL configuration example.
- `backend/tests/test_gis_coordinates.py` — migration, coordinate, endpoint, and validation tests.
- `reports/stage1_gis_map.md` — this implementation and verification report.

### Files modified

- `backend/main.py` — additive coordinate migration, optional create fields, bounds validation, coordinate update endpoints, and development CORS origins for ports 5173/5174.
- `frontend/src/App.tsx` — map navigation and dashboard integration, coordinate-aware types, and optional `VITE_API_BASE_URL`.
- `frontend/package.json` and `frontend/package-lock.json` — map dependencies.

### Dependencies

- `leaflet` 1.9.4
- `react-leaflet` 5.0.0
- `@types/leaflet` 1.9.22 (development dependency)

## Map providers and usage

Provider configuration is in `frontend/src/components/mapProviders.ts`.

| Layer | Provider and tile URL | Attribution and usage |
|---|---|---|
| Road map | OpenStreetMap standard tiles: `https://tile.openstreetmap.org/{z}/{x}/{y}.png` | Visible map attribution links to OpenStreetMap copyright. Follow the [OSM tile usage policy](https://operations.osmfoundation.org/policies/tiles/): tile service is best-effort, attribution and browser identification/referrer are required, normal caching must be respected, and bulk download/offline prefetch is not allowed. |
| Satellite | Esri World Imagery: `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}` | Tested public tiled World Imagery service; the configured endpoint did not require an API key in the browser test. Attribution follows the service metadata: Esri, Vantor, Earthstar Geographics, and the GIS User Community. Review the [service description and terms reference](https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer) and [Esri service terms](https://goto.arcgisonline.com/maps/World_Imagery) before deployment. No bulk downloads or offline reuse are implemented. |

The tile layer reports a readable error if tiles fail to load; operators can switch to the other provider. Neither layer is cached or downloaded by project code. A live internet connection is required.

No provider credentials are needed for the two tested URLs. If the application later adopts a credentialed tile service, add its private key through an environment variable and keep it out of committed frontend source; browser-visible credentials are not private secrets.

## Real records, coordinates, and persistence

The map reads the existing `GET /api/incidents` and `GET /api/resources` responses. Their existing records had names/text locations but no geographic coordinates; a town name is never interpreted as a coordinate. Records without valid coordinate pairs stay out of the marker layers and appear in **Unmapped records**.

Startup adds nullable `latitude` and `longitude` columns to existing incident and resource tables if absent. It does not update existing coordinates or delete/recreate rows. On the inspected project database, startup left all 3 incident rows and 3 resource rows in place; all 6 still have `NULL` coordinates until an operator maps them.

Operators can select an unmapped record, click its known location on the map or enter latitude/longitude, then explicitly save. The map uses:

- `PATCH /api/incidents/{incident_id}/coordinates`
- `PATCH /api/resources/{resource_id}/coordinates`

New incident/resource create requests also accept the optional `latitude` and `longitude` pair. Both must be supplied together or omitted together. Coordinates are checked for finite geographic ranges and the approximate Tamil Nadu bounds: latitude 8.0–13.6 and longitude 76.2–80.4. These are a rectangular operating bound, not a precise state-border polygon; validation errors state that constraint. Missing-record updates return HTTP 404.

Incident markers use severity colors and their popup includes title, type, severity, location, status, description, and creation time. Resource markers have distinct status colors; their popup includes name, type, location, quantity, status, and available/allocated quantities when present. Incident and resource marker layers can be toggled independently.

## Risk-zone layer

No risk polygons are bundled or generated. An operator can paste a GeoJSON `FeatureCollection` containing Polygon or MultiPolygon features with a numeric `risk_level` property of 1, 2, or 3. Rings must be closed and have at least four points; coordinates must fall within the approximate Tamil Nadu bounds. The manual in-memory layer has a separate toggle and a visible legend:

- Level 1 — Low Risk (green)
- Level 2 — Moderate Risk (amber)
- Level 3 — High Risk (red)

The interface labels these as demonstration-supplied zones, not official government classifications. The pasted layer is not persisted and clears on reload; risk-zone authoring, automated classification, and prediction integration are outside this stage.

## How to open and use the map

Start the backend and frontend in separate terminals:

```powershell
cd .\backend
.\venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

```powershell
cd .\frontend
npm run dev
```

Open the Vite URL and choose **Statewide map** in the sidebar. If a local API URL differs, copy `.env.example` to `.env.local`, set `VITE_API_BASE_URL`, and restart Vite.

To map an existing record:

1. Search/select it in the map’s record panel or choose it under **Unmapped records**.
2. Click its actual position on the map to populate both fields, or enter the coordinates manually.
3. Check the displayed location and use **Save coordinates**. The backend performs range and operating-bound validation before persisting.

For a new incident or resource, register it using the existing form, then locate and map it from the map panel. Coordinates can also be supplied to the existing POST APIs as a paired optional `latitude`/`longitude`.

## Verification performed

- `.\backend\venv\Scripts\python.exe -m unittest discover -s backend\tests -v` — **27 tests passed** (22 existing plus 5 GIS-coordinate tests).
- `.\backend\venv\Scripts\python.exe -m compileall -q backend scripts` — passed.
- `.\backend\venv\Scripts\python.exe -m pip check` — passed; no broken backend dependencies.
- From `frontend/`, `npm run lint` — passed.
- From `frontend/`, `npm run build` — passed (TypeScript and Vite production build).
- Browser checks at a 390 px viewport found no horizontal overflow. The map rendered with the OpenStreetMap attribution and the sidebar showed all six project records as unmapped; none were assigned guessed coordinates.
- On an isolated temporary database and a browser pointed at that API, the road layer loaded 6/6 visible tiles and the Esri imagery layer loaded 6/6 visible tiles. Switching basemaps changed the tile URL and attribution as expected.
- With explicitly test-labelled records in that isolated database, one incident marker and one resource marker rendered. Popup contents matched backend values. Hiding/showing the incident layer removed/restored markers.
- The map point picker populated coordinates, and saving an unmapped incident through the UI refreshed it into the marker layer. Another resource remained unmapped.
- A test-only GeoJSON polygon rendered with its level and legend; malformed JSON produced a readable error. No test polygon or test record was saved to the project database.
- An older-schema temporary SQLite database was migrated in tests: pre-existing incident and resource rows remained, nullable coordinate fields appeared, invalid/partial/out-of-bound coordinates were rejected, and missing IDs returned 404.
- The project database integrity check returned `ok`; it retained 3 incidents, 3 resources, and no allocation runs/recommendations/assignments. All its records remain unmapped until an operator supplies coordinates.

## Limitations and next work

- Existing project locations remain unmapped until their actual coordinates are verified and entered.
- Basemap availability and tile terms depend on external providers. OSM’s public tile service has no availability SLA; Esri’s current imagery license and attribution terms must be checked for the deployment context.
- Approximate rectangular Tamil Nadu bounds are used for coordinate checks; they do not establish that a point lies inside the legal state boundary.
- Risk zones are manual, in-memory GeoJSON only and are not official classifications, persisted data, or model predictions.
- No offline tiles, route optimization, automated risk classification, dispatch workflow changes, or forecast/GIS integration were added.
