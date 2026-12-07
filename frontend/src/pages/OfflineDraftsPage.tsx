import React from "react";
import { OfflineDraftsSection } from "../components/OfflineDraftsSection";
import type { OfflineIncidentDraft } from "../offlineStorage";

interface OfflineDraftsPageProps {
  offlineDrafts: OfflineIncidentDraft[];
  syncingDrafts: boolean;
  syncFeedback: string;
  isOnline: boolean;
  onSyncAllDrafts: () => void;
  onClearSynced: () => void;
  onSyncSingleDraft: (draft: OfflineIncidentDraft) => void;
  onDeleteDraft: (key: string) => void;
}

export const OfflineDraftsPage: React.FC<OfflineDraftsPageProps> = ({
  offlineDrafts,
  syncingDrafts,
  syncFeedback,
  isOnline,
  onSyncAllDrafts,
  onClearSynced,
  onSyncSingleDraft,
  onDeleteDraft,
}) => {
  return (
    <div className="page-container offline-drafts-page">
      <section className="page-heading">
        <div>
          <div className="eyebrow">RESILIENCE &amp; FIELD SYNC</div>
          <h1>Offline Field Incident Drafts</h1>
          <p>
            Field reports stored locally in browser IndexedDB during network degradation. Synchronize safely with the backend when connectivity returns.
          </p>
        </div>
      </section>

      {/* Dedicated Offline Drafts Section */}
      <OfflineDraftsSection
        offlineDrafts={offlineDrafts}
        syncingDrafts={syncingDrafts}
        syncFeedback={syncFeedback}
        isOnline={isOnline}
        onSyncAllDrafts={onSyncAllDrafts}
        onClearSynced={onClearSynced}
        onSyncSingleDraft={onSyncSingleDraft}
        onDeleteDraft={onDeleteDraft}
      />
    </div>
  );
};
