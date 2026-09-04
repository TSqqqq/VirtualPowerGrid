import React from 'react'
import { Activity, Bell, Car, ChevronDown, CircleHelp, FileText, Gauge, Menu, Network, Play, Settings2, Sparkles, Square, X } from 'lucide-react'
import { api, connectRealtime } from './api'
import { ForecastPage, GraphPage, OverviewPage, PolicyPage, StatusPill } from './components'

const NAV_ITEMS = [
  { id: 'overview', label: '运行总览', icon: Gauge },
  { id: 'graph', label: '知识图谱', icon: Network },
  { id: 'forecast', label: '功率预测', icon: Activity },
  { id: 'policy', label: '政策与约束', icon: FileText },
]

const FALLBACK_METRICS = { total_power_kw: 0, capacity_kw: 4800, load_rate: 0, active_sessions: 0, online_chargers: 0, carbon_emission_kg: 0, carbon_intensity: 0.5, average_response_ms: 0, p95_response_ms: 0, events_processed: 0, raw_updates_processed: 0, events_started: 0, events_closed: 0, capacity_status: 'normal' }
const FALLBACK_SNAPSHOT = { nodes: [], edges: [], version: 0 }
const FALLBACK_POWER = { points: [], model: 'baseline-v1' }

export default function App() {
  const [page, setPage] = React.useState('overview')
  const [metrics, setMetrics] = React.useState(FALLBACK_METRICS)
  const [snapshot, setSnapshot] = React.useState(FALLBACK_SNAPSHOT)
  const [power, setPower] = React.useState(FALLBACK_POWER)
  const [policies, setPolicies] = React.useState([])
  const [connected, setConnected] = React.useState(false)
  const [simulatorRunning, setSimulatorRunning] = React.useState(false)
  const [loading, setLoading] = React.useState(true)
  const [toast, setToast] = React.useState('')
  const [sidebarOpen, setSidebarOpen] = React.useState(false)
  const [replay, setReplay] = React.useState({ state: 'idle', sim_second: 0, total_seconds: 60, raw_rows_total: 0, raw_updates_processed: 0 })
  const [stationMetrics, setStationMetrics] = React.useState([])
  const [recentEvents, setRecentEvents] = React.useState([])
  const [selectedStationId, setSelectedStationId] = React.useState('')
  const stationRequestRef = React.useRef(0)
  const selectedStationRef = React.useRef('')

  React.useEffect(() => {
    selectedStationRef.current = selectedStationId
  }, [selectedStationId])

  const mergeGraphDelta = React.useCallback((delta) => {
    if (!delta) return
    setSnapshot((current) => {
      const nodes = new Map(current.nodes.map((node) => [node.id, node]))
      const edges = new Map(current.edges.map((edge) => [edge.id, edge]))
      ;(delta.nodes_added || []).forEach((node) => nodes.set(node.id, node))
      ;(delta.nodes_updated || []).forEach((node) => nodes.set(node.id, node))
      ;(delta.nodes_removed || []).forEach((id) => nodes.delete(id))
      ;(delta.edges_added || []).forEach((edge) => edges.set(edge.id, edge))
      ;(delta.edges_updated || []).forEach((edge) => edges.set(edge.id, edge))
      ;(delta.edges_removed || []).forEach((id) => edges.delete(id))
      return { ...current, nodes: [...nodes.values()], edges: [...edges.values()], version: current.version + 1 }
    })
  }, [])

  const visibleSnapshot = React.useCallback((source) => {
    if (!selectedStationId) return source
    const nodes = (source.nodes || []).filter((node) => node.attributes?.station_id === selectedStationId || node.id === selectedStationId || node.attributes?.parent_station_id === selectedStationId)
    const nodeIds = new Set(nodes.map((node) => node.id))
    return { ...source, nodes, edges: (source.edges || []).filter((edge) => nodeIds.has(edge.source) && nodeIds.has(edge.target)) }
  }, [selectedStationId])

  const applyDeltaForSelection = React.useCallback((delta) => {
    if (!delta || !selectedStationId) return delta
    const belongs = (node) => node?.id === selectedStationId || node?.attributes?.station_id === selectedStationId || node?.attributes?.parent_station_id === selectedStationId
    const nodeIds = new Set([
      ...(delta.nodes_added || []).filter(belongs).map((node) => node.id),
      ...(delta.nodes_updated || []).filter(belongs).map((node) => node.id),
    ])
    return {
      ...delta,
      nodes_added: (delta.nodes_added || []).filter(belongs),
      nodes_updated: (delta.nodes_updated || []).filter(belongs),
      nodes_removed: delta.nodes_removed || [],
      edges_added: (delta.edges_added || []).filter((edge) => nodeIds.has(edge.source) || nodeIds.has(edge.target)),
      edges_updated: (delta.edges_updated || []).filter((edge) => nodeIds.has(edge.source) || nodeIds.has(edge.target)),
    }
  }, [selectedStationId])

  const refresh = React.useCallback(async () => {
    try {
      const [nextSnapshot, nextMetrics, nextPower, nextStatus, nextPolicies, nextStations, nextEvents] = await Promise.all([api.snapshot(true, selectedStationId), api.overview(), api.powerSeries(selectedStationId), api.status(), api.policies(), api.stations(), api.recentEvents()])
      setSnapshot(nextSnapshot)
      setMetrics(nextMetrics)
      setPower(nextPower)
      setSimulatorRunning(nextStatus.simulator_running)
      setReplay(nextStatus.replay || replay)
      setPolicies(nextPolicies)
      setStationMetrics(nextStations)
      setRecentEvents(nextEvents.events || [])
    } catch (error) {
      setToast('后端尚未启动，当前显示空状态。')
    } finally { setLoading(false) }
  }, [selectedStationId])

  React.useEffect(() => { refresh() }, [refresh])
  React.useEffect(() => {
    const socket = connectRealtime((message) => {
      if (message.type === 'snapshot') {
        setSnapshot(visibleSnapshot(message.snapshot)); setMetrics(message.metrics); setReplay(message.replay || replay)
        setStationMetrics(message.station_metrics || []); setRecentEvents(message.recent_events || [])
      }
      if (message.type === 'node_update' || message.type === 'replay_frame') {
        setMetrics(message.metrics)
        setReplay((current) => ({ ...current, state: 'running', sim_second: message.sim_second ?? current.sim_second, total_seconds: message.total_seconds ?? current.total_seconds, raw_updates_processed: message.raw_updates_processed ?? current.raw_updates_processed }))
        setStationMetrics(message.station_metrics || [])
        setRecentEvents(message.recent_events || [])
        // The replay socket publishes the grid-wide power series. Do not let
        // it overwrite a station-scoped series selected by the user.
        const activeStationId = selectedStationRef.current
        if (message.power && !activeStationId) {
          setPower(message.power)
        } else if (activeStationId && message.type === 'replay_frame') {
          const requestId = stationRequestRef.current
          api.powerSeries(activeStationId).then((stationPower) => {
            if (requestId === stationRequestRef.current && selectedStationRef.current === activeStationId) {
              setPower(stationPower)
            }
          }).catch(() => {})
        }
        mergeGraphDelta(applyDeltaForSelection(message.graph_delta))
        if (!message.graph_delta) mergeGraphDelta(applyDeltaForSelection({ nodes_updated: message.nodes || [] }))
      }
      if (message.type === 'replay_started' || message.type === 'replay_frame' || message.type === 'replay_completed' || message.type === 'replay_stopped') {
        setSimulatorRunning(message.type !== 'replay_completed' && message.type !== 'replay_stopped')
        setReplay((current) => ({ ...current, state: message.type.replace('replay_', ''), sim_second: message.sim_second ?? current.sim_second, total_seconds: message.total_seconds ?? current.total_seconds, raw_rows_total: message.raw_rows_total ?? current.raw_rows_total, raw_updates_processed: message.raw_updates_processed ?? current.raw_updates_processed }))
      }
      if (message.event_messages) message.event_messages.forEach((item) => {
        if (item.event) setRecentEvents((current) => [item.event, ...current.filter((event) => event.id !== item.event.id)].slice(0, 12))
      })
      if (message.type === 'event_started' || message.type === 'event_updated' || message.type === 'event_closed') {
        if (message.event) setRecentEvents((current) => [message.event, ...current.filter((item) => item.id !== message.event?.id)].slice(0, 12))
        mergeGraphDelta(applyDeltaForSelection(message.graph_delta))
      }
      if (message.capacity_alert) setToast(`容量${message.capacity_alert.threshold * 100}%阶段：已启用后端限流保护`)
      if (message.type === 'policy_applied') { setToast(`政策“${message.policy.title}”已发布`) }
      if (message.type === 'policy_violation') { setToast(`政策触发：${message.policy?.title || '约束'}，已执行保护`) }
      if (message.type === 'policy_recovered') { setToast(`政策恢复：${message.policy?.title || '约束'}已回到正常范围`) }
    }, setConnected)
    return () => socket.close()
  }, [applyDeltaForSelection, mergeGraphDelta, visibleSnapshot])
  React.useEffect(() => { if (!toast) return undefined; const timer = setTimeout(() => setToast(''), 3600); return () => clearTimeout(timer) }, [toast])

  const navigate = (target) => { setPage(target); setSidebarOpen(false) }
  const toggleSimulator = async () => {
    try {
      if (simulatorRunning) { await api.stopReplay(); setSimulatorRunning(false); setToast('实时回放已暂停') }
      else { await api.startReplay(); setSimulatorRunning(true); setToast('实时回放已启动') }
    } catch { setToast('无法连接到回放服务') }
  }
  const resetSimulator = async () => { try { await api.resetReplay(); await refresh(); setSimulatorRunning(true); setToast('演示数据已重置并开始回放') } catch { setToast('重置失败，请检查后端') } }
  const changeStation = async (stationId, horizon = 30) => {
    const requestId = ++stationRequestRef.current
    selectedStationRef.current = stationId
    setSelectedStationId(stationId)
    try {
      const [nextSnapshot, nextPower] = await Promise.all([api.snapshot(true, stationId), api.powerSeries(stationId, horizon)])
      if (requestId !== stationRequestRef.current) return
      setSnapshot(nextSnapshot)
      setPower(nextPower)
    } catch { setToast('站点数据加载失败') }
  }
  const createPolicy = async (payload) => { const policy = await api.createPolicy(payload); setPolicies((current) => [policy, ...current]) }
  const createPolicyRule = async (payload) => {
    try {
      const policy = await api.createPolicyRule(payload)
      setPolicies((current) => [policy, ...current])
      setToast(`规则“${policy.title}”已插入系统`)
    } catch { setToast('规则插入失败，请检查后端服务') }
  }
  const publishPolicy = async (id) => { const policy = await api.publishPolicy(id); setPolicies((current) => current.map((item) => item.id === id ? policy : item)) }
  const rollbackPolicy = async (id) => { const policy = await api.rollbackPolicy(id); setPolicies((current) => current.map((item) => item.id === id ? policy : item)) }

  return <div className="app-shell"><aside className={`sidebar ${sidebarOpen ? 'open' : ''}`}><div className="brand"><div className="brand-mark"><Car size={19} /></div><div><strong>车·网·碳</strong><span>实时运行中心</span></div><button className="close-sidebar" onClick={() => setSidebarOpen(false)}><X size={18} /></button></div><div className="workspace-switch"><span className="workspace-dot" /><div><small>当前工作空间</small><strong>综合能源示范区</strong></div><ChevronDown size={15} /></div><nav>{NAV_ITEMS.map(({ id, label, icon: Icon }) => <button key={id} className={page === id ? 'active' : ''} onClick={() => navigate(id)}><Icon size={18} /><span>{label}</span>{id === 'policy' && policies.some((item) => item.status === '待审核') && <b className="nav-badge">{policies.filter((item) => item.status === '待审核').length}</b>}</button>)}</nav><div className="sidebar-section"><span className="sidebar-label">系统状态</span><div className="system-status-card"><div className="status-card-top"><span className="pulse-ring"><i /></span><div><strong>系统运行正常</strong><span>所有核心服务在线</span></div></div><div className="status-card-line"><span>数据同步</span><b>{replay.raw_updates_processed.toLocaleString()} 条</b></div><div className="status-card-line"><span>回放进度</span><b>{replay.sim_second}/{replay.total_seconds} 秒</b></div></div></div><div className="sidebar-bottom"><button><Settings2 size={17} />系统设置</button><button><CircleHelp size={17} />帮助中心</button><div className="user-profile"><span className="avatar">OP</span><div><strong>运营人员</strong><span>演示账号</span></div><ChevronDown size={14} /></div></div></aside><div className={`mobile-overlay ${sidebarOpen ? 'visible' : ''}`} onClick={() => setSidebarOpen(false)} /><main className="main-area"><header className="topbar"><button className="menu-button" onClick={() => setSidebarOpen(true)}><Menu size={20} /></button><div className="breadcrumb"><span>车·网·碳系统</span><i>/</i><strong>{NAV_ITEMS.find((item) => item.id === page)?.label}</strong></div><div className="topbar-actions"><StatusPill connected={connected} simulatorRunning={simulatorRunning} /><button className="icon-button" title="通知"><Bell size={18} /><i /></button><button className="user-mini"><span className="avatar">OP</span><ChevronDown size={14} /></button></div></header><div className="page-toolbar"><div className="toolbar-context"><Sparkles size={15} /><span>{loading ? '正在同步系统状态…' : `已处理 ${replay.raw_updates_processed.toLocaleString()} 条源遥测`} </span><em>·</em><time>{replay.sim_second}/{replay.total_seconds} 秒</time></div><div className="toolbar-actions"><button className="toolbar-button" onClick={resetSimulator}><RotateCcwIcon />重置</button><button className={`toolbar-button ${simulatorRunning ? 'stop' : 'start'}`} onClick={toggleSimulator}>{simulatorRunning ? <><StopIcon />暂停回放</> : <><PlayIcon />启动回放</>}</button></div></div>{page === 'overview' && <OverviewPage metrics={metrics} snapshot={snapshot} power={power} stationMetrics={stationMetrics} recentEvents={recentEvents} replay={replay} onNavigate={navigate} />}{page === 'graph' && <GraphPage snapshot={snapshot} stationId={selectedStationId} stationMetrics={stationMetrics} onStationChange={changeStation} onNavigate={navigate} />}{page === 'forecast' && <ForecastPage power={power} stationId={selectedStationId} onStationChange={(stationId) => changeStation(stationId)} onHorizonChange={(horizon) => changeStation(selectedStationId, horizon)} onNavigate={navigate} />}{page === 'policy' && <PolicyPage policies={policies} onCreate={createPolicy} onCreateRule={createPolicyRule} onPublish={publishPolicy} onRollback={rollbackPolicy} onNavigate={navigate} />}<footer className="app-footer"><span><i className="footer-dot" />车·网·碳实时运行中心</span><span>数据更新延迟 {metrics.average_response_ms.toFixed(0)} ms</span><span>v0.1.0</span></footer></main>{toast && <div className="toast"><ShieldIcon />{toast}</div>}</div>
  }
function PlayIcon() { return <Play size={14} fill="currentColor" /> }
function StopIcon() { return <span className="stop-square"><Square size={12} fill="currentColor" /></span> }
function RotateCcwIcon() { return <span className="rotate-icon">↻</span> }
function ShieldIcon() { return <span className="toast-check">✓</span> }
