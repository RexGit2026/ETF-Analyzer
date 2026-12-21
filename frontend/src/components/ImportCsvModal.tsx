import React, { useState } from 'react'
import { Upload, X } from 'lucide-react'
import { api } from '../api/client'
import type { EtfItem } from '../types'

export function ImportCsvModal({
  open,
  etfs,
  defaultEtfId,
  onClose,
  onImported,
}: {
  open: boolean
  etfs: EtfItem[]
  defaultEtfId?: number
  onClose: () => void
  onImported: () => void
}) {
  const [etfId, setEtfId] = useState<number>(defaultEtfId || etfs[0]?.id || 0)
  const [asOfDate, setAsOfDate] = useState(new Date().toISOString().slice(0, 10))
  const [file, setFile] = useState<File | null>(null)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  if (!open) return null

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!file) { setErr('請選擇 CSV 或 Excel 檔案'); return }
    const targetId = etfId || etfs[0]?.id
    if (!targetId) return
    setBusy(true); setErr(''); setMsg('')
    try {
      const res = await api.importFile(targetId, file, asOfDate)
      setMsg(`匯入成功：${res.symbol}（${res.as_of_date}）共 ${res.rows_saved} 筆持股，總權重 ${res.total_weight_pct.toFixed(2)}%`)
      onImported()
    } catch (e: any) {
      setErr(e.message || '匯入失敗')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-6 shadow-xl">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold flex items-center gap-2"><Upload size={18} /> 手動匯入持股 CSV / Excel</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X size={18} /></button>
        </div>
        <form onSubmit={submit} className="space-y-3 text-sm">
          <label className="block">
            <span className="text-xs text-slate-500 dark:text-slate-400">目標 ETF</span>
            <select value={etfId || etfs[0]?.id || ''} onChange={(e) => setEtfId(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2">
              {etfs.map((e) => (
                <option key={e.id} value={e.id}>{e.symbol} — {e.name} ({e.market})</option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="text-xs text-slate-500 dark:text-slate-400">資料基準日期</span>
            <input type="date" value={asOfDate} onChange={(e) => setAsOfDate(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2" />
          </label>
          <label className="block">
            <span className="text-xs text-slate-500 dark:text-slate-400">選擇檔案（.csv / .xlsx，自動偵測中英文欄位與編碼）</span>
            <input type="file" accept=".csv,.xlsx,.xls" onChange={(e) => setFile(e.target.files?.[0] || null)}
              className="mt-1 w-full text-xs file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:bg-blue-600 file:text-white" />
          </label>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            支援欄位：代號/Ticker、名稱/Name、權重/Weight%、股數/Shares、面額/Par Value、ISIN/CUSIP、產業/Sector、票息/Coupon、到期日/Maturity。
          </p>
          {err && <div className="rounded-lg bg-rose-500/15 text-rose-500 px-3 py-2 text-xs">{err}</div>}
          {msg && <div className="rounded-lg bg-emerald-500/15 text-emerald-500 px-3 py-2 text-xs">{msg}</div>}
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700">關閉</button>
            <button type="submit" disabled={busy} className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium disabled:opacity-50">
              {busy ? '匯入中...' : '開始匯入'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
