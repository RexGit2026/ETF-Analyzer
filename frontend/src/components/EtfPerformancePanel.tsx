import React, { useCallback, useEffect, useMemo, useState } from 'react'
import * as XLSX from 'xlsx'
import { Download, FolderCog, Plus, RefreshCw, Search, Trash2, X } from 'lucide-react'
import { api, IS_STATIC_MODE } from '../api/client'
import { EChartBox } from './charts/EChartBox'
import { useTheme } from '../contexts/ThemeContext'
import { formatCompactCurrency, formatPct } from '../utils/format'
import type { EtfItem, PerformanceRow, RelativePerfResponse, WatchlistGroup } from '../types'

type PerfSortCol =
  | 'symbol'
  | 'name'
  | 'issuer'
  | 'latest_aum_native'
  | 'r_1m'
  | 'r_3m'
  | 'r_6m'
  | 'r_ytd'
  | 'r_1y'
  | 'r_2y'
  | 'r_3y'
  | 'r_5y'

type ComparePeriod = '3M' | '6M' | 'YTD' | '1Y' | 'CUSTOM'

const BENCHMARK_DEFS = [
  { code: 'TAIEX', label: '台指 (TAIEX)', color: '#64748b' },
  { code: 'SOX', label: 'SOX (費半)', color: '#a855f7' },
  { code: 'NASDAQ', label: 'NASDAQ', color: '#06b6d4' },
  { code: 'SP500', label: 'S&P500', color: '#f59e0b' },
  { code: 'DJI', label: 'Dow Jones', color: '#10b981' },
] as const

const ETF_LINE_COLORS = [
  '#2563eb',
  '#ef4444',
  '#0ea5e9',
  '#ec4899',
  '#14b8a6',
  '#f97316',
  '#8b5cf6',
  '#84cc16',
  '#e11d48',
  '#6366f1',
]

