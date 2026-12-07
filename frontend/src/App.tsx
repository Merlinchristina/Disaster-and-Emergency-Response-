import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Routes, Route, NavLink, useNavigate, useLocation, Navigate } from "react-router-dom";
import { LoginPage } from "./components/LoginPage";
import { SignupPage } from "./components/SignupPage";
import { fetchCurrentUser, logoutUser, getAuthHeaders, API_BASE } from "./auth";
import type { User } from "./auth";
import {
  getAllDrafts,
  saveDraft,
  updateDraftStatus,
  deleteDraft,
  clearSyncedDrafts,
} from "./offlineStorage";
import type { OfflineIncidentDraft } from "./offlineStorage";
import type {
  Incident,
  IncidentStatus,
  Resource,
  ResourceStatus,
  Stats,
  FloodForecast,
  AllocationRun,
  AllocationRecommendation,
  DispatchAssignment,
  AssignmentStatus,
} from "./types";

import { DashboardOverviewPage } from "./pages/DashboardOverviewPage";
import { IncidentsPage } from "./pages/IncidentsPage";
import { MapPage } from "./pages/MapPage";
import { ResourcesPage } from "./pages/ResourcesPage";
import { DispatchPage } from "./pages/DispatchPage";
import { RiskSafetyPage } from "./pages/RiskSafetyPage";
import { ForecastPage } from "./pages/ForecastPage";
import { OfflineDraftsPage } from "./pages/OfflineDraftsPage";
import { CommunityPage } from "./pages/CommunityPage";
import { AdminPage } from "./pages/AdminPage";
import { ErrorBoundary } from "./components/ErrorBoundary";

import "./App.css";

const initialStats: Stats = {
  total_incidents: 0,
  active_incidents: 0,
  critical_incidents: 0,
  resources_available: 0,
  pending_dispatches: 0,
};

async function checkResponse(response: Response, action: string) {
  if (response.ok) return;

  const body: unknown = await response.json().catch(() => null);
  let detail = "";
  if (typeof body === "object" && body !== null && "detail" in body) {
    const value = body.detail;
    if (typeof value === "string") {
      detail = value;
    } else if (Array.isArray(value)) {
      detail = value
        .map((item: unknown) => {
          if (
            typeof item === "object" &&
            item !== null &&
            "msg" in item &&
            typeof item.msg === "string"
          ) {
            return item.msg;
          }
          return "";
        })
        .filter(Boolean)
        .join("; ");
    }
  }
  throw new Error(detail ? `${action}: ${detail}` : `${action} failed (HTTP ${response.status}).`);
}

