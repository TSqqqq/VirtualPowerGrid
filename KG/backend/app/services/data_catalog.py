"""Indexed access to all telemetry rows in the four station datasets.

The CSV files are intentionally read once at service startup.  The replay
engine then only performs list lookups, which keeps each real-time frame fast
while still accounting for every source row over a complete replay.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


DATASET_TO_LOCATION = {
    "EV_Dataset_Highway.csv": "HIGHWAY",
    "EV_Dataset_Residential.csv": "RESIDENTIAL",
    "EV_Dataset_Office.csv": "OFFICE",
    "EV_Dataset_Commercial.csv": "COMMERCIAL",
}

LOCATION_TO_STATION = {
    "HIGHWAY": "Station_1",
    "RESIDENTIAL": "Station_2",
    "OFFICE": "Station_3",
    "COMMERCIAL": "Station_4",
}

REQUIRED_COLUMNS = {
    "Episode_ID",
    "Charger_ID",
    "TimeOfDay_s",
    "Battery_Capacity_kWh",
    "Voltage_V",
    "Current_A",
    "Power_kW",
    "SOC_percent",
    "Rated_Power_kW",
    "Charger_Type_Code",
    "Target_SOC_percent",
    "Planned_Stay_h",
    "Actual_Stay_h",
    "Parking_Grace_h",
    "Tariff_CNY_per_kWh",
    "DayType_Code",
    "Weather_Code",
    "Holiday_Flag",
    "Human_Interference_Flag",
    "Departure_Code",
    "Overstay_s",
    "Charger_Voltage_Class_V",
}


@dataclass(frozen=True, slots=True)
class TelemetryRow:
    dataset: str
    location: str
    station_id: str
    episode_id: str
    source_charger_id: str
    time_of_day_s: float
    battery_capacity_kwh: float
    voltage_v: float
    current_a: float
    power_kw: float
    soc_percent: float
    rated_power_kw: float
    charger_type_code: int
    target_soc_percent: float
    planned_stay_h: float
    actual_stay_h: float
    parking_grace_h: float
    tariff_cny_per_kwh: float
    day_type_code: int
    weather_code: int
    holiday_flag: int
    human_interference_flag: int
    departure_code: int
    overstay_s: float
    charger_voltage_class_v: float
    source_index: int
    carbon_intensity: float | None = None

    @property
    def key(self) -> tuple[str, str]:
        return self.episode_id, self.source_charger_id

    @property
    def is_active(self) -> bool:
        return self.power_kw > 0.01

    def as_attributes(self) -> dict[str, object]:
        return {
            "dataset": self.dataset,
            "location": self.location,
            "station_id": self.station_id,
            "episode_id": self.episode_id,
            "source_charger_id": self.source_charger_id,
            "time_of_day_s": self.time_of_day_s,
            "battery_capacity_kWh": self.battery_capacity_kwh,
            "voltage_V": self.voltage_v,
            "current_A": self.current_a,
            "power_kW": self.power_kw,
            "soc_percent": self.soc_percent,
            "rated_power_kW": self.rated_power_kw,
            "charger_type_code": self.charger_type_code,
            "target_soc_percent": self.target_soc_percent,
            "planned_stay_h": self.planned_stay_h,
            "actual_stay_h": self.actual_stay_h,
            "parking_grace_h": self.parking_grace_h,
            "tariff_CNY_per_kWh": self.tariff_cny_per_kwh,
            "day_type_code": self.day_type_code,
            "weather_code": self.weather_code,
            "holiday_flag": self.holiday_flag,
            "human_interference_flag": self.human_interference_flag,
            "departure_code": self.departure_code,
            "overstay_s": self.overstay_s,
            "charger_voltage_class_V": self.charger_voltage_class_v,
            "carbon_intensity": self.carbon_intensity,
            "is_active": self.is_active,
        }


@dataclass(slots=True)
class DatasetStats:
    name: str
    location: str
    station_id: str
    rows: int = 0
    episodes: int = 0
    source_chargers: int = 0


class DataCatalog:
    """All-row, memory-indexed catalog for the four CSV files."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.rows: list[TelemetryRow] = []
        self.frames: list[list[TelemetryRow]] = []
        self.stats: list[DatasetStats] = []
        self._rows_by_session: dict[tuple[str, str, str], list[TelemetryRow]] = {}
        self._carbon_by_time: list[tuple[float, float]] = []
        self.total_rows = 0
        self.total_frames = 0
        self._load()

    @staticmethod
    def _number(row: dict[str, str], key: str, default: float = 0.0) -> float:
        try:
            return float(row.get(key, default))
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _integer(row: dict[str, str], key: str, default: int = 0) -> int:
        try:
            return int(float(row.get(key, default)))
        except (TypeError, ValueError):
            return default

    def _parse_row(
        self,
        row: dict[str, str],
        dataset: str,
        location: str,
        station_id: str,
        source_index: int,
    ) -> TelemetryRow:
        return TelemetryRow(
            dataset=dataset,
            location=location,
            station_id=station_id,
            episode_id=str(row.get("Episode_ID", "0")),
            source_charger_id=str(row.get("Charger_ID", "0")),
            time_of_day_s=self._number(row, "TimeOfDay_s"),
            battery_capacity_kwh=self._number(row, "Battery_Capacity_kWh"),
            voltage_v=self._number(row, "Voltage_V"),
            current_a=self._number(row, "Current_A"),
            power_kw=max(0.0, self._number(row, "Power_kW")),
            soc_percent=min(100.0, max(0.0, self._number(row, "SOC_percent"))),
            rated_power_kw=max(0.0, self._number(row, "Rated_Power_kW")),
            charger_type_code=self._integer(row, "Charger_Type_Code"),
            target_soc_percent=min(100.0, max(0.0, self._number(row, "Target_SOC_percent"))),
            planned_stay_h=max(0.0, self._number(row, "Planned_Stay_h")),
            actual_stay_h=max(0.0, self._number(row, "Actual_Stay_h")),
            parking_grace_h=max(0.0, self._number(row, "Parking_Grace_h")),
            tariff_cny_per_kwh=max(0.0, self._number(row, "Tariff_CNY_per_kWh")),
            day_type_code=self._integer(row, "DayType_Code"),
            weather_code=self._integer(row, "Weather_Code"),
            holiday_flag=self._integer(row, "Holiday_Flag"),
            human_interference_flag=self._integer(row, "Human_Interference_Flag"),
            departure_code=self._integer(row, "Departure_Code"),
            overstay_s=max(0.0, self._number(row, "Overstay_s")),
            charger_voltage_class_v=max(0.0, self._number(row, "Charger_Voltage_Class_V")),
            source_index=source_index,
            carbon_intensity=self._optional_number(row, "Carbon_Intensity"),
        )

    @staticmethod
    def _optional_number(row: dict[str, str], key: str) -> float | None:
        value = row.get(key)
        if value in (None, ""):
            return None
        try:
            return max(0.0, float(value))
        except (TypeError, ValueError):
            return None

    def _load(self) -> None:
        for filename, location in DATASET_TO_LOCATION.items():
            path = self.data_dir / filename
            if not path.exists():
                continue
            station_id = LOCATION_TO_STATION[location]
            dataset_rows: list[TelemetryRow] = []
            with path.open("r", encoding="utf-8", newline="") as file:
                reader = csv.DictReader(file)
                columns = set(reader.fieldnames or [])
                missing = REQUIRED_COLUMNS - columns
                if missing:
                    raise ValueError(f"{filename} 缺少字段: {sorted(missing)}")
                for index, raw_row in enumerate(reader):
                    dataset_rows.append(
                        self._parse_row(raw_row, filename, location, station_id, index)
                    )
            # CSV rows are already chronological in the supplied datasets, but
            # sorting makes the adapter robust to future files.
            dataset_rows.sort(key=lambda item: (item.time_of_day_s, item.source_index))
            self.rows.extend(dataset_rows)
            for item in dataset_rows:
                self._rows_by_session.setdefault(
                    (item.dataset, item.episode_id, item.source_charger_id), []
                ).append(item)
            episode_count = len({item.episode_id for item in dataset_rows})
            charger_count = len({item.source_charger_id for item in dataset_rows})
            self.stats.append(
                DatasetStats(
                    name=filename,
                    location=location,
                    station_id=station_id,
                    rows=len(dataset_rows),
                    episodes=episode_count,
                    source_chargers=charger_count,
                )
            )

        # A frame is a compact batch of source rows. With 60 replay frames this
        # uses every source row while keeping each WebSocket payload bounded.
        self.rows.sort(key=lambda item: (item.time_of_day_s, item.dataset, item.source_index))
        self.total_rows = len(self.rows)
        self._carbon_by_time = self._load_carbon_series()
        if self.total_rows:
            frame_size = max(1, (self.total_rows + 59) // 60)
            self.frames = [
                self.rows[start : start + frame_size]
                for start in range(0, self.total_rows, frame_size)
            ]
        self.total_frames = len(self.frames)

    def _load_carbon_series(self) -> list[tuple[float, float]]:
        """Read an optional carbon-intensity sidecar without requiring it."""
        candidates = (
            self.data_dir / "carbon_intensity.csv",
            self.data_dir / "carbon_intensity.json",
        )
        for path in candidates:
            if not path.exists():
                continue
            try:
                if path.suffix == ".json":
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    values = payload.items() if isinstance(payload, dict) else payload
                    return sorted((float(item[0]), float(item[1])) for item in values)
                with path.open("r", encoding="utf-8", newline="") as file:
                    reader = csv.DictReader(file)
                    return sorted(
                        (float(row.get("timestamp", row.get("time", 0))), float(row.get("carbon_intensity", row.get("value", 0))))
                        for row in reader
                    )
            except (TypeError, ValueError, OSError):
                continue
        return []

    def carbon_intensity_at(self, timestamp: float) -> float | None:
        if not self._carbon_by_time:
            return None
        value = self._carbon_by_time[0][1]
        for point_time, point_value in self._carbon_by_time:
            if point_time > timestamp:
                break
            value = point_value
        return max(0.0, value)

    def frame(self, index: int) -> list[TelemetryRow]:
        if not self.frames:
            return []
        return self.frames[index % len(self.frames)]

    def iter_frames(self) -> Iterator[list[TelemetryRow]]:
        yield from self.frames

    def station_summary(self) -> list[dict[str, object]]:
        return [
            {
                "station_id": item.station_id,
                "location": item.location,
                "dataset": item.name,
                "rows": item.rows,
                "episodes": item.episodes,
                "source_chargers": item.source_chargers,
            }
            for item in self.stats
        ]
