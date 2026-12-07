import React from "react";
import { FloodForecastCard } from "../components/FloodForecastCard";
import type { FloodForecast } from "../types";

interface ForecastPageProps {
  floodForecast: FloodForecast | null;
  floodForecastLoading: boolean;
  floodForecastError: string;
  onRefresh: () => void;
  isOnline: boolean;
}

export const ForecastPage: React.FC<ForecastPageProps> = ({
  floodForecast,
  floodForecastLoading,
  floodForecastError,
  onRefresh,
  isOnline,
}) => {
  return (
    <div className="page-container forecast-page">
      <section className="page-heading">
        <div>
          <div className="eyebrow">HYDROLOGICAL MONITORING</div>
          <h1>River Basin Flood Forecasting</h1>
          <p>
            Machine learning sequence predictions for Tamil Nadu river gauges. Generates next-hour water level projections based on validated telemetry.
          </p>
        </div>
      </section>

      {/* Responsive Flood Forecast Card */}
      <FloodForecastCard
        floodForecast={floodForecast}
        floodForecastLoading={floodForecastLoading}
        floodForecastError={floodForecastError}
        onRefresh={onRefresh}
        isOnline={isOnline}
      />

      {/* Explanatory Technical Notes Panel */}
      <section className="content-panel forecast-info-panel">
        <div className="panel-heading">
          <div>
            <h2>Hydrological Model &amp; Gauge Telemetry</h2>
            <p>Operational specifications and data integrity guidelines.</p>
          </div>
        </div>
        <div className="forecast-content">
          <div className="forecast-meta-grid">
            <div className="forecast-info-box">
              <h3>Sequence Architecture</h3>
              <p>
                River level forecasts utilize normalized rolling hourly observations. Any missing hours or non-monotonic timestamps invalidate inference to ensure safety.
              </p>
            </div>
            <div className="forecast-info-box">
              <h3>Baseline Verification</h3>
              <p>
                When historical data observations are used, outputs are explicitly flagged with notices indicating offline/replay status before deployment.
              </p>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
};
