# 负载预测最小实现

本目录实现文档中的第一版闭环：从已有 `EV_Dataset_*.csv` 与 `grid_kg.json` 构造时间窗口样本，训练单桩 `Power_kW` 预测模型。

## 数据来源

- `../data/EV_Dataset_Commercial.csv`：默认训练数据。
- `../grid_kg.json`：站点和电网静态属性。
- `../kg_id_stats.json`：后续对齐节点 embedding 与 GNN 节点索引时使用。

## 当前实现

- `datasets/feature_builder.py`：拼接动态特征、KG 静态属性和时间编码。
- `datasets/temporal_graph_dataset.py`：按 `Episode_ID`、`Charger_ID` 分组，重采样并构造窗口。
- `models/temporal_gnn.py`：LSTM/MLP baseline。
- `training/train_load_forecast.py`：训练入口。

当前版本先跑通“KG 属性增强 + 时序预测”的最小闭环，后续可把 `models/hetero_gnn.py` 替换为 PyTorch Geometric 的 `HeteroGraphSAGE/GAT`。

## 运行示例

在 `KG` 目录下运行：

```powershell
python -m training.train_load_forecast --epochs 20 --window-size 6 --horizon 3 --resample-seconds 300
```

含义：

- 每 300 秒采样一次；
- 输入过去 6 个采样点；
- 预测未来第 3 个采样点的 `Power_kW`。

调试时可限制行数：

```powershell
python -m training.train_load_forecast --epochs 2 --max-rows 5000 --resample-seconds 60
```

输出文件默认保存到：

```text
processed/load_forecast/
    model.pt
    feature_scaler.json
    feature_columns.json
    metrics.json
```

## 最佳充电位置推荐

推荐训练入口使用现有四类场景 CSV 作为候选充电位置：

```powershell
python -m training.train_location_recommendation --epochs 20 --resample-seconds 300
```

当前候选为 `Commercial`、`Highway`、`Office`、`Residential`。数据集按同一 `Episode_ID` 和时间桶聚合四类候选状态，用已有字段构造第一版最优标签：

```text
load_rate = Power_kW / Rated_Power_kW
cost = alpha * load_rate
     + beta * Tariff_CNY_per_kWh
     + gamma * grid_carbon_factor
     + delta * Human_Interference_Flag
best_candidate = argmin(cost)
```

训练输出保存到：

```text
processed/location_recommendation/
    model.pt
    feature_scaler.json
    feature_columns.json
    candidate_names.json
    metrics.json
    sample_recommendations.json
```

其中 `sample_recommendations.json` 给出测试样本的 Top-K 候选分数。

## 训练代码对应伪代码

下面的伪代码对应当前实现的数据流，方便对照 `datasets/feature_builder.py`、`datasets/temporal_graph_dataset.py`、`models/temporal_gnn.py` 和 `training/train_load_forecast.py` 理解。

### 1. 数据构造

目标：把已有 CSV 和 KG 静态属性转换成监督学习样本。

```text
输入文件：
    csv_paths = [data/EV_Dataset_Commercial.csv]
    kg_path   = grid_kg.json

超参数：
    window_size      = 6      # 历史窗口长度
    horizon          = 3      # 预测未来第几个采样点
    resample_seconds = 300    # 每 300 秒采样一次

过程：
    kg_context = load_kg_context(grid_kg.json)
        读取 STATION 节点属性：
            station_num_port
            station_available_ports
            station_max_power_kW
            station_location_code
        读取 GRID_NODE 节点属性：
            grid_max_capacity_MW
            grid_carbon_factor

    rows = read_csv(EV_Dataset_Commercial.csv)

    grouped = group_by(rows, key=(Episode_ID, Charger_ID))

    for each (Episode_ID, Charger_ID) group:
        group_rows = sort_by(TimeOfDay_s)
        sampled_rows = resample(group_rows, interval=resample_seconds)

        for each row in sampled_rows:
            dynamic_features = [
                Power_kW,
                SOC_percent,
                Current_A,
                Voltage_V,
                Tariff_CNY_per_kWh,
                DayType_Code,
                Weather_Code,
                Holiday_Flag,
                Human_Interference_Flag,
                Rated_Power_kW,
                Charger_Voltage_Class_V,
                Battery_Capacity_kWh,
                Target_SOC_percent,
                Planned_Stay_h,
                Actual_Stay_h,
                Parking_Grace_h,
                Overstay_s
            ]

            static_features = [
                station_num_port,
                station_available_ports,
                station_max_power_kW,
                station_location_code,
                grid_max_capacity_MW,
                grid_carbon_factor
            ]

            time_features = [
                sin(2π * TimeOfDay_s / 86400),
                cos(2π * TimeOfDay_s / 86400)
            ]

            feature_row = dynamic_features + static_features + time_features

        for start in valid_window_starts:
            X = feature_matrix[start : start + window_size]
            y = Power_kW[start + window_size + horizon - 1]
            group_id = Episode_ID + Charger_ID

            保存样本：
                X -> raw_x
                y -> raw_y
                group_id -> raw_groups
```

构造完成后：

```text
raw_x.shape = [样本数, window_size, feature_dim]
raw_y.shape = [样本数, 1]

当前 feature_dim = 25
    17 个动态特征
    6 个 KG 静态属性
    2 个时间编码特征
```

### 2. 数据划分与标准化

为了减少时序泄漏，当前实现不是随机按行切分，而是按 `Episode_ID + Charger_ID` 分组切分。

```text
unique_groups = unique(raw_groups)

train_groups = 前 70% groups
val_groups   = 中间 15% groups
test_groups  = 后 15% groups

train_data = samples where group_id in train_groups
val_data   = samples where group_id in val_groups
test_data  = samples where group_id in test_groups
```

