"""测试脚本: 负载预测 + 充电站位置推荐 端到端验证。

功能:
1. 数据构造阶段: 检查数据完整性, 统计缺失情况
2. 负载预测: 训练 LSTM/MLP, 记录训练过程和评估指标
3. 位置推荐: 运行代价函数推荐, 记录结果统计

运行方式：
cd /home/tsq/KG/code/KG
CUDA_VISIBLE_DEVICES=3 python run_tests.py


所有日志和结果保存到 KG/test_output/ 目录。
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path

import os

os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"

import numpy as np

try:
    from tqdm import tqdm
except ImportError:

    def tqdm(iterable, **kwargs):
        return iterable


sys.path.insert(0, str(Path(__file__).resolve().parent))

from datasets.feature_builder import FEATURE_COLUMNS, load_kg_context
from datasets.temporal_graph_dataset import (
    build_load_forecast_dataset,
    train_val_test_split,
)
from datasets.location_recommendation_dataset import (
    ChargingStationRecommender,
    load_station_info,
    load_time_series_matrix,
    run_recommendation_evaluation,
)

PROJECT_ROOT = Path(__file__).resolve().parent
_TIMESTAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
OUTPUT_DIR = PROJECT_ROOT / "test_output" / _TIMESTAMP
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")


# ═══════════════════════════════════════════════════════════════════════════════════
# 1. 数据完整性检查
# ═══════════════════════════════════════════════════════════════════════════════════


def check_load_forecast_data() -> dict:
    """检查负载预测数据的完整性和缺失情况。"""
    log("=" * 60)
    log("1. 负载预测 - 数据完整性检查")
    log("=" * 60)

    report = {"status": "ok", "issues": []}

    # 检查 CSV 文件
    csv_dir = PROJECT_ROOT / "data"
    csv_files = list(csv_dir.glob("EV_Dataset_*.csv"))
    log(f"  CSV 文件数: {len(csv_files)}")
    report["csv_files"] = [f.name for f in csv_files]

    if not csv_files:
        report["status"] = "error"
        report["issues"].append("未找到 EV_Dataset_*.csv 文件")
        return report

    # 逐文件检查字段缺失
    import csv

    total_rows = 0
    missing_stats: dict = {}
    # 静态KG特征和时间编码不在CSV中, 运行时注入, 不检查缺失
    skip_columns = set(
        [
            "station_num_port",
            "station_available_ports",
            "station_max_power_kW",
            "station_location_code",
            "grid_max_capacity_MW",
            "grid_carbon_factor",
            "time_sin",
            "time_cos",
        ]
    )
    # 场景 one-hot 特征运行时注入, 不在 CSV 中, 跳过缺失检查
    skip_columns.update([c for c in FEATURE_COLUMNS if c.startswith("scenario_")])

    for csv_path in csv_files:
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            headers = reader.fieldnames or []
            file_rows = 0
            for row in reader:
                file_rows += 1
                for col in FEATURE_COLUMNS:
                    if col in skip_columns:
                        continue
                    val = row.get(col, "")
                    if val == "" or val is None:
                        missing_stats.setdefault(col, 0)
                        missing_stats[col] += 1
            total_rows += file_rows
            log(f"  {csv_path.name}: {file_rows} 行, {len(headers)} 列")

    report["total_rows"] = total_rows
    report["missing_fields"] = missing_stats

    if missing_stats:
        log(f"  ⚠ 字段缺失统计:")
        for col, count in sorted(missing_stats.items(), key=lambda x: -x[1]):
            pct = count / total_rows * 100
            log(f"    {col}: {count} 条缺失 ({pct:.1f}%)")
            if pct > 50:
                report["issues"].append(f"{col} 缺失率 {pct:.1f}% (超过50%)")
    else:
        log(f"  ✓ 所有动态特征字段无缺失")

    # 检查 KG 文件
    kg_path = PROJECT_ROOT / "grid_kg.json"
    if kg_path.exists():
        kg_ctx = load_kg_context(kg_path)
        zero_fields = [k for k, v in kg_ctx.items() if v == 0.0]
        log(f"  KG 静态特征: {len(kg_ctx)} 个字段")
        if zero_fields:
            log(f"  ⚠ 以下 KG 字段值为 0: {zero_fields}")
            report["kg_zero_fields"] = zero_fields
        else:
            log(f"  ✓ KG 字段均有有效值")
    else:
        report["status"] = "warning"
        report["issues"].append("grid_kg.json 不存在")
        log(f"  ⚠ grid_kg.json 不存在")

    return report


def check_location_recommendation_data() -> dict:
    """检查位置推荐数据的完整性和缺失情况。"""
    log("")
    log("=" * 60)
    log("2. 位置推荐 - 数据完整性检查")
    log("=" * 60)

    report = {"status": "ok", "issues": []}
    data_root = PROJECT_ROOT.parent / "仿真数据" / "data" / "深圳充电" / "UrbanEVST-EVCDP-v2"

    # 检查 inf.csv
    inf_path = data_root / "inf.csv"
    if not inf_path.exists():
        report["status"] = "error"
        report["issues"].append("inf.csv 不存在")
        log(f"  ✗ inf.csv 不存在: {inf_path}")
        return report

    stations = load_station_info(inf_path)
    log(f"  inf.csv: {len(stations)} 个充电站")
    report["station_count"] = len(stations)

    # 检查坐标范围
    lngs = [s.longitude for s in stations.values()]
    lats = [s.latitude for s in stations.values()]
    log(f"  经度范围: [{min(lngs):.4f}, {max(lngs):.4f}]")
    log(f"  纬度范围: [{min(lats):.4f}, {max(lats):.4f}]")
    report["lng_range"] = [min(lngs), max(lngs)]
    report["lat_range"] = [min(lats), max(lats)]

    # 检查 pile_count 异常
    piles = [s.pile_count for s in stations.values()]
    zero_pile = sum(1 for p in piles if p <= 0)
    if zero_pile > 0:
        log(f"  ⚠ {zero_pile} 个站点 pile_count ≤ 0")
        report["issues"].append(f"{zero_pile} 个站点 pile_count ≤ 0")
    else:
        log(f"  ✓ pile_count 范围: [{min(piles)}, {max(piles)}]")

    # 检查 occupancy.csv
    occ_path = data_root / "occupancy.csv"
    if not occ_path.exists():
        report["status"] = "error"
        report["issues"].append("occupancy.csv 不存在")
        log(f"  ✗ occupancy.csv 不存在")
        return report

    timestamps, occ_sids, occ_matrix = load_time_series_matrix(occ_path, max_rows=100)
    log(f"  occupancy.csv: {len(timestamps)} 时刻(前100行采样), {len(occ_sids)} 站点列")
    report["occupancy_time_steps"] = len(timestamps)
    report["occupancy_stations"] = len(occ_sids)

    # 缺失/NaN 检查
    nan_count = int(np.isnan(occ_matrix).sum())
    zero_count = int((occ_matrix == 0).sum())
    total_cells = occ_matrix.size
    log(f"  NaN 数: {nan_count}/{total_cells} ({nan_count/total_cells*100:.2f}%)")
    log(f"  零值数: {zero_count}/{total_cells} ({zero_count/total_cells*100:.1f}%)")
    report["occupancy_nan_rate"] = nan_count / total_cells
    report["occupancy_zero_rate"] = zero_count / total_cells

    # 检查 e_price.csv
    price_path = data_root / "e_price.csv"
    if not price_path.exists():
        report["status"] = "warning"
        report["issues"].append("e_price.csv 不存在")
        log(f"  ⚠ e_price.csv 不存在")
    else:
        _, price_sids, price_matrix = load_time_series_matrix(price_path, max_rows=100)
        log(f"  e_price.csv: {len(price_sids)} 站点列")
        price_nan = int(np.isnan(price_matrix).sum())
        log(f"  电价 NaN: {price_nan}, 均值: {np.nanmean(price_matrix):.3f} 元/kWh")
        report["price_mean"] = float(np.nanmean(price_matrix))

    return report


# ═══════════════════════════════════════════════════════════════════════════════════
# 2. 负载预测训练测试
# ═══════════════════════════════════════════════════════════════════════════════════


def test_load_forecast(
    max_rows: int | None = None,
    epochs: int = 50,
    resample_seconds: int = 10,
    early_stop_patience: int = 8,
) -> dict:
    """测试负载预测: 数据构造 → 训练 LSTM + MLP → 评估对比。"""
    log("")
    log("=" * 60)
    log("3. 负载预测 - 训练与评估 (LSTM vs MLP)")
    log("=" * 60)

    report = {"status": "ok", "issues": []}

    try:
        import torch
        from torch import nn
        from torch.utils.data import DataLoader, TensorDataset
        from models.temporal_gnn import LSTMLoadForecaster, MLPTemporalForecaster, SpatioTemporalGNNForecaster
        from training.evaluate import regression_metrics
    except ImportError as e:
        report["status"] = "error"
        report["issues"].append(f"依赖缺失: {e}")
        log(f"  ✗ 依赖缺失: {e}")
        return report

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    log(f"  使用设备: {device}" + (f" ({torch.cuda.get_device_name(0)})" if device.type == "cuda" else ""))
    report["device"] = str(device)

    # 数据构造
    csv_paths = list((PROJECT_ROOT / "data").glob("EV_Dataset_*.csv"))
    kg_path = PROJECT_ROOT / "grid_kg.json"

    log(f"  构造数据集 (max_rows={max_rows}, window=30, horizon=1, resample={resample_seconds}s)...")
    t0 = time.time()
    try:
        dataset = build_load_forecast_dataset(
            csv_paths=csv_paths,
            kg_path=kg_path,
            window_size=30,
            horizon=1,
            resample_seconds=resample_seconds,
            max_rows=max_rows,
        )
    except ValueError as e:
        report["status"] = "error"
        report["issues"].append(f"数据构造失败: {e}")
        log(f"  ✗ 数据构造失败: {e}")
        return report

    build_time = time.time() - t0
    log(f"  ✓ 数据集构造完成 ({build_time:.1f}s)")
    log(f"    x.shape = {dataset.x.shape}")
    log(f"    y.shape = {dataset.y.shape}")
    log(f"    特征数 = {dataset.input_size}")
    log(f"    样本数 = {len(dataset.x)}")
    log(f"    分组数 = {len(np.unique(dataset.groups))}")

    report["dataset"] = {
        "x_shape": list(dataset.x.shape),
        "y_shape": list(dataset.y.shape),
        "num_samples": len(dataset.x),
        "num_groups": int(len(np.unique(dataset.groups))),
        "input_size": dataset.input_size,
        "build_time_s": round(build_time, 2),
    }

    # 数据集划分
    train_data, val_data, test_data = train_val_test_split(dataset)
    log(f"    训练集: {len(train_data.x)}, 验证集: {len(val_data.x)}, 测试集: {len(test_data.x)}")
    report["split"] = {
        "train": len(train_data.x),
        "val": len(val_data.x),
        "test": len(test_data.x),
    }

    # 准备数据 Tensor
    # 目标值归一化: Power_kW 是特征索引 0, 复用 scaler 的统计量, 评估时再反归一化回原始空间
    scaler = train_data.scaler
    y_mean = float(scaler.mean[0])
    y_std = float(scaler.std[0])
    log(f"  目标归一化: Power_kW mean={y_mean:.3f}, std={y_std:.3f}")

    train_x = torch.tensor(train_data.x, dtype=torch.float32)
    train_y = torch.tensor((train_data.y - y_mean) / y_std, dtype=torch.float32)
    train_loader = DataLoader(TensorDataset(train_x, train_y), batch_size=256, shuffle=True)
    val_x = torch.tensor(val_data.x, dtype=torch.float32).to(device) if len(val_data.x) else None
    val_y = (
        torch.tensor((val_data.y - y_mean) / y_std, dtype=torch.float32).to(device) if len(val_data.y) else None
    )

    # 定义三种模型: GNN(时空图) + LSTM(纯时序基线) + MLP(无结构基线)
    from datasets.feature_builder import build_node_index_groups

    node_index_groups = build_node_index_groups(dataset.feature_columns)
    log(
        "  GNN 节点分组: "
        + ", ".join(f"{k}={len(v)}维" for k, v in node_index_groups.items())
    )

    models_config = {
        "gnn": SpatioTemporalGNNForecaster(
            node_index_groups=node_index_groups,
            hidden_size=128,
            gnn_layers=2,
            gru_layers=2,
            dropout=0.2,
        ),
        "lstm": LSTMLoadForecaster(input_size=dataset.input_size, hidden_size=128, dropout=0.2),
        "mlp": MLPTemporalForecaster(
            input_size=dataset.input_size,
            sequence_length=dataset.sequence_length,
            hidden_size=256,
        ),
    }

    report["models"] = {}

    for model_name, model in models_config.items():
        log(f"\n  ── {model_name.upper()} (epochs={epochs}, early_stop={early_stop_patience}) ──")
        model = model.to(device)
        optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
        scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
            optimizer, mode="min", factor=0.5, patience=3
        )
        loss_fn = nn.SmoothL1Loss()

        history = []
        best_val = float("inf")
        best_state = None
        patience_counter = 0
        t0 = time.time()

        for epoch in tqdm(range(1, epochs + 1), desc=f"    {model_name.upper()}", ncols=70):
            model.train()
            epoch_loss = 0.0
            count = 0
            for x_batch, y_batch in train_loader:
                x_batch = x_batch.to(device)
                y_batch = y_batch.to(device)
                optimizer.zero_grad()
                pred = model(x_batch)
                loss = loss_fn(pred, y_batch)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=5.0)
                optimizer.step()
                epoch_loss += loss.item() * x_batch.shape[0]
                count += x_batch.shape[0]
            train_loss = epoch_loss / max(count, 1)

            val_loss = float("nan")
            if val_x is not None and len(val_x) > 0:
                model.eval()
                with torch.no_grad():
                    val_pred = model(val_x)
                    val_loss = float(loss_fn(val_pred, val_y))
                scheduler.step(val_loss)
                if val_loss < best_val:
                    best_val = val_loss
                    best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
                    patience_counter = 0
                else:
                    patience_counter += 1

            cur_lr = optimizer.param_groups[0]["lr"]
            history.append({"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss, "lr": cur_lr})
            log(f"    epoch {epoch:02d}: train={train_loss:.4f}, val={val_loss:.4f}, lr={cur_lr:.2e}")

            # Early stopping
            if patience_counter >= early_stop_patience:
                log(f"    ⚡ Early stop at epoch {epoch} (patience={early_stop_patience})")
                break

        train_time = time.time() - t0

        # 恢复最优权重
        if best_state is not None:
            model.load_state_dict(best_state)

        # 测试评估
        metrics = {}
        if len(test_data.x) > 0:
            model.eval()
            with torch.no_grad():
                test_pred = model(torch.tensor(test_data.x, dtype=torch.float32).to(device)).cpu().numpy()
            # 反归一化回原始 Power_kW 空间, 与基线指标可直接对比
            test_pred = test_pred * y_std + y_mean
            metrics = regression_metrics(test_data.y, test_pred)
            log(f"    测试: MAE={metrics['mae']:.4f}, RMSE={metrics['rmse']:.4f}, sMAPE={metrics['smape']:.2f}%")

        report["models"][model_name] = {
            "train_time_s": round(train_time, 2),
            "best_val_loss": best_val if best_val != float("inf") else None,
            "metrics": metrics,
            "history": history,
        }

    # 对比总结
    log(f"\n  ── 模型对比 ──")
    model_names = list(report["models"].keys())
    header = f"    {'指标':<8} " + " ".join(f"{name.upper():<12}" for name in model_names) + " 最优"
    log(header)
    log(f"    {'─'*8} " + " ".join("─" * 12 for _ in model_names) + " ─────")
    for metric_key in ["mae", "rmse", "smape"]:
        values = {
            name: report["models"][name]["metrics"].get(metric_key, float("inf")) for name in model_names
        }
        best = min(values, key=values.get)
        row = f"    {metric_key.upper():<8} " + " ".join(f"{values[name]:<12.4f}" for name in model_names)
        log(row + f" {best.upper()}")

    report["comparison"] = {
        metric: {name: report["models"][name]["metrics"].get(metric, None) for name in model_names}
        for metric in ["mae", "rmse", "smape"]
    }

    # 保存 loss 曲线数据
    _save_loss_curves(report["models"])

    return report


def _save_loss_curves(models_report: dict) -> None:
    """保存 loss 曲线数据到 CSV 并绘制对比图。"""
    # 保存 CSV
    curve_path = OUTPUT_DIR / "loss_curves.csv"
    with curve_path.open("w", encoding="utf-8") as f:
        f.write("model,epoch,train_loss,val_loss\n")
        for model_name, model_data in models_report.items():
            for record in model_data["history"]:
                f.write(f"{model_name},{record['epoch']}," f"{record['train_loss']:.6f},{record['val_loss']:.6f}\n")
    log(f"  loss 曲线数据已保存: {curve_path}")

    # 绘制曲线图
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, axes = plt.subplots(1, 2, figsize=(12, 5))

        for model_name, model_data in models_report.items():
            epochs = [r["epoch"] for r in model_data["history"]]
            train_losses = [r["train_loss"] for r in model_data["history"]]
            val_losses = [r["val_loss"] for r in model_data["history"]]

            axes[0].plot(epochs, train_losses, label=f"{model_name.upper()} train", marker="o", markersize=3)
            axes[1].plot(epochs, val_losses, label=f"{model_name.upper()} val", marker="s", markersize=3)

        axes[0].set_title("Train Loss")
        axes[0].set_xlabel("Epoch")
        axes[0].set_ylabel("MSE Loss")
        axes[0].legend()
        axes[0].grid(True, alpha=0.3)

        axes[1].set_title("Validation Loss")
        axes[1].set_xlabel("Epoch")
        axes[1].set_ylabel("MSE Loss")
        axes[1].legend()
        axes[1].grid(True, alpha=0.3)

        fig.suptitle("GNN vs LSTM vs MLP - Loss Curves", fontsize=14)
        fig.tight_layout()

        fig_path = OUTPUT_DIR / "loss_curves.png"
        fig.savefig(fig_path, dpi=150)
        plt.close(fig)
        log(f"  loss 曲线图已保存: {fig_path}")
    except ImportError:
        log(f"  ⚠ matplotlib 未安装, 跳过绘图")


# ═══════════════════════════════════════════════════════════════════════════════════
# 3. 位置推荐测试
# ═══════════════════════════════════════════════════════════════════════════════════


def test_location_recommendation(num_samples: int = 50) -> dict:
    """测试位置推荐: 运行代价函数推荐, 统计结果。"""
    log("")
    log("=" * 60)
    log("4. 位置推荐 - 代价函数评估")
    log("=" * 60)

    report = {"status": "ok", "issues": []}
    data_root = PROJECT_ROOT.parent / "仿真数据" / "data" / "深圳充电" / "UrbanEVST-EVCDP-v2"

    inf_csv = data_root / "inf.csv"
    occ_csv = data_root / "occupancy.csv"
    price_csv = data_root / "e_price.csv"

    for p in [inf_csv, occ_csv, price_csv]:
        if not p.exists():
            report["status"] = "error"
            report["issues"].append(f"{p.name} 不存在")
            log(f"  ✗ {p.name} 不存在")
            return report

    log(f"  运行推荐 (num_samples={num_samples}, candidate_k=20, top_k=5)...")
    t0 = time.time()

    results = run_recommendation_evaluation(
        inf_csv=inf_csv,
        occupancy_csv=occ_csv,
        e_price_csv=price_csv,
        top_k=5,
        candidate_k=20,
        num_samples=num_samples,
        alpha=1.0,
        beta=0.5,
        gamma=0.2,
        delta=0.2,
        seed=42,
    )

    run_time = time.time() - t0
    log(f"  ✓ 推荐完成 ({run_time:.1f}s), 生成 {len(results)} 条结果")

    # 统计推荐结果
    all_costs = []
    all_distances = []
    all_occ_rates = []
    all_tariffs = []

    for sample in results:
        for rec in sample["recommendations"]:
            all_costs.append(rec["cost"])
            all_distances.append(rec["distance_km"])
            all_occ_rates.append(rec["occupancy_rate"])
            all_tariffs.append(rec["tariff"])

    # Top-1 推荐统计 (每个样本的最优推荐)
    top1_costs = [s["recommendations"][0]["cost"] for s in results if s["recommendations"]]
    top1_dists = [s["recommendations"][0]["distance_km"] for s in results if s["recommendations"]]
    top1_occs = [s["recommendations"][0]["occupancy_rate"] for s in results if s["recommendations"]]

    log(f"  推荐结果统计:")
    log(f"    Top-1 平均 cost:     {np.mean(top1_costs):.4f}")
    log(f"    Top-1 平均距离:      {np.mean(top1_dists):.3f} km")
    log(f"    Top-1 平均占用率:    {np.mean(top1_occs):.3f}")
    log(f"    所有推荐平均 cost:   {np.mean(all_costs):.4f}")
    log(f"    所有推荐距离范围:    [{min(all_distances):.3f}, {max(all_distances):.3f}] km")
    log(f"    所有推荐电价范围:    [{min(all_tariffs):.3f}, {max(all_tariffs):.3f}] 元/kWh")

    report["run_time_s"] = round(run_time, 2)
    report["num_results"] = len(results)
    report["statistics"] = {
        "top1_avg_cost": round(float(np.mean(top1_costs)), 4),
        "top1_avg_distance_km": round(float(np.mean(top1_dists)), 4),
        "top1_avg_occupancy_rate": round(float(np.mean(top1_occs)), 4),
        "all_avg_cost": round(float(np.mean(all_costs)), 4),
        "all_distance_range_km": [round(min(all_distances), 4), round(max(all_distances), 4)],
        "all_tariff_range": [round(min(all_tariffs), 4), round(max(all_tariffs), 4)],
    }

    # 保存示例
    report["sample_results"] = results[:5]

    return report


# ═══════════════════════════════════════════════════════════════════════════════════
# 主入口
# ═══════════════════════════════════════════════════════════════════════════════════


def main():
    log("╔══════════════════════════════════════════════════════════════╗")
    log("║   车网碳知识图谱 - 预测功能端到端测试                        ║")
    log("╚══════════════════════════════════════════════════════════════╝")
    log("")

    full_report = {
        "run_time": datetime.now().isoformat(),
        "tests": {},
    }

    # 数据检查
    full_report["tests"]["load_forecast_data"] = check_load_forecast_data()
    full_report["tests"]["location_recommendation_data"] = check_location_recommendation_data()

    # 负载预测训练 (max_rows=None, epochs=80, resample=10s, early_stop=10)
    full_report["tests"]["load_forecast_training"] = test_load_forecast(
        max_rows=None, epochs=1000, resample_seconds=10, early_stop_patience=100
    )

    # 位置推荐
    full_report["tests"]["location_recommendation"] = test_location_recommendation(num_samples=50)

    # 保存完整报告
    report_path = OUTPUT_DIR / "test_report.json"
    with report_path.open("w", encoding="utf-8") as f:
        json.dump(full_report, f, ensure_ascii=False, indent=2, default=str)

    # 总结
    log("")
    log("=" * 60)
    log("测试总结")
    log("=" * 60)
    all_issues = []
    for name, result in full_report["tests"].items():
        status = result.get("status", "unknown")
        issues = result.get("issues", [])
        icon = "✓" if status == "ok" else ("⚠" if status == "warning" else "✗")
        log(f"  {icon} {name}: {status}")
        all_issues.extend(issues)

    if all_issues:
        log(f"\n  问题汇总:")
        for issue in all_issues:
            log(f"    - {issue}")

    log(f"\n  完整报告已保存: {report_path}")


if __name__ == "__main__":
    main()
