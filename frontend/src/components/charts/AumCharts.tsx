import React, { useMemo } from 'react'
import type * as echarts from 'echarts'
import { EChartBox } from './EChartBox'
import { useTheme } from '../../contexts/ThemeContext'
import { formatCompactCurrency } from '../../utils/format'
import type { AumAttributionResponse } from '../../types'

export function AumWaterfallChart({ data }: { data: AumAttributionResponse }) {
  const { upHex, downHex, theme } = useTheme()

  const option = useMemo<echarts.EChartsOption>(() => {
    if (!data.summary) return {}
    const s = data.summary
    const ccy = s.currency
    const start = s.aum_start
    const price = s.price_contrib_native
    const flow = s.flow_contrib_native
    const end = s.aum_end

    const afterPrice = start + price
    const assist = [
      0,
      price >= 0 ? start : afterPrice,
      flow >= 0 ? afterPrice : afterPrice + flow,
      0,
    ]
    const labels = [`期初規模\n(${s.from_date})`, '價格/淨值貢獻', '申購/贖回貢獻', `期末規模\n(${s.to_date})`]
    const values = [
      { value: start, itemStyle: { color: '#6366f1' } },
      { value: Math.abs(price), itemStyle: { color: price >= 0 ? upHex : downHex } },
      { value: Math.abs(flow), itemStyle: { color: flow >= 0 ? upHex : downHex } },
      { value: end, itemStyle: { color: '#3b82f6' } },
    ]
    const rawVals = [start, price, flow, end]

    return {
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        formatter: (params: any) => {
          const idx = params[0]?.dataIndex ?? 0
          return `${labels[idx].replace('\n', ' ')}<br/><b>${formatCompactCurrency(rawVals[idx], ccy, idx === 1 || idx === 2)}</b>`
        },
      },
      grid: { left: 16, right: 16, top: 32, bottom: 44, containLabel: true },
      xAxis: {
        type: 'category',
        data: labels,
        axisLabel: { color: theme === 'dark' ? '#cbd5e1' : '#334155', fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        axisLabel: {
          color: theme === 'dark' ? '#94a3b8' : '#64748b',
          formatter: (v: number) => formatCompactCurrency(v, ccy),
        },
        splitLine: { lineStyle: { color: theme === 'dark' ? '#1e293b' : '#e2e8f0' } },
      },
      series: [
        {
          type: 'bar',
          stack: 'wf',
          silent: true,
          itemStyle: { borderColor: 'transparent', color: 'transparent' },
          emphasis: { itemStyle: { borderColor: 'transparent', color: 'transparent' } },
          data: assist,
        },
        {
          type: 'bar',
          stack: 'wf',
          barWidth: '48%',
          label: {
            show: true,
            position: 'top',
            fontSize: 11,
            color: theme === 'dark' ? '#e2e8f0' : '#0f172a',
            formatter: (p: any) => formatCompactCurrency(rawVals[p.dataIndex], ccy, p.dataIndex === 1 || p.dataIndex === 2),
          },
          data: values,
        },
      ],
    }
  }, [data, upHex, downHex, theme])

  return <EChartBox option={option} height={300} />
}

export function AumCumulativeChart({ data }: { data: AumAttributionResponse }) {
  const { upHex, downHex, theme } = useTheme()

  const option = useMemo<echarts.EChartsOption>(() => {
    const ccy = data.summary?.currency || data.etf.currency
    const dates = data.series.map((p) => p.as_of_date)
    const cumFlow = data.series.map((p) => p.cum_flow_contrib ?? 0)
    const cumPrice = data.series.map((p) => p.cum_price_contrib ?? 0)
    const prem = data.series.map((p) => p.premium_discount_pct)

    return {
      tooltip: {
        trigger: 'axis',
        formatter: (params: any) => {
          const arr = Array.isArray(params) ? params : [params]
          const dt = arr[0]?.axisValue ?? ''
          const lines = arr.map((p: any) => {
            if (p.seriesName === '折溢價 %') {
              return `${p.marker}${p.seriesName}: <b>${p.value !== null && p.value !== undefined ? Number(p.value).toFixed(2) + '%' : '-'}</b>`
            }
            return `${p.marker}${p.seriesName}: <b>${formatCompactCurrency(Number(p.value), ccy, true)}</b>`
          })
          return `${dt}<br/>${lines.join('<br/>')}`
        },
      },
      legend: {
        top: 0,
        textStyle: { color: theme === 'dark' ? '#cbd5e1' : '#334155', fontSize: 11 },
      },
      grid: { left: 16, right: 16, top: 38, bottom: 28, containLabel: true },
      xAxis: {
        type: 'category',
        data: dates,
        axisLabel: { color: theme === 'dark' ? '#94a3b8' : '#64748b', fontSize: 11 },
      },
      yAxis: [
        {
          type: 'value',
          name: '累計貢獻',
          axisLabel: {
            color: theme === 'dark' ? '#94a3b8' : '#64748b',
            formatter: (v: number) => formatCompactCurrency(v, ccy),
          },
          splitLine: { lineStyle: { color: theme === 'dark' ? '#1e293b' : '#e2e8f0' } },
        },
        {
          type: 'value',
          name: '折溢價 %',
          axisLabel: { color: theme === 'dark' ? '#94a3b8' : '#64748b', formatter: (v: number) => `${v}%` },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: '累計申贖貢獻',
          type: 'bar',
          data: cumFlow.map((v) => ({ value: v, itemStyle: { color: v >= 0 ? upHex : downHex, opacity: 0.7 } })),
          barMaxWidth: 28,
        },
        {
          name: '累計價格貢獻',
          type: 'line',
          smooth: true,
          symbolSize: 6,
          lineStyle: { width: 2.5, color: '#6366f1' },
          itemStyle: { color: '#6366f1' },
          data: cumPrice,
        },
        {
          name: '折溢價 %',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          symbolSize: 4,
          lineStyle: { width: 1.5, type: 'dashed', color: '#f59e0b' },
          itemStyle: { color: '#f59e0b' },
          data: prem,
        },
      ],
    }
  }, [data, upHex, downHex, theme])

  return <EChartBox option={option} height={300} />
}
