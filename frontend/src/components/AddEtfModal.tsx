import React, { useState } from 'react'
import { X } from 'lucide-react'
import { api } from '../api/client'

export function AddEtfModal({ open, onClose, onAdded }: { open: boolean; onClose: () => void; onAdded: () => void }) {
  const [symbol, setSymbol] = useState('')
  const [market, setMarket] = useState<'TW' | 'US'>('TW')
  const [assetClass, setAssetClass] = useState<'EQUITY' | 'BOND' | 'MULTI'>('EQUITY')
  const [name, setName] = useState('')
  const [issuer, setIssuer] = useState('')
  const [adapterKey, setAdapterKey] = useState('auto')
  const [productId, setProductId] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  if (!open) return null

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setSaving(true)
    try {
      await api.createEtf({
        symbol: symbol.trim().toUpperCase(),
        market,
        asset_class: assetClass,
        name: name.trim() || symbol.trim().toUpperCase(),
        issuer: issuer.trim(),
        adapter_key: adapterKey,
        adapter_config: productId.trim() ? { product_id: productId.trim() } : {},
      })
      setSymbol('')
      setName('')
      setIssuer('')
      setProductId('')
      onAdded()
      onClose()
    } catch (err: any) {
      setError(err.message || '新增失敗')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-6 shadow-xl">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold">新增追蹤 ETF</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X size={18} /></button>
        </div>
        <form onSubmit={submit} className="space-y-3 text-sm">
          <div className="grid grid-cols-2 gap-3">
            <label className="block">
              <span className="text-xs text-slate-500 dark:text-slate-400">ETF 代號 *</span>
              <input value={symbol} onChange={(e) => setSymbol(e.target.value)} required placeholder="e.g. 00940 / IVV"
                className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2" />
            </label>
            <label className="block">
              <span className="text-xs text-slate-500 dark:text-slate-400">市場</span>
              <select value={market} onChange={(e) => setMarket(e.target.value as 'TW' | 'US')}
                className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2">
                <option value="TW">台股 (TW)</option>
                <option value="US">美股 (US)</option>
              </select>
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="block">
              <span className="text-xs text-slate-500 dark:text-slate-400">資產類型</span>
              <select value={assetClass} onChange={(e) => setAssetClass(e.target.value as any)}
                className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2">
                <option value="EQUITY">股票型 (Equity)</option>
                <option value="BOND">債券型 (Bond)</option>
                <option value="MULTI">多重資產 (Multi)</option>
              </select>
            </label>
            <label className="block">
              <span className="text-xs text-slate-500 dark:text-slate-400">資料來源 Adapter</span>
              <select value={adapterKey} onChange={(e) => setAdapterKey(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2">
                <option value="auto">自動選擇（含備援）</option>
                <option value="tw_yuanta">元大投信</option>
                <option value="tw_cathay">國泰投信</option>
                <option value="tw_capital">群益投信</option>
                <option value="tw_moneydj">MoneyDJ 通用</option>
                <option value="us_ishares">iShares (CSV)</option>
                <option value="us_ssga">SPDR / SSGA</option>
                <option value="us_invesco">Invesco</option>
                <option value="us_ark">ARK Invest</option>
                <option value="us_vanguard">Vanguard</option>
                <option value="us_sec_nport">SEC N-PORT</option>
              </select>
            </label>
          </div>
          <label className="block">
            <span className="text-xs text-slate-500 dark:text-slate-400">ETF 名稱 *</span>
            <input value={name} onChange={(e) => setName(e.target.value)} required placeholder="e.g. 元大台灣價值高息"
              className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2" />
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label className="block">
              <span className="text-xs text-slate-500 dark:text-slate-400">發行商（選填）</span>
              <input value={issuer} onChange={(e) => setIssuer(e.target.value)} placeholder="e.g. 元大投信"
                className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2" />
            </label>
            <label className="block">
              <span className="text-xs text-slate-500 dark:text-slate-400">iShares Product ID（選填）</span>
              <input value={productId} onChange={(e) => setProductId(e.target.value)} placeholder="e.g. 239726"
                className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2" />
            </label>
          </div>
          {error && <div className="rounded-lg bg-rose-500/15 text-rose-500 px-3 py-2 text-xs">{error}</div>}
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700 text-sm">取消</button>
            <button type="submit" disabled={saving} className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-sm font-medium disabled:opacity-50">
              {saving ? '新增中...' : '確認新增'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
