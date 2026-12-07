import React, { useEffect, useState, useCallback } from "react";
import type { User } from "../auth";
import { getAuthHeaders } from "../auth";
import "./AdminPage.css";

interface Organization {
  id: number;
  name: string;
  code: string;
  org_type: string;
  description: string;
  status: "Pending" | "Verified" | "Suspended" | "Rejected";
  verification_notes?: string | null;
  created_at: string;
  members_count?: number;
  resources_count?: number;
  total_resource_units?: number;
  verification_history?: VerificationEvent[];
}

interface VerificationEvent {
  id: number;
  action: string;
  notes: string;
  reviewer_name?: string;
  reviewer_email?: string;
  created_at: string;
}

interface OrganizationMember {
  id: number;
  email: string;
  full_name: string;
  role: string;
  created_at: string;
  last_login?: string | null;
  is_active: number;
}

interface AuditLogEntry {
  id: number;
  action: string;
  entity_type: string;
  entity_id: number;
  actor_name: string;
  actor_role: string;
  actor_org_name?: string;
  target_org_name?: string;
  outcome: string;
  details_json: string;
  created_at: string;
}

interface AdminPageProps {
  currentUser: User | null;
  apiBase: string;
  isOnline: boolean;
}

export const AdminPage: React.FC<AdminPageProps> = ({
  currentUser,
  apiBase,
  isOnline,
}) => {
  const [activeTab, setActiveTab] = useState<"organizations" | "audit">("organizations");
  const [statusFilter, setStatusFilter] = useState<"ALL" | "Pending" | "Verified" | "Suspended" | "Rejected">("ALL");
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [successMessage, setSuccessMessage] = useState("");

  // Review modal state
  const [selectedOrg, setSelectedOrg] = useState<Organization | null>(null);
  const [modalMode, setModalMode] = useState<"view" | "verify" | "reject" | "suspend" | "reactivate" | "members" | null>(null);
  const [actionNotes, setActionNotes] = useState("");
  const [submittingAction, setSubmittingAction] = useState(false);

  // Member management inside modal
  const [orgMembers, setOrgMembers] = useState<OrganizationMember[]>([]);
  const [loadingMembers, setLoadingMembers] = useState(false);
  const [selectedMember, setSelectedMember] = useState<OrganizationMember | null>(null);
  const [newRole, setNewRole] = useState("Field Responder");

  const isPlatformAdmin =
    currentUser?.role === "Platform Administrator" || currentUser?.role === "Administrator";

  const fetchOrganizations = useCallback(async () => {
    try {
      const headers = getAuthHeaders();
      const res = await fetch(`${apiBase}/api/organizations`, {
        headers,
        credentials: "include",
      });
      if (!res.ok) {
        throw new Error(`Failed to load organizations (HTTP ${res.status})`);
      }
      const data = (await res.json()) as Organization[];
      setOrganizations(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error loading organizations.");
    }
  }, [apiBase]);

  const fetchAuditLogs = useCallback(async () => {
    try {
      const headers = getAuthHeaders();
      const res = await fetch(`${apiBase}/api/cross-team/audit-log?limit=100`, {
        headers,
        credentials: "include",
      });
      if (!res.ok) {
        throw new Error(`Failed to load audit logs (HTTP ${res.status})`);
      }
      const data = (await res.json()) as AuditLogEntry[];
      setAuditLogs(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error loading audit log.");
    }
  }, [apiBase]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError("");
    await Promise.all([fetchOrganizations(), fetchAuditLogs()]);
    setLoading(false);
  }, [fetchOrganizations, fetchAuditLogs]);

  useEffect(() => {
    if (isPlatformAdmin) {
      const timer = window.setTimeout(() => void loadData(), 0);
      return () => window.clearTimeout(timer);
    }
  }, [isPlatformAdmin, loadData]);

  // Open organization detail
  const handleOpenDetail = async (org: Organization) => {
    setActionNotes("");
    try {
      const headers = getAuthHeaders();
      const res = await fetch(`${apiBase}/api/organizations/${org.id}`, {
        headers,
        credentials: "include",
      });
      if (res.ok) {
        const detail = (await res.json()) as Organization;
        setSelectedOrg(detail);
      } else {
        setSelectedOrg(org);
      }
    } catch {
      setSelectedOrg(org);
    }
    setModalMode("view");
  };

  const handleOpenMembers = async (org: Organization) => {
    setSelectedOrg(org);
    setLoadingMembers(true);
    setModalMode("members");
    try {
      const headers = getAuthHeaders();
      const res = await fetch(`${apiBase}/api/organizations/${org.id}/members`, {
        headers,
        credentials: "include",
      });
      if (!res.ok) throw new Error("Failed to load members.");
      const members = (await res.json()) as OrganizationMember[];
      setOrgMembers(members);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error loading organization members.");
    } finally {
      setLoadingMembers(false);
    }
  };

  const handleExecuteOrgAction = async () => {
    if (!selectedOrg || !modalMode) return;
    setSubmittingAction(true);
    setError("");
    setSuccessMessage("");

    let endpoint = "";
    if (modalMode === "verify") endpoint = `${apiBase}/api/organizations/${selectedOrg.id}/verify`;
    else if (modalMode === "reject") endpoint = `${apiBase}/api/organizations/${selectedOrg.id}/reject`;
    else if (modalMode === "suspend") endpoint = `${apiBase}/api/organizations/${selectedOrg.id}/suspend`;
    else if (modalMode === "reactivate") endpoint = `${apiBase}/api/organizations/${selectedOrg.id}/reactivate`;

    try {
      const headers = getAuthHeaders({ "Content-Type": "application/json" });
      const res = await fetch(endpoint, {
        method: "POST",
        headers,
        credentials: "include",
        body: JSON.stringify({ notes: actionNotes }),
      });

      if (!res.ok) {
        const body: unknown = await res.json().catch(() => null);
        const detail =
          typeof body === "object" && body !== null && "detail" in body
            ? String((body as { detail: unknown }).detail)
            : `Action failed (HTTP ${res.status})`;
        throw new Error(detail);
      }

      const result = (await res.json()) as { message: string };
      setSuccessMessage(result.message || "Action completed successfully.");
      setModalMode(null);
      setSelectedOrg(null);
      setActionNotes("");
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed.");
    } finally {
      setSubmittingAction(false);
    }
  };

  const handleAssignRole = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedOrg || !selectedMember) return;
    setSubmittingAction(true);
    setError("");
    try {
      const headers = getAuthHeaders({ "Content-Type": "application/json" });
      const res = await fetch(`${apiBase}/api/organizations/${selectedOrg.id}/members/${selectedMember.id}/assign-role`, {
        method: "POST",
        headers,
        credentials: "include",
        body: JSON.stringify({ role: newRole }),
      });
      if (!res.ok) {
        const body: unknown = await res.json().catch(() => null);
        const detail =
          typeof body === "object" && body !== null && "detail" in body
            ? String((body as { detail: unknown }).detail)
            : "Failed to update role.";
        throw new Error(detail);
      }
      setSuccessMessage(`Role '${newRole}' assigned to ${selectedMember.full_name}.`);
      setSelectedMember(null);
      await handleOpenMembers(selectedOrg);
      await fetchAuditLogs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Role assignment failed.");
    } finally {
      setSubmittingAction(false);
    }
  };

  if (!currentUser) {
    return (
      <div className="page-container admin-portal">
        <div className="empty-state-box">
          <h2>Authentication Required</h2>
          <p>Please log in with an authorized Platform Administrator credential.</p>
        </div>
      </div>
    );
  }

  if (!isPlatformAdmin) {
    return (
      <div className="page-container admin-portal">
        <section className="page-heading">
          <div>
            <div className="eyebrow">ACCESS RESTRICTED</div>
            <h1>Platform Administration</h1>
            <p>You do not have administrative clearance to access the Platform Admin Console.</p>
          </div>
        </section>
        <div className="admin-card" style={{ borderColor: "#FECACA", background: "#FFF5F5" }}>
          <h3 style={{ color: "var(--color-danger)", marginTop: 0 }}>403 Forbidden: Clearance Denied</h3>
          <p style={{ color: "var(--color-text-secondary)", fontSize: "14px", lineHeight: "1.6" }}>
            The Platform Admin Portal is restricted to verified state agency and platform administrators.
            Your current assigned role is <strong>{currentUser.role}</strong>. If you require operational administrative privileges, please contact your commanding coordinator or run the secure administrative provisioning tool.
          </p>
        </div>
      </div>
    );
  }

  // Calculate statistics
  const pendingCount = organizations.filter((o) => o.status === "Pending").length;
  const verifiedCount = organizations.filter((o) => o.status === "Verified").length;
  const suspendedCount = organizations.filter((o) => o.status === "Suspended").length;
  const rejectedCount = organizations.filter((o) => o.status === "Rejected").length;

  const filteredOrgs = organizations.filter((o) => {
    if (statusFilter === "ALL") return true;
    return o.status === statusFilter;
  });

  return (
    <div className="page-container admin-portal">
      <section className="page-heading">
        <div>
          <div className="eyebrow">PLATFORM GOVERNANCE &amp; VERIFICATION</div>
          <h1>Platform Administration</h1>
          <p>
            Verify emergency response organizations, audit cross-team operations, and supervise state relief network participants.
          </p>
        </div>
        <div className="updated-label">
          <button
            type="button"
            className="refresh-button"
            onClick={() => void loadData()}
            disabled={loading || !isOnline}
          >
            ↻ <span>{loading ? "Refreshing..." : "Refresh Console"}</span>
          </button>
        </div>
      </section>

      {error && (
        <div className="error-banner" role="alert">
          <strong>⚠ Error:</strong> {error}
        </div>
      )}

      {successMessage && (
        <div
          className="error-banner"
          style={{ background: "#E8F8F3", borderColor: "rgba(13, 148, 106, 0.3)", color: "var(--color-success)" }}
          role="status"
        >
          <strong>✓ Success:</strong> {successMessage}
        </div>
      )}

      {/* Statistics Strip */}
      <div className="stat-grid">
        <div className="stat-card">
          <div className="stat-top">
            <span>PENDING APPLICATIONS</span>
            <div className="stat-icon orange">⏳</div>
          </div>
          <div className="stat-value">{pendingCount}</div>
          <div className="stat-subtext">Awaiting verification review</div>
        </div>

        <div className="stat-card">
          <div className="stat-top">
            <span>VERIFIED AGENCIES</span>
            <div className="stat-icon green">✓</div>
          </div>
          <div className="stat-value">{verifiedCount}</div>
          <div className="stat-subtext">Authorized for emergency dispatch</div>
        </div>

        <div className="stat-card">
          <div className="stat-top">
            <span>SUSPENDED</span>
            <div className="stat-icon red">⏸</div>
          </div>
          <div className="stat-value">{suspendedCount}</div>
          <div className="stat-subtext">Operations halted pending compliance</div>
        </div>

        <div className="stat-card">
          <div className="stat-top">
            <span>REJECTED</span>
            <div className="stat-icon blue">✕</div>
          </div>
          <div className="stat-value">{rejectedCount}</div>
          <div className="stat-subtext">Declined applications</div>
        </div>

        <div className="stat-card">
          <div className="stat-top">
            <span>AUDIT EVENTS</span>
            <div className="stat-icon blue">📋</div>
          </div>
          <div className="stat-value">{auditLogs.length}</div>
          <div className="stat-subtext">Immutable log entries recorded</div>
        </div>
      </div>

      {/* Tabs */}
      <div className="admin-nav-tabs">
        <button
          type="button"
          className={`admin-tab-btn ${activeTab === "organizations" ? "active" : ""}`}
          onClick={() => setActiveTab("organizations")}
        >
          <span>🏢 Organizations &amp; Agencies</span>
          <span className="admin-tab-badge">{organizations.length}</span>
        </button>
        <button
          type="button"
          className={`admin-tab-btn ${activeTab === "audit" ? "active" : ""}`}
          onClick={() => setActiveTab("audit")}
        >
          <span>📋 Administrative Audit Log</span>
          <span className="admin-tab-badge">{auditLogs.length}</span>
        </button>
      </div>

      {activeTab === "organizations" && (
        <div className="admin-card">
          <div className="admin-card-header">
            <h2>Organization Applications &amp; Registries</h2>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
              {(["ALL", "Pending", "Verified", "Suspended", "Rejected"] as const).map((filter) => (
                <button
                  key={filter}
                  type="button"
                  className={`admin-action-btn ${statusFilter === filter ? "primary" : "outline"}`}
                  onClick={() => setStatusFilter(filter)}
                >
                  {filter}
                </button>
              ))}
            </div>
          </div>

          {loading ? (
            <div className="empty-state-box">
              <span className="spinner" />
              <p>Loading organizations...</p>
            </div>
          ) : filteredOrgs.length === 0 ? (
            <div className="empty-state-box">
              <p>No organizations found matching status "{statusFilter}".</p>
            </div>
          ) : (
            <div style={{ overflowX: "auto" }}>
              <table className="admin-table">
                <thead>
                  <tr>
                    <th>Code</th>
                    <th>Name</th>
                    <th>Type</th>
                    <th>Status</th>
                    <th>Created</th>
                    <th style={{ textAlign: "right" }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredOrgs.map((org) => (
                    <tr key={org.id}>
                      <td>
                        <strong>{org.code}</strong>
                      </td>
                      <td>
                        <div>
                          <strong>{org.name}</strong>
                          {org.description && (
                            <div style={{ fontSize: "12px", color: "var(--color-text-secondary)", marginTop: "2px" }}>
                              {org.description.slice(0, 75)}
                              {org.description.length > 75 ? "..." : ""}
                            </div>
                          )}
                        </div>
                      </td>
                      <td>{org.org_type}</td>
                      <td>
                        <span className={`org-status-pill ${org.status.toLowerCase().replace(" ", "-")}`}>
                          {org.status}
                        </span>
                      </td>
                      <td style={{ fontSize: "12px", color: "var(--color-text-secondary)" }}>
                        {new Date(org.created_at).toLocaleDateString()}
                      </td>
                      <td style={{ textAlign: "right" }}>
                        <div style={{ display: "inline-flex", gap: "6px" }}>
                          <button
                            type="button"
                            className="admin-action-btn outline"
                            onClick={() => void handleOpenDetail(org)}
                          >
                            Review
                          </button>
                          <button
                            type="button"
                            className="admin-action-btn outline"
                            onClick={() => void handleOpenMembers(org)}
                          >
                            Members
                          </button>
                          {org.status === "Pending" && (
                            <>
                              <button
                                type="button"
                                className="admin-action-btn success"
                                onClick={() => {
                                  setSelectedOrg(org);
                                  setModalMode("verify");
                                }}
                              >
                                Approve
                              </button>
                              <button
                                type="button"
                                className="admin-action-btn danger"
                                onClick={() => {
                                  setSelectedOrg(org);
                                  setModalMode("reject");
                                }}
                              >
                                Reject
                              </button>
                            </>
                          )}
                          {org.status === "Verified" && (
                            <button
                              type="button"
                              className="admin-action-btn warning"
                              onClick={() => {
                                setSelectedOrg(org);
                                setModalMode("suspend");
                              }}
                            >
                              Suspend
                            </button>
                          )}
                          {org.status === "Suspended" && (
                            <button
                              type="button"
                              className="admin-action-btn success"
                              onClick={() => {
                                setSelectedOrg(org);
                                setModalMode("reactivate");
                              }}
                            >
                              Reactivate
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {activeTab === "audit" && (
        <div className="admin-card">
          <div className="admin-card-header">
            <h2>Administrative Audit History</h2>
            <span style={{ fontSize: "12.5px", color: "var(--color-text-secondary)" }}>
              Append-only tamper-evident logs for organization verification, role changes, and cross-team actions.
            </span>
          </div>

          {loading ? (
            <div className="empty-state-box">
              <span className="spinner" />
              <p>Loading audit trail...</p>
            </div>
          ) : auditLogs.length === 0 ? (
            <div className="empty-state-box">
              <p>No audit events recorded yet.</p>
            </div>
          ) : (
            <div style={{ overflowX: "auto" }}>
              <table className="admin-table">
                <thead>
                  <tr>
                    <th>Timestamp</th>
                    <th>Action</th>
                    <th>Actor</th>
                    <th>Target Org</th>
                    <th>Outcome</th>
                    <th>Details</th>
                  </tr>
                </thead>
                <tbody>
                  {auditLogs.map((log) => (
                    <tr key={log.id}>
                      <td style={{ fontSize: "11.5px", whiteSpace: "nowrap", color: "var(--color-text-secondary)" }}>
                        {new Date(log.created_at).toLocaleString()}
                      </td>
                      <td>
                        <strong>{log.action}</strong>
                      </td>
                      <td>
                        <div>
                          <strong>{log.actor_name}</strong>
                          <div style={{ fontSize: "11px", color: "var(--color-text-secondary)" }}>
                            {log.actor_role} {log.actor_org_name ? `• ${log.actor_org_name}` : ""}
                          </div>
                        </div>
                      </td>
                      <td>{log.target_org_name || (log.entity_type === "organizations" ? `#${log.entity_id}` : "-")}</td>
                      <td>
                        <span
                          style={{
                            fontSize: "11px",
                            fontWeight: 700,
                            padding: "2px 8px",
                            borderRadius: "4px",
                            background: log.outcome === "SUCCESS" ? "#E8F8F3" : "#FDF2F2",
                            color: log.outcome === "SUCCESS" ? "var(--color-success)" : "var(--color-danger)",
                          }}
                        >
                          {log.outcome}
                        </span>
                      </td>
                      <td style={{ fontSize: "12px", fontFamily: "monospace", maxWidth: "250px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {log.details_json}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Review / Action Modal */}
      {modalMode && selectedOrg && (
        <div className="modal-backdrop" role="dialog" aria-modal="true">
          <div className="admin-modal">
            <div className="admin-modal-header">
              <h3>
                {modalMode === "view" && `Organization Details: ${selectedOrg.name}`}
                {modalMode === "verify" && `Approve Application: ${selectedOrg.name}`}
                {modalMode === "reject" && `Reject Application: ${selectedOrg.name}`}
                {modalMode === "suspend" && `Suspend Organization: ${selectedOrg.name}`}
                {modalMode === "reactivate" && `Reactivate Organization: ${selectedOrg.name}`}
                {modalMode === "members" && `Members & Personnel: ${selectedOrg.name}`}
              </h3>
              <button
                type="button"
                className="modal-close-btn"
                onClick={() => {
                  setModalMode(null);
                  setSelectedOrg(null);
                  setSelectedMember(null);
                }}
              >
                ✕
              </button>
            </div>

            <div className="admin-modal-body">
              {modalMode === "view" && (
                <>
                  <div className="detail-grid">
                    <div className="detail-item">
                      <span className="detail-label">Code</span>
                      <span className="detail-value">{selectedOrg.code}</span>
                    </div>
                    <div className="detail-item">
                      <span className="detail-label">Status</span>
                      <span className="detail-value">
                        <span className={`org-status-pill ${selectedOrg.status.toLowerCase().replace(" ", "-")}`}>
                          {selectedOrg.status}
                        </span>
                      </span>
                    </div>
                    <div className="detail-item">
                      <span className="detail-label">Organization Type</span>
                      <span className="detail-value">{selectedOrg.org_type}</span>
                    </div>
                    <div className="detail-item">
                      <span className="detail-label">Registered At</span>
                      <span className="detail-value">{new Date(selectedOrg.created_at).toLocaleString()}</span>
                    </div>
                    <div className="detail-item">
                      <span className="detail-label">Enrolled Members</span>
                      <span className="detail-value">{selectedOrg.members_count ?? "—"}</span>
                    </div>
                    <div className="detail-item">
                      <span className="detail-label">Registered Inventory Units</span>
                      <span className="detail-value">{selectedOrg.total_resource_units ?? "—"}</span>
                    </div>
                  </div>

                  <div className="admin-form-group">
                    <label>Description &amp; Purpose</label>
                    <p style={{ margin: 0, fontSize: "13.5px", color: "var(--color-text-body)", lineHeight: "1.5" }}>
                      {selectedOrg.description || "No description provided."}
                    </p>
                  </div>

                  {selectedOrg.verification_notes && (
                    <div className="admin-form-group">
                      <label>Latest Verification Notes</label>
                      <div className="history-notes">{selectedOrg.verification_notes}</div>
                    </div>
                  )}

                  {selectedOrg.verification_history && selectedOrg.verification_history.length > 0 && (
                    <div className="admin-form-group">
                      <label>Verification History</label>
                      <div className="history-timeline">
                        {selectedOrg.verification_history.map((item) => (
                          <div key={item.id} className="history-item">
                            <span className="history-action">{item.action}</span>
                            <span className="history-meta">
                              {new Date(item.created_at).toLocaleString()} {item.reviewer_name ? `by ${item.reviewer_name}` : ""}
                            </span>
                            {item.notes && <div className="history-notes">{item.notes}</div>}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}

              {(modalMode === "verify" || modalMode === "reject" || modalMode === "suspend" || modalMode === "reactivate") && (
                <>
                  <p style={{ margin: 0, fontSize: "14px", color: "var(--color-text-body)" }}>
                    {modalMode === "verify" && "Approving this organization will mark it as Verified and permit its dispatchers to command resources and join cross-team relief operations."}
                    {modalMode === "reject" && "Rejecting this application will decline verification and prevent operational dispatch privileges. Please document the reason below."}
                    {modalMode === "suspend" && "Suspending this organization will halt its resource allocations and cross-team sharing until compliance is reinstated."}
                    {modalMode === "reactivate" && "Reactivating this organization restores its verified operational status and inventory dispatch privileges."}
                  </p>

                  <div className="admin-form-group">
                    <label htmlFor="action-notes">
                      {modalMode === "reject" ? "Reason for Rejection *" : "Administrative Audit Notes"}
                    </label>
                    <textarea
                      id="action-notes"
                      rows={3}
                      placeholder={modalMode === "reject" ? "Specify reason for declining application..." : "Enter verification or compliance notes..."}
                      value={actionNotes}
                      onChange={(e) => setActionNotes(e.target.value)}
                      required={modalMode === "reject"}
                    />
                  </div>
                </>
              )}

              {modalMode === "members" && (
                <div>
                  {loadingMembers ? (
                    <div className="empty-state-box">
                      <span className="spinner" />
                      <p>Loading members...</p>
                    </div>
                  ) : orgMembers.length === 0 ? (
                    <div className="empty-state-box">
                      <p>No members registered in this organization yet.</p>
                    </div>
                  ) : (
                    <>
                      <table className="admin-table">
                        <thead>
                          <tr>
                            <th>Name</th>
                            <th>Email</th>
                            <th>Role</th>
                            <th style={{ textAlign: "right" }}>Action</th>
                          </tr>
                        </thead>
                        <tbody>
                          {orgMembers.map((m) => (
                            <tr key={m.id}>
                              <td>
                                <strong>{m.full_name}</strong>
                              </td>
                              <td style={{ fontSize: "12px", color: "var(--color-text-secondary)" }}>{m.email}</td>
                              <td>
                                <span className="admin-tab-badge" style={{ background: "var(--color-selected-bg)", color: "var(--color-primary)" }}>
                                  {m.role}
                                </span>
                              </td>
                              <td style={{ textAlign: "right" }}>
                                <button
                                  type="button"
                                  className="admin-action-btn outline"
                                  onClick={() => {
                                    setSelectedMember(m);
                                    setNewRole(m.role);
                                  }}
                                >
                                  Modify Role
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>

                      {selectedMember && (
                        <form onSubmit={handleAssignRole} style={{ marginTop: "20px", padding: "16px", background: "var(--color-bg)", borderRadius: "8px" }}>
                          <h4 style={{ margin: "0 0 12px", fontSize: "14px", color: "var(--color-text-main)" }}>
                            Change Role for {selectedMember.full_name}
                          </h4>
                          <div style={{ display: "flex", gap: "10px", alignItems: "center" }}>
                            <select
                              value={newRole}
                              onChange={(e) => setNewRole(e.target.value)}
                              style={{ flex: 1, padding: "8px 12px", borderRadius: "6px", border: "1px solid var(--color-border)" }}
                            >
                              <option value="Organization Administrator">Organization Administrator</option>
                              <option value="Dispatcher">Dispatcher</option>
                              <option value="Field Responder">Field Responder</option>
                              <option value="Volunteer">Volunteer</option>
                            </select>
                            <button
                              type="submit"
                              className="admin-action-btn primary"
                              disabled={submittingAction}
                            >
                              {submittingAction ? "Saving..." : "Update Role"}
                            </button>
                            <button
                              type="button"
                              className="admin-action-btn outline"
                              onClick={() => setSelectedMember(null)}
                            >
                              Cancel
                            </button>
                          </div>
                        </form>
                      )}
                    </>
                  )}
                </div>
              )}
            </div>

            <div className="admin-modal-footer">
              {modalMode === "view" && (
                <>
                  {selectedOrg.status === "Pending" && (
                    <>
                      <button
                        type="button"
                        className="admin-action-btn success"
                        onClick={() => setModalMode("verify")}
                      >
                        Approve Organization
                      </button>
                      <button
                        type="button"
                        className="admin-action-btn danger"
                        onClick={() => setModalMode("reject")}
                      >
                        Reject
                      </button>
                    </>
                  )}
                  {selectedOrg.status === "Verified" && (
                    <button
                      type="button"
                      className="admin-action-btn warning"
                      onClick={() => setModalMode("suspend")}
                    >
                      Suspend Organization
                    </button>
                  )}
                  {selectedOrg.status === "Suspended" && (
                    <button
                      type="button"
                      className="admin-action-btn success"
                      onClick={() => setModalMode("reactivate")}
                    >
                      Reactivate Organization
                    </button>
                  )}
                  <button
                    type="button"
                    className="admin-action-btn outline"
                    onClick={() => {
                      setModalMode(null);
                      setSelectedOrg(null);
                    }}
                  >
                    Close
                  </button>
                </>
              )}

              {(modalMode === "verify" || modalMode === "reject" || modalMode === "suspend" || modalMode === "reactivate") && (
                <>
                  <button
                    type="button"
                    className="admin-action-btn outline"
                    onClick={() => setModalMode("view")}
                    disabled={submittingAction}
                  >
                    Back
                  </button>
                  <button
                    type="button"
                    className={`admin-action-btn ${modalMode === "reject" ? "danger" : modalMode === "suspend" ? "warning" : "success"}`}
                    onClick={() => void handleExecuteOrgAction()}
                    disabled={submittingAction || (modalMode === "reject" && !actionNotes.trim())}
                  >
                    {submittingAction
                      ? "Processing..."
                      : modalMode === "verify"
                      ? "Confirm Approval"
                      : modalMode === "reject"
                      ? "Confirm Rejection"
                      : modalMode === "suspend"
                      ? "Confirm Suspension"
                      : "Confirm Reactivation"}
                  </button>
                </>
              )}

              {modalMode === "members" && (
                <button
                  type="button"
                  className="admin-action-btn outline"
                  onClick={() => {
                    setModalMode(null);
                    setSelectedOrg(null);
                    setSelectedMember(null);
                  }}
                >
                  Close
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
