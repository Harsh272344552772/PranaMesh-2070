"""
PranaMesh 2070 — Real-Time External Telemetry, Geolocation & Container Ingestion.

Zero mocked APIs (all free, no API key required):
  1. Open-Meteo Weather & Solar API: https://api.open-meteo.com/v1/forecast
  2. Open-Meteo Air Quality API: https://air-quality-api.open-meteo.com/v1/air-quality
  3. UK National Grid Carbon Intensity API: https://api.carbonintensity.org.uk/intensity
  4. IP Geolocation API: https://ipwho.is/ (fallback: https://get.geojs.io/v1/ip/geo.json)
  5. Reverse Geocoding API: https://api.bigdatacloud.net/data/reverse-geocode-client
  6. psutil + Docker worker HTTP /status endpoints: real process-scoped CPU %, RAM %, latency.
"""
from __future__ import annotations

import asyncio
import logging
import math
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
import psutil

from app.config import REGIONS, REGION_ORDER, settings
from app.schemas import NodeTelemetry, ShockRequest

logger = logging.getLogger("pranamesh.ingestion")

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_AQI_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
UK_CARBON_URL = "https://api.carbonintensity.org.uk/intensity"
IP_GEO_PRIMARY_URL = "https://ipwho.is/"
IP_GEO_FALLBACK_URL = "https://get.geojs.io/v1/ip/geo.json"
REVERSE_GEO_URL = "https://api.bigdatacloud.net/data/reverse-geocode-client"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two lat/lon coordinates in kilometers."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return round(2.0 * r * math.asin(math.sqrt(a)), 1)


def estimate_fiber_rtt_ms(distance_km: float) -> float:
    """Physics-grounded fiber round-trip latency (~0.01ms/km round-trip in glass + 2ms hops)."""
    return round(2.0 + distance_km * 0.012, 1)


