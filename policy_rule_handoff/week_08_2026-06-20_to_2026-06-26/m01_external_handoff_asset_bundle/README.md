# EV-VPP Rule KG Dispatch Asset Bundle

本资产包集中整理当前 EV-VPP 政策规则库、规则投影、知识图谱扩展、调度 demo 和运行审计结果。资产包以“能看懂、能检查、能继续接入”为目标，不包含历史探索阶段的大量中间草稿。

## 1. 当前状态

当前规则与调度链路已经形成一个可交接的最小闭环：

```text
文本规则库
    -> 规则投影改写
    -> PolicyFact / PolicyRule / Shape / OutcomeBinding
    -> 高层 KG 扩展对象
    -> 规则导入与事实写入
    -> Shape 检查
    -> OutcomeBinding 写回
    -> 候选调度动作评分
    -> 调度选择与审计
```

当前成果属于 demo/runtime 原型层，尚未等同于最终数据库级 KG schema，也尚未接入完整强化学习训练系统。其主要用途是固定接口形态，并为后续知识图谱合并、规则执行器和多目标调度环境提供样例。

## 2. 资产目录

| 目录 | 内容 | 主要用途 |
| --- | --- | --- |
| `rules/` | 文本规则库与数量统计 | 查看 300+ 规则库成果和规则字段 |
| `projection/` | 规则投影改写表、投影包和样例 | 查看文本规则如何转为 KG/runtime 资产 |
| `kg_extension/` | 高层 KG 扩展蓝图、扩展代码和导入验证结果 | 查看当前为规则接入补充的实体、事件和 callback |
| `dispatch_demo/` | 调度场景、调度结果和 HTML demo | 展示规则如何影响 EV-VPP 候选调度动作 |
| `audit/` | 调度运行契约与审计结果 | 检查 Shape、OutcomeBinding 和调度选择一致性 |
| `scripts/` | 关键生成与验证脚本快照 | 便于回看处理逻辑和后续迁移 |
| `docs/` | 预留说明文档目录 | 后续可放外部对接纪要或字段映射说明 |

## 3. 规则库资产

| 文件 | 说明 |
| --- | --- |
| `rules/stage1_rule_card_library_310.csv` | 合并后的 310 条候选文本规则库 |
| `rules/week07_supplement_rule_cards_95.csv` | Week07 新增的 95 条补充规则 |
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

新增规则主要覆盖国家级能源政策、上海地方碳与绿电规则、运营侧充电/V2G 规则，以及面向调度 demo 的工程性经验规则。

## 4. 规则投影资产

| 文件 | 说明 |
| --- | --- |
| `projection/week07_supplement_projection_rewrite.csv` | 新增 95 条规则的投影改写表 |
| `projection/week07_supplement_projection_rewrite.jsonl` | 逐行 JSON 版本，便于程序读取 |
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

投影字段中较关键的列包括：

| 字段 | 含义 |
| --- | --- |
| `projection_status` | 当前规则是可直接投影还是需要 KG 扩展 |
| `rewritten_rule_type` | 改写后的规则类型 |
| `target_entities` | 规则作用的图谱实体 |
| `target_events` | 规则作用的事件类型 |
| `dispatch_interface` | 规则接入调度的位置，例如硬约束、成本项、奖励项、结算项 |
| `kg_projection_json` | 可导入 runtime 的结构化投影 |
| `schema_extension_hints` | 当前 KG 暂不能承接时的扩展建议 |
| `callback_hint` | 后续执行或结算函数建议 |

## 5. KG 扩展资产

| 文件 | 说明 |
| --- | --- |
| `kg_extension/kg_extension_blueprint_week07.json` | 从规则投影反推的 KG 扩展蓝图 |
| `kg_extension/ev_vpp_week07_extension.py` | Week07 高层 KG 扩展 runtime 代码 |
| `kg_extension/import_demo_result_week07_supplement.json` | 新增规则投影导入验证结果 |

当前扩展对象包括：

| 对象 | 用途 |
| --- | --- |
| `GreenCertificateAsset` | 绿证数量、价格、状态和结算适用性 |
| `CarbonInclusionAsset` | 碳普惠减排量、碳积分和激励信号 |
| `OwnerPreference` | 车主授权、最低离站 SOC 和出行偏好 |
| `DispatchPolicyProfile` | 调度目标权重、备用容量和成本收益分解 |
| `ParkingPolicyContext` | 停车超时、占位费用和成本约束上下文 |
| `GreenCertificateSettlementEvent` | 绿证结算、绿电消费核算和绿色收益事件 |
| `CarbonInclusionTransaction` | 碳普惠交易和减排收益事件 |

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

