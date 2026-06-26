"""时空 GNN vs LSTM 训练 / 评估 / 可视化主脚本。

产出 (全部存到 ./outputs/):
  · loss_curves.png        训练/验证损失曲线 (GNN vs LSTM)
  · metrics_comparison.png 测试集指标柱状对比 (MAE/RMSE/R²)
  · prediction_vs_truth.png 若干站的预测 vs 真实曲线
  · error_distribution.png  误差分布直方图
  · graph_structure.png     充电站图拓扑可视化 (空间分布+连边)
  · spatial_error.png       各站误差的空间热力散点
  · report.json             完整数值报告

运行: conda run -n rft python train.py
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn

from data_loader import build_spatiotemporal_dataset, split_dataset, DATA_DIR
from embedding_builder import build_station_embeddings
from models import SpatioTemporalGNN, LSTMBaseline

OUT = Path(__file__).resolve().parent / "outputs"
OUT.mkdir(exist_ok=True)

WINDOW = 24
HORIZON = 6
MAX_STEPS = 5000
EPOCHS = 150
BATCH = 32
PATIENCE = 30
HIDDEN = 96
SEED = 42

# ── STGNN 专属容量 (加大版): 比基线更宽更深, 配更多注意力头 ──
# 加大主模型容量以追求更好的拟合; LSTM 基线保持 HIDDEN 不变作为参照。
STGNN_HIDDEN = 160
STGNN_GNN_LAYERS = 3
STGNN_GRU_LAYERS = 2
STGNN_HEADS = 8


def set_seed(seed: int = SEED) -> None:
    """固定随机种子, 保证 STGNN / LSTM 在同一初始化与数据洗牌下对比, 结果可复现。"""
    import random
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    err = y_pred - y_true
    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err ** 2)))
    ss_res = float(np.sum(err ** 2))
    ss_tot = float(np.sum((y_true - y_true.mean()) ** 2)) + 1e-9
    r2 = 1.0 - ss_res / ss_tot
    return {"mae": mae, "rmse": rmse, "r2": r2}


def make_loaders(x, y, batch, shuffle):
    xt = torch.tensor(x, dtype=torch.float32)
    yt = torch.tensor(y, dtype=torch.float32)
    ds = torch.utils.data.TensorDataset(xt, yt)
    return torch.utils.data.DataLoader(ds, batch_size=batch, shuffle=shuffle)


def change_weighted_loss(pred, target, base, beta=4.0, trend_w=0.3):
    """变化加权 + 趋势一致性 SmoothL1 损失。

    问题: 占用序列极平滑(自相关0.999), 平稳样本占99%+, 普通损失会被"预测水平线"主导,
    模型学不会罕见但重要的突变。
    做法:
      (1) 变化加权: 给"未来值偏离当前值越多"的样本(即真实发生了变化)越高的权重:
              weight = 1 + beta · |target - base|
          让模型把注意力放到"会变化"的时刻, 而不是躺平输出当前值。
      (2) 趋势一致性: 沿 horizon 方向做差分, 惩罚"预测的涨跌方向"与"真实涨跌方向"不一致。
          把 base 接在序列最前面, 得到含首步的完整差分序列, 用 1 - cos 对齐方向, 直接
          激励模型预测拐点(升->降/降->升), 而不是输出平滑水平线。
    base: [B, N, 1] 当前占用基线(广播到 horizon)。
    """
    per_elem = torch.nn.functional.smooth_l1_loss(pred, target, reduction="none")  # [B,N,H]
    weight = 1.0 + beta * (target - base).abs()
    main_loss = (per_elem * weight).mean()

    # 趋势项: 把当前值 base 拼到预测/真实序列最前, 求一阶差分(含"base->step1")
    pred_seq = torch.cat([base, pred], dim=-1)      # [B,N,H+1]
    true_seq = torch.cat([base, target], dim=-1)    # [B,N,H+1]
    pred_diff = pred_seq[..., 1:] - pred_seq[..., :-1]   # [B,N,H] 预测的每步涨跌
    true_diff = true_seq[..., 1:] - true_seq[..., :-1]   # [B,N,H] 真实的每步涨跌
    # 方向对齐: 真实变化越大的步权重越高, 用 (pred_diff - true_diff)^2 直接拟合涨跌幅度
    trend_loss = ((pred_diff - true_diff) ** 2).mean()
    return main_loss + trend_w * trend_loss


def train_model(name, model, loaders, edge_index, static, embedding, device, occ_mean, occ_std, edge_weight=None):
    train_loader, val_loader, test_loader = loaders
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode="min", factor=0.5, patience=8)
    loss_fn = nn.SmoothL1Loss()

    history = {"train": [], "val": []}
    best_val, best_state, patience = float("inf"), None, 0
    t0 = time.time()

    for epoch in range(1, EPOCHS + 1):
        model.train()
        tl, tc = 0.0, 0
        for xb, yb in train_loader:
            xb, yb = xb.to(device), yb.to(device)
            optimizer.zero_grad()
            pred = model(xb, static, edge_index, embedding, edge_weight)
            base = xb[:, -1, :, 0].unsqueeze(-1)  # 当前占用基线 [B,N,1]
            loss = change_weighted_loss(pred, yb, base)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            optimizer.step()
            tl += loss.item() * xb.size(0)
            tc += xb.size(0)
        train_loss = tl / max(tc, 1)

        model.eval()
        vl, vc = 0.0, 0
        with torch.no_grad():
            for xb, yb in val_loader:
                xb, yb = xb.to(device), yb.to(device)
                # 验证用普通损失, 保证早停/对比的公平与稳定
                vl += loss_fn(model(xb, static, edge_index, embedding, edge_weight), yb).item() * xb.size(0)
                vc += xb.size(0)
        val_loss = vl / max(vc, 1)
        scheduler.step(val_loss)
        history["train"].append(train_loss)
        history["val"].append(val_loss)
        print(f"  [{name}] epoch {epoch:02d}  train={train_loss:.4f}  val={val_loss:.4f}")

        if val_loss < best_val:
            best_val, patience = val_loss, 0
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        else:
            patience += 1
            if patience >= PATIENCE:
                print(f"  [{name}] early stop @ epoch {epoch}")
                break

    if best_state:
        model.load_state_dict(best_state)
    train_time = time.time() - t0

    # 测试集预测 (反归一化回真实占用数)
    model.eval()
    preds, trues = [], []
    with torch.no_grad():
        for xb, yb in test_loader:
            xb = xb.to(device)
            p = model(xb, static, edge_index, embedding, edge_weight).cpu().numpy()
            preds.append(p)
            trues.append(yb.numpy())
    pred = np.concatenate(preds) * occ_std + occ_mean
    true = np.concatenate(trues) * occ_std + occ_mean
    metrics = regression_metrics(true, pred)
    # 分步指标: 每个预测步 (未来第1~horizon步) 单独的 MAE/RMSE
    per_step = []
    if pred.ndim == 3:  # [samples, N, horizon]
        H = pred.shape[2]
        for s in range(H):
            ps, ts = pred[:, :, s], true[:, :, s]
            per_step.append({
                "step": s + 1,
                "mae": float(np.mean(np.abs(ps - ts))),
                "rmse": float(np.sqrt(np.mean((ps - ts) ** 2))),
            })
    print(f"  [{name}] TEST  MAE={metrics['mae']:.3f}  RMSE={metrics['rmse']:.3f}  R2={metrics['r2']:.4f}")
    if per_step:
        step_str = "  ".join(f"step{p['step']}:{p['mae']:.3f}" for p in per_step)
        print(f"  [{name}] 分步MAE  {step_str}")
    return {"history": history, "metrics": metrics, "train_time": train_time,
            "pred": pred, "true": true, "best_val": best_val, "per_step": per_step}


def main():
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"device: {device}")

    set_seed(SEED)
    print("加载时空图数据...")
    data = build_spatiotemporal_dataset(window=WINDOW, horizon=HORIZON, max_steps=MAX_STEPS)
    print(f"  x={data.x.shape}  y={data.y.shape}  edges={data.edge_index.shape[1]}  stations={len(data.station_ids)}")

    embedding_np = build_station_embeddings(DATA_DIR / "information.csv", data.station_ids)

    (xtr, ytr), (xva, yva), (xte, yte) = split_dataset(data)
    print(f"  split: train={len(xtr)}  val={len(xva)}  test={len(xte)}")

    edge_index = torch.tensor(data.edge_index, dtype=torch.long, device=device)
    static = torch.tensor(data.static, dtype=torch.float32, device=device)
    embedding = torch.tensor(embedding_np, dtype=torch.float32, device=device)
    edge_weight = (torch.tensor(data.edge_weight, dtype=torch.float32, device=device)
                   if data.edge_weight is not None else None)

    loaders = (
        make_loaders(xtr, ytr, BATCH, True),
        make_loaders(xva, yva, BATCH, False),
        make_loaders(xte, yte, BATCH, False),
    )

    dyn_dim = data.x.shape[-1]
    static_dim = data.static.shape[1]
    embed_dim = embedding_np.shape[1]

    report = {"config": {"window": WINDOW, "horizon": HORIZON, "max_steps": MAX_STEPS,
                          "epochs": EPOCHS, "stations": len(data.station_ids),
                          "edges": int(data.edge_index.shape[1])}, "models": {}}
    results = {}

    for name, ctor in [
        ("STGNN", lambda: SpatioTemporalGNN(dyn_dim, static_dim, embed_dim, hidden=STGNN_HIDDEN,
                                            gnn_layers=STGNN_GNN_LAYERS, gru_layers=STGNN_GRU_LAYERS,
                                            heads=STGNN_HEADS, horizon=HORIZON)),
        ("LSTM", lambda: LSTMBaseline(dyn_dim, static_dim, embed_dim, hidden=HIDDEN, num_layers=2, horizon=HORIZON)),
    ]:
        print(f"\n=== 训练 {name} ===")
        set_seed(SEED)  # 每个模型训练前重置种子, 保证初始化/洗牌一致, 对比公平可复现
        model = ctor().to(device)
        n_params = sum(p.numel() for p in model.parameters())
        print(f"  参数量: {n_params:,}")
        res = train_model(name, model, loaders, edge_index, static, embedding, device,
                          data.occ_mean, data.occ_std, edge_weight)
        results[name] = res
        report["models"][name] = {"metrics": res["metrics"], "train_time_s": round(res["train_time"], 1),
                                  "best_val_loss": res["best_val"], "num_params": n_params,
                                  "epochs_run": len(res["history"]["train"]), "per_step": res["per_step"]}

    # ── 持续性基线 (Persistence): 直接"预测未来=当前值"。这是最朴素的参照,
    #    用来诚实衡量模型到底有没有学到"变化" (跑不赢它说明只是在抄当前值)。──
    cur = xte[:, -1, :, 0:1]                       # [samples, N, 1] 当前占用(归一化)
    persist_pred = np.repeat(cur, HORIZON, axis=2) * data.occ_std + data.occ_mean
    persist_true = yte * data.occ_std + data.occ_mean
    persist_metrics = regression_metrics(persist_true, persist_pred)
    persist_per_step = [
        {"step": s + 1,
         "mae": float(np.mean(np.abs(persist_pred[:, :, s] - persist_true[:, :, s]))),
         "rmse": float(np.sqrt(np.mean((persist_pred[:, :, s] - persist_true[:, :, s]) ** 2)))}
        for s in range(HORIZON)
    ]
    report["models"]["Persistence"] = {"metrics": persist_metrics, "per_step": persist_per_step,
                                       "num_params": 0, "note": "naive baseline: future=current"}
    print(f"\n[Persistence 朴素基线] MAE={persist_metrics['mae']:.4f} RMSE={persist_metrics['rmse']:.4f}")

    # ── 对照总结 ──
    print("\n=== 对照 (测试集) ===")
    for m in ["mae", "rmse", "r2"]:
        g, l = report["models"]["STGNN"]["metrics"][m], report["models"]["LSTM"]["metrics"][m]
        better = "STGNN" if (m == "r2" and g > l) or (m != "r2" and g < l) else "LSTM"
        p = persist_metrics[m]
        print(f"  {m.upper():5s}  STGNN={g:.4f}  LSTM={l:.4f}  Persist={p:.4f}  -> {better}")
    g_mae, l_mae = report["models"]["STGNN"]["metrics"]["mae"], report["models"]["LSTM"]["metrics"]["mae"]
    report["gnn_improvement_mae_pct"] = round((l_mae - g_mae) / l_mae * 100, 2)
    print(f"  GNN 相对 LSTM 的 MAE 改善: {report['gnn_improvement_mae_pct']}%")

    (OUT / "report.json").write_text(
        json.dumps({k: v for k, v in report.items()}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告已保存: {OUT/'report.json'}")

    # ── 可视化 ──
    from visualize import make_all_plots
    make_all_plots(results, report, data, embedding_np, OUT)
    print(f"全部可视化已保存到: {OUT}")


if __name__ == "__main__":
    main()
