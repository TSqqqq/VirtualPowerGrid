import React from 'react'
import ReactECharts from 'echarts-for-react'
import {
  Activity,
  AlertTriangle,
  BatteryCharging,
  Car,
  ChevronRight,
  CircleHelp,
  CloudLightning,
  FileText,
  Gauge,
  Leaf,
  Network,
  Play,
  RotateCcw,
  ShieldCheck,
  Square,
  Zap,
} from 'lucide-react'

export const TYPE_META = {
  REGION: { label: '区域', color: '#5b8cff', icon: Network },
  GRID_NODE: { label: '电网节点', color: '#8b7cff', icon: Zap },
  STATION: { label: '充电站', color: '#1cc8a0', icon: Activity },
  CHARGER: { label: '充电桩', color: '#f5a742', icon: BatteryCharging },
  CHARGING: { label: '充电事件', color: '#ff6b7a', icon: Zap },
  PARKING: { label: '停车事件', color: '#8693a8', icon: Car },
  VEHICLE: { label: '车辆', color: '#f5c451', icon: Car },
  POLICY: { label: '政策约束', color: '#b38cff', icon: FileText },
}

export function MetricCard({ label, value, unit, hint, icon: Icon, tone = 'blue' }) {
  return (
    <div className={`metric-card tone-${tone}`}>
      <div className="metric-heading">
        <span>{label}</span>
        <span className="metric-icon"><Icon size={17} strokeWidth={1.8} /></span>
      </div>
      <div className="metric-value">{value}<small>{unit}</small></div>
      <div className="metric-hint">{hint}</div>
    </div>
  )
}

export function StatusPill({ connected, simulatorRunning }) {
  return (
    <div className="status-pills">
      <span className={`status-pill ${connected ? 'is-ok' : 'is-off'}`}>
        <i /> {connected ? '数据流在线' : '等待连接'}
      </span>
      <span className={`status-pill ${simulatorRunning ? 'is-live' : 'is-muted'}`}>
        <i /> {simulatorRunning ? '实时回放中' : '回放已暂停'}
      </span>
    </div>
  )
}

export function PanelTitle({ eyebrow, title, action, onAction }) {
  return (
    <div className="panel-title-row">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h2>{title}</h2>
      </div>
      {action && <button className="text-button" onClick={onAction}>{action}<ChevronRight size={15} /></button>}
    </div>
  )
}

function formatNumber(value, digits = 0) {
  return Number(value || 0).toLocaleString('zh-CN', { maximumFractionDigits: digits })
}

