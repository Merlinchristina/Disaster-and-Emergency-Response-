# Stage 5: Progressive Web App (PWA) & Offline Resilient Incident Synchronization

## 1. Executive Summary & Architecture

Stage 5 enhances the **Real-Time Web-Based Disaster Response & Emergency Asset Dispatch Platform** with complete offline resilience, designed specifically for first responders operating in severed-connectivity environments, damaged cell infrastructure, and emergency field conditions.

### Architectural Principles
1. **Application Shell & Static Pre-Caching**:
   - Integrated `vite-plugin-pwa` with Workbox to precache the application shell (HTML, JavaScript bundles, CSS stylesheets, SVGs, and web fonts).
   - Generates an official W3C Web App Manifest (`manifest.webmanifest`) enabling progressive installation on desktop and mobile devices.
   - **Data Privacy & Zero Phantom Reads**: Runtime caching explicitly excludes `/api/*` endpoints (`NetworkOnly`). The Service Worker never caches sensitive dispatch, live incident, or forecast API responses, preventing phantom "connected" responses.
2. **Offline Field Incident Drafting**:
   - Implemented client-side storage engine using the browser's native IndexedDB (`resqcommand_offline_db` / `incident_drafts`).
   - Automatically intercepts incident registration attempts when the browser is disconnected (`!navigator.onLine`) or when the backend server is unreachable.
   - Drafts are assigned client-generated UUIDv4 idempotency keys (`client_idempotency_key`) and tracked across four explicit lifecycle statuses: `Pending`, `Syncing`, `Synced`, and `Failed`.
   - Preserved persistently across browser sessions, tabs, and page refreshes.
3. **Controlled & Idempotent Synchronization**:
   - Automatic triggers on the `online` window event, coupled with manual batch sync (`Sync Pending to Server`) and individual draft sync buttons.
   - Idempotency preservation: The FastAPI backend registers `client_idempotency_key` with a partial unique index. Duplicate sync requests return the existing incident without creating duplicate records.
   - Validation failure protection: Invalid drafts transition to `Failed` with the exact backend rejection reason, retaining the draft in IndexedDB for operator review without data loss.
4. **Dispatch Safety Lockout**:
   - Strictly prohibits offline confirmation of dispatch assignments (`handleConfirmRecommendations` and recommendation selection checkboxes are disabled while offline).
   - Prominently warns dispatchers that allocation tables, vehicle capacities, and route blockages are frozen snapshots that may be stale.
   - Prevents phantom reservations and double-booking of scarce rescue assets.
5. **Offline Map Limitations & Boundary Ethics**:
   - In compliance with provider terms and copyright policies, third-party tile sets (OpenStreetMap / CartoDB / Esri) are not bulk pre-downloaded.
   - Clear banner notifications indicate when tile imagery fails to load offline while preserving all vector coordinates, risk zones, and incident markers.

---

## 2. Implemented & Modified Files

### Frontend
1. **[`frontend/vite.config.ts`](../frontend/vite.config.ts)**:
   - Configured `VitePWA` with `registerType: 'autoUpdate'`.
   - Configured Web App Manifest (`name`, `short_name`, `theme_color: #0f172a`, `display: standalone`, icons).
   - Added Workbox runtime caching excluding all `/api/*` endpoints (`NetworkOnly`).
2. **[`frontend/index.html`](../frontend/index.html)**:
   - Added `theme-color` and `description` meta tags for PWA compliance.
3. **[`frontend/src/offlineStorage.ts`](../frontend/src/offlineStorage.ts)** (New Module):
   - Native IndexedDB client wrapper with typed interfaces (`OfflineIncidentDraft`, `DraftStatus`).
   - Methods: `openDatabase()`, `saveDraft()`, `getAllDrafts()`, `updateDraftStatus()`, `deleteDraft()`, `clearSyncedDrafts()`.
4. **[`frontend/src/App.tsx`](../frontend/src/App.tsx)**:
   - Added `isOnline` network state listener (`online` / `offline` window events).
   - Added `offlineDrafts` state and automatic/manual synchronization handlers (`syncSingleDraft`, `handleSyncAllDrafts`).
   - Rendered topbar Online/Offline indicator pill with live pulse status.
   - Added **Offline Field Incident Drafts** panel with live status badges (`Pending`, `Syncing`, `Synced`, `Failed`), sync attempts, error messages, and retry/delete controls.
   - Enforced dispatch safety lockout: Disabled `Run resource optimization`, `Confirm selected`, and assignment lifecycle dropdowns during offline mode.
5. **[`frontend/src/App.css`](../frontend/src/App.css)**:
   - Added styles for `.connection-pill`, `.offline-alert-banner`, `.dispatch-offline-warning`, `.draft-status-pill`, and `.draft-action-btn`.

### Backend
1. **[`backend/main.py`](../backend/main.py)**:
   - Added `client_idempotency_key` optional field to `IncidentCreate` model.
   - Added database migration in `initialize_database`: Adds `client_idempotency_key TEXT` column to `incidents` table and creates `idx_incidents_idempotency` unique index.
   - Updated `create_incident` (`POST /api/incidents`) to check for existing records matching `client_idempotency_key` before insertion, ensuring idempotent delivery.