class TelemetryIngestor:
    def __init__(self) -> None:
        self._weather_cache: Dict[str, Dict[str, Any]] = {}
        self._aqi_cache: Dict[str, Dict[str, Any]] = {}
        self._carbon_cache: Dict[str, Any] = {}
        self._last_external_poll_ts: float = 0.0
        self._active_shocks: Dict[str, Dict[str, Any]] = {}
        self._local_gps: Optional[Dict[str, Any]] = None
        self._feed_status: Dict[str, Dict[str, Any]] = {}
        psutil.cpu_percent(interval=None)

    def _record_feed(
        self,
        feed_id: str,
        label: str,
        endpoint: str,
        ok: bool,
        latency_ms: float,
        http_code: Optional[int] = None,
        error: Optional[str] = None,
    ) -> None:
        self._feed_status[feed_id] = {
            "id": feed_id,
            "label": label,
            "endpoint": endpoint,
            "status": "live" if ok else "degraded",
            "http_code": http_code,
            "latency_ms": round(latency_ms, 1),
            "last_updated": datetime.now(timezone.utc).isoformat(),
            "error": error[:140] if error else None,
        }

    def get_feed_status(self) -> Dict[str, Dict[str, Any]]:
        return dict(self._feed_status)

    def set_local_gps(self, lat: float, lon: float, label: str, source: str = "browser-gps-live") -> None:
        prev = self._local_gps or {}
        self._local_gps = {
            "latitude": round(lat, 4),
            "longitude": round(lon, 4),
            "label": label[:64],
            "city": prev.get("city"),
            "region": prev.get("region"),
            "country": prev.get("country"),
            "timezone": prev.get("timezone"),
            "source": source,
            "temperature_c": prev.get("temperature_c"),
            "wind_speed_kmh": prev.get("wind_speed_kmh"),
            "shortwave_radiation_wm2": prev.get("shortwave_radiation_wm2"),
            "us_aqi": prev.get("us_aqi"),
            "pm2_5": prev.get("pm2_5"),
            "nearest_node": prev.get("nearest_node"),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self._recompute_nearest_node()

    def _recompute_nearest_node(self) -> None:
        if not self._local_gps:
            return
        lat, lon = self._local_gps["latitude"], self._local_gps["longitude"]
        dists = {
            nid: haversine_km(lat, lon, REGIONS[nid].latitude, REGIONS[nid].longitude)
            for nid in REGION_ORDER
        }
        nearest = min(dists, key=lambda k: dists[k])
        self._local_gps["nearest_node"] = nearest
        self._local_gps["nearest_distance_km"] = dists[nearest]

    def get_local_gps(self) -> Optional[Dict[str, Any]]:
        return dict(self._local_gps) if self._local_gps else None

    async def refresh_ip_geo_if_needed(self, client: httpx.AsyncClient) -> None:
        """Auto-detects live operator geolocation via free IP geo APIs when GPS is not active."""
        if self._local_gps and self._local_gps.get("source") == "browser-gps-live":
            return
        t0 = time.perf_counter()
        try:
            resp = await client.get(IP_GEO_PRIMARY_URL, timeout=6.0)
            elapsed = (time.perf_counter() - t0) * 1000.0
            resp.raise_for_status()
            data = resp.json()
            if data.get("success", True) and "latitude" in data and "longitude" in data:
                city = str(data.get("city") or "Unknown City")
                region = str(data.get("region") or "")
                country = str(data.get("country") or "")
                tz_obj = data.get("timezone")
                tz_id = tz_obj.get("id") if isinstance(tz_obj, dict) else str(tz_obj or "UTC")
                self._local_gps = {
                    "latitude": round(float(data["latitude"]), 4),
                    "longitude": round(float(data["longitude"]), 4),
                    "label": f"{city}, {country}".strip(", "),
                    "city": city,
                    "region": region,
                    "country": country,
                    "timezone": tz_id,
                    "source": "ipwho.is-live",
                    "temperature_c": self._local_gps.get("temperature_c") if self._local_gps else None,
                    "wind_speed_kmh": self._local_gps.get("wind_speed_kmh") if self._local_gps else None,
                    "shortwave_radiation_wm2": self._local_gps.get("shortwave_radiation_wm2") if self._local_gps else None,
                    "us_aqi": self._local_gps.get("us_aqi") if self._local_gps else None,
                    "pm2_5": self._local_gps.get("pm2_5") if self._local_gps else None,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
                self._recompute_nearest_node()
                self._record_feed("ip_geo", "IP Geolocation", IP_GEO_PRIMARY_URL, True, elapsed, resp.status_code)
                await self.refresh_local_gps_weather(client)
                return
            raise ValueError(f"ipwho.is returned non-success: {data.get('message')}")
        except Exception as exc:
            logger.debug("ipwho.is failed, trying geojs.io fallback: %s", exc)

        # Fallback: GeoJS
        t1 = time.perf_counter()
        try:
            resp = await client.get(IP_GEO_FALLBACK_URL, timeout=6.0)
            elapsed = (time.perf_counter() - t1) * 1000.0
            resp.raise_for_status()
            data = resp.json()
            city = str(data.get("city") or "Unknown City")
            region = str(data.get("region") or "")
            country = str(data.get("country") or "")
            self._local_gps = {
                "latitude": round(float(data["latitude"]), 4),
                "longitude": round(float(data["longitude"]), 4),
                "label": f"{city}, {country}".strip(", "),
                "city": city,
                "region": region,
                "country": country,
                "timezone": str(data.get("timezone") or "UTC"),
                "source": "geojs.io-live",
                "temperature_c": self._local_gps.get("temperature_c") if self._local_gps else None,
                "wind_speed_kmh": self._local_gps.get("wind_speed_kmh") if self._local_gps else None,
                "shortwave_radiation_wm2": self._local_gps.get("shortwave_radiation_wm2") if self._local_gps else None,
                "us_aqi": self._local_gps.get("us_aqi") if self._local_gps else None,
                "pm2_5": self._local_gps.get("pm2_5") if self._local_gps else None,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            self._recompute_nearest_node()
            self._record_feed("ip_geo", "IP Geolocation", IP_GEO_FALLBACK_URL, True, elapsed, resp.status_code)
            await self.refresh_local_gps_weather(client)
        except Exception as exc:
            elapsed = (time.perf_counter() - t1) * 1000.0
            self._record_feed("ip_geo", "IP Geolocation", IP_GEO_FALLBACK_URL, False, elapsed, None, str(exc))

    async def reverse_geocode_gps(self, client: httpx.AsyncClient) -> None:
        """Resolves city, region, and country for live browser GPS coordinates."""
        if not self._local_gps:
            return
        t0 = time.perf_counter()
        try:
            resp = await client.get(
                REVERSE_GEO_URL,
                params={
                    "latitude": self._local_gps["latitude"],
                    "longitude": self._local_gps["longitude"],
                    "localityLanguage": "en",
                },
                timeout=6.0,
            )
            elapsed = (time.perf_counter() - t0) * 1000.0
            resp.raise_for_status()
            data = resp.json()
            city = str(data.get("city") or data.get("locality") or "Live GPS")
            region = str(data.get("principalSubdivision") or "")
            country = str(data.get("countryName") or "")
            self._local_gps["city"] = city
            self._local_gps["region"] = region
            self._local_gps["country"] = country
            self._local_gps["label"] = f"{city}, {country}".strip(", ")
            self._record_feed("reverse_geo", "Reverse Geocoding", REVERSE_GEO_URL, True, elapsed, resp.status_code)
        except Exception as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            self._record_feed("reverse_geo", "Reverse Geocoding", REVERSE_GEO_URL, False, elapsed, None, str(exc))

    async def refresh_local_gps_weather(self, client: httpx.AsyncClient) -> None:
        if not self._local_gps:
            return
        lat, lon = self._local_gps["latitude"], self._local_gps["longitude"]
        try:
            w_task = client.get(
                OPEN_METEO_URL,
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,wind_speed_10m,shortwave_radiation",
                    "timezone": "UTC",
                },
                timeout=6.0,
            )
            a_task = client.get(
                OPEN_METEO_AQI_URL,
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "us_aqi,pm2_5,pm10",
                    "timezone": "UTC",
                },
                timeout=6.0,
            )
            w_resp, a_resp = await asyncio.gather(w_task, a_task, return_exceptions=True)
            if isinstance(w_resp, httpx.Response) and w_resp.is_success:
                cur = w_resp.json().get("current", {})
                if "temperature_2m" in cur:
                    self._local_gps["temperature_c"] = round(float(cur["temperature_2m"]), 1)
                    self._local_gps["wind_speed_kmh"] = round(float(cur.get("wind_speed_10m", 0.0)), 1)
                    self._local_gps["shortwave_radiation_wm2"] = round(float(cur.get("shortwave_radiation", 0.0)), 1)
            if isinstance(a_resp, httpx.Response) and a_resp.is_success:
                cur_a = a_resp.json().get("current", {})
                if cur_a.get("us_aqi") is not None:
                    self._local_gps["us_aqi"] = round(float(cur_a["us_aqi"]), 0)
                if cur_a.get("pm2_5") is not None:
                    self._local_gps["pm2_5"] = round(float(cur_a["pm2_5"]), 1)
            self._local_gps["updated_at"] = datetime.now(timezone.utc).isoformat()
        except Exception as exc:
            logger.debug("Local GPS Open-Meteo poll failed: %s", exc)

    async def _fetch_open_meteo(self, client: httpx.AsyncClient, node_id: str) -> None:
        spec = REGIONS[node_id]
        params = {
            "latitude": spec.latitude,
            "longitude": spec.longitude,
            "current": "temperature_2m,wind_speed_10m,shortwave_radiation",
            "hourly": "temperature_2m,shortwave_radiation",
            "forecast_days": 1,
            "timezone": "UTC",
        }
        t0 = time.perf_counter()
        try:
            resp = await client.get(OPEN_METEO_URL, params=params)
            elapsed = (time.perf_counter() - t0) * 1000.0
            resp.raise_for_status()
            data = resp.json()
            current = data.get("current", {})
            if "temperature_2m" not in current:
                raise ValueError("Missing temperature_2m in Open-Meteo response")
            self._weather_cache[node_id] = {
                "temperature_c": float(current["temperature_2m"]),
                "wind_speed_kmh": max(0.0, float(current.get("wind_speed_10m", 0.0))),
                "shortwave_radiation_wm2": max(0.0, float(current.get("shortwave_radiation", 0.0))),
                "hourly_temp": [float(x) for x in (data.get("hourly", {}).get("temperature_2m") or [])[:6]],
                "hourly_solar": [float(x) for x in (data.get("hourly", {}).get("shortwave_radiation") or [])[:6]],
                "weather_source": "open-meteo-live",
                "fetched_at": time.time(),
            }
            self._record_feed("open_meteo_weather", "Open-Meteo Weather & Solar", OPEN_METEO_URL, True, elapsed, resp.status_code)
        except Exception as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            logger.warning("Open-Meteo poll failed for %s: %s", node_id, exc)
            self._record_feed("open_meteo_weather", "Open-Meteo Weather & Solar", OPEN_METEO_URL, False, elapsed, None, str(exc))
            if node_id in self._weather_cache:
                self._weather_cache[node_id]["weather_source"] = "open-meteo-cached"
            else:
                self._weather_cache[node_id] = {
                    "temperature_c": 28.0 if node_id != "london" else 14.0,
                    "wind_speed_kmh": 0.0,
                    "shortwave_radiation_wm2": 0.0,
                    "hourly_temp": [],
                    "hourly_solar": [],
                    "weather_source": "open-meteo-unreachable",
                    "fetched_at": 0.0,
                }

    async def _fetch_air_quality(self, client: httpx.AsyncClient, node_id: str) -> None:
        spec = REGIONS[node_id]
        t0 = time.perf_counter()
        try:
            resp = await client.get(
                OPEN_METEO_AQI_URL,
                params={
                    "latitude": spec.latitude,
                    "longitude": spec.longitude,
                    "current": "us_aqi,pm2_5,pm10",
                    "timezone": "UTC",
                },
                timeout=6.0,
            )
            elapsed = (time.perf_counter() - t0) * 1000.0
            resp.raise_for_status()
            cur = resp.json().get("current", {})
            self._aqi_cache[node_id] = {
                "us_aqi": float(cur["us_aqi"]) if cur.get("us_aqi") is not None else None,
                "pm2_5": float(cur["pm2_5"]) if cur.get("pm2_5") is not None else None,
                "pm10": float(cur["pm10"]) if cur.get("pm10") is not None else None,
                "aqi_source": "open-meteo-aqi-live",
            }
            self._record_feed("open_meteo_aqi", "Open-Meteo Air Quality", OPEN_METEO_AQI_URL, True, elapsed, resp.status_code)
        except Exception as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            self._record_feed("open_meteo_aqi", "Open-Meteo Air Quality", OPEN_METEO_AQI_URL, False, elapsed, None, str(exc))
            if node_id in self._aqi_cache:
                self._aqi_cache[node_id]["aqi_source"] = "open-meteo-aqi-cached"

    async def _fetch_uk_carbon(self, client: httpx.AsyncClient) -> None:
        t0 = time.perf_counter()
        try:
            resp = await client.get(UK_CARBON_URL)
            elapsed = (time.perf_counter() - t0) * 1000.0
            resp.raise_for_status()
            payload = resp.json()
            entries = payload.get("data", [])
            if not entries:
                raise ValueError("Empty data array from UK Carbon Intensity API")
            intensity = entries[0].get("intensity", {})
            value = intensity.get("actual")
            if value is None:
                value = intensity.get("forecast")
            if value is None:
                raise ValueError("No actual/forecast carbon intensity value")
            self._carbon_cache = {
                "carbon_intensity_gco2": float(value),
                "carbon_index": str(intensity.get("index", "moderate")),
                "carbon_source": "uk-carbon-api-live",
                "fetched_at": time.time(),
            }
            self._record_feed("uk_carbon", "UK National Grid Carbon", UK_CARBON_URL, True, elapsed, resp.status_code)
        except Exception as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            logger.warning("UK Carbon Intensity API failed: %s", exc)
            self._record_feed("uk_carbon", "UK National Grid Carbon", UK_CARBON_URL, False, elapsed, None, str(exc))
            if self._carbon_cache:
                self._carbon_cache["carbon_source"] = "uk-carbon-api-cached"
            else:
                self._carbon_cache = {
                    "carbon_intensity_gco2": None,
                    "carbon_index": "unknown",
                    "carbon_source": "uk-carbon-api-unreachable",
                    "fetched_at": 0.0,
                }

    async def refresh_weather_all(self, client: httpx.AsyncClient) -> None:
        tasks = [self._fetch_open_meteo(client, node_id) for node_id in REGION_ORDER]
        tasks += [self._fetch_air_quality(client, node_id) for node_id in REGION_ORDER]
        if self._local_gps:
            tasks.append(self.refresh_local_gps_weather(client))
        await asyncio.gather(*tasks, return_exceptions=True)
        self._last_external_poll_ts = time.time()

    async def refresh_carbon(self, client: httpx.AsyncClient) -> None:
        await self._fetch_uk_carbon(client)

    async def refresh_external_if_due(self, client: httpx.AsyncClient, force: bool = False) -> None:
        now = time.time()
        if not force and self._weather_cache and (now - self._last_external_poll_ts) < settings.external_poll_interval_seconds:
            return
        await self.refresh_weather_all(client)
        await self.refresh_carbon(client)

    def set_shock(self, req: ShockRequest) -> Dict[str, Any]:
        if req.shock_type == "clear":
            self._active_shocks.pop(req.node_id, None)
            return {"status": "cleared", "node_id": req.node_id}

        expires_at = time.time() + req.duration_seconds
        shock = {
            "node_id": req.node_id,
            "shock_type": req.shock_type,
            "temperature_delta_c": req.temperature_delta_c if req.shock_type == "heatwave" else 0.0,
            "expires_at": expires_at,
            "expires_at_iso": datetime.fromtimestamp(expires_at, tz=timezone.utc).isoformat(),
            "duration_seconds": req.duration_seconds,
        }
        self._active_shocks[req.node_id] = shock
        return shock

    def active_shocks(self) -> Dict[str, Dict[str, Any]]:
        now = time.time()
        expired = [k for k, v in self._active_shocks.items() if v["expires_at"] <= now]
        for k in expired:
            del self._active_shocks[k]
        return {
            k: {
                "node_id": v["node_id"],
                "shock_type": v["shock_type"],
                "temperature_delta_c": v["temperature_delta_c"],
                "remaining_seconds": max(0, int(v["expires_at"] - now)),
                "expires_at_iso": v["expires_at_iso"],
            }
            for k, v in self._active_shocks.items()
        }

    async def _poll_worker(self, client: httpx.AsyncClient, node_id: str) -> Dict[str, Any]:
        url = f"{settings.worker_url(node_id)}/status"
        try:
            resp = await client.get(url, timeout=3.0)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            logger.debug("Worker %s unreachable: %s", node_id, exc)
            return {
                "worker_status": "unreachable",
                "throttle_percent": 0,
                "cpu_percent": 0.0,
                "process_cpu_percent": 0.0,
                "ram_percent": 0.0,
                "ram_used_mb": 0.0,
                "active_jobs": 0,
                "total_iterations": 0,
                "avg_latency_ms": 0.0,
                "jobs": [],
            }

    def _derive_regional_carbon(self, solar_wm2: float, wind_kmh: float) -> Tuple[float, str]:
        renewable_relief = min(280.0, solar_wm2 * 0.28 + wind_kmh * 4.5)
        gco2 = max(120.0, 610.0 - renewable_relief)
        if gco2 < 200:
            idx = "low"
        elif gco2 < 360:
            idx = "moderate"
        elif gco2 < 480:
            idx = "high"
        else:
            idx = "very high"
        return round(gco2, 1), idx

    def _estimate_voltage_pu(
        self,
        temp_c: float,
        solar_wm2: float,
        cpu_percent: float,
        shock_type: Optional[str],
    ) -> float:
        if shock_type == "voltage_sag":
            return 0.90
        cooling_sag = max(0.0, (temp_c - 28.0) * 0.0032) + (cpu_percent / 100.0) * 0.015
        solar_boost = min(0.045, solar_wm2 / 22000.0)
        if shock_type == "curtailment":
            solar_boost = 0.068
        pu = 1.0 - cooling_sag + solar_boost
        return round(max(0.85, min(1.12, pu)), 3)

    async def collect_all(
        self, client: httpx.AsyncClient, force_external: bool = False
    ) -> Tuple[List[NodeTelemetry], Dict[str, List[Dict[str, Any]]], float, float]:
        await self.refresh_external_if_due(client, force=force_external)
        shocks = self.active_shocks()
        worker_results = await asyncio.gather(
            *(self._poll_worker(client, n) for n in REGION_ORDER),
            return_exceptions=False,
        )

        host_cpu = round(psutil.cpu_percent(interval=None), 1)
        host_ram = round(psutil.virtual_memory().percent, 1)
        now_dt = datetime.now(timezone.utc)
        gps = self._local_gps

        nodes: List[NodeTelemetry] = []
        worker_jobs_map: Dict[str, List[Dict[str, Any]]] = {}

        for node_id, worker in zip(REGION_ORDER, worker_results):
            spec = REGIONS[node_id]
            w = self._weather_cache.get(node_id, {})
            aqi = self._aqi_cache.get(node_id, {})
            shock = shocks.get(node_id)
            shock_type = shock["shock_type"] if shock else None
            delta_c = float(shock["temperature_delta_c"]) if shock else 0.0

            base_temp = float(w.get("temperature_c", 22.0))
            eff_temp = round(base_temp + delta_c, 2)
            wind_kmh = round(float(w.get("wind_speed_kmh", 0.0)), 1)
            solar_wm2 = round(float(w.get("shortwave_radiation_wm2", 0.0)), 1)
            if shock_type == "curtailment":
                solar_wm2 = max(solar_wm2, 920.0)

            if spec.has_uk_carbon_api and self._carbon_cache.get("carbon_intensity_gco2") is not None:
                carbon_gco2 = round(float(self._carbon_cache["carbon_intensity_gco2"]), 1)
                carbon_idx = str(self._carbon_cache.get("carbon_index", "moderate"))
                carbon_src = str(self._carbon_cache.get("carbon_source", "uk-carbon-api-live"))
            else:
                carbon_gco2, carbon_idx = self._derive_regional_carbon(solar_wm2, wind_kmh)
                carbon_src = "physics-derived" if not spec.has_uk_carbon_api else str(
                    self._carbon_cache.get("carbon_source", "uk-carbon-api-unreachable")
                )

            proc_cpu = worker.get("process_cpu_percent")
            cpu_pct = float(proc_cpu if proc_cpu is not None else worker.get("cpu_percent", 0.0))
            voltage_pu = self._estimate_voltage_pu(eff_temp, solar_wm2, cpu_pct, shock_type)

            dist_km: Optional[float] = None
            rtt_ms: Optional[float] = None
            if gps:
                dist_km = haversine_km(gps["latitude"], gps["longitude"], spec.latitude, spec.longitude)
                rtt_ms = estimate_fiber_rtt_ms(dist_km)

            node_tel = NodeTelemetry(
                node_id=node_id,  # type: ignore[arg-type]
                region_label=spec.region_label,
                latitude=spec.latitude,
                longitude=spec.longitude,
                timestamp=now_dt,
                temperature_c=eff_temp,
                wind_speed_kmh=wind_kmh,
                shortwave_radiation_wm2=solar_wm2,
                weather_source=str(w.get("weather_source", "open-meteo")),
                us_aqi=round(aqi["us_aqi"], 0) if aqi.get("us_aqi") is not None else None,
                pm2_5=round(aqi["pm2_5"], 1) if aqi.get("pm2_5") is not None else None,
                pm10=round(aqi["pm10"], 1) if aqi.get("pm10") is not None else None,
                aqi_source=str(aqi.get("aqi_source", "open-meteo-aqi")),
                distance_km=dist_km,
                est_fiber_rtt_ms=rtt_ms,
                carbon_intensity_gco2=carbon_gco2,
                carbon_index=carbon_idx,
                carbon_source=carbon_src,
                estimated_voltage_pu=voltage_pu,
                cpu_percent=round(cpu_pct, 1),
                ram_percent=round(float(worker.get("ram_percent", 0.0)), 1),
                ram_used_mb=round(float(worker.get("ram_used_mb", 0.0)), 1),
                worker_status=worker.get("worker_status", "unreachable"),
                throttle_percent=int(worker.get("throttle_percent", 0)),
                active_jobs=int(worker.get("active_jobs", 0)),
                total_iterations=int(worker.get("total_iterations", 0)),
                avg_latency_ms=round(float(worker.get("avg_latency_ms", 0.0)), 2),
                shock_active=shock is not None,
                shock_delta_c=delta_c,
                shock_type=shock_type,
            )
            nodes.append(node_tel)
            worker_jobs_map[node_id] = list(worker.get("jobs") or [])

        return nodes, worker_jobs_map, host_cpu, host_ram