export function OverviewPage({ metrics, snapshot, power, stationMetrics = [], recentEvents = [], replay, onNavigate, filters, setFilters }) {
  const stationNodes = snapshot.nodes.filter((node) => node.type === 'STATION')
  const chartData = power.points || []
  const option = {
    animation: true,
    grid: { left: 42, right: 18, top: 22, bottom: 28 },
    xAxis: { type: 'category', boundaryGap: false, data: chartData.map((point) => point.timestamp.slice(11, 16) || point.timestamp), axisLabel: { color: '#77869c', fontSize: 10 }, axisLine: { lineStyle: { color: '#26364a' } } },
    yAxis: { type: 'value', name: 'kW', nameTextStyle: { color: '#77869c' }, axisLabel: { color: '#77869c', fontSize: 10 }, splitLine: { lineStyle: { color: '#1c2a3c' } } },
    tooltip: { trigger: 'axis', backgroundColor: '#ffffff', borderColor: '#dbe3ec', textStyle: { color: '#24344d' } },
    series: [
      { name: '实时功率', type: 'line', smooth: true, showSymbol: false, data: chartData.map((point) => point.actual_kw), lineStyle: { color: '#2ed6b0', width: 2 }, areaStyle: { color: 'rgba(46,214,176,.10)' } },
      { name: '预测功率', type: 'line', smooth: true, showSymbol: false, connectNulls: true, data: chartData.map((point) => point.predicted_kw), lineStyle: { color: '#8d7bff', width: 2, type: 'dashed' } },
    ],
  }
  const loadRate = (metrics.load_rate || 0) * 100
  const capacityTone = loadRate >= 95 ? 'red' : loadRate >= 80 ? 'amber' : 'blue'
  return (
    <div className="page-content">
      <div className="metric-grid">
        <MetricCard label="当前总功率" value={formatNumber(metrics.total_power_kw, 1)} unit="kW" hint={`容量 ${formatNumber(metrics.capacity_kw, 0)} kW`} icon={Zap} tone="mint" />
        <MetricCard label="系统负载率" value={formatNumber(loadRate, 1)} unit="%" hint={loadRate >= 95 ? '已触发容量保护' : loadRate >= 80 ? '接近容量阈值' : '运行在安全区间'} icon={Gauge} tone={capacityTone} />
        <MetricCard label="活跃充电事件" value={formatNumber(metrics.active_sessions)} unit="路" hint={`${formatNumber(metrics.online_chargers)} 个充电桩在线`} icon={BatteryCharging} tone="orange" />
        <MetricCard label="碳排放强度" value={formatNumber(metrics.carbon_intensity, 2)} unit="kg/kWh" hint={`累计 ${formatNumber(metrics.carbon_emission_kg, 2)} kg`} icon={Leaf} tone="green" />
        <MetricCard label="全量源更新" value={formatNumber(metrics.raw_updates_processed || 0)} unit="条" hint={`接入 ${formatNumber(metrics.events_started || 0)} · 结束 ${formatNumber(metrics.events_closed || 0)}`} icon={Activity} tone="purple" />
        <MetricCard label="平均响应时间" value={formatNumber(metrics.average_response_ms, 0)} unit="ms" hint={`P95 ${formatNumber(metrics.p95_response_ms, 0)} ms / 阈值 5000`} icon={Activity} tone={metrics.p95_response_ms > 5000 ? 'red' : 'blue'} />
      </div>

      <div className="content-grid overview-grid">
        <section className="panel graph-preview-panel">
          <PanelTitle eyebrow="LIVE KNOWLEDGE GRAPH" title="车·网·碳运行拓扑" action="进入图谱" onAction={() => onNavigate('graph')} />
          <div className="graph-preview">
            <div className="graph-lines"><span /><span /><span /><span /><span /></div>
            <div className="graph-layer layer-top">
              {snapshot.nodes.filter((n) => ['REGION', 'GRID_NODE'].includes(n.type)).map((node) => <GraphNode key={node.id} node={node} compact />)}
            </div>
            <div className="graph-layer layer-mid">
              {stationNodes.map((node) => <GraphNode key={node.id} node={node} compact />)}
            </div>
            <div className="graph-layer layer-bottom">
              {snapshot.nodes.filter((n) => n.type === 'CHARGER').slice(0, 8).map((node) => <GraphNode key={node.id} node={node} compact />)}
            </div>
            <div className="graph-caption"><span className="live-dot" /> 实时增量更新 · {snapshot.nodes.length} 个可视节点</div>
          </div>
        </section>

        <section className="panel station-panel">
          <PanelTitle eyebrow="STATION LOAD" title="站点负载排行" action="查看详情" onAction={() => onNavigate('graph')} />
          <div className="station-list">
            {stationNodes.map((station, index) => {
              const live = stationMetrics.find((item) => item.station_id === station.id)
              const current = live?.current_power_kw ?? station.metrics.current_power_kW ?? 0
              const capacity = live?.capacity_kw ?? station.metrics.max_power_kW ?? 1200
              const percent = Math.min(100, Math.round((current / capacity) * 100))
              return <div className="station-row" key={station.id}>
                <div className="station-rank">0{index + 1}</div>
                <div className="station-info"><strong>{station.label}</strong><span>{live?.available_ports ?? station.attributes.available_ports ?? 0} / {live?.total_ports ?? station.attributes.num_port ?? 0} 个端口可用</span></div>
                <div className={`station-load ${percent >= 95 ? 'critical' : percent >= 80 ? 'warning' : ''}`}><b>{percent}%</b><div className="progress"><i style={{ width: `${percent}%` }} /></div></div>
              </div>
            })}
          </div>
          <button className="wide-button" onClick={() => onNavigate('graph')}>查看全量站点 <ChevronRight size={16} /></button>
        </section>
      </div>

      <div className="content-grid bottom-grid">
        <section className="panel chart-panel">
          <PanelTitle eyebrow="POWER MONITORING" title="实时功率与预测" action="打开预测" onAction={() => onNavigate('forecast')} />
          <ReactECharts option={option} style={{ height: 255 }} notMerge lazyUpdate />
          <div className="chart-legend"><span><i className="legend-line actual" />实时功率</span><span><i className="legend-line forecast" />基线预测</span><em>模型：{power.model || 'baseline-v1'}</em></div>
        </section>
        <section className="panel event-panel">
          <PanelTitle eyebrow="EVENT STREAM" title="最近事件" action="事件中心" onAction={() => onNavigate('graph')} />
          <div className="event-list">
            {(recentEvents.length ? recentEvents : [{ id: 'empty-event', type: 'system', title: '等待回放事件', detail: '启动全量数据回放后显示实时事件' }]).slice(0, 6).map((event) => <EventRow key={event.id} event={event} />)}
          </div>
        </section>
      </div>
      <div className={`replay-strip panel status-${metrics.capacity_status || 'normal'}`}><div><span className="eyebrow">FULL DATA REPLAY</span><strong>已处理 {formatNumber(replay?.raw_updates_processed || metrics.raw_updates_processed || 0)} / {formatNumber(replay?.raw_rows_total || 0)} 条源遥测</strong></div><div className="replay-progress"><i style={{ width: `${Math.min(100, ((replay?.sim_second || 0) / Math.max(1, replay?.total_seconds || 60)) * 100)}%` }} /></div><span>{replay?.sim_second || 0}/{replay?.total_seconds || 60} 秒</span><b className="capacity-stage">{metrics.capacity_status === 'limited' ? '100% 限流' : metrics.capacity_status === 'critical' ? '95% 临界' : metrics.capacity_status === 'warning' ? '80% 预警' : '安全运行'}</b></div>
    </div>
  )
}

