import type {
  AlertEvent,
  AlertRule,
  AumAttributionResponse,
  ChipPayload,
  EtfDiffResponse,
  EtfItem,
  PerformanceTableResponse,
  PortfolioItemInput,
  RelativePerfResponse,
  SyncStatus,
  WatchlistGroup,
} from '../types'
import {
  downloadDashboardXlsxClient,
  downloadPortfolioXlsxClient,
} from '../utils/exportExcel'
import {
  computeStaticAumAttribution,
  computeStaticAumLeaderboard,
  computeStaticBreakdown,
  computeStaticDiff,
  computeStaticOverlap,
  computeStaticPortfolioLookthrough,
  computeStaticResonance,
  computeStaticReverseLookup,
  downloadDiffAsCsv,
  getManifest,
  getStaticBundle,
  getStaticEtfs,
} from './staticEngine'

export const IS_STATIC_MODE = import.meta.env.VITE_STATIC_MODE === 'true'
const STATIC_BASE = `${import.meta.env.BASE_URL || '/'}static-data/`

async function req<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: options?.body instanceof FormData ? undefined : { 'Content-Type': 'application/json', ...(options?.headers || {}) },
    ...options,
  })
  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try {
      const data = await res.json()
      detail = data.detail || data.message || detail
    } catch {
      // ignore
    }
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

