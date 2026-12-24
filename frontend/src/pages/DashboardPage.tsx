import React, { useEffect, useMemo, useState } from 'react'
import { ArrowDown, ArrowUp, ArrowUpDown, Database, Download, DownloadCloud, Eye, EyeOff, FolderCog, Plus, RefreshCw, Search, Trash2, Upload, TrendingUp, TrendingDown } from 'lucide-react'
import { api, IS_STATIC_MODE } from '../api/client'
import { StatCard } from '../components/StatCard'
import { AddEtfModal } from '../components/AddEtfModal'
import { ImportCsvModal } from '../components/ImportCsvModal'
import { WatchlistManagerModal } from '../components/WatchlistManagerModal'
import { useTheme } from '../contexts/ThemeContext'
import { formatCompactCurrency, formatCompactQty, formatPct } from '../utils/format'
import type { AlertEvent, EtfItem, SyncStatus, WatchlistGroup } from '../types'

type SortField = 'symbol' | 'latest_aum_native' | 'latest_nav' | 'latest_premium_discount_pct' | 'latest_daily_flow_native' | 'total_holdings' | 'latest_date'

const DASHBOARD_STATE_KEY = 'etf_dashboard_ui_state_v1'
function readSavedDashboardState(): Record<string, any> {
  try {
    const raw = sessionStorage.getItem(DASHBOARD_STATE_KEY)
    return raw ? JSON.parse(raw) : {}
  } catch {
    return {}
  }
}