标准化只在训练集上拟合：

```text
scaler.mean = mean(train_x over all samples and time steps)
scaler.std  = std(train_x over all samples and time steps)

train_x = (train_x - scaler.mean) / scaler.std
val_x   = (val_x   - scaler.mean) / scaler.std
test_x  = (test_x  - scaler.mean) / scaler.std
```

这样验证集和测试集不会参与标准化参数拟合。

### 3. 实际模型输入

当前训练入口会把 numpy 样本转换为 PyTorch `TensorDataset`：

```text
x_batch.shape = [batch_size, window_size, feature_dim]
y_batch.shape = [batch_size, 1]
```

默认命令：

```powershell
python -m training.train_load_forecast --window-size 6 --horizon 3 --resample-seconds 300
```

对应：

```text
x_batch.shape = [batch_size, 6, 25]
y_batch.shape = [batch_size, 1]
```

其中每个时间步的 25 维特征是：

```text
[
    Power_kW,
    SOC_percent,
    Current_A,
    Voltage_V,
    Tariff_CNY_per_kWh,
    DayType_Code,
    Weather_Code,
    Holiday_Flag,
    Human_Interference_Flag,
    Rated_Power_kW,
    Charger_Voltage_Class_V,
    Battery_Capacity_kWh,
    Target_SOC_percent,
    Planned_Stay_h,
    Actual_Stay_h,
    Parking_Grace_h,
    Overstay_s,
    station_num_port,
    station_available_ports,
    station_max_power_kW,
    station_location_code,
    grid_max_capacity_MW,
    grid_carbon_factor,
    time_sin,
    time_cos
]
```

### 4. 模型伪代码

当前 `models/temporal_gnn.py` 提供两个 baseline。

#### 4.1 LSTM 负载预测模型

```text
class LSTMLoadForecaster:
    输入：
        x.shape = [batch_size, window_size, feature_dim]

    forward(x):
        output, hidden = LSTM(x)

        # output.shape = [batch_size, window_size, hidden_size]
        last_state = output[:, -1, :]
        # last_state.shape = [batch_size, hidden_size]

        y_hat = regression_head(last_state)
        # y_hat.shape = [batch_size, 1]

        return y_hat
```

对应真实代码结构：

```text
LSTM(input_size=feature_dim, hidden_size=64, num_layers=2)
    -> LayerNorm
    -> Linear(hidden_size, hidden_size / 2)
    -> ReLU
    -> Dropout
    -> Linear(hidden_size / 2, 1)
```

#### 4.2 MLP baseline

```text
class MLPTemporalForecaster:
    输入：
        x.shape = [batch_size, window_size, feature_dim]

    forward(x):
        x_flat = flatten(x)
        # x_flat.shape = [batch_size, window_size * feature_dim]

        y_hat = MLP(x_flat)
        # y_hat.shape = [batch_size, 1]

        return y_hat
```

MLP 主要用于对比：如果 LSTM/GNN 效果没有超过 MLP，说明时间建模或图结构利用还需要调整。

### 5. 输出与损失

模型输出：

```text
y_hat_load = model(x_batch)
y_hat_load.shape = [batch_size, 1]
```

监督标签：

```text
y_batch = future Power_kW
y_batch.shape = [batch_size, 1]
```

损失函数：

```text
loss = MSELoss(y_hat_load, y_batch)
```

也就是说，当前任务是标准回归问题：

```text
过去 window_size 个采样点的状态 -> 未来 horizon 对应采样点的 Power_kW
```

### 6. 训练循环

`training/train_load_forecast.py` 的训练逻辑可以概括为：

```text
dataset = build_load_forecast_dataset(...)
train_data, val_data, test_data = train_val_test_split(dataset)

model = LSTMLoadForecaster(...) 或 MLPTemporalForecaster(...)
optimizer = Adam(model.parameters(), lr)
loss_fn = MSELoss()

best_val = infinity

for epoch in range(epochs):
    model.train()
    for x_batch, y_batch in train_loader:
        optimizer.zero_grad()
        y_hat = model(x_batch)
        loss = loss_fn(y_hat, y_batch)
        loss.backward()
        optimizer.step()

    model.eval()
    val_loss = evaluate_loss(model, val_loader)

    if val_loss < best_val:
        best_state = copy(model.state_dict())
        best_val = val_loss

model.load_state_dict(best_state)

test_predictions = model(test_x)
metrics = regression_metrics(test_y, test_predictions)

保存：
    model.pt
    feature_scaler.json
    feature_columns.json
    metrics.json
```

### 7. 评价指标

`training/evaluate.py` 当前计算三个指标：

```text
MAE  = mean(abs(y_pred - y_true))
RMSE = sqrt(mean((y_pred - y_true)^2))
MAPE = mean(abs(y_pred - y_true) / abs(y_true)) * 100
```

含义：

- MAE：平均预测误差，单位仍是 kW。
- RMSE：对大误差更敏感，适合观察峰值预测是否偏差较大。
- MAPE：相对误差百分比。

### 8. 与后续 GNN 的衔接点

当前版本先把“时间窗口预测”跑通，KG 参与方式是将 station/grid 静态属性拼入每个时间步特征。

后续升级为真正异构 GNN 时，数据和模型可以这样变化：

```text
当前：
    x_batch = [batch, window_size, feature_dim]
    model   = LSTM / MLP

后续：
    graph_batch = HeteroData 序列
    节点类型 = Charger / Station / GridNode / VehicleModel / Event
    边类型   = LOCATED_IN / OCCURS_AT / APPLY_TO / HAS_ATTRIBUTE
    model    = HeteroGraphSAGE 或 HeteroGAT + GRU
```

但监督目标保持一致：

```text
输入过去窗口 Graph(t-L : t)
输出未来 Power_kW(t+H)
```