export function GraphPage({ snapshot, stationId = '', onStationChange, onNavigate, stationMetrics = [] }) {
  const [selected, setSelected] = React.useState(null)
  const [typeFilter, setTypeFilter] = React.useState('ALL')
  const visibleNodes = snapshot.nodes.filter((node) => typeFilter === 'ALL' || node.type === typeFilter)
  const visibleIds = new Set(visibleNodes.map((node) => node.id))
  const visibleEdges = snapshot.edges.filter((edge) => visibleIds.has(edge.source) && visibleIds.has(edge.target))
  const graphOption = {
    animationDuration: 450,
    tooltip: { trigger: 'item', backgroundColor: '#ffffff', borderColor: '#cbd5e1', textStyle: { color: '#172033' } },
    legend: { bottom: 8, textStyle: { color: '#334155', fontSize: 12 }, data: ['区域', '电网节点', '充电站', '充电桩', '充电事件'] },
    series: [{
      type: 'graph', layout: 'force', roam: true, draggable: true, focusNodeAdjacency: true,
      force: { repulsion: 180, edgeLength: 105, gravity: 0.08 },
      data: visibleNodes.map((node) => ({
        id: node.id, name: node.label, category: TYPE_META[node.type]?.label || '充电事件',
        value: node.metrics?.current_power_kW || 0, symbolSize: node.type === 'STATION' ? 42 : node.type === 'CHARGER' ? 25 : node.type === 'CHARGING' ? 20 : 34,
        itemStyle: { color: node.status === 'active' ? '#f97316' : node.status === 'critical' ? '#dc2626' : TYPE_META[node.type]?.color || '#64748b', borderColor: '#ffffff', borderWidth: 2, shadowBlur: node.status === 'active' ? 16 : 0, shadowColor: '#f97316' },
        label: { show: true, color: '#172033', fontSize: node.type === 'CHARGER' ? 10 : 12 },
      })),
      links: visibleEdges.map((edge) => ({ source: edge.source, target: edge.target, name: edge.type, lineStyle: { color: edge.type === 'ACTIVE_EVENT' ? '#f97316' : '#94a3b8', width: edge.type === 'ACTIVE_EVENT' ? 3 : 1.5, type: edge.type === 'ACTIVE_EVENT' ? 'dashed' : 'solid', curveness: 0.08 }, symbol: ['none', 'arrow'] })),
      categories: [{ name: '区域' }, { name: '电网节点' }, { name: '充电站' }, { name: '充电桩' }, { name: '充电事件' }],
    }],
  }
  return (
    <div className="page-content graph-page">
      <div className="page-heading"><div><div className="eyebrow">GRAPH EXPLORER</div><h1>知识图谱监控</h1><p>沿着车、网、碳关系探索系统运行状态</p></div><div className="heading-actions"><span className="small-status"><i /> {snapshot.version} 次更新</span><button className="ghost-button" onClick={() => onNavigate('overview')}><ChevronRight size={15} className="rotate-180" /> 返回总览</button></div></div>
      <div className="graph-toolbar panel"><div className="filter-label">监控站点</div><select className="station-select" value={stationId} onChange={(event) => { setSelected(null); onStationChange?.(event.target.value) }}><option value="">全部站点</option>{['Station_1', 'Station_2', 'Station_3', 'Station_4'].map((id) => <option key={id} value={id}>{id}</option>)}</select><span className="toolbar-divider" /><div className="filter-label">图层</div>{['ALL', 'REGION', 'GRID_NODE', 'STATION', 'CHARGER', 'CHARGING'].map((type) => <button key={type} className={`filter-chip ${typeFilter === type ? 'selected' : ''}`} onClick={() => setTypeFilter(type)}>{type === 'ALL' ? '全部' : TYPE_META[type]?.label || type}</button>)}<span className="toolbar-divider" /><span className="graph-help"><CircleHelp size={15} /> 拖拽节点 · 滚轮缩放 · 点击查看详情</span></div>
      <div className="graph-workspace panel">
        <div className="full-graph-canvas">
          <div className="canvas-grid" />
          <ReactECharts key={`${stationId}-${snapshot.version}`} option={graphOption} style={{ height: '100%', minHeight: 560, position: 'relative', zIndex: 2 }} notMerge lazyUpdate onEvents={{ click: (params) => { const node = snapshot.nodes.find((item) => item.id === params.data?.id); if (node) setSelected(node) } }} />
          <div className="canvas-footer"><span><i className="edge-sample solid" />拓扑关系</span><span><i className="edge-sample dashed" />事件关系</span><span><i className="node-sample" />状态颜色表示实时负载</span><em>{visibleEdges.length} 条关系 · {visibleNodes.length} 个节点</em></div>
        </div>
        <aside className="node-inspector">{selected ? <NodeInspector node={selected} stationMetrics={stationMetrics} /> : <div className="empty-inspector"><Network size={30} /><strong>选择一个节点</strong><span>点击图中的区域、电网节点或充电站，查看实时属性与关联关系。</span></div>}</aside>
      </div>
    </div>
  )
}