export function DashboardPage({
  etfs,
  syncStatus,
  fxInfo,
  onRefresh,
  onSync,
  onOpenDetail,
}: {
  etfs: EtfItem[]
  syncStatus: SyncStatus | null
  fxInfo: { rate: number; source: string; rate_date: string } | null
  onRefresh: () => void
  onSync: (market: 'ALL' | 'TW' | 'US', ids?: number[]) => Promise<void>
  onOpenDetail: (id: number) => void
}) {
  const { deltaTextClass, upText, downText } = useTheme()
  const initialUi = useMemo(() => readSavedDashboardState(), [])
  const [marketFilter, setMarketFilter] = useState<'ALL' | 'TW' | 'US'>(initialUi.marketFilter || 'ALL')
  const [classFilter, setClassFilter] = useState<'ALL' | 'EQUITY' | 'BOND'>(initialUi.classFilter || 'ALL')
  const [hideFutures, setHideFutures] = useState<boolean>(Boolean(initialUi.hideFutures))
  const [groups, setGroups] = useState<WatchlistGroup[]>([])
  const [activeGroupId, setActiveGroupId] = useState<string>(initialUi.activeGroupId || 'ALL')
  const [managerOpen, setManagerOpen] = useState(false)
  const [sortField, setSortField] = useState<SortField>(initialUi.sortField || 'symbol')
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>(initialUi.sortDir || 'asc')
  const [searchText, setSearchText] = useState<string>(initialUi.searchText || '')
  const [leaderboardDays, setLeaderboardDays] = useState<number>(initialUi.leaderboardDays || 30)
  const [leaderboardLimit, setLeaderboardLimit] = useState<5 | 10>(initialUi.leaderboardLimit === 10 ? 10 : 5)
  const [addOpen, setAddOpen] = useState(false)
  const [importOpen, setImportOpen] = useState(false)
  const [leaderboard, setLeaderboard] = useState<any>(null)
  const [events, setEvents] = useState<AlertEvent[]>([])
  const [busyId, setBusyId] = useState<number | null>(null)
  const [catalogBusy, setCatalogBusy] = useState(false)
  const [notice, setNotice] = useState('')

  useEffect(() => {
    try {
      sessionStorage.setItem(
        DASHBOARD_STATE_KEY,
        JSON.stringify({
          marketFilter,
          classFilter,
          hideFutures,
          activeGroupId,
          sortField,
          sortDir,
          searchText,
          leaderboardDays,
          leaderboardLimit,
        }),
      )
    } catch {
      // ignore storage quota errors
    }
  }, [marketFilter, classFilter, hideFutures, activeGroupId, sortField, sortDir, searchText, leaderboardDays, leaderboardLimit])

  const loadWidgets = async () => {
    const [lbRes, evRes, wlRes] = await Promise.allSettled([
      api.getAumLeaderboard('ALL', leaderboardDays),
      api.getAlertEvents(false),
      api.getWatchlists(),
    ])
    if (lbRes.status === 'fulfilled') setLeaderboard(lbRes.value)
    if (evRes.status === 'fulfilled') setEvents(evRes.value.events.slice(0, 6))
    if (wlRes.status === 'fulfilled') setGroups(wlRes.value.groups || [])
  }

  useEffect(() => {
    loadWidgets()
  }, [etfs.length, syncStatus?.finished_at, leaderboardDays])

  const activeGroup = groups.find((g) => g.id === activeGroupId) || null
  const groupNoteMap = useMemo(() => {
    const m = new Map<string, string>()
    if (activeGroup) {
      for (const it of activeGroup.items) {
        if (it.note) m.set(it.symbol.toUpperCase(), it.note)
      }
    }
    return m
  }, [activeGroup])

  const groupSymbolSet = useMemo(() => {
    if (!activeGroup) return null
    return new Set(activeGroup.items.map((i) => i.symbol.toUpperCase()))
  }, [activeGroup])

  const toggleSort = (field: SortField) => {
    if (sortField === field) setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'))
    else {
      setSortField(field)
      setSortDir(field === 'symbol' ? 'asc' : 'desc')
    }
  }

  const renderSortIcon = (field: SortField) => {
    if (sortField !== field) return <ArrowUpDown size={12} className="inline ml-1 opacity-40" />
    return sortDir === 'asc'
      ? <ArrowUp size={12} className="inline ml-1 text-blue-500" />
      : <ArrowDown size={12} className="inline ml-1 text-blue-500" />
  }

  const q = searchText.trim().toLowerCase()
  const filtered = useMemo(() => {
    const list = etfs.filter((e) => {
      if (groupSymbolSet && !groupSymbolSet.has(e.symbol.toUpperCase())) return false
      if (marketFilter !== 'ALL' && e.market !== marketFilter) return false
      if (classFilter !== 'ALL' && e.asset_class !== classFilter) return false
      if (hideFutures && e.is_futures_or_leveraged) return false
      if (q && !`${e.symbol} ${e.name} ${e.issuer}`.toLowerCase().includes(q)) return false
      return true
    })

    list.sort((a, b) => {
      let cmp = 0
      if (sortField === 'symbol') {
        cmp = a.symbol.localeCompare(b.symbol, 'en')
      } else if (sortField === 'latest_date') {
        const av = a.latest_date || a.latest_metrics_date || ''
        const bv = b.latest_date || b.latest_metrics_date || ''
        cmp = av.localeCompare(bv)
      } else {
        const av = a[sortField]
        const bv = b[sortField]
        const aMissing = av === null || av === undefined
        const bMissing = bv === null || bv === undefined
        if (aMissing && bMissing) cmp = 0
        else if (aMissing) return 1
        else if (bMissing) return -1
        else cmp = Number(av) - Number(bv)
      }
      return sortDir === 'asc' ? cmp : -cmp
    })
    return list
  }, [etfs, groupSymbolSet, marketFilter, classFilter, hideFutures, q, sortField, sortDir])

  const syncedCount = etfs.filter((e) => e.snapshot_count > 0).length
  const multiSnapCount = etfs.filter((e) => e.snapshot_count >= 2).length
  const bondCount = etfs.filter((e) => e.asset_class === 'BOND').length

  const handleSyncCatalog = async () => {
    setCatalogBusy(true)
    setNotice('')
    try {
      const r = await api.syncTwMarketCatalog()
      setNotice(`已同步全台股市場 ETF：共 ${r.total_tw_etfs} 檔（新增 ${r.new_added} 檔，更新 ${r.metrics_updated} 筆規模/淨值/折溢價）。`)
      onRefresh()
    } catch (err: any) {
      setNotice(`同步全台 ETF 目錄失敗：${err.message}`)
    } finally {
      setCatalogBusy(false)
    }
  }

  const handleToggleTrack = async (e: EtfItem) => {
    await api.updateEtf(e.id, { track_holdings: !e.track_holdings })
    onRefresh()
  }

  const handleSyncOne = async (e: EtfItem) => {
    setNotice(`正在抓取 ${e.symbol}（${e.name}）持股明細...`)
    if (!e.track_holdings) await api.updateEtf(e.id, { track_holdings: true })
    await onSync(e.market, [e.id])
  }

  const handleBackfill = async (e: EtfItem) => {
    setBusyId(e.id)
    setNotice('')
    try {
      const res = await api.backfillEtf(e.id, 3)
      setNotice(`已回補 ${res.symbol}：共 ${res.periods_saved} 期（${res.dates.join(', ')}）`)
      onRefresh()
    } catch (err: any) {
      setNotice(`回補 ${e.symbol} 失敗：${err.message}`)
    } finally {
      setBusyId(null)
    }
  }

  const handleDelete = async (e: EtfItem) => {
    if (!confirm(`確定要移除 ${e.symbol}（${e.name}）及其所有快照嗎？`)) return
    await api.deleteEtf(e.id)
    onRefresh()
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard title="追蹤中 ETF 總數" value={`${etfs.length}`} subtitle={`股票型 ${etfs.length - bondCount} / 債券型 ${bondCount}`} />
        <StatCard title="已同步持股快照" value={`${syncedCount} / ${etfs.length}`} subtitle={`具備多期比對：${multiSnapCount} 檔`} />
        <StatCard title="USD / TWD 匯率" value={fxInfo ? fxInfo.rate.toFixed(2) : '-'} subtitle={fxInfo ? `${fxInfo.rate_date} (${fxInfo.source})` : '尚未同步'} />
        <StatCard title="規模流向可拆解檔數" value={`${leaderboard?.total_tracked ?? 0}`} subtitle="涵蓋已累積 ≥2 日淨值/單位數標的" />
      </div>

      {notice && (
        <div className="rounded-xl border border-blue-500/30 bg-blue-500/10 px-4 py-2.5 text-xs text-blue-700 dark:text-blue-300 flex items-center justify-between">
          <span>{notice}</span>
          <button onClick={() => setNotice('')} className="underline ml-3">關閉</button>
        </div>
      )}

      {leaderboard && (leaderboard.inflows?.length > 0 || leaderboard.outflows?.length > 0) && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-slate-500 font-medium mr-1">統計期間：</span>
              {[1, 3, 5, 10, 30, 90].map((d) => (
                <button
                  key={d}
                  onClick={() => setLeaderboardDays(d)}
                  className={`px-2.5 py-1 rounded-lg font-medium transition ${
                    leaderboardDays === d
                      ? 'bg-blue-600 text-white'
                      : 'bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                  }`}
                >
                  近 {d} 日
                </button>
              ))}
              {leaderboard.date_range?.from_date && leaderboard.date_range?.to_date && (
                <span className="ml-2 text-slate-400">
                  實際資料區間：{leaderboard.date_range.from_date} ~ {leaderboard.date_range.to_date}
                </span>
              )}
            </div>
            <div className="flex items-center gap-1">
              {[5, 10].map((n) => (
                <button
                  key={n}
                  onClick={() => setLeaderboardLimit(n as 5 | 10)}
                  className={`px-2 py-1 rounded-md border ${
                    leaderboardLimit === n
                      ? 'border-blue-500 bg-blue-500/15 text-blue-600 dark:text-blue-300 font-semibold'
                      : 'border-slate-300 dark:border-slate-700 text-slate-500'
                  }`}
                >
                  前 {n} 名
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
              <h3 className={`text-sm font-semibold flex items-center gap-1.5 mb-3 ${upText}`}><TrendingUp size={16} /> 近期淨申購吸金榜（TWD 換算）</h3>
              <div className="space-y-2">
                {(leaderboard.inflows || []).slice(0, leaderboardLimit).map((item: any) => (
                  <button key={item.etf_id} onClick={() => onOpenDetail(item.etf_id)} className="w-full flex items-center justify-between text-xs px-3 py-2 rounded-lg bg-slate-50 dark:bg-slate-900 hover:bg-slate-100 dark:hover:bg-slate-800/80">
                    <span className="font-medium">{item.symbol} <span className="text-slate-500">{item.name}</span></span>
                    <span className={`tabular-nums font-semibold ${upText}`}>{formatCompactCurrency(item.flow_contrib_twd, 'TWD', true)} ({formatPct(item.flow_contrib_pct, 2, true)})</span>
                  </button>
                ))}
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
              <h3 className={`text-sm font-semibold flex items-center gap-1.5 mb-3 ${downText}`}><TrendingDown size={16} /> 近期淨贖回失血榜（TWD 換算）</h3>
              <div className="space-y-2">
                {(leaderboard.outflows || []).slice(0, leaderboardLimit).map((item: any) => (
                  <button key={item.etf_id} onClick={() => onOpenDetail(item.etf_id)} className="w-full flex items-center justify-between text-xs px-3 py-2 rounded-lg bg-slate-50 dark:bg-slate-900 hover:bg-slate-100 dark:hover:bg-slate-800/80">
                    <span className="font-medium">{item.symbol} <span className="text-slate-500">{item.name}</span></span>
                    <span className={`tabular-nums font-semibold ${downText}`}>{formatCompactCurrency(item.flow_contrib_twd, 'TWD', true)} ({formatPct(item.flow_contrib_pct, 2, true)})</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 overflow-hidden">
        {/* Custom Group Bar */}
        <div className="px-4 py-3 border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/40 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              onClick={() => setActiveGroupId('ALL')}
              className={`px-3 py-1.5 rounded-full text-xs font-semibold transition ${activeGroupId === 'ALL' ? 'bg-sky-600 text-white' : 'bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'}`}
            >
              全部清單 ({etfs.length})
            </button>
            {groups.map((g) => (
              <button
                key={g.id}
                onClick={() => setActiveGroupId(g.id)}
                className={`px-3 py-1.5 rounded-full text-xs font-semibold transition ${activeGroupId === g.id ? 'bg-sky-600 text-white' : 'bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'}`}
              >
                <span className={`mr-1 text-[10px] ${activeGroupId === g.id ? 'text-sky-100' : 'text-slate-400'}`}>{g.market}</span>
                {g.name} ({g.items.length})
              </button>
            ))}
          </div>
          <button
            onClick={() => setManagerOpen(true)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-sky-500/40 bg-sky-500/10 text-sky-600 dark:text-sky-300 text-xs font-semibold hover:bg-sky-500/20"
          >
            <FolderCog size={14} /> 群組與名單管理中心
          </button>
        </div>

        {/* Filters & Actions */}
        <div className="p-4 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 dark:border-slate-800">
          <div className="flex flex-wrap items-center gap-2">
            {(['ALL', 'TW', 'US'] as const).map((m) => (
              <button key={m} onClick={() => setMarketFilter(m)} className={`px-2.5 py-1.5 rounded-lg text-xs font-medium ${marketFilter === m ? 'bg-blue-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'}`}>
                {m === 'ALL' ? '全部市場' : m === 'TW' ? '台股 TW' : '美股 US'}
              </button>
            ))}
            {(['ALL', 'EQUITY', 'BOND'] as const).map((c) => (
              <button key={c} onClick={() => setClassFilter(c)} className={`px-2.5 py-1.5 rounded-lg text-xs font-medium ${classFilter === c ? 'bg-indigo-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'}`}>
                {c === 'ALL' ? '全部類型' : c === 'EQUITY' ? '股票型' : '債券型'}
              </button>
            ))}
            <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300 cursor-pointer ml-1">
              <input type="checkbox" checked={hideFutures} onChange={(e) => setHideFutures(e.target.checked)} className="rounded" />
              隱藏期貨/槓反
            </label>
            <div className="relative">
              <Search size={13} className="absolute left-2.5 top-2 text-slate-400" />
              <input value={searchText} onChange={(e) => setSearchText(e.target.value)} placeholder="搜尋代號/名稱..." className="pl-7 pr-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs w-40" />
            </div>
            <span className="text-xs text-slate-400">顯示 {filtered.length} 檔</span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => api.downloadDashboardXlsx(filtered, groupNoteMap, activeGroup?.name || '全部清單').catch((err: any) => setNotice(`匯出 Excel 失敗：${err.message}`))}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium"
            >
              <Download size={13} /> 匯出 Excel
            </button>
            {!IS_STATIC_MODE && (
              <>
                <button onClick={handleSyncCatalog} disabled={catalogBusy} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-amber-500/40 text-amber-600 dark:text-amber-300 text-xs hover:bg-amber-500/10 disabled:opacity-50">
                  <Database size={13} /> {catalogBusy ? '同步中...' : '更新全台規模'}
                </button>
                <button onClick={() => setImportOpen(true)} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-100 dark:hover:bg-slate-800">
                  <Upload size={13} /> 匯入 CSV
                </button>
                <button onClick={() => setAddOpen(true)} className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium">
                  <Plus size={13} /> 新增 ETF
                </button>
              </>
            )}
          </div>
        </div>

        <div className="overflow-x-auto max-h-[680px]">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-slate-50 dark:bg-slate-900 text-xs text-slate-500 dark:text-slate-400 z-10 select-none">
              <tr>
                <th className="text-left px-4 py-3 font-medium cursor-pointer hover:text-blue-500" onClick={() => toggleSort('symbol')}>代號 / 名稱{renderSortIcon('symbol')}</th>
                <th className="text-center px-2 py-3 font-medium">市場/類型</th>
                <th className="text-right px-3 py-3 font-medium cursor-pointer hover:text-blue-500" onClick={() => toggleSort('latest_aum_native')}>最新規模 (AUM){renderSortIcon('latest_aum_native')}</th>
                <th className="text-right px-3 py-3 font-medium cursor-pointer hover:text-blue-500" onClick={() => toggleSort('latest_nav')}>淨值 (NAV){renderSortIcon('latest_nav')}</th>
                <th className="text-right px-3 py-3 font-medium cursor-pointer hover:text-blue-500" onClick={() => toggleSort('latest_premium_discount_pct')}>折溢價{renderSortIcon('latest_premium_discount_pct')}</th>
                <th className="text-right px-3 py-3 font-medium cursor-pointer hover:text-blue-500" onClick={() => toggleSort('latest_daily_flow_native')}>單日申贖流向{renderSortIcon('latest_daily_flow_native')}</th>
                <th className="text-right px-3 py-3 font-medium cursor-pointer hover:text-blue-500" onClick={() => toggleSort('total_holdings')}>成分檔數{renderSortIcon('total_holdings')}</th>
                <th className="text-center px-3 py-3 font-medium cursor-pointer hover:text-blue-500" onClick={() => toggleSort('latest_date')}>最新日期 / 期數{renderSortIcon('latest_date')}</th>
                {!IS_STATIC_MODE && <th className="text-right px-4 py-3 font-medium">操作</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800/70">
              {filtered.slice(0, 1000).map((e) => {
                const note = groupNoteMap.get(e.symbol.toUpperCase())
                return (
                  <tr key={e.id} className="hover:bg-slate-50 dark:hover:bg-slate-900/50 transition">
                    <td className="px-4 py-2.5">
                      <button onClick={() => onOpenDetail(e.id)} className="text-left group">
                        <div className="font-semibold text-blue-600 dark:text-blue-400 group-hover:underline flex items-center gap-1.5">
                          {e.symbol}
                          {e.is_futures_or_leveraged && <span className="text-[10px] px-1.5 py-0.5 rounded bg-purple-500/15 text-purple-600 dark:text-purple-300">期貨/槓反</span>}
                          {!e.track_holdings && <span className="text-[10px] px-1 py-0.5 rounded bg-slate-200 dark:bg-slate-800 text-slate-500">僅規模</span>}
                        </div>
                        <div className="text-xs text-slate-500 dark:text-slate-400">{e.name}</div>
                        {note && <div className="text-[10px] text-amber-600 dark:text-amber-400 mt-0.5">備註：{note}</div>}
                      </button>
                    </td>
                    <td className="px-2 py-2.5 text-center">
                      <div className="inline-flex items-center gap-1">
                        <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-slate-200 dark:bg-slate-800">{e.market}</span>
                        <span className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${e.asset_class === 'BOND' ? 'bg-amber-500/15 text-amber-600 dark:text-amber-300' : 'bg-blue-500/15 text-blue-600 dark:text-blue-300'}`}>
                          {e.asset_class === 'BOND' ? '債券' : '股票'}
                        </span>
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-right tabular-nums text-xs">{formatCompactCurrency(e.latest_aum_native, e.currency)}</td>
                    <td className="px-3 py-2.5 text-right tabular-nums text-xs">{e.latest_nav ? e.latest_nav.toFixed(2) : '-'}</td>
                    <td className={`px-3 py-2.5 text-right tabular-nums text-xs ${deltaTextClass(e.latest_premium_discount_pct)}`}>{formatPct(e.latest_premium_discount_pct, 2, true)}</td>
                    <td className={`px-3 py-2.5 text-right tabular-nums text-xs font-medium ${deltaTextClass(e.latest_daily_flow_native ?? e.latest_unit_change)}`}>
                      {e.latest_daily_flow_native !== null ? formatCompactCurrency(e.latest_daily_flow_native, e.currency, true) : (e.latest_unit_change ? formatCompactQty(e.latest_unit_change, true) : '-')}
                    </td>
                    <td className="px-3 py-2.5 text-right tabular-nums text-xs">{e.total_holdings ?? '-'}</td>
                    <td className="px-3 py-2.5 text-center text-xs">
                      {e.latest_date ? (
                        <>
                          <div>{e.latest_date}</div>
                          <div className="text-[10px] text-slate-500">{e.snapshot_count} 期快照{e.source_name ? ` · ${e.source_name}` : ''}</div>
                        </>
                      ) : e.is_futures_or_leveraged ? (
                        <>
                          <div className="text-purple-600 dark:text-purple-300 font-medium">規模已更新 ({e.latest_metrics_date || '-'})</div>
                          <div className="text-[10px] text-slate-500">期貨/槓反 · 無現股成分表</div>
                        </>
                      ) : e.latest_metrics_date ? (
                        <>
                          <div className="text-emerald-600 dark:text-emerald-400 font-medium">規模已更新 ({e.latest_metrics_date})</div>
                          <div className="text-[10px] text-slate-500">新掛牌/待建檔（點 ↻ 重試）</div>
                        </>
                      ) : (
                        <>
                          <div className="text-slate-400">尚未抓取</div>
                          <div className="text-[10px] text-slate-500">0 期快照</div>
                        </>
                      )}
                    </td>
                    {!IS_STATIC_MODE && (
                      <td className="px-4 py-2.5 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1">
                          <button onClick={() => handleToggleTrack(e)} title={e.track_holdings ? '移出每日持股抓取' : '加入每日持股抓取'} className="p-1.5 rounded-lg hover:bg-slate-200 dark:hover:bg-slate-800 text-slate-500 hover:text-amber-500">
                            {e.track_holdings ? <Eye size={14} /> : <EyeOff size={14} />}
                          </button>
                          <button onClick={() => handleSyncOne(e)} title="立即同步此檔持股明細" className="p-1.5 rounded-lg hover:bg-slate-200 dark:hover:bg-slate-800 text-slate-500 hover:text-blue-500">
                            <RefreshCw size={14} />
                          </button>
                          {e.market === 'US' && (
                            <button onClick={() => handleBackfill(e)} disabled={busyId === e.id} title="回補歷史快照" className="p-1.5 rounded-lg hover:bg-slate-200 dark:hover:bg-slate-800 text-slate-500 hover:text-indigo-500 disabled:opacity-40">
                              <DownloadCloud size={14} />
                            </button>
                          )}
                          <button onClick={() => handleDelete(e)} title="移除" className="p-1.5 rounded-lg hover:bg-slate-200 dark:hover:bg-slate-800 text-slate-500 hover:text-rose-500">
                            <Trash2 size={14} />
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      {events.length > 0 && (
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
          <h3 className="text-sm font-semibold mb-3">最新持股異動警示</h3>
          <div className="space-y-2">
            {events.map((ev) => (
              <div key={ev.id} className="flex items-center justify-between gap-2 text-xs px-3 py-2 rounded-lg bg-slate-50 dark:bg-slate-900">
                <span>{ev.message}</span>
                <span className="text-slate-400 shrink-0">{ev.to_date}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      <WatchlistManagerModal
        open={managerOpen}
        etfs={etfs}
        groups={groups}
        onClose={() => setManagerOpen(false)}
        onChange={(next) => {
          setGroups(next)
          if (activeGroupId !== 'ALL' && !next.some((g) => g.id === activeGroupId)) {
            setActiveGroupId('ALL')
          }
        }}
      />
      {!IS_STATIC_MODE && <AddEtfModal open={addOpen} onClose={() => setAddOpen(false)} onAdded={onRefresh} />}
      {!IS_STATIC_MODE && <ImportCsvModal open={importOpen} etfs={etfs} onClose={() => setImportOpen(false)} onImported={onRefresh} />}
    </div>
  )
}
