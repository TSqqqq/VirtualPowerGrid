# 车网碳知识图谱第二阶段：GNN 预测设计建议

## 1. 核心目标

当前项目已经具备车网碳知识图谱基础，包括车辆、电池、连接器、充电站、充电桩、电网节点、区域、充电事件和停车事件等实体。下一阶段的目标是：在节点 embedding 已经完成的前提下，结合仿真时序数据，用图神经网络预测未来状态。

重点任务建议先做两个：

- 负载预测：预测充电桩或充电站未来 `Power_kW`、总负载、占用率。
- 充电位置推荐：给候选 station / charger 打分，输出 Top-K 最优充电位置。

核心判断：**节点 embedding 只能表达静态语义，不能表达实时负载、SOC、电价、天气等动态状态。第二阶段应做异构时空图预测，而不是简单的“embedding -> GNN -> 输出”。**

推荐形式：

```text
节点输入(t) = 节点 embedding + 静态属性 + 动态状态(t) + 时间特征(t)
```

## 2. 最终架构

```mermaid
flowchart TD
    A[KG 静态图谱<br/>车辆-桩-站-网-事件] --> D[动态图样本构造]
    B[节点 embedding<br/>第一阶段已完成] --> D
    C[EV_Dataset 时序数据<br/>Power/SOC/电价/天气/时间] --> D
    K[kg_id_stats<br/>节点 ID 对齐] --> D

    D --> E[时间窗口图样本<br/>Graph t-L 到 t]
    E --> F[特征拼接<br/>embedding + 静态属性 + 动态状态]
    F --> G[异构 GNN<br/>HeteroGraphSAGE / GAT]
    G --> H[时序模型<br/>GRU / TCN]

    H --> I[负载预测 Head]
    H --> J[位置推荐 Head]

    I --> I1[未来 Power_kW]
    I --> I2[站点总负载 / 占用率]
    J --> J1[候选站点/充电桩分数]
    J --> J2[Top-K 最优充电位置]
```

这套架构分为四层：

- 数据层：读取 `grid_kg.json`、`kg_id_stats.json`、节点 embedding 和 `EV_Dataset_*.csv`。
- 样本层：按时间窗口构造动态图，例如 `Graph(t-30min : t) -> y(t+15min)`。
- 模型层：用异构 GNN 学习车-桩-站-网结构，再用 GRU/TCN 学习时间变化。
- 输出层：预测未来负载，或对候选充电位置排序。

## 3. 已有数据如何对应模型输入

当前项目已有的数据已经足够做第一版模型，不需要额外引入外部数据。

| 输入类型 | 具体字段 / 内容 | 数据来源 | 是否已有 |
| --- | --- | --- | --- |
| 静态图结构 | `LOCATED_IN`、`OCCURS_AT`、`APPLY_TO`、`HAS_ATTRIBUTE`、`COMPATIBLE_WITH` | `grid_kg.json`、车端 KG | 已有 |
| 节点 ID 映射 | 字符串 ID 与整数 ID 对齐 | `kg_id_stats.json` | 已有 |
| 节点 embedding | 每个节点的向量 | 第一阶段向量化结果 | 已假设完成 |
| 充电桩状态 | `Power_kW`、`Current_A`、`Voltage_V`、`Rated_Power_kW` | `EV_Dataset_*.csv` | 已有 |
| 车辆状态 | `Battery_Capacity_kWh`、`SOC_percent`、`Target_SOC_percent` | `EV_Dataset_*.csv` | 已有 |
| 停留行为 | `Planned_Stay_h`、`Actual_Stay_h`、`Parking_Grace_h`、`Overstay_s` | `EV_Dataset_*.csv` | 已有 |
| 外部因素 | `Tariff_CNY_per_kWh`、`DayType_Code`、`Weather_Code`、`Holiday_Flag`、`Human_Interference_Flag` | `EV_Dataset_*.csv` | 已有 |
| 时间特征 | `Episode_ID`、`TimeOfDay_s` | `EV_Dataset_*.csv` | 已有 |
| 电网属性 | `max_capacity_MW`、`carbon_factor`、`voltage_level` | `grid_kg.json` | 已有 |
| 站点属性 | `location`、`num_port`、`available_ports`、`max_power_kW` | `grid_kg.json` | 已有 |

