from __future__ import annotations

try:
    import torch
    from torch import nn
except ImportError:  # pragma: no cover
    torch = None
    nn = None


class StaticContextEncoder(nn.Module):
    """Lightweight placeholder for KG context encoding before a PyG hetero GNN is introduced.

    The current minimum implementation already injects KG-derived station/grid attributes into
    every time step. This encoder keeps a clear replacement point for a future HeteroGraphSAGE
    module without forcing PyTorch Geometric as an immediate dependency.
    """

    def __init__(self, input_size: int, output_size: int):
        if nn is None:
            raise ImportError("PyTorch is required to use StaticContextEncoder. Install torch first.")
        super().__init__()
        self.projection = nn.Sequential(
            nn.Linear(input_size, output_size),
            nn.ReLU(),
            nn.LayerNorm(output_size),
        )

    def forward(self, x):
        return self.projection(x)


class HeteroNodeEncoder(nn.Module):
    """把三类节点(charger/station/grid)各自的原始特征, 投影到统一的隐藏维度。

    不同节点特征维度不同(如 charger 14 维、station 4 维、grid 2 维),
    必须先各用一个独立的小线性层映射成同样宽度的向量, 之后才能在图上互相传递。
    """

    def __init__(self, node_input_sizes: "dict[str, int]", hidden_size: int):
        if nn is None:
            raise ImportError("PyTorch is required to use HeteroNodeEncoder. Install torch first.")
        super().__init__()
        self.encoders = nn.ModuleDict()
        for node_type, in_size in node_input_sizes.items():
            # in_size 可能为 0 (该节点类型在当前特征集中缺列), 用 1 占位避免空层
            safe_in = max(int(in_size), 1)
            self.encoders[node_type] = nn.Sequential(
                nn.Linear(safe_in, hidden_size),
                nn.ReLU(),
                nn.LayerNorm(hidden_size),
            )

    def forward(self, node_features: "dict[str, torch.Tensor]") -> "dict[str, torch.Tensor]":
        return {node_type: self.encoders[node_type](feat) for node_type, feat in node_features.items()}


class HierarchicalMessagePassing(nn.Module):
    """一层"消息传递"(串门): 沿 GridNode -> Station -> Charger 方向聚合邻居信息。

    每个充电桩在每一层都会:
      1. 收集它的邻居(它所在的 Station, 以及 Station 上游的 GridNode)的当前向量;
      2. 把邻居信息和"自己原来的向量"拼在一起;
      3. 过一个小神经网络, 更新成"新的自己"。

    本项目每个样本是"一个充电桩 + 它唯一的站 + 唯一的电网"组成的层级链,
    因此邻居聚合就是把对应的 station / grid 向量直接拼接(无需复杂的邻接矩阵)。
    多层堆叠 => 信息可以从 grid 经 station 传到 charger(2 跳)。
    """

    def __init__(self, hidden_size: int):
        if nn is None:
            raise ImportError("PyTorch is required to use HierarchicalMessagePassing. Install torch first.")
        super().__init__()
        # grid 把消息送给 station: 更新 station = f(station_self ⊕ grid)
        self.station_update = nn.Sequential(
            nn.Linear(hidden_size * 2, hidden_size),
            nn.ReLU(),
            nn.LayerNorm(hidden_size),
        )
        # station 把消息送给 charger: 更新 charger = f(charger_self ⊕ station)
        self.charger_update = nn.Sequential(
            nn.Linear(hidden_size * 2, hidden_size),
            nn.ReLU(),
            nn.LayerNorm(hidden_size),
        )

    def forward(self, h: "dict[str, torch.Tensor]") -> "dict[str, torch.Tensor]":
        grid = h["grid"]
        station = h["station"]
        charger = h["charger"]

        # 第一跳: grid -> station (残差连接, 保留 station 自身信息)
        station_new = self.station_update(torch.cat([station, grid], dim=-1)) + station
        # 第二跳: station(已含 grid 信息) -> charger
        charger_new = self.charger_update(torch.cat([charger, station_new], dim=-1)) + charger

        return {"grid": grid, "station": station_new, "charger": charger_new}


class HeteroGraphEncoder(nn.Module):
    """把"某一个时刻"的图状态编码成充电桩节点向量。

    流程: 切分特征 -> 三类节点各自投影 -> 多层消息传递 -> 输出 charger 节点向量。
    输入 x: [..., feature_dim] (单个时刻的拼接特征, 前面可带 batch/time 维)
    输出:   [..., hidden_size]  (该时刻"已串完门"的充电桩表示)
    """

    def __init__(self, node_index_groups: "dict[str, list[int]]", hidden_size: int = 64, num_layers: int = 2):
        if nn is None:
            raise ImportError("PyTorch is required to use HeteroGraphEncoder. Install torch first.")
        super().__init__()
        self.node_index_groups = {k: list(v) for k, v in node_index_groups.items()}
        node_input_sizes = {k: len(v) for k, v in self.node_index_groups.items()}
        self.encoder = HeteroNodeEncoder(node_input_sizes, hidden_size)
        self.layers = nn.ModuleList([HierarchicalMessagePassing(hidden_size) for _ in range(max(num_layers, 1))])

    def _split_nodes(self, x: "torch.Tensor") -> "dict[str, torch.Tensor]":
        nodes: "dict[str, torch.Tensor]" = {}
        for node_type, indices in self.node_index_groups.items():
            if indices:
                idx = torch.as_tensor(indices, dtype=torch.long, device=x.device)
                nodes[node_type] = x.index_select(-1, idx)
            else:
                # 该节点类型无特征列, 用零向量占位 (保持图结构完整)
                nodes[node_type] = x.new_zeros((*x.shape[:-1], 1))
        return nodes

    def forward(self, x: "torch.Tensor") -> "torch.Tensor":
        node_features = self._split_nodes(x)
        h = self.encoder(node_features)
        for layer in self.layers:
            h = layer(h)
        return h["charger"]
