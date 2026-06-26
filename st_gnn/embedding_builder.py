"""为 247 个深圳站构造 embedding 语义向量。

挑战: 电厂侧只训练了 4 类站 (HIGHWAY/RESIDENTIAL/OFFICE/COMMERCIAL) 的 embedding,
而深圳数据有 247 个站, 两者不是同一批站、无法按 ID 直接对齐。

合理映射策略: 根据深圳每个站的属性 (快充占比、是否 CBD、面积) 推断它最接近哪一类场景,
再赋予对应场景的 64 维 embedding。这样 embedding 提供"这是什么类型的站"的语义底座:
  · CBD 高、面积大           -> COMMERCIAL (商业)
  · 快充占比高              -> HIGHWAY (高速快充)
  · 快充占比低、非CBD       -> RESIDENTIAL (住宅慢充)
  · 其余                    -> OFFICE (办公)

若电厂 embedding 缺失, 降级为零向量 (模型仍可仅用动态+静态特征运行)。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Dict, List

import numpy as np

ELEC_EMB_DIR = Path(__file__).resolve().parents[1] / "电厂" / "embeddings"


def _load_scenario_vectors() -> Dict[str, np.ndarray]:
    """加载电厂导出的 4 类场景 (location) -> 64维向量。"""
    vec_path = ELEC_EMB_DIR / "station_embeddings.npy"
    index_path = ELEC_EMB_DIR / "embedding_index.json"
    grid_kg_path = ELEC_EMB_DIR.parent / "grid_kg.json"
    if not (vec_path.exists() and index_path.exists() and grid_kg_path.exists()):
        return {}

    vecs = np.load(vec_path).astype(np.float32)
    index_records = json.loads(index_path.read_text(encoding="utf-8"))
    grid_kg = json.loads(grid_kg_path.read_text(encoding="utf-8"))

    sid_to_loc = {
        e["id"]: e.get("attributes", {}).get("location", "")
        for e in grid_kg.get("Entities", {}).values()
        if e.get("type") == "STATION"
    }
    loc_to_vec: Dict[str, np.ndarray] = {}
    for i, rec in enumerate(index_records):
        loc = sid_to_loc.get(rec.get("station_str_id", ""), "")
        if loc and loc not in loc_to_vec:
            loc_to_vec[loc] = vecs[i]
    return loc_to_vec


def _classify_station(count, fast, slow, area, cbd) -> str:
    """根据站属性推断它最接近哪一类场景。"""
    fast_ratio = fast / count if count > 0 else 0.0
    if cbd >= 1 and area > 0:
        return "COMMERCIAL"
    if fast_ratio >= 0.6:
        return "HIGHWAY"
    if fast_ratio <= 0.2:
        return "RESIDENTIAL"
    return "OFFICE"


def build_station_embeddings(info_csv: Path, station_ids: List[str]) -> np.ndarray:
    """返回 [N, 64] 的站 embedding (按 station_ids 顺序对齐)。"""
    loc_to_vec = _load_scenario_vectors()
    if not loc_to_vec:
        print("[embedding] 警告: 未找到电厂 embedding, 使用零向量降级。")
        return np.zeros((len(station_ids), 64), dtype=np.float32)

    embed_dim = next(iter(loc_to_vec.values())).shape[0]

    with info_csv.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    header = [h.strip() for h in rows[0]]
    idx = {name: i for i, name in enumerate(header)}
    by_grid = {}
    for row in rows[1:]:
        by_grid[row[idx["grid"]].strip()] = row

    def fnum(row, key):
        v = row[idx[key]] if key in idx else ""
        try:
            return float(v) if v not in ("", None) else 0.0
        except ValueError:
            return 0.0

    out = np.zeros((len(station_ids), embed_dim), dtype=np.float32)
    scenario_count: Dict[str, int] = {}
    for i, sid in enumerate(station_ids):
        row = by_grid.get(sid)
        if row is None:
            continue
        scen = _classify_station(
            fnum(row, "count"), fnum(row, "fast_count"), fnum(row, "slow_count"),
            fnum(row, "area"), fnum(row, "CBD"),
        )
        scenario_count[scen] = scenario_count.get(scen, 0) + 1
        if scen in loc_to_vec:
            out[i] = loc_to_vec[scen]
    print(f"[embedding] 站类型分布: {scenario_count}")
    return out


if __name__ == "__main__":
    from data_loader import DATA_DIR, _read_matrix_csv

    _, station_ids = _read_matrix_csv(DATA_DIR / "occupancy.csv")
    emb = build_station_embeddings(DATA_DIR / "information.csv", station_ids)
    print("embedding shape:", emb.shape, "非零站数:", int((emb.any(axis=1)).sum()))
