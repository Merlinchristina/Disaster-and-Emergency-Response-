# Real-Time Web-Based Disaster Response & Emergency Asset Dispatch Platform

A production-ready platform designed for rapid incident reporting, GIS spatial awareness, road-blockage-aware alternative routing, three-level hazard risk zoning, genetic-algorithm-assisted resource dispatch, and progressive offline field synchronization across Tamil Nadu.

---

## 1. System Architecture & Tech Stack

- **Frontend**: React 18, TypeScript, Vite, React Leaflet / Leaflet GIS mapping, VitePWA (Service Worker + Cache Storage + Web App Manifest), native browser IndexedDB for offline drafts.
- **Backend**: FastAPI (Python 3.10+ / 3.13), Pydantic v2 data validation, Uvicorn ASGI server.
- **Database**: SQLite with transactional WAL support, zero third-party spatial engine dependencies, strictly audited status transitions.
- **Algorithms & ML**:
  - Transparent Lexicographic Genetic Algorithm & Priority-First Heuristic for resource allocation.
  - OSRM / OpenStreetMap routing adapter with 75-meter polygon/segment blockage exclusion.
  - Pretrained hourly flood forecasting regression model.

---

## 2. Quickstart & Local Setup

### 2.1 Prerequisites
- Python 3.10+ (tested on Python 3.13)
- Node.js 18+ and npm

### 2.2 Backend Setup
From the repository root:
```powershell
# Navigate to backend directory
cd backend

# Create and activate virtual environment
python -m venv venv
.\venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Run database migrations and start development server
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```
Backend API interactive Swagger documentation will be available at: `http://127.0.0.1:8000/docs`.

### 2.3 Frontend Setup
In a second terminal:
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173` in your browser.

---

## 3. Environment Variables & Security Configuration

Configure the following environment variables in your environment or production orchestrator (do NOT commit secrets to source control):

| Variable | Required | Default / Description |
|---|---|---|
| `DISASTER_DATABASE_PATH` | No | Defaults to `backend/disaster.db`. Path to SQLite database file. |
| `BLOCKAGE_OPERATOR_TOKEN` | Yes (for operations) | Secret bearer token required for authorized operators to report, verify, or reopen road blockages, and to create or modify risk zones. |
| `SESSION_DURATION_SECONDS` | No | Defaults to `86400` (24 hours). Session expiration time in seconds. |
| `ROUTING_PROVIDER_URL` | No | URL of routing provider (e.g. `https://router.project-osrm.org`). |
| `ROUTING_PROVIDER_TOKEN` | No | Optional bearer token for commercial routing engines. |
| `ROUTING_PROVIDER_SEGMENT_AVOIDANCE` | No | Must be set to `true` to attest that the provider actively respects blocked segment exclusions. |
| `BLOCKAGE_FEED_URL` | No | Optional URL for automated road-hazard feeds. |

---

## 4. Authentication & Role-Based Access Control

The platform provides an enterprise emergency-command-center authentication system:
- **Endpoints**:
  - `POST /api/auth/register`: Public registration for `Field Responder` and `Dispatcher` roles. Enforces strong passwords (min 8 chars, letters + numbers), email validation, unique constraint, and terms acknowledgement. Public registration for `Administrator` is blocked.
  - `POST /api/auth/login`: Authenticates credentials with constant-time verification against PBKDF2-HMAC-SHA256 salted hashes. Supports 7-day extended session when `remember_me` is checked.
  - `GET /api/auth/me`: Validates active session and retrieves user profile.
  - `POST /api/auth/logout`: Invalidates session record and clears cookie.
- **Session Security**:
  - Uses cryptographic tokens (`secrets.token_urlsafe(32)`), stored as SHA-256 hashes in the database.
  - Delivered via `HttpOnly`, `SameSite=Lax` cookies, preventing XSS-based token theft (no tokens in `localStorage`).
- **UI Gating**:
  - Unauthenticated access redirects automatically to `/login`.
  - Authenticated operators are greeted with their official role badge and a one-click session logout button.

---

## 5. Testing & Verification

Run the full automated test suite and frontend verification from the repository root:

```powershell
# Run all 64 backend tests
.\backend\venv\Scripts\python.exe -m unittest discover -s backend\tests -v

# Run the statewide multi-district dispatch simulation
.\backend\venv\Scripts\python.exe .\scripts\evaluate_resource_allocation.py

# Run frontend tests, linter, and production build
cd frontend
npm run lint
npm run build
```

---

## 6. Feature Status Matrix

| Module / Feature | Status | Notes |
|---|:---:|---|
| **Operator Authentication & Roles** | Implemented | Split-screen command center UI, PBKDF2 salted password hashing, HttpOnly sessions, Dispatcher/Field Responder roles. Public admin creation blocked. |
| **Incident Registration & Severity Tracking** | Implemented | Low, Medium, High, Critical severities with Tamil Nadu coordinate bounds validation (8.0–13.6°N, 76.2–80.4°E). |
| **GIS Map & Geographic Risk Zones** | Implemented | Interactive Leaflet map with 3-level risk classification (Low/Green, Moderate/Orange, High/Red), point-in-polygon spatial detection, and GeoJSON export. |
| **Road Blockage Management** | Implemented | 5-state lifecycle (`Reported`, `Under Verification`, `Confirmed Blocked`, `Reopened`, `Rejected`) with full transactional audit trail (`road_blockage_status_history`). |
| **Alternative-Route Calculation** | Implemented | OSRM/OpenStreetMap adapter with strict 75m buffer exclusion for confirmed blocked roads; surfaces risk zone crossing alerts; dispatcher review required if blocked. |
| **Resource Allocation Optimizer** | Implemented | Lexicographic Genetic Algorithm compared against priority-first heuristic baseline on identical inputs with capacity and compatibility repair. |
| **Transactional Dispatch Confirmation** | Implemented | Atomic `BEGIN IMMEDIATE` reservation preventing duplicate confirmation, over-allocation, and negative inventory; releases capacity on completion/cancellation. |
| **Offline PWA & Sync** | Implemented | Service Worker asset shell caching, native browser IndexedDB draft storage, reactive online/offline pill badge, client idempotency keys preventing duplicates. |
| **Automatic AI Road-Hazard Detection** | Not Implemented | Currently relies on verified operator submissions and external feeds. No automated computer-vision or aerial-image hazard inference pipeline is claimed. |

---

## 7. Critical Limitations & Operational Safety

1. **Human-in-the-Loop Requirement**: The Genetic Algorithm and baseline optimizer generate **recommendations only**. Actual dispatch decisions require manual human review and explicit confirmation by a dispatcher (`POST /api/dispatch/confirm`).
2. **Synthetic vs. Real-World Simulation**: Multi-district simulations in `scripts/evaluate_resource_allocation.py` evaluate algorithmic behavior against synthetic disaster scenarios. Assumed resource demands represent planning approximations, not ground-truth operational requirements.
3. **No Unverified Road Safety Claims**: Unverified reports (`Reported`, `Under Verification`) and `Reopened` roads remain marked as uncertain. The routing engine never certifies an unverified road as safe.
4. **Offline Map Data**: When offline, the PWA loads cached application shells and static icons. Live vector road tiles or routing calculations requiring network calls require local on-premise OSRM servers when internet is down.
