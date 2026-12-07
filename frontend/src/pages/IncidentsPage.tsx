import React, { useState } from "react";
import type { FormEvent } from "react";
import type { Incident, IncidentStatus } from "../types";

const INCIDENT_STATUSES: IncidentStatus[] = [
  "Reported",
  "Under Assessment",
  "Responding",
  "Resolved",
];

interface IncidentsPageProps {
  incidents: Incident[];
  loading: boolean;
  error: string;
  isOnline: boolean;
  currentUser?: { role?: string } | null;
  incidentTitle: string;
  setIncidentTitle: (val: string) => void;
  incidentType: string;
  setIncidentType: (val: string) => void;
  incidentLocation: string;
  setIncidentLocation: (val: string) => void;
  incidentSeverity: string;
  setIncidentSeverity: (val: string) => void;
  incidentDescription: string;
  setIncidentDescription: (val: string) => void;
  incidentSaving: boolean;
  incidentMessage: string;
  incidentMessageType: "success" | "error";
  incidentUpdatingId: number | null;
  incidentStatusMessage: string;
  incidentStatusMessageType: "success" | "error";
  onIncidentSubmit: (e: FormEvent<HTMLFormElement>) => Promise<void>;
  onIncidentStatusChange: (incident: Incident, status: IncidentStatus) => Promise<void>;
}

