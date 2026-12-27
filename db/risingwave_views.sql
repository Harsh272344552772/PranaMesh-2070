-- PranaMesh 2070 — RisingWave Streaming SQL & PostgreSQL-Compatible Views
-- Run directly on RisingWave (Apache 2.0, port 4566) via asyncpg/psycopg2
-- OR seamlessly on PostgreSQL 16 as standard views/materialized queries.

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_node_energy_window AS
SELECT
    node_id,
    date_trunc('minute', recorded_at) AS window_start,
    COUNT(*) AS sample_count,
    ROUND(AVG(temperature_c)::numeric, 2) AS avg_temp_c,
    ROUND(MAX(temperature_c)::numeric, 2) AS peak_temp_c,
    ROUND(AVG(shortwave_radiation_wm2)::numeric, 1) AS avg_solar_wm2,
    ROUND(AVG(COALESCE(carbon_intensity_gco2, 0))::numeric, 1) AS avg_carbon_gco2,
    ROUND(AVG(cpu_percent)::numeric, 1) AS avg_cpu_pct,
    ROUND(AVG(composite_risk_6h)::numeric, 3) AS avg_risk_6h,
    SUM(CASE WHEN shock_active THEN 1 ELSE 0 END) AS shock_hits
FROM telemetry_logs
GROUP BY node_id, date_trunc('minute', recorded_at);

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_thermal_anomalies AS
SELECT
    recorded_at,
    node_id,
    temperature_c,
    composite_risk_6h,
    carbon_intensity_gco2,
    shock_active
FROM telemetry_logs
WHERE temperature_c >= 40.0
   OR composite_risk_6h >= 0.72
   OR shock_active = TRUE;

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_region_arbitrage_rank AS
SELECT
    node_id,
    ROUND((
        0.45 * AVG(composite_risk_6h)
        + 0.35 * (AVG(COALESCE(carbon_intensity_gco2, 250)) / 650.0)
        + 0.20 * (AVG(cpu_percent) / 100.0)
    )::numeric, 4) AS dispatch_cost_score,
    ROUND(AVG(COALESCE(carbon_intensity_gco2, 0))::numeric, 1) AS avg_carbon_gco2,
    ROUND(AVG(temperature_c)::numeric, 2) AS avg_temp_c,
    COUNT(*) AS window_samples
FROM telemetry_logs
WHERE recorded_at >= NOW() - INTERVAL '15 minutes'
GROUP BY node_id;