## 4. 模型输入输出例子

以 `data/EV_Dataset_Commercial.csv` 中 `Episode_ID=1`、`Charger_ID=1` 为例。原始数据里已经有连续时间点：

| 时间点 | `Power_kW` | `SOC_percent` | `Current_A` | `Voltage_V` | `Tariff_CNY_per_kWh` | `Weather_Code` | `Holiday_Flag` |
| ------ | ---------: | ------------: | ----------: | ----------: | -------------------: | -------------: | -------------: |
| `t-2`  |    87.1716 |       60.3408 |    196.1318 |    444.4542 |                 1.14 |              1 |              0 |
| `t-1`  |    87.2848 |       60.3470 |    196.3900 |    444.4465 |                 1.14 |              1 |              0 |
| `t`    |    87.3981 |       60.3588 |    196.6481 |    444.4390 |                 1.14 |              1 |              0 |
| `t+1`  |    87.5114 |             - |           - |           - |                    - |              - |              - |

一个最小训练样本可以定义为：

```text
输入 X：t-2、t-1、t 三个时间点的图状态
标签 y：t+1 的 Power_kW = 87.5114
```

模型实际输入会把三类信息拼起来：

```text
X(t) = [Charger_1 embedding,
        Charger_1 静态属性,
        Station 静态属性,
        GridNode 静态属性,
        Power_kW/SOC/Current/Voltage/电价/天气/节假日,
        TimeOfDay_s 时间编码]
```

模型输出：

```text
y_hat_load = 预测的 Charger_1 在 t+1 的 Power_kW
loss = MSE(y_hat_load, 87.5114)
```

可视化如下：

```mermaid
flowchart LR
    T1[t-2<br/>Power=87.1716<br/>SOC=60.3408] --> M[异构 GNN + GRU/TCN]
    T2[t-1<br/>Power=87.2848<br/>SOC=60.3470] --> M
    T3[t<br/>Power=87.3981<br/>SOC=60.3588] --> M

    KG[KG 结构<br/>Charger -> Station -> GridNode] --> M
    EMB[节点 embedding] --> M
    ENV[电价/天气/节假日/干扰] --> M

    M --> O1[输出: t+1 负载预测<br/>y_hat_load]
    Y[真实标签<br/>Power_kW=87.5114] -.监督训练.-> O1
```

## 5. 任务定义

| 任务 | 输入 | 输出 | 标签来源 |
| --- | --- | --- | --- |
| 单桩负载预测 | charger embedding + 历史 `Power_kW/SOC/Current/Voltage` + station/grid 属性 + 时间环境 | 未来 `Power_kW` | CSV 下一时刻或未来窗口的 `Power_kW` |
| 站级负载预测 | station embedding + 下属 charger 历史状态 + grid 属性 + 时间环境 | 未来站点总负载、占用率 | 按 station 聚合未来 `Power_kW` |
| 电网压力预测 | grid embedding + 下属 station 负载 + `carbon_factor` + 时间环境 | 未来电网负载率 | 由 station 负载继续聚合 |
| 位置推荐 | 车辆状态 + 候选站/桩状态 + 电价 + 碳因子 + 干扰 + embedding | 候选站/桩 Top-K 分数 | 用已有字段构造代价函数伪标签 |

### 位置推荐的第一版标签

当前数据没有地理距离字段，因此第一版推荐不要依赖距离。可以用已有字段定义“低负载、低电价、低碳、低干扰”的最优位置：

```text
load_rate = Power_kW / Rated_Power_kW

cost = alpha * load_rate
     + beta  * Tariff_CNY_per_kWh
     + gamma * carbon_factor
     + delta * Human_Interference_Flag

score = -cost
```

模型输出候选站点或充电桩的分数：