export function ForecastPage({ power, stationId = '', onStationChange, onHorizonChange, onNavigate }) {
  const [horizon, setHorizon] = React.useState(30)
  const points = power.points || []
  const option = {
    grid: { left: 48, right: 24, top: 28, bottom: 35 },
    tooltip: { trigger: 'axis', backgroundColor: '#ffffff', borderColor: '#dbe3ec', textStyle: { color: '#24344d' } },
    legend: { top: 0, textStyle: { color: '#718096' }, data: ['实际功率', '预测功率', '预测区间'] },
    xAxis: { type: 'category', data: points.map((p) => p.timestamp.slice(11, 16) || p.timestamp), axisLabel: { color: '#718096' }, axisLine: { lineStyle: { color: '#dbe3ec' } } },
    yAxis: { type: 'value', name: 'kW', axisLabel: { color: '#718096' }, nameTextStyle: { color: '#718096' }, splitLine: { lineStyle: { color: '#edf1f5' } } },
    series: [
      { name: '实际功率', type: 'line', smooth: true, showSymbol: false, data: points.map((p) => p.actual_kw), lineStyle: { color: '#2ed6b0', width: 2 } },
      { name: '预测功率', type: 'line', smooth: true, showSymbol: false, connectNulls: true, data: points.map((p) => p.predicted_kw), lineStyle: { color: '#927dff', width: 2, type: 'dashed' } },
      { name: '预测区间', type: 'line', smooth: true, showSymbol: false, connectNulls: true, data: points.map((p) => p.upper_kw), lineStyle: { opacity: 0 }, areaStyle: { color: 'rgba(146,125,255,.10)' } },
    ],
  }
  const peak = Math.max(0, ...points.map((p) => p.predicted_kw || 0))
  const capacity = power.capacity_kw || 4800
  return <div className="page-content"><div className="page-heading"><div><div className="eyebrow">POWER FORECAST</div><h1>功率实时预测</h1><p>用历史功率和当前运行状态，观察未来负载趋势</p></div><button className="ghost-button" onClick={() => onNavigate('overview')}><ChevronRight size={15} className="rotate-180" /> 返回总览</button></div><div className="forecast-controls panel"><div><span className="control-label">预测对象</span><select value={stationId} onChange={(event) => onStationChange?.(event.target.value)}><option value="">全部站点 · 聚合视图</option><option value="Station_1">Station_1 · HIGHWAY</option><option value="Station_2">Station_2 · RESIDENTIAL</option><option value="Station_3">Station_3 · OFFICE</option><option value="Station_4">Station_4 · COMMERCIAL</option></select></div><div><span className="control-label">预测时长</span><div className="segmented">{[15, 30, 60].map((value) => <button className={horizon === value ? 'selected' : ''} key={value} onClick={() => { setHorizon(value); onHorizonChange?.(value) }}>{value} 分钟</button>)}</div></div><div className="forecast-model"><span>当前模型</span><strong>{power.model || 'baseline-v1'}</strong><small>{stationId || '全网聚合'} · 容量 {formatNumber(capacity, 0)} kW</small></div></div><div className="content-grid forecast-grid"><section className="panel large-chart"><PanelTitle eyebrow="PREDICTED LOAD" title="未来功率曲线" /><ReactECharts key={`${stationId}-${horizon}`} option={option} style={{ height: 390 }} notMerge lazyUpdate /><div className="chart-note"><ShieldCheck size={16} /> 峰值 {formatNumber(peak, 1)} kW，占容量 {formatNumber((peak / Math.max(1, capacity)) * 100, 1)}%；建议持续观察负载变化。</div></section><section className="panel forecast-summary"><PanelTitle eyebrow="FORECAST SUMMARY" title="预测摘要" /><SummaryRow label="未来峰值功率" value={`${formatNumber(peak, 1)} kW`} tone="purple" /><SummaryRow label="容量利用率" value={`${formatNumber((peak / Math.max(1, capacity)) * 100, 1)}%`} tone="mint" /><SummaryRow label="当前功率" value={`${formatNumber(power.current_power_kw, 1)} kW`} tone="blue" /><div className="forecast-callout"><Zap size={18} /><div><strong>站点化建议</strong><p>{peak >= capacity * .95 ? '预测接近容量上限，建议提前执行错峰或限流策略。' : '保持当前充电策略，系统有充足容量应对短期波动。'}</p></div></div></section></div></div>
}

