import React, { useState } from "react";
import { API_BASE, setStoredAuthToken, type User } from "../auth";
import {
  extractErrorMessage,
  getNetworkErrorMessage,
  isNetworkConnectionError,
  isValidEmailFormat,
} from "../errorUtils";
import "./Auth.css";

interface SignupProps {
  onSignupSuccess: (user: User) => void;
  onNavigateLogin: () => void;
}

export const SignupPage: React.FC<SignupProps> = ({ onSignupSuccess, onNavigateLogin }) => {
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"Field Responder" | "Dispatcher" | "Community Coordinator" | "Volunteer">("Field Responder");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [loading, setLoading] = useState(false);
  const [emailError, setEmailError] = useState("");
  const [error, setError] = useState("");

  // Simple password strength calculation
  const getPasswordStrength = (pass: string) => {
    if (!pass) return { score: 0, label: "None", color: "#64748b" };
    let score = 0;
    if (pass.length >= 8) score++;
    if (/[A-Z]/.test(pass) && /[a-z]/.test(pass)) score++;
    if (/\d/.test(pass)) score++;
    if (/[^A-Za-z0-9]/.test(pass)) score++;

    switch (score) {
      case 1:
        return { score, label: "Weak (add letters/digits)", color: "#ef4444" };
      case 2:
        return { score, label: "Moderate (add mixed case)", color: "#f59e0b" };
      case 3:
        return { score, label: "Strong (good security)", color: "#3b82f6" };
      case 4:
        return { score, label: "Very Strong", color: "#10b981" };
      default:
        return { score: 0, label: "Too Short (min 8 chars)", color: "#ef4444" };
    }
  };

  const strength = getPasswordStrength(password);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setEmailError("");

    const trimmedName = fullName.trim();
    const trimmedEmail = email.trim();

    if (!trimmedName || !trimmedEmail || !password || !confirmPassword) {
      setError("Please complete all required fields.");
      return;
    }

    if (!isValidEmailFormat(trimmedEmail)) {
      setEmailError("Enter a valid email address.");
      return;
    }

    if (password !== confirmPassword) {
      setError("Password and confirmation password do not match.");
      return;
    }

    if (password.length < 8) {
      setError("Password must contain at least 8 characters.");
      return;
    }

    if (!termsAccepted) {
      setError("You must acknowledge the operational emergency protocols.");
      return;
    }

    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/auth/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          full_name: trimmedName,
          name: trimmedName,
          email: trimmedEmail,
          password,
          role,
          terms_accepted: termsAccepted,
        }),
      });

      if (!res.ok) {
        if (res.status >= 502 && res.status <= 504) {
          setError(
            "The backend server is currently offline or unreachable. Please verify that the ResQCommand FastAPI backend is running on port 8000."
          );
          return;
        }
        const body: unknown = await res.json().catch(() => null);
        const safeMessage = extractErrorMessage(body, "Failed to register account.");
        setError(safeMessage);
        return;
      }

      const user = (await res.json()) as User;
      if (user.token) {
        setStoredAuthToken(user.token);
      }
      onSignupSuccess(user);
    } catch (err) {
      if (isNetworkConnectionError(err)) {
        setError(getNetworkErrorMessage(API_BASE || undefined));
      } else {
        setError(
          err instanceof Error
            ? `Registration connection error: ${err.message}`
            : "Unable to contact registration server."
        );
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-container">
      {/* Visual / Geographic Panel */}
      <div className="auth-visual-panel">
        <div className="auth-visual-overlay" />
        <div className="auth-visual-content">
          <div className="auth-brand-badge">
            <span className="auth-brand-icon">✦</span>
            <span>PERSONNEL ENROLLMENT · TAMIL NADU</span>
          </div>
          <h2>Join the Emergency Command Network</h2>
          <p>
            Field responders and district dispatchers collaborate in real time with synchronized
            offline draft reporting, GIS hazard polygons, and genetic algorithm asset dispatch.
          </p>

          <div className="auth-role-cards">
            <div className={`role-card-preview ${role === "Field Responder" ? "active" : ""}`}>
              <strong>Field Responder</strong>
              <small>On-ground tactical reporting, offline incident drafts, live roadblock updates.</small>
            </div>
            <div className={`role-card-preview ${role === "Dispatcher" ? "active" : ""}`}>
              <strong>Dispatcher</strong>
              <small>Fleet allocation, GA optimization review, road reopening verification.</small>
            </div>
          </div>

          <div className="auth-visual-footer">
            <span>Notice: Administrator roles are provisioned exclusively via backend authorization.</span>
          </div>
        </div>
      </div>

      {/* Form Panel */}
      <div className="auth-form-panel">
        <div className="auth-card">
          <div className="auth-header">
            <div className="auth-logo">
              <span className="brand-mark">✦</span>
              <div className="brand-text">
                ResQ<span className="brand-light">Command</span>
                <small>PERSONNEL ENROLLMENT</small>
              </div>
            </div>
            <h3>Create Responder Account</h3>
            <p className="auth-subtitle">
              Register verified personnel to access dispatch and GIS field operations.
            </p>
          </div>

          {error && (
            <div className="auth-alert error" role="alert">
              <span className="alert-icon">⚠</span>
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="auth-form" noValidate>
            <div className="auth-field">
              <label htmlFor="signup-name">Full Official Name</label>
              <input
                id="signup-name"
                type="text"
                required
                autoComplete="name"
                placeholder="e.g. Anandha Raman"
                value={fullName}
                onChange={(e) => {
                  setFullName(e.target.value);
                  if (error) setError("");
                }}
                disabled={loading}
              />
            </div>

            <div className="auth-field">
              <label htmlFor="signup-email">Official Email Address</label>
              <input
                id="signup-email"
                type="email"
                required
                autoComplete="email"
                placeholder="officer@tn.resq.in"
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value);
                  if (emailError) setEmailError("");
                  if (error) setError("");
                }}
                disabled={loading}
                className={emailError ? "field-error-input" : ""}
              />
              {emailError && <span className="field-error-message">{emailError}</span>}
            </div>

            <div className="auth-field">
              <label htmlFor="signup-role">Operational Role</label>
              <select
                id="signup-role"
                value={role}
                onChange={(e) => {
                  setRole(e.target.value as "Field Responder" | "Dispatcher" | "Community Coordinator" | "Volunteer");
                  if (error) setError("");
                }}
                disabled={loading}
              >
                <option value="Volunteer">Individual Volunteer (Public Assistance, Aid Offers, Reporting)</option>
                <option value="Community Coordinator">Community Coordinator (Disaster Helping Groups & Relief Camps)</option>
                <option value="Field Responder">Field Responder (Emergency Agency Ground Teams)</option>
                <option value="Dispatcher">Dispatcher (Operations Center Resource Allocation)</option>
              </select>
              {(role === "Field Responder" || role === "Dispatcher") && (
                <div className="auth-alert info" style={{ marginTop: "0.5rem", marginBottom: "0.25rem", padding: "0.75rem 0.85rem", fontSize: "0.82rem" }} role="status">
                  <span className="alert-icon">ℹ</span>
                  <span>
                    <strong>Organization Authorization Required:</strong> {role} accounts require formal membership verification and approval by an authorized Organization Administrator before emergency asset allocation and operational command privileges are activated.
                  </span>
                </div>
              )}
              {role === "Community Coordinator" && (
                <div className="auth-alert info" style={{ marginTop: "0.5rem", marginBottom: "0.25rem", padding: "0.75rem 0.85rem", fontSize: "0.82rem" }} role="status">
                  <span className="alert-icon">ℹ</span>
                  <span>
                    <strong>Open Community Coordination:</strong> Immediate self-registration enabled. You can organize local relief camps, coordinate volunteer assistance, and manage local community aid without requiring formal NGO registration.
                  </span>
                </div>
              )}
              {role === "Volunteer" && (
                <div className="auth-alert info" style={{ marginTop: "0.5rem", marginBottom: "0.25rem", padding: "0.75rem 0.85rem", fontSize: "0.82rem" }} role="status">
                  <span className="alert-icon">ℹ</span>
                  <span>
                    <strong>Direct Citizen Participation:</strong> Instant public registration for reporting community hazards, publishing aid offers (skills, supplies, shelter, transport), and participating in disaster relief.
                  </span>
                </div>
              )}
            </div>

            <div className="auth-field">
              <div className="field-header">
                <label htmlFor="signup-password">Password</label>
                <span className="strength-indicator" style={{ color: strength.color }}>
                  {strength.label}
                </span>
              </div>
              <div className="password-input-wrapper">
                <input
                  id="signup-password"
                  type={showPassword ? "text" : "password"}
                  required
                  autoComplete="new-password"
                  placeholder="Min 8 characters (letters & numbers)"
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    if (error) setError("");
                  }}
                  disabled={loading}
                />
                <button
                  type="button"
                  className="toggle-password-btn"
                  onClick={() => setShowPassword(!showPassword)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                >
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
            </div>

            <div className="auth-field">
              <label htmlFor="signup-confirm-password">Confirm Password</label>
              <input
                id="signup-confirm-password"
                type={showPassword ? "text" : "password"}
                required
                autoComplete="new-password"
                placeholder="Re-enter security password"
                value={confirmPassword}
                onChange={(e) => {
                  setConfirmPassword(e.target.value);
                  if (error) setError("");
                }}
                disabled={loading}
              />
            </div>

            <div className="auth-options">
              <label className="checkbox-label">
                <input
                  type="checkbox"
                  required
                  checked={termsAccepted}
                  onChange={(e) => {
                    setTermsAccepted(e.target.checked);
                    if (error) setError("");
                  }}
                  disabled={loading}
                />
                <span>
                  I acknowledge adherence to emergency disaster data security and protocol guidelines.
                </span>
              </label>
            </div>

            <button type="submit" className="auth-primary-btn" disabled={loading}>
              {loading ? (
                <>
                  <span className="spinner" /> Creating Credential...
                </>
              ) : (
                "Enroll & Initialize Session →"
              )}
            </button>
          </form>

          <div className="auth-footer-prompt">
            Already have an active credential?{" "}
            <button
              type="button"
              className="text-action-link bold"
              onClick={onNavigateLogin}
              disabled={loading}
            >
              Sign In to Command Center
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
