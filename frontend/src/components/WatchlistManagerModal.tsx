import React, { useEffect, useMemo, useRef, useState } from 'react'
import { ChevronDown, ChevronUp, Copy, Download, FolderCog, Plus, RotateCcw, Save, Trash2, Upload, X } from 'lucide-react'
import { api, IS_STATIC_MODE } from '../api/client'
import type { EtfItem, WatchlistEntry, WatchlistGroup } from '../types'

interface WatchlistManagerModalProps {
  open: boolean
  etfs: EtfItem[]
  groups: WatchlistGroup[]
  onClose: () => void
  onChange: (next: WatchlistGroup[]) => void
}

export function WatchlistManagerModal({ open, etfs, groups, onClose, onChange }: WatchlistManagerModalProps) {
  const [localGroups, setLocalGroups] = useState<WatchlistGroup[]>(groups)
  const [activeId, setActiveId] = useState<string>(groups[0]?.id || '')
  const [rightTab, setRightTab] = useState<'list' | 'import'>('list')
  const [selectedSyms, setSelectedSyms] = useState<Set<string>>(new Set())
  const [targetGroupId, setTargetGroupId] = useState<string>('')
  const [quickAdd, setQuickAdd] = useState('')
  const [batchText, setBatchText] = useState('')
  const [toast, setToast] = useState('')
  const jsonInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (open) {
      setLocalGroups(groups)
      if (groups.length > 0 && !groups.some((g) => g.id === activeId)) {
        setActiveId(groups[0].id)
      }
      const other = groups.find((g) => g.id !== activeId)
      if (other) setTargetGroupId(other.id)
      setSelectedSyms(new Set())
      setToast('')
    }
  }, [open, groups])

  const etfBySymbol = useMemo(() => {
    const m = new Map<string, EtfItem>()
    for (const e of etfs) m.set(e.symbol.toUpperCase(), e)
    return m
  }, [etfs])

  const activeGroup = localGroups.find((g) => g.id === activeId) || localGroups[0]

  const quickAddMatches = useMemo(() => {
    const q = quickAdd.trim().toLowerCase()
    if (!q) return []
    const existing = new Set((activeGroup?.items || []).map((i) => i.symbol.toUpperCase()))
    return etfs
      .filter((e) => !existing.has(e.symbol.toUpperCase()) && `${e.symbol} ${e.name}`.toLowerCase().includes(q))
      .slice(0, 8)
  }, [quickAdd, etfs, activeGroup])

  if (!open) return null

  const otherGroups = localGroups.filter((g) => g.id !== activeGroup?.id)
  const resolvedTargetId = otherGroups.some((g) => g.id === targetGroupId) ? targetGroupId : (otherGroups[0]?.id || '')

  const showToast = (msg: string) => {
    setToast(msg)
    setTimeout(() => setToast(''), 2500)
  }

  const persist = async (next: WatchlistGroup[], msg?: string) => {
    setLocalGroups(next)
    onChange(next)
    try {
      await api.saveWatchlists(next)
      if (msg) showToast(msg)
    } catch (e: any) {
      showToast(`儲存失敗：${e.message}`)
    }
  }

  const addGroup = () => {
    const id = `custom_${Date.now()}`
    const ng: WatchlistGroup = {
      id,
      name: `自訂群組 ${localGroups.length + 1}`,
      market: 'MIX',
      description: '自訂追蹤 ETF 名單',
      is_preset: false,
      items: [],
    }
    const next = [...localGroups, ng]
    setActiveId(id)
    setSelectedSyms(new Set())
    persist(next, '已新增群組')
  }

  const duplicateGroup = () => {
    if (!activeGroup) return
    const id = `copy_${Date.now()}`
    const ng: WatchlistGroup = {
      ...activeGroup,
      id,
      name: `${activeGroup.name} (副本)`,
      is_preset: false,
      items: activeGroup.items.map((x) => ({ ...x })),
    }
    setActiveId(id)
    persist([...localGroups, ng], '已複製群組')
  }

  const deleteGroup = () => {
    if (!activeGroup) return
    if (localGroups.length <= 1) {
      showToast('至少需保留 1 個群組')
      return
    }
    if (!confirm(`確定要刪除群組「${activeGroup.name}」嗎？`)) return
    const next = localGroups.filter((g) => g.id !== activeGroup.id)
    setActiveId(next[0]?.id || '')
    setSelectedSyms(new Set())
    persist(next, '已刪除群組')
  }

  const moveGroup = (idx: number, delta: number) => {
    const target = idx + delta
    if (target < 0 || target >= localGroups.length) return
    const next = [...localGroups]
    const tmp = next[idx]
    next[idx] = next[target]
    next[target] = tmp
    persist(next)
  }

  const resetDefaults = async () => {
    if (!confirm('確定要將所有群組還原為系統預設值嗎？')) return
    try {
      const res = await api.resetWatchlists()
      setLocalGroups(res.groups)
      onChange(res.groups)
      setActiveId(res.groups[0]?.id || '')
      setSelectedSyms(new Set())
      showToast('已還原預設群組')
    } catch (e: any) {
      showToast(`還原失敗：${e.message}`)
    }
  }

  const updateActiveGroup = (patch: Partial<WatchlistGroup>, toastMsg?: string) => {
    if (!activeGroup) return
    const next = localGroups.map((g) => (g.id === activeGroup.id ? { ...g, ...patch } : g))
    persist(next, toastMsg)
  }

  const updateItem = (sym: string, patch: Partial<WatchlistEntry>) => {
    if (!activeGroup) return
    const items = activeGroup.items.map((it) => (it.symbol === sym ? { ...it, ...patch } : it))
    updateActiveGroup({ items })
  }

  const removeItem = (sym: string) => {
    if (!activeGroup) return
    const items = activeGroup.items.filter((it) => it.symbol !== sym)
    const nextSel = new Set(selectedSyms)
    nextSel.delete(sym)
    setSelectedSyms(nextSel)
    updateActiveGroup({ items })
  }

  const addEtfToGroup = (e: EtfItem) => {
    if (!activeGroup) return
    if (activeGroup.items.some((i) => i.symbol === e.symbol)) return
    const entry: WatchlistEntry = {
      symbol: e.symbol,
      market: e.market,
      name: e.name,
      category: e.asset_class === 'BOND' ? '債券型' : '股票型',
      note: '',
    }
    updateActiveGroup({ items: [...activeGroup.items, entry] }, `已加入 ${e.symbol}`)
    setQuickAdd('')
  }

  const toggleSelect = (sym: string) => {
    setSelectedSyms((prev) => {
      const n = new Set(prev)
      if (n.has(sym)) n.delete(sym)
      else n.add(sym)
      return n
    })
  }

  const toggleSelectAll = () => {
    if (!activeGroup) return
    if (selectedSyms.size === activeGroup.items.length) setSelectedSyms(new Set())
    else setSelectedSyms(new Set(activeGroup.items.map((i) => i.symbol)))
  }

  const batchCopyOrMove = (move: boolean) => {
    if (!activeGroup || !resolvedTargetId || selectedSyms.size === 0) return
    const movingItems = activeGroup.items.filter((i) => selectedSyms.has(i.symbol))
    const next = localGroups.map((g) => {
      if (g.id === resolvedTargetId) {
        const exist = new Set(g.items.map((i) => i.symbol))
        const toAdd = movingItems.filter((i) => !exist.has(i.symbol)).map((i) => ({ ...i }))
        return { ...g, items: [...g.items, ...toAdd] }
      }
      if (move && g.id === activeGroup.id) {
        return { ...g, items: g.items.filter((i) => !selectedSyms.has(i.symbol)) }
      }
      return g
    })
    setSelectedSyms(new Set())
    persist(next, move ? `已搬移 ${movingItems.length} 檔` : `已複製 ${movingItems.length} 檔`)
  }

  const batchRemove = () => {
    if (!activeGroup || selectedSyms.size === 0) return
    const items = activeGroup.items.filter((i) => !selectedSyms.has(i.symbol))
    const cnt = selectedSyms.size
    setSelectedSyms(new Set())
    updateActiveGroup({ items }, `已移除 ${cnt} 檔`)
  }

  const handleBatchImport = () => {
    if (!activeGroup || !batchText.trim()) return
    const tokens = batchText
      .split(/[\s,;\t\r\n]+/)
      .map((t) => t.trim().toUpperCase())
      .filter(Boolean)
    const exist = new Set(activeGroup.items.map((i) => i.symbol.toUpperCase()))
    const added: WatchlistEntry[] = []
    for (const tk of tokens) {
      if (exist.has(tk)) continue
      const hit = etfBySymbol.get(tk)
      if (!hit && !/^[A-Z0-9.\-]{2,10}$/.test(tk)) continue
      exist.add(tk)
      added.push({
        symbol: hit?.symbol || tk,
        market: hit?.market || (/^\d/.test(tk) ? 'TW' : 'US'),
        name: hit?.name || tk,
        category: hit ? (hit.asset_class === 'BOND' ? '債券型' : '股票型') : '',
        note: '',
      })
    }
    if (added.length === 0) {
      showToast('未偵測到新的有效代號')
      return
    }
    setBatchText('')
    setRightTab('list')
    updateActiveGroup({ items: [...activeGroup.items, ...added] }, `已批次匯入 ${added.length} 檔`)
  }

  const exportGroupCsv = () => {
    if (!activeGroup) return
    const rows = ['代號,市場,名稱,分類,備註']
    for (const it of activeGroup.items) {
      rows.push([
        it.symbol,
        it.market,
        `"${(it.name || '').replace(/"/g, '""')}"`,
        `"${(it.category || '').replace(/"/g, '""')}"`,
        `"${(it.note || '').replace(/"/g, '""')}"`,
      ].join(','))
    }
    const blob = new Blob(['\uFEFF' + rows.join('\n')], { type: 'text/csv;charset=utf-8;' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `${activeGroup.name}.csv`
    a.click()
  }

  const exportAllJson = () => {
    const blob = new Blob([JSON.stringify({ version: 1, groups: localGroups }, null, 2)], { type: 'application/json' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = 'watchlists.json'
    a.click()
  }

  const importAllJson = (file: File) => {
    const reader = new FileReader()
    reader.onload = () => {
      try {
        const parsed = JSON.parse(String(reader.result))
        const arr = Array.isArray(parsed) ? parsed : parsed.groups
        if (!Array.isArray(arr) || arr.length === 0) throw new Error('JSON 格式錯誤')
        setActiveId(arr[0].id)
        persist(arr, `已匯入 ${arr.length} 個群組`)
      } catch (e: any) {
        showToast(`匯入失敗：${e.message}`)
      }
    }
    reader.readAsText(file)
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-3 sm:p-5">
      <div className="w-full max-w-6xl h-[86vh] flex flex-col rounded-2xl border border-slate-200 dark:border-slate-700/80 bg-white dark:bg-[#0B1220] shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="px-5 py-3.5 border-b border-slate-200 dark:border-slate-800 flex items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-bold flex items-center gap-2">
              <FolderCog size={18} className="text-sky-500" />
              ETF 群組與名單管理中心（台美股雙市場）
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              支援無限建立台美股混合群組、批次複製／搬移、行內編輯備註與文字批次匯入（自動同步至 watchlists.json{IS_STATIC_MODE ? ' / 瀏覽器 localStorage' : ''}）
            </p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800">
            <X size={18} />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 flex min-h-0 flex-col md:flex-row">
          {/* Left sidebar */}
          <div className="w-full md:w-72 shrink-0 border-b md:border-b-0 md:border-r border-slate-200 dark:border-slate-800 flex flex-col bg-slate-50/70 dark:bg-[#090F1B]">
            <div className="p-3 flex gap-2">
              <button onClick={addGroup} className="flex-1 inline-flex items-center justify-center gap-1 px-3 py-1.5 rounded-lg border border-sky-500/40 bg-sky-500/10 text-sky-600 dark:text-sky-300 text-xs font-medium hover:bg-sky-500/20">
                <Plus size={13} /> 新增群組
              </button>
              <button onClick={resetDefaults} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-800">
                <RotateCcw size={12} /> 還原預設
              </button>
            </div>

            <div className="flex-1 overflow-y-auto px-2.5 pb-3 space-y-1.5">
              {localGroups.map((g, idx) => {
                const active = g.id === activeGroup?.id
                return (
                  <div
                    key={g.id}
                    onClick={() => { setActiveId(g.id); setSelectedSyms(new Set()) }}
                    className={`cursor-pointer rounded-xl px-3 py-2.5 border transition flex items-center justify-between gap-2 ${
                      active
                        ? 'border-sky-500/60 bg-sky-500/15'
                        : 'border-transparent hover:bg-slate-200/70 dark:hover:bg-slate-800/60'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <span className={`text-[10px] font-bold uppercase ${g.market === 'TW' ? 'text-sky-500' : g.market === 'US' ? 'text-indigo-400' : 'text-amber-500'}`}>
                          {g.market}
                        </span>
                        <span className="text-xs font-semibold truncate">{g.name}</span>
                      </div>
                      <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                        {g.items.length} 檔 · {g.is_preset ? '預設' : '自訂'}
                      </div>
                    </div>
                    <div className="flex flex-col shrink-0" onClick={(e) => e.stopPropagation()}>
                      <button onClick={() => moveGroup(idx, -1)} disabled={idx === 0} className="text-slate-400 hover:text-sky-400 disabled:opacity-20"><ChevronUp size={13} /></button>
                      <button onClick={() => moveGroup(idx, 1)} disabled={idx === localGroups.length - 1} className="text-slate-400 hover:text-sky-400 disabled:opacity-20"><ChevronDown size={13} /></button>
                    </div>
                  </div>
                )
              })}
            </div>

            <div className="p-2.5 border-t border-slate-200 dark:border-slate-800 grid grid-cols-2 gap-2">
              <button onClick={exportAllJson} className="inline-flex items-center justify-center gap-1 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-200 dark:hover:bg-slate-800">
                <Download size={12} /> 匯出 JSON
              </button>
              <button onClick={() => jsonInputRef.current?.click()} className="inline-flex items-center justify-center gap-1 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-200 dark:hover:bg-slate-800">
                <Upload size={12} /> 匯入 JSON
              </button>
              <input ref={jsonInputRef} type="file" accept=".json" className="hidden" onChange={(e) => { if (e.target.files?.[0]) importAllJson(e.target.files[0]); e.target.value = '' }} />
            </div>
          </div>

          {/* Right editor panel */}
          {activeGroup ? (
            <div className="flex-1 flex flex-col min-w-0 p-4 gap-3 overflow-hidden">
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={activeGroup.market}
                  onChange={(e) => updateActiveGroup({ market: e.target.value as any })}
                  className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-xs font-semibold"
                >
                  <option value="TW">TW</option>
                  <option value="US">US</option>
                  <option value="MIX">MIX</option>
                </select>
                <input
                  value={activeGroup.name}
                  onChange={(e) => updateActiveGroup({ name: e.target.value })}
                  className="flex-1 min-w-[180px] rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-sm font-semibold"
                />
                <span className={`px-2.5 py-1 rounded-full text-[11px] font-medium ${activeGroup.is_preset ? 'bg-indigo-500/15 text-indigo-500 dark:text-indigo-300 border border-indigo-500/30' : 'bg-amber-500/15 text-amber-600 dark:text-amber-300 border border-amber-500/30'}`}>
                  {activeGroup.is_preset ? '內建預設（可自由編輯）' : '自訂群組'}
                </span>
                <button onClick={() => persist(localGroups, '群組資訊已儲存')} className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium">
                  <Save size={12} /> 儲存資訊
                </button>
                <button onClick={duplicateGroup} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-100 dark:hover:bg-slate-800">
                  <Copy size={12} /> 複製
                </button>
                <button onClick={deleteGroup} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-rose-500/40 text-rose-500 text-xs hover:bg-rose-500/10">
                  <Trash2 size={12} /> 刪除
                </button>
              </div>

              <input
                value={activeGroup.description}
                onChange={(e) => updateActiveGroup({ description: e.target.value })}
                placeholder="輸入群組說明..."
                className="w-full rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 px-3 py-1.5 text-xs text-slate-600 dark:text-slate-300"
              />

              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex gap-2">
                  <button onClick={() => setRightTab('list')} className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${rightTab === 'list' ? 'bg-sky-500/20 text-sky-600 dark:text-sky-300 border border-sky-500/40' : 'text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800'}`}>
                    標的清單與編輯 ({activeGroup.items.length})
                  </button>
                  <button onClick={() => setRightTab('import')} className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${rightTab === 'import' ? 'bg-sky-500/20 text-sky-600 dark:text-sky-300 border border-sky-500/40' : 'text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800'}`}>
                    批次匯入名單
                  </button>
                </div>
                <button onClick={exportGroupCsv} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-100 dark:hover:bg-slate-800">
                  <Download size={12} /> 匯出此群組 CSV
                </button>
              </div>

              {rightTab === 'list' ? (
                <>
                  {/* Quick add from full 386 ETF catalog */}
                  <div className="relative">
                    <input
                      value={quickAdd}
                      onChange={(e) => setQuickAdd(e.target.value)}
                      placeholder="＋ 快速搜尋並加入 ETF（從全台美股 386 檔目錄中搜尋，如 00940、00870B、SOXX）..."
                      className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-xs"
                    />
                    {quickAddMatches.length > 0 && (
                      <div className="absolute left-0 right-0 top-9 z-20 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl max-h-56 overflow-y-auto divide-y divide-slate-200 dark:divide-slate-800">
                        {quickAddMatches.map((e) => (
                          <button key={e.id} onClick={() => addEtfToGroup(e)} className="w-full px-3 py-2 text-left text-xs hover:bg-sky-500/10 flex items-center justify-between">
                            <span><b className="text-sky-500 mr-1.5">{e.symbol}</b>{e.name}</span>
                            <span className="text-[10px] text-slate-400">{e.market} · 點擊加入</span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Batch toolbar */}
                  <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-lg bg-slate-100 dark:bg-slate-900/80 text-xs">
                    <label className="inline-flex items-center gap-2 cursor-pointer">
                      <input type="checkbox" checked={activeGroup.items.length > 0 && selectedSyms.size === activeGroup.items.length} onChange={toggleSelectAll} className="rounded" />
                      <span>全選</span>
                      <span className="text-slate-500">已選 {selectedSyms.size} 檔</span>
                    </label>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <select value={resolvedTargetId} onChange={(e) => setTargetGroupId(e.target.value)} className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1">
                        {otherGroups.map((g) => <option key={g.id} value={g.id}>{g.market} {g.name}</option>)}
                      </select>
                      <button onClick={() => batchCopyOrMove(false)} disabled={selectedSyms.size === 0 || !resolvedTargetId} className="px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700 disabled:opacity-40 hover:bg-slate-200 dark:hover:bg-slate-800">複製過去</button>
                      <button onClick={() => batchCopyOrMove(true)} disabled={selectedSyms.size === 0 || !resolvedTargetId} className="px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700 disabled:opacity-40 hover:bg-slate-200 dark:hover:bg-slate-800">搬移過去</button>
                      <button onClick={batchRemove} disabled={selectedSyms.size === 0} className="px-2.5 py-1 rounded bg-rose-500/15 text-rose-500 border border-rose-500/30 disabled:opacity-40">批次移除</button>
                    </div>
                  </div>

                  {/* Editable Table */}
                  <div className="flex-1 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-800">
                    <table className="w-full text-xs">
                      <thead className="sticky top-0 bg-slate-100 dark:bg-slate-900 text-slate-500 z-10">
                        <tr>
                          <th className="w-9 px-2 py-2"></th>
                          <th className="text-left px-2 py-2">代號</th>
                          <th className="text-center px-2 py-2">市場</th>
                          <th className="text-left px-2 py-2">名稱</th>
                          <th className="text-left px-2 py-2">分類 / 類型</th>
                          <th className="text-left px-2 py-2">備註</th>
                          <th className="w-10 px-2 py-2 text-center">刪</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-200 dark:divide-slate-800/70">
                        {activeGroup.items.map((it) => (
                          <tr key={it.symbol} className="hover:bg-slate-50 dark:hover:bg-slate-900/50">
                            <td className="px-2 py-1.5 text-center">
                              <input type="checkbox" checked={selectedSyms.has(it.symbol)} onChange={() => toggleSelect(it.symbol)} className="rounded" />
                            </td>
                            <td className="px-2 py-1.5 font-semibold text-sky-600 dark:text-sky-400 tabular-nums">{it.symbol}</td>
                            <td className="px-2 py-1.5 text-center">
                              <span className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${it.market === 'TW' ? 'bg-sky-500/15 text-sky-500' : 'bg-indigo-500/15 text-indigo-400'}`}>{it.market}</span>
                            </td>
                            <td className="px-2 py-1.5">
                              <input value={it.name || ''} onChange={(e) => updateItem(it.symbol, { name: e.target.value })} className="w-full rounded border border-transparent hover:border-slate-300 dark:hover:border-slate-700 focus:border-sky-500 bg-transparent px-1.5 py-1" />
                            </td>
                            <td className="px-2 py-1.5">
                              <input value={it.category || ''} onChange={(e) => updateItem(it.symbol, { category: e.target.value })} placeholder="分類..." className="w-full rounded border border-transparent hover:border-slate-300 dark:hover:border-slate-700 focus:border-sky-500 bg-transparent px-1.5 py-1" />
                            </td>
                            <td className="px-2 py-1.5">
                              <input value={it.note || ''} onChange={(e) => updateItem(it.symbol, { note: e.target.value })} placeholder="備註..." className="w-full rounded border border-transparent hover:border-slate-300 dark:hover:border-slate-700 focus:border-sky-500 bg-transparent px-1.5 py-1" />
                            </td>
                            <td className="px-2 py-1.5 text-center">
                              <button onClick={() => removeItem(it.symbol)} className="text-slate-400 hover:text-rose-500"><X size={13} /></button>
                            </td>
                          </tr>
                        ))}
                        {activeGroup.items.length === 0 && (
                          <tr><td colSpan={7} className="text-center py-10 text-slate-400">此群組尚無標的，請從上方搜尋加入或使用「批次匯入名單」。</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </>
              ) : (
                <div className="flex-1 flex flex-col gap-3">
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    貼上多筆 ETF 代號（可用空白、逗號、換行分隔，例如：<code>0050, 00878, 00981A, 00679B, QQQ, TLT</code>），系統會自動比對全台美股目錄並填入名稱與市場。
                  </p>
                  <textarea
                    value={batchText}
                    onChange={(e) => setBatchText(e.target.value)}
                    placeholder={"0050\n0056\n00878\n00981A\nQQQ\nSOXX"}
                    className="flex-1 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 p-3 text-sm font-mono"
                  />
                  <div className="flex justify-end">
                    <button onClick={handleBatchImport} className="px-4 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold">
                      解析並加入「{activeGroup.name}」
                    </button>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="flex-1 flex flex-col items-center justify-center p-8 text-center text-sm text-slate-500 dark:text-slate-400 gap-3">
              <p>目前尚無任何群組資料（若剛更新程式，請重啟本機伺服器後再試）。</p>
              <div className="flex items-center gap-2">
                <button onClick={addGroup} className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-medium">
                  <Plus size={13} /> 新增群組
                </button>
                <button onClick={resetDefaults} className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-100 dark:hover:bg-slate-800">
                  <RotateCcw size={12} /> 還原預設
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-3 border-t border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2 bg-slate-50/70 dark:bg-[#090F1B]">
          <div className="text-xs text-slate-500">
            {toast ? <span className="text-emerald-500 font-medium">{toast}</span> : '所有變更會即時自動儲存至 watchlists.json（靜態版存於瀏覽器 localStorage）'}
          </div>
          <button onClick={onClose} className="px-4 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold">
            完成並返回分析
          </button>
        </div>
      </div>
    </div>
  )
}
