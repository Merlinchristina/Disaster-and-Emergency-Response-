import { useCallback, useEffect, useMemo, useState } from "react";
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
import type { LatLngTuple } from "leaflet";
import type { FeatureCollection, Geometry } from "geojson";
import "leaflet/dist/leaflet.css";
import "./StatewideMap.css";
import {
  BASEMAPS,
  TAMIL_NADU_COORDINATE_BOUNDS,
  TAMIL_NADU_MAP_CENTER,
} from "./mapProviders";
import type { BasemapId } from "./mapProviders";
import {
  RoadBlockagePanel,
  type BlockageConfig,
  type BlockageReport,
  type BlockageRoute,
  type MapAssignment,
} from "./RoadBlockagePanel";

export interface MapIncident {
  id: number;
  title: string;
  disaster_type: string;
  location: string;
  severity: string;
  description: string;
  status: string;
  created_at: string;
  latitude: number | null;
  longitude: number | null;
}

export interface MapResource {
  id: number;
  name: string;
  resource_type: string;
  location: string;
  quantity: number;
  status: string;
  latitude: number | null;
  longitude: number | null;
  allocated_quantity?: number;
  available_quantity?: number;
}

interface StatewideMapProps {
  apiBase: string;
  incidents: MapIncident[];
  resources: MapResource[];
  assignments: MapAssignment[];
  loading: boolean;
  error: string;
  onRecordsUpdated: () => void;
}

type RecordKind = "incident" | "resource";
export interface RiskZoneItem {
  id: number;
  name: string;
  hazard_type: string;
  risk_level: number;
  status: "Active" | "Inactive" | "Under Review" | "Deactivated";
  description: string;
  evidence_source: string;
  assessment_notes: string;
  created_at: string;
  verified_at: string;
  updated_at: string;
  geometry: Geometry;
}

type RiskProperties = Record<string, unknown> & {
  id?: number;
  name?: string;
  hazard_type?: string;
  risk_level: number;
  status?: string;
  evidence_source?: string;
  assessment_notes?: string;
  verified_at?: string;
};
type RiskGeoJson = FeatureCollection<Geometry, RiskProperties>;

interface UnmappedRecord {
  kind: RecordKind;
  id: number;
  title: string;
  location: string;
  latitude: number | null;
  longitude: number | null;
}

const TN_BOUNDS = TAMIL_NADU_COORDINATE_BOUNDS;
const MAP_CENTER: LatLngTuple = TAMIL_NADU_MAP_CENTER;
const SEVERITY_COLORS: Record<string, string> = {
  Critical: "#dc2626",
  High: "#ea580c",
  Medium: "#d69e00",
  Low: "#16855b",
};
const RESOURCE_COLORS: Record<string, string> = {
  Available: "#16855b",
  Dispatched: "#2563eb",
  Maintenance: "#64748b",
};
const RISK_COLORS: Record<number, string> = {
  1: "#16a34a",
  2: "#ea580c",
  3: "#dc2626",
};
const RISK_STATUS_COLORS: Record<string, string> = {
  Active: "#dc2626",
  "Under Review": "#ea580c",
  Inactive: "#64748b",
  Deactivated: "#94a3b8",
};
const BLOCKAGE_COLORS: Record<string, string> = {
  Reported: "#ea580c",
  "Under Verification": "#ea580c",
  "Confirmed Blocked": "#dc2626",
  Reopened: "#16a34a",
  Rejected: "#6b7280",
};

function isWithinTamilNaduBounds(
  latitude: number,
  longitude: number,
): boolean {
  return (
    Number.isFinite(latitude) &&
    Number.isFinite(longitude) &&
    latitude >= TN_BOUNDS.latitude[0] &&
    latitude <= TN_BOUNDS.latitude[1] &&
    longitude >= TN_BOUNDS.longitude[0] &&
    longitude <= TN_BOUNDS.longitude[1]
  );
}

function hasCoordinates<
  T extends { latitude: number | null; longitude: number | null },
>(record: T): record is T & { latitude: number; longitude: number } {
  return (
    typeof record.latitude === "number" &&
    typeof record.longitude === "number" &&
    isWithinTamilNaduBounds(record.latitude, record.longitude)
  );
}

function makeIcon(kind: RecordKind, tone: string) {
  return divIcon({
    className: `gis-marker-icon ${kind} ${tone}`,
    html: `<span>${kind === "incident" ? "!" : "+"}</span>`,
    iconSize: [30, 30],
    iconAnchor: [15, 15],
    popupAnchor: [0, -13],
  });
}

function makeBlockageIcon(status: string) {
  const tone = status.toLowerCase().replaceAll(" ", "-");
  return divIcon({
    className: `gis-marker-icon blockage ${tone}`,
    html: "<span>×</span>",
    iconSize: [30, 30],
    iconAnchor: [15, 15],
    popupAnchor: [0, -13],
  });
}

function MapFocus({ position }: { position: LatLngTuple | null }) {
  const map = useMap();
  useEffect(() => {
    if (position) map.flyTo(position, Math.max(map.getZoom(), 11), { duration: 0.6 });
  }, [map, position]);
  return null;
}

function MapCoordinatePicker({
  enabled,
  onChoose,
}: {
  enabled: boolean;
  onChoose: (latitude: number, longitude: number) => void;
}) {
  useMapEvents({
    click(event) {
      if (enabled) onChoose(event.latlng.lat, event.latlng.lng);
    },
  });
  return null;
}

