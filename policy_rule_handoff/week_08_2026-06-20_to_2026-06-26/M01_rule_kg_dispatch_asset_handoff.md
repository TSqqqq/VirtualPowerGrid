# M01 规则库与图谱调度资产交接整理

记录日期：2026-06-27

## 目标

本步骤用于整理当前已经形成的规则库、规则投影、知识图谱扩展、调度 demo 和运行审计代码资产，形成一份结构清晰、便于外校团队查看和继续接入的交接包。

本次整理不再新增规则抽取任务，也不重新设计调度算法，重点是将已有成果从按周实验产物整理为较规范的资产目录，使其具备以下用途：

1. 能展示当前 300+ 规则库成果。
2. 能说明文本规则如何改写为图谱和调度 runtime 可读取的结构。
3. 能展示规则导入图谱、执行 Shape 检查和 OutcomeBinding 写回的过程。
4. 能展示规则驱动 EV-VPP 调度 demo 与运行审计结果。
5. 能作为外部团队后续合并 KG schema、规则执行器和调度器接口的参考包。

## 输入资产

本次整理主要使用 Week05、Week06 和 Week07 中已经稳定下来的资产。

| 来源 | 主要内容 |
| --- | --- |
| `weekly_artifacts/week_07_2026-06-13_to_2026-06-19/m01_rule_library_300_alignment/` | 310 条候选规则库与统计摘要 |
| `weekly_artifacts/week_07_2026-06-13_to_2026-06-19/m02_supplement_projection_rewrite/` | 新增 95 条规则的投影改写、投影包、KG 扩展蓝图与导入验证 |
| `weekly_artifacts/week_07_2026-06-13_to_2026-06-19/m03_rule_driven_dispatch_demo/` | EV-VPP 调度场景、调度结果和交互式 HTML demo |
| `weekly_artifacts/week_07_2026-06-13_to_2026-06-19/m04_dispatch_runtime_audit/` | 图谱调度运行契约与审计结果 |
| `policy_corpus/scripts/` | 规则库构建、投影改写、导入验证、调度 demo 和审计脚本 |

## 输出资产包

本次形成的交接包位置为：

`weekly_artifacts/week_08_2026-06-20_to_2026-06-26/m01_external_handoff_asset_bundle/`

交接包目录如下：

| 目录 | 内容 |
| --- | --- |
| `rules/` | 文本规则库、补充规则库和规则库统计摘要 |
| `projection/` | 规则投影改写表、投影包、投影摘要和投影样例 |
| `kg_extension/` | KG 扩展蓝图、扩展 runtime 代码和投影导入验证结果 |
| `dispatch_demo/` | 调度场景、调度结果和自包含 HTML demo |
| `audit/` | 调度运行契约和审计结果 |
| `scripts/` | 关键生成与验证脚本快照 |
| `docs/` | 外部对接说明预留目录 |

同时新增两份总入口文件：

| 文件 | 说明 |
| --- | --- |
| `README.md` | 面向外部协作方的资产说明、目录结构、指标、边界和建议对接方式 |
| `MANIFEST.json` | 面向版本管理和程序化读取的资产包清单 |

## 整理后的关键资产

### 规则库

| 文件 | 说明 |
| --- | --- |
| `rules/stage1_rule_card_library_310.csv` | 合并后的 310 条候选文本规则库 |
| `rules/week07_supplement_rule_cards_95.csv` | Week07 新增 95 条补充规则 |
| `rules/rule_library_summary.json` | 规则数量、类型、来源和主题统计 |

规则库规模如下：

| 指标 | 数量 |
| --- | ---: |
| 基础规则库 | 215 |
| 新增补充规则 | 95 |
| 合并后候选规则库 | 310 |

合并后规则类型分布如下：

| 类型 | 数量 |
| --- | ---: |
| `PolicyRuleHard` | 185 |
| `PolicyFact` | 74 |
| `PolicyRuleSoft` | 51 |

### 规则投影

| 文件 | 说明 |
| --- | --- |
| `projection/week07_supplement_projection_rewrite.csv` | 新增 95 条规则的投影改写表 |
| `projection/week07_supplement_projection_rewrite.jsonl` | 投影改写 JSONL 版本 |
| `projection/policy_projection_bundle_week07_supplement.json` | 可导入 runtime 的投影包 |
| `projection/projection_rewrite_summary.json` | 投影改写统计摘要 |
| `projection/projection_rewrite_showcase.json` | 代表性投影样例 |