export function PolicyPage({ policies, onCreate, onPublish, onRollback, onCreateRule, onNavigate }) {
  const [title, setTitle] = React.useState('')
  const [content, setContent] = React.useState('')
  const [notice, setNotice] = React.useState('')
  const [ruleType, setRuleType] = React.useState('MAX_LOAD_RATE')
  const [ruleValue, setRuleValue] = React.useState('80')
  const [ruleStation, setRuleStation] = React.useState('')
  const templates = {
    MAX_LOAD_RATE: { title: '站点 80% 负载预警', description: '当站点负载率达到阈值时触发预警', unit: 'ratio', defaultValue: '80' },
    MAX_POWER_KW: { title: '系统容量限流', description: '限制系统实时总功率不超过指定值', unit: 'kW', defaultValue: '4800' },
    MAX_CHARGER_POWER_KW: { title: '单桩额定功率保护', description: '限制单个充电桩实时输出功率', unit: 'kW', defaultValue: '30' },
    CARBON_INTENSITY: { title: '高碳强度调度提示', description: '电网碳强度超过阈值时触发低碳调度提示', unit: 'kg/kWh', defaultValue: '0.8' },
  }
  const insertRule = async () => {
    const template = templates[ruleType]
    const numericValue = Number(ruleValue)
    if (!Number.isFinite(numericValue) || numericValue <= 0) return
    await onCreateRule?.({ title: template.title, description: template.description, rule_type: ruleType, value: ruleType === 'MAX_LOAD_RATE' && numericValue > 1 ? numericValue / 100 : numericValue, unit: template.unit, target_station_id: ruleStation || null, auto_publish: true })
    setNotice('规则已插入系统并开始参与实时评估。')
  }
  const submit = async (event) => { event.preventDefault(); if (!title.trim() || !content.trim()) return; await onCreate({ title, content, source: '运营人员导入' }); setTitle(''); setContent(''); setNotice('政策已完成结构化提取，等待审核。') }
  return <div className="page-content"><div className="page-heading"><div><div className="eyebrow">POLICY CENTER</div><h1>政策与约束</h1><p>导入政策文本，或直接插入可执行的系统规则</p></div><button className="ghost-button" onClick={() => onNavigate('overview')}><ChevronRight size={15} className="rotate-180" /> 返回总览</button></div><div className="content-grid policy-grid"><section className="panel policy-form-panel"><PanelTitle eyebrow="EXECUTABLE RULES" title="插入系统规则" /><div className="rule-template-grid">{Object.entries(templates).map(([key, template]) => <button type="button" key={key} className={`rule-template ${ruleType === key ? 'selected' : ''}`} onClick={() => { setRuleType(key); setRuleValue(template.defaultValue) }}><strong>{template.title}</strong><span>{template.description}</span></button>)}</div><label>规则阈值<input value={ruleValue} onChange={(e) => setRuleValue(e.target.value)} /></label><label>作用站点<select value={ruleStation} onChange={(e) => setRuleStation(e.target.value)}><option value="">全网 / 全部站点</option>{['Station_1', 'Station_2', 'Station_3', 'Station_4'].map((id) => <option key={id} value={id}>{id}</option>)}</select></label><button className="primary-button" type="button" onClick={insertRule}><Zap size={16} /> 插入并启用规则</button>{notice && <div className="success-note"><ShieldCheck size={16} /> {notice}</div>}<div className="policy-divider" /><PanelTitle eyebrow="IMPORT POLICY" title="导入政策文本" /><form onSubmit={submit}><label>政策标题<input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="例如：夏季高峰充电负载管理通知" /></label><label>政策正文<textarea value={content} onChange={(e) => setContent(e.target.value)} placeholder="粘贴政策文本……\n支持自动识别负载率、功率等数值约束。" rows={6} /></label><div className="form-hint"><FileText size={15} /> 本地提取器支持负载率和功率约束。</div><button className="primary-button" type="submit"><FileText size={16} /> 提取政策约束</button></form></section><section className="panel policy-list-panel"><PanelTitle eyebrow="POLICY REGISTRY" title="政策列表" /><div className="policy-list">{policies.length === 0 && <div className="empty-list"><FileText size={28} /><span>还没有导入政策</span></div>}{policies.map((policy) => <div className="policy-card" key={policy.id}><div className="policy-card-head"><div className="policy-icon"><FileText size={18} /></div><div><strong>{policy.title}</strong><span>{policy.id} · {policy.source}</span></div><span className={`policy-status ${policy.status === '已发布' ? 'published' : ''}`}>{policy.status}</span></div><div className="constraint-tags">{policy.constraints.map((constraint, index) => <span key={index}>{constraint.constraint_type === 'MAX_LOAD_RATE' ? `最大负载率 ${(constraint.value * 100).toFixed(0)}%` : constraint.constraint_type === 'MAX_POWER_KW' ? `最大功率 ${constraint.value} kW` : constraint.constraint_type === 'MAX_CHARGER_POWER_KW' ? `单桩功率 ${constraint.value} kW` : constraint.constraint_type === 'CARBON_INTENSITY' ? `碳强度 ${constraint.value} kg/kWh` : '需要人工确认'}</span>)}</div><div className="policy-card-foot"><span>置信度 {(policy.confidence * 100).toFixed(0)}% · {policy.enforcement_state || '未触发'} · 触发 {policy.violation_count || 0} 次</span>{policy.status === '待审核' ? <div><button className="mini-button" onClick={() => onPublish(policy.id)}>审核发布</button><button className="mini-button muted" onClick={() => onRollback(policy.id)}>驳回</button></div> : policy.status === '已发布' ? <button className="mini-button muted" onClick={() => onRollback(policy.id)}>回滚</button> : null}</div></div>)}</div></section></div></div>
}

