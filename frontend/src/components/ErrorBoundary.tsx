import { Component } from "react";
import type { ErrorInfo, ReactNode } from "react";

interface Props {
  children: ReactNode;
  fallbackTitle?: string;
}

interface State {
  hasError: boolean;
  error: Error | null;
  errorInfo: ErrorInfo | null;
}

export class ErrorBoundary extends Component<Props, State> {
  public state: State = {
    hasError: false,
    error: null,
    errorInfo: null,
  };

  public static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error, errorInfo: null };
  }

  public componentDidCatch(error: Error, errorInfo: ErrorInfo): void {
    console.error("ResQCommand Uncaught UI Error:", error, errorInfo);
    this.setState({ errorInfo });
  }

  private handleReload = (): void => {
    window.location.reload();
  };

  private handleNavigateDashboard = (): void => {
    window.location.href = "/dashboard";
  };

  private handleResetSession = (): void => {
    try {
      sessionStorage.clear();
      localStorage.removeItem("resq_auth_token");
    } catch {
      // ignore
    }
    window.location.href = "/login";
  };

  public render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div
          style={{
            minHeight: "100vh",
            backgroundColor: "#0f172a",
            color: "#f8fafc",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: "24px",
            fontFamily: "system-ui, -apple-system, sans-serif",
          }}
        >
          <div
            style={{
              maxWidth: "600px",
              width: "100%",
              backgroundColor: "#1e293b",
              borderRadius: "12px",
              border: "1px solid #334155",
              padding: "32px",
              boxShadow: "0 20px 25px -5px rgba(0, 0, 0, 0.5)",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: "12px", marginBottom: "16px" }}>
              <span style={{ fontSize: "28px" }}>⚠️</span>
              <div>
                <h1 style={{ margin: 0, fontSize: "1.25rem", color: "#f87171", fontWeight: 700 }}>
                  {this.props.fallbackTitle || "ResQCommand Interface Recovered"}
                </h1>
                <p style={{ margin: "4px 0 0", fontSize: "0.875rem", color: "#94a3b8" }}>
                  A rendering error was caught by the emergency boundary.
                </p>
              </div>
            </div>

            {this.state.error && (
              <div
                style={{
                  backgroundColor: "#090d16",
                  border: "1px solid #334155",
                  borderRadius: "8px",
                  padding: "14px",
                  marginBottom: "20px",
                  fontFamily: "monospace",
                  fontSize: "0.85rem",
                  color: "#e2e8f0",
                  overflowX: "auto",
                  whiteSpace: "pre-wrap",
                  wordBreak: "break-word",
                }}
              >
                {this.state.error.name}: {this.state.error.message}
              </div>
            )}

            <div style={{ display: "flex", flexWrap: "wrap", gap: "12px" }}>
              <button
                type="button"
                onClick={this.handleReload}
                style={{
                  backgroundColor: "#2563eb",
                  color: "#ffffff",
                  border: "none",
                  padding: "10px 18px",
                  borderRadius: "6px",
                  fontWeight: 600,
                  fontSize: "0.9rem",
                  cursor: "pointer",
                }}
              >
                ↻ Reload Application
              </button>
              <button
                type="button"
                onClick={this.handleNavigateDashboard}
                style={{
                  backgroundColor: "#334155",
                  color: "#f8fafc",
                  border: "none",
                  padding: "10px 18px",
                  borderRadius: "6px",
                  fontWeight: 600,
                  fontSize: "0.9rem",
                  cursor: "pointer",
                }}
              >
                Return to Dashboard
              </button>
              <button
                type="button"
                onClick={this.handleResetSession}
                style={{
                  backgroundColor: "transparent",
                  color: "#94a3b8",
                  border: "1px solid #475569",
                  padding: "10px 18px",
                  borderRadius: "6px",
                  fontWeight: 500,
                  fontSize: "0.9rem",
                  cursor: "pointer",
                }}
              >
                Reset Session &amp; Login
              </button>
            </div>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}