function MapBlockagePicker({
  enabled,
  onChoose,
}: {
  enabled: boolean;
  onChoose: (latitude: number, longitude: number) => void;
}) {
  useMapEvents({
    click(event) {
      if (enabled) onChoose(event.latlng.lat, event.latlng.lng);
    },
  });
  return null;
}

function isGeoJsonPosition(value: unknown): value is number[] {
  if (
    !Array.isArray(value) ||
    value.length < 2 ||
    typeof value[0] !== "number" ||
    typeof value[1] !== "number" ||
    !value.every(
      (coordinate: unknown) =>
        typeof coordinate === "number" && Number.isFinite(coordinate),
    )
  ) {
    return false;
  }
  return isWithinTamilNaduBounds(value[1], value[0]);
}

function isClosedLinearRing(value: unknown): value is number[][] {
  if (
    !Array.isArray(value) ||
    value.length < 4 ||
    !value.every(isGeoJsonPosition)
  ) {
    return false;
  }
  const first = value[0];
  const last = value[value.length - 1];
  return (
    first.length === last.length &&
    first.every((coordinate, index) => coordinate === last[index])
  );
}

function isPolygonCoordinates(value: unknown): boolean {
  return (
    Array.isArray(value) &&
    value.length > 0 &&
    value.every(isClosedLinearRing)
  );
}

function isMultiPolygonCoordinates(value: unknown): boolean {
  return (
    Array.isArray(value) &&
    value.length > 0 &&
    value.every(isPolygonCoordinates)
  );
}

function parseRiskGeoJson(input: string): RiskGeoJson {
  let parsed: unknown;
  try {
    parsed = JSON.parse(input);
  } catch {
    throw new Error("Enter valid GeoJSON before loading risk zones.");
  }
  if (
    typeof parsed !== "object" ||
    parsed === null ||
    !("type" in parsed) ||
    parsed.type !== "FeatureCollection" ||
    !("features" in parsed) ||
    !Array.isArray(parsed.features)
  ) {
    throw new Error("Risk zones must be a GeoJSON FeatureCollection.");
  }
  for (const item of parsed.features) {
    if (
      typeof item !== "object" ||
      item === null ||
      !("type" in item) ||
      item.type !== "Feature" ||
      !("geometry" in item) ||
      typeof item.geometry !== "object" ||
      item.geometry === null ||
      !("type" in item.geometry) ||
      !["Polygon", "MultiPolygon"].includes(String(item.geometry.type)) ||
      !("coordinates" in item.geometry) ||
      (item.geometry.type === "Polygon" &&
        !isPolygonCoordinates(item.geometry.coordinates)) ||
      (item.geometry.type === "MultiPolygon" &&
        !isMultiPolygonCoordinates(item.geometry.coordinates)) ||
      !("properties" in item) ||
      typeof item.properties !== "object" ||
      item.properties === null ||
      !("risk_level" in item.properties) ||
      typeof item.properties.risk_level !== "number" ||
      ![1, 2, 3].includes(item.properties.risk_level)
    ) {
      throw new Error(
        "Each feature must be a valid Polygon or MultiPolygon inside the approximate Tamil Nadu bounds, with numeric risk_level 1, 2, or 3.",
      );
    }
  }
  return parsed as RiskGeoJson;
}