export function GraphNode({ node, compact = false, onClick }) {
  const meta = TYPE_META[node.type] || TYPE_META.CHARGING
  const Icon = meta.icon
  return <button className={`graph-node ${compact ? 'compact' : ''} status-${node.status}`} style={{ '--node-color': meta.color }} onClick={onClick}><span className="node-shape"><Icon size={compact ? 15 : 18} /></span><span className="node-label">{node.label}</span>{!compact && <span className="node-type">{meta.label}</span>}</button>
}

function NodeInspector({ node, stationMetrics = [] }) {
  const meta = TYPE_META[node.type] || TYPE_META.CHARGING
  const Icon = meta.icon
  const station = stationMetrics.find((item) => item.station_id === node.id)
  const statusText = node.status === 'active' ? '正在运行' : node.status === 'warning' ? '负载偏高' : node.status === 'critical' ? '容量临界' : node.status === 'alert' ? '需要关注' : '运行正常'
  return <div className="inspector-content"><div className="inspector-heading"><span className="inspector-icon" style={{ color: meta.color, background: `${meta.color}18` }}><Icon size={21} /></span><div><div className="eyebrow">{meta.label}</div><h3>{node.label}</h3></div></div><div className={`inspector-status status-text-${node.status}`}><i /> {statusText}</div>{station && <div className="station-inspector-summary"><div><span>站点总功率</span><strong>{formatNumber(station.current_power_kw, 2)} kW</strong></div><div><span>容量 / 利用率</span><strong>{formatNumber(station.capacity_kw, 0)} kW · {formatNumber(station.load_rate * 100, 1)}%</strong></div><div><span>活动充电桩</span><strong>{station.active_sessions} / {station.total_ports} 个</strong></div><div><span>可用端口</span><strong>{station.available_ports} 个</strong></div></div>}<div className="inspector-metrics">{Object.entries(node.metrics).slice(0, 4).map(([key, value]) => <div key={key}><span>{key.replaceAll('_', ' ')}</span><strong>{formatNumber(value, 2)}</strong></div>)}</div><div className="inspector-attrs">{Object.entries(node.attributes).filter(([key]) => !key.includes('relation')).slice(0, 7).map(([key, value]) => <div key={key}><span>{key}</span><b>{String(value)}</b></div>)}</div></div>
}

function EventRow({ event }) {
  const closed = event.type === 'closed' || event.type === 'event_closed'
  const alert = event.type === 'alert' || event.status === 'critical'
  const Icon = alert ? AlertTriangle : closed ? ShieldCheck : event.type === 'system' ? CloudLightning : Zap
  const color = alert ? 'amber' : closed ? 'mint' : event.type === 'system' ? 'purple' : 'orange'
  const time = event.created_at ? new Date(event.created_at).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }) : '刚刚'
  return <div className="event-row"><span className={`event-icon ${color}`}><Icon size={15} /></span><div><strong>{event.title || '实时状态更新'}</strong><span>{event.detail || event.station_id || '系统事件'}</span></div><time>{time}</time></div>
}
function SummaryRow({ label, value, tone }) { return <div className="summary-row"><span><i className={`summary-dot ${tone}`} />{label}</span><strong>{value}</strong></div> }
