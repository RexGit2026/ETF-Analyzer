import React, { useEffect, useMemo, useRef, useState } from 'react'
import { ChevronDown, Search } from 'lucide-react'
import type { EtfItem } from '../types'

interface EtfSearchSelectProps {
  etfs: EtfItem[]
  value: number
  onChange: (etf: EtfItem) => void
  className?: string
}

export function EtfSearchSelect({ etfs, value, onChange, className = '' }: EtfSearchSelectProps) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const wrapRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const selected = useMemo(() => etfs.find((e) => e.id === value) || null, [etfs, value])

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase()
    const base = q
      ? etfs.filter((e) => `${e.symbol} ${e.name} ${e.issuer}`.toLowerCase().includes(q))
      : etfs
    // Put snapshot-ready ETFs first so users pick analyzable targets immediately
    const sorted = [...base].sort((a, b) => {
      const sa = a.snapshot_count > 0 ? 0 : 1
      const sb = b.snapshot_count > 0 ? 0 : 1
      if (sa !== sb) return sa - sb
      return a.symbol.localeCompare(b.symbol, 'en')
    })
    return sorted.slice(0, 60)
  }, [etfs, query])

  useEffect(() => {
    if (!open) return
    const onDocClick = (ev: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(ev.target as Node)) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', onDocClick)
    setTimeout(() => inputRef.current?.focus(), 0)
    return () => document.removeEventListener('mousedown', onDocClick)
  }, [open])

  return (
    <div ref={wrapRef} className={`relative ${className}`}>
      <button
        type="button"
        onClick={() => {
          setQuery('')
          setOpen((v) => !v)
        }}
        className="w-full flex items-center justify-between gap-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-left text-xs hover:border-blue-500"
      >
        <span className="truncate">
          {selected ? (
            <>
              <b className="text-blue-600 dark:text-blue-400 mr-1.5">{selected.symbol}</b>
              <span className="text-slate-700 dark:text-slate-200">{selected.name}</span>
              <span className="ml-1.5 text-[10px] text-slate-400">({selected.currency})</span>
            </>
          ) : (
            <span className="text-slate-400">請選擇 ETF...</span>
          )}
        </span>
        <ChevronDown size={13} className="text-slate-400 shrink-0" />
      </button>

      {open && (
        <div className="absolute left-0 right-0 top-9 z-40 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-2xl overflow-hidden">
          <div className="p-2 border-b border-slate-200 dark:border-slate-800 relative">
            <Search size={13} className="absolute left-4 top-4 text-slate-400" />
            <input
              ref={inputRef}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="輸入代號或名稱（如 0050、主動、QQQ）..."
              className="w-full pl-7 pr-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs"
            />
          </div>
          <div className="max-h-60 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800/70">
            {matches.map((e) => (
              <button
                key={e.id}
                type="button"
                onClick={() => {
                  onChange(e)
                  setOpen(false)
                }}
                className={`w-full px-3 py-2 text-left text-xs flex items-center justify-between gap-2 hover:bg-blue-500/10 ${
                  e.id === value ? 'bg-blue-500/15' : ''
                }`}
              >
                <div className="min-w-0">
                  <span className="font-semibold text-blue-600 dark:text-blue-400 mr-1.5">{e.symbol}</span>
                  <span className="truncate">{e.name}</span>
                </div>
                <div className="flex items-center gap-1 shrink-0 text-[10px]">
                  <span className={`px-1 rounded ${e.market === 'TW' ? 'bg-sky-500/15 text-sky-600 dark:text-sky-300' : 'bg-indigo-500/15 text-indigo-500 dark:text-indigo-300'}`}>
                    {e.market}/{e.currency}
                  </span>
                  {e.snapshot_count === 0 && <span className="text-amber-500">無明細</span>}
                </div>
              </button>
            ))}
            {matches.length === 0 && (
              <div className="text-center py-4 text-xs text-slate-400">查無符合標的</div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
