import React, { useEffect, useMemo, useState } from 'react'
import { Download, DownloadCloud, RefreshCw, Search, X } from 'lucide-react'
import { api, IS_STATIC_MODE } from '../api/client'
import { StatCard } from '../components/StatCard'
import { ChangeBadge } from '../components/ChangeBadge'
import { AumCumulativeChart, AumWaterfallChart } from '../components/charts/AumCharts'
import { ConcentrationTrendChart, HoldingHistoryChart, SimpleBarChart, SimplePieChart } from '../components/charts/AnalysisCharts'
import { ChipAnalysisPanel } from '../components/ChipAnalysisPanel'
import { useTheme } from '../contexts/ThemeContext'
import { formatCompactCurrency, formatCompactQty, formatNumber, formatPct } from '../utils/format'
import type { AumAttributionResponse, DiffItem, EtfDiffResponse, EtfItem } from '../types'

type DetailTab = 'holdings' | 'region' | 'sector' | 'class_maturity' | 'asset_summary' | 'aum' | 'chip'

const QUICK_DAYS = [1, 2, 3, 5, 10, 30]

const XQ_STATUS_LABELS: Record<string, string> = {
  NEW: '新增持有',
  REMOVED: '出清',
  INCREASED: '加碼',
  DECREASED: '減碼',
  ACTIVE_INCREASED: '加碼',
  ACTIVE_DECREASED: '減碼',
  FLOW_DRIVEN: '持平',
  PRICE_DRIFT_ONLY: '持平',
  UNCHANGED: '持平',
  SNAPSHOT: '快照',
}

function getXqStatusBucket(item: DiffItem): 'NEW' | 'REMOVED' | 'INCREASED' | 'DECREASED' | 'FLAT' {
  if (item.status === 'NEW') return 'NEW'
  if (item.status === 'REMOVED') return 'REMOVED'
  if (item.delta_qty !== null && Math.abs(item.delta_qty) >= 1) {
    return item.delta_qty > 0 ? 'INCREASED' : 'DECREASED'
  }
  return 'FLAT'
}

