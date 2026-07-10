# Policy Rule Handoff

本目录保存 EV-VPP 政策规则库、规则投影、知识图谱接入和调度 demo 相关交接材料，用于规则库方向与知识图谱、调度模块协作对齐。

## 当前交接包

| 目录 | 内容 |
| --- | --- |
| `week_08_2026-06-20_to_2026-06-26/m01_external_handoff_asset_bundle/` | 规则库、规则投影、KG 扩展、调度 demo、审计结果和关键脚本快照 |
| `week_08_2026-06-20_to_2026-06-26/M01_rule_kg_dispatch_asset_handoff.md` | 本次资产整理说明 |

## 核心入口

建议优先阅读：

1. `week_08_2026-06-20_to_2026-06-26/m01_external_handoff_asset_bundle/README.md`
2. `week_08_2026-06-20_to_2026-06-26/m01_external_handoff_asset_bundle/MANIFEST.json`
3. `week_08_2026-06-20_to_2026-06-26/m01_external_handoff_asset_bundle/rules/stage1_rule_card_library_310.csv`
4. `week_08_2026-06-20_to_2026-06-26/m01_external_handoff_asset_bundle/projection/policy_projection_bundle_week07_supplement.json`
5. `week_08_2026-06-20_to_2026-06-26/m01_external_handoff_asset_bundle/dispatch_demo/rule_driven_dispatch_demo.html`

## 当前边界

当前资产属于 demo/runtime 原型层，主要用于说明政策规则如何转为图谱可读取资产，并进一步影响调度动作选择。正式合并到主知识图谱前，仍需对字段命名、实体 ID、事件 schema、规则执行器和数据库写入接口进行统一。

为便于外部协作仓库流转，资产包不包含本地 API key、原始爬虫缓存和历史草稿；CSV 中仅用于内部实验追踪的模型和接口地址元数据已做脱敏处理，不影响规则正文、投影结果和调度 demo 使用。
