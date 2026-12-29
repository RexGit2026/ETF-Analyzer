import React, { useEffect, useMemo, useRef, useState } from 'react'
import { Download, RefreshCw, Search, TrendingDown, TrendingUp } from 'lucide-react'
import { api } from '../api/client'
import { useTheme } from '../contexts/ThemeContext'
import { downloadReverseLookupXlsxClient } from '../utils/exportExcel'
import { formatCompactCurrency, formatCompactQty, formatPct } from '../utils/format'
import type { WatchlistGroup } from '../types'

type LookupSortCol =
  | 'etf_symbol'
  | 'name'
  | 'weight_pct'
  | 'delta_weight_pct'
  | 'qty'
  | 'pct_of_issued'
  | 'delta_qty'
  | 'as_of_date'

export function StockLookupPage({ onOpenDetail }: { onOpenDetail: (id: number) => void }) {
  const { deltaTextClass, upText, downText } = useTheme()
  const lookupSectionRef = useRef<HTMLElement>(null)

  const [query, setQuery] = useState('')
  const [targetMarket, setTargetMarket] = useState<'AUTO' | 'TW' | 'US' | 'ALL'>('AUTO')
  const [searching, setSearching] = useState(false)
  const [lookupErr, setLookupErr] = useState('')
  const [lookupRes, setLookupRes] = useState<any>(null)
  const [lookupSortBy, setLookupSortBy] = useState<LookupSortCol>('weight_pct')
  const [lookupSortDesc, setLookupSortDesc] = useState<boolean>(true)

  const [groups, setGroups] = useState<WatchlistGroup[]>([])
  const [resGroupId, setResGroupId] = useState<string>('ALL')
  const [resMarket, setResMarket] = useState<'ALL' | 'TW' | 'US'>('ALL')
  const [lookback, setLookback] = useState(14)
  const [resHoldingType, setResHoldingType] = useState<'ALL' | 'EQUITY' | 'BOND'>('ALL')
  const [resMinCount, setResMinCount] = useState<number>(2)
  const [resSortBy, setResSortBy] = useState<'etf_count' | 'flow'>('etf_count')
  const [resKeyword, setResKeyword] = useState('')
  const [resLoading, setResLoading] = useState(false)
  const [resonance, setResonance] = useState<any>(null)

  useEffect(() => {
    api.getWatchlists().then((r) => setGroups(r.groups || [])).catch(() => {})
  }, [])

  const doSearch = async (qStr?: string, tmOverride?: 'AUTO' | 'TW' | 'US' | 'ALL') => {
    const q = (qStr ?? query).trim()
    if (!q) return
    setSearching(true)
    setLookupErr('')
    try {
      const res = await api.reverseLookup(q, tmOverride ?? targetMarket)
      setLookupRes(res)
    } catch (err: any) {
      setLookupErr(err.message || '查詢失敗')
    } finally {
      setSearching(false)
    }
  }

  const jumpToLookup = (q: string) => {
    setQuery(q)
    doSearch(q)
    lookupSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  const toggleLookupSort = (col: LookupSortCol) => {
    if (lookupSortBy === col) {
      setLookupSortDesc((d) => !d)
    } else {
      setLookupSortBy(col)
      setLookupSortDesc(col === 'etf_symbol' || col === 'name' ? false : true)
    }
  }

  const renderSortIcon = (col: LookupSortCol) => {
    if (lookupSortBy !== col) return <span className="ml-1 text-slate-400/60">↕</span>
    return <span className="ml-1 text-blue-500">{lookupSortDesc ? '↓' : '↑'}</span>
  }

  const sortedLookupMatches = useMemo(() => {
    const raw: any[] = lookupRes?.matches || []
    if (!raw.length) return raw
    const isStrCol = lookupSortBy === 'etf_symbol' || lookupSortBy === 'name' || lookupSortBy === 'as_of_date'
    const getVal = (m: any): string | number | null => {
      switch (lookupSortBy) {
        case 'etf_symbol':
          return m.etf_symbol ?? null
        case 'name':
          return `${m.ticker || ''} ${m.name || ''}`.trim() || null
        case 'weight_pct':
          return m.weight_pct ?? null
        case 'delta_weight_pct':
          return m.delta_weight_pct ?? null
        case 'qty':
          return m.effective_qty ?? m.qty ?? null
        case 'pct_of_issued':
          return m.pct_of_issued ?? null
        case 'delta_qty':
          return m.delta_qty ?? null
        case 'as_of_date':
          return m.as_of_date ?? null
        default:
          return null
      }
    }
    return [...raw].sort((a, b) => {
      const av = getVal(a)
      const bv = getVal(b)
      const aNull = av === null || av === undefined || (typeof av === 'number' && !Number.isFinite(av))
      const bNull = bv === null || bv === undefined || (typeof bv === 'number' && !Number.isFinite(bv))
      if (aNull && bNull) return 0
      if (aNull) return 1
      if (bNull) return -1
      let cmp = 0
      if (isStrCol) {
        cmp = String(av).localeCompare(String(bv), undefined, { numeric: true })
      } else {
        cmp = Number(av) - Number(bv)
      }
      return lookupSortDesc ? -cmp : cmp
    })
  }, [lookupRes?.matches, lookupSortBy, lookupSortDesc])

  useEffect(() => {
    const activeGroup = resGroupId === 'ALL' ? null : groups.find((g) => g.id === resGroupId)
    const symbols = activeGroup ? activeGroup.items.map((i) => i.symbol) : undefined
    setResLoading(true)
    api
      .getResonance({
        market: resMarket,
        lookbackDays: lookback,
        symbols,
        holdingType: resHoldingType,
        minEtfCount: resMinCount,
        sortBy: resSortBy,
        keyword: resKeyword,
      })
      .then(setResonance)
      .catch(() => {})
      .finally(() => setResLoading(false))
  }, [resMarket, lookback, resGroupId, resHoldingType, resMinCount, resSortBy, resKeyword, groups])

  return (
    <div className="space-y-6">
      {/* Reverse Lookup */}
      <section ref={lookupSectionRef} className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-5 space-y-4">
        <div>
          <h2 className="text-base font-semibold">個股 / 債券反向追蹤</h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            輸入代號、名稱或 ISIN（如 2330、台積電、7751、NVDA、Treasury），立即查詢哪些 ETF 持有該標的、合計股數與占發行股份比例
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <div className="relative flex-1 min-w-[220px]">
            <Search size={15} className="absolute left-3 top-2.5 text-slate-400" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && doSearch()}
              placeholder="輸入 2330 / 文曄 / 7751 / NVDA / AAPL / US TREASURY..."
              className="w-full pl-9 pr-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-sm"
            />
          </div>
          <select
            value={targetMarket}
            onChange={(e) => {
              const nextTm = e.target.value as 'AUTO' | 'TW' | 'US' | 'ALL'
              setTargetMarket(nextTm)
              if (query.trim()) doSearch(query, nextTm)
            }}
            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-2 text-xs font-medium"
            title="防止不同市場相同數字代碼混淆（例如台股 7751 竑騰 vs 日股 7751 佳能）"
          >
            <option value="AUTO">自動防混淆</option>
            <option value="TW">僅台股標的</option>
            <option value="US">僅美股標的</option>
            <option value="ALL">全部市場(含海外)</option>
          </select>
          <button
            onClick={() => doSearch()}
            disabled={searching}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-sm font-medium disabled:opacity-60"
          >
            {searching && <RefreshCw size={14} className="animate-spin" />}
            {searching ? '查詢中...' : '查詢'}
          </button>
          {['2330', '3036', 'NVDA', 'AAPL', 'TREASURY'].map((k) => (
            <button key={k} onClick={() => { setQuery(k); doSearch(k) }} className="px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-100 dark:hover:bg-slate-800">
              {k}
            </button>
          ))}
        </div>

        {searching && (
          <div className="flex items-center gap-2 rounded-lg border border-blue-500/30 bg-blue-500/10 px-3 py-2 text-xs text-blue-600 dark:text-blue-300">
            <RefreshCw size={13} className="animate-spin" />
            正在比對全市場 ETF 持股資料，請稍候...
          </div>
        )}
        {lookupErr && (
          <div className="rounded-lg bg-rose-500/15 text-rose-500 px-3 py-2 text-xs">{lookupErr}</div>
        )}

        {lookupRes && !searching && (
          <div className="space-y-4">
            {lookupRes.summary && (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-900/70 p-3.5">
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">
                    ETF 合計持有（{lookupRes.summary.target_ticker || ''} {lookupRes.summary.target_name || ''}）
                  </div>
                  <div className="text-lg font-bold tabular-nums mt-1">
                    {formatCompactQty(lookupRes.summary.total_combined_shares)} 股
                  </div>
                  <div className="text-[11px] text-slate-500 mt-0.5 tabular-nums">
                    {lookupRes.summary.market === 'TW' && (
                      <span className="mr-2">≈ {Math.round(lookupRes.summary.total_combined_shares / 1000).toLocaleString()} 張</span>
                    )}
                    精確 {lookupRes.summary.exact_etf_count} 檔
                    {lookupRes.summary.estimated_etf_count > 0 && ` · 估算 ${lookupRes.summary.estimated_etf_count} 檔`}
                  </div>
                </div>

                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-900/70 p-3.5">
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">公司已發行總股數</div>
                  <div className="text-lg font-bold tabular-nums mt-1">
                    {lookupRes.summary.issued_shares ? `${formatCompactQty(lookupRes.summary.issued_shares)} 股` : '尚無資料'}
                  </div>
                  <div className="text-[11px] text-slate-500 mt-0.5 tabular-nums">
                    {lookupRes.summary.issued_shares && lookupRes.summary.market === 'TW'
                      ? `≈ ${Math.round(lookupRes.summary.issued_shares / 1000).toLocaleString()} 張`
                      : 'TWSE / TPEx 官方股本'}
                  </div>
                </div>

                <div className="rounded-xl border border-blue-500/30 bg-blue-500/5 dark:bg-blue-500/10 p-3.5">
                  <div className="text-[11px] text-blue-600 dark:text-blue-300 font-medium">占發行股份比例</div>
                  <div className="text-lg font-bold tabular-nums text-blue-600 dark:text-blue-400 mt-1">
                    {lookupRes.summary.combined_pct_of_issued !== null && lookupRes.summary.combined_pct_of_issued !== undefined
                      ? `${Number(lookupRes.summary.combined_pct_of_issued).toFixed(2)}%`
                      : '-'}
                  </div>
                  {lookupRes.summary.combined_pct_of_issued !== null && lookupRes.summary.combined_pct_of_issued !== undefined && (
                    <div className="w-full h-1.5 rounded-full bg-slate-200 dark:bg-slate-800 mt-1.5 overflow-hidden">
                      <div
                        className="h-full bg-blue-500 rounded-full"
                        style={{ width: `${Math.min(100, Math.max(0.5, Number(lookupRes.summary.combined_pct_of_issued) * 2))}%` }}
                      />
                    </div>
                  )}
                  <div className="text-[11px] text-slate-500 mt-1 tabular-nums">
                    已揭露精確占比：{lookupRes.summary.exact_pct_of_issued !== null && lookupRes.summary.exact_pct_of_issued !== undefined ? `${Number(lookupRes.summary.exact_pct_of_issued).toFixed(2)}%` : '-'}
                  </div>
                </div>

                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-900/70 p-3.5">
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">估計合計市值 / 單期淨增減</div>
                  <div className="text-lg font-bold tabular-nums mt-1">
                    {lookupRes.summary.total_est_market_value ? formatCompactCurrency(lookupRes.summary.total_est_market_value, lookupRes.summary.currency || 'TWD') : '-'}
                  </div>
                  <div className={`text-[11px] mt-0.5 tabular-nums ${deltaTextClass(lookupRes.summary.total_delta_shares)}`}>
                    {lookupRes.summary.total_delta_shares !== null && lookupRes.summary.total_delta_shares !== undefined
                      ? `單期淨變動：${formatCompactQty(lookupRes.summary.total_delta_shares, true)} 股`
                      : (lookupRes.summary.latest_price ? `參考收盤價：${lookupRes.summary.latest_price}` : '尚無單期變動資料')}
                  </div>
                </div>
              </div>
            )}

            <div className="overflow-x-auto">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                <div className="text-xs text-slate-500">
                  找到 <b>{lookupRes.total}</b> 筆持有「{lookupRes.query}」的 ETF 紀錄
                  {lookupRes.target_market && (
                    <span className="ml-2 px-1.5 py-0.5 rounded bg-slate-200 dark:bg-slate-800 text-[10px]">
                      過濾：{lookupRes.target_market === 'TW' ? '僅台股' : lookupRes.target_market === 'US' ? '僅美股' : '全部市場'}
                    </span>
                  )}
                  {lookupRes.summary?.multi_target && (
                    <span className="ml-2 text-amber-500">（彙總卡統計出現最多的主標的：{lookupRes.summary.target_ticker} {lookupRes.summary.target_name}）</span>
                  )}
                </div>
                {lookupRes.matches.length > 0 && (
                  <button
                    onClick={() => downloadReverseLookupXlsxClient({ ...lookupRes, matches: sortedLookupMatches })}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium"
                  >
                    <Download size={12} /> 匯出 Excel
                  </button>
                )}
              </div>
              <table className="w-full text-xs">
                <thead className="bg-slate-50 dark:bg-slate-900 text-slate-500">
                  <tr>
                    <th className="text-left px-3 py-2 cursor-pointer select-none hover:text-blue-500 whitespace-nowrap" onClick={() => toggleLookupSort('etf_symbol')}>
                      ETF{renderSortIcon('etf_symbol')}
                    </th>
                    <th className="text-left px-3 py-2 cursor-pointer select-none hover:text-blue-500 whitespace-nowrap" onClick={() => toggleLookupSort('name')}>
                      成分標的{renderSortIcon('name')}
                    </th>
                    <th className="text-right px-3 py-2 cursor-pointer select-none hover:text-blue-500 whitespace-nowrap" onClick={() => toggleLookupSort('weight_pct')}>
                      最新權重{renderSortIcon('weight_pct')}
                    </th>
                    <th className="text-right px-3 py-2 cursor-pointer select-none hover:text-blue-500 whitespace-nowrap" onClick={() => toggleLookupSort('delta_weight_pct')}>
                      權重 Δ%{renderSortIcon('delta_weight_pct')}
                    </th>
                    <th className="text-right px-3 py-2 cursor-pointer select-none hover:text-blue-500 whitespace-nowrap" onClick={() => toggleLookupSort('qty')}>
                      持有數量{renderSortIcon('qty')}
                    </th>
                    <th className="text-right px-3 py-2 cursor-pointer select-none hover:text-blue-500 whitespace-nowrap" onClick={() => toggleLookupSort('pct_of_issued')}>
                      占發行股數{renderSortIcon('pct_of_issued')}
                    </th>
                    <th className="text-right px-3 py-2 cursor-pointer select-none hover:text-blue-500 whitespace-nowrap" onClick={() => toggleLookupSort('delta_qty')}>
                      數量增減{renderSortIcon('delta_qty')}
                    </th>
                    <th className="text-center px-3 py-2 cursor-pointer select-none hover:text-blue-500 whitespace-nowrap" onClick={() => toggleLookupSort('as_of_date')}>
                      基準日{renderSortIcon('as_of_date')}
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                  {sortedLookupMatches.map((m: any, i: number) => {
                    const displayQty = m.effective_qty ?? m.qty
                    return (
                      <tr key={`${m.etf_id}-${m.constituent_key}-${i}`} className="hover:bg-slate-50 dark:hover:bg-slate-900/50">
                        <td className="px-3 py-2">
                          <button onClick={() => onOpenDetail(m.etf_id)} className="text-blue-600 dark:text-blue-400 font-semibold hover:underline">
                            {m.etf_symbol}
                          </button>
                          <span className="ml-1.5 text-slate-500">{m.etf_name}</span>
                        </td>
                        <td className="px-3 py-2">{m.ticker ? `${m.ticker} ` : ''}{m.name}</td>
                        <td className="px-3 py-2 text-right tabular-nums font-medium">{Number(m.weight_pct).toFixed(2)}%</td>
                        <td className={`px-3 py-2 text-right tabular-nums ${deltaTextClass(m.delta_weight_pct)}`}>
                          {formatPct(m.delta_weight_pct, 2, true)}
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums">
                          {formatCompactQty(displayQty)}
                          {m.qty_is_estimated && (
                            <span className="ml-1 px-1 py-0.5 rounded bg-amber-500/15 text-amber-600 dark:text-amber-300 text-[10px]" title="依 ETF 規模 × 權重 ÷ 收盤價反推估算">估</span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums text-blue-600 dark:text-blue-400 font-medium">
                          {m.pct_of_issued !== null && m.pct_of_issued !== undefined ? `${Number(m.pct_of_issued).toFixed(3)}%` : '-'}
                        </td>
                        <td className={`px-3 py-2 text-right tabular-nums ${deltaTextClass(m.delta_qty)}`}>
                          {formatCompactQty(m.delta_qty, true)}
                        </td>
                        <td className="px-3 py-2 text-center text-slate-500">{m.as_of_date}</td>
                      </tr>
                    )
                  })}
                  {lookupRes.matches.length === 0 && (
                    <tr><td colSpan={8} className="text-center py-6 text-slate-400">查無符合的持有紀錄</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* Multi-ETF Consensus Resonance */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold flex items-center gap-2">
              多檔 ETF 共振買賣排行
              {resLoading && <RefreshCw size={14} className="animate-spin text-blue-500" />}
            </h2>
            <p className="text-xs text-slate-500">
              已納入比對的多期 ETF：{resonance?.compared_etfs ?? 0} 檔 · 點擊下方任一個股名稱可直接帶入上方反查明細
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select value={resGroupId} onChange={(e) => setResGroupId(e.target.value)} className="rounded-lg border border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300 px-2.5 py-1.5 font-medium">
              <option value="ALL">群組：全部 ETF</option>
              {groups.map((g) => (
                <option key={g.id} value={g.id}>群組：{g.name} ({g.items.length})</option>
              ))}
            </select>
            <select value={resMarket} onChange={(e) => setResMarket(e.target.value as any)} className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5">
              <option value="ALL">全部市場</option>
              <option value="TW">台股</option>
              <option value="US">美股</option>
            </select>
            <select value={resHoldingType} onChange={(e) => setResHoldingType(e.target.value as any)} className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5">
              <option value="ALL">全部資產</option>
              <option value="EQUITY">僅股票</option>
              <option value="BOND">僅債券</option>
            </select>
            <select value={lookback} onChange={(e) => setLookback(Number(e.target.value))} className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5">
              <option value={7}>近 7 天</option>
              <option value={14}>近 14 天</option>
              <option value={30}>近 30 天</option>
              <option value={90}>近 90 天</option>
            </select>
            <select value={resMinCount} onChange={(e) => setResMinCount(Number(e.target.value))} className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5">
              <option value={1}>門檻：≥ 1 檔</option>
              <option value={2}>門檻：≥ 2 檔</option>
              <option value={3}>門檻：≥ 3 檔</option>
              <option value={5}>門檻：≥ 5 檔</option>
            </select>
            <select value={resSortBy} onChange={(e) => setResSortBy(e.target.value as any)} className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5">
              <option value="etf_count">排序：依共振檔數</option>
              <option value="flow">排序：依估計買賣金額</option>
            </select>
            <input
              value={resKeyword}
              onChange={(e) => setResKeyword(e.target.value)}
              placeholder="篩選代號/名稱..."
              className="w-32 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
            <h3 className={`text-sm font-semibold flex items-center gap-1.5 mb-3 ${upText}`}>
              <TrendingUp size={16} /> 同步加碼 / 新納入共振榜
            </h3>
            <div className="space-y-2 max-h-[420px] overflow-y-auto">
              {(resonance?.consensus_buys || []).map((b: any) => (
                <div key={b.constituent_key} className="rounded-lg bg-slate-50 dark:bg-slate-900 px-3 py-2 text-xs space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <button onClick={() => jumpToLookup(b.ticker || b.name)} className="font-semibold text-left hover:text-blue-500 hover:underline">
                      {b.ticker ? `${b.ticker} ` : ''}{b.name}
                    </button>
                    <span className={`font-semibold tabular-nums shrink-0 ${upText}`}>{b.etf_count} 檔同步買進</span>
                  </div>
                  <div className="flex items-center justify-between text-slate-500 gap-2">
                    <div className="flex flex-wrap gap-1">
                      {b.etfs.map((x: any) => <span key={x.symbol} className="px-1.5 py-0.5 rounded bg-slate-200 dark:bg-slate-800 text-[10px]">{x.symbol}</span>)}
                    </div>
                    <span className="tabular-nums shrink-0">{b.total_est_flow_twd ? formatCompactCurrency(b.total_est_flow_twd, 'TWD', true) : ''}</span>
                  </div>
                </div>
              ))}
              {(!resonance?.consensus_buys || resonance.consensus_buys.length === 0) && (
                <div className="text-xs text-slate-400 py-6 text-center">無符合條件的共振加碼紀錄（可調降最少共振門檻或切換群組）</div>
              )}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
            <h3 className={`text-sm font-semibold flex items-center gap-1.5 mb-3 ${downText}`}>
              <TrendingDown size={16} /> 同步減碼 / 剔除共振榜
            </h3>
            <div className="space-y-2 max-h-[420px] overflow-y-auto">
              {(resonance?.consensus_sells || []).map((s: any) => (
                <div key={s.constituent_key} className="rounded-lg bg-slate-50 dark:bg-slate-900 px-3 py-2 text-xs space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <button onClick={() => jumpToLookup(s.ticker || s.name)} className="font-semibold text-left hover:text-blue-500 hover:underline">
                      {s.ticker ? `${s.ticker} ` : ''}{s.name}
                    </button>
                    <span className={`font-semibold tabular-nums shrink-0 ${downText}`}>{s.etf_count} 檔同步減碼</span>
                  </div>
                  <div className="flex items-center justify-between text-slate-500 gap-2">
                    <div className="flex flex-wrap gap-1">
                      {s.etfs.map((x: any) => <span key={x.symbol} className="px-1.5 py-0.5 rounded bg-slate-200 dark:bg-slate-800 text-[10px]">{x.symbol}</span>)}
                    </div>
                    <span className="tabular-nums shrink-0">{s.total_est_flow_twd ? formatCompactCurrency(s.total_est_flow_twd, 'TWD', true) : ''}</span>
                  </div>
                </div>
              ))}
              {(!resonance?.consensus_sells || resonance.consensus_sells.length === 0) && (
                <div className="text-xs text-slate-400 py-6 text-center">無符合條件的共振減碼紀錄（可調降最少共振門檻或切換群組）</div>
              )}
            </div>
          </div>
        </div>
      </section>
    </div>
  )
}
