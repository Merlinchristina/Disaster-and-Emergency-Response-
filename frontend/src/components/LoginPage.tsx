import React, { useState } from "react";
import { API_BASE, setStoredAuthToken, type User } from "../auth";
import {
  extractErrorMessage,
  getNetworkErrorMessage,
  isNetworkConnectionError,
  isValidEmailFormat,
} from "../errorUtils";
import "./Auth.css";

interface LoginProps {
  onLoginSuccess: (user: User) => void;
  onNavigateSignup: () => void;
  adminRequiredNotice?: boolean;
}

export const LoginPage: React.FC<LoginProps> = ({ onLoginSuccess, onNavigateSignup, adminRequiredNotice }) => {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(false);
  const [emailError, setEmailError] = useState("");
  const [error, setError] = useState("");
  const [forgotNotice, setForgotNotice] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setEmailError("");
    setForgotNotice(false);

    const trimmedEmail = email.trim();
    if (!trimmedEmail) {
      setEmailError("Email address is required.");
      return;
    }

    if (!isValidEmailFormat(trimmedEmail)) {
      setEmailError("Enter a valid email address.");
      return;
    }

    if (!password) {
      setError("Please provide your password.");
      return;
    }

    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          email: trimmedEmail,
          password,
          remember_me: rememberMe,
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
        const safeMessage = extractErrorMessage(
          body,
          "Invalid credentials or unauthorized access."
        );
        setError(safeMessage);
        return;
      }

      const user = (await res.json()) as User;
      if (user.token) {
        setStoredAuthToken(user.token);
      }
      onLoginSuccess(user);
    } catch (err) {
      if (isNetworkConnectionError(err)) {
        setError(getNetworkErrorMessage(API_BASE || undefined));
      } else {
        setError(
          err instanceof Error
            ? `Connection failed: ${err.message}.`
            : "Unable to establish connection with emergency authentication service."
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
            <span>RESQ COMMAND · TN DISASTER NETWORK</span>
          </div>
          <h2>Statewide Emergency Response & Asset Dispatch</h2>
          <p>
            Secure mission command portal coordinating real-time incidents, road blockages,
            risk classification zones, and AI-assisted rescue fleets across Tamil Nadu.
          </p>
          <div className="auth-telemetry-cards">
            <div className="telemetry-card">
              <span className="telemetry-value">38</span>
              <span className="telemetry-label">Districts Covered</span>
            </div>
            <div className="telemetry-card">
              <span className="telemetry-value">100%</span>
              <span className="telemetry-label">Verified Dispatch</span>
            </div>
            <div className="telemetry-card">
              <span className="telemetry-value">Level 3</span>
              <span className="telemetry-label">High-Risk Monitoring</span>
            </div>
          </div>
          <div className="auth-visual-footer">
            <span>Operational Integrity Protocol · Human Approval Mandate</span>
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
                <small>COMMAND CENTER LOGIN</small>
              </div>
            </div>
            <h3>Operator Authentication</h3>
            <p className="auth-subtitle">
              Sign in with your registered emergency responder or dispatcher credentials.
            </p>
          </div>

          {adminRequiredNotice && (
            <div className="auth-alert info" style={{ background: "#EFF6FF", borderColor: "#BFDBFE", color: "#1E40AF" }} role="status">
              <span className="alert-icon">🔒</span>
              <span>
                <strong>Administrator Authentication Required:</strong> You requested access to the Platform Admin Console. Please sign in with an authorized Platform Administrator account.
              </span>
            </div>
          )}

          {error && (
            <div className="auth-alert error" role="alert">
              <span className="alert-icon">⚠</span>
              <span>{error}</span>
            </div>
          )}

          {forgotNotice && (
            <div className="auth-alert info" role="status">
              <span className="alert-icon">ℹ</span>
              <span>
                Automated SMTP reset is unconfigured on local nodes. Contact your District
                Disaster Management Officer or Administrator to reset your access credentials.
              </span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="auth-form" noValidate>
            <div className="auth-field">
              <label htmlFor="login-email">Email Address</label>
              <input
                id="login-email"
                type="email"
                required
                autoComplete="email"
                placeholder="officer@tn.resq.in"
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value);
                  if (emailError) setEmailError("");
                }}
                disabled={loading}
                className={emailError ? "field-error-input" : ""}
              />
              {emailError && <span className="field-error-message">{emailError}</span>}
            </div>

            <div className="auth-field">
              <div className="field-header">
                <label htmlFor="login-password">Password</label>
                <button
                  type="button"
                  className="text-action-link"
                  onClick={() => setForgotNotice(true)}
                >
                  Forgot password?
                </button>
              </div>
              <div className="password-input-wrapper">
                <input
                  id="login-password"
                  type={showPassword ? "text" : "password"}
                  required
                  autoComplete="current-password"
                  placeholder="Enter your security password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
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

            <div className="auth-options">
              <label className="checkbox-label">
                <input
                  type="checkbox"
                  checked={rememberMe}
                  onChange={(e) => setRememberMe(e.target.checked)}
                  disabled={loading}
                />
                <span>Remember this terminal (7 days)</span>
              </label>
            </div>

            <button type="submit" className="auth-primary-btn" disabled={loading}>
              {loading ? (
                <>
                  <span className="spinner" /> Authenticating Terminal...
                </>
              ) : (
                "Authorize & Enter Command Center →"
              )}
            </button>
          </form>

          <div className="auth-footer-prompt">
            Don't have responder credentials?{" "}
            <button
              type="button"
              className="text-action-link bold"
              onClick={onNavigateSignup}
              disabled={loading}
            >
              Register New Personnel
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
