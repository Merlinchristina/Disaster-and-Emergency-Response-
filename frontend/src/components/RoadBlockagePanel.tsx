import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import type { MapIncident, MapResource } from "./StatewideMap";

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

export interface BlockageConfig {
  manual_reporting_enabled: boolean;
  automatic_feed_enabled: boolean;
  routing_enabled: boolean;
  routing_supports_segment_avoidance: boolean;
}

export interface BlockageRoute {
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

export interface MapAssignment {
  id: number;
  incident_id: number;
  resource_id: number;
  status: "Confirmed" | "In Transit" | "Completed" | "Cancelled";
}

interface RoadBlockagePanelProps {
  apiBase: string;
  reports: BlockageReport[];
  config: BlockageConfig | null;
  loading: boolean;
  error: string;
  incidents: MapIncident[];
  resources: MapResource[];
  assignments: MapAssignment[];
  pickedPoint: [number, number] | null;
  onClearPickedPoint: () => void;
  pickingLocation: boolean;
  routeResult: BlockageRoute | null;
  onStartPicking: () => void;
  onCancelPicking: () => void;
  onRefresh: () => Promise<void>;
  onRouteChanged: (route: BlockageRoute | null) => void;
  onVisibleReportsChange: (reports: BlockageReport[]) => void;
}

interface CoordinatePair {
  latitude: string;
  longitude: string;
}

const EMPTY_COORDINATES: CoordinatePair = { latitude: "", longitude: "" };
const STATUS_OPTIONS: BlockageStatus[] = [
  "Reported",
  "Under Verification",
  "Confirmed Blocked",
  "Reopened",
  "Rejected",
];
const VEHICLES = ["standard", "ambulance", "fire_truck", "large_rescue_vehicle"];

async function readApiResponse<T>(
  response: Response,
  action: string,
): Promise<T> {
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail =
      typeof payload === "object" &&
      payload !== null &&
      "detail" in payload &&
      typeof payload.detail === "string"
        ? payload.detail
        : `${action} failed (HTTP ${response.status}).`;
    throw new Error(detail);
  }
  return payload as T;
}

function formatDistance(meters: number): string {
  return meters >= 1000
    ? `${(meters / 1000).toFixed(1)} km`
    : `${Math.round(meters)} m`;
}

function formatDuration(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return "Not supplied";
  const minutes = Math.round(seconds / 60);
  return minutes >= 60
    ? `${Math.floor(minutes / 60)} hr ${minutes % 60} min`
    : `${minutes} min`;
}

function recordCoordinateOptions(
  incidents: MapIncident[],
  resources: MapResource[],
  assignments: MapAssignment[],
) {
  const incidentById = new Map(incidents.map((item) => [item.id, item]));
  return [
    ...incidents
      .filter(
        (item) =>
          typeof item.latitude === "number" &&
          typeof item.longitude === "number",
      )
      .map((item) => ({
        id: `incident:${item.id}`,
        label: `Incident · ${item.title}`,
        latitude: item.latitude as number,
        longitude: item.longitude as number,
      })),
    ...assignments
      .filter(
        (assignment) =>
          assignment.status === "Confirmed" || assignment.status === "In Transit",
      )
      .flatMap((assignment) => {
        const resource = resources.find(
          (item) => item.id === assignment.resource_id,
        );
        const incident = incidentById.get(assignment.incident_id);
        if (
          !resource ||
          !incident ||
          typeof resource.latitude !== "number" ||
          typeof resource.longitude !== "number"
        ) {
          return [];
        }
        return [{
          id: `resource:${resource.id}:incident:${incident.id}`,
          label: `Assigned resource · ${resource.name} → ${incident.title}`,
          latitude: resource.latitude,
          longitude: resource.longitude,
        }];
      }),
  ];
}

