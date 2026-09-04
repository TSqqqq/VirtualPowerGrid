# 车·网·碳实时运行中心

这是在现有 KG 原型基础上的轻量可视化系统，当前采用：

- **后端**：FastAPI + 内存状态适配层
- **前端**：React + Vite + ECharts + lucide-react
- **实时通信**：WebSocket
- **数据源**：现有 `grid_kg.json`、`data/*.csv`，支持 CSV 模拟回放

当前回放会读取四个 CSV 的全部 **869,883** 行，切分为约 60 个仿真帧；源记录全部参与计数、聚合和事件生命周期处理，浏览器只接收紧凑的物理充电桩、站点和活动事件节点。

设计目标是先提供一个简单、美观、可演示的系统，同时保留后续替换为数据库、真实设备数据和 LLM 服务的接口边界。

## 1. 安装后端依赖

在项目根目录执行：

```bash
pip install -r backend/requirements.txt
```

建议使用当前项目的 Conda 环境 `metacl`。

## 2. 启动后端

```bash
/home/dc/miniconda3/envs/metacl/bin/python -m uvicorn backend.app.main:app --reload --port 8000
```

后端地址：<http://localhost:8000>

健康检查：<http://localhost:8000/api/health>

## 3. 启动前端

另开终端：

```bash
cd frontend
npm install
npm run dev
```

前端地址：<http://localhost:5173>

开发服务器会将 `/api` 和 `/ws` 转发到 `localhost:8000`。

## 4. 使用系统

1. 打开运行总览页面。
2. 点击右上方“启动回放”，后台按仿真秒推进全量 CSV 数据，并通过 WebSocket 发布聚合状态。
3. 在“知识图谱”页面按站点筛选，查看真实拓扑、活动充电事件节点、`ACTIVE_EVENT` 边和节点属性。
4. 在“功率预测”页面切换 `Station_1`～`Station_4` 及 15/30/60 分钟窗口，查看对应功率曲线和容量。
5. 在“政策与约束”页面选择内置规则并点击“插入并启用规则”，或导入政策文本后审核发布。

内置规则说明：

- `MAX_LOAD_RATE`：站点负载率上限，执行站点功率限流。
- `MAX_POWER_KW`：全网总功率上限，按其他物理桩当前功率计算本桩剩余额度。
- `MAX_CHARGER_POWER_KW`：单桩实时功率上限。
- `CARBON_INTENSITY`：当前实现为高碳告警/调度提示，不直接硬切功率，并会产生违规与恢复事件。

## 5. API 概览

- `GET /api/kg/snapshot`
- `GET /api/metrics/overview`
- `GET /api/metrics/latency`
- `POST /api/events`
- `GET /api/power/series`
- `GET /api/stations`
- `GET /api/stations/{station_id}/power-series`
- `GET /api/stations/{station_id}/chargers`
- `POST /api/forecast/power`
- `GET/POST /api/policies`
- `POST /api/policies/rules`
- `POST /api/policies/{id}/publish`
- `POST /api/policies/{id}/rollback`
- `WS /ws/realtime`

## 6. 后续扩展点

- `backend/app/services/kg_service.py`：将内存 KG 替换为 SQLite/PostgreSQL/时序库。
- `backend/app/services/policy_service.py`：将本地演示提取器替换为本地或云端 LLM，并保留人工审核流程。
- `KGService.power_series()`：接入现有 PyTorch 模型或单独的监督式功率预测模型。
- WebSocket 消息已经按 `snapshot`、`node_update`、`policy_applied` 等类型划分，便于接入真实消息队列。

当前版本定位为可观测 MVP 演示，不建议直接用于生产环境；生产部署前应补充鉴权、持久化、审计、消息幂等、真实碳排因子接入、模型服务和更细粒度的容量调度策略。