function App() {
  const navigate = useNavigate();
  const location = useLocation();

  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [authChecking, setAuthChecking] = useState(true);

  const [profileMenuOpen, setProfileMenuOpen] = useState(false);
  const profileMenuRef = useRef<HTMLDivElement>(null);

  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [resources, setResources] = useState<Resource[]>([]);
  const [stats, setStats] = useState(initialStats);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [floodForecast, setFloodForecast] = useState<FloodForecast | null>(null);
  const [floodForecastLoading, setFloodForecastLoading] = useState(true);
  const [floodForecastError, setFloodForecastError] = useState("");

  const [allocationRun, setAllocationRun] = useState<AllocationRun | null>(null);
  const [allocationRecommendations, setAllocationRecommendations] = useState<AllocationRecommendation[]>([]);
  const [dispatchAssignments, setDispatchAssignments] = useState<DispatchAssignment[]>([]);
  const [selectedRecommendationIds, setSelectedRecommendationIds] = useState<number[]>([]);
  const [allocationLoading, setAllocationLoading] = useState(false);
  const [allocationConfirming, setAllocationConfirming] = useState(false);
  const [allocationError, setAllocationError] = useState("");
  const [allocationMessage, setAllocationMessage] = useState("");

  const [isOnline, setIsOnline] = useState<boolean>(() =>
    typeof navigator !== "undefined" ? navigator.onLine : true
  );
  const [offlineDrafts, setOfflineDrafts] = useState<OfflineIncidentDraft[]>([]);
  const [syncingDrafts, setSyncingDrafts] = useState(false);
  const [syncFeedback, setSyncFeedback] = useState("");

  // Incident form state
  const [incidentTitle, setIncidentTitle] = useState("");
  const [incidentType, setIncidentType] = useState("Flood");
  const [incidentLocation, setIncidentLocation] = useState("");
  const [incidentSeverity, setIncidentSeverity] = useState("High");
  const [incidentDescription, setIncidentDescription] = useState("");
  const [incidentSaving, setIncidentSaving] = useState(false);
  const [incidentMessage, setIncidentMessage] = useState("");
  const [incidentMessageType, setIncidentMessageType] = useState<"success" | "error">("success");
  const [incidentUpdatingId, setIncidentUpdatingId] = useState<number | null>(null);
  const [incidentStatusMessage, setIncidentStatusMessage] = useState("");
  const [incidentStatusMessageType, setIncidentStatusMessageType] = useState<"success" | "error">("success");

  // Resource form state
  const [resourceName, setResourceName] = useState("");
  const [resourceType, setResourceType] = useState("Ambulance");
  const [resourceLocation, setResourceLocation] = useState("");
  const [resourceQuantity, setResourceQuantity] = useState("1");
  const [resourceSaving, setResourceSaving] = useState(false);
  const [resourceMessage, setResourceMessage] = useState("");
  const [resourceMessageType, setResourceMessageType] = useState<"success" | "error">("success");
  const [resourceUpdatingId, setResourceUpdatingId] = useState<number | null>(null);
  const [resourceStatusMessage, setResourceStatusMessage] = useState("");
  const [resourceStatusMessageType, setResourceStatusMessageType] = useState<"success" | "error">("success");

  const loadDashboard = useCallback(async (showLoading = false) => {
    if (showLoading) setLoading(true);
    try {
      const headers = getAuthHeaders();
      const requestOptions = {
        headers,
        credentials: "include" as const,
      };

      const [
        incidentResponse,
        statsResponse,
        resourceResponse,
        recommendationResponse,
        assignmentResponse,
        runResponse,
      ] = await Promise.all([
        fetch(`${API_BASE}/api/incidents`, requestOptions),
        fetch(`${API_BASE}/api/dashboard/stats`, requestOptions),
        fetch(`${API_BASE}/api/resources`, requestOptions),
        fetch(`${API_BASE}/api/dispatch/recommendations`, requestOptions),
        fetch(`${API_BASE}/api/dispatch/assignments`, requestOptions),
        fetch(`${API_BASE}/api/dispatch/runs/latest`, requestOptions),
      ]);

      await checkResponse(incidentResponse, "Loading incidents");
      await checkResponse(statsResponse, "Loading stats");
      await checkResponse(resourceResponse, "Loading resources");

      const incidentData = (await incidentResponse.json()) as Incident[];
      const statsData = (await statsResponse.json()) as Stats;
      const resourceData = (await resourceResponse.json()) as Resource[];

      setIncidents(incidentData);
      setStats(statsData);
      setResources(resourceData);

      if (recommendationResponse.ok) {
        const rawRecommendations: unknown = await recommendationResponse.json();
        const recommendationData: AllocationRecommendation[] = Array.isArray(rawRecommendations)
          ? (rawRecommendations as AllocationRecommendation[])
          : typeof rawRecommendations === "object" &&
            rawRecommendations !== null &&
            "recommendations" in rawRecommendations &&
            Array.isArray((rawRecommendations as { recommendations: unknown }).recommendations)
          ? ((rawRecommendations as { recommendations: AllocationRecommendation[] }).recommendations)
          : [];
        setAllocationRecommendations(recommendationData);
      } else if (recommendationResponse.status === 404) {
        setAllocationRecommendations([]);
      } else {
        await checkResponse(recommendationResponse, "Loading dispatch recommendations");
      }

      if (assignmentResponse.ok) {
        const assignmentData = (await assignmentResponse.json()) as DispatchAssignment[];
        setDispatchAssignments(assignmentData);
      } else if (assignmentResponse.status === 404) {
        setDispatchAssignments([]);
      } else {
        await checkResponse(assignmentResponse, "Loading dispatch assignments");
      }

      if (runResponse.ok) {
        const runData = (await runResponse.json()) as AllocationRun;
        setAllocationRun(runData);
      } else if (runResponse.status === 404) {
        setAllocationRun(null);
      } else {
        await checkResponse(runResponse, "Loading allocation run");
      }

      setError("");
    } catch (loadError) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : "Unable to connect to disaster response service."
      );
    } finally {
      if (showLoading) setLoading(false);
    }
  }, []);

  const loadFloodForecast = useCallback(async () => {
    setFloodForecastLoading(true);
    setFloodForecastError("");
    try {
      const response = await fetch(`${API_BASE}/api/forecast/river-level`);
      if (response.ok) {
        const forecast = (await response.json()) as FloodForecast;
        setFloodForecast(forecast);
        setFloodForecastError("");
        return;
      }
      if (response.status === 503) {
        const payload: unknown = await response.json().catch(() => null);
        const detail =
          typeof payload === "object" &&
          payload !== null &&
          "detail" in payload &&
          typeof payload.detail === "string"
            ? payload.detail
            : "The flood forecast model is currently training or missing validated sequence artifacts.";
        setFloodForecast(null);
        setFloodForecastError(detail);
        return;
      }
      await checkResponse(response, "Loading flood forecast");
    } catch (forecastErr) {
      setFloodForecast(null);
      setFloodForecastError(
        forecastErr instanceof Error
          ? forecastErr.message
          : "Unable to retrieve river level forecast."
      );
    } finally {
      setFloodForecastLoading(false);
    }
  }, []);

  const handleOptimizeResources = useCallback(async () => {
    setAllocationLoading(true);
    setAllocationError("");
    setAllocationMessage("");
    try {
      const response = await fetch(`${API_BASE}/api/dispatch/optimize`, {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify({}),
      });
      await checkResponse(response, "Resource optimization");
      const result = (await response.json()) as {
        run: AllocationRun;
        recommendations: AllocationRecommendation[];
      };
      setAllocationRun(result.run);
      setAllocationRecommendations(result.recommendations);
      setSelectedRecommendationIds(
        result.recommendations
          .filter((item) => item.status === "Recommended")
          .map((item) => item.id)
      );
      setAllocationMessage(
        `Optimization completed in ${result.run.baseline.summary.execution_time_ms.toFixed(
          1
        )} ms (baseline) and ${result.run.genetic_algorithm.execution_time_ms.toFixed(
          1
        )} ms (GA). Recommendations updated.`
      );
      await loadDashboard();
    } catch (optimizeError) {
      setAllocationError(
        optimizeError instanceof Error
          ? optimizeError.message
          : "Unable to execute resource allocation optimization."
      );
    } finally {
      setAllocationLoading(false);
    }
  }, [loadDashboard]);

  const handleConfirmRecommendations = useCallback(async () => {
    if (selectedRecommendationIds.length === 0) return;
    setAllocationConfirming(true);
    setAllocationError("");
    setAllocationMessage("");
    try {
      const response = await fetch(`${API_BASE}/api/dispatch/confirm`, {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify({
          recommendation_ids: selectedRecommendationIds,
        }),
      });
      await checkResponse(response, "Confirming dispatch assignments");
      const createdAssignments = (await response.json()) as DispatchAssignment[];
      setAllocationMessage(
        `Successfully confirmed ${createdAssignments.length} dispatch assignment(s).`
      );
      setSelectedRecommendationIds([]);
      await loadDashboard();
    } catch (confirmError) {
      setAllocationError(
        confirmError instanceof Error
          ? confirmError.message
          : "Failed to confirm dispatch assignments."
      );
    } finally {
      setAllocationConfirming(false);
    }
  }, [loadDashboard, selectedRecommendationIds]);

  const handleAssignmentStatusChange = useCallback(
    async (assignment: DispatchAssignment, status: AssignmentStatus) => {
      setAllocationError("");
      setAllocationMessage("");
      try {
        const response = await fetch(
          `${API_BASE}/api/dispatch/assignments/${assignment.id}/status`,
          {
            method: "PATCH",
            headers: getAuthHeaders({ "Content-Type": "application/json" }),
            credentials: "include",
            body: JSON.stringify({ status }),
          }
        );
        await checkResponse(response, "Updating assignment status");
        setAllocationMessage(
          `Assignment #${assignment.id} marked as ${status}.`
        );
        await loadDashboard();
      } catch (statusError) {
        setAllocationError(
          statusError instanceof Error
            ? statusError.message
            : "Failed to update assignment status."
        );
      }
    },
    [loadDashboard]
  );

  const toggleRecommendation = (recommendation: AllocationRecommendation) => {
    if (recommendation.status !== "Recommended") return;
    setSelectedRecommendationIds((current) =>
      current.includes(recommendation.id)
        ? current.filter((id) => id !== recommendation.id)
        : [...current, recommendation.id]
    );
  };

  const reloadDrafts = useCallback(async () => {
    try {
      const drafts = await getAllDrafts();
      setOfflineDrafts(drafts);
    } catch {
      // IndexedDB might fail in incognito/restricted environment
    }
  }, []);

  const syncSingleDraft = useCallback(
    async (draft: OfflineIncidentDraft): Promise<boolean> => {
      await updateDraftStatus(draft.client_idempotency_key, { status: "Syncing" });
      await reloadDrafts();
      try {
        const response = await fetch(`${API_BASE}/api/incidents`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title: draft.title,
            disaster_type: draft.disaster_type,
            location: draft.location,
            severity: draft.severity,
            description: draft.description,
            latitude: draft.latitude,
            longitude: draft.longitude,
            client_idempotency_key: draft.client_idempotency_key,
          }),
        });

        if (!response.ok) {
          const body: unknown = await response.json().catch(() => null);
          const msg =
            typeof body === "object" && body !== null && "detail" in body
              ? String((body as { detail: unknown }).detail)
              : `HTTP ${response.status}`;
          await updateDraftStatus(draft.client_idempotency_key, {
            status: "Failed",
            error_message: msg,
            attempts: draft.attempts + 1,
          });
          await reloadDrafts();
          return false;
        }

        const saved = (await response.json()) as Incident;
        await updateDraftStatus(draft.client_idempotency_key, {
          status: "Synced",
          synced_id: saved.id,
          synced_at: new Date().toISOString(),
          error_message: undefined,
        });
        await reloadDrafts();
        return true;
      } catch (networkErr) {
        await updateDraftStatus(draft.client_idempotency_key, {
          status: "Failed",
          error_message:
            networkErr instanceof Error
              ? networkErr.message
              : "Network connection unreachable during sync.",
          attempts: draft.attempts + 1,
        });
        await reloadDrafts();
        return false;
      }
    },
    [reloadDrafts]
  );

  const handleSyncAllDrafts = useCallback(async () => {
    setSyncingDrafts(true);
    setSyncFeedback("");
    try {
      const drafts = await getAllDrafts();
      const pendingOrFailed = drafts.filter(
        (d) => d.status === "Pending" || d.status === "Failed"
      );
      if (pendingOrFailed.length === 0) {
        setSyncFeedback("No pending drafts to sync.");
        return;
      }
      let successCount = 0;
      let failureCount = 0;
      for (const draft of pendingOrFailed) {
        const ok = await syncSingleDraft(draft);
        if (ok) successCount++;
        else failureCount++;
      }
      setSyncFeedback(
        `Sync completed: ${successCount} synced${failureCount > 0 ? `, ${failureCount} failed` : ""}.`
      );
      await loadDashboard();
    } finally {
      setSyncingDrafts(false);
    }
  }, [loadDashboard, syncSingleDraft]);

  const handleDeleteDraft = async (key: string) => {
    await deleteDraft(key);
    await reloadDrafts();
  };

  const handleClearSynced = async () => {
    await clearSyncedDrafts();
    await reloadDrafts();
  };

  const [redirectPath, setRedirectPath] = useState<string | null>(null);

  useEffect(() => {
    let isMounted = true;
    async function checkAuth() {
      const user = await fetchCurrentUser();
      if (!isMounted) return;
      setCurrentUser(user);
      setAuthChecking(false);

      const path = window.location.pathname;
      if (!user) {
        if (path === "/signup") {
          // Allow signup
        } else if (path !== "/login") {
          setRedirectPath(path);
          navigate("/login", { replace: true });
        }
      } else {
        if (path === "/login" || path === "/signup" || path === "/") {
          const target = redirectPath && redirectPath !== "/login" && redirectPath !== "/signup" ? redirectPath : "/dashboard";
          navigate(target, { replace: true });
        }
      }
    }

    void checkAuth();
    return () => {
      isMounted = false;
    };
  }, [navigate, redirectPath]);

  useEffect(() => {
    const handleOnline = () => setIsOnline(true);
    const handleOffline = () => setIsOnline(false);
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, []);

  useEffect(() => {
    let isMounted = true;
    const initialLoad = async () => {
      setLoading(true);
      await Promise.all([loadDashboard(), reloadDrafts()]);
      if (isMounted) setLoading(false);
    };
    void initialLoad();

    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void loadDashboard();
      }
    }, 10000);

    return () => {
      isMounted = false;
      window.clearInterval(interval);
    };
  }, [loadDashboard, reloadDrafts]);

  useEffect(() => {
    const initialLoad = window.setTimeout(() => void loadFloodForecast(), 0);
    return () => window.clearTimeout(initialLoad);
  }, [loadFloodForecast]);

  const handleIncidentSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setIncidentMessage("");
    if (incidentTitle.trim().length < 3 || incidentLocation.trim().length < 2) {
      setIncidentMessageType("error");
      setIncidentMessage(
        "Enter an incident title (at least 3 characters) and location (at least 2 characters)."
      );
      return;
    }

    const idempotencyKey =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `draft-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;

    setIncidentSaving(true);
    if (!navigator.onLine) {
      try {
        await saveDraft({
          client_idempotency_key: idempotencyKey,
          title: incidentTitle.trim(),
          disaster_type: incidentType,
          location: incidentLocation.trim(),
          severity: incidentSeverity,
          description: incidentDescription.trim(),
          latitude: null,
          longitude: null,
          status: "Pending",
        });
        await reloadDrafts();
        setIncidentTitle("");
        setIncidentType("Flood");
        setIncidentLocation("");
        setIncidentSeverity("High");
        setIncidentDescription("");
        setIncidentMessageType("success");
        setIncidentMessage(
          "Device is offline. Incident saved locally as a pending draft in IndexedDB and queued for sync."
        );
      } catch {
        setIncidentMessageType("error");
        setIncidentMessage("Unable to save offline draft locally.");
      } finally {
        setIncidentSaving(false);
      }
      return;
    }

    try {
      const response = await fetch(`${API_BASE}/api/incidents`, {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify({
          title: incidentTitle.trim(),
          disaster_type: incidentType,
          location: incidentLocation.trim(),
          severity: incidentSeverity,
          description: incidentDescription.trim(),
          client_idempotency_key: idempotencyKey,
        }),
      });
      await checkResponse(response, "Registering incident");
      const savedIncident = (await response.json()) as Incident;
      setIncidents((current) => [savedIncident, ...current]);
      setIncidentTitle("");
      setIncidentType("Flood");
      setIncidentLocation("");
      setIncidentSeverity("High");
      setIncidentDescription("");
      setIncidentMessageType("success");
      setIncidentMessage("Incident registered successfully.");
      await loadDashboard();
    } catch (submitError) {
      try {
        await saveDraft({
          client_idempotency_key: idempotencyKey,
          title: incidentTitle.trim(),
          disaster_type: incidentType,
          location: incidentLocation.trim(),
          severity: incidentSeverity,
          description: incidentDescription.trim(),
          latitude: null,
          longitude: null,
          status: "Pending",
        });
        await reloadDrafts();
        setIncidentMessageType("success");
        setIncidentMessage(
          "Server unreachable. Incident drafted locally in IndexedDB and marked Pending for synchronisation."
        );
        setIncidentTitle("");
        setIncidentType("Flood");
        setIncidentLocation("");
        setIncidentSeverity("High");
        setIncidentDescription("");
      } catch {
        setIncidentMessageType("error");
        setIncidentMessage(
          submitError instanceof Error
            ? submitError.message
            : "Unable to register incident. Check the backend connection."
        );
      }
    } finally {
      setIncidentSaving(false);
    }
  };

  const handleIncidentStatusChange = async (
    incident: Incident,
    status: IncidentStatus
  ) => {
    setIncidentUpdatingId(incident.id);
    setIncidentStatusMessage("");
    try {
      const response = await fetch(
        `${API_BASE}/api/incidents/${incident.id}/status`,
        {
          method: "PATCH",
          headers: getAuthHeaders({ "Content-Type": "application/json" }),
          credentials: "include",
          body: JSON.stringify({ status }),
        }
      );
      await checkResponse(response, "Updating incident status");
      const updated = (await response.json()) as Incident;
      setIncidents((current) =>
        current.map((item) => (item.id === updated.id ? updated : item))
      );
      setIncidentStatusMessageType("success");
      setIncidentStatusMessage(
        `Incident INC-${String(incident.id).padStart(4, "0")} status updated.`
      );
      await loadDashboard();
    } catch (updateError) {
      setIncidentStatusMessageType("error");
      setIncidentStatusMessage(
        updateError instanceof Error
          ? updateError.message
          : "Unable to update incident status."
      );
    } finally {
      setIncidentUpdatingId(null);
    }
  };

  const handleResourceSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setResourceMessage("");
    const quantity = Number(resourceQuantity);
    if (
      resourceName.trim().length < 2 ||
      resourceLocation.trim().length < 2 ||
      !Number.isInteger(quantity) ||
      quantity < 1 ||
      quantity > 10000
    ) {
      setResourceMessageType("error");
      setResourceMessage(
        "Enter a name and location of at least 2 characters and a whole-number quantity from 1 to 10,000."
      );
      return;
    }

    setResourceSaving(true);
    try {
      const response = await fetch(`${API_BASE}/api/resources`, {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify({
          name: resourceName.trim(),
          resource_type: resourceType,
          location: resourceLocation.trim(),
          quantity,
        }),
      });
      await checkResponse(response, "Registering resource");
      const savedResource = (await response.json()) as Resource;
      setResources((current) => [savedResource, ...current]);
      setResourceName("");
      setResourceType("Ambulance");
      setResourceLocation("");
      setResourceQuantity("1");
      setResourceMessageType("success");
      setResourceMessage("Resource registered successfully.");
      await loadDashboard();
    } catch (submitError) {
      setResourceMessageType("error");
      setResourceMessage(
        submitError instanceof Error
          ? submitError.message
          : "Unable to register resource. Check the backend connection."
      );
    } finally {
      setResourceSaving(false);
    }
  };

  const handleResourceStatusChange = async (
    resource: Resource,
    status: ResourceStatus
  ) => {
    setResourceUpdatingId(resource.id);
    setResourceStatusMessage("");
    try {
      const response = await fetch(
        `${API_BASE}/api/resources/${resource.id}/status`,
        {
          method: "PATCH",
          headers: getAuthHeaders({ "Content-Type": "application/json" }),
          credentials: "include",
          body: JSON.stringify({ status }),
        }
      );
      await checkResponse(response, "Updating resource status");
      const updated = (await response.json()) as Resource;
      setResources((current) =>
        current.map((item) => (item.id === updated.id ? updated : item))
      );
      setResourceStatusMessageType("success");
      setResourceStatusMessage(`${resource.name} status updated.`);
      await loadDashboard();
    } catch (updateError) {
      setResourceStatusMessageType("error");
      setResourceStatusMessage(
        updateError instanceof Error
          ? updateError.message
          : "Unable to update resource status."
      );
    } finally {
      setResourceUpdatingId(null);
    }
  };

  const handleLogout = async () => {
    setProfileMenuOpen(false);
    await logoutUser();
    setCurrentUser(null);
    navigate("/login");
  };

  useEffect(() => {
    if (!profileMenuOpen) return;
    const handleClickOutside = (e: MouseEvent) => {
      if (profileMenuRef.current && !profileMenuRef.current.contains(e.target as Node)) {
        setProfileMenuOpen(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setProfileMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [profileMenuOpen]);

  if (authChecking) {
    return (
      <div className="auth-container" style={{ alignItems: "center", justifyContent: "center" }}>
        <div style={{ textAlign: "center", color: "#93c5fd" }}>
          <span className="spinner" style={{ width: 28, height: 28, borderWidth: 3, marginBottom: 12 }} />
          <p style={{ fontSize: "0.95rem", fontWeight: 600 }}>Initializing ResQCommand Security Protocol...</p>
        </div>
      </div>
    );
  }

  // Public unauthenticated routes
  if (!currentUser) {
    const isAccessingAdmin = redirectPath === "/admin" || window.location.pathname === "/admin";
    return (
      <Routes>
        <Route
          path="/login"
          element={
            <LoginPage
              adminRequiredNotice={isAccessingAdmin}
              onLoginSuccess={(user) => {
                setCurrentUser(user);
                const destination = redirectPath && redirectPath !== "/login" && redirectPath !== "/signup"
                  ? redirectPath
                  : user.role === "Platform Administrator" || user.role === "Administrator"
                  ? "/admin"
                  : "/dashboard";
                setRedirectPath(null);
                navigate(destination);
              }}
              onNavigateSignup={() => navigate("/signup")}
            />
          }
        />
        <Route
          path="/signup"
          element={
            <SignupPage
              onSignupSuccess={(user) => {
                setCurrentUser(user);
                navigate("/dashboard");
              }}
              onNavigateLogin={() => navigate("/login")}
            />
          }
        />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    );
  }

  // Determine breadcrumb page title from current pathname
  const path = location.pathname;
  let pageTitle = "Overview";
  if (path.startsWith("/incidents")) pageTitle = "Incidents";
  else if (path.startsWith("/map")) pageTitle = "Statewide Map";
  else if (path.startsWith("/resources")) pageTitle = "Resources";
  else if (path.startsWith("/dispatch")) pageTitle = "Dispatch Optimization";
  else if (path.startsWith("/risk-safety")) pageTitle = "Risk & Road Safety";
  else if (path.startsWith("/forecast")) pageTitle = "Flood Forecast";
  else if (path.startsWith("/communities")) pageTitle = "Communities & Volunteers";
  else if (path.startsWith("/offline-drafts")) pageTitle = "Offline Drafts";
  else if (path.startsWith("/admin")) pageTitle = "Platform Administration";

  return (
    <div className="app-shell">
      {/* Persistent Enterprise Sidebar */}
      <aside className="sidebar">
        <NavLink className="brand" to="/dashboard">
          <span className="brand-mark">✦</span>
          <span>
            ResQ<span className="brand-light">Command</span>
            <small>EMERGENCY INTELLIGENCE</small>
          </span>
        </NavLink>

        <div className="nav-caption">WORKSPACE</div>
        <nav className="navigation" aria-label="Main navigation">
          <NavLink
            to="/dashboard"
            className={({ isActive }) => `nav-link ${isActive ? "selected" : ""}`}
          >
            <span>▦</span> Overview
          </NavLink>
          <NavLink
            to="/incidents"
            className={({ isActive }) => `nav-link ${isActive ? "selected" : ""}`}
          >
            <span>◎</span> Incidents
          </NavLink>
          <NavLink
            to="/communities"
            className={({ isActive }) => `nav-link ${isActive ? "selected" : ""}`}
          >
            <span>🤝</span> Communities &amp; Volunteers
          </NavLink>
          <NavLink
            to="/map"
            className={({ isActive }) => `nav-link ${isActive ? "selected" : ""}`}
          >
            <span>⌖</span> Statewide map
          </NavLink>
          <NavLink
            to="/resources"
            className={({ isActive }) => `nav-link ${isActive ? "selected" : ""}`}
          >
            <span>✚</span> Resources
          </NavLink>
          <NavLink
            to="/dispatch"
            className={({ isActive }) => `nav-link ${isActive ? "selected" : ""}`}
          >
            <span>➤</span> Dispatch
          </NavLink>
          <NavLink
            to="/risk-safety"
            className={({ isActive }) => `nav-link ${isActive ? "selected" : ""}`}
          >
            <span>⚠</span> Risk &amp; Safety
          </NavLink>
          <NavLink
            to="/forecast"
            className={({ isActive }) => `nav-link ${isActive ? "selected" : ""}`}
          >
            <span>≈</span> Flood Forecast
          </NavLink>
          <NavLink
            to="/offline-drafts"
            className={({ isActive }) => `nav-link ${isActive ? "selected" : ""}`}
          >
            <span>💾</span> Offline Drafts{" "}
            {offlineDrafts.length > 0 && (
              <span className="sidebar-draft-badge">{offlineDrafts.length}</span>
            )}
          </NavLink>
          {(currentUser.role === "Platform Administrator" || currentUser.role === "Administrator") && (
            <NavLink
              to="/admin"
              className={({ isActive }) => `nav-link ${isActive ? "selected" : ""}`}
              style={{ borderTop: "1px solid rgba(255, 255, 255, 0.1)", marginTop: "8px", paddingTop: "12px" }}
            >
              <span>⚙</span> Admin Console
            </NavLink>
          )}
        </nav>

        <div className="sidebar-bottom">
          <div className="status-panel" role="status">
            <span className={`status-dot ${error ? "offline" : ""}`} />
            <div>
              <strong>
                {loading
                  ? "Connecting to backend"
                  : error
                    ? "Backend unavailable"
                    : "System operational"}
              </strong>
              <small>API connection monitored</small>
            </div>
          </div>
          <div className="profile">
            <div className="avatar">
              {((currentUser.full_name || currentUser.name || currentUser.email || "OC") as string)
                .split(" ")
                .filter(Boolean)
                .map((n) => n[0])
                .join("")
                .slice(0, 2)
                .toUpperCase() || "OC"}
            </div>
            <div>
              <strong>{currentUser.full_name || currentUser.name || "Personnel"}</strong>
              <small>{currentUser.role || "Operational Responder"}</small>
            </div>
          </div>
        </div>
      </aside>

      {/* Main Content Workspace */}
      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumbs">
            Workspace <span>/</span> {pageTitle}
          </div>
          <div className="topbar-right">
            <span
              className={`connection-pill ${isOnline ? "online" : "offline"}`}
              title={
                isOnline
                  ? "Network connection active"
                  : "Device is operating offline. Server data may be cached or unreachable."
              }
            >
              <i className="connection-dot" />{" "}
              <span className="connection-text">{isOnline ? "ONLINE" : "OFFLINE"}</span>
            </span>
            <span className={`live-indicator ${error || !isOnline ? "offline" : ""}`}>
              <i /> <span className="live-text">{error || !isOnline ? "OFFLINE" : "LIVE MONITORING"}</span>
            </span>
            <button
              className="refresh-button"
              onClick={() => void loadDashboard(true)}
              disabled={loading || !isOnline}
              title="Refresh current dashboard data"
            >
              ↻ <span>{loading ? "Refreshing..." : "Refresh"}</span>
            </button>

            {/* Compact Profile Avatar & Accessible Dropdown */}
            <div className="topbar-profile-container" ref={profileMenuRef}>
              <button
                type="button"
                className={`topbar-profile-btn ${profileMenuOpen ? "active" : ""}`}
                onClick={() => setProfileMenuOpen(!profileMenuOpen)}
                aria-expanded={profileMenuOpen}
                aria-haspopup="true"
                aria-label={`User menu for ${currentUser.full_name || currentUser.name || "User"}`}
              >
                <div className="profile-avatar-circle">
                  {((currentUser.full_name || currentUser.name || currentUser.email || "OC") as string)
                    .split(" ")
                    .filter(Boolean)
                    .map((n) => n[0])
                    .join("")
                    .slice(0, 2)
                    .toUpperCase() || "OC"}
                </div>
                <span className="profile-user-name">{currentUser.full_name || currentUser.name || "User"}</span>
                <span className={`profile-chevron ${profileMenuOpen ? "open" : ""}`} aria-hidden="true">
                  ▾
                </span>
              </button>

              {profileMenuOpen && (
                <div className="profile-dropdown-menu" role="menu">
                  <div className="profile-dropdown-header">
                    <div className="dropdown-avatar-circle">
                      {((currentUser.full_name || currentUser.name || currentUser.email || "OC") as string)
                        .split(" ")
                        .filter(Boolean)
                        .map((n) => n[0])
                        .join("")
                        .slice(0, 2)
                        .toUpperCase() || "OC"}
                    </div>
                    <div className="dropdown-user-details">
                      <span className="dropdown-name">{currentUser.full_name || currentUser.name || "User"}</span>
                      <span className="dropdown-email">{currentUser.email || ""}</span>
                      <span className={`dropdown-role-badge ${(currentUser.role || "user").toLowerCase().replace(" ", "-")}`}>
                        {currentUser.role || "User"}
                      </span>
                    </div>
                  </div>
                  <div className="dropdown-divider" />
                  <div className="dropdown-items">
                    {(currentUser.role === "Platform Administrator" || currentUser.role === "Administrator") && (
                      <button
                        type="button"
                        className="dropdown-item"
                        role="menuitem"
                        onClick={() => {
                          setProfileMenuOpen(false);
                          navigate("/admin");
                        }}
                      >
                        <span className="dropdown-item-icon">⚙</span>
                        <span>Platform Administration</span>
                      </button>
                    )}
                    <button
                      type="button"
                      className="dropdown-item logout"
                      role="menuitem"
                      onClick={() => void handleLogout()}
                    >
                      <span className="dropdown-item-icon">🚪</span>
                      <span>Logout</span>
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </header>

        {!isOnline && (
          <div className="offline-alert-banner" role="status">
            <strong>OFFLINE MODE ACTIVE:</strong> Internet connectivity is unavailable.
            Field reports can still be drafted and stored safely in local IndexedDB. Map tiles,
            allocation calculations, and resource statuses cannot be confirmed until connectivity returns.
          </div>
        )}

        {/* Dedicated Route Views */}
        <ErrorBoundary fallbackTitle="View Rendering Error">
          <Routes>
          <Route
            path="/dashboard"
            element={
              <DashboardOverviewPage
                stats={stats}
                loading={loading}
                error={error}
                incidents={incidents}
                resources={resources}
                floodForecast={floodForecast}
                floodForecastLoading={floodForecastLoading}
                offlineDrafts={offlineDrafts}
                isOnline={isOnline}
                onRefresh={() => void loadDashboard(true)}
              />
            }
          />
          <Route
            path="/incidents"
            element={
              <IncidentsPage
                incidents={incidents}
                loading={loading}
                error={error}
                isOnline={isOnline}
                currentUser={currentUser}
                incidentTitle={incidentTitle}
                setIncidentTitle={setIncidentTitle}
                incidentType={incidentType}
                setIncidentType={setIncidentType}
                incidentLocation={incidentLocation}
                setIncidentLocation={setIncidentLocation}
                incidentSeverity={incidentSeverity}
                setIncidentSeverity={setIncidentSeverity}
                incidentDescription={incidentDescription}
                setIncidentDescription={setIncidentDescription}
                incidentSaving={incidentSaving}
                incidentMessage={incidentMessage}
                incidentMessageType={incidentMessageType}
                incidentUpdatingId={incidentUpdatingId}
                incidentStatusMessage={incidentStatusMessage}
                incidentStatusMessageType={incidentStatusMessageType}
                onIncidentSubmit={handleIncidentSubmit}
                onIncidentStatusChange={handleIncidentStatusChange}
              />
            }
          />
          <Route
            path="/communities"
            element={
              <CommunityPage
                currentUser={currentUser}
                isOnline={isOnline}
              />
            }
          />
          <Route
            path="/map"
            element={
              <MapPage
                apiBase={API_BASE}
                incidents={incidents}
                resources={resources}
                assignments={dispatchAssignments}
                loading={loading}
                error={error}
                onRecordsUpdated={() => void loadDashboard()}
              />
            }
          />
          <Route
            path="/resources"
            element={
              <ResourcesPage
                resources={resources}
                loading={loading}
                error={error}
                isOnline={isOnline}
                resourceName={resourceName}
                setResourceName={setResourceName}
                resourceType={resourceType}
                setResourceType={setResourceType}
                resourceLocation={resourceLocation}
                setResourceLocation={setResourceLocation}
                resourceQuantity={resourceQuantity}
                setResourceQuantity={setResourceQuantity}
                resourceSaving={resourceSaving}
                resourceMessage={resourceMessage}
                resourceMessageType={resourceMessageType}
                resourceUpdatingId={resourceUpdatingId}
                resourceStatusMessage={resourceStatusMessage}
                resourceStatusMessageType={resourceStatusMessageType}
                onResourceSubmit={handleResourceSubmit}
                onResourceStatusChange={handleResourceStatusChange}
              />
            }
          />
          <Route
            path="/dispatch"
            element={
              <DispatchPage
                allocationRun={allocationRun}
                allocationRecommendations={allocationRecommendations}
                dispatchAssignments={dispatchAssignments}
                resources={resources}
                selectedRecommendationIds={selectedRecommendationIds}
                allocationLoading={allocationLoading}
                allocationConfirming={allocationConfirming}
                allocationError={allocationError}
                allocationMessage={allocationMessage}
                loading={loading}
                isOnline={isOnline}
                onOptimizeResources={handleOptimizeResources}
                onConfirmRecommendations={handleConfirmRecommendations}
                onToggleRecommendation={toggleRecommendation}
                onAssignmentStatusChange={handleAssignmentStatusChange}
              />
            }
          />
          <Route
            path="/risk-safety"
            element={
              <RiskSafetyPage
                apiBase={API_BASE}
                incidents={incidents}
                resources={resources}
                assignments={dispatchAssignments}
                loading={loading}
                error={error}
                onRecordsUpdated={() => void loadDashboard()}
              />
            }
          />
          <Route
            path="/forecast"
            element={
              <ForecastPage
                floodForecast={floodForecast}
                floodForecastLoading={floodForecastLoading}
                floodForecastError={floodForecastError}
                onRefresh={() => void loadFloodForecast()}
                isOnline={isOnline}
              />
            }
          />
          <Route
            path="/offline-drafts"
            element={
              <OfflineDraftsPage
                offlineDrafts={offlineDrafts}
                syncingDrafts={syncingDrafts}
                syncFeedback={syncFeedback}
                isOnline={isOnline}
                onSyncAllDrafts={handleSyncAllDrafts}
                onClearSynced={handleClearSynced}
                onSyncSingleDraft={syncSingleDraft}
                onDeleteDraft={handleDeleteDraft}
              />
            }
          />
          <Route
            path="/admin"
            element={
              <AdminPage
                currentUser={currentUser}
                apiBase={API_BASE}
                isOnline={isOnline}
              />
            }
          />
          <Route path="/" element={<Navigate to="/dashboard" replace />} />
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Routes>
      </ErrorBoundary>

        <footer className="page-footer">
          <span>
            ResQCommand <span className="footer-separator">•</span> Disaster Response &amp; Emergency Asset Dispatch
          </span>
          <span>Enterprise Emergency Web Platform</span>
        </footer>
      </main>
    </div>
  );
}

export default App;
