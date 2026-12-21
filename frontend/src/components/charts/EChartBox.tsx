import React, { useEffect, useRef } from 'react'
import * as echarts from 'echarts'
import { useTheme } from '../../contexts/ThemeContext'

interface EChartBoxProps {
  option: echarts.EChartsOption
  height?: number | string
  className?: string
  onChartClick?: (params: any) => void
}

export function EChartBox({ option, height = 320, className = '', onChartClick }: EChartBoxProps) {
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
  }, [option, onChartClick, theme])

  return <div ref={containerRef} style={{ height }} className={`w-full ${className}`} />
}
