import React, { useEffect, useMemo, useState } from 'react'
import { Download, FolderCog, FolderInput, Plus, Save, Trash2 } from 'lucide-react'
import { api } from '../api/client'
import { EtfPerformancePanel } from '../components/EtfPerformancePanel'
import { EtfSearchSelect } from '../components/EtfSearchSelect'
import { EtfSelectorPanel } from '../components/EtfSelectorPanel'
import { WatchlistManagerModal } from '../components/WatchlistManagerModal'
import { OverlapHeatmapChart, SimpleBarChart, SimplePieChart } from '../components/charts/AnalysisCharts'
import { formatCompactCurrency } from '../utils/format'
import type { EtfItem, PortfolioItemInput, WatchlistGroup } from '../types'

const OVERLAP_PAGE_STATE_KEY = 'etf_overlap_page_ui_state_v1'
function readSavedOverlapState(): Record<string, any> {
  try {
    const raw = localStorage.getItem(OVERLAP_PAGE_STATE_KEY)
    return raw ? JSON.parse(raw) : {}
  } catch {
    return {}
  }
}

export function OverlapPortfolioPage({ etfs, fxRate }: { etfs: EtfItem[]; fxRate: number }) {
  const initialUi = useMemo(() => readSavedOverlapState(), [])
  const [tab, setTab] = useState<'overlap' | 'portfolio' | 'performance'>(
    initialUi.tab === 'portfolio' || initialUi.tab === 'performance' ? initialUi.tab : 'overlap',
  )
  const [groups, setGroups] = useState<WatchlistGroup[]>([])
  const [managerOpen, setManagerOpen] = useState(false)

  // Overlap state (persisted across page navigation)
  const [selectedIds, setSelectedIds] = useState<number[]>(
    Array.isArray(initialUi.selectedIds)
      ? initialUi.selectedIds.filter((x: any): x is number => typeof x === 'number')
      : [],
  )
  const [hasUserSelection, setHasUserSelection] = useState<boolean>(Boolean(initialUi.hasUserSelection))
  const [activePairKey, setActivePairKey] = useState<string>(
    typeof initialUi.activePairKey === 'string' ? initialUi.activePairKey : '',
  )
  const [overlapRes, setOverlapRes] = useState<any>(null)
  const [activePair, setActivePair] = useState<any>(null)

  // Multi-portfolio state
  const [portfolioNames, setPortfolioNames] = useState<Array<{ portfolio_name: string; item_count: number }>>([])
  const [activePfName, setActivePfName] = useState<string>(
    typeof initialUi.activePfName === 'string' && initialUi.activePfName ? initialUi.activePfName : 'default',
  )
  const [items, setItems] = useState<PortfolioItemInput[]>([])
  const [displayCcy, setDisplayCcy] = useState<'TWD' | 'USD'>(initialUi.displayCcy === 'USD' ? 'USD' : 'TWD')
  const [excludeCash, setExcludeCash] = useState<boolean>(Boolean(initialUi.excludeCash))
  const [lookthrough, setLookthrough] = useState<any>(null)
  const [pfMsg, setPfMsg] = useState('')
  const [importGroupId, setImportGroupId] = useState('')

  useEffect(() => {
    try {
      localStorage.setItem(
        OVERLAP_PAGE_STATE_KEY,
        JSON.stringify({
          tab,
          selectedIds,
          hasUserSelection,
          activePairKey,
          displayCcy,
          excludeCash,
          activePfName,
        }),
      )
    } catch {
      // ignore storage quota errors
    }
  }, [tab, selectedIds, hasUserSelection, activePairKey, displayCcy, excludeCash, activePfName])

  const handleSelectedIdsChange = (ids: number[]) => {
    setHasUserSelection(true)
    setSelectedIds(ids)
  }

  const showPfMsg = (msg: string) => {
    setPfMsg(msg)
    setTimeout(() => setPfMsg(''), 3000)
  }

  const loadPortfolioNames = async () => {
    const names = await api.getPortfolioNames().catch(() => [])
    setPortfolioNames(names)
    return names
  }

  const loadPortfolioByName = async (name: string) => {
    setActivePfName(name)
    const saved = await api.getPortfolio(name).catch(() => [])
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
    } else if (etfs.length >= 2 && name === 'default') {
      const e1 = etfs.find((x) => x.symbol === '0050') || etfs[0]
      const e2 = etfs.find((x) => x.symbol === 'QQQ') || etfs[1]
      setItems([
        { etf_id: e1.id, input_mode: 'AMOUNT', weight_pct: 50, amount_native: 500000, currency: e1.currency },
        { etf_id: e2.id, input_mode: 'AMOUNT', weight_pct: 50, amount_native: 15000, currency: e2.currency },
      ])
    } else {
      setItems([])
    }
  }

  useEffect(() => {
    api.getWatchlists().then((r) => setGroups(r.groups || [])).catch(() => {})
    if (etfs.length === 0) return
    const validIdSet = new Set(etfs.filter((e) => e.snapshot_count > 0).map((e) => e.id))
    const withData = etfs.filter((e) => e.snapshot_count > 0)
    if (hasUserSelection) {
      const pruned = selectedIds.filter((id) => validIdSet.has(id))
      if (pruned.length !== selectedIds.length) {
        setSelectedIds(pruned)
      }
    } else if (selectedIds.length === 0 && withData.length >= 2) {
      const preferred = ['0056', '00878', '00919', '00940', '00713']
        .map((s) => withData.find((e) => e.symbol === s)?.id)
        .filter((x): x is number => typeof x === 'number')
      setSelectedIds(preferred.length >= 2 ? preferred : withData.slice(0, 5).map((e) => e.id))
    }
    loadPortfolioNames().then((names) => {
      const initial = names.some((n) => n.portfolio_name === activePfName)
        ? activePfName
        : (names[0]?.portfolio_name || 'default')
      loadPortfolioByName(initial)
    })
  }, [etfs.length])

  const runOverlap = async () => {
    if (selectedIds.length < 2) {
      setOverlapRes(null)
      setActivePair(null)
      return
    }
    const res = await api.getOverlap(selectedIds, true)
    setOverlapRes(res)
    const pairs: any[] = res.pairs || []
    let matched: any = null
    if (activePairKey && activePairKey.includes('::')) {
      const [pa, pb] = activePairKey.split('::')
      matched = pairs.find((p) => (p.etf_a === pa && p.etf_b === pb) || (p.etf_a === pb && p.etf_b === pa)) || null
    }
    setActivePair(matched || pairs[0] || null)
  }

  useEffect(() => {
    if (tab === 'overlap') runOverlap()
  }, [tab, selectedIds])

  const calcPortfolio = async (targetItems?: PortfolioItemInput[]) => {
    const list = targetItems ?? items
    if (list.length === 0) {
      setLookthrough(null)
      return
    }
    const res = await api.runLookthrough(list, displayCcy, excludeCash)
    setLookthrough(res)
  }

  useEffect(() => {
    if (tab === 'portfolio' && items.length > 0) calcPortfolio()
  }, [tab, displayCcy, excludeCash])

  const handleSaveSelectedAsGroup = async () => {
    if (selectedIds.length === 0) return
    const name = prompt('請輸入新群組名稱（將儲存至群組與名單管理中心）：', '')
    if (!name || !name.trim()) return
    const chosen = selectedIds
      .map((id) => etfs.find((e) => e.id === id))
      .filter((e): e is EtfItem => Boolean(e))
    const markets = new Set(chosen.map((e) => e.market))
    const newGroup: WatchlistGroup = {
      id: `custom_${Date.now()}`,
      name: name.trim(),
      market: markets.size === 1 ? (chosen[0].market as 'TW' | 'US') : 'MIX',
      description: '由重疊度頁面快速建立',
      is_preset: false,
      items: chosen.map((e) => ({
        symbol: e.symbol,
        market: e.market,
        name: e.name,
        category: e.asset_class === 'BOND' ? '債券型' : '股票型',
        note: '',
      })),
    }
    const next = [...groups, newGroup]
    setGroups(next)
    try {
      await api.saveWatchlists(next)
      showPfMsg(`已建立新群組「${newGroup.name}」（${newGroup.items.length} 檔）`)
    } catch (e: any) {
      showPfMsg(`儲存群組失敗：${e.message}`)
    }
  }

  const handleSendToPortfolio = (ids: number[]) => {
    if (ids.length === 0) return
    const eqW = Number((100 / ids.length).toFixed(2))
    const nextItems: PortfolioItemInput[] = ids
      .map((id) => etfs.find((e) => e.id === id))
      .filter((e): e is EtfItem => Boolean(e))
      .map((e) => ({
        etf_id: e.id,
        input_mode: 'WEIGHT',
        weight_pct: eqW,
        amount_native: 0,
        currency: e.currency,
      }))
    setItems(nextItems)
    setTab('portfolio')
    calcPortfolio(nextItems)
    showPfMsg(`已從重疊度帶入 ${nextItems.length} 檔（均分權重 ${eqW}%）`)
  }

  const handleImportGroup = (gid: string) => {
    setImportGroupId('')
    const g = groups.find((x) => x.id === gid)
    if (!g) return
    const matched = g.items
      .map((it) => etfs.find((e) => e.symbol.toUpperCase() === it.symbol.toUpperCase()))
      .filter((e): e is EtfItem => Boolean(e))
    if (matched.length === 0) {
      showPfMsg(`群組「${g.name}」無可比對標的`)
      return
    }
    const eqW = Number((100 / matched.length).toFixed(2))
    const nextItems: PortfolioItemInput[] = matched.map((e) => ({
      etf_id: e.id,
      input_mode: 'WEIGHT',
      weight_pct: eqW,
      amount_native: 0,
      currency: e.currency,
    }))
    setItems(nextItems)
    calcPortfolio(nextItems)
    showPfMsg(`已帶入群組「${g.name}」共 ${nextItems.length} 檔（均分 ${eqW}%）`)
  }

  const addPortfolioRow = () => {
    const first = etfs.find((e) => e.snapshot_count > 0) || etfs[0]
    if (!first) return
    setItems((prev) => [...prev, { etf_id: first.id, input_mode: 'AMOUNT', weight_pct: 0, amount_native: 100000, currency: first.currency }])
  }

  const updateRow = (idx: number, patch: Partial<PortfolioItemInput>) => {
    setItems((prev) => prev.map((r, i) => (i === idx ? { ...r, ...patch } : r)))
  }

  const savePf = async (targetName?: string) => {
    const name = (targetName ?? activePfName).trim() || 'default'
    await api.savePortfolio(items, name)
    setActivePfName(name)
    await loadPortfolioNames()
    await calcPortfolio()
    showPfMsg(`組合「${name}」已儲存（${items.length} 檔）`)
  }

  const savePfAs = async () => {
    const name = prompt('請輸入新投資組合名稱（例如：退休領息組、成長股債組）：', '')
    if (!name || !name.trim()) return
    await savePf(name.trim())
  }

  const deletePf = async () => {
    if (!confirm(`確定要刪除投資組合「${activePfName}」嗎？`)) return
    await api.deletePortfolio(activePfName)
    const names = await loadPortfolioNames()
    const nextName = names[0]?.portfolio_name || 'default'
    await loadPortfolioByName(nextName)
    showPfMsg(`已刪除組合「${activePfName}」`)
  }

  const allPfOptions = Array.from(
    new Set([activePfName, ...portfolioNames.map((n) => n.portfolio_name)]),
  )

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap gap-2 border-b border-slate-200 dark:border-slate-800 pb-3">
        <button onClick={() => setTab('overlap')} className={`px-4 py-2 rounded-lg text-sm font-medium ${tab === 'overlap' ? 'bg-blue-600 text-white' : 'bg-slate-200/70 dark:bg-slate-800 text-slate-600 dark:text-slate-300'}`}>
          跨 ETF 持股重疊矩陣
        </button>
        <button onClick={() => setTab('portfolio')} className={`px-4 py-2 rounded-lg text-sm font-medium ${tab === 'portfolio' ? 'bg-blue-600 text-white' : 'bg-slate-200/70 dark:bg-slate-800 text-slate-600 dark:text-slate-300'}`}>
          個人投資組合透視（跨幣別換算）
        </button>
        <button onClick={() => setTab('performance')} className={`px-4 py-2 rounded-lg text-sm font-medium ${tab === 'performance' ? 'bg-blue-600 text-white' : 'bg-slate-200/70 dark:bg-slate-800 text-slate-600 dark:text-slate-300'}`}>
          ETF 績效比較
        </button>
      </div>

      {tab === 'overlap' && (
        <div className="space-y-4">
          <EtfSelectorPanel
            etfs={etfs}
            groups={groups}
            selectedIds={selectedIds}
            onChangeSelected={handleSelectedIdsChange}
            onSendToPortfolio={handleSendToPortfolio}
            onOpenGroupManager={() => setManagerOpen(true)}
            onSaveSelectedAsGroup={handleSaveSelectedAsGroup}
          />

          {overlapRes && overlapRes.etfs?.length >= 2 ? (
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
                    if (found) {
                      setActivePair(found)
                      setActivePairKey(`${found.etf_a}::${found.etf_b}`)
                    }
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
          ) : (
            <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 p-8 text-center text-xs text-slate-400">
              請至少選取 2 檔已同步持股明細的 ETF，以產生跨 ETF 重疊率熱力圖。
            </div>
          )}
        </div>
      )}

      {tab === 'portfolio' && (
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4 space-y-3">
            {/* Saved portfolio manager bar */}
            <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-slate-200 dark:border-slate-800 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold text-slate-600 dark:text-slate-300">目前方案：</span>
                <select
                  value={activePfName}
                  onChange={(e) => loadPortfolioByName(e.target.value)}
                  className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 font-medium"
                >
                  {allPfOptions.map((n) => {
                    const cnt = portfolioNames.find((x) => x.portfolio_name === n)?.item_count
                    return (
                      <option key={n} value={n}>
                        {n}{cnt !== undefined ? ` (${cnt} 檔)` : ''}
                      </option>
                    )
                  })}
                </select>
                <button onClick={savePfAs} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800">
                  <Save size={12} /> 另存新方案
                </button>
                <button onClick={() => savePf()} className="px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium">
                  儲存組合
                </button>
                {portfolioNames.some((n) => n.portfolio_name === activePfName) && (
                  <button onClick={deletePf} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-rose-500/40 text-rose-500 hover:bg-rose-500/10">
                    <Trash2 size={12} /> 刪除
                  </button>
                )}
              </div>

              <div className="flex items-center gap-2">
                <FolderInput size={13} className="text-sky-500" />
                <select
                  value={importGroupId}
                  onChange={(e) => handleImportGroup(e.target.value)}
                  className="rounded-lg border border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300 px-2.5 py-1.5 font-medium"
                >
                  <option value="">從自訂群組批次帶入...</option>
                  {groups.map((g) => (
                    <option key={g.id} value={g.id}>{g.name} ({g.items.length} 檔)</option>
                  ))}
                </select>
                <button
                  onClick={() => setManagerOpen(true)}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  <FolderCog size={12} /> 管理群組
                </button>
              </div>
            </div>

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
                <button onClick={() => calcPortfolio()} className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white font-medium">試算透視</button>
                <button onClick={() => api.downloadPortfolioXlsx(items, displayCcy, excludeCash, activePfName, lookthrough)} className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-medium">
                  <Download size={13} /> Excel
                </button>
              </div>
            </div>
            {pfMsg && <div className="text-xs text-emerald-500 font-medium">{pfMsg}</div>}
            <div className="space-y-2">
              {items.map((row, idx) => (
                <div key={idx} className="grid grid-cols-12 gap-2 items-center text-xs">
                  <EtfSearchSelect
                    etfs={etfs}
                    value={row.etf_id}
                    onChange={(chosen) => updateRow(idx, { etf_id: chosen.id, currency: chosen.currency })}
                    className="col-span-5"
                  />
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
              {items.length === 0 && (
                <div className="text-center py-6 text-xs text-slate-400">目前方案尚無部位，請點「新增部位」或從右上角「自訂群組批次帶入」。</div>
              )}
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

      {tab === 'performance' && (
        <EtfPerformancePanel
          etfs={etfs}
          groups={groups}
          fxRate={fxRate}
          onOpenGroupManager={() => setManagerOpen(true)}
        />
      )}

      <WatchlistManagerModal
        open={managerOpen}
        etfs={etfs}
        groups={groups}
        onClose={() => setManagerOpen(false)}
        onChange={setGroups}
      />
    </div>
  )
}
