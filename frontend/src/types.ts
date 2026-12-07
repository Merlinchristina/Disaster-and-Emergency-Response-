export type IncidentStatus =
  | "Reported"
  | "Under Assessment"
  | "Responding"
  | "Resolved";

export type ResourceStatus = "Available" | "Dispatched" | "Maintenance";

export interface Incident {
  id: number;
  title: string;
  disaster_type: string;
  location: string;
  severity: string;
  description: string;
  status: IncidentStatus;
  created_at: string;
  latitude: number | null;
  longitude: number | null;
  risk_level?: number | null;
  risk_label?: string | null;
  risk_zone_id?: number | null;
  risk_zone_name?: string | null;
}

export interface Organization {
  id: number;
  name: string;
  code: string;
  org_type: string;
  description: string;
  status?: "Pending" | "Under Review" | "Verified" | "Rejected" | "Suspended";
  verification_notes?: string | null;
  created_at: string;
}

export interface Community {
  id: number;
  name: string;
  disaster_purpose: string;
  service_area: string;
  description: string;
  coordinator_user_id: number;
  coordinator_name?: string;
  coordinator_email?: string;
  member_count?: number;
  active_requests_count?: number;
  status: "Active — Unverified" | "Pending" | "Under Review" | "Reviewed" | "Suspended" | "Archived";
  created_at: string;
  updated_at: string;
}

export interface CommunityMember {
  id: number;
  community_id: number;
  user_id: number;
  role: "Coordinator" | "Member";
  status: "Pending" | "Approved" | "Rejected";
  joined_at: string;
  full_name?: string;
  email?: string;
}

export interface VolunteerOffer {
  id: number;
  user_id: number;
  volunteer_name?: string;
  community_id?: number | null;
  community_name?: string | null;
  offer_type: "Skill" | "Supplies" | "Transport" | "Shelter" | "Other";
  title: string;
  description: string;
  quantity: number;
  location?: string;
  contact_phone?: string;
  is_claimed: boolean | number;
  claimed_by_incident_id?: number | null;
  created_at: string;
}

export interface CommunityAssistanceRequest {
  id: number;
  community_id: number;
  incident_id?: number | null;
  requested_by: number;
  requester_name?: string;
  requester_email?: string;
  title: string;
  description: string;
  items_needed: string;
  urgency: "Critical" | "High" | "Medium" | "Low";
  status: "Open" | "In Progress" | "Fulfilled" | "Cancelled";
  created_at: string;
  updated_at: string;
}

export type SharingRequestStatus =
  | "Pending"
  | "Approved"
  | "Rejected"
  | "Cancelled"
  | "Fulfilled"
  | "Completed";

export interface ResourceSharingRequest {
  id: number;
  request_number: string;
  requesting_org_id: number;
  requesting_org_name?: string;
  requesting_org_code?: string;
  owning_org_id: number;
  owning_org_name?: string;
  owning_org_code?: string;
  incident_id: number;
  incident_title?: string;
  resource_id?: number | null;
  resource_name?: string | null;
  resource_type: string;
  quantity: number;
  approved_quantity: number;
  priority: "Critical" | "High" | "Medium" | "Low";
  reason: string;
  status: SharingRequestStatus;
  requested_by: number;
  requester_name?: string;
  reviewed_by?: number | null;
  reviewed_at?: string | null;
  decision_notes?: string;
  created_at: string;
  updated_at: string;
}

export interface CrossTeamAuditLog {
  id: number;
  action: string;
  entity_type: string;
  entity_id: number;
  actor_user_id?: number | null;
  actor_name: string;
  actor_role: string;
  actor_org_id?: number | null;
  actor_org_name?: string | null;
  actor_org_code?: string | null;
  target_org_id?: number | null;
  target_org_name?: string | null;
  target_org_code?: string | null;
  outcome: string;
  details_json: string;
  created_at: string;
}

export interface Resource {
  id: number;
  name: string;
  resource_type: string;
  location: string;
  quantity: number;
  status: ResourceStatus;
  allocated_quantity: number;
  available_quantity: number;
  latitude: number | null;
  longitude: number | null;
  organization_id?: number | null;
  organization_name?: string | null;
  organization_code?: string | null;
}

export interface Stats {
  total_incidents: number;
  active_incidents: number;
  critical_incidents: number;
  resources_available: number;
  pending_dispatches: number;
}

export interface FloodForecast {
  station_id: string;
  predicted_water_level: number;
  unit: string;
  observed_through: string;
  target_timestamp: string;
  is_historical: boolean;
  model: {
    name: string;
    version: number;
    scikit_learn_version: string;
  };
  notice: string | null;
}

export type AssignmentStatus = "Confirmed" | "In Transit" | "Completed" | "Cancelled";

export interface AllocationDemand {
  incident_id: number;
  incident_title: string;
  severity: string;
  resource_type: string;
  quantity: number;
  basis: string;
}

export interface AllocationItem {
  incident_id: number;
  incident_title: string;
  severity: string;
  resource_id: number;
  resource_name: string;
  resource_type: string;
  quantity: number;
}

export interface UnmetDemand {
  incident_id: number;
  incident_title: string;
  severity: string;
  resource_type: string;
  requested: number;
  allocated: number;
  unmet: number;
  basis: string;
}

export interface AllocationSummary {
  demand_units: number;
  allocated_units: number;
  demand_fulfillment_percent: number;
  high_critical_demand_units: number;
  high_critical_allocated_units: number;
  high_critical_fulfillment_percent: number;
  unmet_demand: UnmetDemand[];
  resource_utilization_percent: number;
  available_capacity_units: number;
  execution_time_ms: number;
  allocation_count: number;
}

export interface AllocationRecommendation extends AllocationItem {
  id: number;
  run_id: number;
  incident_location: string;
  resource_location: string;
  status: "Recommended" | "Confirmed";
  risk_level?: number | null;
  risk_label?: string | null;
  risk_zone_name?: string | null;
  organization_id?: number | null;
  owning_org_id?: number | null;
  owning_org_name?: string | null;
  owning_org_code?: string | null;
  is_shared?: boolean;
}

export interface AllocationResourceSnapshot {
  id: number;
  name: string;
  resource_type: string;
  location: string;
  quantity: number;
  status: ResourceStatus;
}

export interface DispatchAssignment extends AllocationItem {
  id: number;
  recommendation_id: number;
  run_id: number;
  status: AssignmentStatus;
  created_at: string;
  updated_at: string;
  risk_level?: number | null;
  risk_label?: string | null;
  risk_zone_name?: string | null;
  owning_org_id?: number | null;
  owning_org_name?: string | null;
  owning_org_code?: string | null;
  requesting_org_id?: number | null;
  requesting_org_name?: string | null;
  requesting_org_code?: string | null;
  sharing_request_id?: number | null;
}

export interface AllocationRun {
  id: number;
  created_at: string;
  random_seed: number;
  configuration: {
    population_size: number;
    generations: number;
    mutation_rate: number;
    crossover_rate: number;
    elite_count: number;
    tournament_size: number;
  };
  input_snapshot: {
    demand: AllocationDemand[];
    active_incidents: Incident[];
    available_resources: AllocationResourceSnapshot[];
  };
  baseline: {
    summary: AllocationSummary;
    allocations: AllocationItem[];
  };
  genetic_algorithm: AllocationSummary;
}
