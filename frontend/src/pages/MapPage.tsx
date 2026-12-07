import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  GeoJSON,
  MapContainer,
  Marker,
  Popup,
  TileLayer,
  useMap,
} from "react-leaflet";
import { divIcon } from "leaflet";
import type { LatLngTuple } from "leaflet";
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

export interface BlockageReportSummary {
  id: number;
  road_segment: string;
  location: string;
  latitude: number;
  longitude: number;
  cause: string;
  description: string;
  severity: string;
  source: string;
  status: "Reported" | "Under Verification" | "Confirmed Blocked" | "Reopened" | "Rejected";
  reported_at: string;
  verified_at: string | null;
}

export interface RiskZoneFeatureProperties {
  id: number;
  name: string;
  hazard_type: string;
  risk_level: number;
  risk_label: string;
  status: "Active" | "Inactive" | "Under Review" | "Deactivated";
  description: string;
  evidence_source: string;
  verified_at: string;
}

type RiskGeoJson = FeatureCollection<Geometry, RiskZoneFeatureProperties>;

interface MapPageProps {
  apiBase: string;
  incidents: Incident[];
  resources: Resource[];
  assignments: DispatchAssignment[];
  loading: boolean;
  error: string;
  onRecordsUpdated: () => void;
}

type SelectedEntity =
  | { type: "incident"; data: Incident }
  | { type: "resource"; data: Resource }
  | { type: "risk"; data: RiskZoneFeatureProperties }
  | { type: "blockage"; data: BlockageReportSummary };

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

function MapController({
  center,
  zoom,
  focusPoint,
}: {
  center: LatLngTuple;
  zoom: number;
  focusPoint: LatLngTuple | null;
}) {
  const map = useMap();

  useEffect(() => {
    if (focusPoint) {
      map.flyTo(focusPoint, 12, { duration: 0.6 });
    }
  }, [map, focusPoint]);

  useEffect(() => {
    if (!focusPoint) {
      map.flyTo(center, zoom, { duration: 0.5 });
    }
  }, [map, center, zoom, focusPoint]);

  return null;
}

