"""
PranaMesh 2070 — PyTorch 6-Hour Thermal & Grid-Stress Forecaster.

Uses a lightweight LSTM + MLP architecture trained deterministically at startup
on physics-informed synthetic cooling/curtailment dynamics so predictions are
smooth, calibrated (0.0 - 1.0), fast (<5ms CPU), and require zero external files.
"""
from __future__ import annotations

from collections import deque
from typing import Deque, Dict, List

import torch
import torch.nn as nn

from app.schemas import NodeTelemetry, RiskForecast


class PranaRiskLSTM(nn.Module):
    """Lightweight LSTM + MLP head forecasting 6-hour thermal & curtailment risk."""

    def __init__(self, input_dim: int = 6, hidden_dim: int = 24) -> None:
        super().__init__()
        self.lstm = nn.LSTM(input_size=input_dim, hidden_size=hidden_dim, num_layers=1, batch_first=True)
        self.head = nn.Sequential(
            nn.Linear(hidden_dim, 24),
            nn.GELU(),
            nn.Linear(24, 8),  # [thermal_6h, curtailment_6h, trajectory h+1..h+6]
            nn.Sigmoid(),
        )

    def forward(self, seq: torch.Tensor) -> torch.Tensor:
        out, _ = self.lstm(seq)
        return self.head(out[:, -1, :])


class RiskForecaster:
    def __init__(self, seq_len: int = 6) -> None:
        torch.manual_seed(2070)
        torch.set_num_threads(1)
        self.seq_len = seq_len
        self.model = PranaRiskLSTM(input_dim=6, hidden_dim=24)
        self._histories: Dict[str, Deque[List[float]]] = {}
        self._calibrate_weights()
        self.model.eval()

    def _feature_vec(self, tel: NodeTelemetry) -> List[float]:
        temp_n = max(0.0, min(1.0, (tel.temperature_c - 5.0) / 48.0))
        wind_n = max(0.0, min(1.0, tel.wind_speed_kmh / 50.0))
        solar_n = max(0.0, min(1.0, tel.shortwave_radiation_wm2 / 1000.0))
        carbon_n = max(0.0, min(1.0, (tel.carbon_intensity_gco2 or 250.0) / 650.0))
        cpu_n = max(0.0, min(1.0, tel.cpu_percent / 100.0))
        volt_dev = max(0.0, min(1.0, abs(tel.estimated_voltage_pu - 1.0) / 0.12))
        return [temp_n, wind_n, solar_n, carbon_n, cpu_n, volt_dev]

    def _physics_targets(self, x: torch.Tensor) -> torch.Tensor:
        """Compute physics-grounded target probabilities for calibrating the LSTM."""
        temp_n, wind_n, solar_n, carbon_n, cpu_n, volt_dev = (
            x[..., 0],
            x[..., 1],
            x[..., 2],
            x[..., 3],
            x[..., 4],
            x[..., 5],
        )
        # Focus on latest step plus mild trend from sequence
        last_t = temp_n[:, -1]
        trend_t = temp_n[:, -1] - temp_n[:, 0]
        last_w = wind_n[:, -1]
        last_s = solar_n[:, -1]
        last_c = carbon_n[:, -1]
        last_cpu = cpu_n[:, -1]
        last_v = volt_dev[:, -1]

        thermal = torch.clamp(
            0.78 * last_t + 0.18 * last_cpu + 0.16 * last_v + 0.12 * trend_t - 0.10 * last_w,
            0.03,
            0.99,
        )
        curtail = torch.clamp(
            0.55 * last_s + 0.25 * (1.0 - last_c) + 0.18 * last_v + 0.10 * last_w - 0.12 * last_cpu,
            0.03,
            0.98,
        )
        composite = torch.clamp(0.68 * thermal + 0.22 * curtail + 0.14 * last_c, 0.03, 0.99)
        traj = []
        for h in range(1, 7):
            drift = 0.028 * h * (last_t - 0.45) + 0.015 * h * trend_t + 0.02 * (h / 6.0) * last_v
            traj.append(torch.clamp(composite + drift, 0.03, 0.99))
        return torch.stack([thermal, curtail, *traj], dim=-1)

    def _calibrate_weights(self) -> None:
        """Fast physics-informed supervised calibration (~40ms on CPU at startup)."""
        optimizer = torch.optim.Adam(self.model.parameters(), lr=0.03)
        loss_fn = nn.MSELoss()
        self.model.train()
        batch = torch.rand(128, self.seq_len, 6)
        # Add realistic temperature drift sequences
        drift = torch.linspace(-0.08, 0.08, self.seq_len).view(1, self.seq_len, 1)
        signs = torch.randint(0, 2, (128, 1, 1)).float() * 2.0 - 1.0
        batch[:, :, 0:1] = torch.clamp(batch[:, :, 0:1] + drift * signs, 0.0, 1.0)
        targets = self._physics_targets(batch)

        for _ in range(90):
            optimizer.zero_grad()
            preds = self.model(batch)
            loss = loss_fn(preds, targets)
            loss.backward()
            optimizer.step()

    def predict(self, tel: NodeTelemetry) -> RiskForecast:
        feat = self._feature_vec(tel)
        buf = self._histories.get(tel.node_id)
        if buf is None:
            buf = deque([feat] * self.seq_len, maxlen=self.seq_len)
            self._histories[tel.node_id] = buf
        else:
            buf.append(feat)

        seq_tensor = torch.tensor([list(buf)], dtype=torch.float32)
        with torch.no_grad():
            raw = self.model(seq_tensor)[0].tolist()

        # Blend slight direct physics guard so extreme shocks (>40C / voltage sag) react immediately
        direct_thermal = max(0.0, min(1.0, (tel.temperature_c - 18.0) / 28.0 + (0.12 if tel.shock_type == "heatwave" else 0.0)))
        direct_curtail = max(0.0, min(1.0, tel.shortwave_radiation_wm2 / 1100.0 + (0.28 if tel.shock_type == "curtailment" else 0.0)))
        direct_volt = 0.25 if tel.shock_type == "voltage_sag" else 0.0

        thermal_6h = round(max(0.01, min(0.99, 0.55 * raw[0] + 0.45 * direct_thermal + direct_volt * 0.5)), 3)
        curtail_6h = round(max(0.01, min(0.99, 0.65 * raw[1] + 0.35 * direct_curtail)), 3)
        carbon_norm = max(0.0, min(1.0, (tel.carbon_intensity_gco2 or 250.0) / 650.0))
        composite_6h = round(
            max(0.01, min(0.99, 0.62 * thermal_6h + 0.20 * curtail_6h + 0.18 * carbon_norm + direct_volt)),
            3,
        )

        trajectory = [
            round(max(0.02, min(0.99, 0.6 * raw[2 + i] + 0.4 * composite_6h + (i * 0.012 if tel.shock_active else 0.0))), 3)
            for i in range(6)
        ]

        if composite_6h >= 0.85 or tel.temperature_c >= 42.0:
            power_cap = 35
        elif composite_6h >= 0.72 or tel.temperature_c >= 39.0:
            power_cap = 60
        elif curtail_6h >= 0.65:
            power_cap = 95
        else:
            power_cap = 100

        return RiskForecast(
            node_id=tel.node_id,
            horizon_hours=6,
            thermal_risk_6h=thermal_6h,
            curtailment_risk_6h=curtail_6h,
            composite_risk_6h=composite_6h,
            recommended_max_power_cap_pct=power_cap,
            trajectory_6h=trajectory,
            model_name="PranaRiskLSTM-v1",
        )
