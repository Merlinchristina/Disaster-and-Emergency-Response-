# Stage 3: Three-Level Disaster Risk-Zone Classification and Map Integration

## 1. Overview & Architecture

Stage 3 extends the **Real-Time Web-Based Disaster Response & Emergency Asset Dispatch Platform** with a robust, evidence-based Three-Level Risk-Zone Classification module and deep Leaflet map integration. It builds directly upon the existing SQLite, FastAPI, React, and Leaflet codebase, preserving all previous incident, resource, allocation, flood forecast, and road blockage capabilities.

### Risk Levels
- **Level 1: Low Risk (Green `#16a34a`)**: Minor impact zones with monitored runoff or advisory status.
- **Level 2: Moderate Risk (Orange `#ea580c`)**: Developing hazards, saturated soil, rising tributary levels, or potential access disruption.
- **Level 3: High Risk (Red `#dc2626`)**: Critical hazard areas, active flash flooding, breached embankments, or severe life-safety threats.
- **Inactive / Deactivated (Grey `#94a3b8`)**: Concluded, historical, or inactive hazard perimeters.

---

## 2. Implemented Files & Changes

### Backend
1. **[`backend/risk_zones.py`](../backend/risk_zones.py)** (New Module):
   - SQLite tables: `risk_zones` and `risk_zone_audit`.
   - Point-in-polygon ray casting (`point_in_polygon_geometry`) supporting GeoJSON `Polygon` and `MultiPolygon` geometries with exterior rings and interior exclusion holes.
   - Route path intersection algorithm (`path_crosses_polygon`) checking segment-bounding-box intersections and intermediate sub-segment interpolation.
   - Pydantic models for validation of geometries, closed linear rings, finite coordinates, Tamil Nadu bounding box compliance ($8.0^\circ$–$13.6^\circ$ N, $76.2^\circ$–$80.4^\circ$ E), and allowed status transitions.
   - Bearer-token authentication (`BLOCKAGE_OPERATOR_TOKEN`) and in-memory rate limiting (60 req/min).
2. **[`backend/main.py`](../backend/main.py)** (Modified):
   - Startup initialization: `initialize_risk_tables(conn)`.
   - Router registration: `app.include_router(risk_zones_router)`.
   - Automatic spatial enrichment: `GET /api/incidents` dynamically evaluates coordinates against active risk zones and enriches response records with `risk_level`, `risk_label`, `risk_zone_id`, and `risk_zone_name`.
3. **[`backend/road_blockage.py`](../backend/road_blockage.py)** (Modified):
   - Integrated route risk assessment: When calculating alternative routes, the system checks whether the route geometry intersects any active Level 3 High-Risk or Level 2 Moderate-Risk zones.
   - Returns `crossed_risk_zones`, `has_high_risk_zone`, and an explicit dispatcher warning banner (`risk_warning`).
4. **[`backend/tests/test_risk_zones.py`](../backend/tests/test_risk_zones.py)** (New Test Suite):
   - 7 dedicated tests covering valid creation, audit logging, invalid GeoJSON, ring closure enforcement, status lifecycle updates, point-in-polygon incident queries, route intersection warnings, and GeoJSON export.

### Frontend
1. **[`frontend/src/components/StatewideMap.tsx`](../frontend/src/components/StatewideMap.tsx)** (Modified):
   - Fetches active and recorded risk zones from `GET /api/risk-zones/geojson` on load and via periodic refresh.
   - Color-coded GeoJSON polygon rendering (Red for Level 3, Orange for Level 2, Green for Level 1, dashed/grey for Under Review / Deactivated).
   - Rich polygon popups displaying zone name, hazard type, risk level, status, evidence/source, and verification timestamp.
   - Interactive Risk Zone management controls: New Zone creation form, GeoJSON batch import, operator bearer token input, and risk-level/status filters.
   - Comprehensive legend explaining the three-level classification.
2. **[`frontend/src/components/RoadBlockagePanel.tsx`](../frontend/src/components/RoadBlockagePanel.tsx)** (Modified):
   - Enhanced `BlockageRoute` interface and route result box displaying warning banners whenever an alternative route enters or crosses high-risk zones.
3. **[`frontend/src/components/StatewideMap.css`](../frontend/src/components/StatewideMap.css)** (Modified):
   - Added styles for `.route-risk-alert`, `.route-risk-alert.high-risk`, and `.route-risk-alert.moderate-risk`.
4. **[`frontend/src/App.tsx`](../frontend/src/App.tsx)** & **[`App.css`](../frontend/src/App.css)** (Modified):
   - Extended `Incident` interface with `risk_level`, `risk_label`, and `risk_zone_name`.
   - Added Risk Level dropdown filter (`All`, `Level 3`, `Level 2`, `Level 1`, `Unzoned`) in the Incident Intelligence section.
   - Added **RISK ZONE** table column displaying color-coded risk badges (`.risk-badge.level-1`, `.level-2`, `.level-3`, `.unzoned`).

---

## 3. Database Schema Changes

