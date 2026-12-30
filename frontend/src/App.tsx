import React, { useEffect, useState } from 'react'
import {
  Activity,
  BarChart3,
  Bell,
  Layers,
  PieChart,
  RefreshCw,
  Search,
  Settings,
  Sun,
  Moon,
  ArrowLeftRight,
} from 'lucide-react'
import { api, IS_STATIC_MODE } from './api/client'
import { useTheme } from './contexts/ThemeContext'
import type { EtfItem, SyncStatus } from './types'
import { DashboardPage } from './pages/DashboardPage'
import { EtfDetailPage } from './pages/EtfDetailPage'
import { OverlapPortfolioPage } from './pages/OverlapPortfolioPage'
import { StockLookupPage } from './pages/StockLookupPage'
import { BreakdownPage } from './pages/BreakdownPage'
import { SettingsAlertsPage } from './pages/SettingsAlertsPage'

export type PageKey = 'dashboard' | 'detail' | 'overlap' | 'lookup' | 'breakdown' | 'settings'

const NAV_ITEMS: Array<{ key: PageKey; label: string; icon: React.ComponentType<any> }> = [
  { key: 'dashboard', label: '總覽與追蹤清單', icon: Activity },
  { key: 'detail', label: '持股變化與規模拆解', icon: BarChart3 },
  { key: 'overlap', label: '重疊度、組合透視與績效比較', icon: Layers },
  { key: 'lookup', label: '個股反查與共振排行', icon: Search },
  { key: 'breakdown', label: '產業 / 年期與集中度', icon: PieChart },
  { key: 'settings', label: '異動警示與系統設定', icon: Settings },
]

