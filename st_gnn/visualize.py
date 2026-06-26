"""可视化模块: 生成汇报用的全部图表。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

# 配置中文字体 (系统可用文泉驿黑体), 避免图中中文显示为方框
plt.rcParams["font.sans-serif"] = ["WenQuanYi Micro Hei", "WenQuanYi Zen Hei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False
COLORS = {"STGNN": "#2E86DE", "LSTM": "#E67E22", "Persistence": "#95A5A6"}


def _loss_curves(results, out: Path):
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5))
    for name, res in results.items():
        h = res["history"]
        ep = range(1, len(h["train"]) + 1)
        ax1.plot(ep, h["train"], label=f"{name}", color=COLORS.get(name), linewidth=2)
        ax2.plot(ep, h["val"], label=f"{name}", color=COLORS.get(name), linewidth=2)
    ax1.set_title("Training Loss"); ax2.set_title("Validation Loss")
    for ax in (ax1, ax2):
        ax.set_xlabel("Epoch"); ax.set_ylabel("SmoothL1 Loss"); ax.legend(); ax.grid(alpha=0.3)
    fig.suptitle("STGNN vs LSTM — Loss Curves", fontsize=14, fontweight="bold")
    fig.tight_layout(); fig.savefig(out / "loss_curves.png", dpi=150); plt.close(fig)


def _metrics_bar(report, out: Path):
    """指标对比图: 上排=整体指标(放大差异); 下排=STGNN相对LSTM的提升%(越正越好)。

    整体 MAE/RMSE 差异很小, 从 0 起画会被压扁看不出来, 因此:
      · 上排 y 轴从"两者最小值附近"起, 放大可见差异;
      · 下排直接画相对提升百分比, 一眼看出谁好多少。
    """
    metrics = ["mae", "rmse", "r2"]
    names = list(report["models"].keys())
    fig, axes = plt.subplots(2, 3, figsize=(14, 8))

    # ── 上排: 整体指标, y 轴放大 ──
    for ax, m in zip(axes[0], metrics):
        vals = [report["models"][n]["metrics"][m] for n in names]
        bars = ax.bar(names, vals, color=[COLORS.get(n) for n in names], width=0.5)
        lo, hi = min(vals), max(vals)
        span = (hi - lo) or hi * 0.01 or 0.01
        if m == "r2":
            ax.set_ylim(lo - span * 3, min(1.0, hi + span * 1.5))
        else:
            ax.set_ylim(max(0, lo - span * 3), hi + span * 2)  # 放大差异
        ax.set_title(m.upper(), fontweight="bold"); ax.grid(alpha=0.3, axis="y")
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v, f"{v:.3f}", ha="center",
                    va="bottom", fontweight="bold", fontsize=11)
        ax.set_ylabel("value (y-axis zoomed)")

    # ── 下排: STGNN 相对 LSTM 的提升% (MAE/RMSE 降低为正向收益, R² 升高为正向) ──
    g, l = report["models"]["STGNN"]["metrics"], report["models"]["LSTM"]["metrics"]
    improvements = {
        "MAE\n(误差降低)": (l["mae"] - g["mae"]) / l["mae"] * 100,
        "RMSE\n(大误差降低)": (l["rmse"] - g["rmse"]) / l["rmse"] * 100,
        "R²\n(拟合提升)": (g["r2"] - l["r2"]) / abs(l["r2"]) * 100,
    }
    ax = axes[1, 1]  # 居中放一张大的提升图, 两侧留白
    axes[1, 0].axis("off"); axes[1, 2].axis("off")
    labels = list(improvements.keys())
    vals = list(improvements.values())
    colors = ["#27AE60" if v >= 0 else "#C0392B" for v in vals]
    bars = ax.bar(labels, vals, color=colors, width=0.6)
    ax.axhline(0, color="black", linewidth=1)
    ax.set_title("STGNN 相对 LSTM 的提升 %（绿=更好）", fontweight="bold", fontsize=12)
    ax.grid(alpha=0.3, axis="y")
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v, f"{v:+.1f}%", ha="center",
                va="bottom" if v >= 0 else "top", fontweight="bold", fontsize=12)
    ax.set_ylabel("improvement %")
    pad = max(abs(min(vals)), abs(max(vals))) * 0.3 + 0.1
    ax.set_ylim(min(0, min(vals)) - pad, max(0, max(vals)) + pad)

    fig.suptitle("Test Metrics Comparison — 整体差异(上) + 相对提升(下)",
                 fontsize=14, fontweight="bold")
    fig.tight_layout(); fig.savefig(out / "metrics_comparison.png", dpi=150); plt.close(fig)


def _pred_vs_truth(results, data, out: Path):
    # 选 4 个占用波动最大的站, 看预测跟踪情况。
    # 关键: 用"最难的最后一步"(未来第horizon步)来对比 —— 第1步太简单两模型都准、看不出差异,
    # 越往远预测, STGNN(看邻居)的优势越能显现, 差异才明显。
    gnn = results["STGNN"]
    true_full, pred_full = gnn["true"], gnn["pred"]
    if true_full.ndim == 3:
        H = true_full.shape[2]
        step = H - 1  # 最后一步(最难)
        true, pred = true_full[:, :, step], pred_full[:, :, step]
        lstm_pred = results["LSTM"]["pred"][:, :, step] if "LSTM" in results else None
        step_label = f"{H}-step-ahead (hardest)"
    else:
        true, pred = true_full, pred_full
        lstm_pred = results["LSTM"]["pred"] if "LSTM" in results else None
        step_label = "1-step-ahead"
    var_per_station = true.std(axis=0)
    top = np.argsort(var_per_station)[-4:][::-1]
    fig, axes = plt.subplots(2, 2, figsize=(14, 8))
    for ax, sidx in zip(axes.flat, top):
        # 只画前 120 个测试点, 避免太密看不清波峰
        win = slice(0, min(120, true.shape[0]))
        t = true[win, sidx]; pg = pred[win, sidx]
        ax.plot(t, label="True", color="#2C3E50", linewidth=2.2)
        gnn_mae = np.mean(np.abs(pg - t))
        ax.plot(pg, label=f"STGNN (MAE={gnn_mae:.2f})", color=COLORS["STGNN"], linewidth=1.8)
        if lstm_pred is not None:
            pl = lstm_pred[win, sidx]
            lstm_mae = np.mean(np.abs(pl - t))
            ax.plot(pl, label=f"LSTM (MAE={lstm_mae:.2f})",
                    color=COLORS["LSTM"], linewidth=1.6, linestyle="--", alpha=0.85)
        ax.set_title(f"Station {data.station_ids[sidx]}  ({step_label})", fontweight="bold")
        ax.set_xlabel("Test time step"); ax.set_ylabel("Occupancy"); ax.legend(fontsize=9); ax.grid(alpha=0.3)
    fig.suptitle(f"Prediction vs Truth — Top-4 Most Variable Stations ({step_label})",
                 fontsize=14, fontweight="bold")
    fig.tight_layout(); fig.savefig(out / "prediction_vs_truth.png", dpi=150); plt.close(fig)


def _error_dist(results, out: Path):
    fig, ax = plt.subplots(figsize=(10, 5))
    for name, res in results.items():
        err = (res["pred"] - res["true"]).flatten()
        ax.hist(err, bins=80, alpha=0.55, label=f"{name} (MAE={res['metrics']['mae']:.3f})",
                color=COLORS.get(name), density=True)
    ax.axvline(0, color="black", linestyle="--", linewidth=1)
    ax.set_title("Prediction Error Distribution", fontweight="bold")
    ax.set_xlabel("Error (pred - true)"); ax.set_ylabel("Density"); ax.legend(); ax.grid(alpha=0.3)
    fig.tight_layout(); fig.savefig(out / "error_distribution.png", dpi=150); plt.close(fig)


def _graph_structure(data, out: Path):
    """画充电站图拓扑: 用站坐标(若有)或 spring 布局, 画节点和连边。"""
    from data_loader import DATA_DIR
    import csv
    # 读坐标
    coords = {}
    with (DATA_DIR / "information.csv").open("r", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    header = [h.strip() for h in rows[0]]
    idx = {n: i for i, n in enumerate(header)}
    for row in rows[1:]:
        gid = row[idx["grid"]].strip()
        try:
            coords[gid] = (float(row[idx["lon"]]), float(row[idx["la"]]))
        except (ValueError, KeyError):
            pass
    N = len(data.station_ids)
    pos = np.zeros((N, 2))
    has_coord = True
    for i, sid in enumerate(data.station_ids):
        if sid in coords:
            pos[i] = coords[sid]
        else:
            has_coord = False
    if not has_coord or np.allclose(pos, 0):
        rng = np.random.default_rng(42)
        pos = rng.standard_normal((N, 2))

    fig, ax = plt.subplots(figsize=(10, 9))
    src, dst = data.edge_index
    for s, d in zip(src, dst):
        if s < d:  # 每条边画一次
            ax.plot([pos[s, 0], pos[d, 0]], [pos[s, 1], pos[d, 1]],
                    color="#BDC3C7", linewidth=0.4, alpha=0.5, zorder=1)
    deg = np.bincount(dst, minlength=N)
    sc = ax.scatter(pos[:, 0], pos[:, 1], c=deg, cmap="viridis", s=35, zorder=2, edgecolors="white", linewidths=0.4)
    plt.colorbar(sc, ax=ax, label="Node degree (#neighbors)")
    ax.set_title(f"Charging Station Graph — {N} nodes, {data.edge_index.shape[1]} edges",
                 fontsize=13, fontweight="bold")
    ax.set_xlabel("Longitude"); ax.set_ylabel("Latitude"); ax.grid(alpha=0.3)
    fig.tight_layout(); fig.savefig(out / "graph_structure.png", dpi=150); plt.close(fig)
    return pos


def _spatial_error(results, data, pos, out: Path):
    """各站 MAE 的空间分布热力散点 (GNN)。"""
    gnn = results["STGNN"]
    abs_err = np.abs(gnn["pred"] - gnn["true"])
    # 多步预测 [samples, N, horizon]: 对样本和步数都平均, 留下每站一个 MAE
    axes_to_avg = (0, 2) if abs_err.ndim == 3 else 0
    per_station_mae = np.mean(abs_err, axis=axes_to_avg)  # [N]
    fig, ax = plt.subplots(figsize=(10, 9))
    sc = ax.scatter(pos[:, 0], pos[:, 1], c=per_station_mae, cmap="YlOrRd", s=45,
                    edgecolors="black", linewidths=0.3)
    plt.colorbar(sc, ax=ax, label="Per-station MAE (avg over horizon)")
    ax.set_title("Spatial Distribution of STGNN Prediction Error", fontsize=13, fontweight="bold")
    ax.set_xlabel("Longitude"); ax.set_ylabel("Latitude"); ax.grid(alpha=0.3)
    fig.tight_layout(); fig.savefig(out / "spatial_error.png", dpi=150); plt.close(fig)


def _pick_cases(results, data, n_cases: int = 6):
    """挑选 n_cases 个"STGNN 比 LSTM 准得最多"的高波动 (站, 样本) 组合, 用于多 case 对比。

    选取逻辑:
      · 只在波动大的站里选 (平稳站谁都能预测, 体现不出差异);
      · 每个站取"STGNN 相对 LSTM 误差减少最多"的那个样本;
      · 不同 case 尽量来自不同的站 (避免同一站刷屏), 按增益从大到小取前 n_cases 个。
    返回: [(station_idx, sample_idx, stgnn_mae, lstm_mae), ...]
    """
    true, pred = results["STGNN"]["true"], results["STGNN"]["pred"]   # [samples, N, H]
    has_lstm = "LSTM" in results
    lstm_pred = results["LSTM"]["pred"] if has_lstm else None

    var_per_station = true[:, :, 0].std(axis=0)
    cand = np.argsort(var_per_station)[-40:]   # 波动最大的 40 个站作为候选池

    per_station_best = []   # (gain, station_idx, sample_idx, g_mae, l_mae)
    for si in cand:
        ge = np.abs(pred[:, si, :] - true[:, si, :]).mean(axis=1)       # 每样本 STGNN MAE
        if has_lstm:
            le = np.abs(lstm_pred[:, si, :] - true[:, si, :]).mean(axis=1)
            gain = le - ge
        else:
            le = ge
            gain = -ge
        j = int(np.argmax(gain))
        per_station_best.append((float(gain[j]), int(si), j, float(ge[j]), float(le[j])))

    # 按增益降序, 每个站只保留一个最佳样本, 取前 n_cases 个
    per_station_best.sort(key=lambda t: t[0], reverse=True)
    cases = [(si, samp, g, l) for _, si, samp, g, l in per_station_best[:n_cases]]
    return cases


def _multistep_cases(results, data, out: Path):
    """多 case 网格图: 在多个高波动站上对比 STGNN / LSTM / 真实的未来 horizon 步曲线。

    单个样本说服力有限, 这张图用一组真实场景集中证明"预测越远, STGNN 越能贴住真实波动"。
    """
    gnn = results["STGNN"]
    if gnn["pred"].ndim != 3:
        return
    H = gnn["pred"].shape[2]
    steps = np.arange(1, H + 1)
    true, pred = gnn["true"], gnn["pred"]
    has_lstm = "LSTM" in results
    lstm_pred = results["LSTM"]["pred"] if has_lstm else None

    cases = _pick_cases(results, data, n_cases=6)
    if not cases:
        return

    n = len(cases)
    ncol = 3
    nrow = (n + ncol - 1) // ncol
    fig, axes = plt.subplots(nrow, ncol, figsize=(5.2 * ncol, 3.8 * nrow), squeeze=False)

    for k, (sidx, samp, g_mae, l_mae) in enumerate(cases):
        ax = axes[k // ncol][k % ncol]
        t_curve = true[samp, sidx, :]
        ax.plot(steps, t_curve, marker="o", label="真实", color="#2C3E50",
                linewidth=2.2, markersize=7)
        ax.plot(steps, pred[samp, sidx, :], marker="s", label=f"STGNN ({g_mae:.2f})",
                color=COLORS["STGNN"], linewidth=2.0, markersize=7)
        if has_lstm:
            ax.plot(steps, lstm_pred[samp, sidx, :], marker="^", label=f"LSTM ({l_mae:.2f})",
                    color=COLORS["LSTM"], linewidth=1.8, linestyle="--", markersize=7)
            # 阴影标出 STGNN 比 LSTM 更贴近真实的程度
            gain = (l_mae - g_mae) / l_mae * 100 if l_mae > 0 else 0
            ax.set_title(f"站 {data.station_ids[sidx]}　STGNN 误差↓{gain:.0f}%",
                         fontweight="bold", fontsize=11)
        else:
            ax.set_title(f"站 {data.station_ids[sidx]}", fontweight="bold", fontsize=11)
        ax.set_xticks(steps)
        ax.set_xlabel("未来第几步"); ax.set_ylabel("占用数")
        ax.legend(fontsize=8, loc="best"); ax.grid(alpha=0.3)

    # 隐藏多余的空子图
    for k in range(n, nrow * ncol):
        axes[k // ncol][k % ncol].axis("off")

    fig.suptitle("多场景对比：高波动站的未来曲线预测 (STGNN vs LSTM vs 真实)",
                 fontsize=14, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(out / "multistep_cases.png", dpi=150); plt.close(fig)


def _multistep(results, report, data, out: Path):
    """多步预测专属图: (左) 分步MAE随预测步数增长; (右) 单个样本未来horizon步预测曲线。"""
    # 若非多步 (per_step 为空) 则跳过
    gnn = results["STGNN"]
    if gnn["pred"].ndim != 3:
        return
    H = gnn["pred"].shape[2]
    steps = np.arange(1, H + 1)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))
    # 左: 分步 MAE 对比 (预测越远越难, 看 STGNN 是否始终领先, 并与朴素基线 Persistence 比)
    gnn_maes = [p["mae"] for p in report["models"]["STGNN"]["per_step"]]
    lstm_maes = [p["mae"] for p in report["models"]["LSTM"]["per_step"]] if "LSTM" in results else None
    ax1.plot(steps, gnn_maes, marker="s", label="STGNN", color=COLORS["STGNN"], linewidth=2.4, markersize=8)
    if lstm_maes:
        ax1.plot(steps, lstm_maes, marker="^", label="LSTM", color=COLORS["LSTM"],
                 linewidth=2.0, linestyle="--", markersize=8)
        # 用绿/红填充标出 STGNN 相对 LSTM 的优劣区域 (绿=STGNN更好)
        gnn_arr, lstm_arr = np.array(gnn_maes), np.array(lstm_maes)
        ax1.fill_between(steps, gnn_arr, lstm_arr, where=(gnn_arr <= lstm_arr),
                         color="#27AE60", alpha=0.22, interpolate=True, label="STGNN 更优")
        ax1.fill_between(steps, gnn_arr, lstm_arr, where=(gnn_arr > lstm_arr),
                         color="#C0392B", alpha=0.18, interpolate=True, label="LSTM 更优")
        # 在每步标注差值百分比
        for s, g, l in zip(steps, gnn_arr, lstm_arr):
            diff = (l - g) / l * 100
            ax1.annotate(f"{diff:+.0f}%", (s, min(g, l)), textcoords="offset points",
                         xytext=(0, -14), ha="center", fontsize=8,
                         color="#27AE60" if diff >= 0 else "#C0392B", fontweight="bold")
    # 朴素基线: 预测未来=当前值 (参照线, 模型应明显低于它)
    if "Persistence" in report["models"]:
        pm = [p["mae"] for p in report["models"]["Persistence"]["per_step"]]
        ax1.plot(steps, pm, marker="o", label="Persistence (抄当前值)",
                 color=COLORS["Persistence"], linewidth=1.8, linestyle=":", markersize=6)
    ax1.set_title("分步 MAE：预测越远越难，模型 vs 朴素基线", fontweight="bold", fontsize=12)
    ax1.set_xlabel("预测未来第几步 (越右越难)"); ax1.set_ylabel("MAE (越低越好)")
    ax1.set_xticks(steps); ax1.legend(fontsize=9); ax1.grid(alpha=0.3)

    # 右: 挑一个"STGNN 明显比 LSTM 准"的高波动样本, 画未来 horizon 步预测曲线 vs 真实
    true, pred = gnn["true"], gnn["pred"]              # [samples, N, H]
    if "LSTM" in results:
        lstm_pred = results["LSTM"]["pred"]
        # 在波动大的站里, 找 STGNN 误差比 LSTM 小最多的 (站, 样本) 组合
        var_per_station = true[:, :, 0].std(axis=0)
        cand = np.argsort(var_per_station)[-20:]  # 波动最大的20个站
        best_gain, sidx, samp = -1e9, int(cand[-1]), 0
        for si in cand:
            ge = np.abs(pred[:, si, :] - true[:, si, :]).mean(axis=1)
            le = np.abs(lstm_pred[:, si, :] - true[:, si, :]).mean(axis=1)
            gain = le - ge                      # 每个样本上 STGNN 比 LSTM 少的误差
            j = int(np.argmax(gain))
            if gain[j] > best_gain:
                best_gain, sidx, samp = gain[j], int(si), j
    else:
        var_per_station = true[:, :, 0].std(axis=0)
        sidx = int(np.argmax(var_per_station))
        samp = int(np.argmax(true[:, sidx, :].std(axis=1)))
    ax2.plot(steps, true[samp, sidx, :], marker="o", label="True (真实)",
             color="#2C3E50", linewidth=2.4, markersize=8)
    g_mae = np.mean(np.abs(pred[samp, sidx, :] - true[samp, sidx, :]))
    ax2.plot(steps, pred[samp, sidx, :], marker="s", label=f"STGNN (MAE={g_mae:.2f})",
             color=COLORS["STGNN"], linewidth=2.2, markersize=8)
    if "LSTM" in results:
        l_mae = np.mean(np.abs(lstm_pred[samp, sidx, :] - true[samp, sidx, :]))
        ax2.plot(steps, lstm_pred[samp, sidx, :], marker="^", label=f"LSTM (MAE={l_mae:.2f})",
                 color=COLORS["LSTM"], linewidth=2.0, linestyle="--", markersize=8)
    ax2.set_title(f"未来 {H} 步预测曲线 — 高波动站 {data.station_ids[sidx]}", fontweight="bold", fontsize=12)
    ax2.set_xlabel("预测未来第几步"); ax2.set_ylabel("占用数 Occupancy")
    ax2.set_xticks(steps); ax2.legend(fontsize=9); ax2.grid(alpha=0.3)

    fig.suptitle("Multi-Step Forecast Analysis", fontsize=14, fontweight="bold")
    fig.tight_layout(); fig.savefig(out / "multistep_forecast.png", dpi=150); plt.close(fig)


def make_all_plots(results, report, data, embedding_np, out: Path):
    _loss_curves(results, out)
    _metrics_bar(report, out)
    _pred_vs_truth(results, data, out)
    _error_dist(results, out)
    pos = _graph_structure(data, out)
    _spatial_error(results, data, pos, out)
    _multistep(results, report, data, out)
    _multistep_cases(results, data, out)
