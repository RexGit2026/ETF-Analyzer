import React, { useMemo } from 'react'
import type * as echarts from 'echarts'
import { EChartBox } from './EChartBox'
import { useTheme } from '../../contexts/ThemeContext'

export function HoldingHistoryChart({ series }: { series: Array<{ as_of_date: string; weight_pct: number; qty: number | null }> }) {
  const { theme } = useTheme()
  const option = useMemo<echarts.EChartsOption>(() => ({
    tooltip: { trigger: 'axis' },
    legend: { top: 0, textStyle: { color: theme === 'dark' ? '#cbd5e1' : '#334155', fontSize: 11 } },
    grid: { left: 16, right: 16, top: 34, bottom: 26, containLabel: true },
    xAxis: { type: 'category', data: series.map((s) => s.as_of_date) },
    yAxis: [
      { type: 'value', name: '權重%', splitLine: { lineStyle: { color: theme === 'dark' ? '#1e293b' : '#e2e8f0' } } },
      { type: 'value', name: '股數/面額', splitLine: { show: false } },
    ],
    series: [
      {
        name: '權重 (%)',
        type: 'line',
        smooth: true,
        lineStyle: { width: 2.5, color: '#3b82f6' },
        itemStyle: { color: '#3b82f6' },
        data: series.map((s) => s.weight_pct),
      },
      {
        name: '持股數量',
        type: 'bar',
        yAxisIndex: 1,
        barMaxWidth: 26,
        itemStyle: { color: 'rgba(99, 102, 241, 0.45)' },
        data: series.map((s) => s.qty),
      },
    ],
  }), [series, theme])
  return <EChartBox option={option} height={260} />
}

export function OverlapHeatmapChart({
  labels,
  matrix,
  onSelectCell,
}: {
  labels: string[]
  matrix: number[][]
  onSelectCell?: (i: number, j: number) => void
}) {
  const { theme } = useTheme()
  const option = useMemo<echarts.EChartsOption>(() => {
    const pts: Array<[number, number, number]> = []
    for (let i = 0; i < matrix.length; i++) {
      for (let j = 0; j < matrix[i].length; j++) {
        pts.push([j, i, matrix[i][j]])
      }
    }
    return {
      tooltip: {
        position: 'top',
        formatter: (p: any) => `${labels[p.value[1]]} × ${labels[p.value[0]]}: <b>${p.value[2].toFixed(2)}%</b>`,
      },
      grid: { left: 70, right: 20, top: 20, bottom: 56 },
      xAxis: {
        type: 'category',
        data: labels,
        axisLabel: { rotate: 25, color: theme === 'dark' ? '#cbd5e1' : '#334155' },
        splitArea: { show: true },
      },
      yAxis: {
        type: 'category',
        data: labels,
        axisLabel: { color: theme === 'dark' ? '#cbd5e1' : '#334155' },
        splitArea: { show: true },
      },
      visualMap: {
        min: 0,
        max: 100,
        calculable: false,
        orient: 'horizontal',
        left: 'center',
        bottom: 0,
        inRange: {
          color: theme === 'dark'
            ? ['#0f172a', '#1d4ed8', '#38bdf8', '#f59e0b', '#f43f5e']
            : ['#f1f5f9', '#bfdbfe', '#3b82f6', '#f59e0b', '#e11d48'],
        },
      },
      series: [
        {
          type: 'heatmap',
          data: pts,
          label: {
            show: true,
            fontSize: 11,
            color: '#fff',
            formatter: (p: any) => `${Number(p.value[2]).toFixed(1)}%`,
          },
          emphasis: { itemStyle: { shadowBlur: 8, shadowColor: 'rgba(0,0,0,0.4)' } },
        },
      ],
    }
  }, [labels, matrix, theme])

  return (
    <EChartBox
      option={option}
      height={Math.max(320, labels.length * 46 + 90)}
      onChartClick={(p) => {
        if (onSelectCell && Array.isArray(p?.value)) onSelectCell(p.value[1], p.value[0])
      }}
    />
  )
}