export const IncidentsPage: React.FC<IncidentsPageProps> = ({
  incidents,
  loading,
  error,
  isOnline,
  currentUser,
  incidentTitle,
  setIncidentTitle,
  incidentType,
  setIncidentType,
  incidentLocation,
  setIncidentLocation,
  incidentSeverity,
  setIncidentSeverity,
  incidentDescription,
  setIncidentDescription,
  incidentSaving,
  incidentMessage,
  incidentMessageType,
  incidentUpdatingId,
  incidentStatusMessage,
  incidentStatusMessageType,
  onIncidentSubmit,
  onIncidentStatusChange,
}) => {
  const [filter, setFilter] = useState("All");
  const [riskFilter, setRiskFilter] = useState("All");
  const [search, setSearch] = useState("");

  const filtered = incidents.filter((item) => {
    const matchesFilter = filter === "All" || item.status === filter;
    const matchesRiskFilter =
      riskFilter === "All" ||
      (riskFilter === "Level 3" && item.risk_level === 3) ||
      (riskFilter === "Level 2" && item.risk_level === 2) ||
      (riskFilter === "Level 1" && item.risk_level === 1) ||
      (riskFilter === "Unzoned" && (item.risk_level === null || item.risk_level === undefined));
    const term = search.toLowerCase();
    const matchesSearch =
      item.title.toLowerCase().includes(term) ||
      item.location.toLowerCase().includes(term) ||
      item.disaster_type.toLowerCase().includes(term);
    return matchesFilter && matchesRiskFilter && matchesSearch;
  });

  return (
    <div className="page-container incidents-page">
      <section className="page-heading">
        <div>
          <div className="eyebrow">INCIDENT OPERATIONS</div>
          <h1>Incident Intelligence &amp; Registration</h1>
          <p>
            Log verified disaster reports, review situational developments, and update incident response statuses.
          </p>
        </div>
      </section>

      {/* Incident Registration Form */}
      <section className="content-panel incident-form-panel">
        <div className="panel-heading">
          <div>
            <h2>Register Disaster Incident</h2>
            <p>
              {isOnline
                ? "Record a new emergency for assessment and resource dispatch."
                : "Offline mode active: Incident will be stored locally in IndexedDB and synchronized automatically when online."}
            </p>
          </div>
        </div>

        <form className="incident-form" onSubmit={onIncidentSubmit}>
          <label htmlFor="incident-title">
            Incident title
            <input
              id="incident-title"
              required
              minLength={3}
              maxLength={150}
              value={incidentTitle}
              onChange={(e) => setIncidentTitle(e.target.value)}
              placeholder="e.g. Coastal flooding near Marina"
            />
          </label>

          <label htmlFor="incident-type">
            Disaster type
            <select
              id="incident-type"
              value={incidentType}
              onChange={(e) => setIncidentType(e.target.value)}
            >
              <option>Flood</option>
              <option>Earthquake</option>
              <option>Fire</option>
              <option>Cyclone</option>
              <option>Landslide</option>
              <option>Accident</option>
              <option>Other</option>
            </select>
          </label>

          <label htmlFor="incident-location">
            Location
            <input
              id="incident-location"
              required
              minLength={2}
              maxLength={200}
              value={incidentLocation}
              onChange={(e) => setIncidentLocation(e.target.value)}
              placeholder="City, district, or affected area"
            />
          </label>

          <label htmlFor="incident-severity">
            Severity
            <select
              id="incident-severity"
              value={incidentSeverity}
              onChange={(e) => setIncidentSeverity(e.target.value)}
            >
              <option>Low</option>
              <option>Medium</option>
              <option>High</option>
              <option>Critical</option>
            </select>
          </label>

          <label htmlFor="incident-description" className="form-wide">
            Description
            <textarea
              id="incident-description"
              required
              minLength={5}
              maxLength={1000}
              value={incidentDescription}
              onChange={(e) => setIncidentDescription(e.target.value)}
              placeholder="Operational details, affected population, hazards..."
            />
          </label>

          <button type="submit" disabled={incidentSaving}>
            {incidentSaving ? "Registering..." : isOnline ? "Register Incident" : "Save Offline Draft"}
          </button>

          {incidentMessage && (
            <p
              className={`form-message ${incidentMessageType}`}
              role={incidentMessageType === "error" ? "alert" : "status"}
            >
              {incidentMessage}
            </p>
          )}
        </form>
      </section>

      {/* Incident Records Table with Search and Filters */}
      <section className="content-panel" id="incidents">
        <div className="panel-heading">
          <div>
            <h2>Active Incidents Database</h2>
            <p>Filter, inspect, and transition response statuses.</p>
          </div>
          <span className="record-count">{incidents.length} RECORDS</span>
        </div>

        <div className="toolbar">
          <div className="search-box">
            <span>⌕</span>
            <input
              aria-label="Search incidents"
              placeholder="Search incidents, locations, types..."
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </div>
          <select
            aria-label="Filter incident status"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
          >
            <option>All</option>
            {INCIDENT_STATUSES.map((status) => (
              <option key={status}>{status}</option>
            ))}
          </select>
          <select
            aria-label="Filter incident risk level"
            value={riskFilter}
            onChange={(event) => setRiskFilter(event.target.value)}
          >
            <option value="All">All Risk Levels</option>
            <option value="Level 3">Level 3 (High)</option>
            <option value="Level 2">Level 2 (Moderate)</option>
            <option value="Level 1">Level 1 (Low)</option>
            <option value="Unzoned">Unzoned</option>
          </select>
        </div>

        {incidentStatusMessage && (
          <p
            className={`table-message ${incidentStatusMessageType}`}
            role={incidentStatusMessageType === "error" ? "alert" : "status"}
          >
            {incidentStatusMessage}
          </p>
        )}

        <div className="table-scroll">
          <table className="incident-table">
            <thead>
              <tr>
                <th>INCIDENT</th>
                <th>LOCATION</th>
                <th>SEVERITY</th>
                <th>RISK ZONE</th>
                <th>STATUS</th>
                <th>REFERENCE</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={6} className="empty-state">
                    Loading live incident data...
                  </td>
                </tr>
              ) : filtered.length === 0 ? (
                <tr>
                  <td colSpan={6} className="empty-state">
                    {incidents.length === 0
                      ? "No incidents registered yet."
                      : "No incidents match your search, status, or risk filters."}
                  </td>
                </tr>
              ) : (
                filtered.map((incident) => (
                  <tr key={incident.id}>
                    <td>
                      <div className="incident-name">
                        <span
                          className={`incident-symbol ${incident.severity.toLowerCase()}`}
                        >
                          {incident.disaster_type === "Flood"
                            ? "≈"
                            : incident.disaster_type === "Fire"
                              ? "♨"
                              : incident.disaster_type === "Earthquake"
                                ? "⌁"
                                : "!"}
                        </span>
                        <div>
                          <strong>{incident.title}</strong>
                          <small>{incident.disaster_type}</small>
                        </div>
                      </div>
                    </td>
                    <td>
                      <span className="location-text">
                        ⌖ {incident.location}
                      </span>
                    </td>
                    <td>
                      <span
                        className={`severity-badge ${incident.severity.toLowerCase()}`}
                      >
                        {incident.severity}
                      </span>
                    </td>
                    <td>
                      {incident.risk_level ? (
                        <span
                          className={`risk-badge level-${incident.risk_level}`}
                          title={`Zone: ${incident.risk_zone_name || "Active Risk Zone"}`}
                        >
                          L{incident.risk_level} {incident.risk_label || "Risk"}
                        </span>
                      ) : (
                        <span className="risk-badge unzoned">—</span>
                      )}
                    </td>
                    <td>
                      <select
                        className={`status-select ${incident.status
                          .toLowerCase()
                          .replaceAll(" ", "-")}`}
                        aria-label={`Status for ${incident.title}`}
                        value={incident.status}
                        disabled={incidentUpdatingId !== null || !isOnline || currentUser?.role === "Volunteer"}
                        onChange={(event) =>
                          void onIncidentStatusChange(
                            incident,
                            event.target.value as IncidentStatus
                          )
                        }
                      >
                        {INCIDENT_STATUSES.map((status) => (
                          <option key={status}>{status}</option>
                        ))}
                      </select>
                      {incidentUpdatingId === incident.id && (
                        <small className="update-progress">Updating...</small>
                      )}
                    </td>
                    <td>
                      <span className="reference">
                        INC-{String(incident.id).padStart(4, "0")}
                      </span>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        <div className="panel-footer">
          <span>
            Showing {filtered.length} of {incidents.length} incidents
          </span>
          <span>
            <i className={`status-dot ${error ? "offline" : ""}`} />{" "}
            {error ? "Backend connection unavailable" : "Data synced with backend"}
          </span>
        </div>
      </section>
    </div>
  );
};
