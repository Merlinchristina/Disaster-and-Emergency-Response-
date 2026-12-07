import React from "react";
import type { OfflineIncidentDraft } from "../offlineStorage";

interface OfflineDraftsSectionProps {
  offlineDrafts: OfflineIncidentDraft[];
  syncingDrafts: boolean;
  syncFeedback: string;
  isOnline: boolean;
  onSyncAllDrafts: () => void;
  onClearSynced: () => void;
  onSyncSingleDraft: (draft: OfflineIncidentDraft) => void;
  onDeleteDraft: (key: string) => void;
}

export const OfflineDraftsSection: React.FC<OfflineDraftsSectionProps> = ({
  offlineDrafts,
  syncingDrafts,
  syncFeedback,
  isOnline,
  onSyncAllDrafts,
  onClearSynced,
  onSyncSingleDraft,
  onDeleteDraft,
}) => {
  const pendingOrFailedCount = offlineDrafts.filter(
    (d) => d.status === "Pending" || d.status === "Failed"
  ).length;
  const syncedCount = offlineDrafts.filter((d) => d.status === "Synced").length;

  return (
    <section className="content-panel offline-drafts-panel" id="offline-drafts">
      <div className="panel-heading offline-drafts-header">
        <div className="offline-heading-text">
          <h2>Offline Field Incident Drafts</h2>
          <p>
            Stored securely in local IndexedDB. Drafts persist across page reloads and browser restarts.
            Synchronize to server when connectivity is restored.
          </p>
        </div>
        <div className="draft-actions">
          <button
            type="button"
            className="dispatch-action secondary"
            onClick={onClearSynced}
            disabled={syncedCount === 0}
            title={syncedCount > 0 ? "Remove completed syncs from local storage" : "No synced drafts to clear"}
          >
            Clear Synced ({syncedCount})
          </button>
          <button
            type="button"
            className="dispatch-action"
            onClick={onSyncAllDrafts}
            disabled={syncingDrafts || !isOnline || pendingOrFailedCount === 0}
            title={
              !isOnline
                ? "Network connection required to sync"
                : pendingOrFailedCount === 0
                  ? "No drafts require sync"
                  : "Sync all pending drafts to server"
            }
          >
            {syncingDrafts ? "Synchronizing..." : `Sync Pending to Server (${pendingOrFailedCount})`}
          </button>
        </div>
      </div>

      {syncFeedback && (
        <p className="drafts-sync-feedback" role="status">
          {syncFeedback}
        </p>
      )}

      <div className="table-scroll">
        <table className="incident-table offline-drafts-table">
          <thead>
            <tr>
              <th>INCIDENT TITLE</th>
              <th>TYPE</th>
              <th>LOCATION</th>
              <th>SEVERITY</th>
              <th>DRAFT CREATED</th>
              <th>SYNC STATUS</th>
              <th>ACTIONS</th>
            </tr>
          </thead>
          <tbody>
            {offlineDrafts.length === 0 ? (
              <tr>
                <td colSpan={7} className="empty-state">
                  No offline drafts stored. Field reports submitted while offline will appear here.
                </td>
              </tr>
            ) : (
              offlineDrafts.map((draft) => (
                <tr key={draft.client_idempotency_key}>
                  <td>
                    <strong>{draft.title}</strong>
                    {draft.error_message && (
                      <small className="draft-error-text">
                        Error: {draft.error_message} (attempt #{draft.attempts})
                      </small>
                    )}
                    {draft.synced_id && (
                      <small className="draft-synced-text">
                        Assigned ID: #{draft.synced_id}
                      </small>
                    )}
                  </td>
                  <td>{draft.disaster_type}</td>
                  <td>{draft.location}</td>
                  <td>
                    <span className={`severity-badge ${draft.severity.toLowerCase()}`}>
                      {draft.severity}
                    </span>
                  </td>
                  <td>{new Date(draft.created_at).toLocaleTimeString()}</td>
                  <td>
                    <span className={`draft-status-pill status-${draft.status.toLowerCase()}`}>
                      {draft.status === "Syncing" && <i className="draft-spin" />}
                      {draft.status}
                    </span>
                  </td>
                  <td>
                    <div className="draft-row-actions">
                      {(draft.status === "Pending" || draft.status === "Failed") && (
                        <button
                          type="button"
                          className="draft-action-btn sync"
                          onClick={() => void onSyncSingleDraft(draft)}
                          disabled={syncingDrafts || !isOnline}
                          title={
                            isOnline
                              ? "Sync this draft now"
                              : "Requires internet connectivity to sync"
                          }
                        >
                          Sync
                        </button>
                      )}
                      <button
                        type="button"
                        className="draft-action-btn delete"
                        onClick={() => void onDeleteDraft(draft.client_idempotency_key)}
                        disabled={draft.status === "Syncing"}
                        title="Remove draft from local storage"
                      >
                        Delete
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
};
