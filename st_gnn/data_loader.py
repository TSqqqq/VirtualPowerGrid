"""时空图数据加载器 (ST-EVCDP 深圳充电站数据集)。

与 KG 侧 LSTM 范式的根本区别:
  · LSTM: 每个站是一条孤立的时间序列, 样本 = [站自己的历史窗口]
  · GNN : 每个时刻是一张"全网图快照", 样本 = [窗口内全网所有站 + 站间真实连边]
          相邻站通过 adj 邻接矩阵互相影响 (此消彼长), 这是 LSTM 学不到的。

数据来源 (仿真数据/data/深圳充电/ST-EVCDP):
  · occupancy.csv : [T, N] 每个时刻每个站的占用数 (预测目标)
  · adj.csv       : [N, N] 站间邻接矩阵 (真实图拓扑, 决定谁和谁是邻居)
  · price.csv     : [T, N] 每个时刻每个站的电价 (动态特征)
  · information.csv: 站点静态属性 (容量/快慢桩/面积/CBD/坐标)
  · time.csv      : 每个时刻的 年月日时分秒 (用于时间编码)

输出样本:
  x        : [num_windows, window, N, F]   每窗口×每时刻×每站×特征
  y        : [num_windows, N]              窗口后 horizon 步、每个站的占用
  edge_index: [2, E]                       图的连边 (COO 格式, 供 GNN 使用)
  static   : [N, S]                        站点静态属性 (不随时间变)
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

import numpy as np

DATA_DIR = Path(__file__).resolve().parents[1] / "仿真数据" / "data" / "深圳充电" / "ST-EVCDP"


@dataclass
class SpatioTemporalData:
    x: np.ndarray            # [W, window, N, F]
    y: np.ndarray            # [W, N]
    edge_index: np.ndarray   # [2, E]
    static: np.ndarray       # [N, S]
    station_ids: List[str]   # 长度 N, 列顺序对应的站 ID
    feature_names: List[str]
    occ_mean: float
    occ_std: float
    edge_weight: np.ndarray | None = None  # [E] 距离加权的边权重 (近邻权重大)


def _read_matrix_csv(path: Path, skip_header: bool = True, skip_first_col: bool = True) -> Tuple[np.ndarray, List[str]]:
    """读取 [行, 列] 数值矩阵, 返回 (matrix, 列头ID列表)。"""
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    header = rows[0]
    col_ids = header[1:] if skip_first_col else header
    data_rows = rows[1:] if skip_header else rows
    matrix = []
    for row in data_rows:
        cells = row[1:] if skip_first_col else row
        matrix.append([float(c) if c not in ("", None) else 0.0 for c in cells])
    return np.array(matrix, dtype=np.float32), col_ids


def _time_encoding(time_csv: Path, num_steps: int) -> np.ndarray:
    """从 time.csv 读取小时, 生成 [T, 2] 的 (sin, cos) 日周期编码。"""
    with time_csv.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    header = rows[0]
    # 兼容 BOM: 找到 hour/minute 列索引
    idx = {name.strip().lstrip("\ufeff"): i for i, name in enumerate(header)}
    h_i, m_i = idx.get("hour", 3), idx.get("minute", 4)
    enc = np.zeros((num_steps, 2), dtype=np.float32)
    for t in range(num_steps):
        if t + 1 < len(rows):
            row = rows[t + 1]
            hour = float(row[h_i]) + float(row[m_i]) / 60.0
        else:
            hour = 0.0
        rad = 2 * np.pi * (hour % 24) / 24.0
        enc[t] = [np.sin(rad), np.cos(rad)]
    return enc


def build_static_features(info_csv: Path, station_ids: List[str]) -> Tuple[np.ndarray, List[str]]:
    """从 information.csv 构造站点静态属性, 按 station_ids (occupancy 列顺序) 对齐。"""
    with info_csv.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    header = [h.strip() for h in rows[0]]
    idx = {name: i for i, name in enumerate(header)}
    # grid 是站对应的电网节点 id, 也是 occupancy 的列 ID
    by_grid = {}
    for row in rows[1:]:
        grid_id = row[idx["grid"]].strip()
        by_grid[grid_id] = row
    feat_cols = ["count", "fast_count", "slow_count", "area", "CBD", "dynamic_pricing"]
    static = []
    for sid in station_ids:
        row = by_grid.get(sid)
        if row is None:
            static.append([0.0] * len(feat_cols))
        else:
            static.append([float(row[idx[c]]) if row[idx[c]] not in ("", None) else 0.0 for c in feat_cols])
    arr = np.array(static, dtype=np.float32)
    # 各列归一化 (除以最大值, 避免量级差异)
    for j in range(arr.shape[1]):
        col_max = np.max(np.abs(arr[:, j]))
        if col_max > 0:
            arr[:, j] = arr[:, j] / col_max
    return arr, feat_cols


def build_spatiotemporal_dataset(
    window: int = 12,
    horizon: int = 1,
    max_steps: int | None = 2000,
    data_dir: Path | None = None,
) -> SpatioTemporalData:
    """构造时空图数据集。

    参数:
      window   : 输入历史步数 (看过去多少个时刻)
      horizon  : 预测跨度 (预测未来 1~horizon 步的完整序列)
      max_steps: 只用前多少个时刻 (控制规模/加速; None=全部 8640 步)
    """
    d = data_dir or DATA_DIR

    occupancy, station_ids = _read_matrix_csv(d / "occupancy.csv")  # [T, N]
    price, _ = _read_matrix_csv(d / "price.csv")                    # [T, N]
    adj, adj_ids = _read_matrix_csv(d / "adj.csv")                  # [N, N]
    volume, _ = _read_matrix_csv(d / "volume.csv")                 # [T, N] 车流量
    duration, _ = _read_matrix_csv(d / "duration.csv")             # [T, N] 充电时长
    distance, _ = _read_matrix_csv(d / "distance.csv")             # [N, N] 站间距离(km)

    T_all, N = occupancy.shape
    T = min(max_steps, T_all) if max_steps else T_all
    occupancy = occupancy[:T]
    price = price[:T]
    volume = volume[:T]
    duration = duration[:T]

    time_enc = _time_encoding(d / "time.csv", T)  # [T, 2]
    static, static_cols = build_static_features(d / "information.csv", station_ids)  # [N, S]

    # ── 占用归一化 (z-score), 记录 mean/std 以便反归一化回真实占用数 ──
    occ_mean = float(occupancy.mean())
    occ_std = float(occupancy.std() + 1e-6)
    occ_norm = (occupancy - occ_mean) / occ_std

    # 其余动态特征归一化
    price_norm = (price - price.mean()) / (price.std() + 1e-6)
    vol_norm = (volume - volume.mean()) / (volume.std() + 1e-6)
    dur_norm = (duration - duration.mean()) / (duration.std() + 1e-6)

    # ── 差分(变化量)特征: 直接给模型"拐点/趋势"信号 ──
    # 诊断结论: occ 是强自相关水平序列(level 自相关 0.999), 难点在拐点;
    #   而车流量的"变化"领先于占用的"变化"(相关 0.27~0.43)。
    # 因此显式提供:
    #   · occ_delta: 占用一步差分 = 当前动量(刚在涨还是在跌), 帮模型延续/反转趋势
    #   · vol_delta: 车流量一步差分 = 最强的先行拐点信号(车流先变, 占用后变)
    occ_delta = np.zeros_like(occ_norm)
    occ_delta[1:] = occ_norm[1:] - occ_norm[:-1]
    occ_delta = occ_delta / (occ_delta.std() + 1e-6)
    vol_delta = np.zeros_like(vol_norm)
    vol_delta[1:] = vol_norm[1:] - vol_norm[:-1]
    vol_delta = vol_delta / (vol_delta.std() + 1e-6)

    # ── 每个时刻每个站的动态特征 ──
    # [占用, 电价, 车流量, 时长, time_sin, time_cos, occ变化, vol变化]
    #   后两维是变化量(趋势)特征 —— 占用变化的强先行信号
    # 形状 [T, N, F_dyn]
    F_dyn = 8
    dyn = np.zeros((T, N, F_dyn), dtype=np.float32)
    dyn[:, :, 0] = occ_norm
    dyn[:, :, 1] = price_norm
    dyn[:, :, 2] = vol_norm
    dyn[:, :, 3] = dur_norm
    dyn[:, :, 4] = time_enc[:, 0:1]  # 广播到所有站
    dyn[:, :, 5] = time_enc[:, 1:2]
    dyn[:, :, 6] = occ_delta
    dyn[:, :, 7] = vol_delta

    feature_names = ["occupancy_norm", "price_norm", "volume_norm", "duration_norm",
                     "time_sin", "time_cos", "occ_delta", "vol_delta"]

    # ── 滑动窗口切片 ──
    # 多步预测: 标签是未来 1~horizon 步的完整序列 (而非单一第 horizon 步)
    xs: List[np.ndarray] = []
    ys: List[np.ndarray] = []
    for start in range(0, T - window - horizon + 1):
        end = start + window
        xs.append(dyn[start:end])               # [window, N, F_dyn]
        ys.append(occ_norm[end:end + horizon])  # [horizon, N] 未来完整序列
    x = np.stack(xs).astype(np.float32)         # [W, window, N, F_dyn]
    y = np.stack(ys).astype(np.float32)         # [W, horizon, N]
    y = np.transpose(y, (0, 2, 1))              # [W, N, horizon] 便于按站取曲线

    # ── 邻接矩阵 -> edge_index (COO), 含自环 ──
    adj_bin = (adj != 0).astype(np.float32)
    np.fill_diagonal(adj_bin, 1.0)  # 加自环, 保证节点保留自身信息
    src, dst = np.nonzero(adj_bin)
    edge_index = np.stack([src, dst]).astype(np.int64)  # [2, E]

    # ── 距离加权边: 用高斯核 exp(-d²/σ²) 把"距离"转成"亲密度", 近邻权重大、远邻权重小 ──
    # 自环距离为 0 -> 权重 1 (最大), 符合"自己最重要"。
    d_edges = distance[src, dst]
    sigma = float(distance[distance > 0].std() + 1e-6)
    edge_weight = np.exp(-(d_edges ** 2) / (sigma ** 2)).astype(np.float32)  # [E]

    return SpatioTemporalData(
        x=x,
        y=y,
        edge_index=edge_index,
        static=static,
        station_ids=station_ids,
        feature_names=feature_names,
        occ_mean=occ_mean,
        occ_std=occ_std,
        edge_weight=edge_weight,
    )


def split_dataset(data: SpatioTemporalData, train_ratio=0.7, val_ratio=0.15):
    """按时间顺序切分 train/val/test (时序数据不能随机打乱)。"""
    n = data.x.shape[0]
    i_train = int(n * train_ratio)
    i_val = int(n * (train_ratio + val_ratio))
    sl = lambda a, lo, hi: a[lo:hi]
    return (
        (sl(data.x, 0, i_train), sl(data.y, 0, i_train)),
        (sl(data.x, i_train, i_val), sl(data.y, i_train, i_val)),
        (sl(data.x, i_val, n), sl(data.y, i_val, n)),
    )


if __name__ == "__main__":
    ds = build_spatiotemporal_dataset(window=12, horizon=1, max_steps=1000)
    print("x:", ds.x.shape, "y:", ds.y.shape)
    print("edge_index:", ds.edge_index.shape, "static:", ds.static.shape)
    print("站点数:", len(ds.station_ids), "occ_mean/std:", ds.occ_mean, ds.occ_std)
