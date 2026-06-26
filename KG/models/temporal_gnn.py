from __future__ import annotations

try:
    import torch
    from torch import nn
except ImportError:  # pragma: no cover
    torch = None
    nn = None


class LSTMLoadForecaster(nn.Module):
    def __init__(self, input_size: int, hidden_size: int = 64, num_layers: int = 2, dropout: float = 0.1):
        if nn is None:
            raise ImportError("PyTorch is required to use LSTMLoadForecaster. Install torch first.")
        super().__init__()
        lstm_dropout = dropout if num_layers > 1 else 0.0
        self.encoder = nn.LSTM(
            input_size=input_size,
            hidden_size=hidden_size,
            num_layers=num_layers,
            dropout=lstm_dropout,
            batch_first=True,
        )
        self.head = nn.Sequential(
            nn.LayerNorm(hidden_size),
            nn.Linear(hidden_size, hidden_size // 2),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_size // 2, 1),
        )

    def forward(self, x):
        output, _ = self.encoder(x)
        last_state = output[:, -1, :]
        return self.head(last_state)


class MLPTemporalForecaster(nn.Module):
    def __init__(self, input_size: int, sequence_length: int, hidden_size: int = 128, dropout: float = 0.1):
        if nn is None:
            raise ImportError("PyTorch is required to use MLPTemporalForecaster. Install torch first.")
        super().__init__()
        flattened_size = input_size * sequence_length
        self.model = nn.Sequential(
            nn.Flatten(),
            nn.Linear(flattened_size, hidden_size),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_size, hidden_size // 2),
            nn.ReLU(),
            nn.Linear(hidden_size // 2, 1),
        )

    def forward(self, x):
        return self.model(x)


class SpatioTemporalGNNForecaster(nn.Module):
    """时空 GNN 负载预测器: 空间用异构 GNN 串门, 时间用 GRU 串历史。

    这是从 LSTM(纯时序)升级到 GNN 范式的核心模型。前向过程:
      输入 x: [batch, window, feature_dim]
        │
        ├─ 对窗口里"每一个时刻"分别做图消息传递(GridNode->Station->Charger),
        │   得到每个时刻"已感知邻居"的充电桩向量 [batch, window, hidden]
        │
        ├─ 把这串带空间信息的时刻向量喂给 GRU, 学习时间演变
        │
        └─ 取最后一步隐藏状态 -> 预测头 -> 下一时刻 Power_kW

    与 LSTM 的区别: LSTM 直接吃原始拼接特征(看不到结构);
    本模型先让每个时刻在"桩-站-网"小图上聚合, 再进时序模块。
    """

    def __init__(
        self,
        node_index_groups: "dict[str, list[int]]",
        hidden_size: int = 64,
        gnn_layers: int = 2,
        gru_layers: int = 2,
        dropout: float = 0.1,
    ):
        if nn is None:
            raise ImportError("PyTorch is required to use SpatioTemporalGNNForecaster. Install torch first.")
        super().__init__()
        from models.hetero_gnn import HeteroGraphEncoder

        self.graph_encoder = HeteroGraphEncoder(
            node_index_groups=node_index_groups, hidden_size=hidden_size, num_layers=gnn_layers
        )
        gru_dropout = dropout if gru_layers > 1 else 0.0
        self.temporal = nn.GRU(
            input_size=hidden_size,
            hidden_size=hidden_size,
            num_layers=gru_layers,
            dropout=gru_dropout,
            batch_first=True,
        )
        self.head = nn.Sequential(
            nn.LayerNorm(hidden_size),
            nn.Linear(hidden_size, hidden_size // 2),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_size // 2, 1),
        )

    def forward(self, x):
        # x: [batch, window, feature_dim]
        batch, window, feature_dim = x.shape
        # 逐时刻做图消息传递: 把 (batch, window) 压平成大 batch 一次处理, 再还原时间维
        flat = x.reshape(batch * window, feature_dim)
        node_repr = self.graph_encoder(flat)  # [batch*window, hidden]
        node_repr = node_repr.reshape(batch, window, -1)  # [batch, window, hidden]
        # 时间维: GRU 串起各时刻的图表示
        output, _ = self.temporal(node_repr)
        last_state = output[:, -1, :]
        return self.head(last_state)