export function EtfDetailPage({
  etfs,
  selectedEtfId,
  onSelectEtf,
  onRefresh,
}: {
  etfs: EtfItem[]
  selectedEtfId: number | null
  onSelectEtf: (id: number) => void
  onRefresh: () => void
}) {
  const { deltaTextClass, upBg, downBg } = useTheme()
  const etfId = selectedEtfId || etfs[0]?.id || null
  const [activeTab, setActiveTab] = useState<DetailTab>('holdings')
  const [diff, setDiff] = useState<EtfDiffResponse | null>(null)
  const [attr, setAttr] = useState<AumAttributionResponse | null>(null)
  const [brk, setBrk] = useState<any>(null)
  const [fromDate, setFromDate] = useState<string>('')
  const [toDate, setToDate] = useState<string>('')
  const [activeQuick, setActiveQuick] = useState<number | null>(1)
  const [excludeCash, setExcludeCash] = useState(false)
  const [showThreeFactor, setShowThreeFactor] = useState(false)
  const [statusFilter, setStatusFilter] = useState('ALL')
  const [search, setSearch] = useState('')
  const [sortBy, setSortBy] = useState<'weight_to' | 'qty_to' | 'delta_weight_pct' | 'delta_qty' | 'est_flow_native'>('weight_to')
  const [sortDesc, setSortDesc] = useState(true)
  const [historyModal, setHistoryModal] = useState<{ item: DiffItem; series: any[] } | null>(null)
  const [loading, setLoading] = useState(false)
  const [busyMsg, setBusyMsg] = useState('')

  const loadData = async (fDt?: string, tDt?: string) => {
    if (!etfId) return
    setLoading(true)
    try {
      const [d, a, b] = await Promise.all([
        api.getDiff(etfId, { from_date: fDt || undefined, to_date: tDt || undefined, exclude_cash: excludeCash }),
        api.getAumAttribution(etfId, { from_date: fDt || undefined, to_date: tDt || undefined }),
        api.getBreakdown(etfId, tDt || undefined, fDt || undefined),
      ])
      setDiff(d)
      setAttr(a)
      setBrk(b)
      setFromDate(d.from_date || '')
      setToDate(d.to_date || '')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    setFromDate('')
    setToDate('')
    setActiveQuick(1)
    setStatusFilter('ALL')
    loadData()
  }, [etfId, excludeCash])

  const applyQuickRange = (days: number) => {
    if (!diff || diff.available_dates.length === 0) return
    const avail = diff.available_dates // descending order
    const targetTo = toDate && avail.includes(toDate) ? toDate : avail[0]
    const toIdx = avail.indexOf(targetTo)
    const older = avail.slice(toIdx + 1)
    if (older.length === 0) {
      setActiveQuick(days)
      return
    }
    // Use exact N-th prior trading snapshot when available; else closest date <= targetTo - N days
    let chosenFrom = older[Math.min(days - 1, older.length - 1)]
    if (days >= 10) {
      const cutoff = new Date(targetTo).getTime() - days * 86400000
      const closest = older.find((d) => new Date(d).getTime() <= cutoff)
      chosenFrom = closest || older[older.length - 1]
    }
    setActiveQuick(days)
    setFromDate(chosenFrom)
    loadData(chosenFrom, targetTo)
  }

  const xqCounts = useMemo(() => {
    const c = { all: 0, inc: 0, dec: 0, newE: 0, rem: 0, flat: 0 }
    if (!diff) return c
    for (const it of diff.items) {
      c.all++
      const bk = getXqStatusBucket(it)
      if (bk === 'NEW') c.newE++
      else if (bk === 'REMOVED') c.rem++
      else if (bk === 'INCREASED') c.inc++
      else if (bk === 'DECREASED') c.dec++
      else c.flat++
    }
    return c
  }, [diff])

  const filteredItems = useMemo(() => {
    if (!diff) return []
    const q = search.trim().toLowerCase()
    const list = diff.items.filter((item) => {
      if (statusFilter !== 'ALL') {
        if (showThreeFactor) {
          if (statusFilter === 'INCREASED' && !['INCREASED', 'ACTIVE_INCREASED'].includes(item.status)) return false
          else if (statusFilter === 'DECREASED' && !['DECREASED', 'ACTIVE_DECREASED'].includes(item.status)) return false
          else if (!['INCREASED', 'DECREASED'].includes(statusFilter) && item.status !== statusFilter) return false
        } else {
          if (getXqStatusBucket(item) !== statusFilter) return false
        }
      }
      if (q) {
        const hay = `${item.ticker || ''} ${item.name} ${item.isin_or_cusip || ''} ${item.sector || ''}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
    list.sort((a, b) => {
      const av = (a[sortBy] ?? -Infinity) as number
      const bv = (b[sortBy] ?? -Infinity) as number
      return sortDesc ? bv - av : av - bv
    })
    return list
  }, [diff, statusFilter, showThreeFactor, search, sortBy, sortDesc])

  const toggleSort = (col: typeof sortBy) => {
    if (sortBy === col) setSortDesc(!sortDesc)
    else { setSortBy(col); setSortDesc(true) }
  }

  const openHistory = async (item: DiffItem) => {
    if (!etfId) return
    const res = await api.getHoldingHistory(etfId, item.constituent_key)
    setHistoryModal({ item, series: res.series || [] })
  }

  const handleBackfill = async () => {
    if (!etfId) return
    setBusyMsg('回補歷史中...')
    try {
      const r = await api.backfillEtf(etfId, 4)
      setBusyMsg(`成功回補 ${r.periods_saved} 期：${r.dates.join(', ')}`)
      await loadData()
      onRefresh()
    } catch (e: any) {
      setBusyMsg(`回補失敗：${e.message}`)
    }
  }

  const selectOptions = useMemo(() => {
    if (diff?.etf && !etfs.some((e) => e.id === diff.etf.id)) {
      return [diff.etf, ...etfs]
    }
    return etfs
  }, [etfs, diff?.etf])

  const currentEtf = selectOptions.find((e) => e.id === etfId) || diff?.etf
  const isBond = currentEtf?.asset_class === 'BOND'

  const handleFetchHoldingsNow = async () => {
    if (!etfId || !currentEtf) return
    setBusyMsg(`正在抓取 ${currentEtf.symbol}（${currentEtf.name}）持股明細...`)
    setLoading(true)
    try {
      await api.updateEtf(etfId, { track_holdings: true })
      const res = await api.runSync({ market: currentEtf.market, etf_ids: [etfId], include_market_data: false, background: false })
      if (res.ok_count > 0) {
        const r0 = res.results?.[0]
        setBusyMsg(`抓取成功：${r0?.symbol}（${r0?.as_of_date}）共 ${r0?.rows} 筆成分（來源：${r0?.source}）`)
      } else {
        const r0 = res.results?.[0]
        setBusyMsg(`抓取失敗：${r0?.error || res.message || '未知錯誤'}`)
      }
      await loadData()
      onRefresh()
    } catch (err: any) {
      setBusyMsg(`抓取失敗：${err.message}`)
    } finally {
      setLoading(false)
    }
  }

  const fmtDisplayName = (it: DiffItem) => {
    if (it.ticker && !it.name.includes(`(${it.ticker})`)) return `${it.name}(${it.ticker})`
    return it.name
  }

  const renderStatusBadge = (it: DiffItem) => {
    if (showThreeFactor) return <ChangeBadge status={it.status} />
    const bk = getXqStatusBucket(it)
    const label = XQ_STATUS_LABELS[it.status] || (bk === 'INCREASED' ? '加碼' : bk === 'DECREASED' ? '減碼' : bk === 'NEW' ? '新增持有' : bk === 'REMOVED' ? '出清' : '持平')
    if (bk === 'NEW' || bk === 'INCREASED') {
      return <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium ${upBg}`}>{bk === 'NEW' ? '新增持有' : '加碼'}</span>
    }
    if (bk === 'REMOVED' || bk === 'DECREASED') {
      return <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium ${downBg}`}>{bk === 'REMOVED' ? '出清' : '減碼'}</span>
    }
    return <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium text-slate-500 dark:text-slate-400 bg-slate-500/10">{label}</span>
  }

  return (
    <div className="space-y-4">
      {/* Top Header + XQ-style Tabs + Date Range */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 overflow-hidden">
        <div className="p-3.5 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 dark:border-slate-800">
          <div className="flex flex-wrap items-center gap-2.5">
            <select
              value={etfId || ''}
              onChange={(e) => onSelectEtf(Number(e.target.value))}
              className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-sm font-semibold min-w-[230px]"
            >
              {selectOptions.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.name}({e.symbol}) · {e.market}/{e.asset_class === 'BOND' ? '債' : '股'}
                </option>
              ))}
            </select>
            {diff?.to_date && (
              <span className="text-xs px-2.5 py-1 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 tabular-nums">
                資料日期：{diff.to_date.replace(/-/g, '/')}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {!IS_STATIC_MODE && currentEtf?.market === 'US' && (
              <button onClick={handleBackfill} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-indigo-500/40 text-indigo-600 dark:text-indigo-300 text-xs hover:bg-indigo-500/10">
                <DownloadCloud size={13} /> 回補歷史
              </button>
            )}
            {diff && (
              IS_STATIC_MODE ? (
                <button onClick={() => api.exportDiffCsvClient(diff)} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-100 dark:hover:bg-slate-800">
                  <Download size={13} /> CSV
                </button>
              ) : (
                etfId && (
                  <>
                    <a href={api.etfExportUrl(etfId, 'csv', fromDate, toDate)} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-100 dark:hover:bg-slate-800">
                      <Download size={13} /> CSV
                    </a>
                    <a href={api.etfExportUrl(etfId, 'xlsx', fromDate, toDate)} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium">
                      <Download size={13} /> Excel
                    </a>
                  </>
                )
              )
            )}
            <button onClick={() => loadData(fromDate, toDate)} className="p-1.5 rounded-lg border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800">
              <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
            </button>
          </div>
        </div>

        {/* 6 Unified Tabs */}
        <div className="px-3.5 pt-2 flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/40">
          <div className="flex overflow-x-auto gap-1">
            {([
              ['holdings', '持股明細'],
              ['region', '區域分布'],
              ['sector', '產業分布'],
              ['class_maturity', isBond ? '債券到期年期' : '持有類股分布'],
              ['asset_summary', '投資比例彙總表'],
              ['aum', '規模與資金流拆解'],
              ['chip', '成交量籌碼分析'],
            ] as Array<[DetailTab, string]>).map(([k, lbl]) => (
              <button
                key={k}
                onClick={() => setActiveTab(k)}
                className={`px-3 py-2 text-xs font-semibold whitespace-nowrap border-b-2 transition ${
                  activeTab === k
                    ? 'border-amber-500 text-amber-600 dark:text-amber-400'
                    : 'border-transparent text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200'
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>

          {/* Date Range Picker + Quick Days (1日 2日 3日 5日 10日 30日) */}
          {activeTab !== 'chip' && diff && diff.available_dates.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 pb-2 text-xs">
              <span className="text-slate-500">日期區間：</span>
              <select
                value={fromDate}
                onChange={(e) => { setActiveQuick(null); setFromDate(e.target.value); loadData(e.target.value, toDate) }}
                className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1 tabular-nums"
              >
                {diff.available_dates.map((d) => <option key={d} value={d}>{d.replace(/-/g, '/')}</option>)}
              </select>
              <span className="text-slate-400">~</span>
              <select
                value={toDate}
                onChange={(e) => { setActiveQuick(null); setToDate(e.target.value); loadData(fromDate, e.target.value) }}
                className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1 tabular-nums"
              >
                {diff.available_dates.map((d) => <option key={d} value={d}>{d.replace(/-/g, '/')}</option>)}
              </select>
              <div className="inline-flex rounded-lg overflow-hidden border border-slate-300 dark:border-slate-700">
                {QUICK_DAYS.map((d) => (
                  <button
                    key={d}
                    onClick={() => applyQuickRange(d)}
                    className={`px-2 py-1 text-[11px] font-medium transition ${
                      activeQuick === d
                        ? 'bg-amber-500 text-slate-950 font-semibold'
                        : 'bg-white dark:bg-slate-950 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                    }`}
                  >
                    {d}日
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        {busyMsg && <div className="px-4 py-2 text-xs bg-indigo-500/10 text-indigo-600 dark:text-indigo-300">{busyMsg}</div>}

        {/* TAB 1: Holdings Detail (XQ-style) */}
        {activeTab === 'holdings' && diff && (
          <div>
            <div className="px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 dark:border-slate-800">
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                {(showThreeFactor
                  ? [
                      ['ALL', `全部 (${diff.summary.total_items})`],
                      ['NEW', `新納入 (${diff.summary.new_count})`],
                      ['REMOVED', `剔除 (${diff.summary.removed_count})`],
                      ['INCREASED', `主動增持 (${diff.summary.increased_count})`],
                      ['DECREASED', `主動減持 (${diff.summary.decreased_count})`],
                      ['FLOW_DRIVEN', `申贖帶動 (${diff.summary.flow_driven_count})`],
                      ['PRICE_DRIFT_ONLY', `純漂移 (${diff.summary.price_drift_count})`],
                    ]
                  : [
                      ['ALL', `全部 (${xqCounts.all})`],
                      ['INCREASED', `加碼 (${xqCounts.inc})`],
                      ['DECREASED', `減碼 (${xqCounts.dec})`],
                      ['NEW', `新增持有 (${xqCounts.newE})`],
                      ['REMOVED', `出清 (${xqCounts.rem})`],
                      ['FLAT', `持平 (${xqCounts.flat})`],
                    ]
                ).map(([k, lbl]) => (
                  <button
                    key={k}
                    onClick={() => setStatusFilter(k)}
                    className={`px-2.5 py-1 rounded font-medium ${
                      statusFilter === k
                        ? 'bg-amber-500/20 text-amber-600 dark:text-amber-300 border border-amber-500/40'
                        : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-3 text-xs">
                <label className="inline-flex items-center gap-1.5 cursor-pointer text-slate-600 dark:text-slate-300">
                  <input type="checkbox" checked={showThreeFactor} onChange={(e) => { setShowThreeFactor(e.target.checked); setStatusFilter('ALL') }} className="rounded" />
                  進階三因子
                </label>
                <label className="inline-flex items-center gap-1.5 cursor-pointer text-slate-600 dark:text-slate-300">
                  <input type="checkbox" checked={excludeCash} onChange={(e) => setExcludeCash(e.target.checked)} className="rounded" />
                  排除現金/期貨
                </label>
                <div className="relative">
                  <Search size={13} className="absolute left-2.5 top-2 text-slate-400" />
                  <input
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="搜尋代號、名稱..."
                    className="pl-7 pr-2.5 py-1 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 w-44"
                  />
                </div>
              </div>
            </div>

            {!diff.has_comparison && diff.available_dates.length > 0 && (
              <div className="px-4 py-2 text-[11px] text-amber-600 dark:text-amber-300 bg-amber-500/10 border-b border-amber-500/20">
                目前此 ETF 僅有 1 期快照（{diff.to_date}）。透過本機排程或 GitHub Actions 每日累積後，上方 1日/2日/5日/10日 比較與「比例增減／股數增減」將自動啟用。
              </div>
            )}

            <div className="overflow-x-auto max-h-[640px]">
              <table className="w-full text-xs">
                <thead className="sticky top-0 bg-slate-100 dark:bg-slate-900 text-slate-500 dark:text-slate-400 z-10">
                  <tr>
                    <th className="text-left px-4 py-2.5 font-medium">個股名稱</th>
                    <th className="text-right px-3 py-2.5 font-medium cursor-pointer hover:text-amber-500" onClick={() => toggleSort('weight_to')}>投資比例(%)</th>
                    <th className="text-right px-3 py-2.5 font-medium cursor-pointer hover:text-amber-500" onClick={() => toggleSort('qty_to')}>{isBond ? '持有面額' : '持有股數'}</th>
                    <th className="text-right px-3 py-2.5 font-medium cursor-pointer hover:text-amber-500" onClick={() => toggleSort('delta_weight_pct')}>比例增減(%)</th>
                    <th className="text-right px-3 py-2.5 font-medium cursor-pointer hover:text-amber-500" onClick={() => toggleSort('delta_qty')}>{isBond ? '面額增減' : '股數增減'}</th>
                    <th className="text-center px-3 py-2.5 font-medium">股數異動</th>
                    <th className="text-right px-3 py-2.5 font-medium cursor-pointer hover:text-amber-500" onClick={() => toggleSort('est_flow_native')}>估計買賣金額</th>
                    {isBond && <th className="text-left px-3 py-2.5 font-medium">票息 / 到期日</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-800/70">
                  {filteredItems.map((item) => (
                    <tr key={item.constituent_key} className="hover:bg-slate-50 dark:hover:bg-slate-900/60">
                      <td className="px-4 py-2">
                        <button onClick={() => openHistory(item)} className="text-left group">
                          <span className="font-medium group-hover:text-amber-500">{fmtDisplayName(item)}</span>
                          {item.holding_type === 'DERIVATIVE' && <span className="ml-1.5 px-1 py-0.5 rounded bg-indigo-500/15 text-indigo-500 text-[10px]">期貨</span>}
                        </button>
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums font-medium">{item.weight_to.toFixed(2)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {item.qty_to !== null ? formatNumber(Math.round(item.qty_to), 0) : '-'}
                      </td>
                      <td className={`px-3 py-2 text-right tabular-nums font-medium ${deltaTextClass(item.delta_weight_pct)}`}>
                        {diff.has_comparison ? formatNumber(item.delta_weight_pct, 2) : '-'}
                      </td>
                      <td className={`px-3 py-2 text-right tabular-nums ${deltaTextClass(item.delta_qty)}`}>
                        {diff.has_comparison ? (item.delta_qty !== null ? formatNumber(Math.round(item.delta_qty), 0) : '0') : '-'}
                      </td>
                      <td className="px-3 py-2 text-center">{renderStatusBadge(item)}</td>
                      <td className={`px-3 py-2 text-right tabular-nums ${deltaTextClass(item.est_flow_native)}`}>
                        {formatCompactCurrency(item.est_flow_native, currentEtf?.currency, true)}
                      </td>
                      {isBond && (
                        <td className="px-3 py-2 text-slate-500 tabular-nums">
                          {item.coupon_rate !== null ? `${item.coupon_rate.toFixed(2)}%` : '-'} / {item.maturity_date || '-'}
                        </td>
                      )}
                    </tr>
                  ))}
                  {filteredItems.length === 0 && (
                    <tr>
                      <td colSpan={isBond ? 8 : 7} className="text-center py-10">
                        {diff.available_dates.length === 0 ? (
                          <div className="space-y-3 max-w-md mx-auto">
                            <div className="text-sm font-medium text-slate-700 dark:text-slate-200">
                              {currentEtf?.symbol} 目前僅同步每日規模 / 淨值 / 申贖指標，尚未抓取持股明細
                            </div>
                            <p className="text-xs text-slate-500">
                              點擊下方按鈕即可立即抓取此檔完整成分股並加入每日追蹤清單。
                            </p>
                            <div className="flex items-center justify-center gap-2 pt-1">
                              {!IS_STATIC_MODE && (
                                <button
                                  onClick={handleFetchHoldingsNow}
                                  disabled={loading}
                                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium disabled:opacity-50"
                                >
                                  <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
                                  立即抓取此檔持股明細
                                </button>
                              )}
                              <button
                                onClick={() => setActiveTab('aum')}
                                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700 text-xs font-medium hover:bg-slate-100 dark:hover:bg-slate-800"
                              >
                                查看規模與資金流
                              </button>
                            </div>
                          </div>
                        ) : (
                          <span className="text-slate-400">無符合條件的持股紀錄</span>
                        )}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* TAB 2: Region */}
        {activeTab === 'region' && brk?.has_data && (
          <div className="p-5 grid grid-cols-1 xl:grid-cols-2 gap-4">
            <div>
              <h3 className="text-sm font-semibold mb-2">國家 / 區域分布</h3>
              <SimplePieChart height={320} data={(brk.countries || []).slice(0, 12).map((c: any) => ({ name: c.name, value: c.weight_pct }))} />
            </div>
            <div className="overflow-y-auto max-h-[340px]">
              <table className="w-full text-xs">
                <thead className="sticky top-0 bg-slate-100 dark:bg-slate-900 text-slate-500">
                  <tr><th className="text-left px-3 py-2">國家 / 區域</th><th className="text-right px-3 py-2">投資比例(%)</th></tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                  {(brk.countries || []).map((c: any) => (
                    <tr key={c.name}><td className="px-3 py-2">{c.name}</td><td className="px-3 py-2 text-right tabular-nums font-medium">{c.weight_pct.toFixed(2)}%</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* TAB 3: Sector */}
        {activeTab === 'sector' && brk?.has_data && (
          <div className="p-5 grid grid-cols-1 xl:grid-cols-2 gap-4">
            <div>
              <h3 className="text-sm font-semibold mb-2">產業權重分布 (%)</h3>
              <SimpleBarChart horizontal height={340} labels={(brk.sectors || []).slice(0, 12).map((s: any) => s.name)} values={(brk.sectors || []).slice(0, 12).map((s: any) => s.weight_to)} />
            </div>
            <div className="overflow-y-auto max-h-[340px]">
              <table className="w-full text-xs">
                <thead className="sticky top-0 bg-slate-100 dark:bg-slate-900 text-slate-500">
                  <tr>
                    <th className="text-left px-3 py-2">產業</th>
                    <th className="text-right px-3 py-2">前期(%)</th>
                    <th className="text-right px-3 py-2">本期(%)</th>
                    <th className="text-right px-3 py-2">增減(%)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                  {(brk.sectors || []).map((s: any) => (
                    <tr key={s.name}>
                      <td className="px-3 py-2">{s.name}</td>
                      <td className="px-3 py-2 text-right tabular-nums text-slate-500">{s.weight_from !== null ? s.weight_from.toFixed(2) : '-'}</td>
                      <td className="px-3 py-2 text-right tabular-nums font-medium">{s.weight_to.toFixed(2)}</td>
                      <td className={`px-3 py-2 text-right tabular-nums ${deltaTextClass(s.delta)}`}>{formatPct(s.delta, 2, true)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* TAB 4: Holding Class / Bond Maturity */}
        {activeTab === 'class_maturity' && brk?.has_data && (
          <div className="p-5 space-y-4">
            {isBond ? (
              <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                <div>
                  <h3 className="text-sm font-semibold mb-2">債券剩餘到期年期分布（加權票息：{brk.weighted_avg_coupon_pct !== null ? `${brk.weighted_avg_coupon_pct.toFixed(2)}%` : '-'}）</h3>
                  <SimpleBarChart labels={(brk.maturity_buckets || []).map((b: any) => b.bucket)} values={(brk.maturity_buckets || []).map((b: any) => b.weight_pct)} color="#f59e0b" />
                </div>
                <div>
                  <h3 className="text-sm font-semibold mb-2">集中度趨勢（CR10 & HHI）</h3>
                  <ConcentrationTrendChart series={brk.concentration_history || []} />
                </div>
              </div>
            ) : (
              <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                <div>
                  <h3 className="text-sm font-semibold mb-2">持有類股分布</h3>
                  <SimplePieChart height={300} data={(brk.sectors || []).slice(0, 12).map((s: any) => ({ name: s.name, value: s.weight_to }))} />
                </div>
                <div>
                  <h3 className="text-sm font-semibold mb-2">集中度趨勢（CR10 & HHI）</h3>
                  <ConcentrationTrendChart series={brk.concentration_history || []} />
                </div>
              </div>
            )}
          </div>
        )}

        {/* TAB 5: Asset Allocation Summary Table */}
        {activeTab === 'asset_summary' && brk?.has_data && (
          <div className="p-5 grid grid-cols-1 xl:grid-cols-2 gap-4">
            <div>
              <h3 className="text-sm font-semibold mb-2">投資比例彙總表（股票 / 期貨 / 債券 / 現金）</h3>
              <table className="w-full text-xs border border-slate-200 dark:border-slate-800 rounded-lg overflow-hidden">
                <thead className="bg-slate-100 dark:bg-slate-900 text-slate-500">
                  <tr>
                    <th className="text-left px-3 py-2">資產類別</th>
                    <th className="text-right px-3 py-2">筆數</th>
                    <th className="text-right px-3 py-2">前期比例(%)</th>
                    <th className="text-right px-3 py-2">本期比例(%)</th>
                    <th className="text-right px-3 py-2">增減(%)</th>
                    <th className="text-right px-3 py-2">市值估算</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                  {(brk.asset_summary || []).map((a: any) => (
                    <tr key={a.holding_type}>
                      <td className="px-3 py-2.5 font-medium">{a.label}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{a.count}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-slate-500">{a.weight_from !== null ? `${a.weight_from.toFixed(2)}%` : '-'}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums font-semibold">{a.weight_to.toFixed(2)}%</td>
                      <td className={`px-3 py-2.5 text-right tabular-nums ${deltaTextClass(a.delta)}`}>{formatPct(a.delta, 2, true)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{a.market_value_to ? formatCompactCurrency(a.market_value_to, currentEtf?.currency) : '-'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div>
              <h3 className="text-sm font-semibold mb-2">資產類別圓餅圖</h3>
              <SimplePieChart height={280} data={(brk.asset_summary || []).filter((a: any) => a.weight_to > 0).map((a: any) => ({ name: a.label, value: a.weight_to }))} />
            </div>
          </div>
        )}

        {/* TAB 6: AUM Attribution */}
        {activeTab === 'aum' && attr && (
          <div className="p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold">規模縮小／放大歸因拆解（價格變化 vs. 申購贖回）</h2>
                <p className="text-xs text-slate-500">採用無殘差法人恆等式：ΔAUM = 價格／淨值貢獻 + 申購／贖回淨流量貢獻</p>
              </div>
              {attr.summary && (
                <span className="px-3 py-1 rounded-full text-xs font-semibold bg-indigo-500/15 text-indigo-600 dark:text-indigo-300 border border-indigo-500/30">
                  {attr.summary.behavior_tag}
                </span>
              )}
            </div>
            {attr.has_data && attr.summary ? (
              <>
                <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                  <StatCard title="總規模變動" value={formatCompactCurrency(attr.summary.total_change_native, attr.summary.currency, true)} subtitle={`${formatPct(attr.summary.total_growth_pct, 2, true)}`} accentClass={deltaTextClass(attr.summary.total_change_native)} />
                  <StatCard title="價格／淨值貢獻" value={formatCompactCurrency(attr.summary.price_contrib_native, attr.summary.currency, true)} subtitle={`對期初 ${formatPct(attr.summary.price_contrib_pct, 2, true)} · 主導 ${attr.summary.price_driver_share_pct}%`} accentClass={deltaTextClass(attr.summary.price_contrib_native)} />
                  <StatCard title="申購／贖回淨流量" value={formatCompactCurrency(attr.summary.flow_contrib_native, attr.summary.currency, true)} subtitle={`對期初 ${formatPct(attr.summary.flow_contrib_pct, 2, true)} · 主導 ${attr.summary.flow_driver_share_pct}%`} accentClass={deltaTextClass(attr.summary.flow_contrib_native)} />
                  <StatCard title="單位數 / 淨值變動" value={formatPct(attr.summary.unit_delta_pct, 2, true)} subtitle={`單位 ${formatCompactQty(attr.summary.unit_delta, true)} · 淨值 ${formatPct(attr.summary.nav_delta_pct, 2, true)}`} accentClass={deltaTextClass(attr.summary.unit_delta_pct)} />
                </div>
                <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                  <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-3">
                    <div className="text-xs font-medium text-slate-500 mb-1">規模變動瀑布圖（Waterfall）</div>
                    <AumWaterfallChart data={attr} />
                  </div>
                  <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-3">
                    <div className="text-xs font-medium text-slate-500 mb-1">累計價格 vs. 申贖貢獻與折溢價走勢</div>
                    <AumCumulativeChart data={attr} />
                  </div>
                </div>
              </>
            ) : (
              <div className="rounded-lg bg-slate-50 dark:bg-slate-900 p-4 text-xs text-slate-500">
                {attr.message}
                {attr.latest_metric && (
                  <div className="mt-2 text-slate-700 dark:text-slate-200">
                    最新紀錄（{attr.latest_metric.as_of_date}）：規模 {formatCompactCurrency(attr.latest_metric.aum_native, currentEtf?.currency)}、淨值 {attr.latest_metric.nav?.toFixed(2) ?? '-'}、單位數 {formatCompactQty(attr.latest_metric.shares_outstanding)}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
        {/* TAB 7: Volume & Chip Analysis (V11 UI) */}
        {activeTab === 'chip' && currentEtf && (
          <ChipAnalysisPanel etf={currentEtf} />
        )}
      </div>

      {/* Holding History Modal */}
      {historyModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-2xl rounded-2xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-5 shadow-xl">
            <div className="flex items-center justify-between mb-3">
              <div>
                <h3 className="text-base font-semibold">{fmtDisplayName(historyModal.item)}</h3>
                <p className="text-xs text-slate-500">{historyModal.item.constituent_key} 歷史權重與股數變化</p>
              </div>
              <button onClick={() => setHistoryModal(null)}><X size={18} className="text-slate-400" /></button>
            </div>
            {historyModal.series.length > 0 ? (
              <HoldingHistoryChart series={historyModal.series} />
            ) : (
              <div className="py-12 text-center text-xs text-slate-400">尚無歷史紀錄</div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
