import React, { useState, useEffect } from "react";
import type { Community, VolunteerOffer } from "../types";
import { getAuthHeaders, API_BASE } from "../auth";
import "./CommunityPage.css";

interface CommunityPageProps {
  currentUser?: {
    id: number;
    full_name: string;
    role: string;
    organization_id?: number | null;
    community_id?: number | null;
    community_name?: string | null;
  } | null;
  isOnline: boolean;
}

export const CommunityPage: React.FC<CommunityPageProps> = ({ isOnline }) => {
  const [activeTab, setActiveTab] = useState<"communities" | "volunteer_offers" | "create_community" | "create_offer">("communities");
  const [communities, setCommunities] = useState<Community[]>([]);
  const [offers, setOffers] = useState<VolunteerOffer[]>([]);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<{ text: string; type: "success" | "error" } | null>(null);

  // Community creation state
  const [name, setName] = useState("");
  const [disasterPurpose, setDisasterPurpose] = useState("");
  const [serviceArea, setServiceArea] = useState("");
  const [description, setDescription] = useState("");

  // Volunteer offer creation state
  const [offerType, setOfferType] = useState<"Skill" | "Supplies" | "Transport" | "Shelter" | "Other">("Skill");
  const [offerTitle, setOfferTitle] = useState("");
  const [offerDesc, setOfferDesc] = useState("");
  const [offerQuantity, setOfferQuantity] = useState("1");
  const [offerLocation, setOfferLocation] = useState("");
  const [offerContact, setOfferContact] = useState("");

  const loadData = async () => {
    setLoading(true);
    try {
      const commRes = await fetch(`${API_BASE}/api/communities`, { headers: getAuthHeaders() });
      if (commRes.ok) {
        setCommunities(await commRes.json());
      }
      const offerRes = await fetch(`${API_BASE}/api/volunteer/offers`, { headers: getAuthHeaders() });
      if (offerRes.ok) {
        setOffers(await offerRes.json());
      }
    } catch {
      // offline or unreachable
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const timer = window.setTimeout(() => void loadData(), 0);
    return () => window.clearTimeout(timer);
  }, []);

  const handleCreateCommunity = async (e: React.FormEvent) => {
    e.preventDefault();
    setMessage(null);
    try {
      const res = await fetch(`${API_BASE}/api/communities`, {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify({
          name: name.trim(),
          disaster_purpose: disasterPurpose.trim(),
          service_area: serviceArea.trim(),
          description: description.trim(),
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "Failed to create helping community group.");
      }
      setMessage({ text: "Spontaneous disaster helping group created successfully!", type: "success" });
      setName("");
      setDisasterPurpose("");
      setServiceArea("");
      setDescription("");
      setActiveTab("communities");
      await loadData();
    } catch (err: unknown) {
      setMessage({ text: err instanceof Error ? err.message : "Failed to create community.", type: "error" });
    }
  };

  const handleCreateOffer = async (e: React.FormEvent) => {
    e.preventDefault();
    setMessage(null);
    try {
      const res = await fetch(`${API_BASE}/api/volunteer/offers`, {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify({
          offer_type: offerType,
          title: offerTitle.trim(),
          description: offerDesc.trim(),
          quantity: parseInt(offerQuantity, 10) || 1,
          location: offerLocation.trim(),
          contact_phone: offerContact.trim(),
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "Failed to submit volunteer offer.");
      }
      setMessage({ text: "Volunteer offer posted successfully! Responders and relief coordinators can claim it.", type: "success" });
      setOfferTitle("");
      setOfferDesc("");
      setOfferQuantity("1");
      setOfferLocation("");
      setOfferContact("");
      setActiveTab("volunteer_offers");
      await loadData();
    } catch (err: unknown) {
      setMessage({ text: err instanceof Error ? err.message : "Failed to post offer.", type: "error" });
    }
  };

  const handleJoinCommunity = async (communityId: number) => {
    try {
      const res = await fetch(`${API_BASE}/api/communities/${communityId}/join`, {
        method: "POST",
        headers: getAuthHeaders(),
        credentials: "include",
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "Failed to join community.");
      }
      setMessage({ text: "You have joined the community group!", type: "success" });
      await loadData();
    } catch (err: unknown) {
      setMessage({ text: err instanceof Error ? err.message : "Failed to join.", type: "error" });
    }
  };

  const handleClaimOffer = async (offerId: number) => {
    try {
      const res = await fetch(`${API_BASE}/api/volunteer/offers/${offerId}/claim`, {
        method: "POST",
        headers: getAuthHeaders(),
        credentials: "include",
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "Failed to claim volunteer offer.");
      }
      setMessage({ text: "Volunteer aid claimed for operational response.", type: "success" });
      await loadData();
    } catch (err: unknown) {
      setMessage({ text: err instanceof Error ? err.message : "Failed to claim offer.", type: "error" });
    }
  };

  return (
    <div className="page-container community-page">
      <section className="page-heading">
        <div>
          <div className="eyebrow">COMMUNITY &amp; VOLUNTEER COORDINATION</div>
          <h1>Disaster Volunteer Groups &amp; Public Aid Offers</h1>
          <p>
            Connect spontaneous disaster volunteer groups, relief kitchens, citizen rescue teams, and individual volunteer skills without mandatory NGO red tape.
          </p>
        </div>
        <div className="tab-buttons">
          <button
            type="button"
            className={`tab-btn ${activeTab === "communities" ? "active" : ""}`}
            onClick={() => setActiveTab("communities")}
          >
            Helping Communities ({communities.length})
          </button>
          <button
            type="button"
            className={`tab-btn ${activeTab === "volunteer_offers" ? "active" : ""}`}
            onClick={() => setActiveTab("volunteer_offers")}
          >
            Volunteer Offers ({offers.length})
          </button>
          <button
            type="button"
            className={`tab-btn highlight ${activeTab === "create_community" ? "active" : ""}`}
            onClick={() => setActiveTab("create_community")}
          >
            + Form Helping Community
          </button>
          <button
            type="button"
            className={`tab-btn highlight ${activeTab === "create_offer" ? "active" : ""}`}
            onClick={() => setActiveTab("create_offer")}
          >
            + Offer Aid / Skills
          </button>
        </div>
      </section>

      {message && (
        <div className={`notification-banner ${message.type}`}>
          {message.type === "success" ? "✓" : "⚠"} {message.text}
        </div>
      )}

      {/* View: Helping Communities list */}
      {loading && <div className="notification-banner">Connecting to coordination network...</div>}
      {activeTab === "communities" && (
        <div className="communities-grid">
          {communities.length === 0 ? (
            <div className="empty-panel">No spontaneous helping communities active at this moment.</div>
          ) : (
            communities.map((comm) => (
              <div key={comm.id} className="community-card">
                <div className="card-top">
                  <h3>{comm.name}</h3>
                  <span className={`status-badge ${comm.status.toLowerCase().replace(/[^a-z0-9]/g, "-")}`}>
                    {comm.status}
                  </span>
                </div>
                <div className="card-meta">
                  <p><strong>Disaster / Purpose:</strong> {comm.disaster_purpose}</p>
                  <p><strong>Service Area:</strong> {comm.service_area}</p>
                  <p><strong>Coordinator:</strong> {comm.coordinator_name || "Community Lead"}</p>
                  {comm.description && <p className="desc">{comm.description}</p>}
                </div>
                <div className="card-stats">
                  <span>👥 {comm.member_count || 1} Members</span>
                  <span>🚨 {comm.active_requests_count || 0} Open Needs</span>
                </div>
                <div className="card-actions">
                  <button
                    type="button"
                    className="action-btn"
                    onClick={() => handleJoinCommunity(comm.id)}
                    disabled={!isOnline}
                  >
                    Join Group
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {/* View: Volunteer Offers list */}
      {activeTab === "volunteer_offers" && (
        <div className="offers-table-wrapper">
          <table className="offers-table">
            <thead>
              <tr>
                <th>TYPE</th>
                <th>OFFER / AID</th>
                <th>VOLUNTEER</th>
                <th>QUANTITY</th>
                <th>LOCATION</th>
                <th>STATUS</th>
                <th>ACTION</th>
              </tr>
            </thead>
            <tbody>
              {offers.length === 0 ? (
                <tr>
                  <td colSpan={7} className="empty-row">No volunteer offers recorded yet.</td>
                </tr>
              ) : (
                offers.map((offer) => (
                  <tr key={offer.id}>
                    <td><span className={`offer-badge ${offer.offer_type.toLowerCase()}`}>{offer.offer_type}</span></td>
                    <td>
                      <strong>{offer.title}</strong>
                      {offer.description && <p className="table-sub">{offer.description}</p>}
                    </td>
                    <td>{offer.volunteer_name || "Citizen Volunteer"}</td>
                    <td>{offer.quantity}</td>
                    <td>{offer.location || "Tamil Nadu"}</td>
                    <td>
                      {offer.is_claimed ? (
                        <span className="claimed-badge">Claimed / Deployed</span>
                      ) : (
                        <span className="available-badge">Available Aid</span>
                      )}
                    </td>
                    <td>
                      {!offer.is_claimed && (
                        <button
                          type="button"
                          className="claim-btn"
                          onClick={() => handleClaimOffer(offer.id)}
                          disabled={!isOnline}
                        >
                          Claim Aid
                        </button>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* View: Form Helping Community */}
      {activeTab === "create_community" && (
        <div className="form-wrapper content-panel">
          <h2>Form a Disaster Helping Community</h2>
          <p className="form-sub">
            Form a local rescue, shelter, relief kitchen, or volunteer network for cyclone/flood response. No government registration or formal NGO documents required.
          </p>
          <form onSubmit={handleCreateCommunity} className="form-grid">
            <label>
              Community / Group Name *
              <input
                required
                placeholder="e.g. Velachery Boat Rescue &amp; Hot Meals Group"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <label>
              Disaster / Immediate Purpose *
              <input
                required
                placeholder="e.g. Cyclone Michaung Flood Evacuation &amp; Food Packets"
                value={disasterPurpose}
                onChange={(e) => setDisasterPurpose(e.target.value)}
              />
            </label>
            <label>
              Service Area / Neighborhood *
              <input
                required
                placeholder="e.g. South Chennai, Tambaram, Pallikaranai"
                value={serviceArea}
                onChange={(e) => setServiceArea(e.target.value)}
              />
            </label>
            <label>
              Description &amp; Operation Protocols
              <textarea
                rows={3}
                placeholder="Describe current volunteers, available local supplies, communication channels..."
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </label>
            <div className="form-actions">
              <button type="submit" className="submit-btn" disabled={!isOnline}>
                Register Helping Community
              </button>
            </div>
          </form>
        </div>
      )}

      {/* View: Post Volunteer Offer */}
      {activeTab === "create_offer" && (
        <div className="form-wrapper content-panel">
          <h2>Register Volunteer Skills or Emergency Aid</h2>
          <p className="form-sub">
            Citizens and volunteers can offer personal equipment, 4x4 transport, medical skills, water supplies, or temporary shelter.
          </p>
          <form onSubmit={handleCreateOffer} className="form-grid">
            <label>
              Offer Type *
              <select
                value={offerType}
                onChange={(e) => setOfferType(e.target.value as "Skill" | "Supplies" | "Transport" | "Shelter" | "Other")}
              >
                <option value="Skill">Specialized Skill (Paramedic, Swimmer, Diver, Ham Radio)</option>
                <option value="Supplies">Emergency Supplies (Food Packets, Drinking Water, Blankets)</option>
                <option value="Transport">Transport (4x4 Jeep, High-Clearance Truck, Boat, Drone)</option>
                <option value="Shelter">Temporary Shelter / Hall</option>
                <option value="Other">General Relief Assistance</option>
              </select>
            </label>
            <label>
              Title / Resource Summary *
              <input
                required
                placeholder="e.g. 4x4 Mahindra Thar with Winch for Inundated Roads"
                value={offerTitle}
                onChange={(e) => setOfferTitle(e.target.value)}
              />
            </label>
            <label>
              Quantity or Capacity
              <input
                type="number"
                min="1"
                value={offerQuantity}
                onChange={(e) => setOfferQuantity(e.target.value)}
              />
            </label>
            <label>
              Base Location / Neighborhood
              <input
                placeholder="e.g. Adyar, Chennai"
                value={offerLocation}
                onChange={(e) => setOfferLocation(e.target.value)}
              />
            </label>
            <label>
              Emergency Contact (Coordination)
              <input
                placeholder="e.g. +91 98400 12345 (Protected from public search)"
                value={offerContact}
                onChange={(e) => setOfferContact(e.target.value)}
              />
            </label>
            <label>
              Details / Availability
              <textarea
                rows={3}
                placeholder="Specify availability hours, equipment details, or specific readiness constraints..."
                value={offerDesc}
                onChange={(e) => setOfferDesc(e.target.value)}
              />
            </label>
            <div className="form-actions">
              <button type="submit" className="submit-btn" disabled={!isOnline}>
                Publish Volunteer Offer
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};
