import React from "react";
import { Link } from "react-router-dom";
import type { Stats, FloodForecast, Incident, Resource } from "../types";
import type { OfflineIncidentDraft } from "../offlineStorage";

interface DashboardOverviewPageProps {
  stats: Stats;
  loading: boolean;
  error: string;
  incidents: Incident[];
  resources: Resource[];
  floodForecast: FloodForecast | null;
  floodForecastLoading: boolean;
  offlineDrafts: OfflineIncidentDraft[];
  isOnline: boolean;
  onRefresh: () => void;
}

export const DashboardOverviewPage: React.FC<DashboardOverviewPageProps> = ({
  stats,
  loading,
  error,
  incidents = [],
  resources = [],
  floodForecast,
  floodForecastLoading,
  offlineDrafts = [],
  isOnline,
  onRefresh,
}) => {
  const safeStats: Stats = {
    total_incidents: stats?.total_incidents ?? 0,
    active_incidents: stats?.active_incidents ?? 0,
    critical_incidents: stats?.critical_incidents ?? 0,
    resources_available: stats?.resources_available ?? 0,
    pending_dispatches: stats?.pending_dispatches ?? 0,
  };

  const cards = [
    {
      label: "Total incidents",
      value: safeStats.total_incidents,
      icon: "▤",
      tone: "blue",
    },
    {
      label: "Active incidents",
      value: safeStats.active_incidents,
      icon: "⌁",
      tone: "orange",
    },
    {
      label: "Critical incidents",
      value: safeStats.critical_incidents,
      icon: "!",
      tone: "red",
    },
    {
      label: "Resources available",
      value: safeStats.resources_available,
      icon: "✚",
      tone: "green",
    },
    {
      label: "Pending dispatches",
      value: safeStats.pending_dispatches,
      icon: "➤",
      tone: "blue",
    },
  ];

  const recentIncidents = Array.isArray(incidents) ? incidents.slice(0, 5) : [];
  const safeDrafts = Array.isArray(offlineDrafts) ? offlineDrafts : [];
  const pendingDraftsCount = safeDrafts.filter(
    (d) => d && (d.status === "Pending" || d.status === "Failed")
  ).length;

  return (
    <div className="page-container dashboard-page">
      <section className="page-heading">
        <div>
          <div className="eyebrow">DISASTER MANAGEMENT PLATFORM</div>
          <h1>Emergency Command Overview</h1>
          <p>
            Monitor real-time disaster status, prioritize emergencies, and coordinate state response assets.
          </p>
        </div>
        <div className="overview-heading-actions">
          <div className="updated-label">
            <span className={`status-dot ${error ? "offline" : ""}`} />
            <span>Auto-refresh every 10s</span>
          </div>
          <button
            type="button"
            className="refresh-button"
            onClick={onRefresh}
            disabled={loading || !isOnline}
            title="Refresh overview metrics"
          >
            ↻ <span>{loading ? "Refreshing..." : "Refresh"}</span>
          </button>
        </div>
      </section>

      {error && (
        <div className="error-banner" role="alert">
          ⚠ {error}
        </div>
      )}

      {/* KPI Statistic Cards */}
      <section className="stat-grid" aria-label="Dashboard statistics">
        {cards.map((card) => (
          <article className="stat-card" key={card.label}>
            <div className="stat-top">
              <span>{card.label}</span>
              <span className={`stat-icon ${card.tone}`}>{card.icon}</span>
            </div>
            <div className="stat-value">{loading ? "—" : card.value}</div>
            <div className="stat-foot">
              <span className={`mini-dot ${card.tone}`} />
              {card.label === "Critical incidents"
                ? "Requires immediate response"
                : card.label === "Resources available"
                  ? "Units deployable statewide"
                  : card.label === "Pending dispatches"
                    ? "Active dispatch orders"
                    : card.label === "Active incidents"
                      ? "Under assessment / responding"
                      : "Recorded in emergency database"}
            </div>
          </article>
        ))}
      </section>

      {/* Critical Alert Strip */}
      <section className="alert-strip">
        <div className="alert-symbol">!</div>
        <div className="alert-copy">
          <strong>Emergency response alert status</strong>
          <span>
            {safeStats.critical_incidents > 0
              ? `${safeStats.critical_incidents} critical incident(s) require urgent coordination and asset deployment.`
              : "All operational sectors currently nominal. Continue situational monitoring."}
          </span>
        </div>
        <Link to="/incidents" className="alert-action-link">Review incidents ↗</Link>
      </section>

      {/* Quick Navigation Cards */}
      <section className="overview-hub-grid">
        {/* River Forecast Summary */}
        <article className="content-panel hub-card">
          <div className="panel-heading">
            <div>
              <h2>River Level Forecast</h2>
              <p>Predictive ML early-warning for Tamil Nadu river basins.</p>
            </div>
            <Link to="/forecast" className="card-link-btn">
              View Full Forecast ↗
            </Link>
          </div>
          <div className="hub-card-content">
            {floodForecastLoading ? (
              <p className="forecast-message">Checking river observation sequence...</p>
            ) : floodForecast ? (
              <div className="hub-forecast-summary">
                <div className="hub-forecast-metric">
                  <span className="forecast-label">Projected Water Level</span>
                  <div className="forecast-value-display">
                    <strong>
                      {typeof floodForecast.predicted_water_level === "number"
                        ? floodForecast.predicted_water_level.toFixed(3)
                        : Number(floodForecast.predicted_water_level ?? 0).toFixed(3)}
                    </strong>
                    <span className="forecast-unit">{floodForecast.unit || "m"}</span>
                  </div>
                </div>
                <div className="hub-forecast-details">
                  <div><strong>Station:</strong> {floodForecast.station_id || "Unknown"}</div>
                  <div><strong>Target:</strong> {floodForecast.target_timestamp || "N/A"}</div>
                  <div><strong>Model:</strong> {floodForecast.model?.name || "RF"} v{floodForecast.model?.version ?? 1}</div>
                </div>
              </div>
            ) : (
              <p className="forecast-message">No forecast available at this moment.</p>
            )}
          </div>
        </article>

        {/* Offline Sync Summary */}
        <article className="content-panel hub-card">
          <div className="panel-heading">
            <div>
              <h2>Offline Resilience</h2>
              <p>Field reports drafted locally during communication blackouts.</p>
            </div>
            <Link to="/offline-drafts" className="card-link-btn">
              View Drafts ↗
            </Link>
          </div>
          <div className="hub-card-content">
            <div className="hub-sync-metric-grid">
              <div className="hub-sync-box">
                <span className="hub-sync-label">Pending Sync</span>
                <span className="hub-sync-val">{pendingDraftsCount}</span>
              </div>
              <div className="hub-sync-box">
                <span className="hub-sync-label">Total Cached</span>
                <span className="hub-sync-val">{offlineDrafts.length}</span>
              </div>
              <div className="hub-sync-box">
                <span className="hub-sync-label">Network Mode</span>
                <span className={`hub-sync-status ${isOnline ? "online" : "offline"}`}>
                  {isOnline ? "ONLINE" : "OFFLINE"}
                </span>
              </div>
            </div>
            <p className="hub-sync-note">
              IndexedDB storage ensures draft reports persist across reloads until back online.
            </p>
          </div>
        </article>
      </section>

      {/* Recent Incidents and Resource Availability Preview */}
      <section className="overview-hub-grid">
        {/* Recent Incidents Preview */}
        <article className="content-panel hub-card">
          <div className="panel-heading">
            <div>
              <h2>Recent Incident Reports</h2>
              <p>Latest emergencies logged in Tamil Nadu.</p>
            </div>
            <Link to="/incidents" className="card-link-btn">
              Manage All Incidents ↗
            </Link>
          </div>
          <div className="table-scroll">
            <table className="incident-table">
              <thead>
                <tr>
                  <th>INCIDENT</th>
                  <th>LOCATION</th>
                  <th>SEVERITY</th>
                  <th>STATUS</th>
                </tr>
              </thead>
              <tbody>
                {recentIncidents.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="empty-state">No incidents recorded yet.</td>
                  </tr>
                ) : (
                  recentIncidents.map((inc) => (
                    <tr key={inc.id}>
                      <td><strong>{inc.title || "Untitled Incident"}</strong></td>
                      <td>{inc.location || "N/A"}</td>
                      <td>
                        <span className={`severity-badge ${(inc.severity || "medium").toLowerCase()}`}>
                          {inc.severity || "Medium"}
                        </span>
                      </td>
                      <td>{inc.status || "Reported"}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </article>

        {/* Resources Summary Preview */}
        <article className="content-panel hub-card">
          <div className="panel-heading">
            <div>
              <h2>Resource Deployability</h2>
              <p>Emergency assets available for dispatch.</p>
            </div>
            <Link to="/resources" className="card-link-btn">
              Manage Inventory ↗
            </Link>
          </div>
          <div className="table-scroll">
            <table className="incident-table">
              <thead>
                <tr>
                  <th>RESOURCE</th>
                  <th>TYPE</th>
                  <th>AVAILABLE</th>
                  <th>STATUS</th>
                </tr>
              </thead>
              <tbody>
                {(Array.isArray(resources) ? resources.slice(0, 5) : []).length === 0 ? (
                  <tr>
                    <td colSpan={4} className="empty-state">No resources registered.</td>
                  </tr>
                ) : (
                  (Array.isArray(resources) ? resources.slice(0, 5) : []).map((res) => (
                    <tr key={res.id}>
                      <td><strong>{res.name || "Resource"}</strong></td>
                      <td>{res.resource_type || "General"}</td>
                      <td>{res.available_quantity ?? 0} / {res.quantity ?? 0}</td>
                      <td>{res.status || "Available"}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </article>
      </section>
    </div>
  );
};