export function StatewideMap({
  apiBase,
  incidents,
  resources,
  assignments,
  loading,
  error,
  onRecordsUpdated,
}: StatewideMapProps) {
  const [basemap, setBasemap] = useState<BasemapId>("road");
  const [showIncidents, setShowIncidents] = useState(true);
  const [showResources, setShowResources] = useState(true);
  const [showRiskZones, setShowRiskZones] = useState(true);
  const [tileError, setTileError] = useState("");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<UnmappedRecord | null>(null);
  const [latitude, setLatitude] = useState("");
  const [longitude, setLongitude] = useState("");
  const [savingCoordinates, setSavingCoordinates] = useState(false);
  const [coordinateMessage, setCoordinateMessage] = useState("");
  const [coordinateMessageType, setCoordinateMessageType] = useState<
    "success" | "error"
  >("success");
  const [riskInput, setRiskInput] = useState("");
  const [riskZones, setRiskZones] = useState<RiskGeoJson | null>(null);
  const [riskLevelFilter, setRiskLevelFilter] = useState<string>("All");
  const [riskStatusFilter, setRiskStatusFilter] = useState<string>("All");
  const [riskError, setRiskError] = useState("");
  const [riskSuccess, setRiskSuccess] = useState("");
  const [riskZoneFormOpen, setRiskZoneFormOpen] = useState(false);
  const [newZoneName, setNewZoneName] = useState("");
  const [newZoneHazard, setNewZoneHazard] = useState("Flood");
  const [newZoneLevel, setNewZoneLevel] = useState<number>(3);
  const [newZoneEvidence, setNewZoneEvidence] = useState("");
  const [newZoneDesc, setNewZoneDesc] = useState("");
  const [riskOperatorToken, setRiskOperatorToken] = useState("");
  const [blockages, setBlockages] = useState<BlockageReport[]>([]);
  const [visibleBlockageIds, setVisibleBlockageIds] = useState<number[] | null>(
    null,
  );
  const [blockageConfig, setBlockageConfig] =
    useState<BlockageConfig | null>(null);
  const [blockageLoading, setBlockageLoading] = useState(true);
  const [blockageError, setBlockageError] = useState("");
  const [showBlockages, setShowBlockages] = useState(true);
  const [blockagePickMode, setBlockagePickMode] = useState(false);
  const [blockagePoint, setBlockagePoint] = useState<[number, number] | null>(
    null,
  );
  const [routeResult, setRouteResult] = useState<BlockageRoute | null>(null);

  const refreshRiskZones = useCallback(async () => {
    try {
      const response = await fetch(`${apiBase}/api/risk-zones/geojson`);
      if (response.ok) {
        const data = (await response.json()) as RiskGeoJson;
        setRiskZones(data);
      }
    } catch {
      // Backend may be offline or starting; fallback gracefully
    }
  }, [apiBase]);

  const refreshBlockages = useCallback(async () => {
    setBlockageLoading(true);
    try {
      const [reportsResponse, configResponse] = await Promise.all([
        fetch(`${apiBase}/api/road-blockages`),
        fetch(`${apiBase}/api/road-blockages/config`),
      ]);
      const [reportsPayload, configPayload] = await Promise.all([
        reportsResponse.json().catch(() => null),
        configResponse.json().catch(() => null),
      ]);
      if (!reportsResponse.ok) {
        throw new Error(
          typeof reportsPayload === "object" &&
            reportsPayload !== null &&
            "detail" in reportsPayload &&
            typeof reportsPayload.detail === "string"
            ? reportsPayload.detail
            : `Loading blockage reports failed (HTTP ${reportsResponse.status}).`,
        );
      }
      if (!configResponse.ok) {
        throw new Error(
          typeof configPayload === "object" &&
            configPayload !== null &&
            "detail" in configPayload &&
            typeof configPayload.detail === "string"
            ? configPayload.detail
            : `Loading blockage configuration failed (HTTP ${configResponse.status}).`,
        );
      }
      setBlockages(reportsPayload as BlockageReport[]);
      setBlockageConfig(configPayload as BlockageConfig);
      setBlockageError("");
    } catch (requestError) {
      setBlockageError(
        requestError instanceof Error
          ? requestError.message
          : "Road blockage service is unavailable.",
      );
    } finally {
      setBlockageLoading(false);
    }
  }, [apiBase]);

  useEffect(() => {
    const initialLoad = window.setTimeout(() => {
      void refreshBlockages();
      void refreshRiskZones();
    }, 0);
    const interval = window.setInterval(() => {
      void refreshBlockages();
      void refreshRiskZones();
    }, 30_000);
    return () => {
      window.clearTimeout(initialLoad);
      window.clearInterval(interval);
    };
  }, [refreshBlockages, refreshRiskZones]);

  const handleBlockagePoint = (lat: number, lon: number) => {
    setBlockagePoint([lat, lon]);
    setBlockagePickMode(false);
    setSelected(null);
  };

  const updateVisibleBlockageIds = useCallback((reports: BlockageReport[]) => {
    setVisibleBlockageIds(reports.map((report) => report.id));
  }, []);

  const unmappedRecords = useMemo<UnmappedRecord[]>(
    () => [
      ...incidents
        .filter((incident) => !hasCoordinates(incident))
        .map((incident) => ({
          kind: "incident" as const,
          id: incident.id,
          title: incident.title,
          location: incident.location,
          latitude: incident.latitude,
          longitude: incident.longitude,
        })),
      ...resources
        .filter((resource) => !hasCoordinates(resource))
        .map((resource) => ({
          kind: "resource" as const,
          id: resource.id,
          title: resource.name,
          location: resource.location,
          latitude: resource.latitude,
          longitude: resource.longitude,
        })),
    ],
    [incidents, resources],
  );
  const allRecords = useMemo<UnmappedRecord[]>(
    () => [
      ...incidents.map((incident) => ({
        kind: "incident" as const,
        id: incident.id,
        title: incident.title,
        location: incident.location,
        latitude: incident.latitude,
        longitude: incident.longitude,
      })),
      ...resources.map((resource) => ({
        kind: "resource" as const,
        id: resource.id,
        title: resource.name,
        location: resource.location,
        latitude: resource.latitude,
        longitude: resource.longitude,
      })),
    ],
    [incidents, resources],
  );
  const visibleRecords = allRecords.filter((record) =>
    `${record.title} ${record.location} ${record.kind}`
      .toLowerCase()
      .includes(search.trim().toLowerCase()),
  );
  const selectedPosition =
    selected &&
    typeof selected.latitude === "number" &&
    typeof selected.longitude === "number" &&
    isWithinTamilNaduBounds(selected.latitude, selected.longitude)
      ? ([selected.latitude, selected.longitude] as LatLngTuple)
      : null;

  const chooseRecord = (record: UnmappedRecord) => {
    setSelected(record);
    setLatitude(
      typeof record.latitude === "number" ? String(record.latitude) : "",
    );
    setLongitude(
      typeof record.longitude === "number" ? String(record.longitude) : "",
    );
    setCoordinateMessage("");
  };

  const handleMapCoordinate = (lat: number, lon: number) => {
    setLatitude(lat.toFixed(6));
    setLongitude(lon.toFixed(6));
    setCoordinateMessage("");
    if (!isWithinTamilNaduBounds(lat, lon)) {
      setCoordinateMessage(
        "Selected point is outside the approximate Tamil Nadu operating bounds.",
      );
      setCoordinateMessageType("error");
    }
  };

  const saveCoordinates = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selected) return;
    const lat = Number(latitude);
    const lon = Number(longitude);
    if (!isWithinTamilNaduBounds(lat, lon)) {
      setCoordinateMessage(
        "Enter coordinates within the approximate Tamil Nadu operating bounds (latitude 8.0–13.6, longitude 76.2–80.4).",
      );
      setCoordinateMessageType("error");
      return;
    }
    setSavingCoordinates(true);
    setCoordinateMessage("");
    try {
      const response = await fetch(
        `${apiBase}/api/${selected.kind === "incident" ? "incidents" : "resources"}/${selected.id}/coordinates`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ latitude: lat, longitude: lon }),
        },
      );
      const payload: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        const detail =
          typeof payload === "object" &&
          payload !== null &&
          "detail" in payload &&
          typeof payload.detail === "string"
            ? payload.detail
            : `The backend rejected the coordinate update (HTTP ${response.status}).`;
        throw new Error(detail);
      }
      setCoordinateMessage(
        `${selected.kind === "incident" ? "Incident" : "Resource"} coordinates saved.`,
      );
      setCoordinateMessageType("success");
      setSelected(null);
      setLatitude("");
      setLongitude("");
      onRecordsUpdated();
    } catch (saveError) {
      setCoordinateMessage(
        saveError instanceof Error
          ? saveError.message
          : "Unable to save these coordinates.",
      );
      setCoordinateMessageType("error");
    } finally {
      setSavingCoordinates(false);
    }
  };

  const handleRiskSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setRiskError("");
    setRiskSuccess("");
    try {
      const parsed = parseRiskGeoJson(riskInput);
      setRiskZones(parsed);
      setShowRiskZones(true);

      // If operator token is provided, persist features to backend
      if (riskOperatorToken.trim()) {
        let savedCount = 0;
        for (const feature of parsed.features) {
          const props = feature.properties || {};
          const body = {
            name: String(props.name || `Imported Zone ${savedCount + 1}`),
            hazard_type: String(props.hazard_type || "Flood"),
            risk_level: Number(props.risk_level || 3),
            description: String(props.description || "Imported GeoJSON zone."),
            evidence_source: String(props.evidence_source || "GeoJSON Import"),
            assessment_notes: String(props.assessment_notes || "Imported via Map workspace."),
            geometry: feature.geometry,
            status: "Active",
            actor: "Dispatcher",
          };
          const res = await fetch(`${apiBase}/api/risk-zones`, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              Authorization: `Bearer ${riskOperatorToken.trim()}`,
            },
            body: JSON.stringify(body),
          });
          if (res.ok) savedCount++;
        }
        if (savedCount > 0) {
          setRiskSuccess(`Persisted ${savedCount} risk zone(s) to backend database.`);
          await refreshRiskZones();
          onRecordsUpdated();
        }
      } else {
        setRiskSuccess("Loaded risk zones into local map view (enter operator token to save to database).");
      }
    } catch (parseError) {
      setRiskError(
        parseError instanceof Error
          ? parseError.message
          : "Unable to parse risk-zone GeoJSON.",
      );
    }
  };

  const handleCreateZone = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setRiskError("");
    setRiskSuccess("");
    if (!riskOperatorToken.trim()) {
      setRiskError("Enter operator token to create a persistent risk zone.");
      return;
    }
    if (!newZoneName.trim() || !newZoneEvidence.trim()) {
      setRiskError("Zone name and evidence/source are required.");
      return;
    }
    try {
      // Validate geometry from riskInput
      let geom: unknown;
      try {
        const parsed = JSON.parse(riskInput);
        geom = parsed.type === "Feature" ? parsed.geometry : parsed;
      } catch {
        throw new Error("Enter valid Polygon or MultiPolygon geometry in the geometry box.");
      }
      const res = await fetch(`${apiBase}/api/risk-zones`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${riskOperatorToken.trim()}`,
        },
        body: JSON.stringify({
          name: newZoneName.trim(),
          hazard_type: newZoneHazard,
          risk_level: newZoneLevel,
          description: newZoneDesc.trim(),
          evidence_source: newZoneEvidence.trim(),
          assessment_notes: "Assessed via Statewide Map workspace.",
          geometry: geom,
          status: "Active",
          actor: "Dispatcher",
        }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(data?.detail || `Failed to create risk zone (HTTP ${res.status}).`);
      }
      setRiskSuccess(`Risk Zone "${newZoneName}" created successfully.`);
      setNewZoneName("");
      setNewZoneDesc("");
      setNewZoneEvidence("");
      setRiskInput("");
      setRiskZoneFormOpen(false);
      await refreshRiskZones();
      onRecordsUpdated();
    } catch (err) {
      setRiskError(err instanceof Error ? err.message : "Failed to create risk zone.");
    }
  };

  const provider = BASEMAPS[basemap];

  return (
    <section className="content-panel statewide-map-panel" id="map">
      <div className="panel-heading">
        <div>
          <h2>Statewide operations map</h2>
          <p>
            Locate verified incident and resource coordinates across Tamil Nadu.
          </p>
        </div>
        <span className="record-count">
          {incidents.filter(hasCoordinates).length} INCIDENTS ·{" "}
          {resources.filter(hasCoordinates).length} RESOURCES MAPPED
        </span>
      </div>

      {(loading || error || tileError) && (
        <div className={`map-notice ${error || tileError ? "error" : ""}`} role={error || tileError ? "alert" : "status"}>
          {loading && !error
            ? "Loading live incident and resource locations…"
            : error
              ? `Map records unavailable: ${error}`
              : tileError}
        </div>
      )}

      <div className="statewide-map-layout">
        <div className="map-stage">
          <div className="map-layer-toolbar" role="group" aria-label="Map imagery">
            {(["road", "satellite"] as const).map((layer) => (
              <button
                key={layer}
                type="button"
                className={basemap === layer ? "active" : ""}
                aria-pressed={basemap === layer}
                onClick={() => {
                  setBasemap(layer);
                  setTileError("");
                }}
              >
                {BASEMAPS[layer].label}
              </button>
            ))}
          </div>
          <MapContainer
            center={MAP_CENTER}
            zoom={7}
            minZoom={5}
            maxZoom={19}
            scrollWheelZoom
            className="statewide-leaflet-map"
          >
            <TileLayer
              key={basemap}
              url={provider.url}
              attribution={provider.attribution}
              maxZoom={provider.maxZoom}
              eventHandlers={{
                load: () => setTileError(""),
                tileerror: () =>
                  setTileError(
                    `${provider.label} imagery could not be loaded. Check your internet connection or switch map layers.`,
                  ),
              }}
            />
            <MapFocus position={selectedPosition} />
            <MapCoordinatePicker
              enabled={selected?.kind !== undefined && !blockagePickMode}
              onChoose={handleMapCoordinate}
            />
            <MapBlockagePicker
              enabled={blockagePickMode}
              onChoose={handleBlockagePoint}
            />

            {showIncidents &&
              incidents
                .filter(hasCoordinates)
                .map((incident) => {
                  return (
                    <Marker
                      key={`incident-${incident.id}`}
                      position={[incident.latitude, incident.longitude]}
                      icon={makeIcon(
                        "incident",
                        incident.severity.toLowerCase(),
                      )}
                      eventHandlers={{
                        click: () =>
                          setSelected({
                            kind: "incident",
                            id: incident.id,
                            title: incident.title,
                            location: incident.location,
                            latitude: incident.latitude,
                            longitude: incident.longitude,
                          }),
                      }}
                    >
                      <Popup>
                        <div className="map-popup">
                          <span className="map-popup-type">INCIDENT</span>
                          <strong>{incident.title}</strong>
                          <span>
                            {incident.disaster_type} · {incident.severity}
                          </span>
                          <span>{incident.location}</span>
                          <span>Status: {incident.status}</span>
                          <span>{incident.description || "No description provided."}</span>
                          <span>Reported: {incident.created_at}</span>
                        </div>
                      </Popup>
                    </Marker>
                  );
                })}

            {showResources &&
              resources
                .filter(hasCoordinates)
                .map((resource) => (
                  <Marker
                    key={`resource-${resource.id}`}
                    position={[resource.latitude, resource.longitude]}
                    icon={makeIcon(
                      "resource",
                      resource.status.toLowerCase().replaceAll(" ", "-"),
                    )}
                    eventHandlers={{
                      click: () =>
                        setSelected({
                          kind: "resource",
                          id: resource.id,
                          title: resource.name,
                          location: resource.location,
                          latitude: resource.latitude,
                          longitude: resource.longitude,
                        }),
                    }}
                  >
                    <Popup>
                      <div className="map-popup">
                        <span className="map-popup-type">EMERGENCY RESOURCE</span>
                        <strong>{resource.name}</strong>
                        <span>{resource.resource_type}</span>
                        <span>{resource.location}</span>
                        <span>Quantity: {resource.quantity}</span>
                        <span>Status: {resource.status}</span>
                        {resource.allocated_quantity !== undefined && (
                          <span>
                            Allocated: {resource.allocated_quantity} · Available:{" "}
                            {resource.available_quantity ?? "—"}
                          </span>
                        )}
                      </div>
                    </Popup>
                  </Marker>
                ))}

            {showRiskZones && riskZones && (
              <GeoJSON
                key={`${JSON.stringify(riskZones)}-${riskLevelFilter}-${riskStatusFilter}`}
                data={
                  {
                    type: "FeatureCollection",
                    features: riskZones.features.filter((f) => {
                      const lvlMatch =
                        riskLevelFilter === "All" ||
                        String(f.properties?.risk_level) === riskLevelFilter;
                      const stMatch =
                        riskStatusFilter === "All" ||
                        String(f.properties?.status || "Active") === riskStatusFilter;
                      return lvlMatch && stMatch;
                    }),
                  } as FeatureCollection<Geometry, RiskProperties>
                }
                style={(feature) => {
                  const props = feature?.properties;
                  const level = props?.risk_level ?? 1;
                  const status = props?.status ?? "Active";
                  const color =
                    status === "Deactivated" || status === "Inactive"
                      ? RISK_STATUS_COLORS[status] || "#64748b"
                      : RISK_COLORS[level] ?? RISK_COLORS[1];
                  return {
                    color,
                    fillColor: color,
                    fillOpacity: status === "Active" ? 0.28 : 0.12,
                    weight: status === "Active" ? 2.5 : 1.5,
                    dashArray: status === "Under Review" ? "5, 5" : undefined,
                  };
                }}
                onEachFeature={(feature, layer) => {
                  const props = feature.properties || {};
                  const level = Number(props.risk_level);
                  const name = props.name || "Assessed Risk Zone";
                  const hazard = props.hazard_type || "Hazard Zone";
                  const status = props.status || "Active";
                  const evidence = props.evidence_source || "Manual assessment";
                  const verified = props.verified_at || "Recent";
                  layer.bindPopup(`
                    <div class="map-popup">
                      <span class="map-popup-type" style="color: ${RISK_COLORS[level] || "#dc2626"}">
                        LEVEL ${level} — ${level === 3 ? "HIGH RISK" : level === 2 ? "MODERATE RISK" : "LOW RISK"}
                      </span>
                      <strong>${name}</strong>
                      <span><strong>Hazard:</strong> ${hazard}</span>
                      <span><strong>Status:</strong> ${status}</span>
                      <span><strong>Evidence:</strong> ${evidence}</span>
                      <span><strong>Verified:</strong> ${verified}</span>
                      <small style="color: #64748b; font-size: 8px;">
                        Assessed zone. Unmapped or unknown regions remain uncertain.
                      </small>
                    </div>
                  `);
                }}
              />
            )}
            {showBlockages &&
              blockages
                .filter(
                  (report) =>
                    visibleBlockageIds === null ||
                    visibleBlockageIds.includes(report.id),
                )
                .map((report) => (
                  <Marker
                    key={`blockage-${report.id}`}
                    position={[report.latitude, report.longitude]}
                    icon={makeBlockageIcon(report.status)}
                  >
                    <Popup>
                      <div className="map-popup">
                        <span className="map-popup-type">ROAD CONDITION REPORT</span>
                        <strong>{report.road_segment}</strong>
                        <span>{report.location} · {report.cause}</span>
                        <span>Severity: {report.severity}</span>
                        <span>Status: {report.status}</span>
                        <span>Source: {report.source}</span>
                        <span>Reported: {report.reported_at}</span>
                        {report.verified_at && (
                          <span>Verified: {report.verified_at}</span>
                        )}
                        {report.confidence !== null && (
                          <span>Source confidence: {(report.confidence * 100).toFixed(0)}%</span>
                        )}
                        <span>
                          Unknown or unverified roads remain uncertain.
                        </span>
                      </div>
                    </Popup>
                  </Marker>
                ))}
            {routeResult && (
              <Polyline
                positions={routeResult.geometry.coordinates.map(
                  ([longitude, latitude]) =>
                    [latitude, longitude] as LatLngTuple,
                )}
                pathOptions={{ color: "#0f766e", weight: 6, opacity: 0.85 }}
              />
            )}
          </MapContainer>
          <p className="map-click-help">
            Select an unmapped record, then click its verified location on the
            map to fill its coordinates.
          </p>
        </div>

        <aside className="map-side-panel" aria-label="Map controls and records">
          <section className="map-control-group">
            <h3>Visible layers</h3>
            <label>
              <input
                type="checkbox"
                checked={showIncidents}
                onChange={(event) => setShowIncidents(event.target.checked)}
              />
              <span className="map-legend-marker incident-legend">!</span>
              Incidents ({incidents.filter(hasCoordinates).length})
            </label>
            <label>
              <input
                type="checkbox"
                checked={showResources}
                onChange={(event) => setShowResources(event.target.checked)}
              />
              <span className="map-legend-marker resource-legend">+</span>
              Resources ({resources.filter(hasCoordinates).length})
            </label>
            <label>
              <input
                type="checkbox"
                checked={showBlockages}
                onChange={(event) => setShowBlockages(event.target.checked)}
              />
              <span className="map-legend-marker blockage-legend">×</span>
              Road reports ({blockages.length})
            </label>
            <label>
              <input
                type="checkbox"
                checked={showRiskZones}
                disabled={!riskZones}
                onChange={(event) => setShowRiskZones(event.target.checked)}
              />
              <span className="map-risk-swatches">
                <i className="risk-level-1" />
                <i className="risk-level-2" />
                <i className="risk-level-3" />
              </span>
              Risk zones ({riskZones?.features.length ?? 0})
            </label>
            <div className="map-legend-key">
              {Object.entries(SEVERITY_COLORS).map(([severity, color]) => (
                <span key={severity}>
                  <i style={{ backgroundColor: color }} />
                  {severity}
                </span>
              ))}
              {Object.entries(RESOURCE_COLORS).map(([status, color]) => (
                <span key={status}>
                  <i className="square" style={{ backgroundColor: color }} />
                  {status}
                </span>
              ))}
            </div>
            <div className="blockage-map-legend">
              {Object.entries(BLOCKAGE_COLORS).map(([status, color]) => (
                <span key={status}>
                  <i style={{ backgroundColor: color }} />
                  {status}
                </span>
              ))}
              <small>No report means unknown road conditions.</small>
            </div>
            <div className="risk-legend-key">
              <strong>Risk-zone legend · three-level classification</strong>
              <span><i className="risk-level-1" /> Level 1 — Low Risk (Green)</span>
              <span><i className="risk-level-2" /> Level 2 — Moderate Risk (Orange)</span>
              <span><i className="risk-level-3" /> Level 3 — High Risk (Red)</span>
              <span><i style={{ backgroundColor: "#94a3b8" }} /> Deactivated / Inactive (Grey)</span>
              <small>Demo / operator assessed zones. Not official government hazard classifications.</small>
            </div>
            <div className="risk-filter-row" style={{ display: "flex", gap: "8px", marginTop: "8px" }}>
              <select
                aria-label="Filter risk level"
                value={riskLevelFilter}
                onChange={(e) => setRiskLevelFilter(e.target.value)}
                style={{ flex: 1, padding: "5px", fontSize: "10px", borderRadius: "6px", border: "1px solid #dfe5ee" }}
              >
                <option value="All">All Risk Levels</option>
                <option value="3">Level 3 (High)</option>
                <option value="2">Level 2 (Moderate)</option>
                <option value="1">Level 1 (Low)</option>
              </select>
              <select
                aria-label="Filter risk status"
                value={riskStatusFilter}
                onChange={(e) => setRiskStatusFilter(e.target.value)}
                style={{ flex: 1, padding: "5px", fontSize: "10px", borderRadius: "6px", border: "1px solid #dfe5ee" }}
              >
                <option value="All">All Statuses</option>
                <option value="Active">Active</option>
                <option value="Under Review">Under Review</option>
                <option value="Deactivated">Deactivated</option>
              </select>
            </div>
          </section>

          <section className="map-control-group">
            <div className="map-section-heading">
              <h3>Find a record</h3>
              <span>{allRecords.length}</span>
            </div>
            <input
              className="map-search"
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search title or location"
              aria-label="Search incident and resource locations"
            />
            {loading ? (
              <p className="map-empty">Loading records…</p>
            ) : visibleRecords.length === 0 ? (
              <p className="map-empty">
                {allRecords.length
                  ? "No records match this search."
                  : "No incidents or resources are registered."}
              </p>
            ) : (
              <ul className="map-record-list">
                {visibleRecords.map((record) => {
                  const mapped = hasCoordinates(record);
                  return (
                    <li key={`${record.kind}-${record.id}`}>
                      <button
                        type="button"
                        className={`map-record-button ${selected?.kind === record.kind && selected.id === record.id ? "selected" : ""}`}
                        onClick={() => chooseRecord(record)}
                      >
                        <span className={`record-kind-dot ${record.kind}`} />
                        <span>
                          <strong>{record.title}</strong>
                          <small>{record.location}</small>
                        </span>
                        <em>{mapped ? "Mapped" : "Unmapped"}</em>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          <section className="map-control-group">
            <div className="map-section-heading">
              <h3>Unmapped records</h3>
              <span>{unmappedRecords.length}</span>
            </div>
            {unmappedRecords.length === 0 ? (
              <p className="map-empty">
                {loading
                  ? "Checking coordinate coverage…"
                  : "All records have valid map coordinates."}
              </p>
            ) : (
              <ul className="map-unmapped-list">
                {unmappedRecords.map((record) => (
                  <li key={`${record.kind}-${record.id}`}>
                    <button
                      type="button"
                      className="map-unmapped-button"
                      onClick={() => chooseRecord(record)}
                    >
                      <span>
                        <strong>{record.title}</strong>
                        <small>
                          {record.kind} · {record.location}
                        </small>
                      </span>
                      <span>
                        {selected?.kind === record.kind &&
                        selected.id === record.id
                          ? "Selected"
                          : "Locate"}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {selected && (
              <form className="coordinate-editor" onSubmit={saveCoordinates}>
                <strong>
                  Add coordinates: {selected.title}
                </strong>
                <div>
                  <label>
                    Latitude
                    <input
                      required
                      type="number"
                      min="8"
                      max="13.6"
                      step="any"
                      value={latitude}
                      onChange={(event) => setLatitude(event.target.value)}
                    />
                  </label>
                  <label>
                    Longitude
                    <input
                      required
                      type="number"
                      min="76.2"
                      max="80.4"
                      step="any"
                      value={longitude}
                      onChange={(event) => setLongitude(event.target.value)}
                    />
                  </label>
                </div>
                <button type="submit" disabled={savingCoordinates}>
                  {savingCoordinates ? "Saving…" : "Save coordinates"}
                </button>
              </form>
            )}
            {coordinateMessage && (
              <p
                className={`map-feedback ${coordinateMessageType}`}
                role={coordinateMessageType === "error" ? "alert" : "status"}
              >
                {coordinateMessage}
              </p>
            )}
          </section>

          <section className="map-control-group">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3>Risk zones & classification</h3>
              <button
                type="button"
                onClick={() => setRiskZoneFormOpen(!riskZoneFormOpen)}
                style={{ fontSize: "10px", padding: "3px 7px", borderRadius: "5px", border: "1px solid #dce3ed", background: "#f8fafc", cursor: "pointer" }}
              >
                {riskZoneFormOpen ? "Close form" : "+ New zone"}
              </button>
            </div>
            <p className="map-help">
              Three-level risk zones (Level 1 Low, Level 2 Moderate, Level 3 High).
              Zones are stored in SQLite and enrich matching incidents across Tamil Nadu.
            </p>

            <label className="blockage-field" style={{ display: "flex", flexDirection: "column", gap: "4px", fontSize: "10px", color: "#526077" }}>
              Operator bearer token
              <input
                type="password"
                placeholder="BLOCKAGE_OPERATOR_TOKEN"
                value={riskOperatorToken}
                onChange={(e) => setRiskOperatorToken(e.target.value)}
                style={{ padding: "6px 8px", border: "1px solid #dfe5ee", borderRadius: "6px", fontSize: "10px" }}
              />
            </label>

            {riskZoneFormOpen ? (
              <form className="risk-create-form" onSubmit={handleCreateZone} style={{ display: "grid", gap: "8px", marginTop: "6px" }}>
                <input
                  required
                  placeholder="Zone name (e.g. Adyar Flood Plain)"
                  value={newZoneName}
                  onChange={(e) => setNewZoneName(e.target.value)}
                  style={{ padding: "6px 8px", border: "1px solid #dfe5ee", borderRadius: "6px", fontSize: "10px" }}
                />
                <div style={{ display: "flex", gap: "8px" }}>
                  <select
                    value={newZoneHazard}
                    onChange={(e) => setNewZoneHazard(e.target.value)}
                    style={{ flex: 1, padding: "5px", border: "1px solid #dfe5ee", borderRadius: "6px", fontSize: "10px" }}
                  >
                    <option value="Flood">Flood</option>
                    <option value="Landslide">Landslide</option>
                    <option value="Fire">Fire</option>
                    <option value="Cyclone">Cyclone</option>
                    <option value="Other">Other</option>
                  </select>
                  <select
                    value={newZoneLevel}
                    onChange={(e) => setNewZoneLevel(Number(e.target.value))}
                    style={{ flex: 1, padding: "5px", border: "1px solid #dfe5ee", borderRadius: "6px", fontSize: "10px" }}
                  >
                    <option value={3}>Level 3 — High (Red)</option>
                    <option value={2}>Level 2 — Moderate (Orange)</option>
                    <option value={1}>Level 1 — Low (Green)</option>
                  </select>
                </div>
                <input
                  required
                  placeholder="Evidence / Data Source (e.g. CWC Gauge / Field Report)"
                  value={newZoneEvidence}
                  onChange={(e) => setNewZoneEvidence(e.target.value)}
                  style={{ padding: "6px 8px", border: "1px solid #dfe5ee", borderRadius: "6px", fontSize: "10px" }}
                />
                <input
                  placeholder="Description (optional)"
                  value={newZoneDesc}
                  onChange={(e) => setNewZoneDesc(e.target.value)}
                  style={{ padding: "6px 8px", border: "1px solid #dfe5ee", borderRadius: "6px", fontSize: "10px" }}
                />
                <textarea
                  required
                  value={riskInput}
                  onChange={(event) => setRiskInput(event.target.value)}
                  placeholder='Polygon GeoJSON: {"type":"Polygon","coordinates":[[[80.1,13.0],[80.3,13.0],[80.3,13.2],[80.1,13.2],[80.1,13.0]]]}'
                  aria-label="Paste Polygon coordinates"
                  rows={3}
                  style={{ padding: "6px 8px", border: "1px solid #dfe5ee", borderRadius: "6px", fontSize: "10px", fontFamily: "monospace" }}
                />
                <button
                  type="submit"
                  style={{ padding: "7px 10px", borderRadius: "6px", background: "#2563eb", color: "#fff", border: "none", fontWeight: 700, fontSize: "10px", cursor: "pointer" }}
                >
                  Save risk zone
                </button>
              </form>
            ) : (
              <form className="risk-geojson-form" onSubmit={handleRiskSubmit}>
                <textarea
                  value={riskInput}
                  onChange={(event) => setRiskInput(event.target.value)}
                  placeholder='{"type":"FeatureCollection","features":[...]}'
                  aria-label="Paste GeoJSON risk zones"
                  rows={3}
                />
                <div style={{ display: "flex", gap: "8px", marginTop: "4px" }}>
                  <button type="submit" style={{ flex: 1 }}>Import GeoJSON</button>
                  <button
                    type="button"
                    onClick={() => void refreshRiskZones()}
                    style={{ padding: "6px 10px", fontSize: "10px", borderRadius: "6px", border: "1px solid #dfe5ee", background: "#fff", cursor: "pointer" }}
                  >
                    Refresh
                  </button>
                </div>
              </form>
            )}

            {riskSuccess && (
              <p className="map-feedback success" role="status">
                {riskSuccess}
              </p>
            )}
            {riskError && (
              <p className="map-feedback error" role="alert">
                {riskError}
              </p>
            )}
          </section>
          <RoadBlockagePanel
            apiBase={apiBase}
            reports={blockages}
            config={blockageConfig}
            loading={blockageLoading}
            error={blockageError}
            incidents={incidents}
            resources={resources}
            assignments={assignments}
            pickedPoint={blockagePoint}
            pickingLocation={blockagePickMode}
            routeResult={routeResult}
            onClearPickedPoint={() => setBlockagePoint(null)}
            onStartPicking={() => {
              setSelected(null);
              setBlockagePickMode(true);
            }}
            onCancelPicking={() => setBlockagePickMode(false)}
            onRefresh={refreshBlockages}
            onRouteChanged={setRouteResult}
            onVisibleReportsChange={updateVisibleBlockageIds}
          />
        </aside>
      </div>
    </section>
  );
}
