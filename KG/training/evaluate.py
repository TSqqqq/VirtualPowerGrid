from __future__ import annotations

from typing import Dict

import numpy as np


def regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, float]:
    y_true = y_true.reshape(-1).astype(float)
    y_pred = y_pred.reshape(-1).astype(float)
    errors = y_pred - y_true
    mae = float(np.mean(np.abs(errors)))
    rmse = float(np.sqrt(np.mean(errors**2)))
    # sMAPE: 对称平均绝对百分比误差, 值域 [0%, 200%], 不会爆炸
    denom = (np.abs(y_true) + np.abs(y_pred)) / 2.0
    denom = np.maximum(denom, 1e-6)
    smape = float(np.mean(np.abs(errors) / denom) * 100.0)
    return {"mae": mae, "rmse": rmse, "smape": smape}


def ranking_metrics(y_true: np.ndarray, scores: np.ndarray, mask: np.ndarray, top_k: int = 3) -> Dict[str, float]:
    if len(y_true) == 0:
        return {}

    masked_scores = scores.copy()
    masked_scores[~mask] = -np.inf
    order = np.argsort(-masked_scores, axis=1)
    top1 = order[:, 0]
    topk = order[:, : min(top_k, order.shape[1])]

    top1_accuracy = float(np.mean(top1 == y_true))
    topk_accuracy = float(np.mean([target in candidates for target, candidates in zip(y_true, topk)]))

    reciprocal_ranks = []
    for target, ranking in zip(y_true, order):
        positions = np.where(ranking == target)[0]
        reciprocal_ranks.append(1.0 / float(positions[0] + 1) if len(positions) else 0.0)

    return {
        "top1_accuracy": top1_accuracy,
        f"top{top_k}_accuracy": topk_accuracy,
        "mrr": float(np.mean(reciprocal_ranks)),
    }
