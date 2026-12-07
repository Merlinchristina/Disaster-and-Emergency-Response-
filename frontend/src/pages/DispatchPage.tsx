import React from "react";
import type {
  AllocationRun,
  AllocationRecommendation,
  DispatchAssignment,
  AssignmentStatus,
  Resource,
} from "../types";

const validAssignmentTransitions: Record<AssignmentStatus, AssignmentStatus[]> = {
  Confirmed: ["In Transit", "Cancelled"],
  "In Transit": ["Completed", "Cancelled"],
  Completed: [],
  Cancelled: [],
};

interface DispatchPageProps {
  allocationRun: AllocationRun | null;
  allocationRecommendations: AllocationRecommendation[];
  dispatchAssignments: DispatchAssignment[];
  resources: Resource[];
  selectedRecommendationIds: number[];
  allocationLoading: boolean;
  allocationConfirming: boolean;
  allocationError: string;
  allocationMessage: string;
  loading: boolean;
  isOnline: boolean;
  onOptimizeResources: () => Promise<void>;
  onConfirmRecommendations: () => Promise<void>;
  onToggleRecommendation: (rec: AllocationRecommendation) => void;
  onAssignmentStatusChange: (assignment: DispatchAssignment, status: AssignmentStatus) => Promise<void>;
}

