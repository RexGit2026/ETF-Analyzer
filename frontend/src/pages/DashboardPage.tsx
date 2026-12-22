import React, { useEffect, useState } from 'react'
import { Database, DownloadCloud, Eye, EyeOff, Plus, RefreshCw, Search, Trash2, Upload, TrendingUp, TrendingDown } from 'lucide-react'
import { api, IS_STATIC_MODE } from '../api/client'
import { StatCard } from '../components/StatCard'
import { AddEtfModal } from '../components/AddEtfModal'
import { ImportCsvModal } from '../components/ImportCsvModal'
import { useTheme } from '../contexts/ThemeContext'
import { formatCompactCurrency, formatCompactQty, formatPct } from '../utils/format'
import type { AlertEvent, EtfItem, SyncStatus } from '../types'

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
  const [marketFilter, setMarketFilter] = useState<'ALL' | 'TW' | 'US'>('ALL')
  const [classFilter, setClassFilter] = useState<'ALL' | 'EQUITY' | 'BOND'>('ALL')
  const [showAllCatalog, setShowAllCatalog] = useState(false)
  const [catalogEtfs, setCatalogEtfs] = useState<EtfItem[]>([])
  const [searchText, setSearchText] = useState('')
  const [addOpen, setAddOpen] = useState(false)
  const [importOpen, setImportOpen] = useState(false)
  const [leaderboard, setLeaderboard] = useState<any>(null)
  const [events, setEvents] = useState<AlertEvent[]>([])
  const [busyId, setBusyId] = useState<number | null>(null)
  const [catalogBusy, setCatalogBusy] = useState(false)
  const [notice, setNotice] = useState('')

  const loadWidgets = async () => {
    try {
      const [lb, ev] = await Promise.all([api.getAumLeaderboard('ALL', 30), api.getAlertEvents(false)])
      setLeaderboard(lb)
      setEvents(ev.events.slice(0, 6))
    } catch {
      // ignore
    }
  }

  const loadCatalog = async () => {
    const all = await api.getEtfs({ tracked_only: false })
    setCatalogEtfs(all)
  }

  useEffect(() => {
    loadWidgets()
    if (showAllCatalog) loadCatalog()
  }, [etfs.length, syncStatus?.finished_at, showAllCatalog])

  const sourceList = showAllCatalog ? catalogEtfs : etfs
  const q = searchText.trim().toLowerCase()
  const filtered = sourceList.filter((e) => {
    if (marketFilter !== 'ALL' && e.market !== marketFilter) return false
    if (classFilter !== 'ALL' && e.asset_class !== classFilter) return false
    if (q && !`${e.symbol} ${e.name} ${e.issuer}`.toLowerCase().includes(q)) return false
    return true
  })

  const syncedCount = etfs.filter((e) => e.snapshot_count > 0).length
  const multiSnapCount = etfs.filter((e) => e.snapshot_count >= 2).length
  const bondCount = etfs.filter((e) => e.asset_class === 'BOND').length

  const handleSyncCatalog = async () => {
    setCatalogBusy(true)
    setNotice('')
    try {
      const r = await api.syncTwMarketCatalog()
      setNotice(`已同步全台股市場 ETF 規模指標：共 ${r.total_tw_etfs} 檔（新增 ${r.new_added} 檔至目錄，更新 ${r.metrics_updated} 筆淨值/單位數/折溢價）。`)
      await loadCatalog()
      onRefresh()
    } catch (err: any) {
      setNotice(`同步全台 ETF 目錄失敗：${err.message}`)
    } finally {
      setCatalogBusy(false)
    }
  }

  const handleToggleTrack = async (e: EtfItem) => {
    await api.updateEtf(e.id, { track_holdings: !e.track_holdings })
    await loadCatalog()
    onRefresh()
  }

  const handleSyncOne = async (e: EtfItem) => {
    setNotice(`正在抓取 ${e.symbol}（${e.name}）持股明細...`)
    if (!e.track_holdings) {
      await api.updateEtf(e.id, { track_holdings: true })
    }
    await onSync(e.market, [e.id])
    if (showAllCatalog) await loadCatalog()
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
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
            <h3 className={`text-sm font-semibold flex items-center gap-1.5 mb-3 ${upText}`}><TrendingUp size={16} /> 近期淨申購吸金榜（TWD 換算）</h3>
            <div className="space-y-2">
              {(leaderboard.inflows || []).slice(0, 5).map((item: any) => (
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
              {(leaderboard.outflows || []).slice(0, 5).map((item: any) => (
                <button key={item.etf_id} onClick={() => onOpenDetail(item.etf_id)} className="w-full flex items-center justify-between text-xs px-3 py-2 rounded-lg bg-slate-50 dark:bg-slate-900 hover:bg-slate-100 dark:hover:bg-slate-800/80">
                  <span className="font-medium">{item.symbol} <span className="text-slate-500">{item.name}</span></span>
                  <span className={`tabular-nums font-semibold ${downText}`}>{formatCompactCurrency(item.flow_contrib_twd, 'TWD', true)} ({formatPct(item.flow_contrib_pct, 2, true)})</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 overflow-hidden">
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
            <button onClick={() => setShowAllCatalog((v) => !v)} className={`px-2.5 py-1.5 rounded-lg text-xs font-medium border ${showAllCatalog ? 'bg-amber-500/20 text-amber-600 dark:text-amber-300 border-amber-500/40' : 'border-slate-300 dark:border-slate-700'}`}>
              {showAllCatalog ? `全市場目錄 (${catalogEtfs.length})` : '檢視全台 366 檔目錄'}
            </button>
            <div className="relative">
              <Search size={13} className="absolute left-2.5 top-2 text-slate-400" />
              <input value={searchText} onChange={(e) => setSearchText(e.target.value)} placeholder="搜尋代號/名稱..." className="pl-7 pr-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs w-40" />
            </div>
          </div>

          {!IS_STATIC_MODE && (
            <div className="flex flex-wrap items-center gap-2">
              <button onClick={handleSyncCatalog} disabled={catalogBusy} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-amber-500/40 text-amber-600 dark:text-amber-300 text-xs hover:bg-amber-500/10 disabled:opacity-50">
                <Database size={13} /> {catalogBusy ? '同步中...' : '同步全台 366 檔規模'}
              </button>
              <button onClick={() => setImportOpen(true)} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-100 dark:hover:bg-slate-800">
                <Upload size={13} /> 匯入 CSV
              </button>
              <button onClick={() => setAddOpen(true)} className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium">
                <Plus size={13} /> 新增 ETF
              </button>
            </div>
          )}
        </div>

        <div className="overflow-x-auto max-h-[680px]">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-slate-50 dark:bg-slate-900 text-xs text-slate-500 dark:text-slate-400 z-10">
              <tr>
                <th className="text-left px-4 py-3 font-medium">代號 / 名稱</th>
                <th className="text-center px-2 py-3 font-medium">市場/類型</th>
                <th className="text-right px-3 py-3 font-medium">最新規模 (AUM)</th>
                <th className="text-right px-3 py-3 font-medium">淨值 (NAV)</th>
                <th className="text-right px-3 py-3 font-medium">折溢價</th>
                <th className="text-right px-3 py-3 font-medium">單日申贖流向</th>
                <th className="text-right px-3 py-3 font-medium">成分檔數</th>
                <th className="text-center px-3 py-3 font-medium">最新日期 / 期數</th>
                {!IS_STATIC_MODE && <th className="text-right px-4 py-3 font-medium">操作</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800/70">
              {filtered.slice(0, 1000).map((e) => (
                <tr key={e.id} className="hover:bg-slate-50 dark:hover:bg-slate-900/50 transition">
                  <td className="px-4 py-2.5">
                    <button onClick={() => onOpenDetail(e.id)} className="text-left group">
                      <div className="font-semibold text-blue-600 dark:text-blue-400 group-hover:underline flex items-center gap-1.5">
                        {e.symbol}
                        {!e.track_holdings && <span className="text-[10px] px-1 py-0.5 rounded bg-slate-200 dark:bg-slate-800 text-slate-500">僅規模</span>}
                      </div>
                      <div className="text-xs text-slate-500 dark:text-slate-400">{e.name}</div>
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
                    ) : e.latest_metrics_date ? (
                      <>
                        <div className="text-emerald-600 dark:text-emerald-400 font-medium">規模已更新 ({e.latest_metrics_date})</div>
                        <div className="text-[10px] text-slate-500">尚未抓持股（點 ↻ 立即抓）</div>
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
              ))}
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

      {!IS_STATIC_MODE && <AddEtfModal open={addOpen} onClose={() => setAddOpen(false)} onAdded={onRefresh} />}
      {!IS_STATIC_MODE && <ImportCsvModal open={importOpen} etfs={etfs} onClose={() => setImportOpen(false)} onImported={onRefresh} />}
    </div>
  )
}
