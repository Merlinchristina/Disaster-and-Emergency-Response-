# Stage 2: Road Blockage Reporting and Alternative Routing

## Implementation Overview

Stage 2 extends the existing FastAPI, SQLite, React, and Leaflet disaster response platform with a Road Blockage Reporting and Alternative Routing module. It preserves all existing incidents, resources, allocations, and flood forecasting capabilities.

### Files Changed & Added
- `backend/road_blockage.py`: Additive database schema (`road_blockage_reports`, `road_blockage_audit`), Pydantic validation models, state machine transitions, audit logging, feed ingestion adapter, and routing engine adapter.
- `backend/main.py`: Lifespan startup hooks for blockage tables and mounting of the `/api/road-blockages` router.
- `backend/tests/test_road_blockage.py`: Comprehensive test suite covering report creation, coordinate validation, status transitions, audit logging, deduplication, bearer authentication, rate limiting, and avoidance fallbacks.
- `frontend/src/components/RoadBlockagePanel.tsx`: Dispatcher panel with manual blockage reporting, location coordinate auto-population, filters, verification actions, feed sync, and routing controls.
- `frontend/src/components/StatewideMap.tsx`: Leaflet map integration displaying blockage markers color-coded by status, popups, location click picker, and alternative route geometry overlay.
- `frontend/src/components/StatewideMap.css`: Styling for blockage markers, legend, panel forms, and route polylines.
- `reports/stage2_road_blockage_routing.md`: This documentation and setup guide.

---

## Database Changes

Two SQLite tables are created additively without modifying existing schemas:

1. `road_blockage_reports`:
   - `id`: INTEGER PRIMARY KEY AUTOINCREMENT
   - `road_segment`: TEXT NOT NULL
   - `location`: TEXT NOT NULL
   - `latitude`: REAL NOT NULL (validated within Tamil Nadu: 8.0 to 13.6)
   - `longitude`: REAL NOT NULL (validated within Tamil Nadu: 76.2 to 80.4)
   - `cause`: TEXT NOT NULL (flood, landslide, fallen tree, damaged bridge, accident, other)
   - `description`: TEXT DEFAULT ''
   - `severity`: TEXT NOT NULL (Low, Medium, High, Critical)
   - `evidence_reference`: TEXT DEFAULT ''
   - `reporter`: TEXT NOT NULL
   - `source`: TEXT NOT NULL (manual, official_feed, ai_candidate, etc.)
   - `observed_at`: TEXT NOT NULL
   - `reported_at`: TEXT NOT NULL
   - `verified_at`: TEXT DEFAULT NULL
   - `confidence`: REAL DEFAULT NULL
   - `status`: TEXT NOT NULL DEFAULT 'Reported' (`Reported`, `Under Verification`, `Confirmed Blocked`, `Reopened`, `Rejected`)
   - `is_automatic`: INTEGER NOT NULL DEFAULT 0

2. `road_blockage_audit`:
   - `id`: INTEGER PRIMARY KEY AUTOINCREMENT
   - `report_id`: INTEGER NOT NULL (FOREIGN KEY -> road_blockage_reports(id))
   - `old_status`: TEXT
   - `new_status`: TEXT NOT NULL
   - `changed_by`: TEXT NOT NULL
   - `note`: TEXT DEFAULT ''
   - `changed_at`: TEXT NOT NULL

---

## API Endpoints

All endpoints are mounted under `/api/road-blockages`:

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/config` | Returns configuration state (reporting enabled, feed enabled, routing enabled). Never exposes keys or credentials. |
| `GET` | `/` | Lists blockage reports with optional query filters (`status`, `cause`, `severity`, `source`). |
| `POST` | `/` | Creates a manual blockage report (starts in `Reported` state). Requires Bearer token. |
| `GET` | `/{report_id}` | Retrieves full detail and complete audit trail for a report. |
| `PATCH`| `/{report_id}/status?status=...` | Transitions report status with audit note and operator name. |
| `POST` | `/{report_id}/verify` | Confirms report from `Under Verification` to `Confirmed Blocked`. |
| `POST` | `/{report_id}/reopen` | Reopens a `Confirmed Blocked` road. |
| `POST` | `/ingest` | Pulls external HTTPS feed, deduplicating records within a 60-min window. |
| `POST` | `/route` | Submits origin, destination, vehicle type, and confirmed blockage IDs to routing engine. |

---

## Visual Marker Styles on Leaflet Map

Markers use distinctive visual styles per specification:
- **Red (`#dc2626`)**: Confirmed Blocked
- **Orange (`#ea580c`)**: Reported or Under Verification
- **Green (`#16a34a`)**: Reopened
- **Grey (`#6b7280`)**: Rejected

