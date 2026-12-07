import React from "react";
import type { FloodForecast } from "../types";

interface FloodForecastCardProps {
  floodForecast: FloodForecast | null;
  floodForecastLoading: boolean;
  floodForecastError: string;
  onRefresh: () => void;
  isOnline: boolean;
}

export const FloodForecastCard: React.FC<FloodForecastCardProps> = ({
  floodForecast,
  floodForecastLoading,
  floodForecastError,
  onRefresh,
  isOnline,
}) => {
  return (
    <section className="content-panel forecast-panel" aria-labelledby="forecast-title">
      <div className="panel-heading">
        <div>
          <h2 id="forecast-title">Flood Forecast</h2>
          <p>
            Experimental next-hour river-level estimate from the latest validated hourly readings.
          </p>
        </div>
        <button
          className="refresh-button"
          onClick={onRefresh}
          disabled={floodForecastLoading || !isOnline}
          title={isOnline ? "Refresh forecast data" : "Network connection required"}
        >
          {floodForecastLoading ? "Checking..." : "Refresh forecast"}
        </button>
      </div>

      <div className="forecast-content" aria-live="polite">
        {floodForecastLoading ? (
          <p className="forecast-message">Checking for a usable hourly river-level sequence...</p>
        ) : floodForecastError ? (
          <p className="forecast-message error" role="alert">
            Forecast unavailable: {floodForecastError}
          </p>
        ) : floodForecast ? (
          <>
            {floodForecast.is_historical && (
              <p className="forecast-message historical" role="status">
                {floodForecast.notice} Refresh the Phase 2 river observations before operational use.
              </p>
            )}
            <div className="forecast-result">
              <div className="forecast-primary-column">
                <span className="forecast-label">Predicted water level</span>
                <div className="forecast-value-display">
                  <strong>{floodForecast.predicted_water_level.toFixed(3)}</strong>
                  <span className="forecast-unit">{floodForecast.unit}</span>
                </div>
              </div>
              <div className="forecast-meta-column">
                <dl className="forecast-meta-list">
                  <div className="forecast-meta-item">
                    <dt>River gauge</dt>
                    <dd>{floodForecast.station_id}</dd>
                  </div>
                  <div className="forecast-meta-item">
                    <dt>Observed through</dt>
                    <dd>{floodForecast.observed_through}</dd>
                  </div>
                  <div className="forecast-meta-item">
                    <dt>Forecast target</dt>
                    <dd>{floodForecast.target_timestamp}</dd>
                  </div>
                  <div className="forecast-meta-item">
                    <dt>Model</dt>
                    <dd>
                      {floodForecast.model.name} v{floodForecast.model.version}
                    </dd>
                  </div>
                </dl>
              </div>
            </div>
          </>
        ) : (
          <p className="forecast-message">No forecast is available.</p>
        )}
      </div>
    </section>
  );
};
