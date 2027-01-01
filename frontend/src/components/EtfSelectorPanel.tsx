import React, { useEffect, useMemo, useState } from 'react'
import { ArrowRight, Check, FolderCog, Save, Search, Trash2, X } from 'lucide-react'
import type { EtfItem, WatchlistGroup } from '../types'

const ETF_SELECTOR_STATE_KEY = 'etf_overlap_selector_ui_state_v1'
function readSavedSelectorState(): Record<string, any> {
  try {
    const raw = sessionStorage.getItem(ETF_SELECTOR_STATE_KEY)
    return raw ? JSON.parse(raw) : {}
  } catch {
    return {}
  }
}

const QUICK_PRESETS: { label: string; symbols: string[] }[] = [
  { label: '高股息熱區', symbols: ['0056', '00878', '00919', '00940', '00713'] },
  { label: '市值型對決', symbols: ['0050', '006208', '00922', '009816'] },
  { label: '主動台股', symbols: ['00981A', '00403A', '00980A', '00982A', '00985A'] },
  { label: '台美股債', symbols: ['0050', '00679B', 'VOO', 'AGG'] },
]

interface EtfSelectorPanelProps {
  etfs: EtfItem[]
  groups: WatchlistGroup[]
  selectedIds: number[]
  onChangeSelected: (ids: number[]) => void
  onSendToPortfolio?: (ids: number[]) => void
  onOpenGroupManager?: () => void
  onSaveSelectedAsGroup?: () => void
}

