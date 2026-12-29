import React, { useEffect, useRef } from 'react'
import * as echarts from 'echarts'
import { useTheme } from '../../contexts/ThemeContext'

interface EChartBoxProps {
  option: echarts.EChartsOption
  height?: number | string
  className?: string
  onChartClick?: (params: any) => void
  onLegendSelectChanged?: (selected: Record<string, boolean>) => void
}

export function EChartBox({ option, height = 320, className = '', onChartClick, onLegendSelectChanged }: EChartBoxProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<echarts.ECharts | null>(null)
  const { theme } = useTheme()

  useEffect(() => {
    if (!containerRef.current) return
    const chart = echarts.init(containerRef.current, theme === 'dark' ? 'dark' : undefined)
    chartRef.current = chart
    const ro = new ResizeObserver(() => chart.resize())
    ro.observe(containerRef.current)
    return () => {
      ro.disconnect()
      chart.dispose()
      chartRef.current = null
    }
  }, [theme])

  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    chart.setOption(
      {
        backgroundColor: 'transparent',
        ...option,
      },
      true,
    )
    if (onChartClick) {
      chart.off('click')
      chart.on('click', onChartClick)
    }
    chart.off('legendselectchanged')
    if (onLegendSelectChanged) {
      chart.on('legendselectchanged', (params: any) => {
        if (params && params.selected) {
          onLegendSelectChanged({ ...params.selected })
        }
      })
    }
  }, [option, onChartClick, onLegendSelectChanged, theme])

  return <div ref={containerRef} style={{ height }} className={`w-full ${className}`} />
}