export function RoadBlockagePanel({
  apiBase,
  reports,
  config,
  loading,
  error,
  incidents,
  resources,
  assignments,
  pickedPoint,
  onClearPickedPoint,
  pickingLocation,
  routeResult,
  onStartPicking,
  onCancelPicking,
  onRefresh,
  onRouteChanged,
  onVisibleReportsChange,
}: RoadBlockagePanelProps) {
  const [operatorToken, setOperatorToken] = useState("");
  const [roadSegment, setRoadSegment] = useState("");
  const [location, setLocation] = useState("");
  const [latitude, setLatitude] = useState("");
  const [longitude, setLongitude] = useState("");
  const [cause, setCause] = useState("");
  const [description, setDescription] = useState("");
  const [severity, setSeverity] = useState("High");
  const [evidenceReference, setEvidenceReference] = useState("");
  const [reporter, setReporter] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [reportMessage, setReportMessage] = useState("");
  const [reportError, setReportError] = useState("");
  const [filterStatus, setFilterStatus] = useState("All");
  const [filterCause, setFilterCause] = useState("All");
  const [filterSeverity, setFilterSeverity] = useState("All");
  const [filterSource, setFilterSource] = useState("All");
  const [origin, setOrigin] = useState<CoordinatePair>(EMPTY_COORDINATES);
  const [destination, setDestination] =
    useState<CoordinatePair>(EMPTY_COORDINATES);
  const [originRecord, setOriginRecord] = useState("");
  const [destinationRecord, setDestinationRecord] = useState("");
  const [vehicleType, setVehicleType] = useState("ambulance");
  const [routeLoading, setRouteLoading] = useState(false);
  const [routeMessage, setRouteMessage] = useState("");
  const [routeError, setRouteError] = useState("");
  const [routeRequest, setRouteRequest] = useState<{
    origin: { latitude: number; longitude: number };
    destination: { latitude: number; longitude: number };
    vehicle_type: string;
  } | null>(null);
  const [workingReportId, setWorkingReportId] = useState<number | null>(null);
  const lastConfirmedSignature = useRef("");

  const recordOptions = useMemo(
    () => recordCoordinateOptions(incidents, resources, assignments),
    [assignments, incidents, resources],
  );
  const causes = useMemo(
    () => [...new Set(reports.map((report) => report.cause))].sort(),
    [reports],
  );
  const sources = useMemo(
    () => [...new Set(reports.map((report) => report.source))].sort(),
    [reports],
  );
  const visibleReports = useMemo(
    () =>
      reports.filter(
        (report) =>
          (filterStatus === "All" || report.status === filterStatus) &&
          (filterCause === "All" || report.cause === filterCause) &&
          (filterSeverity === "All" || report.severity === filterSeverity) &&
          (filterSource === "All" || report.source === filterSource),
      ),
    [filterCause, filterSeverity, filterSource, filterStatus, reports],
  );

  useEffect(() => {
    onVisibleReportsChange(visibleReports);
  }, [onVisibleReportsChange, visibleReports]);

  const handleCreateReport = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSubmitting(true);
    setReportError("");
    setReportMessage("");
    try {
      const response = await fetch(`${apiBase}/api/road-blockages`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${operatorToken}`,
        },
        body: JSON.stringify({
          road_segment: roadSegment,
          location,
          latitude: Number(latitude || pickedPoint?.[0]),
          longitude: Number(longitude || pickedPoint?.[1]),
          cause,
          description,
          severity,
          evidence_reference: evidenceReference,
          reporter,
        }),
      });
      await readApiResponse<BlockageReport>(response, "Creating blockage report");
      setReportMessage("Blockage report saved as unverified.");
      setRoadSegment("");
      setLocation("");
      setLatitude("");
      setLongitude("");
      onClearPickedPoint();
      setCause("");
      setDescription("");
      setEvidenceReference("");
      await onRefresh();
    } catch (requestError) {
      setReportError(
        requestError instanceof Error
          ? requestError.message
          : "Unable to save the blockage report.",
      );
    } finally {
      setSubmitting(false);
    }
  };

  const updateStatus = async (
    report: BlockageReport,
    action: "verify" | "reopen" | "under-verification" | "reject",
  ) => {
    setWorkingReportId(report.id);
    setReportError("");
    setReportMessage("");
    const changedBy = reporter.trim();
    if (!changedBy) {
      setReportError("Enter your operator name before changing report status.");
      setWorkingReportId(null);
      return;
    }
    try {
      const change = JSON.stringify({
        changed_by: changedBy,
        note:
          action === "verify"
            ? "Dispatcher verified this road blockage."
            : action === "reopen"
              ? "Dispatcher reopened the road-condition report."
              : "",
      });
      const endpoint =
        action === "verify"
          ? `${apiBase}/api/road-blockages/${report.id}/verify`
          : action === "reopen"
            ? `${apiBase}/api/road-blockages/${report.id}/reopen`
            : `${apiBase}/api/road-blockages/${report.id}/status?status=${encodeURIComponent(action === "reject" ? "Rejected" : "Under Verification")}`;
      const response = await fetch(endpoint, {
        method: action === "under-verification" || action === "reject" ? "PATCH" : "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${operatorToken}`,
        },
        body: change,
      });
      await readApiResponse<BlockageReport>(response, "Updating blockage report");
      setReportMessage(`Report #${report.id} updated.`);
      await onRefresh();
    } catch (requestError) {
      setReportError(
        requestError instanceof Error
          ? requestError.message
          : "Unable to update the blockage report.",
      );
    } finally {
      setWorkingReportId(null);
    }
  };

  const calculateRoute = useCallback(async (
    input: NonNullable<typeof routeRequest>,
    automatic = false,
  ) => {
    setRouteLoading(true);
    setRouteError("");
    setRouteMessage(
      automatic ? "A blockage changed; recalculating the route…" : "",
    );
    try {
      const response = await fetch(`${apiBase}/api/road-blockages/route`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${operatorToken}`,
        },
        body: JSON.stringify(input),
      });
      const result = await readApiResponse<BlockageRoute>(
        response,
        "Calculating alternative route",
      );
      onRouteChanged(result);
      setRouteRequest(input);
      setRouteMessage("Route returned by the configured blockage-aware provider.");
    } catch (requestError) {
      onRouteChanged(null);
      setRouteError(
        requestError instanceof Error
          ? requestError.message
          : "No verified route is available; dispatcher review is required.",
      );
      setRouteMessage("");
    } finally {
      setRouteLoading(false);
    }
  }, [apiBase, onRouteChanged, operatorToken]);

  useEffect(() => {
    const signature = reports
      .filter(
        (report) =>
          report.status === "Confirmed Blocked" ||
          report.status === "Reopened",
      )
      .map((report) => `${report.id}:${report.status}`)
      .sort()
      .join("|");
    if (lastConfirmedSignature.current === "") {
      lastConfirmedSignature.current = signature;
      return;
    }
    if (signature === lastConfirmedSignature.current) return;
    lastConfirmedSignature.current = signature;
    if (routeRequest && operatorToken && config?.routing_enabled) {
      const recalculate = window.setTimeout(() => {
        void calculateRoute(routeRequest, true);
      }, 0);
      return () => window.clearTimeout(recalculate);
    }
    return undefined;
  }, [
    calculateRoute,
    config?.routing_enabled,
    operatorToken,
    reports,
    routeRequest,
  ]);

  const handleRouteSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const originLatitude = Number(origin.latitude);
    const originLongitude = Number(origin.longitude);
    const destinationLatitude = Number(destination.latitude);
    const destinationLongitude = Number(destination.longitude);
    if (
      !origin.latitude ||
      !origin.longitude ||
      !destination.latitude ||
      !destination.longitude
    ) {
      setRouteError("Choose mapped records or enter origin and destination coordinates.");
      onRouteChanged(null);
      return;
    }
    const input = {
      origin: { latitude: originLatitude, longitude: originLongitude },
      destination: {
        latitude: destinationLatitude,
        longitude: destinationLongitude,
      },
      vehicle_type: vehicleType,
    };
    await calculateRoute(input);
  };

  const selectRecord = (
    value: string,
    target: "origin" | "destination",
  ) => {
    const setter = target === "origin" ? setOrigin : setDestination;
    const setRecord =
      target === "origin" ? setOriginRecord : setDestinationRecord;
    setRecord(value);
    if (!value) {
      setter(EMPTY_COORDINATES);
      return;
    }
    const selectedRecord = recordOptions.find((item) => item.id === value);
    if (selectedRecord) {
      setter({
        latitude: String(selectedRecord.latitude),
        longitude: String(selectedRecord.longitude),
      });
    }
  };

  const syncFeed = async () => {
    setSubmitting(true);
    setReportError("");
    setReportMessage("");
    try {
      const response = await fetch(`${apiBase}/api/road-blockages/ingest`, {
        method: "POST",
        headers: { Authorization: `Bearer ${operatorToken}` },
      });
      const result = await readApiResponse<{
        created_candidates: number;
        duplicates_skipped: number;
      }>(response, "Syncing configured blockage feed");
      setReportMessage(
        `Feed sync complete: ${result.created_candidates} candidate(s) added; ${result.duplicates_skipped} duplicate(s) skipped.`,
      );
      await onRefresh();
    } catch (requestError) {
      setReportError(
        requestError instanceof Error
          ? requestError.message
          : "Unable to synchronize the configured feed.",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="map-control-group blockage-controls" aria-labelledby="blockage-title">
      <div className="blockage-panel-heading">
        <div>
          <h3 id="blockage-title">Road blockages & routing</h3>
          <p>
            Confirmed closures are distinct from reports awaiting verification;
            unreported roads have unknown conditions.
          </p>
        </div>
        <button
          type="button"
          className="blockage-small-button"
          onClick={() => void onRefresh()}
          disabled={loading}
        >
          {loading ? "Loading…" : "Refresh"}
        </button>
      </div>

      <div className="blockage-status-summary" aria-label="Road condition legend">
        <span className="status-reported">Reported · unverified</span>
        <span className="status-confirmed">Confirmed blocked</span>
        <span className="status-reopened">Reopened · uncertain</span>
        <span className="status-unknown">No report · unknown</span>
      </div>
      {(error || loading) && (
        <p className={`map-feedback ${error ? "error" : ""}`} role={error ? "alert" : "status"}>
          {error || "Loading blockage reports…"}
        </p>
      )}
      {!config?.manual_reporting_enabled && (
        <p className="blockage-provider-notice">
          Manual reports are disabled. Set <code>BLOCKAGE_OPERATOR_TOKEN</code>{" "}
          on the backend to enable authenticated reporting.
        </p>
      )}

      <label className="blockage-field">
        Dispatcher/rescue-team bearer token
        <input
          type="password"
          autoComplete="off"
          value={operatorToken}
          onChange={(event) => setOperatorToken(event.target.value)}
          placeholder="Enter backend-configured token"
        />
      </label>
      <label className="blockage-field">
        Operator name (reporter / status updates)
        <input
          required
          minLength={2}
          value={reporter}
          onChange={(event) => setReporter(event.target.value)}
          maxLength={100}
          placeholder="Your name or call sign"
        />
      </label>

      <form className="blockage-form" onSubmit={handleCreateReport}>
        <h4>Report a road blockage</h4>
        <label className="blockage-field">
          Road / segment
          <input required minLength={2} maxLength={200} value={roadSegment} onChange={(event) => setRoadSegment(event.target.value)} placeholder="Road name, route number, or segment" />
        </label>
        <label className="blockage-field">
          Nearby location
          <input required minLength={2} maxLength={200} value={location} onChange={(event) => setLocation(event.target.value)} placeholder="Town, landmark, or junction" />
        </label>
        <div className="blockage-coordinate-row">
          <label className="blockage-field">
            Latitude
            <input required type="number" min="8" max="13.6" step="any"             value={latitude || pickedPoint?.[0].toFixed(6) || ""} onChange={(event) => setLatitude(event.target.value)} placeholder="Pick on map" />
          </label>
          <label className="blockage-field">
            Longitude
            <input required type="number" min="76.2" max="80.4" step="any"             value={longitude || pickedPoint?.[1].toFixed(6) || ""} onChange={(event) => setLongitude(event.target.value)} placeholder="Pick on map" />
          </label>
        </div>
        <button
          type="button"
          className={`blockage-small-button ${pickingLocation ? "selected" : ""}`}
          onClick={pickingLocation ? onCancelPicking : onStartPicking}
        >
          {pickingLocation ? "Cancel map selection" : "Pick location on map"}
        </button>
        {reportMessage && <p className="map-feedback" role="status">{reportMessage}</p>}
        {reportError && <p className="map-feedback error" role="alert">{reportError}</p>}
        {pickingLocation && (
          <p className="blockage-provider-notice">Click the blockage location on the map.</p>
        )}
        <label className="blockage-field">
          Cause
          <input required minLength={2} maxLength={100} value={cause} onChange={(event) => setCause(event.target.value)} placeholder="Flooding, debris, collapse…" />
        </label>
        <div className="blockage-coordinate-row">
          <label className="blockage-field">
            Severity
            <select value={severity} onChange={(event) => setSeverity(event.target.value)}>
              {["Low", "Medium", "High", "Critical"].map((value) => <option key={value}>{value}</option>)}
            </select>
          </label>
          <label className="blockage-field">
            Evidence/reference
            <input maxLength={500} value={evidenceReference} onChange={(event) => setEvidenceReference(event.target.value)} placeholder="Radio log or evidence reference" />
          </label>
        </div>
        <label className="blockage-field">
          Description
          <textarea maxLength={2000} rows={2} value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Observed road condition and access details" />
        </label>
        <button
          className="blockage-action"
          type="submit"
          disabled={submitting || !operatorToken || !config?.manual_reporting_enabled}
        >
          {submitting ? "Saving…" : "Submit blockage report"}
        </button>
      </form>

      {config?.automatic_feed_enabled && (
        <button
          type="button"
          className="blockage-small-button"
          onClick={() => void syncFeed()}
          disabled={submitting || !operatorToken}
        >
          {submitting ? "Syncing…" : "Sync configured official/licensed feed"}
        </button>
      )}
      {!config?.automatic_feed_enabled && (
        <p className="blockage-provider-notice">
          Automatic ingestion is off until an HTTPS provider is configured on the backend.
        </p>
      )}

      <div className="blockage-filter-grid" aria-label="Filter blockage reports">
        <label className="blockage-field">
          Status
          <select value={filterStatus} onChange={(event) => setFilterStatus(event.target.value)}>
            <option>All</option>
            {STATUS_OPTIONS.map((value) => <option key={value}>{value}</option>)}
          </select>
        </label>
        <label className="blockage-field">
          Cause
          <select value={filterCause} onChange={(event) => setFilterCause(event.target.value)}>
            <option>All</option>
            {causes.map((value) => <option key={value}>{value}</option>)}
          </select>
        </label>
        <label className="blockage-field">
          Severity
          <select value={filterSeverity} onChange={(event) => setFilterSeverity(event.target.value)}>
            <option>All</option>
            {["Low", "Medium", "High", "Critical"].map((value) => <option key={value}>{value}</option>)}
          </select>
        </label>
        <label className="blockage-field">
          Source
          <select value={filterSource} onChange={(event) => setFilterSource(event.target.value)}>
            <option>All</option>
            {sources.map((value) => <option key={value}>{value}</option>)}
          </select>
        </label>
      </div>
      <div className="blockage-report-list" aria-label="Road blockage reports">
        {visibleReports.length === 0 ? (
          <p className="map-empty-state">No blockage reports match these filters. No report does not mean the road is clear.</p>
        ) : visibleReports.map((report) => (
          <article className="blockage-report-card" key={report.id}>
            <div className="blockage-report-title">
              <strong>{report.road_segment}</strong>
              <span className={`blockage-status-badge ${report.status.toLowerCase().replaceAll(" ", "-")}`}>{report.status}</span>
            </div>
            <span>{report.location} · {report.cause} · {report.severity}</span>
            <span>Source: {report.source}{report.confidence === null ? "" : ` · confidence ${(report.confidence * 100).toFixed(0)}%`}</span>
            <span>Observed {report.observed_at} · Reported {report.reported_at}</span>
            {report.verified_at && <span>Verified {report.verified_at}</span>}
            {report.description && <span>{report.description}</span>}
            {report.evidence_reference && <span>Evidence: {report.evidence_reference}</span>}
            <div className="blockage-report-actions">
              {(report.status === "Reported" || report.status === "Reopened") && (
                <button type="button" onClick={() => void updateStatus(report, "under-verification")} disabled={workingReportId === report.id}>
                  Start verification
                </button>
              )}
              {report.status === "Under Verification" && (
                <>
                  <button type="button" onClick={() => void updateStatus(report, "verify")} disabled={workingReportId === report.id}>Confirm blocked</button>
                  <button type="button" onClick={() => void updateStatus(report, "reject")} disabled={workingReportId === report.id}>Reject</button>
                </>
              )}
              {report.status === "Confirmed Blocked" && (
                <button type="button" onClick={() => void updateStatus(report, "reopen")} disabled={workingReportId === report.id}>Reopen road</button>
              )}
            </div>
          </article>
        ))}
      </div>

      <form className="blockage-form route-form" onSubmit={handleRouteSubmit}>
        <h4>Blockage-aware route</h4>
        {!config?.routing_enabled && (
          <p className="blockage-provider-notice">
            No routing engine is configured. No route or avoidance claim will be generated.
          </p>
        )}
        <label className="blockage-field">
          Use mapped incident/resource for origin
          <select value={originRecord} onChange={(event) => selectRecord(event.target.value, "origin")}>
            <option value="">Enter coordinates manually</option>
            {recordOptions.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select>
        </label>
        <div className="blockage-coordinate-row">
          <label className="blockage-field">Origin latitude<input required type="number" min="8" max="13.6" step="any" value={origin.latitude} onChange={(event) => { setOriginRecord(""); setOrigin({...origin, latitude: event.target.value}); }} /></label>
          <label className="blockage-field">Origin longitude<input required type="number" min="76.2" max="80.4" step="any" value={origin.longitude} onChange={(event) => { setOriginRecord(""); setOrigin({...origin, longitude: event.target.value}); }} /></label>
        </div>
        <label className="blockage-field">
          Use mapped incident/resource for destination
          <select value={destinationRecord} onChange={(event) => selectRecord(event.target.value, "destination")}>
            <option value="">Enter coordinates manually</option>
            {recordOptions.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select>
        </label>
        <div className="blockage-coordinate-row">
          <label className="blockage-field">Destination latitude<input required type="number" min="8" max="13.6" step="any" value={destination.latitude} onChange={(event) => { setDestinationRecord(""); setDestination({...destination, latitude: event.target.value}); }} /></label>
          <label className="blockage-field">Destination longitude<input required type="number" min="76.2" max="80.4" step="any" value={destination.longitude} onChange={(event) => { setDestinationRecord(""); setDestination({...destination, longitude: event.target.value}); }} /></label>
        </div>
        <label className="blockage-field">
          Vehicle
          <select value={vehicleType} onChange={(event) => setVehicleType(event.target.value)}>
            {VEHICLES.map((value) => <option key={value} value={value}>{value.replaceAll("_", " ")}</option>)}
          </select>
        </label>
        <button className="blockage-action" type="submit" disabled={routeLoading || !operatorToken || !config?.routing_enabled}>
          {routeLoading ? "Calculating…" : "Calculate alternative route"}
        </button>
        {routeMessage && <p className="map-feedback" role="status">{routeMessage}</p>}
        {routeError && <p className="map-feedback error" role="alert">{routeError} Unknown roads remain uncertain; request dispatcher review.</p>}
        {routeResult && (
          <div className="blockage-route-result" role="status">
            <strong>Alternative route: {formatDistance(routeResult.distance_m)}</strong>
            <span>Estimated travel time: {formatDuration(routeResult.duration_s)}</span>
            <span>{routeResult.rerouting_reason}</span>
            {routeResult.risk_warning && (
              <span className={`route-risk-alert ${routeResult.has_high_risk_zone ? "high-risk" : "moderate-risk"}`}>
                ⚠️ {routeResult.risk_warning}
              </span>
            )}
            {routeResult.uncertain_report_count > 0 && (
              <span>
                {routeResult.uncertain_report_count} unverified/reopened road report(s)
                remain uncertain.
              </span>
            )}
            <small>{routeResult.safety_notice}</small>
          </div>
        )}
      </form>
      <p className="blockage-provider-notice">
        Reported, reopened, and unreported roads are uncertain. Only the configured
        routing provider can assess its network; this map never guarantees road safety.
      </p>
    </section>
  );
}
