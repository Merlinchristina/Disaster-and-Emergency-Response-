/**
 * IndexedDB storage engine for offline disaster incident drafts.
 * Uses native IndexedDB to avoid external dependencies.
 */

export type DraftStatus = 'Pending' | 'Syncing' | 'Synced' | 'Failed';

export interface OfflineIncidentDraft {
  /** Client-generated idempotency key (UUIDv4) */
  client_idempotency_key: string;
  title: string;
  disaster_type: string;
  location: string;
  severity: string;
  description: string;
  latitude: number | null;
  longitude: number | null;
  created_at: string;
  status: DraftStatus;
  error_message?: string;
  synced_id?: number;
  synced_at?: string;
  attempts: number;
}

const DB_NAME = 'resqcommand_offline_db';
const DB_VERSION = 1;
const STORE_NAME = 'incident_drafts';

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    if (typeof window === 'undefined' || !window.indexedDB) {
      reject(new Error('IndexedDB is not supported in this environment.'));
      return;
    }

    const request = window.indexedDB.open(DB_NAME, DB_VERSION);

    request.onupgradeneeded = (event) => {
      const db = (event.target as IDBOpenDBRequest).result;
      if (!db.objectStoreNames.contains(STORE_NAME)) {
        const store = db.createObjectStore(STORE_NAME, {
          keyPath: 'client_idempotency_key',
        });
        store.createIndex('status', 'status', { unique: false });
        store.createIndex('created_at', 'created_at', { unique: false });
      }
    };

    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error('Failed to open IndexedDB.'));
  });
}

export async function saveDraft(
  draft: Omit<OfflineIncidentDraft, 'status' | 'attempts' | 'created_at'> & {
    status?: DraftStatus;
    attempts?: number;
    created_at?: string;
  }
): Promise<OfflineIncidentDraft> {
  const db = await openDatabase();
  const record: OfflineIncidentDraft = {
    ...draft,
    status: draft.status ?? 'Pending',
    attempts: draft.attempts ?? 0,
    created_at: draft.created_at ?? new Date().toISOString(),
  };

  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readwrite');
    const store = tx.objectStore(STORE_NAME);
    const request = store.put(record);

    request.onsuccess = () => resolve(record);
    request.onerror = () => reject(request.error ?? new Error('Failed to save draft.'));
    tx.oncomplete = () => db.close();
  });
}

export async function getAllDrafts(): Promise<OfflineIncidentDraft[]> {
  const db = await openDatabase();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readonly');
    const store = tx.objectStore(STORE_NAME);
    const request = store.getAll();

    request.onsuccess = () => {
      const results = (request.result as OfflineIncidentDraft[]) || [];
      // Sort newest created first
      results.sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime());
      resolve(results);
    };
    request.onerror = () => reject(request.error ?? new Error('Failed to load drafts.'));
    tx.oncomplete = () => db.close();
  });
}

export async function updateDraftStatus(
  client_idempotency_key: string,
  updates: Partial<OfflineIncidentDraft>
): Promise<OfflineIncidentDraft | null> {
  const db = await openDatabase();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readwrite');
    const store = tx.objectStore(STORE_NAME);
    const getReq = store.get(client_idempotency_key);

    getReq.onsuccess = () => {
      const existing = getReq.result as OfflineIncidentDraft | undefined;
      if (!existing) {
        resolve(null);
        return;
      }
      const updated: OfflineIncidentDraft = {
        ...existing,
        ...updates,
      };
      const putReq = store.put(updated);
      putReq.onsuccess = () => resolve(updated);
      putReq.onerror = () => reject(putReq.error ?? new Error('Failed to update draft.'));
    };

    getReq.onerror = () => reject(getReq.error ?? new Error('Failed to retrieve draft for update.'));
    tx.oncomplete = () => db.close();
  });
}

export async function deleteDraft(client_idempotency_key: string): Promise<void> {
  const db = await openDatabase();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readwrite');
    const store = tx.objectStore(STORE_NAME);
    const request = store.delete(client_idempotency_key);

    request.onsuccess = () => resolve();
    request.onerror = () => reject(request.error ?? new Error('Failed to delete draft.'));
    tx.oncomplete = () => db.close();
  });
}

export async function clearSyncedDrafts(): Promise<number> {
  const drafts = await getAllDrafts();
  const synced = drafts.filter((d) => d.status === 'Synced');
  for (const item of synced) {
    await deleteDraft(item.client_idempotency_key);
  }
  return synced.length;
}
