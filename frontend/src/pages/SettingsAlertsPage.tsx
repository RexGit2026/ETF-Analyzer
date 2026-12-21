import React, { useEffect, useState } from 'react'
import { CheckCheck, Copy, Plus, Save, Trash2 } from 'lucide-react'
import { api } from '../api/client'
import type { AlertEvent, AlertRule, EtfItem } from '../types'

export function SettingsAlertsPage({ etfs, onRefreshGlobal }: { etfs: EtfItem[]; onRefreshGlobal: () => void }) {
  const [rules, setRules] = useState<AlertRule[]>([])
  const [events, setEvents] = useState<AlertEvent[]>([])
  const [logs, setLogs] = useState<any[]>([])
  const [settings, setSettings] = useState<Record<string, string>>({})
  const [saveMsg, setSaveMsg] = useState('')
  const [newRuleName, setNewRuleName] = useState('')
  const [newRuleW, setNewRuleW] = useState(0.5)
  const [newRuleS, setNewRuleS] = useState(10)

  const loadAll = async () => {
    const [r, e, l, s] = await Promise.all([
      api.getAlertRules(),
      api.getAlertEvents(false),
      api.getSyncLogs(50),
      api.getSettings(),
    ])
    setRules(r)
    setEvents(e.events)
    setLogs(l)
    setSettings(s.settings)
  }

  useEffect(() => {
    loadAll()
  }, [])

  const saveSettings = async () => {
    await api.saveSettings(settings)
    setSaveMsg('設定已儲存')
    onRefreshGlobal()
    setTimeout(() => setSaveMsg(''), 3000)
  }

  const addRule = async () => {
    if (!newRuleName.trim()) return
    await api.createAlertRule({
      name: newRuleName.trim(),
      etf_id: null,
      trigger_new_entry: true,
      trigger_removed: true,
      weight_delta_threshold_pct: newRuleW,
      shares_delta_threshold_pct: newRuleS,
      is_enabled: true,
    })
    setNewRuleName('')
    loadAll()
  }

  const toggleRule = async (rule: AlertRule) => {
    await api.updateAlertRule(rule.id, { is_enabled: !rule.is_enabled })
    loadAll()
  }

  const delRule = async (id: number) => {
    await api.deleteAlertRule(id)
    loadAll()
  }

  const markAllRead = async () => {
    await api.markAllAlertsRead()
    loadAll()
    onRefreshGlobal()
  }

  const schedCmd = `powershell -ExecutionPolicy Bypass -File scripts\\register_schedule.ps1 -Action Register`

  return (
    <div className="space-y-6">
      {/* Alert Events */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-5 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold">異動警示通知（{events.filter((e) => !e.is_read).length} 則未讀）</h2>
          <button onClick={markAllRead} className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-100 dark:hover:bg-slate-800">
            <CheckCheck size={13} /> 全部標示已讀
          </button>
        </div>
        <div className="space-y-1.5 max-h-[260px] overflow-y-auto">
          {events.map((ev) => (
            <div key={ev.id} className={`flex items-center justify-between gap-2 px-3 py-2 rounded-lg text-xs ${ev.is_read ? 'bg-slate-50/50 dark:bg-slate-900/40 text-slate-500' : 'bg-blue-500/10 border border-blue-500/20'}`}>
              <span>{ev.message}</span>
              <span className="shrink-0 text-[11px] text-slate-400">{ev.to_date}</span>
            </div>
          ))}
          {events.length === 0 && <div className="text-xs text-slate-400 py-4 text-center">尚無觸發的異動警示</div>}
        </div>
      </section>

      {/* Alert Rules */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-5 space-y-3">
        <h2 className="text-base font-semibold">異動門檻規則設定</h2>
        <div className="space-y-2">
          {rules.map((r) => (
            <div key={r.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 rounded-lg border border-slate-200 dark:border-slate-800 text-xs">
              <div>
                <div className="font-semibold">{r.name}</div>
                <div className="text-slate-500">
                  範圍：{r.etf_symbol || '全部 ETF'} · 權重 ≥ {r.weight_delta_threshold_pct}% · 股數 ≥ {r.shares_delta_threshold_pct}%
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button onClick={() => toggleRule(r)} className={`px-2.5 py-1 rounded-full font-medium ${r.is_enabled ? 'bg-emerald-500/15 text-emerald-500' : 'bg-slate-200 dark:bg-slate-800 text-slate-500'}`}>
                  {r.is_enabled ? '啟用中' : '已停用'}
                </button>
                <button onClick={() => delRule(r.id)} className="text-slate-400 hover:text-rose-500"><Trash2 size={14} /></button>
              </div>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2 pt-2 text-xs">
          <input value={newRuleName} onChange={(e) => setNewRuleName(e.target.value)} placeholder="新規則名稱..." className="flex-1 min-w-[180px] rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5" />
          <label className="flex items-center gap-1">權重≥<input type="number" step="0.1" value={newRuleW} onChange={(e) => setNewRuleW(Number(e.target.value))} className="w-16 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1" />%</label>
          <label className="flex items-center gap-1">股數≥<input type="number" step="1" value={newRuleS} onChange={(e) => setNewRuleS(Number(e.target.value))} className="w-16 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1" />%</label>
          <button onClick={addRule} className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-blue-600 text-white font-medium"><Plus size={13} /> 新增規則</button>
        </div>
      </section>

      {/* Settings & Optional API Keys */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold">資料來源設定與選填 API Key</h2>
          <button onClick={saveSettings} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium">
            <Save size={13} /> 儲存設定
          </button>
        </div>
        {saveMsg && <div className="text-xs text-emerald-500">{saveMsg}</div>}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          {[
            ['sec_user_agent', 'SEC EDGAR User-Agent（格式：AppName email@example.com）'],
            ['fx_override', '手動覆寫 USD/TWD 匯率（留空則使用自動抓取）'],
            ['fugle_api_key', 'Fugle MarketData API Key（選填，支援台股歷史回補）'],
            ['finmind_api_key', 'FinMind API Token（選填，台股備援）'],
            ['fmp_api_key', 'FMP API Key（選填，美股備援）'],
            ['eodhd_api_key', 'EODHD API Key（選填，美股備援）'],
          ].map(([k, label]) => (
            <label key={k} className="block">
              <span className="text-slate-500 dark:text-slate-400">{label}</span>
              <input
                type={k.includes('key') ? 'password' : 'text'}
                value={settings[k] || ''}
                onChange={(e) => setSettings((prev) => ({ ...prev, [k]: e.target.value }))}
                className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2"
              />
            </label>
          ))}
        </div>
      </section>

      {/* Windows Task Scheduler Guide */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-5 space-y-2 text-xs">
        <h2 className="text-base font-semibold">Windows 每日自動抓取排程（支援關機補抓）</h2>
        <p className="text-slate-500 dark:text-slate-400">
          註冊後將於週一至週五 17:30 自動更新台股 ETF、週二至週六 07:30 自動更新美股 ETF，並啟用 <code>StartWhenAvailable</code>（未開機錯過時將於下次開機自動補抓）。
        </p>
        <div className="flex items-center gap-2 bg-slate-900 text-slate-100 rounded-lg px-3 py-2 font-mono">
          <code className="flex-1 overflow-x-auto">{schedCmd}</code>
          <button onClick={() => navigator.clipboard.writeText(schedCmd)} className="shrink-0 p-1 hover:text-blue-400" title="複製指令"><Copy size={14} /></button>
        </div>
      </section>

      {/* Sync Logs */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-5 space-y-3">
        <h2 className="text-base font-semibold">近期同步與備援紀錄</h2>
        <div className="overflow-x-auto max-h-[300px]">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-slate-50 dark:bg-slate-900 text-slate-500">
              <tr>
                <th className="text-left px-3 py-2">時間</th>
                <th className="text-left px-3 py-2">觸發</th>
                <th className="text-left px-3 py-2">ETF</th>
                <th className="text-left px-3 py-2">實際來源</th>
                <th className="text-center px-3 py-2">狀態</th>
                <th className="text-right px-3 py-2">筆數</th>
                <th className="text-left px-3 py-2">訊息</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {logs.map((l) => (
                <tr key={l.id}>
                  <td className="px-3 py-1.5 whitespace-nowrap text-slate-500">{String(l.started_at || '').slice(0, 19).replace('T', ' ')}</td>
                  <td className="px-3 py-1.5">{l.trigger_type}</td>
                  <td className="px-3 py-1.5 font-semibold">{l.etf_symbol}</td>
                  <td className="px-3 py-1.5">{l.source_used || '-'}</td>
                  <td className="px-3 py-1.5 text-center">
                    <span className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${l.status === 'OK' ? 'bg-emerald-500/15 text-emerald-500' : 'bg-rose-500/15 text-rose-500'}`}>
                      {l.status}
                    </span>
                  </td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{l.rows_saved}</td>
                  <td className="px-3 py-1.5 text-slate-500 max-w-md truncate" title={l.message}>{l.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
