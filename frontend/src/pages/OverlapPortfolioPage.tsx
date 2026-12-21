import React, { useEffect, useState } from 'react'
import { Download, Plus, Trash2 } from 'lucide-react'
import { api } from '../api/client'
import { OverlapHeatmapChart, SimpleBarChart, SimplePieChart } from '../components/charts/AnalysisCharts'
import { formatCompactCurrency } from '../utils/format'
import type { EtfItem, PortfolioItemInput } from '../types'

export function OverlapPortfolioPage({ etfs, fxRate }: { etfs: EtfItem[]; fxRate: number }) {
  const [tab, setTab] = useState<'overlap' | 'portfolio'>('overlap')

  // Overlap state
  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [overlapRes, setOverlapRes] = useState<any>(null)
  const [activePair, setActivePair] = useState<any>(null)

  // Portfolio state
  const [items, setItems] = useState<PortfolioItemInput[]>([])
  const [displayCcy, setDisplayCcy] = useState<'TWD' | 'USD'>('TWD')
  const [excludeCash, setExcludeCash] = useState(false)
  const [lookthrough, setLookthrough] = useState<any>(null)
  const [pfMsg, setPfMsg] = useState('')

  useEffect(() => {
    const withData = etfs.filter((e) => e.snapshot_count > 0)
    if (selectedIds.length === 0 && withData.length >= 2) {
      setSelectedIds(withData.slice(0, 5).map((e) => e.id))
    }
    api.getPortfolio().then((saved) => {
      if (saved.length > 0) {
        setItems(
          saved.map((s) => ({
            etf_id: s.etf_id,
            input_mode: s.input_mode,
            weight_pct: s.weight_pct,
            amount_native: s.amount_native,
            currency: s.currency,
          })),
        )
      } else if (etfs.length >= 2) {
        const e1 = etfs.find((x) => x.symbol === '0050') || etfs[0]
        const e2 = etfs.find((x) => x.symbol === 'QQQ') || etfs[1]
        setItems([
          { etf_id: e1.id, input_mode: 'AMOUNT', weight_pct: 50, amount_native: 500000, currency: e1.currency },
          { etf_id: e2.id, input_mode: 'AMOUNT', weight_pct: 50, amount_native: 15000, currency: e2.currency },
        ])
      }
    }).catch(() => {})
  }, [etfs.length])

  const runOverlap = async () => {
    if (selectedIds.length < 2) return
    const res = await api.getOverlap(selectedIds, true)
    setOverlapRes(res)
    setActivePair(res.pairs?.[0] || null)
  }

  useEffect(() => {
    if (tab === 'overlap' && selectedIds.length >= 2) runOverlap()
  }, [tab, selectedIds])

  const calcPortfolio = async () => {
    if (items.length === 0) return
    const res = await api.runLookthrough(items, displayCcy, excludeCash)
    setLookthrough(res)
  }

  useEffect(() => {
    if (tab === 'portfolio' && items.length > 0) calcPortfolio()
  }, [tab, displayCcy, excludeCash])

  const toggleEtf = (id: number) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))
  }

  const addPortfolioRow = () => {
    if (!etfs[0]) return
    setItems((prev) => [...prev, { etf_id: etfs[0].id, input_mode: 'AMOUNT', weight_pct: 0, amount_native: 100000, currency: etfs[0].currency }])
  }

  const updateRow = (idx: number, patch: Partial<PortfolioItemInput>) => {
    setItems((prev) => prev.map((r, i) => (i === idx ? { ...r, ...patch } : r)))
  }

  const savePf = async () => {
    await api.savePortfolio(items)
    setPfMsg('投資組合已儲存至本機資料庫')
    await calcPortfolio()
    setTimeout(() => setPfMsg(''), 3000)
  }

  return (
    <div className="space-y-5">
      <div className="flex gap-2 border-b border-slate-200 dark:border-slate-800 pb-3">
        <button onClick={() => setTab('overlap')} className={`px-4 py-2 rounded-lg text-sm font-medium ${tab === 'overlap' ? 'bg-blue-600 text-white' : 'bg-slate-200/70 dark:bg-slate-800 text-slate-600 dark:text-slate-300'}`}>
          跨 ETF 持股重疊矩陣
        </button>
        <button onClick={() => setTab('portfolio')} className={`px-4 py-2 rounded-lg text-sm font-medium ${tab === 'portfolio' ? 'bg-blue-600 text-white' : 'bg-slate-200/70 dark:bg-slate-800 text-slate-600 dark:text-slate-300'}`}>
          個人投資組合透視（跨幣別換算）
        </button>
      </div>

      {tab === 'overlap' && (
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
            <div className="text-xs text-slate-500 dark:text-slate-400 mb-2">選擇欲比對的 ETF（至少 2 檔，僅顯示已有快照之標的）：</div>
            <div className="flex flex-wrap gap-2">
              {etfs.filter((e) => e.snapshot_count > 0).map((e) => (
                <button
                  key={e.id}
                  onClick={() => toggleEtf(e.id)}
                  className={`px-3 py-1 rounded-full text-xs font-medium border ${
                    selectedIds.includes(e.id)
                      ? 'bg-blue-600 text-white border-blue-600'
                      : 'border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300'
                  }`}
                >
                  {e.symbol} {e.name}
                </button>
              ))}
            </div>
          </div>

          {overlapRes && overlapRes.etfs?.length >= 2 && (
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
                <h3 className="text-sm font-semibold mb-2">加權重疊率熱力圖（Σ min(w_A, w_B)）</h3>
                <OverlapHeatmapChart
                  labels={overlapRes.etfs.map((e: any) => e.symbol)}
                  matrix={overlapRes.matrix}
                  onSelectCell={(i, j) => {
                    if (i === j) return
                    const a = overlapRes.etfs[i].symbol
                    const b = overlapRes.etfs[j].symbol
                    const found = overlapRes.pairs.find((p: any) => (p.etf_a === a && p.etf_b === b) || (p.etf_a === b && p.etf_b === a))
                    if (found) setActivePair(found)
                  }}
                />
              </div>

              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold">
                    {activePair ? `${activePair.etf_a} × ${activePair.etf_b} 共同重倉（${activePair.shared_count} 檔，重疊 ${activePair.overlap_pct}%）` : '點選熱力圖檢視共同成分'}
                  </h3>
                </div>
                {activePair && (
                  <div className="overflow-y-auto max-h-[340px]">
                    <table className="w-full text-xs">
                      <thead className="sticky top-0 bg-slate-50 dark:bg-slate-900 text-slate-500">
                        <tr>
                          <th className="text-left px-2 py-2">標的</th>
                          <th className="text-right px-2 py-2">{activePair.etf_a}</th>
                          <th className="text-right px-2 py-2">{activePair.etf_b}</th>
                          <th className="text-right px-2 py-2">重疊權重</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                        {activePair.top_shared.map((s: any) => (
                          <tr key={s.constituent_key}>
                            <td className="px-2 py-1.5">{s.ticker || ''} {s.name}</td>
                            <td className="px-2 py-1.5 text-right tabular-nums">{s.weight_a.toFixed(2)}%</td>
                            <td className="px-2 py-1.5 text-right tabular-nums">{s.weight_b.toFixed(2)}%</td>
                            <td className="px-2 py-1.5 text-right tabular-nums font-semibold text-blue-500">{s.overlap_weight.toFixed(2)}%</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {tab === 'portfolio' && (
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-sm font-semibold">設定持有部位（目前換算匯率：1 USD = {fxRate.toFixed(2)} TWD）</div>
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <select value={displayCcy} onChange={(e) => setDisplayCcy(e.target.value as any)} className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5">
                  <option value="TWD">統一換算台幣 (TWD)</option>
                  <option value="USD">統一換算美金 (USD)</option>
                </select>
                <label className="inline-flex items-center gap-1 cursor-pointer">
                  <input type="checkbox" checked={excludeCash} onChange={(e) => setExcludeCash(e.target.checked)} /> 排除現金
                </label>
                <button onClick={addPortfolioRow} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700">
                  <Plus size={13} /> 新增部位
                </button>
                <button onClick={calcPortfolio} className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white font-medium">試算透視</button>
                <button onClick={savePf} className="px-3 py-1.5 rounded-lg bg-blue-600 text-white font-medium">儲存組合</button>
                <button onClick={() => api.downloadPortfolioXlsx(items, displayCcy, excludeCash)} className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-medium">
                  <Download size={13} /> Excel
                </button>
              </div>
            </div>
            {pfMsg && <div className="text-xs text-emerald-500">{pfMsg}</div>}
            <div className="space-y-2">
              {items.map((row, idx) => (
                <div key={idx} className="grid grid-cols-12 gap-2 items-center text-xs">
                  <select
                    value={row.etf_id}
                    onChange={(e) => {
                      const chosen = etfs.find((x) => x.id === Number(e.target.value))
                      updateRow(idx, { etf_id: Number(e.target.value), currency: chosen?.currency || row.currency })
                    }}
                    className="col-span-5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5"
                  >
                    {etfs.map((e) => <option key={e.id} value={e.id}>{e.symbol} — {e.name} ({e.currency})</option>)}
                  </select>
                  <select value={row.input_mode} onChange={(e) => updateRow(idx, { input_mode: e.target.value as any })} className="col-span-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1.5">
                    <option value="AMOUNT">金額</option>
                    <option value="WEIGHT">權重%</option>
                  </select>
                  <input
                    type="number"
                    value={row.input_mode === 'AMOUNT' ? row.amount_native : row.weight_pct}
                    onChange={(e) => updateRow(idx, row.input_mode === 'AMOUNT' ? { amount_native: Number(e.target.value) } : { weight_pct: Number(e.target.value) })}
                    className="col-span-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 tabular-nums"
                  />
                  <span className="col-span-1 text-center text-slate-500">{row.input_mode === 'AMOUNT' ? row.currency : '%'}</span>
                  <button onClick={() => setItems((prev) => prev.filter((_, i) => i !== idx))} className="col-span-1 flex justify-center text-slate-400 hover:text-rose-500">
                    <Trash2 size={14} />
                  </button>
                </div>
              ))}
            </div>
          </div>

          {lookthrough && (
            <>
              <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
                  <div className="text-xs font-semibold mb-1">資產類別曝險（股 / 債 / 現金）</div>
                  <SimplePieChart data={lookthrough.asset_class_split.map((x: any) => ({ name: x.name, value: x.weight_pct }))} />
                </div>
                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
                  <div className="text-xs font-semibold mb-1">幣別曝險分布</div>
                  <SimplePieChart data={lookthrough.currency_split.map((x: any) => ({ name: x.name, value: x.weight_pct }))} />
                </div>
                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
                  <div className="text-xs font-semibold mb-1">前 15 大穿透產業分布</div>
                  <SimplePieChart data={lookthrough.sector_split.map((x: any) => ({ name: x.name, value: x.weight_pct }))} />
                </div>
              </div>

              <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
                  <div className="text-sm font-semibold mb-2">
                    穿透後真實前 15 大成分（總價值 {lookthrough.has_amount ? formatCompactCurrency(lookthrough.total_value, displayCcy) : '100%'}）
                  </div>
                  <SimpleBarChart
                    horizontal
                    height={380}
                    labels={lookthrough.holdings.slice(0, 15).map((h: any) => h.ticker || h.name.slice(0, 12))}
                    values={lookthrough.holdings.slice(0, 15).map((h: any) => h.effective_weight_pct)}
                  />
                </div>
                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4 overflow-y-auto max-h-[440px]">
                  <table className="w-full text-xs">
                    <thead className="sticky top-0 bg-slate-50 dark:bg-slate-900 text-slate-500">
                      <tr>
                        <th className="text-left px-2 py-2">標的</th>
                        <th className="text-right px-2 py-2">真實權重</th>
                        {lookthrough.has_amount && <th className="text-right px-2 py-2">折合 ({displayCcy})</th>}
                        <th className="text-left px-2 py-2">來源貢獻</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                      {lookthrough.holdings.slice(0, 50).map((h: any) => (
                        <tr key={h.constituent_key}>
                          <td className="px-2 py-1.5">
                            <div className="font-medium">{h.ticker || ''} {h.name}</div>
                            <div className="text-[10px] text-slate-400">{h.holding_type} · {h.currency}</div>
                          </td>
                          <td className="px-2 py-1.5 text-right tabular-nums font-semibold">{h.effective_weight_pct.toFixed(2)}%</td>
                          {lookthrough.has_amount && (
                            <td className="px-2 py-1.5 text-right tabular-nums">{formatCompactCurrency(h.effective_value, displayCcy)}</td>
                          )}
                          <td className="px-2 py-1.5 text-[10px] text-slate-500">
                            {h.sources.slice(0, 3).map((s: any) => `${s.symbol}(${s.contrib_pct.toFixed(2)}%)`).join(', ')}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  )
}