export default function App() {
  const { theme, colorScheme, toggleTheme, toggleColorScheme } = useTheme()
  const [page, setPage] = useState<PageKey>('dashboard')
  const [etfs, setEtfs] = useState<EtfItem[]>([])
  const [selectedEtfId, setSelectedEtfId] = useState<number | null>(null)
  const [fxInfo, setFxInfo] = useState<{ rate: number; source: string; rate_date: string } | null>(null)
  const [unreadAlerts, setUnreadAlerts] = useState(0)
  const [syncStatus, setSyncStatus] = useState<SyncStatus | null>(null)

  const refreshGlobal = async () => {
    try {
      const [etfList, fx, alerts, st] = await Promise.all([
        api.getEtfs(),
        api.getFx(),
        api.getAlertEvents(true),
        api.getSyncStatus(),
      ])
      setEtfs(etfList)
      if (!selectedEtfId && etfList.length > 0) setSelectedEtfId(etfList[0].id)
      setFxInfo(fx)
      setUnreadAlerts(alerts.unread_count)
      setSyncStatus(st)
    } catch {
      // ignore transient startup errors
    }
  }

  useEffect(() => {
    refreshGlobal()
  }, [])

  // Poll sync status while running
  useEffect(() => {
    if (!syncStatus?.running) return
    const timer = setInterval(async () => {
      try {
        const st = await api.getSyncStatus()
        setSyncStatus(st)
        if (!st.running) {
          refreshGlobal()
        }
      } catch {
        // ignore
      }
    }, 1500)
    return () => clearInterval(timer)
  }, [syncStatus?.running])

  const handleTriggerSync = async (market: 'ALL' | 'TW' | 'US' = 'ALL', etfIds?: number[]) => {
    const res = await api.runSync({ market, etf_ids: etfIds, include_market_data: true, background: true })
    if (res.started) {
      setSyncStatus((prev) => ({
        ...(prev || { results: [], started_at: null, finished_at: null, last_error: null }),
        running: true,
        current_symbol: '準備中',
        completed: 0,
        total: etfIds?.length || etfs.length,
      }))
    }
  }

  const openEtfDetail = (etfId: number) => {
    setSelectedEtfId(etfId)
    setPage('detail')
  }

  return (
    <div className="min-h-screen flex bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100">
      {/* Sidebar */}
      <aside className="w-60 shrink-0 hidden md:flex flex-col border-r border-slate-200 dark:border-slate-800/80 bg-white dark:bg-slate-925">
        <div className="p-5 border-b border-slate-200 dark:border-slate-800/80">
          <div className="text-sm font-bold tracking-wide text-blue-600 dark:text-blue-400">ETF ANALYZER</div>
          <div className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">台美股持股與規模拆解系統</div>
          <div className="text-[11px] text-slate-400 dark:text-slate-500 mt-0.5">Producer : Rex</div>
        </div>
        <nav className="flex-1 p-3 space-y-1">
          {NAV_ITEMS.map(({ key, label, icon: Icon }) => {
            const active = page === key
            return (
              <button
                key={key}
                onClick={() => setPage(key)}
                className={`w-full flex items-center justify-between gap-2.5 px-3 py-2.5 rounded-xl text-sm font-medium transition ${
                  active
                    ? 'bg-blue-600 text-white shadow-sm'
                    : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800/60'
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon size={17} />
                  {label}
                </span>
                {key === 'settings' && unreadAlerts > 0 && (
                  <span className={`px-1.5 py-0.5 rounded-full text-[10px] font-bold ${active ? 'bg-white text-blue-600' : 'bg-rose-500 text-white'}`}>
                    {unreadAlerts}
                  </span>
                )}
              </button>
            )
          })}
        </nav>
        <div className="p-4 border-t border-slate-200 dark:border-slate-800/80 text-xs text-slate-500 dark:text-slate-400 space-y-1">
          <div>追蹤清單：<b className="text-slate-700 dark:text-slate-200">{etfs.length}</b> 檔 ETF</div>
          <div>USD/TWD：<b className="tabular-nums text-slate-700 dark:text-slate-200">{fxInfo ? fxInfo.rate.toFixed(2) : '-'}</b></div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top bar */}
        <header className="sticky top-0 z-30 h-14 flex items-center justify-between gap-3 px-4 lg:px-6 border-b border-slate-200 dark:border-slate-800/80 bg-white/85 dark:bg-slate-925/85 backdrop-blur">
          <div className="flex items-center gap-2 min-w-0">
            <h1 className="text-sm sm:text-base font-semibold truncate">
              {NAV_ITEMS.find((i) => i.key === page)?.label}
            </h1>
            {IS_STATIC_MODE && (
              <span className="px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-600 dark:text-amber-300 text-[11px] font-medium">
                GitHub Pages 雲端版
              </span>
            )}
            {syncStatus?.running && (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-blue-500/15 text-blue-600 dark:text-blue-300 text-xs font-medium">
                <RefreshCw size={12} className="animate-spin" />
                同步中 {syncStatus.completed}/{syncStatus.total} {syncStatus.current_symbol ? `(${syncStatus.current_symbol})` : ''}
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={toggleColorScheme}
              title="切換漲跌配色慣例"
              className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              <ArrowLeftRight size={13} />
              {colorScheme === 'tw_red_up' ? '台股紅增綠減' : '美股綠增紅減'}
            </button>
            <button
              onClick={toggleTheme}
              title="切換深淺主題"
              className="p-2 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              {theme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}
            </button>
            <button
              onClick={() => setPage('settings')}
              title="異動警示"
              className="relative p-2 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              <Bell size={15} />
              {unreadAlerts > 0 && (
                <span className="absolute -top-1 -right-1 px-1 min-w-[16px] h-4 rounded-full bg-rose-500 text-white text-[10px] font-bold flex items-center justify-center">
                  {unreadAlerts}
                </span>
              )}
            </button>
            {!IS_STATIC_MODE && (
              <button
                onClick={() => handleTriggerSync('ALL')}
                disabled={syncStatus?.running}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium disabled:opacity-50"
              >
                <RefreshCw size={13} className={syncStatus?.running ? 'animate-spin' : ''} />
                全部同步
              </button>
            )}
          </div>
        </header>

        {/* Mobile Nav */}
        <div className="md:hidden flex overflow-x-auto gap-1 px-3 py-2 border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925">
          {NAV_ITEMS.map(({ key, label }) => (
            <button
              key={key}
              onClick={() => setPage(key)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium whitespace-nowrap ${
                page === key ? 'bg-blue-600 text-white' : 'text-slate-600 dark:text-slate-300'
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <main className="flex-1 p-4 lg:p-6 max-w-[1600px] w-full mx-auto">
          {page === 'dashboard' && (
            <DashboardPage
              etfs={etfs}
              syncStatus={syncStatus}
              fxInfo={fxInfo}
              onRefresh={refreshGlobal}
              onSync={handleTriggerSync}
              onOpenDetail={openEtfDetail}
            />
          )}
          {page === 'detail' && (
            <EtfDetailPage
              etfs={etfs}
              selectedEtfId={selectedEtfId}
              onSelectEtf={setSelectedEtfId}
              onRefresh={refreshGlobal}
            />
          )}
          {page === 'overlap' && <OverlapPortfolioPage etfs={etfs} fxRate={fxInfo?.rate || 32} />}
          {page === 'lookup' && <StockLookupPage onOpenDetail={openEtfDetail} />}
          {page === 'breakdown' && (
            <BreakdownPage etfs={etfs} selectedEtfId={selectedEtfId} onSelectEtf={setSelectedEtfId} />
          )}
          {page === 'settings' && <SettingsAlertsPage etfs={etfs} onRefreshGlobal={refreshGlobal} />}
        </main>
      </div>
    </div>
  )
}
