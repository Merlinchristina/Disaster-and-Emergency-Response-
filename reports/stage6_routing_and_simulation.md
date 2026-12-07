# Stage 6: Alternative Routing, Manual Road-Blockage Integration, and Statewide Simulation Report

**Platform:** Real-Time Web-Based Disaster Response & Emergency Asset Dispatch Platform  
**Location:** `C:\Disaster response`  
**Date:** October 2026  
**Status:** Implemented and Verified (56/56 Tests Passing, Frontend Production Build Passing)

---

## 1. Alternative-Route Calculation & Licensing

### 1.1 Routing Provider Integration
- The routing adapter is implemented in `backend/routing_engine.py` and connected with the blockage routing handler in `backend/road_blockage.py` (`POST /api/road-blockages/route`).
- The routing engine integrates with the Open Source Routing Machine (OSRM) and OpenStreetMap road network data.
- **Licensing Terms**:
  - OpenStreetMap data is licensed under the **Open Database License (ODbL)** by the OpenStreetMap Foundation (OSMF).
  - Use of OSRM routing requires proper attribution: *"Map data © OpenStreetMap contributors"*, respecting OSMF usage policies and rate-limit guidelines.
  - The ResQCommand platform explicitly avoids bulk scraping or sending uncontrolled burst traffic to public community demo endpoints, enforcing timeout protections (8s) and clear headers (`User-Agent: ResQCommand-DisasterPlatform/1.0`).

### 1.2 Blocked Road-Segment Avoidance
- **Safety Buffer & Polyline Analysis**:
  - Implemented `haversine_distance_m` and `point_distance_to_segment_m` in `backend/routing_engine.py`.
  - When candidate routes are evaluated via `select_safe_alternative_route`, route segments are checked against confirmed blockage locations using a strict 75-meter buffer radius (`path_intersects_blockage`).
  - Routes intersecting any confirmed blockage point or segment within this buffer are strictly excluded.
- **Fail-Safe Dispatcher Review**:
  - If no candidate route can safely circumvent confirmed road closures, the backend returns HTTP 409 (`"The routing engine did not return a verified blockage-avoiding route. Dispatcher review is required."`).
  - The system never fabricates or hallucinates routes through unverified territory.

### 1.3 Safety Notice & Risk Zone Cross-Reference
- The calculated alternative route polyline is cross-referenced with Stage 3 Geographic Risk Zones (`backend/risk_zones.py`).
- If a route crosses an active Level 3 High-Risk zone (Red) or Level 2 Moderate-Risk zone (Orange), visual and textual warnings are immediately attached to the response payload (`crossed_risk_zones`, `risk_warning`).
- Crucially, the platform displays an explicit safety notice:
  > *"Route supplied by the configured provider; this system cannot guarantee current road safety. Unknown and unverified roads remain uncertain."*

---

## 2. Manual Road-Blockage Lifecycle Integration

### 2.1 Status Lifecycle & Auditing
- Confirmed blockage data adheres to the 5-state lifecycle:
  1. `Reported`
  2. `Under Verification`
  3. `Confirmed Blocked`
  4. `Reopened`
  5. `Rejected`
- All status transitions are validated and recorded with an immutable audit log (`road_blockage_status_history`) tracking:
  - Timestamp
  - Previous status & new status
  - Operator identity (`changed_by`)
  - Optional field notes
- Unverified reports (`Reported`, `Under Verification`) and `Reopened` roads are tracked as `uncertain_report_count` and are never treated as confirmed closures without operator verification.

### 2.2 Role-Based Access Control
- Submitting blockage reports, initiating verification, confirming blocks, and reopening roads require operator authentication (`BLOCKAGE_OPERATOR_TOKEN` via `Bearer` authorization) and are protected by rate limiting.

---

## 3. Offline Routing Preparation & Feasibility

### 3.1 Offline Routing Architecture Options
For field deployment during internet outages (Stage 5 PWA environment), online API-based routing becomes unavailable. The following architectures were evaluated:

1. **Embedded Local Routing Engine (Recommended Server Approach)**:
   - Deploy an offline instance of **OSRM** or **Valhalla** running locally on an on-premise emergency dispatch server or field vehicle gateway.
   - Pre-package regional extracts (e.g., Geofabrik Tamil Nadu extract: `tamil-nadu-latest.osm.pbf`, ~140 MB).
   - OSRM compiles this into static routing graphs (`.osrm`), enabling sub-millisecond local routing queries over local Wi-Fi without internet connectivity.
2. **Client-Side Vector Routing (Mobile/Browser Package)**:
   - WebAssembly-compiled routing (e.g., GraphHopper JS/Wasm or MapLibre Navigation).
   - Requires client caching of regional road graphs (~40–80 MB for prioritized highway networks).

### 3.2 Licensing & Compliance Constraints
- **Tile Usage Policies**: Standard OpenStreetMap tile servers prohibit bulk scraping or mass caching for offline use. 
- **Offline Data Sourcing**: Offline base maps must use self-hosted vector tiles (e.g., PMTiles / OpenMapTiles) or pre-packaged raster MBTiles built from OpenStreetMap data with appropriate ODbL attribution.

---

## 4. Statewide Scenario Evaluation (Tamil Nadu Multi-District Simulation)

### 4.1 Synthetic Scenario Design
A dedicated statewide multi-district simulation scenario was added to `scripts/evaluate_resource_allocation.py`:
- **Tamil Nadu multi-district simulated scenario (5 Districts)**:
  - **Chennai North**: Severe inundation & storm surge (Critical, Flood)
  - **Cuddalore**: Coastal storm surge & river flooding (Critical, Flood)
  - **Madurai**: Vaigai riverbank waterlogging (High, Flood)
  - **Tiruchirappalli**: Transit hub vehicle collision & fire (High, Accident)
  - **Coimbatore**: Peri-urban transformer fire (Medium, Fire)
- **Available Resources**: 37 total units across 6 regional depots (Chennai SDRF, Chennai Ambulances, Cuddalore Rescue, Madurai Medical, Trichy Fire, TN Supplies Hub).
- **Total Assumed Demand**: 61 units across 5 incidents.

### 4.2 Baseline vs. Genetic Algorithm Comparison

| Metric | Heuristic Baseline | Genetic Algorithm (GA) |
|---|---|---|
| **Allocated Units** | 37 / 61 units (60.7%) | 37 / 61 units (60.7%) |
| **High/Critical Fulfillment** | 35 / 56 units (62.5%) | 35 / 56 units (62.5%) |
| **Resource Capacity Utilization** | 100.0% (37 / 37 units) | 100.0% (37 / 37 units) |
| **Unmet Demand** | 24 units | 24 units |
| **Execution Time** | ~0.09 ms | ~418 ms |
| **Distribution Strategy** | Greedy priority order | Balanced lexicographic multi-incident fitness |

### 4.3 Simulation Findings
- **High-Severity Prioritization**: Both strategies successfully deployed 100% of available resources (37 units), prioritizing Critical and High severity incidents before lower severity tiers.
- **Fairness vs. Speed**:
  - The Greedy Baseline fulfills the earliest Critical incident demand completely before allocating remaining units to subsequent incidents.
  - The GA provides more balanced allocations across competing Critical/High incidents while maintaining strict capacity and compatibility constraints.
- **Travel Cost Independence**: Because real-time distance and road graph costs require active routing queries per candidate pairing, the allocation engine remains strictly decoupled from unverified speed assumptions, avoiding false claims of optimization where road conditions fluctuate during floods.

---

## 5. Verification & Validation Summary

1. **Backend Test Suite**:
   - `python -m unittest discover -s backend\tests -v`
   - **56 / 56 tests passing** (including 6 new dedicated Stage 6 tests in `test_stage6_simulation_and_routing.py`).
2. **Frontend Production Build & Linter**:
   - `npm run build`: Success (`dist/` generated, PWA service worker `dist/sw.js` precaches 9 entries, 510.68 KiB).
   - `npm run lint`: 0 errors, 0 warnings.
3. **Database Integrity**:
   - Zero deletions or resets to existing records in `backend/disaster.db`.
   - All migrations and audits backward-compatible with Stages 1–5.
