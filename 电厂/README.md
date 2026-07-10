# ⚡车网碳知识图谱与多模态表示学习框架

# 📑 目录

- [📖 项目简介](#-项目简介)
- [🧠 Knowledge Graph 设计](#-knowledge-graph-设计)
- [⚡ 实时事件模拟机制](#-实时事件模拟机制)
- [🧩 Multi-Embedding设计思想](#-multi-embedding设计思想)
- [📈 为什么采用"静态Embedding + Temporal GNN"](#为什么采用静态embedding--temporal-gnn)
- [🚀 项目整体流程](#-项目整体流程)

---

> [!NOTE]
> 本 README 介绍项目整体设计、数据组织方式以及实验流程。

# 📖 项目简介

本项目构建了一套面向车、网、碳场景的**知识图谱（Knowledge Graph, KG）+ 多模态表示学习（Multi-Embedding）**实验框架，用于模拟真实电网中持续发生的充电事件，并为后续充电站功率预测、负荷预测以及动态图神经网络（Temporal Graph Neural Network, Temporal GNN）等任务提供统一的数据底座。

整个实验流程如下：

```text
基础电网拓扑构建(grid_kg_generate.py)
            │
            ▼
      初始知识图谱(KG)
            │
            ▼
      事件数据(Excel/CSV)
            │
            ▼
      load_event_from_table.py
      持续更新知识图谱
            │
            ▼
      多类型实体抽取
            │
            ▼
      Multi-Embedding
            │
            ▼
      异构图表示
            │
            ▼
      Temporal GNN
            │
            ▼
      充电站功率预测
      负荷预测
      动态图推理
```

可以认为，本项目中的知识图谱相当于整个系统的**统一数据库（Unified Knowledge Base）**。所有静态信息、动态状态以及实时事件均首先写入知识图谱，再由后续模型统一读取，因此KG不仅承担数据存储作用，同时也是连接事件流、表示学习以及下游预测模型的核心枢纽。

---

# 🧠 Knowledge Graph 设计

## 为什么采用 Knowledge Graph？

传统关系数据库虽然能够保存充电站、充电桩、车辆等对象的信息，但是对于复杂实体之间的关联关系以及事件传播过程表达能力有限。

相比之下，知识图谱具有以下优势：

- 能够自然描述实体之间的多跳关系；
- 易于持续插入新的事件，而无需修改整体结构；
- 支持动态图更新；
- 能够直接作为图神经网络(Graph Neural Network)的输入；
- 能够同时表示空间关系、拓扑关系以及时间关系。

因此，本项目采用知识图谱作为整个实验的数据组织方式。

---

## KG中的实体类型

项目首先利用 `grid_kg_generate.py` 构建整个电网基础拓扑。

部分实体如下：

| 实体类型 | 作用 | 是否变化 |
|----------|------|----------|
| Region | 地理区域 | 基本静态 |
| GridNode | 电网节点 | 基本静态 |
| Station | 充电站 | 半静态 |
| Charger | 充电桩 | 动态 |
| ChargingEvent | 充电事件 | 动态 |
| ParkingEvent | 停车事件 | 动态 |

其中：

Region → GridNode → Station → Charger

构成整个电网基础拓扑。

随后随着CSV数据不断读取，又会持续生成：

- ChargingEvent
- ParkingEvent

形成动态图。

---

## 为什么事件(Event)设计为实体

项目中特别将ChargingEvent、ParkingEvent等事件设计为独立实体，而不是简单属性。

原因在于事件本身具有：

- 时间属性(Time)
- 生命周期
- 多实体关联
- 可持续新增

例如：

一次充电事件不仅关联：

- Charger
- Station

未来还可以继续扩展关联：

- Vehicle
- Battery
- GridNode
- CarbonEmission

事件天然成为连接多个对象的桥梁，因此采用Event Entity比Attribute更加灵活。

此外，这种多实体关联使事件的特性不完全取决某类单一实体。例如：某个Charger发生了ChargerEvent，此时ChargerEvent中的属性和行为变化规律不仅由Charger决定，也由User和Vehicle共同影响。
因此，ChargerEvent中的属性并不适合直接添加到Charger或者Station等相关实体中，混合的属性可能会在后续的实体Embedding时产生难以捕获的不确定因素。

---

## 双向关系(Relation)设计

项目中的Relation均保存：

- source
- target

同时每个实体内部维护：

- src_relation_ids
- tar_relation_ids

即：

既记录出边，也记录入边。

这种设计不仅方便知识图谱查询，更重要的是能够支持图神经网络中的双向消息传播(Message Passing)。

例如：

```text
Station
      ▲
      │
Located_In
      │
Charger
```

既可以查询：

"Station包含哪些Charger"

也可以查询：

"某个Charger属于哪个Station"

这种双向索引避免了遍历整个图寻找关系，大幅提升动态图更新与邻居检索效率，为秒级事件驱动的KG图任务提供了可靠方案。

对于未来Temporal GNN而言，也能够更加方便构建任意方向的子图，提高训练效率。

---

# ⚡ 实时事件模拟机制

完成基础KG构建后，项目利用 `load_event_from_table.py` 将CSV数据持续写入知识图谱。

这一过程实际上模拟了真实电网中的在线事件流。

整体流程如下：

```text
CSV数据
      │
逐行读取
      │
Episode划分
      │
一分钟时间窗口过滤
      │
生成新的Event
      │
更新KG
```

程序按照Episode逐步读取充电数据。

当Episode发生变化时，重新开始新的充电过程。

同时程序利用TimeOfDay字段，仅保留一分钟内的数据更新。

这样可以模拟实际工业系统中按固定时间间隔流式接收传感器数据，而不是一次性导入全部历史数据。

随后程序自动完成：

- 创建Charger实体；
- 创建ChargingEvent；
- 创建ParkingEvent；
- 建立Charger与Station关系；
- 更新实体之间关联关系。

因此，整个知识图谱不断增长，而不是重复覆盖已有数据。

这种设计能够很好模拟真实SCADA系统持续接收实时数据的过程。

相比一次性加载全部数据，更符合未来在线学习（Online Learning）以及动态图神经网络训练方式。

---

# 🧩 Multi-Embedding设计思想

知识图谱完成构建后，不同类型实体需要转换为神经网络能够处理的向量表示。

项目采用Multi-Embedding，而没有使用统一Embedding。

## 为什么不用统一Embedding

Station、Charger、Event本质上属于完全不同语义。

例如：

Station表示空间位置；

Charger表示设备；

ChargingEvent表示时间事件。

它们的数据分布完全不同。

如果直接共享Encoder：

```text
所有实体
      │
Single Encoder
      │
Embedding
```

模型容易出现语义混叠，不同实体之间互相干扰。

因此项目采用：

```text
Station Encoder

Charger Encoder

Event Encoder

...
```

分别学习各自特征空间。

最后映射到统一Embedding空间。

这种方式既保留各实体特性，又方便后续图融合。

---

## AutoEncoder设计

Multi-Embedding采用AutoEncoder结构。

Encoder负责学习低维表示；

Decoder负责重建原始属性。

训练过程中同时优化：

- Reconstruction Loss
- Rank Loss（跨模态一致性）

重构损失保证Embedding能够保留实体自身属性。

排序损失进一步约束不同模态之间的表示保持一致，使同一场景中的不同实体具有相似语义空间。

因此最终Embedding既具有判别能力，又保持较好的跨类型一致性。

---

## 为什么要学习统一Embedding空间

未来Temporal GNN需要同时处理：

- Station
- Charger
- Event
- Vehicle（可扩展）

如果不同类型Embedding分布完全独立，那么GNN无法进行统一聚合。

因此Multi-Embedding首先完成跨模态对齐，为后续异构图学习提供统一输入空间。

---

# 📈 为什么采用"静态Embedding + Temporal GNN"

整个项目最大的设计目标，并不是获得一个好的Embedding，而是为后续动态图预测提供高质量表示。

一种简单方案是：

```text
时间序列
      │
LSTM
      │
Embedding
      │
普通GNN
```

这种方法虽然加入了时间信息，但是最终GNN看到的仍然只是某一时刻的图。

节点之间如何随时间共同变化，并没有显式建模。

例如：

车辆增加；

充电桩状态变化；

站点负荷增加；

这些动态图结构变化不会被充分利用。

因此模型难以预测未来充电站功率。

本项目则采用另一种思路：

```text
静态Embedding

        +

多个时间片动态图

        │

Temporal Heterogeneous Graph

        │

Temporal GNN

        │

预测未来充电站功率
```

在该框架下，Embedding负责学习每个节点的静态语义，而动态图负责记录节点关系如何随时间演化。

Temporal GNN不仅能够观察单个节点属性变化，还能够学习整个图结构的演变趋势。

例如：

某一车辆接入后，相邻Charger状态发生变化；

多个Charger变化共同影响Station负荷；

多个Station进一步影响GridNode。

因此模型学习的是整个知识图谱随时间传播的信息流，而不仅仅是某个节点自身的时间序列。

相比传统方法，这种动态图建模方式能够更准确捕获复杂电网中的空间关联与时间依赖，为未来充电站功率预测、负荷预测以及能源调度提供更加精准的表示基础。

---

# 🚀 项目整体流程

整个实验可概括为如下五个阶段：

1. **基础知识图谱构建**：利用 `grid_kg_generate.py` 构建区域、电网节点、充电站等静态拓扑结构，形成初始KG。

2. **实时事件注入**：利用 `load_event_from_table.py` 按照时间顺序持续读取CSV数据，将充电事件、停车事件及充电桩状态动态写入知识图谱，模拟真实工业环境中的在线事件流。

3. **异构实体表示学习**：针对不同类型实体分别训练专属Encoder，并通过AutoEncoder与跨模态对齐损失学习统一Embedding空间，得到能够兼顾实体特征与跨模态一致性的表示。

4. **动态图构建**：将多个连续时间片上的知识图谱组织为时序异构图，为Temporal GNN提供连续演化过程，而非单一静态快照。

5. **下游预测任务**：利用时序异构图进行消息传播与图结构演化建模，实现未来充电站功率预测、负荷预测以及其他动态图推理任务。

综上，本部分以知识图谱为统一数据底座，以事件流模拟真实工业场景中的持续数据更新，再通过多模态异构表示学习和Temporal GNN建模图结构演化过程，形成了一套完整的智能电网动态图学习框架，为后续各种电网智能分析任务提供统一的数据组织方式和表示学习基础。