投影结果如下：

| 指标 | 数量 |
| --- | ---: |
| 投影卡总数 | 95 |
| 可直接投影 | 73 |
| 需要图谱扩展 | 22 |
| 生成 `PolicyFact` | 95 |
| 生成 `PolicyRule` | 79 |
| 生成 `Shape` | 79 |
| 生成 `OutcomeBinding` | 79 |

### 图谱扩展与导入验证

| 文件 | 说明 |
| --- | --- |
| `kg_extension/kg_extension_blueprint_week07.json` | 从投影结果反推的 KG 扩展蓝图 |
| `kg_extension/ev_vpp_week07_extension.py` | Week07 高层 KG 扩展 runtime 代码 |
| `kg_extension/import_demo_result_week07_supplement.json` | 新增规则投影导入验证结果 |

导入验证结果如下：

| 验证项 | 结果 |
| --- | ---: |
| runtime 中 `PolicyFact` | 95 |
| runtime 中 `PolicyRule` | 79 |
| runtime 中 `Shape` | 79 |
| runtime 中 `OutcomeBinding` | 79 |
| 注册 callback | 11 |
| demo 图谱实体 | 6 |
| demo 图谱事件 | 6 |
| 成功写入事实卡 | 7 / 7 |
| 成功触发规则 | 6 / 6 |

### 调度 demo 与运行审计

| 文件 | 说明 |
| --- | --- |
| `dispatch_demo/dispatch_scenario.json` | 5 个调度案例的输入状态和规则信号 |
| `dispatch_demo/dispatch_decision_result.json` | 候选动作、规则命中、Shape 检查、OutcomeBinding 写回和最终选择 |
| `dispatch_demo/rule_driven_dispatch_demo.html` | 可直接打开的交互式 HTML demo |
| `audit/dispatch_runtime_contract.json` | 后续动态图谱 runtime 的最小契约 |
| `audit/dispatch_runtime_audit_result.json` | 对调度结果的审计结果 |

调度 demo 当前覆盖 5 个案例、21 个候选动作。审计结果如下：

| 指标 | 数量 |
| --- | ---: |
| 调度案例 | 5 |
| 候选动作 | 21 |
| 推荐动作一致性通过 | 5 / 5 |
| Shape 检查 | 36 |
| Shape 通过 | 29 |
| Shape 阻断 | 7 |
| OutcomeBinding 写回 | 56 |
| 已知 Shape 匹配 | 36 / 36 |
| 已知 OutcomeBinding 匹配 | 56 / 56 |
| 审计问题 | 0 |

## 外部对接建议

建议外部团队优先从以下文件开始检查：

1. `rules/stage1_rule_card_library_310.csv`：确认规则字段是否能映射到外部 KG 的政策规则节点。
2. `projection/policy_projection_bundle_week07_supplement.json`：确认 `PolicyFact`、`PolicyRule`、`Shape`、`OutcomeBinding` 是否能被对方规则 runtime 承接。
3. `kg_extension/kg_extension_blueprint_week07.json`：确认新增高层对象是否与既有车辆、充电桩、站点、事件和市场主体 schema 冲突。
4. `dispatch_demo/dispatch_decision_result.json`：确认调度事件上下文、候选动作、规则命中和写回结构是否满足调度器读取需求。
5. `audit/dispatch_runtime_contract.json`：确认 Shape 与 OutcomeBinding 的最小执行契约是否可迁移。

## 当前边界

1. 当前资产属于 demo/runtime 原型层，不等同于最终数据库级 KG schema。
2. 当前规则库包含官方政策规则、运营侧规则和经验性调度规则，正式入库时需要按来源和可信度分层使用。
3. 当前调度 demo 使用透明加权评分，不等同于完整多目标强化学习训练系统。
4. 当前审计验证的是 demo 输出的一致性，不代表所有 310 条规则已全量自动参与调度。
5. 交接包中的脚本为项目脚本快照，部分脚本仍使用原始周目录作为输入输出路径，独立运行前需要调整路径。

## 结论

本次 M01 已完成现有规则库与图谱调度相关资产的系统整理。交接包覆盖文本规则库、规则投影、KG 扩展、投影导入验证、调度 demo、运行契约和审计结果，能够作为后续与外校团队沟通规则库接入、图谱 schema 合并和调度 runtime 联调的基础材料。