export const api = {
  getEtfs: async (params?: { market?: string; asset_class?: string; tracked_only?: boolean }) => {
    if (IS_STATIC_MODE) {
      const list = await getStaticEtfs(params?.tracked_only ?? true)
      return list.filter((e) => {
        if (params?.market && params.market !== 'ALL' && e.market !== params.market) return false
        if (params?.asset_class && params.asset_class !== 'ALL' && e.asset_class !== params.asset_class) return false
        return true
      })
    }
    const sp = new URLSearchParams()
    if (params?.market && params.market !== 'ALL') sp.set('market', params.market)
    if (params?.asset_class && params.asset_class !== 'ALL') sp.set('asset_class', params.asset_class)
    if (params?.tracked_only === false) sp.set('tracked_only', 'false')
    const qs = sp.toString()
    return req<EtfItem[]>(`/api/etfs${qs ? `?${qs}` : ''}`)
  },
  createEtf: (payload: Record<string, any>) => req<EtfItem>('/api/etfs', { method: 'POST', body: JSON.stringify(payload) }),
  updateEtf: (id: number, payload: Record<string, any>) => req<EtfItem>(`/api/etfs/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteEtf: (id: number) => req<{ deleted: boolean }>(`/api/etfs/${id}`, { method: 'DELETE' }),
  importFile: (etfId: number, file: File, asOfDate?: string) => {
    const fd = new FormData()
    fd.append('file', file)
    if (asOfDate) fd.append('as_of_date', asOfDate)
    return req<any>(`/api/etfs/${etfId}/import`, { method: 'POST', body: fd })
  },

  runSync: (payload: { market?: 'ALL' | 'TW' | 'US'; etf_ids?: number[]; include_market_data?: boolean; background?: boolean }) =>
    req<any>('/api/sync/run', { method: 'POST', body: JSON.stringify({ background: true, include_market_data: true, ...payload }) }),
  syncTwMarketCatalog: () => req<any>('/api/sync/tw-market-catalog', { method: 'POST' }),
  backfillEtf: (etfId: number, periods = 3) =>
    req<any>(`/api/sync/backfill/${etfId}`, { method: 'POST', body: JSON.stringify({ periods }) }),
  getSyncStatus: async (): Promise<SyncStatus> => {
    if (IS_STATIC_MODE) {
      return { running: false, started_at: null, finished_at: null, current_symbol: null, completed: 0, total: 0, results: [], last_error: null }
    }
    return req<SyncStatus>('/api/sync/status')
  },
  getSyncLogs: async (limit = 100) => (IS_STATIC_MODE ? [] : req<any[]>(`/api/sync/logs?limit=${limit}`)),

  getDiff: (etfId: number, params?: { from_date?: string; to_date?: string; exclude_cash?: boolean }): Promise<EtfDiffResponse> => {
    if (IS_STATIC_MODE) return computeStaticDiff(etfId, params?.from_date, params?.to_date, params?.exclude_cash)
    const sp = new URLSearchParams()
    if (params?.from_date) sp.set('from_date', params.from_date)
    if (params?.to_date) sp.set('to_date', params.to_date)
    if (params?.exclude_cash) sp.set('exclude_cash', 'true')
    const qs = sp.toString()
    return req<EtfDiffResponse>(`/api/analysis/etf/${etfId}/diff${qs ? `?${qs}` : ''}`)
  },
  getAumAttribution: (etfId: number, params?: { from_date?: string; to_date?: string }): Promise<AumAttributionResponse> => {
    if (IS_STATIC_MODE) return computeStaticAumAttribution(etfId, params?.from_date, params?.to_date)
    const sp = new URLSearchParams()
    if (params?.from_date) sp.set('from_date', params.from_date)
    if (params?.to_date) sp.set('to_date', params.to_date)
    const qs = sp.toString()
    return req<AumAttributionResponse>(`/api/analysis/etf/${etfId}/aum-attribution${qs ? `?${qs}` : ''}`)
  },
  getAumLeaderboard: async (market = 'ALL', lookbackDays = 30) => {
    if (IS_STATIC_MODE) return computeStaticAumLeaderboard(lookbackDays)
    return req<any>(`/api/analysis/aum-leaderboard?market=${market}&lookback_days=${lookbackDays}`)
  },
  getHoldingHistory: async (etfId: number, constituentKey: string) => {
    if (IS_STATIC_MODE) {
      const b = await getStaticBundle(etfId)
      const series = [...b.snapshots].reverse().map((s) => {
        const hit = (b.holdings_by_date[s.as_of_date] || []).find((h) => h.constituent_key === constituentKey)
        return hit ? { as_of_date: s.as_of_date, weight_pct: Number(hit.weight_pct), qty: hit.holding_type === 'BOND' ? hit.par_value : hit.shares } : null
      }).filter(Boolean)
      return { etf_id: etfId, constituent_key: constituentKey, series }
    }
    return req<any>(`/api/analysis/etf/${etfId}/history?constituent_key=${encodeURIComponent(constituentKey)}`)
  },
  getBreakdown: (etfId: number, asOfDate?: string, compareDate?: string) => {
    if (IS_STATIC_MODE) return computeStaticBreakdown(etfId, asOfDate, compareDate)
    const sp = new URLSearchParams()
    if (asOfDate) sp.set('as_of_date', asOfDate)
    if (compareDate) sp.set('compare_date', compareDate)
    const qs = sp.toString()
    return req<any>(`/api/analysis/etf/${etfId}/breakdown${qs ? `?${qs}` : ''}`)
  },
  getOverlap: (etfIds: number[], excludeCash = true) =>
    IS_STATIC_MODE
      ? computeStaticOverlap(etfIds, excludeCash)
      : req<any>('/api/analysis/overlap', { method: 'POST', body: JSON.stringify({ etf_ids: etfIds, exclude_cash: excludeCash }) }),
  reverseLookup: (q: string, targetMarket: 'AUTO' | 'TW' | 'US' | 'ALL' = 'AUTO') =>
    IS_STATIC_MODE
      ? computeStaticReverseLookup(q, targetMarket)
      : req<any>(`/api/analysis/reverse-lookup?q=${encodeURIComponent(q)}&target_market=${targetMarket}`),
  getResonance: async (
    marketOrOpts: string | {
      market?: string
      lookbackDays?: number
      symbols?: string[]
      holdingType?: string
      minEtfCount?: number
      sortBy?: 'etf_count' | 'flow'
      keyword?: string
    } = 'ALL',
    lookbackDays = 14,
  ) => {
    const opts = typeof marketOrOpts === 'string' ? { market: marketOrOpts, lookbackDays } : marketOrOpts
    if (IS_STATIC_MODE) return computeStaticResonance(opts)
    const sp = new URLSearchParams()
    sp.set('market', opts.market || 'ALL')
    sp.set('lookback_days', String(opts.lookbackDays || 14))
    if (opts.symbols && opts.symbols.length > 0) sp.set('symbols', opts.symbols.join(','))
    if (opts.holdingType) sp.set('holding_type', opts.holdingType)
    if (opts.minEtfCount) sp.set('min_etf_count', String(opts.minEtfCount))
    if (opts.sortBy) sp.set('sort_by', opts.sortBy)
    if (opts.keyword) sp.set('keyword', opts.keyword)
    return req<any>(`/api/analysis/resonance?${sp.toString()}`)
  },

  getPortfolioNames: async (): Promise<Array<{ portfolio_name: string; item_count: number }>> => {
    if (IS_STATIC_MODE) {
      try {
        const raw = localStorage.getItem('etf_portfolios_v1')
        const map = raw ? JSON.parse(raw) : {}
        return Object.keys(map).sort().map((k) => ({ portfolio_name: k, item_count: (map[k] || []).length }))
      } catch {
        return []
      }
    }
    return req<Array<{ portfolio_name: string; item_count: number }>>('/api/portfolio/names')
  },
  getPortfolio: async (portfolioName = 'default') => {
    if (IS_STATIC_MODE) {
      try {
        const raw = localStorage.getItem('etf_portfolios_v1')
        const map = raw ? JSON.parse(raw) : {}
        return (map[portfolioName] || []) as any[]
      } catch {
        return []
      }
    }
    return req<any[]>(`/api/portfolio?portfolio_name=${encodeURIComponent(portfolioName)}`)
  },
  savePortfolio: async (items: PortfolioItemInput[], portfolioName = 'default') => {
    if (IS_STATIC_MODE) {
      const raw = localStorage.getItem('etf_portfolios_v1')
      const map = raw ? JSON.parse(raw) : {}
      map[portfolioName] = items
      localStorage.setItem('etf_portfolios_v1', JSON.stringify(map))
      return { saved: true, portfolio_name: portfolioName, count: items.length }
    }
    return req<any>('/api/portfolio', { method: 'PUT', body: JSON.stringify({ portfolio_name: portfolioName, items }) })
  },
  deletePortfolio: async (portfolioName: string) => {
    if (IS_STATIC_MODE) {
      const raw = localStorage.getItem('etf_portfolios_v1')
      const map = raw ? JSON.parse(raw) : {}
      delete map[portfolioName]
      localStorage.setItem('etf_portfolios_v1', JSON.stringify(map))
      return { deleted: true, portfolio_name: portfolioName }
    }
    return req<any>(`/api/portfolio?portfolio_name=${encodeURIComponent(portfolioName)}`, { method: 'DELETE' })
  },
  runLookthrough: (items: PortfolioItemInput[], displayCurrency: 'TWD' | 'USD' = 'TWD', excludeCash = false) =>
    IS_STATIC_MODE
      ? computeStaticPortfolioLookthrough(items, displayCurrency, excludeCash)
      : req<any>('/api/portfolio/lookthrough', {
          method: 'POST',
          body: JSON.stringify({ items, display_currency: displayCurrency, exclude_cash: excludeCash }),
        }),

  getAlertRules: async (): Promise<AlertRule[]> => (IS_STATIC_MODE ? [] : req<AlertRule[]>('/api/alerts/rules')),
  createAlertRule: (payload: Record<string, any>) => req<AlertRule>('/api/alerts/rules', { method: 'POST', body: JSON.stringify(payload) }),
  updateAlertRule: (id: number, payload: Record<string, any>) => req<AlertRule>(`/api/alerts/rules/${id}`, { method: 'PUT', body: JSON.stringify(payload) }),
  deleteAlertRule: (id: number) => req<any>(`/api/alerts/rules/${id}`, { method: 'DELETE' }),
  getAlertEvents: async (unreadOnly = false): Promise<{ unread_count: number; events: AlertEvent[] }> => {
    if (IS_STATIC_MODE) {
      const r = await fetch(`${STATIC_BASE}alerts.json`)
      return r.json()
    }
    return req<{ unread_count: number; events: AlertEvent[] }>(`/api/alerts/events?unread_only=${unreadOnly}`)
  },
  markAlertRead: (id: number) => req<any>(`/api/alerts/events/${id}/read`, { method: 'POST' }),
  markAllAlertsRead: () => req<any>('/api/alerts/events/read-all', { method: 'POST' }),

  getSettings: async () =>
    IS_STATIC_MODE
      ? { settings: {}, configured_keys: {} }
      : req<{ settings: Record<string, string>; configured_keys: Record<string, boolean> }>('/api/settings'),
  saveSettings: (settings: Record<string, string>) => req<any>('/api/settings', { method: 'PUT', body: JSON.stringify({ settings }) }),
  getWatchlists: async (): Promise<{ version: number; updated_at: string; groups: WatchlistGroup[] }> => {
    if (IS_STATIC_MODE) {
      const saved = localStorage.getItem('etf_watchlists_v1')
      if (saved) {
        try {
          return JSON.parse(saved)
        } catch {
          // fallback to static json
        }
      }
      const r = await fetch(`${STATIC_BASE}watchlists.json`)
      if (r.ok) return r.json()
      return { version: 1, updated_at: '', groups: [] }
    }
    return req<{ version: number; updated_at: string; groups: WatchlistGroup[] }>('/api/watchlists')
  },
  saveWatchlists: async (groups: WatchlistGroup[]) => {
    const payload = { version: 1, updated_at: new Date().toISOString(), groups }
    localStorage.setItem('etf_watchlists_v1', JSON.stringify(payload))
    if (IS_STATIC_MODE) return payload
    return req<{ version: number; updated_at: string; groups: WatchlistGroup[] }>('/api/watchlists', {
      method: 'PUT',
      body: JSON.stringify({ groups }),
    })
  },
  resetWatchlists: async () => {
    localStorage.removeItem('etf_watchlists_v1')
    if (IS_STATIC_MODE) {
      const r = await fetch(`${STATIC_BASE}watchlists.json`)
      if (r.ok) return r.json()
      return { version: 1, updated_at: '', groups: [] }
    }
    return req<{ version: number; updated_at: string; groups: WatchlistGroup[] }>('/api/watchlists/reset', {
      method: 'POST',
    })
  },
  getFx: async () => {
    if (IS_STATIC_MODE) {
      const m = await getManifest()
      return m.fx
    }
    return req<{ pair: string; rate: number; rate_date: string; source: string }>('/api/market/fx')
  },

  etfExportUrl: (etfId: number, format: 'csv' | 'xlsx', fromDate?: string, toDate?: string) => {
    const sp = new URLSearchParams({ format })
    if (fromDate) sp.set('from_date', fromDate)
    if (toDate) sp.set('to_date', toDate)
    return `/api/export/etf/${etfId}?${sp.toString()}`
  },
  exportDiffCsvClient: (diff: EtfDiffResponse) => downloadDiffAsCsv(diff),
  downloadDashboardXlsx: async (items: EtfItem[], noteMap: Map<string, string>, groupName = '全部清單') => {
    if (IS_STATIC_MODE) {
      downloadDashboardXlsxClient(items, noteMap, groupName)
      return
    }
    const payload = {
      group_name: groupName,
      items: items.map((e) => ({ ...e, group_note: noteMap.get(String(e.symbol || '').toUpperCase()) || '' })),
    }
    const res = await fetch('/api/export/dashboard', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    if (!res.ok) throw new Error('匯出 Excel 失敗')
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    const dt = new Date().toISOString().slice(0, 10)
    const safeName = (groupName || '全部清單').replace(/[\\/:*?"<>|\s]+/g, '_')
    a.download = `ETF總覽_${safeName}_${dt}.xlsx`
    a.click()
    URL.revokeObjectURL(url)
  },
  downloadPortfolioXlsx: async (
    items: PortfolioItemInput[],
    displayCurrency: 'TWD' | 'USD',
    excludeCash: boolean,
    portfolioName = 'default',
    lookthroughFallback?: any,
  ) => {
    if (IS_STATIC_MODE) {
      const res = lookthroughFallback || (await computeStaticPortfolioLookthrough(items, displayCurrency, excludeCash))
      downloadPortfolioXlsxClient(res, portfolioName)
      return
    }
    const res = await fetch('/api/export/portfolio', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items, display_currency: displayCurrency, exclude_cash: excludeCash }),
    })
    if (!res.ok) throw new Error('匯出失敗')
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `portfolio_${portfolioName}.xlsx`
    a.click()
    URL.revokeObjectURL(url)
  },

  getChipData: async (params: {
    etfId?: number
    symbol?: string
    start?: string
    end?: string
    force?: boolean
    backfillDays?: number
    token?: string
  }): Promise<ChipPayload> => {
    if (IS_STATIC_MODE) {
      const sym = (params.symbol || '').trim().toUpperCase()
      if (sym) {
        try {
          const r = await fetch(`${STATIC_BASE}chip/${encodeURIComponent(sym)}.json`)
          if (r.ok) return (await r.json()) as ChipPayload
        } catch {
          // ignore
        }
      }
      throw new Error('「成交量籌碼分析」需即時連線本機後端（FinMind 與證交所 TWT72U）。請開啟本機版 http://127.0.0.1:8000 使用完整 7 軌分析與補齊功能。')
    }
    const sp = new URLSearchParams()
    if (params.etfId !== undefined) sp.set('etf_id', String(params.etfId))
    if (params.symbol) sp.set('symbol', params.symbol)
    if (params.start) sp.set('start', params.start)
    if (params.end) sp.set('end', params.end)
    if (params.force) sp.set('force', 'true')
    if (params.backfillDays !== undefined) sp.set('backfill_days', String(params.backfillDays))
    const headers: Record<string, string> = {}
    if (params.token) headers['X-FinMind-Token'] = params.token
    return req<ChipPayload>(`/api/chip/data?${sp.toString()}`, { headers })
  },
  backfillChipData: async (payload: {
    etfId?: number
    symbol?: string
    start?: string
    end?: string
    token?: string
  }): Promise<ChipPayload> => {
    if (IS_STATIC_MODE) throw new Error('靜態版不支援即時補齊官方資料，請於本機版執行。')
    const headers: Record<string, string> = {}
    if (payload.token) headers['X-FinMind-Token'] = payload.token
    return req<ChipPayload>('/api/chip/backfill', {
      method: 'POST',
      headers,
      body: JSON.stringify({
        etf_id: payload.etfId,
        symbol: payload.symbol,
        start: payload.start || '',
        end: payload.end || '',
        token: payload.token || '',
      }),
    })
  },
  exportChipExcel: async (payload: Record<string, any>, token?: string): Promise<Blob> => {
    if (IS_STATIC_MODE) throw new Error('靜態版不支援後端匯出 Excel，請於本機版執行。')
    const headers: Record<string, string> = { 'Content-Type': 'application/json' }
    if (token) headers['X-FinMind-Token'] = token
    const res = await fetch('/api/chip/export-excel', {
      method: 'POST',
      headers,
      body: JSON.stringify({ ...payload, token: token || '' }),
    })
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const j = await res.json()
        detail = j.detail || detail
      } catch {
        // ignore
      }
      throw new Error(detail)
    }
    return res.blob()
  },

  getPerformanceTable: async (params?: {
    scope?: 'default' | 'all' | 'custom'
    symbols?: string[]
    force?: boolean
  }): Promise<PerformanceTableResponse> => {
    if (IS_STATIC_MODE) {
      throw new Error('「ETF 績效比較」需即時連線本機後端（yfinance 還原權息歷史序列）。請開啟本機版 http://127.0.0.1:8000 使用。')
    }
    const sp = new URLSearchParams()
    if (params?.scope) sp.set('scope', params.scope)
    if (params?.symbols && params.symbols.length > 0) sp.set('symbols', params.symbols.join(','))
    if (params?.force) sp.set('force', 'true')
    const qs = sp.toString()
    return req<PerformanceTableResponse>(`/api/performance/table${qs ? `?${qs}` : ''}`)
  },
  getRelativePerformance: async (payload: {
    benchmarks: string[]
    symbols: string[]
    period: '3M' | '6M' | 'YTD' | '1Y' | 'CUSTOM'
    start_date?: string
    end_date?: string
  }): Promise<RelativePerfResponse> => {
    if (IS_STATIC_MODE) {
      throw new Error('「相對績效比較圖」需即時連線本機後端（yfinance 還原權息歷史序列）。請開啟本機版 http://127.0.0.1:8000 使用。')
    }
    return req<RelativePerfResponse>('/api/performance/compare', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },
}