### `risk_zones`
| Column | Type | Constraints / Description |
|---|---|---|
| `id` | INTEGER | PRIMARY KEY AUTOINCREMENT |
| `name` | TEXT | Zone name (e.g. Adyar Flood Basin) |
| `hazard_type` | TEXT | Flood, Landslide, Fire, Cyclone, Other |
| `risk_level` | INTEGER | CHECK (risk_level IN (1, 2, 3)) |
| `status` | TEXT | 'Active', 'Inactive', 'Under Review', 'Deactivated' |
| `description` | TEXT | Narrative context |
| `evidence_source` | TEXT | Authoritative source (e.g. CWC Gauge, IMD Alert, Field Team) |
| `assessment_notes`| TEXT | Dispatcher rationale |
| `geometry_json` | TEXT | Serialized GeoJSON Polygon or MultiPolygon |
| `created_at` | TEXT | ISO timestamp |
| `verified_at` | TEXT | ISO timestamp |
| `updated_at` | TEXT | ISO timestamp |

### `risk_zone_audit`
| Column | Type | Constraints / Description |
|---|---|---|
| `id` | INTEGER | PRIMARY KEY AUTOINCREMENT |
| `zone_id` | INTEGER | FOREIGN KEY -> risk_zones(id) |
| `from_status` | TEXT | Previous status (or NULL on creation) |
| `to_status` | TEXT | New status |
| `from_level` | INTEGER | Previous risk level |
| `to_level` | INTEGER | New risk level |
| `changed_by` | TEXT | Dispatcher or actor identifier |
| `note` | TEXT | Audit note |
| `changed_at` | TEXT | ISO timestamp |

---

## 4. API Endpoints

All endpoints are mounted under `/api/risk-zones`:

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/risk-zones` | List all risk zones with optional query filters: `status`, `risk_level`, `hazard_type`. |
| `GET` | `/api/risk-zones/geojson` | Returns zones formatted as a standard GeoJSON `FeatureCollection` (supports `?active_only=true`). |
| `GET` | `/api/risk-zones/{id}` | Retrieve single risk zone details including full immutable audit trail. |
| `POST` | `/api/risk-zones` | Create a risk zone and record initial audit event. Requires `Authorization: Bearer <token>`. |
| `PATCH`| `/api/risk-zones/{id}` | Update risk level, properties, or geometry. Audited. Requires Bearer token. |
| `POST` | `/api/risk-zones/{id}/deactivate` | Deactivates a zone. Audited. Requires Bearer token. |
| `GET` | `/api/risk-zones/assess/point` | Spatial query returning all active risk zones enclosing a specific `(latitude, longitude)` coordinate. |
| `GET` | `/api/risk-zones/assess/route` | Spatial query evaluating whether a route geometry intersects any active risk zones. |

---

## 5. Verification & Test Execution Results

All automated checks and builds were run in the project environment:

| Test Suite / Build Step | Command | Status | Details |
|---|---|:---:|---|
| **Backend Unit Tests** | `python -m unittest discover -s backend\tests -v` | **PASSED** | **45 of 45 tests passed** in 19.06s. Fully verifies flood forecasting, GIS coordinates, dispatch optimization, road blockages, and risk zones. |
| **Frontend Production Build** | `npm run build` | **PASSED** | TypeScript project typecheck and Vite bundle compiled cleanly in 337ms with 0 errors. |
| **Frontend Linting** | `npm run lint` | **PASSED** | ESLint verified all components with 0 errors and 0 warnings. |

---

## 6. Setup & Manual Testing Instructions

### Starting the Platform
1. **Backend (Terminal 1):**
   ```powershell
   cd .\backend
   $env:BLOCKAGE_OPERATOR_TOKEN = "dispatcher-secret"
   .\venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
   ```
2. **Frontend (Terminal 2):**
   ```powershell
   cd .\frontend
   npm run dev
   ```

### Manual Verification Steps
1. **Create a Risk Zone:**
   - Navigate to the **Statewide map** view.
   - Under **Risk zones & classification**, enter `dispatcher-secret` in the Operator bearer token field.
   - Click **+ New zone**.
   - Enter name ("Adyar High Water Basin"), Hazard ("Flood"), Risk Level ("Level 3 High"), and Evidence ("CWC Sensor #43").
   - Paste a valid closed polygon within Tamil Nadu coordinates:
     ```json
     {"type":"Polygon","coordinates":[[[80.15,13.00],[80.30,13.00],[80.30,13.15],[80.15,13.15],[80.15,13.00]]]}
     ```
   - Click **Save risk zone**. Observe the red Level 3 polygon rendered on the map.
2. **Incident Risk Classification:**
   - Register an incident with coordinates inside the polygon (e.g. `13.08, 80.25`).
   - Scroll down to **Incident intelligence**. Observe the new **RISK ZONE** column displaying `L3 High Risk`.
   - Test the Risk Level filter (`Level 3`, `Level 2`, `Level 1`, `Unzoned`).
3. **Route Crossing Warning:**
   - If a route is computed across this polygon corridor, observe that the route result panel displays a prominent `⚠️ WARNING: Route crosses an active Level 3 High-Risk zone! Dispatcher review recommended.` alert.
4. **Deactivation / Reassessment:**
   - Reassess or update zone status via `PATCH /api/risk-zones/{id}`. Deactivated zones turn grey (`#94a3b8`) and are excluded from active incident classifications.

---

## 7. Known Limitations & Real-World Dataset Considerations
- **Manual Assessment Foundation:** Risk zones rely on verified field reports, operator determinations, or authoritative data sources. Satellite imagery alone does not guarantee current flood depth or ground passability.
- **Routing Engine Avoidance:** While the system calculates geometric intersection warnings, automated routing polygon avoidance depends on whether the configured external routing engine supports arbitrary polygonal polygon avoidance.
