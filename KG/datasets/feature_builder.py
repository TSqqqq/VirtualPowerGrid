from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

import numpy as np

DYNAMIC_FEATURE_COLUMNS = [
    "Power_kW",
    "SOC_percent",
    "Current_A",
    "Voltage_V",
    "Tariff_CNY_per_kWh",
    "Rated_Power_kW",
    "Charger_Voltage_Class_V",
    "Battery_Capacity_kWh",
    "Target_SOC_percent",
    "Planned_Stay_h",
    "Actual_Stay_h",
    "Overstay_s",
]
# 已移除常数死特征(nunique=1, 无信息量):
# DayType_Code, Weather_Code, Holiday_Flag, Human_Interference_Flag, Parking_Grace_h


# 四个场景的 one-hot 标识, 解决场景间功率量级差异巨大(住宅6kW vs 高速117kW)的问题
SCENARIO_NAMES = ["Residential", "Highway", "Office", "Commercial"]
SCENARIO_FEATURE_COLUMNS = [f"scenario_{name}" for name in SCENARIO_NAMES]


STATIC_FEATURE_COLUMNS = [
    "station_num_port",
    "station_available_ports",
    "station_max_power_kW",
    "station_location_code",
    "grid_max_capacity_MW",
    "grid_carbon_factor",
]


TIME_FEATURE_COLUMNS = [
    "time_sin",
    "time_cos",
]


# 消融开关: 环境变量 KG_USE_SCENARIO=1 时加入场景 one-hot 特征
# 默认关闭: 消融实验证明场景 one-hot 是冗余信息(序列已含 V/I/Rated_Power 隐含场景量级),
# 反而稀释时序特征、拖累精度 (ExpB MAE0.928 < ExpC MAE0.999)
_USE_SCENARIO = os.environ.get("KG_USE_SCENARIO", "0") == "1"

FEATURE_COLUMNS = DYNAMIC_FEATURE_COLUMNS + STATIC_FEATURE_COLUMNS + TIME_FEATURE_COLUMNS
if _USE_SCENARIO:
    FEATURE_COLUMNS = FEATURE_COLUMNS + SCENARIO_FEATURE_COLUMNS


# ──────────────────────────────────────────────────────────────────────────────
# 预训练 embedding 接入 (来自"电厂"侧的多模态自编码器)
#
# 电厂侧 (export_embeddings.py) 已为每个充电站训练并导出 station embedding,
# 4 个站的 location 恰好对应本侧 4 个训练场景:
#     HIGHWAY->Highway  RESIDENTIAL->Residential  OFFICE->Office  COMMERCIAL->Commercial
# 因此可按"场景"把对应站的 64 维语义向量注入每条样本, 作为 station/grid 节点的
# 预训练静态语义 (GNN 范式里 embedding + 动态状态 拼接的那部分 embedding)。
#
# 开关: 环境变量 KG_USE_EMBEDDING=1 时启用 (默认关闭, 保证向后兼容)。
# 路径: KG_EMBEDDING_DIR 指向电厂导出的 embeddings 目录。
# ──────────────────────────────────────────────────────────────────────────────
_USE_EMBEDDING = os.environ.get("KG_USE_EMBEDDING", "0") == "1"
_EMBEDDING_DIR = os.environ.get(
    "KG_EMBEDDING_DIR", str(Path(__file__).resolve().parents[2] / "电厂" / "embeddings")
)

# 训练场景名 -> 电厂侧 station 的 location 名 (用于把场景对齐到具体站的 embedding)
SCENARIO_TO_STATION_LOCATION = {
    "Residential": "RESIDENTIAL",
    "Highway": "HIGHWAY",
    "Office": "OFFICE",
    "Commercial": "COMMERCIAL",
}

# 延迟加载缓存: {场景名: np.ndarray(embed_dim,)}
_SCENARIO_EMBEDDING_CACHE: Dict[str, np.ndarray] | None = None
_EMBEDDING_DIM = 0