```text
score(Station_1), score(Station_2), score(Station_3), score(Station_4)
Top-K = argsort(score, descending=True)
```

## 6. 建议模型路线

第一版建议按低风险路线推进：

1. 先做 baseline：MLP / LSTM / TCN，只用 CSV 时序特征预测负载。
2. 再融合节点 embedding：验证 KG embedding 是否提升 MAE/RMSE。
3. 再做异构 GNN：使用 `HeteroGraphSAGE + GRU` 或 `HeteroGAT + GRU`。
4. 最后扩展位置推荐：基于负载、电价、碳因子、干扰构造候选排序。

推荐模型结构：

```text
CSV 时间窗口 + KG 静态拓扑 + 节点 embedding
        -> Feature Encoder
        -> HeteroGraphSAGE / GAT
        -> GRU / TCN
        -> Load Regression Head
        -> Location Ranking Head
```

## 7. 最小可行实现

第一版建议只做一个明确任务：

> 使用 Commercial 场景数据，输入过去 30 分钟，预测未来 15 分钟某充电桩的 `Power_kW`。

实施步骤：

1. 读取 `data/EV_Dataset_Commercial.csv`。
2. 按 `Episode_ID`、`Charger_ID` 分组。
3. 将秒级数据重采样到 5 分钟或 15 分钟。
4. 构造时间窗口：`Graph(t-L : t) -> Power_kW(t+H)`。
5. 输入特征使用 `Power_kW`、`SOC_percent`、`Current_A`、`Voltage_V`、`Tariff_CNY_per_kWh`、`DayType_Code`、`Weather_Code`、`Holiday_Flag`、`Rated_Power_kW`、节点 embedding 和 KG 静态属性。
6. 先训练 LSTM baseline，再训练 `HeteroGraphSAGE + GRU`。
7. 用 MAE、RMSE、MAPE 评价。
8. 有效果后扩展到四类场景和站级负载预测。

## 8. 工程建议

建议在 `KG` 下新增训练相关目录，不要把训练逻辑写进 `grid_kg_generate.py` 或 `car_kg_generate.py`：

```text
KG/
    datasets/
        temporal_graph_dataset.py
        feature_builder.py
        label_builder.py
    models/
        hetero_gnn.py
        temporal_gnn.py
        prediction_heads.py
    training/
        train_load_forecast.py
        train_location_recommendation.py
        evaluate.py
    processed/
        graph_windows.pt
        node_feature_stats.json
        label_stats.json
```

关键点：

- `kg_id_stats.json` 用来对齐 KG 节点、embedding 行号和 GNN 节点索引。
- `grid_kg.json` 提供静态拓扑和站/网属性。
- `EV_Dataset_*.csv` 提供动态特征和监督标签。
- `load_event_from table.py` 的 CSV 解析逻辑可重构为数据集构造函数。

## 9. 注意事项

- 不要只用静态 embedding 预测未来，否则模型缺少实时状态。
- 不要随机打散所有 CSV 行，应按 `Episode_ID` 或时间段划分训练/验证/测试，避免数据泄漏。
- 秒级数据量大，第一版建议重采样到 5 分钟或 15 分钟。
- 负载预测标签明确，应先做；位置推荐的“最优”需要用业务目标或代价函数定义。
- 当前仿真数据未必有真实车型 ID，车端 KG 可先作为属性增强，不要过度依赖随机车辆关联。

## 10. 总结

第二阶段的核心路线是：

```text
已有 KG + 已训练节点 embedding + 已有 EV_Dataset 时序数据
        -> 时间窗口异构图样本
        -> HeteroGraphSAGE/GAT + GRU/TCN
        -> 负载预测 + 充电位置推荐
```

这条路线能充分利用当前已有数据：KG 提供结构语义，embedding 提供节点表示，CSV 提供动态状态和监督标签。建议先从单桩负载预测做起，跑通数据集、baseline 和 GNN，再逐步扩展到站级预测、区域/电网压力预测和低碳充电推荐。