## 6. 调度 demo 资产

| 文件 | 说明 |
| --- | --- |
| `dispatch_demo/dispatch_scenario.json` | 5 个 EV-VPP 调度案例的输入状态和规则信号 |
| `dispatch_demo/dispatch_decision_result.json` | 候选动作、规则命中、Shape 检查、OutcomeBinding 写回和最终选择 |
| `dispatch_demo/rule_driven_dispatch_demo.html` | 可直接打开的自包含交互式 HTML demo |

当前 demo 覆盖 5 个场景和 21 个候选动作：

| 场景 | 推荐动作 | 综合评分 |
| --- | --- | ---: |
| Office | 释放超时占位车位 | 66.58 |
| Commercial | 释放超时占位车位 | 56.16 |
| Residential | 延迟至谷段充电 | 66.57 |
| Highway | 安全优先快充至最低离站 SOC | 53.03 |
| V2GPeak | 高峰 V2G 放电响应 | 84.52 |

HTML demo 展示内容包括图谱节点、事件关系、候选动作、规则命中、Shape 检查、OutcomeBinding 写回和最终调度推荐。该页面无需后端服务，可直接用浏览器打开。

## 7. 运行审计资产

| 文件 | 说明 |
| --- | --- |
| `audit/dispatch_runtime_contract.json` | 后续动态图谱 runtime 的最小契约说明 |
| `audit/dispatch_runtime_audit_result.json` | 对 M03 调度结果的审计结果 |

审计结果如下：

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

该审计说明当前 demo 输出已经具备进一步迁移到动态图谱 runtime 的基本结构：Shape 检查显式存在，OutcomeBinding 写回目标显式存在，最终动作选择可由程序复核。

## 8. 脚本说明

| 脚本 | 来源 | 用途 |
| --- | --- | --- |
| `scripts/build_rule_library_300.py` | `policy_corpus/scripts/build_week07_m01_300_rule_library.py` | 构建 300+ 规则库 |
| `scripts/build_projection_rewrite.py` | `policy_corpus/scripts/build_week07_m02_supplement_projection_rewrite.py` | 对新增规则做投影改写 |
| `scripts/run_projection_import_demo.py` | `policy_corpus/scripts/run_week07_m02_supplement_projection_import_demo.py` | 验证投影包导入和 callback 触发 |
| `scripts/build_dispatch_demo.py` | `policy_corpus/scripts/build_week07_m03_rule_driven_dispatch_demo.py` | 构建调度 demo 与 HTML 页面 |
| `scripts/run_dispatch_runtime_audit.py` | `policy_corpus/scripts/run_week07_m04_dispatch_runtime_audit.py` | 审计 Shape、OutcomeBinding 和调度选择一致性 |

说明：这些脚本是当前项目仓库中的脚本快照，部分脚本内部仍使用原始周目录作为输入输出路径。若外部团队希望直接在独立目录运行，建议先调整脚本顶部的 `ROOT`、`OUT_DIR` 和输入文件路径。

## 9. 建议对接方式

建议外校团队优先检查以下接口，而不是直接关注历史周报中的过程材料：

1. `rules/stage1_rule_card_library_310.csv`：确认规则字段是否能映射到对方 KG 的政策规则节点。
2. `projection/policy_projection_bundle_week07_supplement.json`：确认 `PolicyFact`、`PolicyRule`、`Shape`、`OutcomeBinding` 是否能进入对方规则 runtime。
3. `kg_extension/kg_extension_blueprint_week07.json`：确认新增高层对象是否与对方现有车辆、充电桩、站点、事件和市场主体 schema 冲突。
4. `dispatch_demo/dispatch_decision_result.json`：确认调度事件上下文、候选动作、规则命中和写回结构是否满足后续调度器读取需求。
5. `audit/dispatch_runtime_contract.json`：确认 Shape 与 OutcomeBinding 的最小执行契约是否可迁移。

## 10. 当前边界

1. 当前规则库中包含官方政策规则、运营侧规则和经验性调度规则，后续正式入库时可按 `scope`、`source_pool` 和 `topic_bucket` 分层使用。
2. 当前 KG 扩展代码属于 demo/runtime 层，不应直接视为最终数据库 schema。
3. 当前调度 demo 使用透明加权评分，不是最终多目标强化学习模型。
4. 当前审计验证的是 demo 输出的一致性，不代表所有 310 条规则已全量自动参与调度。
5. 后续正式联调需要补充字段命名规范、ID 对齐规则、版本号管理和真实 KG 数据库写入接口。

