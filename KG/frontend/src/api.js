const API_BASE = import.meta.env.VITE_API_BASE || ''

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  })
  if (!response.ok) {
    const detail = await response.text()
    throw new Error(detail || `请求失败（${response.status}）`)
  }
  return response.json()
}

export const api = {
  snapshot: (includeEvents = true, stationId = '') => request(`/api/kg/snapshot?include_events=${includeEvents}${stationId ? `&station_id=${encodeURIComponent(stationId)}` : ''}`),
  overview: () => request('/api/metrics/overview'),
  powerSeries: (stationId = '', horizon = 30) =>
    request(`/api/power/series?horizon_minutes=${horizon}${stationId ? `&station_id=${encodeURIComponent(stationId)}` : ''}`),
  status: () => request('/api/status'),
  replayStatus: () => request('/api/replay/status'),
  startReplay: () => request('/api/replay/start', { method: 'POST' }),
  stopReplay: () => request('/api/replay/stop', { method: 'POST' }),
  resetReplay: () => request('/api/replay/reset', { method: 'POST' }),
  stations: (stationId = '') => request(`/api/stations${stationId ? `?station_id=${encodeURIComponent(stationId)}` : ''}`),
  recentEvents: () => request('/api/events/recent'),
  stationPowerSeries: (stationId, horizon = 30) => request(`/api/stations/${encodeURIComponent(stationId)}/power-series?horizon_minutes=${horizon}`),
  stationChargers: (stationId) => request(`/api/stations/${encodeURIComponent(stationId)}/chargers`),
  // Backward-compatible aliases for the first MVP controls.
  startSimulator: () => request('/api/replay/start', { method: 'POST' }),
  stopSimulator: () => request('/api/replay/stop', { method: 'POST' }),
  resetSimulator: () => request('/api/replay/reset', { method: 'POST' }),
  policies: () => request('/api/policies'),
  createPolicy: (payload) => request('/api/policies', { method: 'POST', body: JSON.stringify(payload) }),
  createPolicyRule: (payload) => request('/api/policies/rules', { method: 'POST', body: JSON.stringify(payload) }),
  publishPolicy: (id) => request(`/api/policies/${id}/publish`, { method: 'POST' }),
  rollbackPolicy: (id) => request(`/api/policies/${id}/rollback`, { method: 'POST' }),
}

export function connectRealtime(onMessage, onStateChange) {
  const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws'
  const host = import.meta.env.VITE_WS_HOST || window.location.host
  const socket = new WebSocket(`${protocol}://${host}/ws/realtime`)
  socket.onopen = () => onStateChange?.(true)
  socket.onclose = () => onStateChange?.(false)
  socket.onerror = () => onStateChange?.(false)
  socket.onmessage = (event) => {
    try {
      onMessage(JSON.parse(event.data))
    } catch {
      // Ignore malformed messages and keep the stream alive.
    }
  }
  return socket
}
