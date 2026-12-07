import React, { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import {
  GeoJSON,
  MapContainer,
  Marker,
  Polyline,
  Popup,
  TileLayer,
  useMap,
  useMapEvents,
} from "react-leaflet";
import { divIcon } from "leaflet";
import type { LatLngTuple, LeafletMouseEvent, Marker as LeafletMarker } from "leaflet";
import type { FeatureCollection, Geometry } from "geojson";
import "leaflet/dist/leaflet.css";
import "../components/StatewideMap.css";
import "../components/MapAndSafetyWorkspaces.css";
import {
  BASEMAPS,
  TAMIL_NADU_COORDINATE_BOUNDS,
  TAMIL_NADU_MAP_CENTER,
  type BasemapId,
} from "../components/mapProviders";
import type { Incident, Resource, DispatchAssignment } from "../types";
import { getAuthHeaders } from "../auth";

export type BlockageStatus =
  | "Reported"
  | "Under Verification"
  | "Confirmed Blocked"
  | "Reopened"
  | "Rejected";

export interface BlockageReport {
  id: number;
  road_segment: string;
  location: string;
  latitude: number;
  longitude: number;
  cause: string;
  description: string;
  severity: string;
  evidence_reference: string;
  reporter: string;
  source: string;
  observed_at: string;
  reported_at: string;
  verified_at: string | null;
  confidence: number | null;
  status: BlockageStatus;
  is_automatic: boolean;
}

export interface RiskZoneItem {
  id: number;
  name: string;
  hazard_type: string;
  risk_level: number;
  risk_label?: string;
  status: "Active" | "Inactive" | "Under Review" | "Deactivated";
  description: string;
  evidence_source: string;
  assessment_notes: string;
  created_at: string;
  verified_at: string;
  updated_at: string;
  geometry: Geometry;
}

export interface RouteResult {
  geometry: {
    type: "LineString";
    coordinates: [number, number][];
  };
  distance_m: number;
  duration_s: number | null;
  avoided_blockage_ids: number[];
  rerouting_reason: string;
  uncertain_report_count: number;
  safety_notice: string;
  crossed_risk_zones?: {
    zone_id: number;
    name: string;
    hazard_type: string;
    risk_level: number;
    risk_label: string;
  }[];
  has_high_risk_zone?: boolean;
  risk_warning?: string | null;
}

interface RiskSafetyPageProps {
  apiBase: string;
  incidents: Incident[];
  resources: Resource[];
  assignments: DispatchAssignment[];
  loading: boolean;
  error: string;
  onRecordsUpdated: () => void;
}

type SafetyTab = "zones" | "blockages" | "routing";

const TN_BOUNDS = TAMIL_NADU_COORDINATE_BOUNDS;
const DEFAULT_CENTER: LatLngTuple = TAMIL_NADU_MAP_CENTER;

function isWithinTamilNadu(lat: number, lon: number): boolean {
  return (
    Number.isFinite(lat) &&
    Number.isFinite(lon) &&
    lat >= TN_BOUNDS.latitude[0] &&
    lat <= TN_BOUNDS.latitude[1] &&
    lon >= TN_BOUNDS.longitude[0] &&
    lon <= TN_BOUNDS.longitude[1]
  );
}

function FocusedMapController({ focusPoint }: { focusPoint: LatLngTuple | null }) {
  const map = useMap();
  useEffect(() => {
    if (focusPoint) {
      map.flyTo(focusPoint, 12, { duration: 0.5 });
    } else {
      map.flyTo(DEFAULT_CENTER, 7, { duration: 0.5 });
    }
  }, [map, focusPoint]);
  return null;
}

function LocationPickerMapEvents({
  onSelectPosition,
}: {
  onSelectPosition: (pos: LatLngTuple) => void;
}) {
  useMapEvents({
    click(e: LeafletMouseEvent) {
      onSelectPosition([e.latlng.lat, e.latlng.lng]);
    },
  });
  return null;
}

function LocationPickerRecenter({ center }: { center: LatLngTuple | null }) {
  const map = useMap();
  useEffect(() => {
    if (center) {
      map.flyTo(center, Math.max(map.getZoom(), 13), { duration: 0.4 });
    }
  }, [map, center]);
  return null;
}

export const RiskSafetyPage: React.FC<RiskSafetyPageProps> = ({
  apiBase,
  incidents,
  resources,
  error: parentError,
  onRecordsUpdated,
}) => {
  const [activeTab, setActiveTab] = useState<SafetyTab>("zones");
  const [basemap] = useState<BasemapId>("road");

  // Operational datasets
  const [riskZones, setRiskZones] = useState<RiskZoneItem[]>([]);
  const [blockages, setBlockages] = useState<BlockageReport[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [actionFeedback, setActionFeedback] = useState("");

  // Selected item for the focused safety map
  const [selectedRiskZone, setSelectedRiskZone] = useState<RiskZoneItem | null>(null);
  const [selectedBlockage, setSelectedBlockage] = useState<BlockageReport | null>(null);
  const [routeResult, setRouteResult] = useState<RouteResult | null>(null);

  // Route Planning State
  const [originRecord, setOriginRecord] = useState("");
  const [originLat, setOriginLat] = useState("");
  const [originLon, setOriginLon] = useState("");
  const [destinationRecord, setDestinationRecord] = useState("");
  const [destLat, setDestLat] = useState("");
  const [destLon, setDestLon] = useState("");
  const [vehicleType, setVehicleType] = useState("ambulance");
  const [routingLoading, setRoutingLoading] = useState(false);
  const [routeFeedback, setRouteFeedback] = useState("");
  const [routeError, setRouteError] = useState("");

  // Report Blockage Modal/Form State
  const [showBlockageModal, setShowBlockageModal] = useState(false);
  const [reportRoadSegment, setReportRoadSegment] = useState("");
  const [reportLocation, setReportLocation] = useState("");
  const [reportLat, setReportLat] = useState("");
  const [reportLon, setReportLon] = useState("");
  const [reportCause, setReportCause] = useState("Flooding");
  const [reportSeverity, setReportSeverity] = useState("High");
  const [reportDescription, setReportDescription] = useState("");
  const [reportEvidence, setReportEvidence] = useState("");
  const [reportOperator, setReportOperator] = useState("Duty Officer");
  const [submittingBlockage, setSubmittingBlockage] = useState(false);
  const [showAdvancedCoords, setShowAdvancedCoords] = useState(false);
  const [geoLocating, setGeoLocating] = useState(false);
  const [geoError, setGeoError] = useState("");
  const [pickerSearch, setPickerSearch] = useState("");
  const [pickerRecenterTarget, setPickerRecenterTarget] = useState<LatLngTuple | null>(null);

  // Fetch operational risk zones and road blockages
  const refreshOperationalData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const headers = getAuthHeaders();
      const [riskRes, blockRes] = await Promise.all([
        fetch(`${apiBase}/api/risk-zones`, { headers, credentials: "include" }),
        fetch(`${apiBase}/api/road-blockages`, { headers, credentials: "include" }),
      ]);

      if (!riskRes.ok) throw new Error(`Failed to load risk zones (HTTP ${riskRes.status})`);
      if (!blockRes.ok) throw new Error(`Failed to load road blockages (HTTP ${blockRes.status})`);

      const riskData = (await riskRes.json()) as RiskZoneItem[];
      const blockData = (await blockRes.json()) as BlockageReport[];

      setRiskZones(riskData);
      setBlockages(blockData);

      // Default select the highest risk zone if available
      if (riskData.length > 0 && !selectedRiskZone) {
        const top = [...riskData].sort((a, b) => b.risk_level - a.risk_level)[0];
        setSelectedRiskZone(top);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to retrieve operational risk records.");
    } finally {
      setLoading(false);
    }
  }, [apiBase, selectedRiskZone]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void refreshOperationalData();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [refreshOperationalData]);

  // Real Metric Counts
  const metrics = useMemo(() => {
    const highRisk = riskZones.filter((z) => z.risk_level === 3 && z.status === "Active").length;
    const moderateRisk = riskZones.filter((z) => z.risk_level === 2 && z.status === "Active").length;
    const lowRisk = riskZones.filter((z) => z.risk_level === 1 && z.status === "Active").length;

    const confirmed = blockages.filter((b) => b.status === "Confirmed Blocked").length;
    const pendingVerification = blockages.filter(
      (b) => b.status === "Reported" || b.status === "Under Verification"
    ).length;
    const reopened = blockages.filter((b) => b.status === "Reopened").length;

    return {
      highRisk,
      moderateRisk,
      lowRisk,
      confirmed,
      pendingVerification,
      reopened,
    };
  }, [riskZones, blockages]);

  // Coordinate dropdown options from actual incidents & resources
  const coordinateOptions = useMemo(() => {
    const list: { id: string; label: string; lat: number; lon: number }[] = [];
    for (const inc of incidents) {
      if (typeof inc.latitude === "number" && typeof inc.longitude === "number") {
        list.push({
          id: `incident-${inc.id}`,
          label: `Incident · ${inc.title} (${inc.location})`,
          lat: inc.latitude,
          lon: inc.longitude,
        });
      }
    }
    for (const res of resources) {
      if (typeof res.latitude === "number" && typeof res.longitude === "number") {
        list.push({
          id: `resource-${res.id}`,
          label: `Resource · ${res.name} (${res.location})`,
          lat: res.latitude,
          lon: res.longitude,
        });
      }
    }
    return list;
  }, [incidents, resources]);

  const handleSelectOriginRecord = (id: string) => {
    setOriginRecord(id);
    const item = coordinateOptions.find((c) => c.id === id);
    if (item) {
      setOriginLat(String(item.lat));
      setOriginLon(String(item.lon));
    }
  };

  const handleSelectDestRecord = (id: string) => {
    setDestinationRecord(id);
    const item = coordinateOptions.find((c) => c.id === id);
    if (item) {
      setDestLat(String(item.lat));
      setDestLon(String(item.lon));
    }
  };

  // Location Picker Helpers
  const handleLocationPicked = useCallback((pos: LatLngTuple) => {
    const lat = Number(pos[0].toFixed(6));
    const lon = Number(pos[1].toFixed(6));
    setReportLat(String(lat));
    setReportLon(String(lon));
    setGeoError("");
    setPickerRecenterTarget([lat, lon]);
  }, []);

  const handleUseCurrentLocation = useCallback(() => {
    if (!navigator.geolocation) {
      setGeoError("Geolocation is not supported by your browser.");
      return;
    }
    setGeoLocating(true);
    setGeoError("");
    navigator.geolocation.getCurrentPosition(
      (position) => {
        setGeoLocating(false);
        const lat = Number(position.coords.latitude.toFixed(6));
        const lon = Number(position.coords.longitude.toFixed(6));
        if (!isWithinTamilNadu(lat, lon)) {
          setGeoError(
            `Current position (${lat}, ${lon}) is outside the Tamil Nadu operational bounds (lat 8.0–13.6, lon 76.2–80.4). Please click inside the operational bounds on the map.`
          );
          return;
        }
        setReportLat(String(lat));
        setReportLon(String(lon));
        setPickerRecenterTarget([lat, lon]);
      },
      (err) => {
        setGeoLocating(false);
        if (err.code === 1) {
          setGeoError("Location permission denied. Click on the map or type coordinates manually.");
        } else if (err.code === 2) {
          setGeoError("Position unavailable. Please pick a location directly on the map.");
        } else if (err.code === 3) {
          setGeoError("Location request timed out. Please try again or select on the map.");
        } else {
          setGeoError("Unable to acquire location. Please pick on the map.");
        }
      },
      { timeout: 10000, enableHighAccuracy: true }
    );
  }, []);

  const handleSelectLandmarkPreset = (landmarkId: string) => {
    setPickerSearch(landmarkId);
    const item = coordinateOptions.find((c) => c.id === landmarkId);
    if (item) {
      setReportLat(String(item.lat));
      setReportLon(String(item.lon));
      setPickerRecenterTarget([item.lat, item.lon]);
      if (!reportLocation) {
        setReportLocation(item.label);
      }
    }
  };

  // Blockage status transitions
  const handleUpdateBlockageStatus = async (
    report: BlockageReport,
    action: "under-verification" | "verify" | "reopen" | "reject"
  ) => {
    setActionFeedback("");
    setError("");
    const operator = "Duty Officer";

    try {
      const headers = getAuthHeaders({ "Content-Type": "application/json" });
      const changeBody = JSON.stringify({
        changed_by: operator,
        note:
          action === "verify"
            ? "Verified road condition report."
            : action === "reopen"
            ? "Road reopened following physical safety inspection."
            : "Reviewing road report.",
      });

      const endpoint =
        action === "verify"
          ? `${apiBase}/api/road-blockages/${report.id}/verify`
          : action === "reopen"
          ? `${apiBase}/api/road-blockages/${report.id}/reopen`
          : `${apiBase}/api/road-blockages/${report.id}/status?status=${encodeURIComponent(
              action === "reject" ? "Rejected" : "Under Verification"
            )}`;

      const res = await fetch(endpoint, {
        method: action === "under-verification" || action === "reject" ? "PATCH" : "POST",
        headers,
        credentials: "include",
        body: changeBody,
      });

      if (!res.ok) {
        const body: unknown = await res.json().catch(() => null);
        const msg =
          typeof body === "object" && body !== null && "detail" in body
            ? String((body as { detail: unknown }).detail)
            : `Failed to update report status (HTTP ${res.status}).`;
        throw new Error(msg);
      }

      setActionFeedback(`Road closure #${report.id} successfully updated.`);
      await refreshOperationalData();
      onRecordsUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error executing blockage update.");
    }
  };

  // Submit manual road blockage report
  const handleSubmitBlockage = async (e: FormEvent) => {
    e.preventDefault();
    setActionFeedback("");
    setError("");

    const lat = Number(reportLat);
    const lon = Number(reportLon);

    if (!isWithinTamilNadu(lat, lon)) {
      setError("Coordinates must be within Tamil Nadu (lat 8.0–13.6, lon 76.2–80.4).");
      return;
    }

    setSubmittingBlockage(true);
    try {
      const headers = getAuthHeaders({ "Content-Type": "application/json" });
      const res = await fetch(`${apiBase}/api/road-blockages`, {
        method: "POST",
        headers,
        credentials: "include",
        body: JSON.stringify({
          road_segment: reportRoadSegment.trim(),
          location: reportLocation.trim(),
          latitude: lat,
          longitude: lon,
          cause: reportCause,
          severity: reportSeverity,
          description: reportDescription.trim(),
          evidence_reference: reportEvidence.trim() || "Manual field verification",
          reporter: reportOperator.trim() || "Field Observer",
        }),
      });

      if (!res.ok) {
        const body: unknown = await res.json().catch(() => null);
        const msg =
          typeof body === "object" && body !== null && "detail" in body
            ? String((body as { detail: unknown }).detail)
            : `Failed to save blockage report (HTTP ${res.status}).`;
        throw new Error(msg);
      }

      setActionFeedback("Road condition report registered successfully.");
      setShowBlockageModal(false);
      setReportRoadSegment("");
      setReportLocation("");
      setReportLat("");
      setReportLon("");
      setReportDescription("");
      await refreshOperationalData();
      onRecordsUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error submitting road report.");
    } finally {
      setSubmittingBlockage(false);
    }
  };

  // Route Planning Calculation
  const handleCalculateRoute = async (e: FormEvent) => {
    e.preventDefault();
    setRouteError("");
    setRouteFeedback("");
    setRouteResult(null);

    const oLat = Number(originLat);
    const oLon = Number(originLon);
    const dLat = Number(destLat);
    const dLon = Number(destLon);

    if (!isWithinTamilNadu(oLat, oLon) || !isWithinTamilNadu(dLat, dLon)) {
      setRouteError("Origin and destination must be valid Tamil Nadu coordinates.");
      return;
    }

    setRoutingLoading(true);
    try {
      const headers = getAuthHeaders({ "Content-Type": "application/json" });
      const res = await fetch(`${apiBase}/api/road-blockages/route`, {
        method: "POST",
        headers,
        credentials: "include",
        body: JSON.stringify({
          origin: { latitude: oLat, longitude: oLon },
          destination: { latitude: dLat, longitude: dLon },
          vehicle_type: vehicleType,
        }),
      });

      if (!res.ok) {
        const body: unknown = await res.json().catch(() => null);
        const msg =
          typeof body === "object" && body !== null && "detail" in body
            ? String((body as { detail: unknown }).detail)
            : `Routing calculation failed (HTTP ${res.status}).`;
        throw new Error(msg);
      }

      const result = (await res.json()) as RouteResult;
      setRouteResult(result);
      setRouteFeedback("Alternative route calculated avoiding confirmed road closures.");
    } catch (err) {
      setRouteError(
        err instanceof Error
          ? err.message
          : "No verified safe route is available; dispatcher review required."
      );
    } finally {
      setRoutingLoading(false);
    }
  };

  // Determine focus point for the focused map
  const focusedPoint: LatLngTuple | null = useMemo(() => {
    if (activeTab === "routing" && routeResult && routeResult.geometry.coordinates.length > 0) {
      const first = routeResult.geometry.coordinates[0];
      return [first[1], first[0]];
    }
    if (activeTab === "blockages" && selectedBlockage) {
      return [selectedBlockage.latitude, selectedBlockage.longitude];
    }
    if (activeTab === "zones" && selectedRiskZone) {
      // Find a coordinate inside the zone geometry
      const geom = selectedRiskZone.geometry;
      if (geom.type === "Polygon" && Array.isArray(geom.coordinates) && geom.coordinates[0]?.[0]) {
        const coord = geom.coordinates[0][0];
        return [coord[1], coord[0]];
      }
    }
    return null;
  }, [activeTab, routeResult, selectedBlockage, selectedRiskZone]);

  const currentBasemap = BASEMAPS[basemap];

  return (
    <div className="page-container risk-safety-page">
      <section className="page-heading">
        <div>
          <div className="eyebrow">HAZARD ASSESSMENT &amp; OPERATIONAL SAFETY</div>
          <h1>Risk-Zone Management &amp; Road Safety</h1>
          <p>
            Assess localized hazard zones, review and verify road closure reports, and calculate safe alternative transit corridors with confirmed-blockage avoidance.
          </p>
        </div>
        <button
          type="button"
          className="btn-primary"
          onClick={() => setShowBlockageModal(true)}
          style={{
            padding: "8px 16px",
            background: "#dc2626",
            color: "#ffffff",
            borderRadius: "8px",
            border: "none",
            fontWeight: 700,
            cursor: "pointer",
          }}
        >
          + Report Road Blockage
        </button>
      </section>

      <div className="risk-safety-workspace">
        {/* Real counts overview strip */}
        <div className="risk-overview-strip">
          <div className="risk-metric-box high">
            <span className="risk-metric-label">High Risk Zones</span>
            <span className="risk-metric-number">{metrics.highRisk}</span>
            <span className="risk-metric-detail">Active Level 3 regions</span>
          </div>

          <div className="risk-metric-box moderate">
            <span className="risk-metric-label">Moderate Risk</span>
            <span className="risk-metric-number">{metrics.moderateRisk}</span>
            <span className="risk-metric-detail">Active Level 2 regions</span>
          </div>

          <div className="risk-metric-box low">
            <span className="risk-metric-label">Low Risk Zones</span>
            <span className="risk-metric-number">{metrics.lowRisk}</span>
            <span className="risk-metric-detail">Monitored Level 1 regions</span>
          </div>

          <div className="risk-metric-box confirmed">
            <span className="risk-metric-label">Confirmed Blockages</span>
            <span className="risk-metric-number">{metrics.confirmed}</span>
            <span className="risk-metric-detail">Excluded from routing</span>
          </div>

          <div className="risk-metric-box pending">
            <span className="risk-metric-label">Unverified Reports</span>
            <span className="risk-metric-number">{metrics.pendingVerification}</span>
            <span className="risk-metric-detail">Awaiting field assessment</span>
          </div>

          <div className="risk-metric-box reopened">
            <span className="risk-metric-label">Reopened Segments</span>
            <span className="risk-metric-number">{metrics.reopened}</span>
            <span className="risk-metric-detail">Restored corridors</span>
          </div>
        </div>

        {/* Operational Tabs */}
        <div className="risk-tabs-bar">
          <button
            type="button"
            className={`risk-tab-btn ${activeTab === "zones" ? "active" : ""}`}
            onClick={() => setActiveTab("zones")}
          >
            Risk Zones <span className="risk-tab-count">{riskZones.length}</span>
          </button>
          <button
            type="button"
            className={`risk-tab-btn ${activeTab === "blockages" ? "active" : ""}`}
            onClick={() => setActiveTab("blockages")}
          >
            Road Blockage Reports <span className="risk-tab-count">{blockages.length}</span>
          </button>
          <button
            type="button"
            className={`risk-tab-btn ${activeTab === "routing" ? "active" : ""}`}
            onClick={() => setActiveTab("routing")}
          >
            Route Safety &amp; Avoidance{" "}
            {routeResult && <span className="risk-tab-count">Active Route</span>}
          </button>
        </div>

        {(error || parentError) && (
          <div className="map-notice error" role="alert">
            {error || parentError}
          </div>
        )}
        {actionFeedback && (
          <div className="map-notice" role="status">
            {actionFeedback}
          </div>
        )}

        {/* 60% Left Controls & Operational Tables + 40% Focused Safety Map */}
        <div className="risk-workspace-split">
          <div className="risk-tab-content-area">
            {/* TAB 1: RISK ZONES */}
            {activeTab === "zones" && (
              <>
                <div className="risk-action-bar">
                  <h3 style={{ margin: 0, color: "#183b63", fontSize: "16px" }}>
                    Verified Hazard Zones
                  </h3>
                  <span style={{ fontSize: "12px", color: "#64748b" }}>
                    Click a row to focus and inspect polygon details on map
                  </span>
                </div>

                <div className="risk-table-container">
                  {riskZones.length === 0 ? (
                    <div className="empty-state-card">
                      <div className="empty-state-icon">🛡️</div>
                      <h4>No Classified Risk Zones</h4>
                      <p>
                        No active or audited risk polygons are currently logged in the Tamil Nadu database.
                      </p>
                    </div>
                  ) : (
                    <table className="risk-data-table">
                      <thead>
                        <tr>
                          <th>Zone Name</th>
                          <th>Hazard Type</th>
                          <th>Risk Level</th>
                          <th>Status</th>
                          <th>Evidence Source</th>
                          <th>Verified</th>
                        </tr>
                      </thead>
                      <tbody>
                        {riskZones.map((zone) => (
                          <tr
                            key={zone.id}
                            className={selectedRiskZone?.id === zone.id ? "selected" : ""}
                            onClick={() => setSelectedRiskZone(zone)}
                            style={{ cursor: "pointer" }}
                          >
                            <td>
                              <strong>{zone.name}</strong>
                              <div style={{ fontSize: "11px", color: "#64748b" }}>
                                {zone.description || "No description"}
                              </div>
                            </td>
                            <td>{zone.hazard_type}</td>
                            <td>
                              <span className={`badge-level level-${zone.risk_level}`}>
                                Level {zone.risk_level}
                              </span>
                            </td>
                            <td>
                              <span
                                className={`badge-status ${zone.status.toLowerCase().replaceAll(" ", "-")}`}
                              >
                                {zone.status}
                              </span>
                            </td>
                            <td>{zone.evidence_source}</td>
                            <td style={{ fontSize: "11px", color: "#64748b" }}>
                              {zone.verified_at ? new Date(zone.verified_at).toLocaleDateString() : "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              </>
            )}

            {/* TAB 2: ROAD BLOCKAGES */}
            {activeTab === "blockages" && (
              <>
                <div className="risk-action-bar">
                  <h3 style={{ margin: 0, color: "#183b63", fontSize: "16px" }}>
                    Road Condition &amp; Closure Reports
                  </h3>
                  <button
                    type="button"
                    className="table-btn primary"
                    onClick={() => void refreshOperationalData()}
                    disabled={loading}
                  >
                    ↻ Refresh Feed
                  </button>
                </div>

                <div className="risk-table-container">
                  {blockages.length === 0 ? (
                    <div className="empty-state-card">
                      <div className="empty-state-icon">🛣️</div>
                      <h4>No Reported Road Blockages</h4>
                      <p>
                        All major statewide corridors have no reported disruptions. Unreported roads remain of unverified condition.
                      </p>
                    </div>
                  ) : (
                    <table className="risk-data-table">
                      <thead>
                        <tr>
                          <th>Road Segment</th>
                          <th>Location &amp; Cause</th>
                          <th>Status</th>
                          <th>Reported</th>
                          <th>Review Actions</th>
                        </tr>
                      </thead>
                      <tbody>
                        {blockages.map((report) => (
                          <tr
                            key={report.id}
                            className={selectedBlockage?.id === report.id ? "selected" : ""}
                            onClick={() => setSelectedBlockage(report)}
                            style={{ cursor: "pointer" }}
                          >
                            <td>
                              <strong>{report.road_segment}</strong>
                              <div style={{ fontSize: "11px", color: "#64748b" }}>
                                {report.latitude.toFixed(4)}, {report.longitude.toFixed(4)}
                              </div>
                            </td>
                            <td>
                              <div>{report.location}</div>
                              <div style={{ fontSize: "11px", color: "#64748b" }}>
                                Cause: {report.cause} ({report.severity})
                              </div>
                            </td>
                            <td>
                              <span
                                className={`badge-status ${report.status.toLowerCase().replaceAll(" ", "-")}`}
                              >
                                {report.status}
                              </span>
                            </td>
                            <td style={{ fontSize: "11px", color: "#64748b" }}>
                              {report.reported_at ? new Date(report.reported_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : "—"}
                            </td>
                            <td onClick={(e) => e.stopPropagation()}>
                              <div className="table-action-btn-group">
                                {(report.status === "Reported" || report.status === "Reopened") && (
                                  <button
                                    type="button"
                                    className="table-btn"
                                    onClick={() => void handleUpdateBlockageStatus(report, "under-verification")}
                                  >
                                    Verify
                                  </button>
                                )}
                                {report.status === "Under Verification" && (
                                  <>
                                    <button
                                      type="button"
                                      className="table-btn danger"
                                      onClick={() => void handleUpdateBlockageStatus(report, "verify")}
                                    >
                                      Confirm Blocked
                                    </button>
                                    <button
                                      type="button"
                                      className="table-btn"
                                      onClick={() => void handleUpdateBlockageStatus(report, "reject")}
                                    >
                                      Reject
                                    </button>
                                  </>
                                )}
                                {report.status === "Confirmed Blocked" && (
                                  <button
                                    type="button"
                                    className="table-btn success"
                                    onClick={() => void handleUpdateBlockageStatus(report, "reopen")}
                                  >
                                    Reopen Road
                                  </button>
                                )}
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              </>
            )}

            {/* TAB 3: ROUTE SAFETY */}
            {activeTab === "routing" && (
              <div
                style={{
                  background: "#ffffff",
                  border: "1px solid #e2e8f0",
                  borderRadius: "12px",
                  padding: "20px",
                }}
              >
                <h3 style={{ margin: "0 0 8px", color: "#183b63", fontSize: "16px" }}>
                  Blockage-Aware Transit Safety Routing
                </h3>
                <p style={{ margin: "0 0 16px", fontSize: "12.5px", color: "#64748b" }}>
                  Origin and destination endpoints are queried against verified road segment closures. Confirmed blockages are automatically excluded from route generation.
                </p>

                <form onSubmit={handleCalculateRoute} style={{ display: "grid", gap: "14px" }}>
                  <div>
                    <label style={{ display: "block", fontSize: "12px", fontWeight: 700, color: "#475569", marginBottom: "4px" }}>
                      Origin Location
                    </label>
                    <select
                      value={originRecord}
                      onChange={(e) => handleSelectOriginRecord(e.target.value)}
                      style={{ width: "100%", padding: "8px 12px", borderRadius: "8px", border: "1px solid #cbd5e1", marginBottom: "6px" }}
                    >
                      <option value="">Select registered incident / asset or enter below</option>
                      {coordinateOptions.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.label}
                        </option>
                      ))}
                    </select>
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "8px" }}>
                      <input
                        type="number"
                        step="any"
                        placeholder="Origin Latitude (8.0–13.6)"
                        value={originLat}
                        onChange={(e) => {
                          setOriginRecord("");
                          setOriginLat(e.target.value);
                        }}
                        style={{ padding: "8px 10px", borderRadius: "8px", border: "1px solid #cbd5e1", fontSize: "12px" }}
                      />
                      <input
                        type="number"
                        step="any"
                        placeholder="Origin Longitude (76.2–80.4)"
                        value={originLon}
                        onChange={(e) => {
                          setOriginRecord("");
                          setOriginLon(e.target.value);
                        }}
                        style={{ padding: "8px 10px", borderRadius: "8px", border: "1px solid #cbd5e1", fontSize: "12px" }}
                      />
                    </div>
                  </div>

                  <div>
                    <label style={{ display: "block", fontSize: "12px", fontWeight: 700, color: "#475569", marginBottom: "4px" }}>
                      Destination Location
                    </label>
                    <select
                      value={destinationRecord}
                      onChange={(e) => handleSelectDestRecord(e.target.value)}
                      style={{ width: "100%", padding: "8px 12px", borderRadius: "8px", border: "1px solid #cbd5e1", marginBottom: "6px" }}
                    >
                      <option value="">Select registered incident / asset or enter below</option>
                      {coordinateOptions.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.label}
                        </option>
                      ))}
                    </select>
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "8px" }}>
                      <input
                        type="number"
                        step="any"
                        placeholder="Destination Latitude"
                        value={destLat}
                        onChange={(e) => {
                          setDestinationRecord("");
                          setDestLat(e.target.value);
                        }}
                        style={{ padding: "8px 10px", borderRadius: "8px", border: "1px solid #cbd5e1", fontSize: "12px" }}
                      />
                      <input
                        type="number"
                        step="any"
                        placeholder="Destination Longitude"
                        value={destLon}
                        onChange={(e) => {
                          setDestinationRecord("");
                          setDestLon(e.target.value);
                        }}
                        style={{ padding: "8px 10px", borderRadius: "8px", border: "1px solid #cbd5e1", fontSize: "12px" }}
                      />
                    </div>
                  </div>

                  <div>
                    <label style={{ display: "block", fontSize: "12px", fontWeight: 700, color: "#475569", marginBottom: "4px" }}>
                      Emergency Vehicle Profile
                    </label>
                    <select
                      value={vehicleType}
                      onChange={(e) => setVehicleType(e.target.value)}
                      style={{ width: "100%", padding: "8px 12px", borderRadius: "8px", border: "1px solid #cbd5e1" }}
                    >
                      <option value="ambulance">Emergency Ambulance (Rapid Transit)</option>
                      <option value="fire_truck">Heavy Fire Tender / Rescue Rig</option>
                      <option value="heavy_transport">Relief Cargo &amp; Supply Convoy</option>
                    </select>
                  </div>

                  <button
                    type="submit"
                    disabled={routingLoading}
                    style={{
                      padding: "10px 18px",
                      background: "#2563eb",
                      color: "#ffffff",
                      border: "none",
                      borderRadius: "8px",
                      fontWeight: 700,
                      cursor: "pointer",
                      marginTop: "6px",
                    }}
                  >
                    {routingLoading ? "Analyzing Road Network..." : "Calculate Safe Alternative Route"}
                  </button>
                </form>

                {routeFeedback && (
                  <div style={{ marginTop: "14px", padding: "10px 14px", background: "#f0fdf4", color: "#16a34a", borderRadius: "8px", fontSize: "12.5px" }}>
                    {routeFeedback}
                  </div>
                )}
                {routeError && (
                  <div style={{ marginTop: "14px", padding: "10px 14px", background: "#fef2f2", color: "#dc2626", borderRadius: "8px", fontSize: "12.5px" }}>
                    ⚠️ {routeError}
                  </div>
                )}

                {routeResult && (
                  <div style={{ marginTop: "16px", padding: "14px", border: "1px solid #cbd5e1", borderRadius: "10px", background: "#f8fafc" }}>
                    <h4 style={{ margin: "0 0 6px", color: "#183b63", fontSize: "14px" }}>
                      Recommended Safe Route: {(routeResult.distance_m / 1000).toFixed(1)} km
                    </h4>
                    <p style={{ margin: "0 0 4px", fontSize: "12px", color: "#475569" }}>
                      <strong>Estimated Time:</strong>{" "}
                      {routeResult.duration_s ? `${Math.round(routeResult.duration_s / 60)} minutes` : "Unknown"}
                    </p>
                    <p style={{ margin: "0 0 4px", fontSize: "12px", color: "#475569" }}>
                      <strong>Avoidance Action:</strong> {routeResult.rerouting_reason}
                    </p>
                    {routeResult.risk_warning && (
                      <div style={{ marginTop: "6px", padding: "8px 12px", background: "#fff7ed", color: "#ea580c", borderRadius: "6px", fontSize: "12px", fontWeight: 600 }}>
                        ⚠️ {routeResult.risk_warning}
                      </div>
                    )}
                    <div style={{ marginTop: "8px", fontSize: "11px", color: "#94a3b8" }}>
                      {routeResult.safety_notice}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* FOCUSED OPERATIONAL SAFETY MAP (Right Column) */}
          <div className="risk-focused-map-container">
            <div className="risk-focused-map-header">
              <h4>
                {activeTab === "zones" && (selectedRiskZone ? `Focused: ${selectedRiskZone.name}` : "Risk Zone Map View")}
                {activeTab === "blockages" && (selectedBlockage ? `Focused: ${selectedBlockage.road_segment}` : "Road Closure Map View")}
                {activeTab === "routing" && (routeResult ? "Safe Route & Avoidance View" : "Route Inspection Map")}
              </h4>
              <span>Focused Safety View</span>
            </div>

            <MapContainer
              center={DEFAULT_CENTER}
              zoom={7}
              scrollWheelZoom={true}
              className="risk-focused-leaflet-map"
            >
              <TileLayer
                attribution={currentBasemap.attribution}
                url={currentBasemap.url}
                maxZoom={currentBasemap.maxZoom}
              />

              <FocusedMapController focusPoint={focusedPoint} />

              {/* Show selected or top risk zones */}
              {activeTab === "zones" && selectedRiskZone && (
                <GeoJSON
                  key={`focused-zone-${selectedRiskZone.id}`}
                  data={
                    {
                      type: "FeatureCollection",
                      features: [
                        {
                          type: "Feature",
                          geometry: selectedRiskZone.geometry,
                          properties: selectedRiskZone,
                        },
                      ],
                    } as FeatureCollection<Geometry, RiskZoneItem>
                  }
                  style={() => ({
                    color: selectedRiskZone.risk_level === 3 ? "#dc2626" : selectedRiskZone.risk_level === 2 ? "#ea580c" : "#16a34a",
                    fillColor: selectedRiskZone.risk_level === 3 ? "#dc2626" : selectedRiskZone.risk_level === 2 ? "#ea580c" : "#16a34a",
                    fillOpacity: 0.35,
                    weight: 3,
                  })}
                />
              )}

              {/* Show selected blockage marker */}
              {activeTab === "blockages" && selectedBlockage && (
                <Marker
                  position={[selectedBlockage.latitude, selectedBlockage.longitude]}
                  icon={divIcon({
                    className: `gis-marker-icon blockage ${selectedBlockage.status.toLowerCase().replaceAll(" ", "-")}`,
                    html: "<span>×</span>",
                    iconSize: [28, 28],
                    iconAnchor: [14, 14],
                  })}
                >
                  <Popup>
                    <div>
                      <strong>{selectedBlockage.road_segment}</strong>
                      <p style={{ margin: 0 }}>{selectedBlockage.location}</p>
                      <p style={{ margin: 0, fontWeight: 700 }}>Status: {selectedBlockage.status}</p>
                    </div>
                  </Popup>
                </Marker>
              )}

              {/* Show calculated alternative route */}
              {activeTab === "routing" && routeResult && (
                <Polyline
                  positions={routeResult.geometry.coordinates.map(([lon, lat]) => [lat, lon])}
                  color="#2563eb"
                  weight={5}
                  dashArray="2, 6"
                />
              )}
            </MapContainer>

            <div className="risk-focused-map-footer">
              {activeTab === "zones" && (
                <span>
                  Showing polygon boundary for <strong>{selectedRiskZone?.name ?? "selected hazard zone"}</strong>.
                  Colors denote risk severity: Green (L1), Amber (L2), Red (L3).
                </span>
              )}
              {activeTab === "blockages" && (
                <span>
                  Inspecting location of <strong>{selectedBlockage?.road_segment ?? "road closure"}</strong>. Confirmed blockages are strictly avoided by the dispatch optimizer.
                </span>
              )}
              {activeTab === "routing" && (
                <span>
                  {routeResult
                    ? "Displaying vetted corridor avoiding known road blocks. Unreported roads carry unknown condition."
                    : "Enter origin and destination coordinates to evaluate transit viability."}
                </span>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Manual Road Blockage Modal with Interactive Map Picker */}
      {showBlockageModal && (
        <div className="modal-overlay">
          <div className="modal-dialog">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "12px" }}>
              <div>
                <h3 style={{ margin: 0, color: "#183b63", fontSize: "18px" }}>Report Road Blockage / Hazard</h3>
                <span style={{ fontSize: "12px", color: "#64748b" }}>
                  Pinpoint road disruption directly on the map or use your GPS location
                </span>
              </div>
              <button
                type="button"
                onClick={() => setShowBlockageModal(false)}
                style={{ background: "none", border: "none", fontSize: "18px", cursor: "pointer", color: "#64748b" }}
              >
                ✕
              </button>
            </div>

            <form onSubmit={handleSubmitBlockage} style={{ display: "grid", gap: "12px" }}>
              {/* PRIMARY LOCATION METHOD: Map Picker + Search + Geolocation */}
              <div style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: "10px", padding: "12px" }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px", flexWrap: "wrap", gap: "8px" }}>
                  <label style={{ fontSize: "12px", fontWeight: 700, color: "#1e293b", margin: 0 }}>
                    Select Hazard Location on Map *
                  </label>
                  <button
                    type="button"
                    className="picker-btn primary"
                    onClick={handleUseCurrentLocation}
                    disabled={geoLocating}
                  >
                    {geoLocating ? "Acquiring GPS..." : "📍 Use My Current Location"}
                  </button>
                </div>

                {/* Preset Landmark / Known Location Jump */}
                <div className="picker-search-bar">
                  <select
                    className="picker-search-input"
                    value={pickerSearch}
                    onChange={(e) => handleSelectLandmarkPreset(e.target.value)}
                  >
                    <option value="">Jump map to known incident or resource location...</option>
                    {coordinateOptions.map((item) => (
                      <option key={`picker-opt-${item.id}`} value={item.id}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                </div>

                {/* Interactive Map Picker Container */}
                <div className="picker-map-stage">
                  <MapContainer
                    center={
                      reportLat && reportLon && isWithinTamilNadu(Number(reportLat), Number(reportLon))
                        ? [Number(reportLat), Number(reportLon)]
                        : DEFAULT_CENTER
                    }
                    zoom={reportLat && reportLon ? 13 : 7}
                    scrollWheelZoom={true}
                    className="picker-leaflet-map"
                  >
                    <TileLayer
                      attribution={currentBasemap.attribution}
                      url={currentBasemap.url}
                      maxZoom={currentBasemap.maxZoom}
                    />
                    <LocationPickerMapEvents onSelectPosition={handleLocationPicked} />
                    <LocationPickerRecenter center={pickerRecenterTarget} />

                    {reportLat && reportLon && isWithinTamilNadu(Number(reportLat), Number(reportLon)) && (
                      <Marker
                        position={[Number(reportLat), Number(reportLon)]}
                        draggable={true}
                        eventHandlers={{
                          dragend(e) {
                            const marker = e.target as LeafletMarker;
                            const pos = marker.getLatLng();
                            handleLocationPicked([pos.lat, pos.lng]);
                          },
                        }}
                        icon={divIcon({
                          className: "gis-marker-icon blockage confirmed-blocked",
                          html: "<span>📍</span>",
                          iconSize: [32, 32],
                          iconAnchor: [16, 16],
                        })}
                      />
                    )}
                  </MapContainer>
                  <div className="picker-map-hint">
                    <span>💡 Click map or drag marker to set exact closure coordinates.</span>
                    <span>Tamil Nadu Grid: 8.0°–13.6°N, 76.2°–80.4°E</span>
                  </div>
                </div>

                {/* Selected Coordinate Status Badge */}
                {reportLat && reportLon ? (
                  <div className={`picker-coords-badge ${isWithinTamilNadu(Number(reportLat), Number(reportLon)) ? "" : "invalid"}`}>
                    <div>
                      <strong>Selected Coordinates:</strong> {reportLat}, {reportLon}
                      {isWithinTamilNadu(Number(reportLat), Number(reportLon)) ? (
                        <span style={{ marginLeft: "8px", color: "#15803d", fontWeight: 600 }}>✓ Within Tamil Nadu Zone</span>
                      ) : (
                        <span style={{ marginLeft: "8px", color: "#b91c1c", fontWeight: 600 }}>⚠ Outside Tamil Nadu Bounds!</span>
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="notice-pill">
                    <span>⚠️ No location selected yet. Click the map above or use GPS to set road coordinates.</span>
                  </div>
                )}

                {geoError && (
                  <div style={{ color: "#b91c1c", fontSize: "11.5px", marginTop: "6px", fontWeight: 500 }}>
                    {geoError}
                  </div>
                )}

                {/* Advanced Collapsible Coordinates Section */}
                <div style={{ marginTop: "8px" }}>
                  <button
                    type="button"
                    className="advanced-toggle-btn"
                    onClick={() => setShowAdvancedCoords(!showAdvancedCoords)}
                  >
                    {showAdvancedCoords ? "▲ Hide Advanced Coordinate Entry" : "▼ Advanced: Manual Coordinates Entry"}
                  </button>

                  {showAdvancedCoords && (
                    <div className="advanced-coords-box">
                      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px" }}>
                        <div>
                          <label style={{ display: "block", fontSize: "11px", fontWeight: 700, color: "#475569", marginBottom: "3px" }}>
                            Manual Latitude (8.0–13.6)
                          </label>
                          <input
                            type="number"
                            step="any"
                            placeholder="e.g. 13.0456"
                            value={reportLat}
                            onChange={(e) => {
                              setReportLat(e.target.value);
                              const numLat = Number(e.target.value);
                              const numLon = Number(reportLon);
                              if (isWithinTamilNadu(numLat, numLon)) {
                                setPickerRecenterTarget([numLat, numLon]);
                              }
                            }}
                            style={{ width: "100%", padding: "6px 10px", borderRadius: "6px", border: "1px solid #cbd5e1", fontSize: "12px" }}
                          />
                        </div>
                        <div>
                          <label style={{ display: "block", fontSize: "11px", fontWeight: 700, color: "#475569", marginBottom: "3px" }}>
                            Manual Longitude (76.2–80.4)
                          </label>
                          <input
                            type="number"
                            step="any"
                            placeholder="e.g. 80.1234"
                            value={reportLon}
                            onChange={(e) => {
                              setReportLon(e.target.value);
                              const numLat = Number(reportLat);
                              const numLon = Number(e.target.value);
                              if (isWithinTamilNadu(numLat, numLon)) {
                                setPickerRecenterTarget([numLat, numLon]);
                              }
                            }}
                            style={{ width: "100%", padding: "6px 10px", borderRadius: "6px", border: "1px solid #cbd5e1", fontSize: "12px" }}
                          />
                        </div>
                      </div>
                      <span style={{ fontSize: "11px", color: "#64748b", marginTop: "4px", display: "block" }}>
                        Coordinates are required by the routing engine to avoid closed segments during dispatch.
                      </span>
                    </div>
                  )}
                </div>
              </div>

              {/* Road Name & Landmark Fields */}
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px" }}>
                <div>
                  <label style={{ display: "block", fontSize: "12px", fontWeight: 700, color: "#475569", marginBottom: "4px" }}>
                    Road Segment / Highway Name *
                  </label>
                  <input
                    required
                    type="text"
                    placeholder="e.g. NH-48 Sriperumbudur Highway"
                    value={reportRoadSegment}
                    onChange={(e) => setReportRoadSegment(e.target.value)}
                    style={{ width: "100%", padding: "8px 12px", borderRadius: "8px", border: "1px solid #cbd5e1" }}
                  />
                </div>
                <div>
                  <label style={{ display: "block", fontSize: "12px", fontWeight: 700, color: "#475569", marginBottom: "4px" }}>
                    Location / Landmark Description *
                  </label>
                  <input
                    required
                    type="text"
                    placeholder="e.g. Near Chembarambakkam outflow canal"
                    value={reportLocation}
                    onChange={(e) => setReportLocation(e.target.value)}
                    style={{ width: "100%", padding: "8px 12px", borderRadius: "8px", border: "1px solid #cbd5e1" }}
                  />
                </div>
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px" }}>
                <div>
                  <label style={{ display: "block", fontSize: "12px", fontWeight: 700, color: "#475569", marginBottom: "4px" }}>
                    Cause of Disruption
                  </label>
                  <select
                    value={reportCause}
                    onChange={(e) => setReportCause(e.target.value)}
                    style={{ width: "100%", padding: "8px 12px", borderRadius: "8px", border: "1px solid #cbd5e1" }}
                  >
                    <option value="Flooding">Flooding / Waterlogging</option>
                    <option value="Landslide">Landslide / Mudflow</option>
                    <option value="Tree Fall">Fallen Trees / Power Lines</option>
                    <option value="Bridge Damage">Structural Bridge Damage</option>
                    <option value="Accident">Accident / Debris</option>
                    <option value="Other">Other Obstruction</option>
                  </select>
                </div>
                <div>
                  <label style={{ display: "block", fontSize: "12px", fontWeight: 700, color: "#475569", marginBottom: "4px" }}>
                    Reported Severity
                  </label>
                  <select
                    value={reportSeverity}
                    onChange={(e) => setReportSeverity(e.target.value)}
                    style={{ width: "100%", padding: "8px 12px", borderRadius: "8px", border: "1px solid #cbd5e1" }}
                  >
                    <option value="Critical">Critical (Total Impasse)</option>
                    <option value="High">High (Submerged / Blocked)</option>
                    <option value="Medium">Medium (Single Lane Only)</option>
                    <option value="Low">Low (Caution Advised)</option>
                  </select>
                </div>
              </div>

              <div>
                <label style={{ display: "block", fontSize: "12px", fontWeight: 700, color: "#475569", marginBottom: "4px" }}>
                  Incident Description &amp; Field Notes
                </label>
                <textarea
                  rows={2}
                  placeholder="Water level over 2 feet across road; impassable for light emergency vehicles."
                  value={reportDescription}
                  onChange={(e) => setReportDescription(e.target.value)}
                  style={{ width: "100%", padding: "8px 12px", borderRadius: "8px", border: "1px solid #cbd5e1", fontSize: "12.5px" }}
                />
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px" }}>
                <div>
                  <label style={{ display: "block", fontSize: "12px", fontWeight: 700, color: "#475569", marginBottom: "4px" }}>
                    Evidence / Verification Reference
                  </label>
                  <input
                    type="text"
                    placeholder="e.g. Police control room call / SDRF Patrol"
                    value={reportEvidence}
                    onChange={(e) => setReportEvidence(e.target.value)}
                    style={{ width: "100%", padding: "8px 12px", borderRadius: "8px", border: "1px solid #cbd5e1", fontSize: "12px" }}
                  />
                </div>
                <div>
                  <label style={{ display: "block", fontSize: "12px", fontWeight: 700, color: "#475569", marginBottom: "4px" }}>
                    Reporter / Duty Operator
                  </label>
                  <input
                    type="text"
                    placeholder="Duty Officer Name"
                    value={reportOperator}
                    onChange={(e) => setReportOperator(e.target.value)}
                    style={{ width: "100%", padding: "8px 12px", borderRadius: "8px", border: "1px solid #cbd5e1", fontSize: "12px" }}
                  />
                </div>
              </div>

              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "10px" }}>
                <span style={{ fontSize: "11px", color: "#64748b" }}>
                  * All new reports enter verification queue as unconfirmed.
                </span>
                <div style={{ display: "flex", gap: "10px" }}>
                  <button
                    type="button"
                    onClick={() => setShowBlockageModal(false)}
                    style={{
                      padding: "8px 16px",
                      border: "1px solid #cbd5e1",
                      borderRadius: "8px",
                      background: "#ffffff",
                      color: "#475569",
                      fontWeight: 600,
                      cursor: "pointer",
                    }}
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={submittingBlockage || !reportLat || !reportLon}
                    style={{
                      padding: "8px 18px",
                      border: "none",
                      borderRadius: "8px",
                      background: !reportLat || !reportLon ? "#94a3b8" : "#dc2626",
                      color: "#ffffff",
                      fontWeight: 700,
                      cursor: !reportLat || !reportLon ? "not-allowed" : "pointer",
                    }}
                  >
                    {submittingBlockage ? "Submitting Report..." : "Submit Blockage Report"}
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
