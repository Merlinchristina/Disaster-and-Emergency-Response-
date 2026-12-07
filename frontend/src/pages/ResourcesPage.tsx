import React from "react";
import type { FormEvent } from "react";
import type { Resource, ResourceStatus } from "../types";

const RESOURCE_STATUSES: ResourceStatus[] = [
  "Available",
  "Dispatched",
  "Maintenance",
];

interface ResourcesPageProps {
  resources: Resource[];
  loading: boolean;
  error: string;
  isOnline: boolean;
  resourceName: string;
  setResourceName: (val: string) => void;
  resourceType: string;
  setResourceType: (val: string) => void;
  resourceLocation: string;
  setResourceLocation: (val: string) => void;
  resourceQuantity: string;
  setResourceQuantity: (val: string) => void;
  resourceSaving: boolean;
  resourceMessage: string;
  resourceMessageType: "success" | "error";
  resourceUpdatingId: number | null;
  resourceStatusMessage: string;
  resourceStatusMessageType: "success" | "error";
  onResourceSubmit: (e: FormEvent<HTMLFormElement>) => Promise<void>;
  onResourceStatusChange: (resource: Resource, status: ResourceStatus) => Promise<void>;
}

export const ResourcesPage: React.FC<ResourcesPageProps> = ({
  resources,
  loading,
  error,
  isOnline,
  resourceName,
  setResourceName,
  resourceType,
  setResourceType,
  resourceLocation,
  setResourceLocation,
  resourceQuantity,
  setResourceQuantity,
  resourceSaving,
  resourceMessage,
  resourceMessageType,
  resourceUpdatingId,
  resourceStatusMessage,
  resourceStatusMessageType,
  onResourceSubmit,
  onResourceStatusChange,
}) => {
  return (
    <div className="page-container resources-page">
      <section className="page-heading">
        <div>
          <div className="eyebrow">ASSET INVENTORY</div>
          <h1>Resource Management &amp; Availability</h1>
          <p>
            Track ambulances, rescue teams, fire engines, and medical supplies deployed across Tamil Nadu.
          </p>
        </div>
      </section>

      {/* Resource Registration Form */}
      <section className="content-panel resource-form-panel">
        <div className="panel-heading">
          <div>
            <h2>Register Emergency Resource</h2>
            <p>Add an ambulance, fire truck, response team, or relief supplies to the state fleet.</p>
          </div>
        </div>

        <form onSubmit={onResourceSubmit} className="resource-form">
          <label htmlFor="resource-name">
            Resource name
            <input
              id="resource-name"
              required
              minLength={2}
              maxLength={100}
              value={resourceName}
              onChange={(event) => setResourceName(event.target.value)}
              placeholder="e.g. Chennai Ambulance 02"
              disabled={!isOnline}
            />
          </label>
          <label htmlFor="resource-type">
            Resource type
            <select
              id="resource-type"
              value={resourceType}
              onChange={(event) => setResourceType(event.target.value)}
              disabled={!isOnline}
            >
              <option>Ambulance</option>
              <option>Fire Truck</option>
              <option>Rescue Team</option>
              <option>Medical Team</option>
              <option>Relief Supplies</option>
              <option>Other</option>
            </select>
          </label>
          <label htmlFor="resource-location">
            Location
            <input
              id="resource-location"
              required
              minLength={2}
              maxLength={200}
              value={resourceLocation}
              onChange={(event) => setResourceLocation(event.target.value)}
              placeholder="e.g. Chennai"
              disabled={!isOnline}
            />
          </label>
          <label htmlFor="resource-quantity">
            Quantity
            <input
              id="resource-quantity"
              required
              type="number"
              min="1"
              max="10000"
              step="1"
              value={resourceQuantity}
              onChange={(event) => setResourceQuantity(event.target.value)}
              disabled={!isOnline}
            />
          </label>
          <button type="submit" disabled={resourceSaving || !isOnline}>
            {resourceSaving ? "Registering..." : isOnline ? "Register Resource" : "Registration Disabled Offline"}
          </button>
          {resourceMessage && (
            <p
              className={`form-message ${resourceMessageType}`}
              role={resourceMessageType === "error" ? "alert" : "status"}
            >
              {resourceMessage}
            </p>
          )}
        </form>

        <div className="panel-heading inventory-heading">
          <div>
            <h2>Emergency Resource Inventory</h2>
            <p>Live inventory quantities, allocation counts, and operational readiness.</p>
          </div>
          <span className="record-count">{resources.length} RECORDS</span>
        </div>

        {resourceStatusMessage && (
          <p
            className={`table-message ${resourceStatusMessageType}`}
            role={resourceStatusMessageType === "error" ? "alert" : "status"}
          >
            {resourceStatusMessage}
          </p>
        )}

        <div className="table-scroll">
          <table className="incident-table">
            <thead>
              <tr>
                <th>RESOURCE</th>
                <th>ORGANIZATION</th>
                <th>TYPE</th>
                <th>LOCATION</th>
                <th>TOTAL QUANTITY</th>
                <th>AVAILABLE UNITS</th>
                <th>STATUS</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={7} className="empty-state">
                    Loading resource inventory...
                  </td>
                </tr>
              ) : resources.length === 0 ? (
                <tr>
                  <td colSpan={7} className="empty-state">
                    No resources registered yet.
                  </td>
                </tr>
              ) : (
                resources.map((resource) => (
                  <tr key={resource.id}>
                    <td>
                      <strong>{resource.name}</strong>
                    </td>
                    <td>
                      <span className="org-badge" title={resource.organization_name ?? "Tamil Nadu Disaster Response Force"}>
                        {resource.organization_code ?? "TNDRF"}
                      </span>
                    </td>
                    <td>{resource.resource_type}</td>
                    <td>{resource.location}</td>
                    <td>{resource.quantity}</td>
                    <td>
                      <span className="available-quantity-badge">
                        {resource.available_quantity} available ({resource.allocated_quantity} reserved)
                      </span>
                    </td>
                    <td>
                      <select
                        className={`status-select ${resource.status.toLowerCase()}`}
                        aria-label={`Status for ${resource.name}`}
                        value={resource.status}
                        disabled={resourceUpdatingId !== null || !isOnline}
                        onChange={(event) =>
                          void onResourceStatusChange(
                            resource,
                            event.target.value as ResourceStatus
                          )
                        }
                      >
                        {RESOURCE_STATUSES.map((status) => (
                          <option key={status}>{status}</option>
                        ))}
                      </select>
                      {resourceUpdatingId === resource.id && (
                        <small className="update-progress">Updating...</small>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        <div className="panel-footer">
          <span>Showing {resources.length} resource records</span>
          <span>
            <i className={`status-dot ${error ? "offline" : ""}`} />{" "}
            {error ? "Backend connection unavailable" : "Data synced with backend"}
          </span>
        </div>
      </section>
    </div>
  );
};
