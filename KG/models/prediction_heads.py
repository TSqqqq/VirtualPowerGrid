from __future__ import annotations

try:
    import torch
    from torch import nn
except ImportError:  # pragma: no cover
    torch = None
    nn = None


class LoadRegressionHead(nn.Module):
    def __init__(self, input_size: int, hidden_size: int = 64):
        if nn is None:
            raise ImportError("PyTorch is required to use LoadRegressionHead. Install torch first.")
        super().__init__()
        self.model = nn.Sequential(
            nn.Linear(input_size, hidden_size),
            nn.ReLU(),
            nn.Linear(hidden_size, 1),
        )

    def forward(self, node_state):
        return self.model(node_state)


class LocationRankingHead(nn.Module):
    def __init__(self, input_size: int, hidden_size: int = 64):
        if nn is None:
            raise ImportError("PyTorch is required to use LocationRankingHead. Install torch first.")
        super().__init__()
        self.scorer = nn.Sequential(
            nn.Linear(input_size, hidden_size),
            nn.ReLU(),
            nn.Linear(hidden_size, 1),
        )

    def forward(self, candidate_states):
        return self.scorer(candidate_states).squeeze(-1)