export const MapPage: React.FC<MapPageProps> = ({
  apiBase,
  incidents,
  resources,
  loading,
  error,
  onRecordsUpdated,
}) => {
  const [basemap, setBasemap] = useState<BasemapId>("road");
  const [search, setSearch] = useState("");
  const [showIncidents, setShowIncidents] = useState(true);
  const [showResources, setShowResources] = useState(true);
  const [showRiskZones, setShowRiskZones] = useState(true);
  const [showBlockages, setShowBlockages] = useState(true);

  const [riskZones, setRiskZones] = useState<RiskGeoJson | null>(null);
  const [blockages, setBlockages] = useState<BlockageReportSummary[]>([]);
  const [dataFetching, setDataFetching] = useState(false);
  const [fetchError, setFetchError] = useState("");

  const [selectedEntity, setSelectedEntity] = useState<SelectedEntity | null>(null);
  const [focusPoint, setFocusPoint] = useState<LatLngTuple | null>(null);

  // Fetch real risk zones and road blockages from API
  const refreshAuxiliaryData = useCallback(async () => {
    setDataFetching(true);
    setFetchError("");
    try {
      const [riskRes, blockRes] = await Promise.all([
        fetch(`${apiBase}/api/risk-zones/geojson`),
        fetch(`${apiBase}/api/road-blockages`),
      ]);

      if (riskRes.ok) {
        const riskData = (await riskRes.json()) as RiskGeoJson;
        setRiskZones(riskData);
      }
      if (blockRes.ok) {
        const blockData = (await blockRes.json()) as BlockageReportSummary[];
        setBlockages(blockData);
      }
    } catch (err) {
      setFetchError(
        err instanceof Error ? err.message : "Failed to load geospatial auxiliary feeds."
      );
    } finally {
      setDataFetching(false);
    }
  }, [apiBase]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void refreshAuxiliaryData();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [refreshAuxiliaryData]);

  // Real statistics computation
  const stats = useMemo(() => {
    const validIncidents = incidents.filter(
      (i) => typeof i.latitude === "number" && typeof i.longitude === "number" && isWithinTamilNadu(i.latitude, i.longitude)
    );
    const validResources = resources.filter(
      (r) => typeof r.latitude === "number" && typeof r.longitude === "number" && isWithinTamilNadu(r.latitude, r.longitude)
    );
    const activeRiskZones = riskZones
      ? riskZones.features.filter((f) => f.properties?.status === "Active").length
      : 0;
    const activeBlockages = blockages.filter(
      (b) => b.status === "Confirmed Blocked" || b.status === "Reported" || b.status === "Under Verification"
    ).length;

    return {
      totalIncidents: incidents.length,
      mappedIncidents: validIncidents.length,
      totalResources: resources.length,
      mappedResources: validResources.length,
      activeRiskZones,
      activeBlockages,
    };
  }, [incidents, resources, riskZones, blockages]);

  // Filtering based on search
  const query = search.trim().toLowerCase();

  const filteredIncidents = useMemo(() => {
    return incidents.filter((i) => {
      if (typeof i.latitude !== "number" || typeof i.longitude !== "number") return false;
      if (!isWithinTamilNadu(i.latitude, i.longitude)) return false;
      if (!query) return true;
      return (
        i.title.toLowerCase().includes(query) ||
        i.location.toLowerCase().includes(query) ||
        i.disaster_type.toLowerCase().includes(query) ||
        i.severity.toLowerCase().includes(query)
      );
    });
  }, [incidents, query]);

  const filteredResources = useMemo(() => {
    return resources.filter((r) => {
      if (typeof r.latitude !== "number" || typeof r.longitude !== "number") return false;
      if (!isWithinTamilNadu(r.latitude, r.longitude)) return false;
      if (!query) return true;
      return (
        r.name.toLowerCase().includes(query) ||
        r.location.toLowerCase().includes(query) ||
        r.resource_type.toLowerCase().includes(query) ||
        r.status.toLowerCase().includes(query)
      );
    });
  }, [resources, query]);

  const filteredBlockages = useMemo(() => {
    return blockages.filter((b) => {
      if (!isWithinTamilNadu(b.latitude, b.longitude)) return false;
      if (!query) return true;
      return (
        b.road_segment.toLowerCase().includes(query) ||
        b.location.toLowerCase().includes(query) ||
        b.cause.toLowerCase().includes(query) ||
        b.status.toLowerCase().includes(query)
      );
    });
  }, [blockages, query]);

  // Icons for Map
  const makeIncidentIcon = (severity: string) => {
    const sevClass = severity.toLowerCase();
    return divIcon({
      className: `gis-marker-icon incident ${sevClass}`,
      html: `<span>${severity.charAt(0)}</span>`,
      iconSize: [26, 26],
      iconAnchor: [13, 13],
      popupAnchor: [0, -13],
    });
  };

  const makeResourceIcon = (status: string) => {
    const statusClass = status.toLowerCase().replaceAll(" ", "-");
    return divIcon({
      className: `gis-marker-icon resource ${statusClass}`,
      html: "<span>R</span>",
      iconSize: [26, 26],
      iconAnchor: [13, 13],
      popupAnchor: [0, -13],
    });
  };

  const makeBlockageIcon = (status: string) => {
    const tone = status.toLowerCase().replaceAll(" ", "-");
    return divIcon({
      className: `gis-marker-icon blockage ${tone}`,
      html: "<span>×</span>",
      iconSize: [24, 24],
      iconAnchor: [12, 12],
      popupAnchor: [0, -12],
    });
  };

  const handleZoomToState = () => {
    setSelectedEntity(null);
    setFocusPoint(null);
  };

  const currentBasemap = BASEMAPS[basemap];

  return (
    <div className="page-container map-page">
      <section className="page-heading">
        <div>
          <div className="eyebrow">GEOGRAPHICAL MONITORING WORKSPACE</div>
          <h1>Statewide Operations GIS Map</h1>
          <p>
            Real-time full-state tactical map displaying live incidents, fleet asset locations, verified road closures, and hazard polygons across Tamil Nadu.
          </p>
        </div>
      </section>

      <div className="statewide-workspace">
        {/* Real API Statistics Strip */}
        <div className="map-stats-strip">
          <div className="map-stat-card">
            <div className="map-stat-icon incident">⚡</div>
            <div className="map-stat-content">
              <span className="map-stat-value">{stats.totalIncidents}</span>
              <span className="map-stat-label">Active Incidents</span>
              <span className="map-stat-subtext">{stats.mappedIncidents} mapped statewide</span>
            </div>
          </div>

          <div className="map-stat-card">
            <div className="map-stat-icon resource">🚑</div>
            <div className="map-stat-content">
              <span className="map-stat-value">{stats.totalResources}</span>
              <span className="map-stat-label">Emergency Fleet</span>
              <span className="map-stat-subtext">{stats.mappedResources} tracked units</span>
            </div>
          </div>

          <div className="map-stat-card">
            <div className="map-stat-icon risk">⚠️</div>
            <div className="map-stat-content">
              <span className="map-stat-value">{stats.activeRiskZones}</span>
              <span className="map-stat-label">Active Risk Zones</span>
              <span className="map-stat-subtext">Classified polygons</span>
            </div>
          </div>

          <div className="map-stat-card">
            <div className="map-stat-icon blockage">⛔</div>
            <div className="map-stat-content">
              <span className="map-stat-value">{stats.activeBlockages}</span>
              <span className="map-stat-label">Road Blockages</span>
              <span className="map-stat-subtext">Active & under review</span>
            </div>
          </div>
        </div>

        {/* Compact Top Toolbar */}
        <div className="map-workspace-toolbar">
          <div className="map-toolbar-left">
            <div className="map-search-input-wrapper">
              <span className="map-search-icon">🔍</span>
              <input
                type="text"
                className="map-search-input"
                placeholder="Search incidents, resources, roads..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>

            <div className="map-toolbar-layer-toggles">
              <button
                type="button"
                className={`layer-toggle-btn ${showIncidents ? "active" : ""}`}
                onClick={() => setShowIncidents(!showIncidents)}
                title="Toggle Incident markers"
              >
                <i>⚡</i> Incidents ({filteredIncidents.length})
              </button>
              <button
                type="button"
                className={`layer-toggle-btn ${showResources ? "active" : ""}`}
                onClick={() => setShowResources(!showResources)}
                title="Toggle Fleet markers"
              >
                <i>🚑</i> Fleet ({filteredResources.length})
              </button>
              <button
                type="button"
                className={`layer-toggle-btn ${showRiskZones ? "active" : ""}`}
                onClick={() => setShowRiskZones(!showRiskZones)}
                title="Toggle Risk Polygons"
              >
                <i>⚠️</i> Risk Zones
              </button>
              <button
                type="button"
                className={`layer-toggle-btn ${showBlockages ? "active" : ""}`}
                onClick={() => setShowBlockages(!showBlockages)}
                title="Toggle Road Blockages"
              >
                <i>⛔</i> Blockages ({filteredBlockages.length})
              </button>
            </div>
          </div>

          <div className="map-toolbar-right">
            <div className="basemap-segmented">
              <button
                type="button"
                className={`basemap-segment-btn ${basemap === "road" ? "active" : ""}`}
                onClick={() => setBasemap("road")}
              >
                Road Map
              </button>
              <button
                type="button"
                className={`basemap-segment-btn ${basemap === "satellite" ? "active" : ""}`}
                onClick={() => setBasemap("satellite")}
              >
                Satellite
              </button>
            </div>

            <button
              type="button"
              className="map-tool-btn"
              onClick={handleZoomToState}
              title="Reset view to entire Tamil Nadu bounds"
            >
              ⛶ Zoom to State
            </button>

            <button
              type="button"
              className="map-tool-btn"
              onClick={() => {
                onRecordsUpdated();
                void refreshAuxiliaryData();
              }}
              disabled={loading || dataFetching}
              title="Refresh all geospatial data"
            >
              ↻ {loading || dataFetching ? "Refreshing..." : "Refresh"}
            </button>
          </div>
        </div>

        {(error || fetchError) && (
          <div className="map-notice error" role="alert">
            {error || fetchError}
          </div>
        )}

        {/* 75% Map Stage + 25% Collapsible Details Panel */}
        <div className={`map-stage-container ${selectedEntity ? "has-panel" : ""}`}>
          <div className="map-canvas-card">
            <MapContainer
              center={DEFAULT_CENTER}
              zoom={7}
              scrollWheelZoom={true}
              className="statewide-map-canvas"
            >
              <TileLayer
                attribution={currentBasemap.attribution}
                url={currentBasemap.url}
                maxZoom={currentBasemap.maxZoom}
              />

              <MapController
                center={DEFAULT_CENTER}
                zoom={7}
                focusPoint={focusPoint}
              />

              {/* Incidents Layer */}
              {showIncidents &&
                filteredIncidents.map((incident) => (
                  <Marker
                    key={`inc-${incident.id}`}
                    position={[incident.latitude as number, incident.longitude as number]}
                    icon={makeIncidentIcon(incident.severity)}
                    eventHandlers={{
                      click: () => {
                        setSelectedEntity({ type: "incident", data: incident });
                        setFocusPoint([incident.latitude as number, incident.longitude as number]);
                      },
                    }}
                  >
                    <Popup>
                      <div className="map-popup">
                        <span className="map-popup-type">INCIDENT REPORT</span>
                        <strong>{incident.title}</strong>
                        <span>{incident.disaster_type} · {incident.severity} Severity</span>
                        <span>{incident.location}</span>
                        <span>Status: {incident.status}</span>
                      </div>
                    </Popup>
                  </Marker>
                ))}

              {/* Resources Layer */}
              {showResources &&
                filteredResources.map((resource) => (
                  <Marker
                    key={`res-${resource.id}`}
                    position={[resource.latitude as number, resource.longitude as number]}
                    icon={makeResourceIcon(resource.status)}
                    eventHandlers={{
                      click: () => {
                        setSelectedEntity({ type: "resource", data: resource });
                        setFocusPoint([resource.latitude as number, resource.longitude as number]);
                      },
                    }}
                  >
                    <Popup>
                      <div className="map-popup">
                        <span className="map-popup-type">EMERGENCY ASSET</span>
                        <strong>{resource.name}</strong>
                        <span>{resource.resource_type}</span>
                        <span>{resource.location}</span>
                        <span>Available: {resource.available_quantity} / {resource.quantity}</span>
                      </div>
                    </Popup>
                  </Marker>
                ))}

              {/* Risk Zones GeoJSON Layer */}
              {showRiskZones && riskZones && (
                <GeoJSON
                  key={JSON.stringify(riskZones)}
                  data={riskZones}
                  style={(feature) => {
                    const level = feature?.properties?.risk_level ?? 1;
                    const status = feature?.properties?.status ?? "Active";
                    const color =
                      status === "Deactivated"
                        ? "#94a3b8"
                        : level === 3
                        ? "#dc2626"
                        : level === 2
                        ? "#ea580c"
                        : "#16a34a";
                    return {
                      color,
                      fillColor: color,
                      fillOpacity: status === "Active" ? 0.28 : 0.1,
                      weight: status === "Active" ? 2.5 : 1.5,
                      dashArray: status === "Under Review" ? "5, 5" : undefined,
                    };
                  }}
                  onEachFeature={(feature, layer) => {
                    const props = feature.properties as RiskZoneFeatureProperties;
                    layer.on({
                      click: () => {
                        setSelectedEntity({ type: "risk", data: props });
                      },
                    });
                    layer.bindPopup(`
                      <div class="map-popup">
                        <span class="map-popup-type" style="color: #dc2626">RISK ZONE (LEVEL ${props.risk_level})</span>
                        <strong>${props.name}</strong>
                        <span>Hazard: ${props.hazard_type}</span>
                        <span>Status: ${props.status}</span>
                        <span>Source: ${props.evidence_source}</span>
                      </div>
                    `);
                  }}
                />
              )}

              {/* Road Blockages Layer */}
              {showBlockages &&
                filteredBlockages.map((blockage) => (
                  <Marker
                    key={`block-${blockage.id}`}
                    position={[blockage.latitude, blockage.longitude]}
                    icon={makeBlockageIcon(blockage.status)}
                    eventHandlers={{
                      click: () => {
                        setSelectedEntity({ type: "blockage", data: blockage });
                        setFocusPoint([blockage.latitude, blockage.longitude]);
                      },
                    }}
                  >
                    <Popup>
                      <div className="map-popup">
                        <span className="map-popup-type">ROAD BLOCKAGE</span>
                        <strong>{blockage.road_segment}</strong>
                        <span>{blockage.location} · {blockage.cause}</span>
                        <span>Status: {blockage.status}</span>
                      </div>
                    </Popup>
                  </Marker>
                ))}
            </MapContainer>

            {/* Clear Legend overlay */}
            <div className="map-canvas-floating-legend">
              <div className="floating-legend-header">Geospatial Legend</div>
              <div className="floating-legend-row">
                <span className="legend-item">
                  <i className="legend-color-dot" style={{ background: "#dc2626" }} /> Critical Incident
                </span>
                <span className="legend-item">
                  <i className="legend-color-dot" style={{ background: "#ea580c" }} /> High Severity
                </span>
                <span className="legend-item">
                  <i className="legend-color-dot" style={{ background: "#16a34a" }} /> Asset Available
                </span>
                <span className="legend-item">
                  <i className="legend-color-dot" style={{ background: "#2563eb" }} /> Dispatched
                </span>
              </div>
              <div className="floating-legend-row">
                <span className="legend-item">
                  <i className="legend-color-rect" style={{ background: "#dc2626" }} /> High Risk (L3)
                </span>
                <span className="legend-item">
                  <i className="legend-color-rect" style={{ background: "#ea580c" }} /> Moderate Risk (L2)
                </span>
                <span className="legend-item">
                  <i className="legend-color-rect" style={{ background: "#16a34a" }} /> Low Risk (L1)
                </span>
                <span className="legend-item">
                  <i className="legend-color-dot" style={{ background: "#dc2626" }} /> Confirmed Closure
                </span>
              </div>
            </div>
          </div>

          {/* Collapsible Details Panel */}
          {selectedEntity && (
            <div className="map-selected-details-panel">
              <div className="panel-header">
                <div className="panel-title-area">
                  <span className={`panel-badge ${selectedEntity.type}`}>
                    {selectedEntity.type}
                  </span>
                  <h3 style={{ margin: "2px 0 0", fontSize: "16px", color: "#183b63" }}>
                    {selectedEntity.type === "incident" && selectedEntity.data.title}
                    {selectedEntity.type === "resource" && selectedEntity.data.name}
                    {selectedEntity.type === "risk" && selectedEntity.data.name}
                    {selectedEntity.type === "blockage" && selectedEntity.data.road_segment}
                  </h3>
                </div>
                <button
                  type="button"
                  className="panel-close-btn"
                  onClick={() => setSelectedEntity(null)}
                  title="Close panel"
                >
                  ✕
                </button>
              </div>

              <div className="panel-body-grid">
                {selectedEntity.type === "incident" && (
                  <>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Disaster Type &amp; Severity</span>
                      <span className="panel-field-value">
                        {selectedEntity.data.disaster_type} · <strong>{selectedEntity.data.severity}</strong>
                      </span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Location</span>
                      <span className="panel-field-value">{selectedEntity.data.location}</span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Coordinates</span>
                      <span className="panel-field-value">
                        {selectedEntity.data.latitude?.toFixed(4)}, {selectedEntity.data.longitude?.toFixed(4)}
                      </span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Status</span>
                      <span className="panel-field-value">{selectedEntity.data.status}</span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Description</span>
                      <span className="panel-field-value">
                        {selectedEntity.data.description || "No description provided."}
                      </span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Reported At</span>
                      <span className="panel-field-value">{selectedEntity.data.created_at}</span>
                    </div>
                  </>
                )}

                {selectedEntity.type === "resource" && (
                  <>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Resource Type</span>
                      <span className="panel-field-value">{selectedEntity.data.resource_type}</span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Depot Location</span>
                      <span className="panel-field-value">{selectedEntity.data.location}</span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Total Fleet Units</span>
                      <span className="panel-field-value">{selectedEntity.data.quantity}</span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Available Capacity</span>
                      <span className="panel-field-value">
                        <strong>{selectedEntity.data.available_quantity} available</strong> (
                        {selectedEntity.data.allocated_quantity} dispatched)
                      </span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Status</span>
                      <span className="panel-field-value">{selectedEntity.data.status}</span>
                    </div>
                  </>
                )}

                {selectedEntity.type === "risk" && (
                  <>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Hazard Classification</span>
                      <span className="panel-field-value">
                        Level {selectedEntity.data.risk_level} ({selectedEntity.data.risk_label})
                      </span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Hazard Type</span>
                      <span className="panel-field-value">{selectedEntity.data.hazard_type}</span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Operational Status</span>
                      <span className="panel-field-value">{selectedEntity.data.status}</span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Evidence Source</span>
                      <span className="panel-field-value">{selectedEntity.data.evidence_source}</span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Description</span>
                      <span className="panel-field-value">
                        {selectedEntity.data.description || "No details specified."}
                      </span>
                    </div>
                  </>
                )}

                {selectedEntity.type === "blockage" && (
                  <>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Location</span>
                      <span className="panel-field-value">{selectedEntity.data.location}</span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Blockage Cause</span>
                      <span className="panel-field-value">{selectedEntity.data.cause}</span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Verification Status</span>
                      <span className="panel-field-value">
                        <strong>{selectedEntity.data.status}</strong>
                      </span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Source</span>
                      <span className="panel-field-value">{selectedEntity.data.source}</span>
                    </div>
                    <div className="panel-field-group">
                      <span className="panel-field-label">Reported Timestamp</span>
                      <span className="panel-field-value">{selectedEntity.data.reported_at}</span>
                    </div>
                  </>
                )}

                <button
                  type="button"
                  className="panel-action-btn"
                  onClick={handleZoomToState}
                >
                  Reset Focus to Entire State
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
