import React, { useEffect, useState } from 'react'
import { api } from '../api/client'
import { ConcentrationTrendChart, SimpleBarChart, SimplePieChart } from '../components/charts/AnalysisCharts'
import { StatCard } from '../components/StatCard'
import { useTheme } from '../contexts/ThemeContext'
import { formatPct } from '../utils/format'
import type { EtfItem } from '../types'

export function BreakdownPage({
  etfs,
  selectedEtfId,
  onSelectEtf,
}: {
  etfs: EtfItem[]
  selectedEtfId: number | null
  onSelectEtf: (id: number) => void
}) {
  const { deltaTextClass } = useTheme()
  const etfId = selectedEtfId || etfs[0]?.id || null
  const [data, setData] = useState<any>(null)

  useEffect(() => {
    if (!etfId) return
    api.getBreakdown(etfId).then(setData).catch(() => setData(null))
  }, [etfId])

  const currentEtf = etfs.find((e) => e.id === etfId)
  const isBond = currentEtf?.asset_class === 'BOND'

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4 flex flex-wrap items-center gap-3">
        <select
          value={etfId || ''}
          onChange={(e) => onSelectEtf(Number(e.target.value))}
          className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-sm font-semibold min-w-[240px]"
        >
          {etfs.map((e) => (
            <option key={e.id} value={e.id}>
              {e.symbol} — {e.name} ({e.market}/{e.asset_class === 'BOND' ? '債券型' : '股票型'})
            </option>
          ))}
        </select>
        {data?.as_of_date && (
          <span className="text-xs text-slate-500">基準日：{data.as_of_date}{data.compare_date ? `（對比 ${data.compare_date}）` : ''}</span>
        )}
      </div>

      {!data?.has_data ? (
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-10 text-center text-sm text-slate-400">
          此 ETF 尚無快照資料，請先至總覽頁同步。
        </div>
      ) : (
        <>
          {isBond && (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <StatCard
                title="加權平均票面利率 (Coupon)"
                value={data.weighted_avg_coupon_pct !== null ? `${data.weighted_avg_coupon_pct.toFixed(2)}%` : '-'}
                subtitle="僅計入具備票息欄位之債券持倉"
              />
              <StatCard
                title="20Y+ 超長天期佔比"
                value={`${(data.maturity_buckets.find((b: any) => b.bucket === '20Y+')?.weight_pct ?? 0).toFixed(2)}%`}
                subtitle="利率敏感度指標區間"
              />
              <StatCard
                title="最新 CR10 前 10 大集中度"
                value={`${(data.concentration_history.at(-1)?.cr10 ?? 0).toFixed(2)}%`}
                subtitle={`HHI 指數：${(data.concentration_history.at(-1)?.hhi ?? 0).toFixed(0)}`}
              />
            </div>
          )}

          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
              <h3 className="text-sm font-semibold mb-2">{isBond ? '債券剩餘到期年期分布' : '產業權重分布 (%)'}</h3>
              {isBond ? (
                <SimpleBarChart
                  labels={data.maturity_buckets.map((b: any) => b.bucket)}
                  values={data.maturity_buckets.map((b: any) => b.weight_pct)}
                  color="#f59e0b"
                />
              ) : (
                <SimpleBarChart
                  horizontal
                  height={320}
                  labels={data.sectors.slice(0, 12).map((s: any) => s.name)}
                  values={data.sectors.slice(0, 12).map((s: any) => s.weight_to)}
                />
              )}
            </div>

            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
              <h3 className="text-sm font-semibold mb-2">{isBond && data.credit_ratings?.length > 0 ? '信用評等分布' : '國家 / 地區分布'}</h3>
              <SimplePieChart
                height={300}
                data={(isBond && data.credit_ratings?.length > 0 ? data.credit_ratings : data.countries).slice(0, 12).map((x: any) => ({ name: x.name, value: x.weight_pct }))}
              />
            </div>
          </div>

          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4">
              <h3 className="text-sm font-semibold mb-2">集中度趨勢（CR10 & HHI）</h3>
              <ConcentrationTrendChart series={data.concentration_history || []} />
            </div>
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4 overflow-y-auto max-h-[320px]">
              <h3 className="text-sm font-semibold mb-2">產業 / 類別配置漂移明細</h3>
              <table className="w-full text-xs">
                <thead className="sticky top-0 bg-slate-50 dark:bg-slate-900 text-slate-500">
                  <tr>
                    <th className="text-left px-2 py-2">類別</th>
                    <th className="text-right px-2 py-2">前期權重</th>
                    <th className="text-right px-2 py-2">本期權重</th>
                    <th className="text-right px-2 py-2">變化 Δ%</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                  {data.sectors.map((s: any) => (
                    <tr key={s.name}>
                      <td className="px-2 py-1.5">{s.name}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums text-slate-500">{s.weight_from !== null ? `${s.weight_from.toFixed(2)}%` : '-'}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums font-medium">{s.weight_to.toFixed(2)}%</td>
                      <td className={`px-2 py-1.5 text-right tabular-nums ${deltaTextClass(s.delta)}`}>{formatPct(s.delta, 2, true)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