def _load_scenario_embeddings() -> Tuple[Dict[str, np.ndarray], int]:
    """加载电厂导出的 station embedding, 并按场景建立查表。

    读取 embeddings/station_embeddings.npy + embedding_index.json,
    用 location 把每个场景映射到对应站的代表性向量 (同站向量一致, 取首次出现)。
    文件缺失时降级为零向量并打印告警, 不中断训练。
    """
    global _SCENARIO_EMBEDDING_CACHE, _EMBEDDING_DIM
    if _SCENARIO_EMBEDDING_CACHE is not None:
        return _SCENARIO_EMBEDDING_CACHE, _EMBEDDING_DIM

    emb_dir = Path(_EMBEDDING_DIR)
    vec_path = emb_dir / "station_embeddings.npy"
    index_path = emb_dir / "embedding_index.json"
    cache: Dict[str, np.ndarray] = {}

    if not vec_path.exists() or not index_path.exists():
        print(f"[feature_builder] 警告: 未找到 station embedding ({emb_dir}), 将使用零向量降级。")
        _SCENARIO_EMBEDDING_CACHE = cache
        _EMBEDDING_DIM = 0
        return cache, 0

    station_vecs = np.load(vec_path).astype(np.float32)
    with index_path.open("r", encoding="utf-8") as file:
        index_records = json.load(file)
    _EMBEDDING_DIM = int(station_vecs.shape[1])

    # 用电厂侧 grid_kg.json 把 station_str_id 映射到 location
    grid_kg_path = emb_dir.parent / "grid_kg.json"
    station_id_to_location: Dict[str, str] = {}
    if grid_kg_path.exists():
        with grid_kg_path.open("r", encoding="utf-8") as file:
            grid_kg = json.load(file)
        for entity in grid_kg.get("Entities", {}).values():
            if entity.get("type") == "STATION":
                station_id_to_location[entity["id"]] = entity.get("attributes", {}).get("location", "")

    # location -> 代表性向量 (首次出现的行)
    location_to_vec: Dict[str, np.ndarray] = {}
    for row_idx, record in enumerate(index_records):
        location = station_id_to_location.get(record.get("station_str_id", ""), "")
        if location and location not in location_to_vec:
            location_to_vec[location] = station_vecs[row_idx]

    # 场景 -> 向量
    for scenario, location in SCENARIO_TO_STATION_LOCATION.items():
        if location in location_to_vec:
            cache[scenario] = location_to_vec[location]
        else:
            cache[scenario] = np.zeros(_EMBEDDING_DIM, dtype=np.float32)

    _SCENARIO_EMBEDDING_CACHE = cache
    return cache, _EMBEDDING_DIM


def get_embedding_dim() -> int:
    """返回注入的 embedding 维度 (未启用或文件缺失时为 0)。"""
    if not _USE_EMBEDDING:
        return 0
    _, dim = _load_scenario_embeddings()
    return dim


# embedding 特征列名 (启用时追加到特征向量末尾)
EMBEDDING_FEATURE_COLUMNS: List[str] = []
if _USE_EMBEDDING:
    _dim = get_embedding_dim()
    EMBEDDING_FEATURE_COLUMNS = [f"station_embed_{i}" for i in range(_dim)]
    FEATURE_COLUMNS = FEATURE_COLUMNS + EMBEDDING_FEATURE_COLUMNS


# ──────────────────────────────────────────────────────────────────────────────
# GNN 节点分组: 把每个时刻的特征向量按"实体类型"切成三组节点。
# 这是从"纯时序(一根孤独时间线)"升级到"时空图(桩-站-网相互串门)"的关键。
#
# 图结构 (层级链):   GridNode ── Station ── Charger
#   · Charger 节点: 充电桩/车辆的实时动态状态 + 时间编码 (会随时间变化)
#   · Station 节点: 所在充电站的静态属性 (端口数/最大功率/位置)
#   · GridNode 节点: 上游电网节点的静态属性 (容量/碳因子)
#
# 消息传递方向: 电网 → 站 → 桩, 让每个充电桩"感知"到它接入的站和电网的状态。
# ──────────────────────────────────────────────────────────────────────────────
GRID_FEATURE_COLUMNS = [
    "grid_max_capacity_MW",
    "grid_carbon_factor",
]
STATION_FEATURE_COLUMNS = [
    "station_num_port",
    "station_available_ports",
    "station_max_power_kW",
    "station_location_code",
]
# 启用预训练 embedding 时, 把 station 的 64 维语义向量并入 station 节点
# (它是电厂侧针对充电站学到的预训练表示, 天然属于 station 节点)
if _USE_EMBEDDING and EMBEDDING_FEATURE_COLUMNS:
    STATION_FEATURE_COLUMNS = STATION_FEATURE_COLUMNS + EMBEDDING_FEATURE_COLUMNS
# 充电桩节点 = 动态状态 + 时间编码 (+ 可选场景 one-hot)
CHARGER_FEATURE_COLUMNS = DYNAMIC_FEATURE_COLUMNS + TIME_FEATURE_COLUMNS
if _USE_SCENARIO:
    CHARGER_FEATURE_COLUMNS = CHARGER_FEATURE_COLUMNS + SCENARIO_FEATURE_COLUMNS

# 节点类型 -> 该节点拥有的特征列名, 顺序固定 (charger / station / grid)
NODE_TYPES = ["charger", "station", "grid"]
NODE_FEATURE_COLUMNS = {
    "charger": CHARGER_FEATURE_COLUMNS,
    "station": STATION_FEATURE_COLUMNS,
    "grid": GRID_FEATURE_COLUMNS,
}