export function EtfSelectorPanel({
  etfs,
  groups,
  selectedIds,
  onChangeSelected,
  onSendToPortfolio,
  onOpenGroupManager,
  onSaveSelectedAsGroup,
}: EtfSelectorPanelProps) {
  const initialUi = useMemo(() => readSavedSelectorState(), [])
  const [search, setSearch] = useState<string>(typeof initialUi.search === 'string' ? initialUi.search : '')
  const [marketFilter, setMarketFilter] = useState<'ALL' | 'TW' | 'US'>(
    initialUi.marketFilter === 'TW' || initialUi.marketFilter === 'US' ? initialUi.marketFilter : 'ALL',
  )
  const [classFilter, setClassFilter] = useState<'ALL' | 'EQUITY' | 'BOND'>(
    initialUi.classFilter === 'EQUITY' || initialUi.classFilter === 'BOND' ? initialUi.classFilter : 'ALL',
  )
  const [hideFutures, setHideFutures] = useState<boolean>(
    typeof initialUi.hideFutures === 'boolean' ? initialUi.hideFutures : true,
  )
  const [groupFilterId, setGroupFilterId] = useState<string>(
    typeof initialUi.groupFilterId === 'string' && initialUi.groupFilterId ? initialUi.groupFilterId : 'ALL',
  )

  useEffect(() => {
    try {
      sessionStorage.setItem(
        ETF_SELECTOR_STATE_KEY,
        JSON.stringify({ search, marketFilter, classFilter, hideFutures, groupFilterId }),
      )
    } catch {
      // ignore storage quota errors
    }
  }, [search, marketFilter, classFilter, hideFutures, groupFilterId])

  const eligibleEtfs = useMemo(() => etfs.filter((e) => e.snapshot_count > 0), [etfs])
  const etfById = useMemo(() => {
    const m = new Map<number, EtfItem>()
    for (const e of etfs) m.set(e.id, e)
    return m
  }, [etfs])
  const etfBySym = useMemo(() => {
    const m = new Map<string, EtfItem>()
    for (const e of eligibleEtfs) m.set(e.symbol.toUpperCase(), e)
    return m
  }, [eligibleEtfs])

  const activeGroup = useMemo(
    () => (groupFilterId === 'ALL' ? null : groups.find((g) => g.id === groupFilterId) || null),
    [groups, groupFilterId],
  )

  const candidates = useMemo(() => {
    const q = search.trim().toLowerCase()
    const gSet = activeGroup ? new Set(activeGroup.items.map((i) => i.symbol.toUpperCase())) : null
    return eligibleEtfs.filter((e) => {
      if (gSet && !gSet.has(e.symbol.toUpperCase())) return false
      if (marketFilter !== 'ALL' && e.market !== marketFilter) return false
      if (classFilter !== 'ALL' && e.asset_class !== classFilter) return false
      if (hideFutures && e.is_futures_or_leveraged) return false
      if (q && !`${e.symbol} ${e.name} ${e.issuer}`.toLowerCase().includes(q)) return false
      return true
    })
  }, [eligibleEtfs, activeGroup, marketFilter, classFilter, hideFutures, search])

  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds])

  const toggleId = (id: number) => {
    onChangeSelected(selectedSet.has(id) ? selectedIds.filter((x) => x !== id) : [...selectedIds, id])
  }

  const applySymbols = (symbols: string[]) => {
    const ids = symbols
      .map((s) => etfBySym.get(s.toUpperCase())?.id)
      .filter((id): id is number => typeof id === 'number')
    if (ids.length > 0) onChangeSelected(Array.from(new Set(ids)))
  }

  const loadActiveGroup = () => {
    if (!activeGroup) return
    applySymbols(activeGroup.items.map((i) => i.symbol))
  }

  return (
    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4 space-y-3">
      {/* Selected Cart */}
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-slate-200 dark:border-slate-800">
        <div className="flex flex-wrap items-center gap-1.5 flex-1 min-w-0">
          <span className="text-xs font-semibold text-slate-600 dark:text-slate-300 mr-1">
            已選 {selectedIds.length} 檔：
          </span>
          {selectedIds.length === 0 && (
            <span className="text-xs text-slate-400">請從下方搜尋或點選群組範本（至少 2 檔）</span>
          )}
          {selectedIds.map((id) => {
            const e = etfById.get(id)
            if (!e) return null
            return (
              <span
                key={id}
                className="inline-flex items-center gap-1 pl-2.5 pr-1.5 py-0.5 rounded-full bg-blue-600 text-white text-xs font-medium"
              >
                {e.symbol}
                <button
                  onClick={() => toggleId(id)}
                  className="hover:bg-blue-700 rounded-full p-0.5"
                  aria-label={`移除 ${e.symbol}`}
                >
                  <X size={11} />
                </button>
              </span>
            )
          })}
        </div>
        <div className="flex items-center gap-2 shrink-0 text-xs">
          {selectedIds.length > 0 && onSaveSelectedAsGroup && (
            <button
              onClick={onSaveSelectedAsGroup}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-sky-500/40 bg-sky-500/10 text-sky-600 dark:text-sky-300 hover:bg-sky-500/20 font-medium"
            >
              <Save size={12} /> 存為新群組
            </button>
          )}
          {selectedIds.length > 0 && (
            <button
              onClick={() => onChangeSelected([])}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-300 dark:border-slate-700 text-slate-500 hover:text-rose-500 hover:border-rose-500/40"
            >
              <Trash2 size={12} /> 清空
            </button>
          )}
          {onSendToPortfolio && selectedIds.length >= 1 && (
            <button
              onClick={() => onSendToPortfolio(selectedIds)}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white font-medium"
            >
              送至組合透視 <ArrowRight size={12} />
            </button>
          )}
        </div>
      </div>

      {/* Watchlist groups & built-in presets */}
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <span className="text-slate-400 mr-1">快速範本：</span>
        {QUICK_PRESETS.map((p) => (
          <button
            key={p.label}
            onClick={() => applySymbols(p.symbols)}
            className="px-2.5 py-1 rounded-lg border border-sky-500/40 bg-sky-500/10 text-sky-600 dark:text-sky-300 hover:bg-sky-500/20 font-medium"
          >
            {p.label}
          </button>
        ))}
        <span className="mx-1 text-slate-300 dark:text-slate-700">|</span>
        <span className="text-slate-400 mr-1">篩選群組：</span>
        <button
          onClick={() => setGroupFilterId('ALL')}
          className={`px-2.5 py-1 rounded-full border ${groupFilterId === 'ALL' ? 'bg-slate-800 dark:bg-slate-200 text-white dark:text-slate-900 border-transparent font-semibold' : 'border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300'}`}
        >
          全部 ({eligibleEtfs.length})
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
        {activeGroup && (
          <button
            onClick={loadActiveGroup}
            className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-medium ml-1"
          >
            載入整組
          </button>
        )}
        {onOpenGroupManager && (
          <button
            onClick={onOpenGroupManager}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-sky-500/40 bg-sky-500/10 text-sky-600 dark:text-sky-300 hover:bg-sky-500/20 font-medium ml-auto"
          >
            <FolderCog size={12} /> 管理 / 新增群組
          </button>
        )}
      </div>

      {/* Search & multi-filters */}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <div className="relative flex-1 min-w-[200px] max-w-sm">
          <Search size={13} className="absolute left-2.5 top-2 text-slate-400" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="搜尋代號、名稱或發行商（如 00878、元大、QQQ）..."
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
        <label className="inline-flex items-center gap-1 cursor-pointer text-slate-600 dark:text-slate-300 ml-1">
          <input type="checkbox" checked={hideFutures} onChange={(e) => setHideFutures(e.target.checked)} className="rounded" />
          隱藏期貨/槓反
        </label>
        <span className="text-slate-400 ml-auto">符合 {candidates.length} 檔</span>
      </div>

      {/* Scrollable compact candidate grid */}
      <div className="max-h-56 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-800 p-2 bg-slate-50/60 dark:bg-slate-950/40">
        {candidates.length === 0 ? (
          <div className="text-center py-6 text-xs text-slate-400">找不到符合條件且已同步持股的 ETF</div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-1.5">
            {candidates.slice(0, 240).map((e) => {
              const checked = selectedSet.has(e.id)
              return (
                <button
                  key={e.id}
                  onClick={() => toggleId(e.id)}
                  className={`flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg border text-left text-xs transition ${
                    checked
                      ? 'border-blue-500 bg-blue-500/15 text-blue-700 dark:text-blue-200'
                      : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:border-blue-400'
                  }`}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span className="font-semibold tabular-nums text-blue-600 dark:text-blue-400">{e.symbol}</span>
                      <span className={`px-1 rounded text-[10px] ${e.market === 'TW' ? 'bg-sky-500/15 text-sky-600 dark:text-sky-300' : 'bg-indigo-500/15 text-indigo-500 dark:text-indigo-300'}`}>
                        {e.market}
                      </span>
                      <span className="text-[10px] text-slate-400">{e.total_holdings ?? 0}檔</span>
                    </div>
                    <div className="text-[11px] text-slate-500 dark:text-slate-400 truncate">{e.name}</div>
                  </div>
                  <div className={`w-4 h-4 rounded flex items-center justify-center shrink-0 border ${checked ? 'bg-blue-600 border-blue-600 text-white' : 'border-slate-300 dark:border-slate-700'}`}>
                    {checked && <Check size={11} />}
                  </div>
                </button>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}
