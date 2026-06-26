from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

import numpy as np

from datasets.feature_builder import FEATURE_COLUMNS, StandardScaler, build_feature_row, load_kg_context


@dataclass
class WindowDataset:
    x: np.ndarray
    y: np.ndarray
    groups: np.ndarray
    scaler: StandardScaler | None
    feature_columns: List[str]

    @property
    def input_size(self) -> int:
        return int(self.x.shape[-1])

    @property
    def sequence_length(self) -> int:
        return int(self.x.shape[1])


def build_load_forecast_dataset(
    csv_paths: Sequence[str | Path],
    kg_path: str | Path,
    window_size: int = 6,
    horizon: int = 3,
    resample_seconds: int | None = 300,
    max_rows: int | None = None,
) -> WindowDataset:
    if window_size <= 0:
        raise ValueError("window_size must be positive")
    if horizon <= 0:
        raise ValueError("horizon must be positive")

    kg_context = load_kg_context(kg_path)
    rows = _load_rows(csv_paths, max_rows=max_rows)
    grouped = _group_rows(rows)

    raw_x: List[np.ndarray] = []
    raw_y: List[float] = []
    raw_groups: List[str] = []

    for group_key, group_rows in grouped.items():
        sorted_rows = sorted(group_rows, key=lambda item: float(item.get("TimeOfDay_s", 0.0)))
        sampled_rows = _resample_rows(sorted_rows, resample_seconds=resample_seconds)
        if len(sampled_rows) < window_size + horizon:
            continue

        feature_matrix = np.array([build_feature_row(row, kg_context) for row in sampled_rows], dtype=np.float32)
        targets = np.array([float(row.get("Power_kW", 0.0) or 0.0) for row in sampled_rows], dtype=np.float32)

        for start in range(0, len(sampled_rows) - window_size - horizon + 1):
            end = start + window_size
            target_index = end + horizon - 1
            raw_x.append(feature_matrix[start:end])
            raw_y.append(float(targets[target_index]))
            raw_groups.append("::".join(group_key))

    if not raw_x:
        raise ValueError("No training windows were built. Try reducing window_size/horizon or disabling resampling.")

    x = np.stack(raw_x).astype(np.float32)
    y = np.array(raw_y, dtype=np.float32).reshape(-1, 1)

    return WindowDataset(
        x=x,
        y=y,
        groups=np.array(raw_groups),
        scaler=None,
        feature_columns=list(FEATURE_COLUMNS),
    )


def train_val_test_split(
    dataset: WindowDataset,
    train_ratio: float = 0.7,
    val_ratio: float = 0.15,
) -> Tuple[WindowDataset, WindowDataset, WindowDataset]:
    # 分层划分: 在每个场景(group 名第一段)内部按桩划分, 保证 train/val/test 都覆盖所有场景
    # 否则 group 名以场景开头, np.unique 排序后会让 test 集只含某个场景, 泛化必然差
    unique_groups = np.unique(dataset.groups)
    scenarios: Dict[str, List[str]] = {}
    for g in unique_groups:
        scenario = g.split("::")[0]
        scenarios.setdefault(scenario, []).append(g)

    train_groups: List[str] = []
    val_groups: List[str] = []
    test_groups: List[str] = []
    for scenario, groups in scenarios.items():
        groups = sorted(groups)
        n = len(groups)
        s_train_end = max(1, int(n * train_ratio))
        s_val_end = max(s_train_end + 1, int(n * (train_ratio + val_ratio))) if n > 2 else s_train_end
        s_val_end = min(s_val_end, n)
        train_groups.extend(groups[:s_train_end])
        val_groups.extend(groups[s_train_end:s_val_end])
        test_groups.extend(groups[s_val_end:])

    train_mask = np.isin(dataset.groups, train_groups)
    val_mask = np.isin(dataset.groups, val_groups)
    test_mask = np.isin(dataset.groups, test_groups)

    train_data = _mask_dataset(dataset, train_mask)
    scaler = StandardScaler.fit(train_data.x.reshape(-1, train_data.x.shape[-1]))
    return (
        _scale_dataset(train_data, scaler),
        _scale_dataset(_mask_dataset(dataset, val_mask), scaler),
        _scale_dataset(_mask_dataset(dataset, test_mask), scaler),
    )


def _load_rows(csv_paths: Sequence[str | Path], max_rows: int | None = None) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    for csv_path in csv_paths:
        path = Path(csv_path)
        if not path.exists():
            raise FileNotFoundError(path)
        # 从文件名提取场景标识 (EV_Dataset_Residential.csv -> Residential)
        scenario = path.stem.replace("EV_Dataset_", "")
        with path.open("r", encoding="utf-8", newline="") as file:
            reader = csv.DictReader(file)
            for row in reader:
                row["_scenario"] = scenario
                rows.append(row)
                if max_rows is not None and len(rows) >= max_rows:
                    return rows
    return rows


def _group_rows(rows: Iterable[Dict[str, str]]) -> Dict[Tuple[str, str, str], List[Dict[str, str]]]:
    grouped: Dict[Tuple[str, str, str], List[Dict[str, str]]] = {}
    for row in rows:
        # 关键: 加入 _scenario, 避免不同场景同 ID 的充电桩数据被错误合并
        key = (row.get("_scenario", ""), row.get("Episode_ID", ""), row.get("Charger_ID", ""))
        grouped.setdefault(key, []).append(row)
    return grouped


def _resample_rows(rows: List[Dict[str, str]], resample_seconds: int | None) -> List[Dict[str, str]]:
    if resample_seconds is None or resample_seconds <= 1:
        return rows

    selected: List[Dict[str, str]] = []
    last_time: float | None = None
    for row in rows:
        current_time = float(row.get("TimeOfDay_s", 0.0) or 0.0)
        if last_time is None or current_time - last_time >= resample_seconds:
            selected.append(row)
            last_time = current_time
    return selected


def _mask_dataset(dataset: WindowDataset, mask: np.ndarray) -> WindowDataset:
    return WindowDataset(
        x=dataset.x[mask],
        y=dataset.y[mask],
        groups=dataset.groups[mask],
        scaler=dataset.scaler,
        feature_columns=dataset.feature_columns,
    )


def _scale_dataset(dataset: WindowDataset, scaler: StandardScaler) -> WindowDataset:
    if len(dataset.x) == 0:
        scaled_x = dataset.x
    else:
        flattened = dataset.x.reshape(-1, dataset.x.shape[-1])
        scaled_x = scaler.transform(flattened).reshape(dataset.x.shape)
    return WindowDataset(
        x=scaled_x,
        y=dataset.y,
        groups=dataset.groups,
        scaler=scaler,
        feature_columns=dataset.feature_columns,
    )
