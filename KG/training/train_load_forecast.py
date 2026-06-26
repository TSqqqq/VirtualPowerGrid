from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Tuple

import numpy as np

from datasets.feature_builder import save_scaler
from datasets.temporal_graph_dataset import WindowDataset, build_load_forecast_dataset, train_val_test_split
from training.evaluate import regression_metrics

try:
    import torch
    from torch import nn
    from torch.utils.data import DataLoader, TensorDataset
except ImportError:  # pragma: no cover
    torch = None
    nn = None
    DataLoader = None
    TensorDataset = None


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Train the first load forecasting baseline for the EV-grid-carbon KG.")
    parser.add_argument("--csv", nargs="+", default=[str(PROJECT_ROOT / "data" / "EV_Dataset_Commercial.csv")])
    parser.add_argument("--kg", default=str(PROJECT_ROOT / "grid_kg.json"))
    parser.add_argument("--window-size", type=int, default=6, help="Number of history steps in each sample.")
    parser.add_argument("--horizon", type=int, default=1, help="Forecast horizon in sampled steps.")
    parser.add_argument("--resample-seconds", type=int, default=300, help="Use <=1 to disable resampling.")
    parser.add_argument("--max-rows", type=int, default=None, help="Optional debug limit for CSV rows.")
    parser.add_argument("--model", choices=["gnn", "lstm", "mlp"], default="gnn")
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--hidden-size", type=int, default=64)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--output-dir", default=str(PROJECT_ROOT / "processed" / "load_forecast"))
    args = parser.parse_args()

    if torch is None:
        raise SystemExit(
            "PyTorch is not installed. Install torch to run training, or use dataset builders for preprocessing only."
        )

    resample_seconds = None if args.resample_seconds <= 1 else args.resample_seconds
    dataset = build_load_forecast_dataset(
        csv_paths=args.csv,
        kg_path=args.kg,
        window_size=args.window_size,
        horizon=args.horizon,
        resample_seconds=resample_seconds,
        max_rows=args.max_rows,
    )
    train_data, val_data, test_data = train_val_test_split(dataset)

    model = _build_model(
        args.model,
        input_size=dataset.input_size,
        sequence_length=dataset.sequence_length,
        hidden_size=args.hidden_size,
        feature_columns=dataset.feature_columns,
    )
    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr)
    loss_fn = nn.MSELoss()

    train_loader = _to_loader(train_data, args.batch_size, shuffle=True)
    val_loader = _to_loader(val_data, args.batch_size, shuffle=False)

    best_val = float("inf")
    best_state = None
    for epoch in range(1, args.epochs + 1):
        train_loss = _run_epoch(model, train_loader, loss_fn, optimizer=optimizer)
        val_loss = _run_epoch(model, val_loader, loss_fn, optimizer=None) if len(val_data.x) else float("nan")
        if val_loss < best_val:
            best_val = val_loss
            best_state = {key: value.detach().cpu().clone() for key, value in model.state_dict().items()}
        print(f"epoch={epoch:03d} train_loss={train_loss:.4f} val_loss={val_loss:.4f}")

    if best_state is not None:
        model.load_state_dict(best_state)

    test_predictions, test_targets = _predict(model, test_data)
    metrics = regression_metrics(test_targets, test_predictions) if len(test_data.x) else {}

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), output_dir / "model.pt")
    if train_data.scaler is not None:
        save_scaler(output_dir / "feature_scaler.json", train_data.scaler)
    with (output_dir / "metrics.json").open("w", encoding="utf-8") as file:
        json.dump(metrics, file, ensure_ascii=False, indent=2)
    with (output_dir / "feature_columns.json").open("w", encoding="utf-8") as file:
        json.dump(dataset.feature_columns, file, ensure_ascii=False, indent=2)

    print("test_metrics=", json.dumps(metrics, ensure_ascii=False))
    print(f"saved_to={output_dir}")


def _build_model(model_name: str, input_size: int, sequence_length: int, hidden_size: int, feature_columns=None):
    from models.temporal_gnn import LSTMLoadForecaster, MLPTemporalForecaster, SpatioTemporalGNNForecaster

    if model_name == "mlp":
        return MLPTemporalForecaster(input_size=input_size, sequence_length=sequence_length, hidden_size=hidden_size)
    if model_name == "lstm":
        return LSTMLoadForecaster(input_size=input_size, hidden_size=hidden_size)
    # 默认 gnn: 时空图神经网络 (空间消息传递 + GRU 时序)
    from datasets.feature_builder import build_node_index_groups

    node_index_groups = build_node_index_groups(feature_columns)
    return SpatioTemporalGNNForecaster(node_index_groups=node_index_groups, hidden_size=hidden_size)


def _to_loader(dataset: WindowDataset, batch_size: int, shuffle: bool) -> DataLoader:
    x = torch.tensor(dataset.x, dtype=torch.float32)
    y = torch.tensor(dataset.y, dtype=torch.float32)
    return DataLoader(TensorDataset(x, y), batch_size=batch_size, shuffle=shuffle)


def _run_epoch(model, loader, loss_fn, optimizer=None) -> float:
    is_train = optimizer is not None
    model.train(is_train)
    total_loss = 0.0
    total_count = 0
    for x, y in loader:
        if is_train:
            optimizer.zero_grad()
        prediction = model(x)
        loss = loss_fn(prediction, y)
        if is_train:
            loss.backward()
            optimizer.step()
        total_loss += float(loss.detach().cpu()) * x.shape[0]
        total_count += x.shape[0]
    return total_loss / max(total_count, 1)


def _predict(model, dataset: WindowDataset) -> Tuple[np.ndarray, np.ndarray]:
    if len(dataset.x) == 0:
        return np.array([]), np.array([])
    model.eval()
    with torch.no_grad():
        prediction = model(torch.tensor(dataset.x, dtype=torch.float32)).cpu().numpy()
    return prediction, dataset.y


if __name__ == "__main__":
    main()
