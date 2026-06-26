"""最佳充电站位置推荐 - 基于代价函数的细粒度坐标推荐。

数据来源: 仿真数据/data/深圳充电/UrbanEVST-EVCDP-v2/
    - inf.csv        : 1682 个充电站 (station_id, longitude, latitude, pile_count)
    - occupancy.csv  : 每小时每站占用桩数
    - e_price.csv    : 每小时每站电价

推荐决策: 代价函数直接排序, 无需训练模型
    cost_i = α·occupancy_rate_i + β·distance_km_i + γ·tariff_i + δ·carbon_factor_i
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np


@dataclass
class StationInfo:
    """充电站静态信息。"""

    station_id: str
    longitude: float
    latitude: float
    pile_count: int


@dataclass
class RecommendationResult:
    """单个候选站的推荐结果。"""

    station_id: str
    longitude: float
    latitude: float
    cost: float
    occupancy_rate: float
    distance_km: float
    tariff: float
    carbon_factor: float


class ChargingStationRecommender:
    """基于代价函数的充电站推荐器。

    cost_i = α·occupancy_rate + β·norm_distance + γ·norm_tariff + δ·norm_carbon
    """

    def __init__(
        self,
        stations: Dict[str, StationInfo],
        alpha: float = 1.0,
        beta: float = 0.5,
        gamma: float = 0.2,
        delta: float = 0.2,
        default_carbon_factor: float = 0.5,
    ):
        self.stations = stations
        self.alpha = alpha
        self.beta = beta
        self.gamma = gamma
        self.delta = delta
        self.default_carbon_factor = default_carbon_factor

    def recommend(
        self,
        user_lng: float,
        user_lat: float,
        occupancy: Dict[str, float],
        tariff: Dict[str, float],
        top_k: int = 5,
        candidate_k: int = 20,
    ) -> List[RecommendationResult]:
        """为用户推荐 Top-K 充电站。"""
        candidates = self._select_candidates(user_lng, user_lat, candidate_k)
        if not candidates:
            return []

        results: List[RecommendationResult] = []
        for station, dist_km in candidates:
            sid = station.station_id
            occ = float(occupancy.get(sid, 0.0))
            occ_rate = occ / max(station.pile_count, 1)
            t = float(tariff.get(sid, 0.0))
            carbon = self.default_carbon_factor
            results.append(
                RecommendationResult(
                    station_id=sid,
                    longitude=station.longitude,
                    latitude=station.latitude,
                    cost=0.0,
                    occupancy_rate=occ_rate,
                    distance_km=dist_km,
                    tariff=t,
                    carbon_factor=carbon,
                )
            )

        # 归一化到 [0, 1] 后加权求和
        max_dist = max(r.distance_km for r in results) or 1.0
        max_tariff = max(r.tariff for r in results) or 1.0
        max_carbon = max(r.carbon_factor for r in results) or 1.0

        for r in results:
            r.cost = (
                self.alpha * r.occupancy_rate
                + self.beta * (r.distance_km / max_dist)
                + self.gamma * (r.tariff / max_tariff)
                + self.delta * (r.carbon_factor / max_carbon)
            )

        results.sort(key=lambda r: r.cost)
        return results[:top_k]

    def _select_candidates(self, user_lng: float, user_lat: float, k: int) -> List[Tuple[StationInfo, float]]:
        """筛选距离用户最近的 K 个候选站。"""
        distances: List[Tuple[StationInfo, float]] = []
        for station in self.stations.values():
            dist = _haversine_km(user_lat, user_lng, station.latitude, station.longitude)
            distances.append((station, dist))
        distances.sort(key=lambda x: x[1])
        return distances[:k]


# ─── 数据加载 ─────────────────────────────────────────────────────────────────────


def load_station_info(inf_csv_path: str | Path) -> Dict[str, StationInfo]:
    """从 inf.csv 加载充电站静态信息。"""
    stations: Dict[str, StationInfo] = {}
    path = Path(inf_csv_path)
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sid = row["station_id"].strip()
            stations[sid] = StationInfo(
                station_id=sid,
                longitude=float(row["longitude"]),
                latitude=float(row["latitude"]),
                pile_count=int(row["pile_count"]),
            )
    return stations


def load_time_series_matrix(
    csv_path: str | Path, max_rows: int | None = None
) -> Tuple[List[str], List[str], np.ndarray]:
    """加载 occupancy.csv 或 e_price.csv 的时序矩阵。

    Returns:
        (timestamps, station_ids, matrix[时刻, 站点])
    """
    path = Path(csv_path)
    timestamps: List[str] = []
    rows_data: List[List[float]] = []
    station_ids: List[str] = []

    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        header = next(reader)
        station_ids = [col.strip() for col in header[1:]]

        for row in reader:
            timestamps.append(row[0])
            values = []
            for v in row[1:]:
                try:
                    values.append(float(v) if v.strip() else 0.0)
                except ValueError:
                    values.append(0.0)
            rows_data.append(values)
            if max_rows is not None and len(rows_data) >= max_rows:
                break

    matrix = np.array(rows_data, dtype=np.float32)
    return timestamps, station_ids, matrix


# ─── 评估入口 ─────────────────────────────────────────────────────────────────────


def run_recommendation_evaluation(
    inf_csv: str | Path,
    occupancy_csv: str | Path,
    e_price_csv: str | Path,
    top_k: int = 5,
    candidate_k: int = 20,
    num_samples: int = 100,
    alpha: float = 1.0,
    beta: float = 0.5,
    gamma: float = 0.2,
    delta: float = 0.2,
    seed: int = 42,
) -> List[Dict]:
    """运行推荐评估: 模拟用户请求, 输出 Top-K 推荐结果。"""
    rng = np.random.default_rng(seed)

    stations = load_station_info(inf_csv)
    timestamps, occ_sids, occ_matrix = load_time_series_matrix(occupancy_csv)
    _, price_sids, price_matrix = load_time_series_matrix(e_price_csv, max_rows=len(timestamps))

    recommender = ChargingStationRecommender(stations=stations, alpha=alpha, beta=beta, gamma=gamma, delta=delta)

    station_list = list(stations.values())
    num_times = len(timestamps)
    all_results: List[Dict] = []

    for _ in range(num_samples):
        t_idx = int(rng.integers(0, num_times))
        base = station_list[int(rng.integers(0, len(station_list)))]
        user_lng = base.longitude + rng.normal(0, 0.005)
        user_lat = base.latitude + rng.normal(0, 0.005)

        occ_dict: Dict[str, float] = {}
        for i, sid in enumerate(occ_sids):
            if i < occ_matrix.shape[1]:
                occ_dict[sid] = float(occ_matrix[t_idx, i])

        tariff_dict: Dict[str, float] = {}
        for i, sid in enumerate(price_sids):
            if i < price_matrix.shape[1] and t_idx < price_matrix.shape[0]:
                tariff_dict[sid] = float(price_matrix[t_idx, i])

        recs = recommender.recommend(
            user_lng=user_lng,
            user_lat=user_lat,
            occupancy=occ_dict,
            tariff=tariff_dict,
            top_k=top_k,
            candidate_k=candidate_k,
        )

        all_results.append(
            {
                "timestamp": timestamps[t_idx],
                "user_lng": round(user_lng, 6),
                "user_lat": round(user_lat, 6),
                "recommendations": [
                    {
                        "rank": rank + 1,
                        "station_id": r.station_id,
                        "longitude": r.longitude,
                        "latitude": r.latitude,
                        "cost": round(r.cost, 4),
                        "occupancy_rate": round(r.occupancy_rate, 4),
                        "distance_km": round(r.distance_km, 4),
                        "tariff": round(r.tariff, 4),
                        "carbon_factor": round(r.carbon_factor, 4),
                    }
                    for rank, r in enumerate(recs)
                ],
            }
        )

    return all_results


# ─── 工具函数 ─────────────────────────────────────────────────────────────────────


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Haversine 公式计算两点间距离 (km)。"""
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
