import React, { useEffect, useState } from 'react'
import { Search, TrendingDown, TrendingUp } from 'lucide-react'
import { api } from '../api/client'
import { useTheme } from '../contexts/ThemeContext'
import { formatCompactCurrency, formatCompactQty, formatPct } from '../utils/format'

export function StockLookupPage({ onOpenDetail }: { onOpenDetail: (id: number) => void }) {
  const { deltaTextClass, upText, downText } = useTheme()
  const [query, setQuery] = useState('')
  const [lookupRes, setLookupRes] = useState<any>(null)
  const [resMarket, setResMarket] = useState<'ALL' | 'TW' | 'US'>('ALL')
  const [lookback, setLookback] = useState(14)
  const [resonance, setResonance] = useState<any>(null)

  const doSearch = async (qStr?: string) => {
    const q = (qStr ?? query).trim()
    if (!q) return
    const res = await api.reverseLookup(q)
    setLookupRes(res)
  }

  useEffect(() => {
    api.getResonance(resMarket, lookback).then(setResonance).catch(() => {})
  }, [resMarket, lookback])

  return (
    <div className="space-y-6">
      {/* Reverse Lookup */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-5 space-y-4">
        <div>
          <h2 className="text-base font-semibold">個股 / 債券反向追蹤</h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">輸入代號、名稱或 ISIN（如 2330、台積電、NVDA、Treasury），立即查詢哪些 ETF 持有該標的</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <div className="relative flex-1 min-w-[240px]">
            <Search size={15} className="absolute left-3 top-2.5 text-slate-400" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && doSearch()}
              placeholder="輸入 2330 / 台積電 / NVDA / AAPL / US TREASURY..."
              className="w-full pl-9 pr-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-sm"
            />
          </div>
          <button onClick={() => doSearch()} className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-sm font-medium">
            查詢
          </button>
          {['2330', 'NVDA', 'AAPL', 'TREASURY'].map((k) => (
            <button key={k} onClick={() => { setQuery(k); doSearch(k) }} className="px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-100 dark:hover:bg-slate-800">
              {k}
            </button>
          ))}
        </div>

        {lookupRes && (
          <div className="overflow-x-auto">
            <div className="text-xs text-slate-500 mb-2">找到 <b>{lookupRes.total}</b> 筆持有「{lookupRes.query}」的 ETF 紀錄</div>
            <table className="w-full text-xs">
              <thead className="bg-slate-50 dark:bg-slate-900 text-slate-500">
                <tr>
                  <th className="text-left px-3 py-2">ETF</th>
                  <th className="text-left px-3 py-2">成分標的</th>
                  <th className="text-right px-3 py-2">最新權重</th>
                  <th className="text-right px-3 py-2">權重 Δ%</th>
                  <th className="text-right px-3 py-2">持有數量</th>
                  <th className="text-right px-3 py-2">數量增減</th>
                  <th className="text-center px-3 py-2">基準日</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {lookupRes.matches.map((m: any, i: number) => (
                  <tr key={`${m.etf_id}-${m.constituent_key}-${i}`} className="hover:bg-slate-50 dark:hover:bg-slate-900/50">
                    <td className="px-3 py-2">
                      <button onClick={() => onOpenDetail(m.etf_id)} className="text-blue-600 dark:text-blue-400 font-semibold hover:underline">
                        {m.etf_symbol}
                      </button>
                      <span className="ml-1.5 text-slate-500">{m.etf_name}</span>
                    </td>
                    <td className="px-3 py-2">{m.ticker ? `${m.ticker} ` : ''}{m.name}</td>
                    <td className="px-3 py-2 text-right tabular-nums font-medium">{m.weight_pct.toFixed(2)}%</td>
                    <td className={`px-3 py-2 text-right tabular-nums ${deltaTextClass(m.delta_weight_pct)}`}>
                      {formatPct(m.delta_weight_pct, 2, true)}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">{formatCompactQty(m.qty)}</td>
                    <td className={`px-3 py-2 text-right tabular-nums ${deltaTextClass(m.delta_qty)}`}>
                      {formatCompactQty(m.delta_qty, true)}
                    </td>
                    <td className="px-3 py-2 text-center text-slate-500">{m.as_of_date}</td>
                  </tr>
                ))}
                {lookupRes.matches.length === 0 && (
                  <tr><td colSpan={7} className="text-center py-6 text-slate-400">查無符合的持有紀錄</td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Multi-ETF Consensus Resonance */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold">多檔 ETF 共振買賣排行</h2>
            <p className="text-xs text-slate-500">已納入比對的多期 ETF：{resonance?.compared_etfs ?? 0} 檔</p>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <select value={resMarket} onChange={(e) => setResMarket(e.target.value as any)} className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5">
              <option value="ALL">全部市場</option>
              <option value="TW">台股</option>
              <option value="US">美股</option>
            </select>
            <select value={lookback} onChange={(e) => setLookback(Number(e.target.value))} className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5">
              <option value={7}>近 7 天</option>
              <option value={14}>近 14 天</option>
              <option value={30}>近 30 天</option>
              <option value={90}>近 90 天</option>
            </select>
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
                  <div className="flex items-center justify-between">
                    <span className="font-semibold">{b.ticker ? `${b.ticker} ` : ''}{b.name}</span>
                    <span className={`font-semibold tabular-nums ${upText}`}>{b.etf_count} 檔同步買進</span>
                  </div>
                  <div className="flex items-center justify-between text-slate-500">
                    <div className="flex flex-wrap gap-1">
                      {b.etfs.map((x: any) => <span key={x.symbol} className="px-1.5 py-0.5 rounded bg-slate-200 dark:bg-slate-800 text-[10px]">{x.symbol}</span>)}
                    </div>
                    <span className="tabular-nums">{b.total_est_flow_twd ? formatCompactCurrency(b.total_est_flow_twd, 'TWD', true) : ''}</span>
                  </div>
                </div>
              ))}
              {(!resonance?.consensus_buys || resonance.consensus_buys.length === 0) && (
                <div className="text-xs text-slate-400 py-6 text-center">尚無多期比對資料可計算共振加碼（請每日累積或使用美股歷史回補）</div>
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
                  <div className="flex items-center justify-between">
                    <span className="font-semibold">{s.ticker ? `${s.ticker} ` : ''}{s.name}</span>
                    <span className={`font-semibold tabular-nums ${downText}`}>{s.etf_count} 檔同步減碼</span>
                  </div>
                  <div className="flex items-center justify-between text-slate-500">
                    <div className="flex flex-wrap gap-1">
                      {s.etfs.map((x: any) => <span key={x.symbol} className="px-1.5 py-0.5 rounded bg-slate-200 dark:bg-slate-800 text-[10px]">{x.symbol}</span>)}
                    </div>
                    <span className="tabular-nums">{s.total_est_flow_twd ? formatCompactCurrency(s.total_est_flow_twd, 'TWD', true) : ''}</span>
                  </div>
                </div>
              ))}
              {(!resonance?.consensus_sells || resonance.consensus_sells.length === 0) && (
                <div className="text-xs text-slate-400 py-6 text-center">尚無多期比對資料可計算共振減碼</div>
              )}
            </div>
          </div>
        </div>
      </section>
    </div>
  )
}