def build_node_index_groups(feature_columns: List[str] | None = None) -> Dict[str, List[int]]:
    """返回每种节点类型在特征向量中对应的列索引。

    GNN 拿到形如 [..., feature_dim] 的张量后, 用这些索引把它切成
    charger / station / grid 三组节点特征, 再做消息传递。
    """
    columns = list(feature_columns) if feature_columns is not None else list(FEATURE_COLUMNS)
    name_to_index = {name: idx for idx, name in enumerate(columns)}
    groups: Dict[str, List[int]] = {}
    for node_type in NODE_TYPES:
        indices: List[int] = []
        for column in NODE_FEATURE_COLUMNS[node_type]:
            if column in name_to_index:
                indices.append(name_to_index[column])
        groups[node_type] = indices
    return groups


class StandardScaler:
    def __init__(self, mean: np.ndarray, std: np.ndarray):
        self.mean = mean.astype(np.float32)
        self.std = std.astype(np.float32)
        self.std[self.std == 0] = 1.0

    @classmethod
    def fit(cls, values: np.ndarray) -> "StandardScaler":
        return cls(mean=np.nanmean(values, axis=0), std=np.nanstd(values, axis=0))

    def transform(self, values: np.ndarray) -> np.ndarray:
        return ((values - self.mean) / self.std).astype(np.float32)

    def inverse_transform_target(self, values: np.ndarray, target_index: int = 0) -> np.ndarray:
        return values * self.std[target_index] + self.mean[target_index]

    def to_dict(self) -> Dict[str, List[float]]:
        return {"mean": self.mean.tolist(), "std": self.std.tolist()}

    @classmethod
    def from_dict(cls, data: Dict[str, Iterable[float]]) -> "StandardScaler":
        return cls(
            mean=np.array(list(data["mean"]), dtype=np.float32), std=np.array(list(data["std"]), dtype=np.float32)
        )


def load_kg_context(kg_path: str | Path) -> Dict[str, Any]:
    path = Path(kg_path)
    if not path.exists():
        return {}

    with path.open("r", encoding="utf-8") as file:
        kg_data = json.load(file)

    entities = kg_data.get("Entities", {})
    stations = [entity for entity in entities.values() if entity.get("type") == "STATION"]
    grid_nodes = [entity for entity in entities.values() if entity.get("type") == "GRID_NODE"]

    default_station = _first_or_empty(stations)
    default_grid = _first_or_empty(grid_nodes)

    station_attrs = default_station.get("attributes", {})
    grid_attrs = default_grid.get("attributes", {})

    return {
        "station_num_port": float(station_attrs.get("num_port", 0.0) or 0.0),
        "station_available_ports": float(station_attrs.get("available_ports", 0.0) or 0.0),
        "station_max_power_kW": float(station_attrs.get("max_power_kW", 0.0) or 0.0),
        "station_location_code": float(station_attrs.get("location_code", 0.0) or 0.0),
        "grid_max_capacity_MW": float(grid_attrs.get("max_capacity_MW", 0.0) or 0.0),
        "grid_carbon_factor": float(grid_attrs.get("carbon_factor", 0.0) or 0.0),
    }


def add_time_features(time_of_day_s: float) -> Tuple[float, float]:
    seconds_per_day = 24 * 60 * 60
    radians = 2 * math.pi * (float(time_of_day_s) % seconds_per_day) / seconds_per_day
    return math.sin(radians), math.cos(radians)


def build_feature_row(row: Dict[str, Any], kg_context: Dict[str, Any]) -> List[float]:
    features: List[float] = []
    for column in DYNAMIC_FEATURE_COLUMNS:
        features.append(_to_float(row.get(column, 0.0)))

    for column in STATIC_FEATURE_COLUMNS:
        features.append(_to_float(kg_context.get(column, 0.0)))

    time_sin, time_cos = add_time_features(_to_float(row.get("TimeOfDay_s", 0.0)))
    features.extend([time_sin, time_cos])

    if _USE_SCENARIO:
        scenario = row.get("_scenario", "")
        for name in SCENARIO_NAMES:
            features.append(1.0 if scenario == name else 0.0)

    # 注入预训练 station embedding (按场景查表): 作为 station 节点的预训练语义
    if _USE_EMBEDDING:
        cache, dim = _load_scenario_embeddings()
        scenario = row.get("_scenario", "")
        vec = cache.get(scenario)
        if vec is None:
            vec = np.zeros(dim, dtype=np.float32)
        features.extend(float(v) for v in vec)
    return features


def save_scaler(path: str | Path, scaler: StandardScaler) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with Path(path).open("w", encoding="utf-8") as file:
        json.dump(scaler.to_dict(), file, ensure_ascii=False, indent=2)


def load_scaler(path: str | Path) -> StandardScaler:
    with Path(path).open("r", encoding="utf-8") as file:
        return StandardScaler.from_dict(json.load(file))


def _first_or_empty(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    return items[0] if items else {}


def _to_float(value: Any) -> float:
    try:
        if value is None or value == "":
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0