function isoToday(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function shiftMonthsIso(endIso: string, months: number): string {
  const d = new Date(`${endIso}T00:00:00`)
  d.setMonth(d.getMonth() - months)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export function EtfPerformancePanel({
  etfs,
  groups,
  fxRate = 32,
  onOpenGroupManager,
}: {
  etfs: EtfItem[]
  groups: WatchlistGroup[]
  fxRate?: number
  onOpenGroupManager: () => void
}) {
  const { theme, deltaTextClass } = useTheme()
  const isDark = theme === 'dark'

  // Performance Table state
  const [tableLoading, setTableLoading] = useState(false)
  const [tableError, setTableError] = useState('')
  const [rows, setRows] = useState<PerformanceRow[]>([])
  const [cachedCount, setCachedCount] = useState(0)
  const [totalActiveCount, setTotalActiveCount] = useState(0)

  const [groupFilterId, setGroupFilterId] = useState<string>('ALL')
  const [marketFilter, setMarketFilter] = useState<'ALL' | 'TW' | 'US'>('ALL')
  const [classFilter, setClassFilter] = useState<'ALL' | 'EQUITY' | 'BOND'>('ALL')
  const [issuerFilter, setIssuerFilter] = useState<string>('ALL')
  const [onlyWithData, setOnlyWithData] = useState(false)
  const [search, setSearch] = useState('')
  const [sortBy, setSortBy] = useState<PerfSortCol>('r_1y')
  const [sortDesc, setSortDesc] = useState(true)

  // Relative Comparison Chart state
  const [selectedBenchmarks, setSelectedBenchmarks] = useState<string[]>(['TAIEX', 'SP500'])
  const [selectedSymbols, setSelectedSymbols] = useState<string[]>([])
  const [comparePeriod, setComparePeriod] = useState<ComparePeriod>('1Y')
  const [customStart, setCustomStart] = useState<string>(() => shiftMonthsIso(isoToday(), 12))
  const [customEnd, setCustomEnd] = useState<string>(() => isoToday())
  const [fundSearch, setFundSearch] = useState('')
  const [showFundDrop, setShowFundDrop] = useState(false)
  const [compareLoading, setCompareLoading] = useState(false)
  const [compareError, setCompareError] = useState('')
  const [compareRes, setCompareRes] = useState<RelativePerfResponse | null>(null)
  const [legendSelected, setLegendSelected] = useState<Record<string, boolean>>({})

  const handleLegendSelectChanged = useCallback((selected: Record<string, boolean>) => {
    setLegendSelected((prev) => ({ ...prev, ...selected }))
  }, [])

  const loadTable = async (scope: 'default' | 'all' = 'default', force = false) => {
    setTableLoading(true)
    setTableError('')
    try {
      const res = await api.getPerformanceTable({ scope, force })
      setRows(res.rows || [])
      setCachedCount(res.cached_count || 0)
      setTotalActiveCount(res.total_active_count || (res.rows || []).length)
    } catch (err: any) {
      setTableError(err.message || '載入績效比較表失敗')
    } finally {
      setTableLoading(false)
    }
  }

  useEffect(() => {
    loadTable('default', false)
  }, [])

  // Initialize default ETFs in the comparison chart
  useEffect(() => {
    if (selectedSymbols.length > 0 || etfs.length === 0) return
    const defaults = ['0050', '00878', 'QQQ'].filter((s) =>
      etfs.some((e) => e.symbol.toUpperCase() === s),
    )
    setSelectedSymbols(defaults.length > 0 ? defaults : etfs.slice(0, 3).map((e) => e.symbol))
  }, [etfs.length])

  const loadCompare = async (
    bmList = selectedBenchmarks,
    symList = selectedSymbols,
    period = comparePeriod,
    sDate = customStart,
    eDate = customEnd,
  ) => {
    if (bmList.length === 0 && symList.length === 0) {
      setCompareRes(null)
      return
    }
    setCompareLoading(true)
    setCompareError('')
    try {
      const res = await api.getRelativePerformance({
        benchmarks: bmList,
        symbols: symList,
        period,
        start_date: period === 'CUSTOM' ? sDate : undefined,
        end_date: period === 'CUSTOM' ? eDate : undefined,
      })
      setCompareRes(res)
    } catch (err: any) {
      setCompareError(err.message || '載入相對績效圖失敗')
    } finally {
      setCompareLoading(false)
    }
  }

  useEffect(() => {
    if (comparePeriod !== 'CUSTOM' && (selectedBenchmarks.length > 0 || selectedSymbols.length > 0)) {
      loadCompare(selectedBenchmarks, selectedSymbols, comparePeriod)
    }
  }, [selectedBenchmarks, selectedSymbols, comparePeriod])

  const issuers = useMemo(() => {
    const s = new Set<string>()
    for (const r of rows) {
      if (r.issuer) s.add(r.issuer)
    }
    return Array.from(s).sort((a, b) => a.localeCompare(b))
  }, [rows])

  const activeGroup = useMemo(
    () => (groupFilterId === 'ALL' ? null : groups.find((g) => g.id === groupFilterId) || null),
    [groups, groupFilterId],
  )

  const filteredSortedRows = useMemo(() => {
    const q = search.trim().toLowerCase()
    const gSet = activeGroup ? new Set(activeGroup.items.map((i) => i.symbol.toUpperCase())) : null
    const list = rows.filter((r) => {
      if (gSet && !gSet.has(r.symbol.toUpperCase())) return false
      if (marketFilter !== 'ALL' && r.market !== marketFilter) return false
      if (classFilter !== 'ALL' && r.asset_class !== classFilter) return false
      if (issuerFilter !== 'ALL' && r.issuer !== issuerFilter) return false
      if (onlyWithData && !r.has_data) return false
      if (q && !`${r.symbol} ${r.name} ${r.issuer}`.toLowerCase().includes(q)) return false
      return true
    })
    const isStr = sortBy === 'symbol' || sortBy === 'name' || sortBy === 'issuer'
    const getSortVal = (r: PerformanceRow) => {
      if (sortBy === 'latest_aum_native') {
        if (r.latest_aum_native === null || r.latest_aum_native === undefined) return null
        return r.market === 'US' ? r.latest_aum_native * fxRate : r.latest_aum_native
      }
      return r[sortBy]
    }
    return [...list].sort((a, b) => {
      const av = getSortVal(a)
      const bv = getSortVal(b)
      const aNull = av === null || av === undefined || av === '' || (typeof av === 'number' && !Number.isFinite(av))
      const bNull = bv === null || bv === undefined || bv === '' || (typeof bv === 'number' && !Number.isFinite(bv))
      if (aNull && bNull) return 0
      if (aNull) return 1
      if (bNull) return -1
      const cmp = isStr
        ? String(av).localeCompare(String(bv), undefined, { numeric: true })
        : Number(av) - Number(bv)
      return sortDesc ? -cmp : cmp
    })
  }, [rows, activeGroup, marketFilter, classFilter, issuerFilter, onlyWithData, search, sortBy, sortDesc, fxRate])

  const toggleSort = (col: PerfSortCol) => {
    if (sortBy === col) {
      setSortDesc((d) => !d)
    } else {
      setSortBy(col)
      setSortDesc(col === 'symbol' || col === 'name' || col === 'issuer' ? false : true)
    }
  }

  const renderSortIcon = (col: PerfSortCol) => {
    if (sortBy !== col) return <span className="ml-1 text-slate-400/60">↕</span>
    return <span className="ml-1 text-blue-500">{sortDesc ? '↓' : '↑'}</span>
  }

  const toggleBenchmark = (code: string) => {
    setSelectedBenchmarks((prev) =>
      prev.includes(code) ? prev.filter((x) => x !== code) : [...prev, code],
    )
  }

  const toggleSymbol = (sym: string) => {
    const up = sym.toUpperCase()
    setSelectedSymbols((prev) =>
      prev.some((x) => x.toUpperCase() === up)
        ? prev.filter((x) => x.toUpperCase() !== up)
        : [...prev, up],
    )
  }

  const addGroupToChart = (gid: string) => {
    const g = groups.find((x) => x.id === gid)
    if (!g) return
    const syms = g.items.map((it) => it.symbol.toUpperCase()).slice(0, 10)
    setSelectedSymbols(Array.from(new Set(syms)))
  }

  const fundCandidates = useMemo(() => {
    const q = fundSearch.trim().toLowerCase()
    const chosen = new Set(selectedSymbols.map((s) => s.toUpperCase()))
    return etfs
      .filter((e) => !chosen.has(e.symbol.toUpperCase()))
      .filter((e) => !q || `${e.symbol} ${e.name} ${e.issuer}`.toLowerCase().includes(q))
      .slice(0, 30)
  }, [etfs, fundSearch, selectedSymbols])

  const exportPerfExcel = () => {
    if (!filteredSortedRows.length) return
    const data = filteredSortedRows.map((r) => ({
      代號: r.symbol,
      名稱: r.name,
      發行商: r.issuer,
      規模: r.latest_aum_native != null ? formatCompactCurrency(r.latest_aum_native, r.market === 'US' ? 'USD' : 'TWD') : '',
      市場: r.market,
      類型: r.asset_class === 'BOND' ? '債券' : '股票',
      '1M (%)': r.r_1m ?? '',
      '3M (%)': r.r_3m ?? '',
      '6M (%)': r.r_6m ?? '',
      'YTD (%)': r.r_ytd ?? '',
      '1Y (%)': r.r_1y ?? '',
      '2Y (%)': r.r_2y ?? '',
      '3Y (%)': r.r_3y ?? '',
      '5Y (%)': r.r_5y ?? '',
      最新收盤價: r.latest_close ?? '',
      資料日期: r.latest_date ?? '',
    }))
    const ws = XLSX.utils.json_to_sheet(data)
    const wb = XLSX.utils.book_new()
    XLSX.utils.book_append_sheet(wb, ws, 'ETF績效比較')
    const dt = isoToday().replace(/-/g, '')
    XLSX.writeFile(wb, `ETF績效比較_${dt}.xlsx`)
  }

  const chartOption = useMemo(() => {
    if (!compareRes || !compareRes.dates.length || !compareRes.series.length) return {}
    let etfColorIdx = 0
    const series = compareRes.series.map((s) => {
      const bmDef = BENCHMARK_DEFS.find((b) => b.code === s.code)
      const isBm = s.kind === 'benchmark'
      const color = isBm
        ? (bmDef?.color || '#64748b')
        : ETF_LINE_COLORS[etfColorIdx++ % ETF_LINE_COLORS.length]
      return {
        name: s.name,
        type: 'line' as const,
        data: s.values,
        showSymbol: false,
        connectNulls: true,
        lineStyle: {
          width: isBm ? 2 : 2.3,
          type: isBm ? ('dashed' as const) : ('solid' as const),
          color,
        },
        itemStyle: { color },
        markLine:
          s === compareRes.series[0]
            ? {
                symbol: 'none',
                silent: true,
                lineStyle: { color: isDark ? '#475569' : '#94a3b8', type: 'dotted' as const, width: 1.2 },
                data: [{ yAxis: 0 }],
                label: { show: false },
              }
            : undefined,
      }
    })

    const selectedMap: Record<string, boolean> = {}
    for (const s of compareRes.series) {
      selectedMap[s.name] = legendSelected[s.name] !== undefined ? legendSelected[s.name] : true
    }

    return {
      tooltip: {
        trigger: 'axis' as const,
        textStyle: { fontSize: 11.5 },
        formatter: (params: any) => {
          if (!Array.isArray(params) || !params.length) return ''
          const dt = params[0].axisValue
          const sorted = [...params]
            .filter((p) => p.value !== null && p.value !== undefined && Number.isFinite(Number(p.value)))
            .sort((a, b) => Number(b.value) - Number(a.value))
          const lines = sorted.map((p) => {
            const v = Number(p.value)
            const c = v > 0 ? '#ef4444' : v < 0 ? '#16a34a' : isDark ? '#cbd5e1' : '#334155'
            return `<div style="display:flex;justify-content:space-between;gap:16px;line-height:1.5;">
              <span>${p.marker}${p.seriesName}</span>
              <strong style="color:${c};">${v > 0 ? '+' : ''}${v.toFixed(2)}%</strong>
            </div>`
          })
          return `<div style="font-size:11.5px;"><div style="font-weight:700;margin-bottom:3px;">${dt}</div>${lines.join('')}</div>`
        },
      },
      legend: {
        top: 2,
        type: 'scroll' as const,
        selected: selectedMap,
        textStyle: { fontSize: 11.5, color: isDark ? '#cbd5e1' : '#334155' },
      },
      grid: { left: 58, right: 24, top: 44, bottom: 56 },
      xAxis: {
        type: 'category' as const,
        data: compareRes.dates,
        boundaryGap: false,
        axisLabel: { fontSize: 11, color: isDark ? '#94a3b8' : '#475569' },
      },
      yAxis: {
        type: 'value' as const,
        axisLabel: {
          fontSize: 11,
          color: isDark ? '#94a3b8' : '#475569',
          formatter: (v: number) => `${v > 0 ? '+' : ''}${v.toFixed(0)}%`,
        },
        splitLine: { lineStyle: { color: isDark ? 'rgba(148,163,184,0.12)' : '#f1f5f9' } },
      },
      dataZoom: [
        { type: 'inside' as const, xAxisIndex: 0 },
        { type: 'slider' as const, xAxisIndex: 0, height: 22, bottom: 8 },
      ],
      series,
    }
  }, [compareRes, isDark, legendSelected])

  const etfNameMap = useMemo(() => {
    const m = new Map<string, string>()
    for (const e of etfs) m.set(e.symbol.toUpperCase(), e.name)
    return m
  }, [etfs])

  const retCell = (v: number | null) => {
    if (v === null || v === undefined || !Number.isFinite(v)) {
      return <td className="px-2.5 py-2 text-right text-slate-400 tabular-nums">—</td>
    }
    return (
      <td className={`px-2.5 py-2 text-right tabular-nums font-medium ${deltaTextClass(v)}`}>
        {formatPct(v, 2, true)}
      </td>
    )
  }

  return (
    <div className="space-y-5">
      {/* 1) ETF Performance Comparison Table */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold">1. ETF 績效比較表（還原權息總報酬）</h2>
            <p className="text-xs text-slate-500">
              勾選左側核取方塊可直接加入下方「相對績效比較圖」；點擊欄位標題即可排序（已載入 <b>{cachedCount}</b> / {totalActiveCount} 檔）
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {!IS_STATIC_MODE && (
              <>
                <button
                  onClick={() => loadTable('all', false)}
                  disabled={tableLoading}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-blue-500/40 bg-blue-500/10 text-blue-600 dark:text-blue-300 font-medium hover:bg-blue-500/20 disabled:opacity-50"
                >
                  {tableLoading && <RefreshCw size={12} className="animate-spin" />}
                  載入全市場 ({totalActiveCount || etfs.length} 檔)
                </button>
                <button
                  onClick={() => loadTable('default', true)}
                  disabled={tableLoading}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-50"
                >
                  <RefreshCw size={12} className={tableLoading ? 'animate-spin' : ''} /> 重抓更新
                </button>
              </>
            )}
            <button
              onClick={exportPerfExcel}
              disabled={!filteredSortedRows.length}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-medium disabled:opacity-50"
            >
              <Download size={12} /> 匯出 Excel
            </button>
          </div>
        </div>

        {/* Filters */}
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <button
            onClick={() => setGroupFilterId('ALL')}
            className={`px-2.5 py-1 rounded-full border ${groupFilterId === 'ALL' ? 'bg-slate-800 dark:bg-slate-200 text-white dark:text-slate-900 border-transparent font-semibold' : 'border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300'}`}
          >
            全部群組
          </button>
          {groups.map((g) => (
            <button
              key={g.id}
              onClick={() => setGroupFilterId(g.id)}
              className={`px-2.5 py-1 rounded-full border ${groupFilterId === g.id ? 'bg-sky-600 text-white border-sky-600 font-semibold' : 'border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300'}`}
            >
              {g.name}
            </button>
          ))}
          <button
            onClick={onOpenGroupManager}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-sky-500/40 bg-sky-500/10 text-sky-600 dark:text-sky-300 hover:bg-sky-500/20 font-medium ml-auto"
          >
            <FolderCog size={12} /> 管理群組
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div className="relative flex-1 min-w-[200px] max-w-xs">
            <Search size={13} className="absolute left-2.5 top-2 text-slate-400" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜尋代號、名稱或發行商..."
              className="w-full pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950"
            />
          </div>
          {(['ALL', 'TW', 'US'] as const).map((m) => (
            <button
              key={m}
              onClick={() => setMarketFilter(m)}
              className={`px-2.5 py-1.5 rounded-lg font-medium ${marketFilter === m ? 'bg-blue-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'}`}
            >
              {m === 'ALL' ? '全部市場' : m}
            </button>
          ))}
          {(['ALL', 'EQUITY', 'BOND'] as const).map((c) => (
            <button
              key={c}
              onClick={() => setClassFilter(c)}
              className={`px-2.5 py-1.5 rounded-lg font-medium ${classFilter === c ? 'bg-indigo-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'}`}
            >
              {c === 'ALL' ? '全部類型' : c === 'EQUITY' ? '股票' : '債券'}
            </button>
          ))}
          <select
            value={issuerFilter}
            onChange={(e) => setIssuerFilter(e.target.value)}
            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5"
          >
            <option value="ALL">全部發行商</option>
            {issuers.map((iss) => (
              <option key={iss} value={iss}>{iss}</option>
            ))}
          </select>
          <label className="inline-flex items-center gap-1 cursor-pointer text-slate-600 dark:text-slate-300">
            <input type="checkbox" checked={onlyWithData} onChange={(e) => setOnlyWithData(e.target.checked)} className="rounded" />
            僅顯示已載入
          </label>
          <span className="text-slate-400 ml-auto">顯示 {filteredSortedRows.length} 檔</span>
        </div>

        {tableError && (
          <div className="rounded-lg bg-rose-500/15 text-rose-500 px-3 py-2 text-xs">{tableError}</div>
        )}

        <div className="overflow-auto max-h-[440px] rounded-lg border border-slate-200 dark:border-slate-800">
          <table className="w-full text-xs">
            <thead className="sticky top-0 z-10 bg-slate-100 dark:bg-slate-900 text-slate-500 dark:text-slate-400">
              <tr>
                <th className="px-2.5 py-2.5 text-center w-10">比較</th>
                <th className="text-left px-2.5 py-2.5 cursor-pointer select-none hover:text-blue-500 whitespace-nowrap" onClick={() => toggleSort('symbol')}>
                  代號{renderSortIcon('symbol')}
                </th>
                <th className="text-left px-2.5 py-2.5 cursor-pointer select-none hover:text-blue-500 whitespace-nowrap" onClick={() => toggleSort('name')}>
                  名稱{renderSortIcon('name')}
                </th>
                <th className="text-left px-2.5 py-2.5 cursor-pointer select-none hover:text-blue-500 whitespace-nowrap" onClick={() => toggleSort('issuer')}>
                  發行商{renderSortIcon('issuer')}
                </th>
                <th className="text-right px-2.5 py-2.5 cursor-pointer select-none hover:text-blue-500 whitespace-nowrap" onClick={() => toggleSort('latest_aum_native')}>
                  規模{renderSortIcon('latest_aum_native')}
                </th>
                {([
                  ['r_1m', '1M'],
                  ['r_3m', '3M'],
                  ['r_6m', '6M'],
                  ['r_ytd', 'YTD'],
                  ['r_1y', '1Y'],
                  ['r_2y', '2Y'],
                  ['r_3y', '3Y'],
                  ['r_5y', '5Y'],
                ] as Array<[PerfSortCol, string]>).map(([k, lbl]) => (
                  <th key={k} className="text-right px-2.5 py-2.5 cursor-pointer select-none hover:text-blue-500 whitespace-nowrap" onClick={() => toggleSort(k)}>
                    {lbl}{renderSortIcon(k)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {filteredSortedRows.map((r) => {
                const checked = selectedSymbols.some((s) => s.toUpperCase() === r.symbol.toUpperCase())
                return (
                  <tr key={r.etf_id} className={`hover:bg-slate-50 dark:hover:bg-slate-900/50 ${checked ? 'bg-blue-500/5' : ''}`}>
                    <td className="px-2.5 py-2 text-center">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleSymbol(r.symbol)}
                        className="rounded cursor-pointer"
                        title={`加入／移除「${r.symbol}」相對績效比較圖`}
                      />
                    </td>
                    <td className="px-2.5 py-2 font-semibold tabular-nums whitespace-nowrap">
                      <span className="text-blue-600 dark:text-blue-400">{r.symbol}</span>
                      <span className={`ml-1 px-1 rounded text-[10px] ${r.market === 'TW' ? 'bg-sky-500/15 text-sky-600 dark:text-sky-300' : 'bg-indigo-500/15 text-indigo-500 dark:text-indigo-300'}`}>
                        {r.market}
                      </span>
                    </td>
                    <td className="px-2.5 py-2 whitespace-nowrap max-w-[200px] truncate" title={r.name}>{r.name}</td>
                    <td className="px-2.5 py-2 text-slate-500 whitespace-nowrap">{r.issuer || '—'}</td>
                    <td className="px-2.5 py-2 text-right tabular-nums whitespace-nowrap">
                      {r.latest_aum_native != null
                        ? formatCompactCurrency(r.latest_aum_native, r.market === 'US' ? 'USD' : 'TWD')
                        : '—'}
                    </td>
                    {retCell(r.r_1m)}
                    {retCell(r.r_3m)}
                    {retCell(r.r_6m)}
                    {retCell(r.r_ytd)}
                    {retCell(r.r_1y)}
                    {retCell(r.r_2y)}
                    {retCell(r.r_3y)}
                    {retCell(r.r_5y)}
                  </tr>
                )
              })}
              {filteredSortedRows.length === 0 && (
                <tr>
                  <td colSpan={13} className="text-center py-8 text-slate-400">
                    {tableLoading ? '正在下載還原權息歷史序列，請稍候...' : '無符合篩選條件的 ETF'}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* 2) Relative Performance Comparison Chart */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4 space-y-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold">2. 相對績效比較圖（起點歸零 %，虛線為參考指數）</h2>
            <p className="text-xs text-slate-500">
              跨市場假日自動向前填補對齊，所有標的於選定起點重設為 0.00% 方便直觀比較累積報酬
            </p>
          </div>
          {/* Period selector */}
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-slate-500">期間：</span>
            {([
              ['3M', '3M'],
              ['6M', '6M'],
              ['YTD', 'YTD'],
              ['1Y', '1Y'],
              ['CUSTOM', '自行設定'],
            ] as Array<[ComparePeriod, string]>).map(([k, lbl]) => (
              <button
                key={k}
                onClick={() => setComparePeriod(k)}
                className={`px-2.5 py-1 rounded-lg font-semibold transition ${
                  comparePeriod === k
                    ? 'bg-amber-500 text-slate-950'
                    : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'
                }`}
              >
                {lbl}
              </button>
            ))}
            {comparePeriod === 'CUSTOM' && (
              <div className="inline-flex items-center gap-1 ml-1">
                <input
                  type="date"
                  value={customStart}
                  onChange={(e) => setCustomStart(e.target.value)}
                  className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1 text-xs tabular-nums"
                />
                <span className="text-slate-400">~</span>
                <input
                  type="date"
                  value={customEnd}
                  onChange={(e) => setCustomEnd(e.target.value)}
                  className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1 text-xs tabular-nums"
                />
                <button
                  onClick={() => loadCompare(selectedBenchmarks, selectedSymbols, 'CUSTOM', customStart, customEnd)}
                  className="px-2.5 py-1 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium"
                >
                  套用
                </button>
              </div>
            )}
          </div>
        </div>

        {/* Benchmark group */}
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-slate-500 font-medium w-14">參考組：</span>
          {BENCHMARK_DEFS.map((b) => {
            const active = selectedBenchmarks.includes(b.code)
            return (
              <button
                key={b.code}
                onClick={() => toggleBenchmark(b.code)}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border font-medium transition ${
                  active
                    ? 'border-transparent text-white shadow-sm'
                    : 'border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                }`}
                style={active ? { backgroundColor: b.color } : undefined}
              >
                <span
                  className="inline-block w-3 h-0 border-t-2 border-dashed"
                  style={{ borderColor: active ? '#ffffff' : b.color }}
                />
                {b.label}
              </button>
            )
          })}
        </div>

        {/* Fund group */}
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-slate-500 font-medium w-14">基金組：</span>
          <div className="flex flex-wrap items-center gap-1.5 flex-1 min-w-0">
            {selectedSymbols.map((sym, idx) => (
              <span
                key={sym}
                className="inline-flex items-center gap-1 pl-2.5 pr-1.5 py-0.5 rounded-full text-white text-xs font-medium"
                style={{ backgroundColor: ETF_LINE_COLORS[idx % ETF_LINE_COLORS.length] }}
              >
                {sym} {etfNameMap.get(sym.toUpperCase()) ? `· ${etfNameMap.get(sym.toUpperCase())}` : ''}
                <button onClick={() => toggleSymbol(sym)} className="hover:bg-black/20 rounded-full p-0.5">
                  <X size={11} />
                </button>
              </span>
            ))}

            <div className="relative">
              <div className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950">
                <Plus size={12} className="text-slate-400" />
                <input
                  value={fundSearch}
                  onFocus={() => setShowFundDrop(true)}
                  onBlur={() => setTimeout(() => setShowFundDrop(false), 180)}
                  onChange={(e) => { setFundSearch(e.target.value); setShowFundDrop(true) }}
                  placeholder="搜尋新增基金..."
                  className="w-32 bg-transparent text-xs outline-none"
                />
              </div>
              {showFundDrop && fundCandidates.length > 0 && (
                <div className="absolute left-0 top-full mt-1 w-64 max-h-56 overflow-y-auto rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl z-30">
                  {fundCandidates.map((e) => (
                    <button
                      key={e.id}
                      onMouseDown={(ev) => {
                        ev.preventDefault()
                        toggleSymbol(e.symbol)
                        setFundSearch('')
                        setShowFundDrop(false)
                      }}
                      className="w-full px-3 py-1.5 text-left text-xs hover:bg-blue-500/10 flex items-center justify-between gap-2"
                    >
                      <span className="truncate">
                        <strong className="text-blue-600 dark:text-blue-400">{e.symbol}</strong> {e.name}
                      </span>
                      <span className="text-[10px] text-slate-400 shrink-0">{e.market}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <select
              value=""
              onChange={(e) => {
                if (e.target.value) addGroupToChart(e.target.value)
              }}
              className="rounded-lg border border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300 px-2 py-1 text-xs font-medium"
            >
              <option value="">帶入群組...</option>
              {groups.map((g) => (
                <option key={g.id} value={g.id}>{g.name} ({g.items.length})</option>
              ))}
            </select>

            {selectedSymbols.length > 0 && (
              <button
                onClick={() => setSelectedSymbols([])}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-300 dark:border-slate-700 text-slate-500 hover:text-rose-500"
              >
                <Trash2 size={12} /> 清空
              </button>
            )}
          </div>
        </div>

        {compareLoading && (
          <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 px-3 py-2 text-xs text-blue-600 dark:text-blue-300 flex items-center gap-2">
            <RefreshCw size={13} className="animate-spin" /> 正在計算相對績效曲線與風險指標...
          </div>
        )}
        {compareError && (
          <div className="rounded-lg bg-rose-500/15 text-rose-500 px-3 py-2 text-xs">{compareError}</div>
        )}

        {compareRes && compareRes.series.length > 0 ? (
          <>
            <EChartBox option={chartOption} height={420} onLegendSelectChanged={handleLegendSelectChanged} />

            <div className="overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-800">
              <table className="w-full text-xs">
                <thead className="bg-slate-50 dark:bg-slate-900 text-slate-500">
                  <tr>
                    <th className="text-left px-3 py-2">標的</th>
                    <th className="text-center px-3 py-2">類型</th>
                    <th className="text-center px-3 py-2">實際起訖區間</th>
                    <th className="text-right px-3 py-2">期間累積報酬%</th>
                    <th className="text-right px-3 py-2">最大回撤 MDD%</th>
                    <th className="text-right px-3 py-2">年化波動率%</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                  {compareRes.series.map((s) => (
                    <tr key={s.code}>
                      <td className="px-3 py-2 font-medium">{s.name}</td>
                      <td className="px-3 py-2 text-center">
                        <span className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${s.kind === 'benchmark' ? 'bg-slate-500/15 text-slate-600 dark:text-slate-300' : 'bg-blue-500/15 text-blue-600 dark:text-blue-300'}`}>
                          {s.kind === 'benchmark' ? '參考指數' : 'ETF'}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-center text-slate-500 tabular-nums">{s.start_date} ~ {s.end_date}</td>
                      <td className={`px-3 py-2 text-right tabular-nums font-bold ${deltaTextClass(s.total_return_pct)}`}>
                        {formatPct(s.total_return_pct, 2, true)}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums text-emerald-600 dark:text-emerald-400">
                        {formatPct(s.max_drawdown_pct, 2, false)}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                        {s.volatility_pct != null ? `${s.volatility_pct.toFixed(2)}%` : '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          !compareLoading && !compareError && (
            <div className="py-12 text-center text-xs text-slate-400">
              請至少選擇一項參考指數或 ETF 基金以繪製相對績效比較圖
            </div>
          )
        )}
      </section>
    </div>
  )
}