Popups display: Road name/segment, location, cause, severity, report time, source, verification time (if verified), confidence score (if automatic/AI), and status. Clear notices emphasize that unverified reports are not confirmed closures and that unknown roads remain uncertain.

---

## Routing Provider Setup & Configuration

By default, routing and feed ingestion are kept strictly disabled until configured via environment variables to prevent falsified routes or synthetic live feeds.

### Environment Variables
```powershell
# Required to perform manual reporting, verification, or routing calls:
$env:BLOCKAGE_OPERATOR_TOKEN = "your-secure-dispatcher-token"

# Optional: External Feed Ingestion
$env:BLOCKAGE_FEED_URL = "https://official-feed.example.gov.in/closures.json"
$env:BLOCKAGE_FEED_TOKEN = "optional-feed-token"

# Optional: Routing Provider
$env:ROUTING_PROVIDER_URL = "https://routing-engine.example.com/route"
$env:ROUTING_PROVIDER_TOKEN = "optional-routing-token"
$env:ROUTING_PROVIDER_SEGMENT_AVOIDANCE = "true"  # Must explicitly assert segment exclusion support
```

### Segment-Level Avoidance & Safety Rules
1. The backend passes all active `Confirmed Blocked` segments to the routing engine.
2. The engine must explicitly return `avoided_blockage_ids` confirming avoidance of all supplied blockages.
3. If an engine cannot guarantee segment exclusion, the system refuses to falsely claim avoidance and returns `dispatcher_review_required` (HTTP 409).
4. No route is guaranteed to be safe simply because an engine generated it; unknown roads remain unverified.

---

## Manual Testing Instructions

1. **Start Backend with Token:**
   ```powershell
   cd .\backend
   $env:BLOCKAGE_OPERATOR_TOKEN = "test-token"
   .\venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
   ```
2. **Start Frontend:**
   ```powershell
   cd .\frontend
   npm run dev
   ```
3. **Report a Blockage:**
   - Open the web application and navigate to the **Statewide map** section.
   - Enter `test-token` in the Road Blockage Panel.
   - Click **Pick location on map** and click any location within Tamil Nadu. Coordinates are auto-populated.
   - Fill in Road Name ("NH-45 Bridge"), Cause ("flood"), Severity ("Critical"), and submit.
   - Verify the orange unverified marker appears on the map.
4. **Verification & Audit:**
   - Select **Start verification** to transition to `Under Verification`.
   - Select **Confirm Blocked**. Verify the marker turns red and popup displays verification timestamp.
   - Query `GET /api/road-blockages/{id}` to verify the audit log entries.
5. **Reopening:**
   - Select **Reopen Road**. Verify marker turns green and it is excluded from future route avoidances.
6. **Routing & Dispatcher Warning:**
   - In the routing section, select an Incident and an Assigned Resource (or pick custom coordinates).
   - Click Calculate Route. Without a configured segment-avoidance provider, observe that the system truthfully alerts that routing is unavailable and requests dispatcher review rather than inventing a route.

---

## Offline Limitations & Credentials

- **Offline Mode:** Map tiles, routing, and external feed sync require internet connectivity. When offline, cached or local Leaflet tiles are required, and external routing calls fail safely with informative warnings.
- **Provider Licensing & Costs:** Commercial routing providers (Mapbox, Google Routes, HERE) incur per-request costs and often lack arbitrary segment exclusion out of the box. Open-source engines (e.g., custom OSRM/Valhalla with dynamic edge weighting) require hosting and road graph maintenance.
- **AI Detections:** AI/satellite-derived candidates are treated as unconfirmed candidates (`Reported`) and require human verification before being marked confirmed.