export const DispatchPage: React.FC<DispatchPageProps> = ({
  allocationRun,
  allocationRecommendations,
  dispatchAssignments,
  resources,
  selectedRecommendationIds,
  allocationLoading,
  allocationConfirming,
  allocationError,
  allocationMessage,
  loading,
  isOnline,
  onOptimizeResources,
  onConfirmRecommendations,
  onToggleRecommendation,
  onAssignmentStatusChange,
}) => {
  const recommendedTotals = new Map<string, number>();
  for (const recommendation of allocationRecommendations) {
    const key = `${recommendation.incident_id}:${recommendation.resource_type}`;
    recommendedTotals.set(
      key,
      (recommendedTotals.get(key) ?? 0) + recommendation.quantity
    );
  }

  return (
    <div className="page-container dispatch-page">
      <section className="page-heading">
        <div>
          <div className="eyebrow">INTELLIGENT DISPATCH</div>
          <h1>Resource Allocation &amp; Emergency Dispatch</h1>
          <p>
            Run Genetic Algorithm (GA) multi-objective optimization, evaluate fairness, and execute atomic resource reservation.
          </p>
        </div>
        <button
          type="button"
          className="dispatch-action"
          onClick={onOptimizeResources}
          disabled={allocationLoading || !isOnline}
          title={
            isOnline
              ? "Run optimization"
              : "Dispatch optimization disabled while offline. Server connection required."
          }
        >
          {allocationLoading
            ? "Optimizing..."
            : isOnline
              ? "Run resource optimization"
              : "Optimization Offline (Disabled)"}
        </button>
      </section>

      <section className="content-panel dispatch-panel" id="dispatch">
        <div className="dispatch-content">
          {!isOnline && (
            <div className="dispatch-offline-warning" role="alert">
              <strong>DISPATCH SAFETY LOCKOUT:</strong> Offline mode is active. Existing
              recommendations, resource capacities, and routing are frozen and may be stale.
              Assignment confirmation and solver runs are disabled until network connectivity returns to
              prevent phantom dispatching and conflicting resource reservations.
            </div>
          )}

          {allocationError && (
            <p className="dispatch-message error" role="alert">
              {allocationError}
            </p>
          )}

          {allocationMessage && (
            <p className="dispatch-message success" role="status">
              {allocationMessage}
            </p>
          )}

          <p className="dispatch-assumption">
            Demand is an explicit planning assumption unless an operator
            supplies an override. Confirmed assignments reserve only the
            assigned quantity; they do not mark the whole resource record as
            dispatched. Travel cost is not calculated because validated
            routing data is unavailable.
          </p>

          {allocationRun ? (
            <>
              <div className="dispatch-run-meta">
                <strong>Run #{allocationRun.id}</strong>
                <span>{new Date(allocationRun.created_at).toLocaleString()}</span>
                <span>
                  Seed {allocationRun.random_seed} ·{" "}
                  {allocationRun.configuration.generations} generations ·
                  population {allocationRun.configuration.population_size}
                </span>
                <span>
                  Mutation {allocationRun.configuration.mutation_rate} ·
                  crossover {allocationRun.configuration.crossover_rate} ·
                  elites {allocationRun.configuration.elite_count} ·
                  tournament {allocationRun.configuration.tournament_size}
                </span>
              </div>

              <div className="dispatch-comparison">
                {(
                  [
                    ["Priority-first baseline", allocationRun.baseline.summary],
                    ["Genetic Algorithm", allocationRun.genetic_algorithm],
                  ] as const
                ).map(([label, summary]) => (
                  <article className="dispatch-metric-card" key={label}>
                    <h3>{label}</h3>
                    <dl>
                      <div>
                        <dt>Demand fulfilled</dt>
                        <dd>
                          {summary.allocated_units} / {summary.demand_units}{" "}
                          ({summary.demand_fulfillment_percent.toFixed(1)}%)
                        </dd>
                      </div>
                      <div>
                        <dt>High / critical fulfilled</dt>
                        <dd>
                          {summary.high_critical_allocated_units} /{" "}
                          {summary.high_critical_demand_units} (
                          {summary.high_critical_fulfillment_percent.toFixed(1)}%)
                        </dd>
                      </div>
                      <div>
                        <dt>Resource utilization</dt>
                        <dd>
                          {summary.resource_utilization_percent.toFixed(1)}%
                        </dd>
                      </div>
                      <div>
                        <dt>Execution time</dt>
                        <dd>{summary.execution_time_ms.toFixed(3)} ms</dd>
                      </div>
                    </dl>
                  </article>
                ))}
              </div>

              {/* Active Incidents and Demands */}
              <div className="dispatch-subsection">
                <h3>Active incidents and demand</h3>
                {allocationRun.input_snapshot.demand.length === 0 ? (
                  <p className="dispatch-empty">
                    There are no active incident demands in this run.
                  </p>
                ) : (
                  <div className="table-scroll">
                    <table className="incident-table">
                      <thead>
                        <tr>
                          <th>INCIDENT</th>
                          <th>SEVERITY</th>
                          <th>RESOURCE NEED</th>
                          <th>REQUESTED</th>
                          <th>GA RECOMMENDED</th>
                          <th>DEMAND BASIS</th>
                        </tr>
                      </thead>
                      <tbody>
                        {allocationRun.input_snapshot.demand.map((demand) => (
                          <tr key={`${demand.incident_id}-${demand.resource_type}`}>
                            <td>{demand.incident_title}</td>
                            <td>
                              <span
                                className={`severity-badge ${demand.severity.toLowerCase()}`}
                              >
                                {demand.severity}
                              </span>
                            </td>
                            <td>{demand.resource_type}</td>
                            <td>{demand.quantity}</td>
                            <td>
                              {recommendedTotals.get(
                                `${demand.incident_id}:${demand.resource_type}`
                              ) ?? 0}
                            </td>
                            <td>{demand.basis}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Available Resources and Remaining Capacity */}
              <div className="dispatch-subsection">
                <h3>Available resources and remaining capacity</h3>
                <div className="table-scroll">
                  <table className="incident-table">
                    <thead>
                      <tr>
                        <th>RESOURCE</th>
                        <th>TYPE</th>
                        <th>LOCATION</th>
                        <th>AVAILABLE UNITS</th>
                        <th>RESERVED UNITS</th>
                      </tr>
                    </thead>
                    <tbody>
                      {resources.filter((resource) => resource.available_quantity > 0).length === 0 ? (
                        <tr>
                          <td colSpan={5} className="empty-state">
                            No unallocated resources are currently available.
                          </td>
                        </tr>
                      ) : (
                        resources
                          .filter((resource) => resource.available_quantity > 0)
                          .map((resource) => (
                            <tr key={resource.id}>
                              <td>{resource.name}</td>
                              <td>{resource.resource_type}</td>
                              <td>{resource.location}</td>
                              <td>{resource.available_quantity}</td>
                              <td>{resource.allocated_quantity}</td>
                            </tr>
                          ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* GA Recommendations and Confirmation */}
              <div className="dispatch-subsection">
                <div className="dispatch-subheading">
                  <div>
                    <h3>GA allocation recommendations</h3>
                    <p>Recommendations remain unconfirmed until selected below.</p>
                  </div>
                  <button
                    type="button"
                    className="dispatch-action secondary"
                    onClick={onConfirmRecommendations}
                    disabled={
                      allocationConfirming ||
                      !isOnline ||
                      selectedRecommendationIds.length === 0
                    }
                    title={
                      isOnline
                        ? "Confirm selected recommendations"
                        : "Assignment confirmation is prohibited offline to prevent over-allocation."
                    }
                  >
                    {allocationConfirming
                      ? "Confirming..."
                      : !isOnline
                        ? "Confirmation Locked (Offline)"
                        : `Confirm selected (${selectedRecommendationIds.length})`}
                  </button>
                </div>
                <div className="table-scroll">
                  <table className="incident-table">
                    <thead>
                      <tr>
                        <th>SELECT</th>
                        <th>INCIDENT</th>
                        <th>RISK ZONE</th>
                        <th>RESOURCE</th>
                        <th>QUANTITY</th>
                        <th>STATUS</th>
                      </tr>
                    </thead>
                    <tbody>
                      {allocationRecommendations.length === 0 ? (
                        <tr>
                          <td colSpan={6} className="empty-state">
                            This run has no feasible resource assignments.
                          </td>
                        </tr>
                      ) : (
                        allocationRecommendations.map((recommendation) => (
                          <tr key={recommendation.id}>
                            <td>
                              <input
                                aria-label={`Select ${recommendation.quantity} ${recommendation.resource_type} for ${recommendation.incident_title}`}
                                type="checkbox"
                                checked={selectedRecommendationIds.includes(recommendation.id)}
                                disabled={
                                  recommendation.status !== "Recommended" ||
                                  allocationConfirming ||
                                  !isOnline
                                }
                                onChange={() => onToggleRecommendation(recommendation)}
                              />
                            </td>
                            <td>
                              <strong>{recommendation.incident_title}</strong> ·{" "}
                              <span
                                className={`severity-badge ${recommendation.severity.toLowerCase()}`}
                              >
                                {recommendation.severity}
                              </span>
                            </td>
                            <td>
                              {recommendation.risk_level ? (
                                <span
                                  className={`risk-badge level-${recommendation.risk_level}`}
                                  title={recommendation.risk_zone_name ?? ""}
                                >
                                  Level {recommendation.risk_level} ({recommendation.risk_label})
                                </span>
                              ) : (
                                <span className="risk-badge unzoned">Unzoned</span>
                              )}
                            </td>
                            <td>
                              {recommendation.resource_name} · {recommendation.resource_type}
                              {recommendation.owning_org_code && (
                                <span
                                  className={`org-badge ${recommendation.is_shared ? "shared" : ""}`}
                                  style={{ marginLeft: 6 }}
                                  title={recommendation.owning_org_name ?? ""}
                                >
                                  {recommendation.owning_org_code}
                                  {recommendation.is_shared ? " (Shared)" : ""}
                                </span>
                              )}
                            </td>
                            <td>{recommendation.quantity}</td>
                            <td>{recommendation.status}</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
                <p className="dispatch-inline-note">
                  Confirming rechecks live incident and resource availability and persists the selection transactionally.
                </p>
              </div>

              {/* Unmet Demands */}
              <div className="dispatch-subsection">
                <h3>Unmet demand after GA allocation</h3>
                {allocationRun.genetic_algorithm.unmet_demand.length === 0 ? (
                  <p className="dispatch-empty">
                    The GA recommendations cover all configured demand in this run.
                  </p>
                ) : (
                  <div className="table-scroll">
                    <table className="incident-table">
                      <thead>
                        <tr>
                          <th>INCIDENT</th>
                          <th>SEVERITY</th>
                          <th>RESOURCE</th>
                          <th>REQUESTED</th>
                          <th>ALLOCATED</th>
                          <th>UNMET</th>
                        </tr>
                      </thead>
                      <tbody>
                        {allocationRun.genetic_algorithm.unmet_demand.map((unmet) => (
                          <tr key={`${unmet.incident_id}-${unmet.resource_type}`}>
                            <td>{unmet.incident_title}</td>
                            <td>{unmet.severity}</td>
                            <td>{unmet.resource_type}</td>
                            <td>{unmet.requested}</td>
                            <td>{unmet.allocated}</td>
                            <td>{unmet.unmet}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          ) : (
            <p className="dispatch-empty">
              {loading
                ? "Loading saved allocation results..."
                : "No allocation run has been saved. Run optimization to compare strategies."}
            </p>
          )}

          {/* Confirmed Dispatch Assignments */}
          <div className="dispatch-subsection">
            <h3>Confirmed dispatch assignments</h3>
            <div className="table-scroll">
              <table className="incident-table">
                <thead>
                  <tr>
                    <th>INCIDENT</th>
                    <th>RISK ZONE</th>
                    <th>RESOURCE</th>
                    <th>QUANTITY</th>
                    <th>CREATED</th>
                    <th>STATUS</th>
                  </tr>
                </thead>
                <tbody>
                  {dispatchAssignments.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="empty-state">
                        No dispatch assignments have been confirmed.
                      </td>
                    </tr>
                  ) : (
                    dispatchAssignments.map((assignment) => (
                      <tr key={assignment.id}>
                        <td>
                          <strong>{assignment.incident_title}</strong>
                        </td>
                        <td>
                          {assignment.risk_level ? (
                            <span
                              className={`risk-badge level-${assignment.risk_level}`}
                              title={assignment.risk_zone_name ?? ""}
                            >
                              Level {assignment.risk_level} ({assignment.risk_label})
                            </span>
                          ) : (
                            <span className="risk-badge unzoned">Unzoned</span>
                          )}
                        </td>
                        <td>
                          {assignment.resource_name} · {assignment.resource_type}
                          {assignment.owning_org_code && (
                            <span
                              className={`org-badge ${assignment.sharing_request_id ? "shared" : ""}`}
                              style={{ marginLeft: 6 }}
                              title={`Owner: ${assignment.owning_org_name ?? ""}${assignment.requesting_org_name ? ` · Requester: ${assignment.requesting_org_name}` : ""}`}
                            >
                              {assignment.owning_org_code}
                              {assignment.sharing_request_id ? " (Cross-Team)" : ""}
                            </span>
                          )}
                        </td>
                        <td>{assignment.quantity}</td>
                        <td>{new Date(assignment.created_at).toLocaleString()}</td>
                        <td>
                          <select
                            className="status-select"
                            aria-label={`Status for dispatch assignment ${assignment.id}`}
                            value={assignment.status}
                            disabled={
                              !isOnline ||
                              validAssignmentTransitions[assignment.status].length === 0
                            }
                            onChange={(event) =>
                              void onAssignmentStatusChange(
                                assignment,
                                event.target.value as AssignmentStatus
                              )
                            }
                          >
                            <option value={assignment.status}>{assignment.status}</option>
                            {validAssignmentTransitions[assignment.status].map((status) => (
                              <option key={status} value={status}>
                                {status}
                              </option>
                            ))}
                          </select>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
};