export function SimpleBarChart({
  labels,
  values,
  unit = '%',
  horizontal = false,
  color = '#3b82f6',
  height = 300,
}: {
  labels: string[]
  values: number[]
  unit?: string
  horizontal?: boolean
  color?: string
  height?: number
}) {
  const { theme } = useTheme()
  const option = useMemo<echarts.EChartsOption>(() => ({
    tooltip: {
      trigger: 'axis',
      formatter: (ps: any) => {
        const arr = Array.isArray(ps) ? ps : [ps]
        return `${arr[0].name}: <b>${Number(arr[0].value).toFixed(2)}${unit}</b>`
      },
    },
    grid: { left: 16, right: 24, top: 20, bottom: 24, containLabel: true },
    xAxis: horizontal
      ? { type: 'value', axisLabel: { formatter: `{value}${unit}` }, splitLine: { lineStyle: { color: theme === 'dark' ? '#1e293b' : '#e2e8f0' } } }
      : { type: 'category', data: labels, axisLabel: { rotate: labels.length > 6 ? 25 : 0, color: theme === 'dark' ? '#cbd5e1' : '#334155', fontSize: 11 } },
    yAxis: horizontal
      ? { type: 'category', data: [...labels].reverse(), axisLabel: { color: theme === 'dark' ? '#cbd5e1' : '#334155', fontSize: 11 } }
      : { type: 'value', axisLabel: { formatter: `{value}${unit}` }, splitLine: { lineStyle: { color: theme === 'dark' ? '#1e293b' : '#e2e8f0' } } },
    series: [
      {
        type: 'bar',
        data: horizontal ? [...values].reverse() : values,
        barMaxWidth: 28,
        itemStyle: { color, borderRadius: horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0] },
      },
    ],
  }), [labels, values, unit, horizontal, color, theme])
  return <EChartBox option={option} height={height} />
}

export function SimplePieChart({
  data,
  height = 260,
}: {
  data: Array<{ name: string; value: number }>
  height?: number
}) {
  const { theme } = useTheme()
  const option = useMemo<echarts.EChartsOption>(() => ({
    tooltip: { trigger: 'item', formatter: '{b}: <b>{c}%</b> ({d}%)' },
    legend: {
      bottom: 0,
      type: 'scroll',
      textStyle: { color: theme === 'dark' ? '#cbd5e1' : '#334155', fontSize: 11 },
    },
    series: [
      {
        type: 'pie',
        radius: ['42%', '70%'],
        center: ['50%', '44%'],
        itemStyle: { borderRadius: 4, borderColor: theme === 'dark' ? '#0b1120' : '#ffffff', borderWidth: 2 },
        label: { show: false },
        data: data.filter((d) => d.value > 0),
      },
    ],
  }), [data, theme])
  return <EChartBox option={option} height={height} />
}

export function ConcentrationTrendChart({
  series,
}: {
  series: Array<{ as_of_date: string; cr10: number; hhi: number }>
}) {
  const { theme } = useTheme()
  const option = useMemo<echarts.EChartsOption>(() => ({
    tooltip: { trigger: 'axis' },
    legend: { top: 0, textStyle: { color: theme === 'dark' ? '#cbd5e1' : '#334155', fontSize: 11 } },
    grid: { left: 16, right: 16, top: 34, bottom: 26, containLabel: true },
    xAxis: { type: 'category', data: series.map((s) => s.as_of_date) },
    yAxis: [
      { type: 'value', name: 'CR10 (%)', splitLine: { lineStyle: { color: theme === 'dark' ? '#1e293b' : '#e2e8f0' } } },
      { type: 'value', name: 'HHI', splitLine: { show: false } },
    ],
    series: [
      { name: '前 10 大集中度 (CR10 %)', type: 'line', smooth: true, itemStyle: { color: '#3b82f6' }, data: series.map((s) => s.cr10) },
      { name: 'HHI 指數', type: 'line', yAxisIndex: 1, smooth: true, itemStyle: { color: '#f59e0b' }, data: series.map((s) => s.hhi) },
    ],
  }), [series, theme])
  return <EChartBox option={option} height={260} />
}