2. **[`backend/tests/test_offline_sync.py`](../backend/tests/test_offline_sync.py)** (New Test Suite):
   - 3 focused unit tests: New draft sync with idempotency key, duplicate idempotency key deduplication, and validation failure handling without database contamination.
3. **[`backend/tests/test_gis_coordinates.py`](../backend/tests/test_gis_coordinates.py)**:
   - Added idempotency verification test asserting single-row retention under repeated submissions.

---

## 3. Database Schema Updates

### Table: `incidents` (Updated)

| Column | Type | Constraints / Description |
|---|---|---|
| `id` | INTEGER | PRIMARY KEY AUTOINCREMENT |
| `title` | TEXT | NOT NULL |
| `disaster_type` | TEXT | NOT NULL |
| `location` | TEXT | NOT NULL |
| `severity` | TEXT | NOT NULL |
| `description` | TEXT | DEFAULT '' |
| `status` | TEXT | DEFAULT 'Reported' |
| `created_at` | TEXT | NOT NULL |
| `latitude` | REAL | Optional WGS84 coordinate |
| `longitude` | REAL | Optional WGS84 coordinate |
| **`client_idempotency_key`** | **TEXT** | **Added in Stage 5: Client UUID for offline sync deduplication** |

**Index Added**:
```sql
CREATE UNIQUE INDEX IF NOT EXISTS idx_incidents_idempotency
ON incidents(client_idempotency_key) WHERE client_idempotency_key IS NOT NULL;
```

---

## 4. Test Execution & Quality Verification

### Backend Automated Test Suite
- **Command**: `.\backend\venv\Scripts\python.exe -m unittest discover -s backend\tests -v`
- **Output**:
  ```
  Ran 50 tests in 14.406s
  OK
  ```
- **New & Verified Test Cases**:
  - `test_sync_new_draft_creates_incident_with_idempotency_key`: Confirms drafts submitted from offline storage register correctly.
  - `test_sync_duplicate_idempotency_key_does_not_duplicate_record`: Verifies duplicate sync requests return identical record IDs and do not insert duplicate rows.
  - `test_sync_validation_failure_leaves_database_unmodified`: Verifies that invalid draft payloads are rejected and leave the database clean.
  - `test_incident_creation_idempotency_prevents_duplicates`: Confirms unique index enforcement.

### Frontend Production Build & Code Quality
- **Command**: `npm run build`
  - Output:
    ```
    vite v8.3.4 building client environment for production...
    dist/registerSW.js                0.13 kB
    dist/manifest.webmanifest         0.43 kB
    dist/index.html                   0.77 kB │ gzip:   0.43 kB
    dist/assets/index-BEYp6cKG.css   47.58 kB │ gzip:  13.97 kB
    dist/assets/index-kguvQM4F.js   459.89 kB │ gzip: 133.60 kB
    ✓ built in 292ms

    PWA v2.0.0
    mode      generateSW
    precache  9 entries (510.68 KiB)
    files generated
      dist/sw.js
      dist/workbox-fdfec1f0.js
    ```
- **Command**: `npm run lint`
  - Output: Clean exit (0 errors, 0 warnings).

---

## 5. Offline Map Limitations & Ethics Documentation

1. **Tile Caching Policy**:
   - Map tiles are fetched dynamically from public OpenStreetMap/CartoDB tile servers.
   - Bulk scraping or precaching thousands of zoom-level tile images without commercial API licensing violates open tile usage policies and is not implemented.
2. **Offline Behavior**:
   - Previously viewed tiles cached by standard browser HTTP caching may render; missing tiles display a clear non-blocking alert (`imagery could not be loaded. Check your internet connection`).
   - Incident, resource, blockage, and risk zone geometries are vector-based and continue to render accurately on the coordinate grid.

---

## 6. Manual Verification Steps

1. **Install PWA**:
   - Open `http://localhost:5173/` in Chrome or Edge.
   - Click the "Install App" icon in the URL bar. Verify that the app launches in standalone window mode with the ResQCommand branding.
2. **Offline Incident Drafting**:
   - Open DevTools $\rightarrow$ Network tab $\rightarrow$ Set throttling to **Offline**.
   - Observe the topbar badge change to `OFFLINE (LOCAL STORAGE ACTIVE)`.
   - Submit a new incident report (e.g. "Tambaram Waterlogging", Flood, High).
   - Verify that the incident appears immediately in the **Offline Field Incident Drafts** table with status `Pending`.
   - Refresh the page while still offline. Verify that the draft persists in IndexedDB.
3. **Controlled Synchronization**:
   - Set Network throttling back to **No throttling** (Online).
   - Click `Sync Pending to Server` or observe automatic sync.
   - Verify that the draft status transitions to `Synced` with an assigned server ID, and the incident appears in the live Incidents table.
4. **Dispatch Safety Lockout**:
   - While offline, scroll to the **Resource Allocation & Dispatch** panel.
   - Verify that `Run resource optimization`, `Confirm selected`, and assignment status selects are disabled, and the safety warning banner is displayed.
