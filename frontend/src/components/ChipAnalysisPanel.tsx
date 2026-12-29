import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import * as echarts from 'echarts'
import { ChevronDown, ChevronRight, Download, KeyRound, RefreshCw, X } from 'lucide-react'
import { api, IS_STATIC_MODE } from '../api/client'
import { useTheme } from '../contexts/ThemeContext'
import type { ChipPayload, ChipRow, EtfItem } from '../types'

const TOKEN_KEY = 'etf_finmind_token_v1'
const SYNC_GROUP = 'etf-chip-sync-group'
const GRID_LEFT = 78
const GRID_RIGHT = 82

type PanelId = 'kline' | 'volume' | 'foreign' | 'creation' | 'dealer' | 'margin' | 'sbl'
type DualPanelId = 'foreign' | 'creation' | 'dealer' | 'margin'
type DealerSubView = 'all' | 'self' | 'hedge'
type TableUnit = 'lots' | 'pct_vol' | 'est_yi'

const MA_DEFS = [
  { p: 5, color: '#2563eb', label: 'MA5' },
  { p: 10, color: '#f59e0b', label: 'MA10' },
  { p: 20, color: '#a855f7', label: 'MA20' },
  { p: 60, color: '#0d9488', label: 'MA60' },
  { p: 120, color: '#ec4899', label: 'MA120' },
  { p: 240, color: '#64748b', label: 'MA240' },
] as const

const PANEL_DEFS: Array<{ id: PanelId; title: string; dual: boolean; defaultH: number }> = [
  { id: 'kline', title: '1. K線 + 均線 (5/10/20/60/120/240) + 淨值 + FRVP', dual: false, defaultH: 380 },
  { id: 'volume', title: '2. 成交量', dual: false, defaultH: 135 },
  { id: 'foreign', title: '3. 外資', dual: true, defaultH: 175 },
  { id: 'creation', title: '4. 贖回/申購', dual: true, defaultH: 175 },
  { id: 'dealer', title: '5. 自營商', dual: true, defaultH: 175 },
  { id: 'margin', title: '6. 融資', dual: true, defaultH: 175 },
  { id: 'sbl', title: '7. 借券（借券餘額 / 借券賣出餘額 / 借券賣出比）', dual: false, defaultH: 185 },
]

const RANGE_PRESETS = [
  { label: '1M', months: 1 },
  { label: '3M', months: 3 },
  { label: '6M', months: 6 },
  { label: '1Y', months: 12 },
  { label: '2Y', months: 24 },
  { label: '3Y', months: 36 },
]

function isoToday(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function shiftMonthsIso(endIso: string, months: number): string {
  const d = new Date(`${endIso}T00:00:00`)
  d.setMonth(d.getMonth() - months)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function fmtN(v: number | null | undefined, d = 2): string {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return '—'
  return Number(v).toLocaleString('zh-TW', { minimumFractionDigits: d, maximumFractionDigits: d })
}

function fmtInt(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return '—'
  return Math.round(Number(v)).toLocaleString('zh-TW')
}

function fmtSigned(v: number | null | undefined, d = 2, sfx = ''): string {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return '—'
  const num = Number(v)
  return `${num > 0 ? '+' : ''}${fmtN(num, d)}${sfx}`
}

function fmtAxisCompact(v: number): string {
  if (!Number.isFinite(v)) return ''
  const a = Math.abs(v)
  if (a >= 1e6) return `${(v / 1e4).toFixed(0)}萬`
  if (a >= 1e4) return `${(v / 1e4).toFixed(1)}萬`
  if (a >= 1e3) return `${(v / 1e3).toFixed(1)}k`
  return Number(v).toFixed(a < 10 && a > 0 ? 1 : 0)
}

function mkSwatch(color: string, kind: 'line' | 'bar' | 'dashed' = 'line'): string {
  if (kind === 'bar') {
    return `<span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:${color};vertical-align:middle;margin-right:5px;"></span>`
  }
  if (kind === 'dashed') {
    return `<span style="display:inline-block;width:14px;height:0;border-top:2px dashed ${color};vertical-align:middle;margin-right:5px;"></span>`
  }
  return `<span style="display:inline-block;width:14px;height:0;border-top:2px solid ${color};vertical-align:middle;margin-right:5px;"></span>`
}

function computeNiceAxisBounds(values: Array<number | null | undefined>, includeZero = true): { min?: number; max?: number; interval?: number } {
  let rawMin = Infinity
  let rawMax = -Infinity
  let has = false
  for (const v of values) {
    if (v === null || v === undefined || !Number.isFinite(Number(v))) continue
    const n = Number(v)
    if (n < rawMin) rawMin = n
    if (n > rawMax) rawMax = n
    has = true
  }
  if (!has) return {}
  if (includeZero) {
    rawMin = Math.min(0, rawMin)
    rawMax = Math.max(0, rawMax)
  }
  if (rawMax === rawMin) {
    const pad = Math.abs(rawMax) * 0.1 || 1
    rawMin -= pad
    rawMax += pad
  }
  const span = rawMax - rawMin
  const padMin = includeZero && rawMin === 0 ? 0 : rawMin - span * 0.08
  const padMax = includeZero && rawMax === 0 ? 0 : rawMax + span * 0.08
  const rawStep = (padMax - padMin) / 5
  const exp = Math.floor(Math.log10(Math.max(rawStep, 1e-9)))
  const pow = Math.pow(10, exp)
  const frac = rawStep / pow
  let niceFrac = 10
  if (frac <= 1) niceFrac = 1
  else if (frac <= 2) niceFrac = 2
  else if (frac <= 2.5) niceFrac = 2.5
  else if (frac <= 5) niceFrac = 5
  const step = niceFrac * pow
  const clean = (x: number) => Number(x.toFixed(6))
  return {
    min: clean(Math.floor(padMin / step) * step),
    max: clean(Math.ceil(padMax / step) * step),
    interval: clean(step),
  }
}

interface FrvpResult {
  buckets: Array<{
    idx: number
    low: number
    high: number
    mid: number
    upVol: number
    downVol: number
    totalVol: number
    isPoc: boolean
    inVa: boolean
  }>
  pocIdx: number
  pocPrice: number
  vah: number
  val: number
  maxBinVol: number
  totalVol: number
}

function computeFrvpClient(rows: ChipRow[], sIdx: number, eIdx: number, bins: number): FrvpResult | null {
  if (!rows.length) return null
  const sub = rows.slice(sIdx, eIdx + 1)
  if (!sub.length) return null
  const nBins = Math.max(10, Math.min(Number(bins) || 40, 100))
  let minP = Infinity
  let maxP = -Infinity
  for (const r of sub) {
    if (r.low < minP) minP = r.low
    if (r.high > maxP) maxP = r.high
  }
  if (!Number.isFinite(minP) || !Number.isFinite(maxP)) return null
  if (maxP <= minP) maxP = minP + 1
  const step = (maxP - minP) / nBins
  const buckets = Array.from({ length: nBins }, (_, i) => ({
    idx: i,
    low: minP + i * step,
    high: minP + (i + 1) * step,
    mid: minP + (i + 0.5) * step,
    upVol: 0,
    downVol: 0,
    totalVol: 0,
    isPoc: false,
    inVa: false,
  }))
  let totalVol = 0
  for (const r of sub) {
    const v = Number(r.volume) || 0
    if (v <= 0) continue
    totalVol += v
    const isUp = (Number(r.close) || 0) >= (Number(r.open) || 0)
    const lo = Number(r.low)
    const hi = Number(r.high)
    const span = hi - lo
    if (span <= 1e-9) {
      const bi = Math.max(0, Math.min(nBins - 1, Math.floor((r.close - minP) / step)))
      if (isUp) buckets[bi].upVol += v
      else buckets[bi].downVol += v
      buckets[bi].totalVol += v
    } else {
      const b0 = Math.max(0, Math.floor((lo - minP) / step))
      const b1 = Math.min(nBins - 1, Math.floor((hi - minP) / step))
      for (let bi = b0; bi <= b1; bi++) {
        const bLo = minP + bi * step
        const bHi = bLo + step
        const overlap = Math.max(0, Math.min(hi, bHi) - Math.max(lo, bLo))
        if (overlap <= 0) continue
        const share = v * (overlap / span)
        if (isUp) buckets[bi].upVol += share
        else buckets[bi].downVol += share
        buckets[bi].totalVol += share
      }
    }
  }
  let pocIdx = 0
  let maxBinVol = 0
  for (let i = 0; i < nBins; i++) {
    if (buckets[i].totalVol > maxBinVol) {
      maxBinVol = buckets[i].totalVol
      pocIdx = i
    }
  }
  buckets[pocIdx].isPoc = true
  const targetVa = totalVol * 0.7
  let vaVol = buckets[pocIdx].totalVol
  buckets[pocIdx].inVa = true
  let loI = pocIdx
  let hiI = pocIdx
  while (vaVol < targetVa && (loI > 0 || hiI < nBins - 1)) {
    const lv = loI > 0 ? buckets[loI - 1].totalVol : -1
    const rv = hiI < nBins - 1 ? buckets[hiI + 1].totalVol : -1
    if (rv >= lv && hiI < nBins - 1) {
      hiI++
      vaVol += buckets[hiI].totalVol
      buckets[hiI].inVa = true
    } else if (loI > 0) {
      loI--
      vaVol += buckets[loI].totalVol
      buckets[loI].inVa = true
    } else {
      break
    }
  }
  return {
    buckets,
    pocIdx,
    pocPrice: buckets[pocIdx].mid,
    vah: buckets[hiI].high,
    val: buckets[loI].low,
    maxBinVol,
    totalVol,
  }
}

function getStoredToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) || ''
  } catch {
    return ''
  }
}

function setStoredToken(tok: string): void {
  try {
    if (tok.trim()) localStorage.setItem(TOKEN_KEY, tok.trim())
    else localStorage.removeItem(TOKEN_KEY)
  } catch {
    // ignore
  }
}

export function ChipAnalysisPanel({ etf }: { etf: EtfItem }) {
  const { theme, colorScheme, deltaTextClass } = useTheme()
  const isDark = theme === 'dark'
  const upHex = colorScheme === 'tw_red_up' ? '#dc2626' : '#16a34a'
  const downHex = colorScheme === 'tw_red_up' ? '#16a34a' : '#dc2626'
  const upBarHex = colorScheme === 'tw_red_up' ? '#ef4444' : '#22c55e'
  const downBarHex = colorScheme === 'tw_red_up' ? '#16a34a' : '#ef4444'
  const upBarNetSoft = colorScheme === 'tw_red_up' ? 'rgba(239,68,68,0.52)' : 'rgba(34,197,94,0.52)'
  const downBarNetSoft = colorScheme === 'tw_red_up' ? 'rgba(22,163,74,0.52)' : 'rgba(239,68,68,0.52)'
  const axisTextHex = isDark ? '#94a3b8' : '#475569'
  const legendTextHex = isDark ? '#cbd5e1' : '#334155'
  const splitLineHex = isDark ? 'rgba(148,163,184,0.12)' : '#f1f5f9'
  const axisLineHex = isDark ? '#334155' : '#cbd5e1'

  const initEnd = useMemo(() => isoToday(), [])
  const [rangePreset, setRangePreset] = useState<string>('1Y')
  const [startDate, setStartDate] = useState<string>(() => shiftMonthsIso(initEnd, 12))
  const [endDate, setEndDate] = useState<string>(initEnd)
  const [activeSubTab, setActiveSubTab] = useState<'charts' | 'tables'>('charts')
  const [payload, setPayload] = useState<ChipPayload | null>(null)
  const [loading, setLoading] = useState(false)
  const [loadingMsg, setLoadingMsg] = useState('正在載入價量與多方籌碼資料...')
  const [error, setError] = useState('')
  const [exporting, setExporting] = useState(false)

  const [maVisible, setMaVisible] = useState<Record<number, boolean>>({ 5: true, 10: true, 20: true, 60: true, 120: true, 240: true })
  const [navVisible, setNavVisible] = useState(true)
  const [frvpEnabled, setFrvpEnabled] = useState(true)
  const [frvpBins, setFrvpBins] = useState(40)
  const [frvpStartDate, setFrvpStartDate] = useState('')
  const [frvpEndDate, setFrvpEndDate] = useState('')
  const frvpCustomRef = useRef(false)

  const [panelModes, setPanelModes] = useState<Record<DualPanelId, 1 | 2>>({
    foreign: 1,
    creation: 1,
    dealer: 1,
    margin: 1,
  })
  const [dealerSubView, setDealerSubView] = useState<DealerSubView>('all')
  const [panelCollapsed, setPanelCollapsed] = useState<Record<PanelId, boolean>>({
    kline: false,
    volume: false,
    foreign: false,
    creation: false,
    dealer: false,
    margin: false,
    sbl: false,
  })
  const [panelHeights, setPanelHeights] = useState<Record<PanelId, number>>({
    kline: 380,
    volume: 135,
    foreign: 175,
    creation: 175,
    dealer: 175,
    margin: 175,
    sbl: 185,
  })
  const [zoomRange, setZoomRange] = useState<[number, number]>([0, 100])
  const zoomRef = useRef<[number, number]>([0, 100])
  const isSyncingZoomRef = useRef(false)
  const zoomRafRef = useRef(0)

  const [tableUnit, setTableUnit] = useState<TableUnit>('est_yi')
  const [statCollapsed, setStatCollapsed] = useState<{ table1: boolean; table2: boolean }>({ table1: false, table2: false })
  const [tokenModalOpen, setTokenModalOpen] = useState(false)
  const [tokenDraft, setTokenDraft] = useState('')

  const chartElsRef = useRef<Record<string, HTMLDivElement | null>>({})
  const chartsRef = useRef<Record<string, echarts.ECharts | null>>({})
  const frvpGeomRef = useRef<{ leftX: number; rightX: number; gTop: number; gBot: number; gLeft: number; gRight: number; fStartIdx: number; fEndIdx: number } | null>(null)
  const frvpDragRef = useRef<{ mode: 'left' | 'right' | 'pan' | 'brush'; origStart: number; origEnd: number; anchorIdx: number; startMouseIdx: number; rafId: number } | null>(null)
  const rowsRef = useRef<ChipRow[]>([])
  const frvpEnabledRef = useRef(frvpEnabled)
  frvpEnabledRef.current = frvpEnabled

  const unitLabelShort = payload?.primary_unit === 'shares' ? '股' : '張'

  const getVisibleIndexBounds = useCallback((rows: ChipRow[], zr: [number, number]): [number, number] => {
    const n = rows.length
    if (!n) return [0, 0]
    let s = Math.floor((zr[0] / 100) * n)
    let e = Math.ceil((zr[1] / 100) * n) - 1
    s = Math.max(0, Math.min(s, n - 1))
    e = Math.max(s, Math.min(e, n - 1))
    return [s, e]
  }, [])

  const getFrvpIndexBounds = useCallback((rows: ChipRow[], sDt: string, eDt: string): [number, number] => {
    const n = rows.length
    if (!n) return [0, 0]
    let sIdx = 0
    let eIdx = n - 1
    if (sDt) {
      const i = rows.findIndex((r) => r.date >= sDt)
      sIdx = i === -1 ? n - 1 : i
    }
    if (eDt) {
      let found = -1
      for (let i = n - 1; i >= 0; i--) {
        if (rows[i].date <= eDt) {
          found = i
          break
        }
      }
      eIdx = found === -1 ? 0 : found
    }
    if (eIdx < sIdx) eIdx = sIdx
    return [sIdx, eIdx]
  }, [])

  const fetchChip = useCallback(
    async (sDate: string, eDate: string, force = false) => {
      setLoading(true)
      setLoadingMsg('正在載入價量與多方籌碼資料...')
      setError('')
      try {
        const res = await api.getChipData({
          etfId: etf.id,
          symbol: etf.symbol,
          start: sDate,
          end: eDate,
          force,
          token: getStoredToken(),
        })
        setPayload(res)
        rowsRef.current = res.rows || []
        if (res.rows && res.rows.length > 0) {
          const minD = res.rows[0].date
          const maxD = res.rows[res.rows.length - 1].date
          if (!frvpCustomRef.current || !frvpStartDate || !frvpEndDate || frvpEndDate < minD || frvpStartDate > maxD) {
            setFrvpStartDate(minD)
            setFrvpEndDate(maxD)
          }
        }
        setZoomRange([0, 100])
        zoomRef.current = [0, 100]
      } catch (err: any) {
        setError(err.message || '載入籌碼資料失敗')
        setPayload(null)
        rowsRef.current = []
      } finally {
        setLoading(false)
      }
    },
    [etf.id, etf.symbol],
  )

  // Reset when ETF changes
  useEffect(() => {
    frvpCustomRef.current = false
    setFrvpStartDate('')
    setFrvpEndDate('')
    fetchChip(startDate, endDate, false)
  }, [etf.id])

  const handleBackfill = async () => {
    setLoading(true)
    setLoadingMsg('正在補齊選定區間之 TWSE TWT72U 官方借券餘額（完成後永久快取）...')
    setError('')
    try {
      const res = await api.backfillChipData({
        etfId: etf.id,
        symbol: etf.symbol,
        start: startDate,
        end: endDate,
        token: getStoredToken(),
      })
      setPayload(res)
      rowsRef.current = res.rows || []
    } catch (err: any) {
      setError(`補齊失敗：${err.message || err}`)
    } finally {
      setLoading(false)
    }
  }

  const handleExport = async () => {
    if (!payload || !payload.rows.length) return
    setExporting(true)
    try {
      const [vs, ve] = getVisibleIndexBounds(payload.rows, zoomRef.current)
      const [fs, fe] = getFrvpIndexBounds(payload.rows, frvpStartDate, frvpEndDate)
      const blob = await api.exportChipExcel(
        {
          etf_id: etf.id,
          symbol: etf.symbol,
          start: startDate,
          end: endDate,
          unit: tableUnit,
          visible_start_idx: vs,
          visible_end_idx: ve,
          frvp_start_idx: fs,
          frvp_end_idx: fe,
          frvp_bins: frvpBins,
        },
        getStoredToken(),
      )
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      const dTag = payload.rows[payload.rows.length - 1].date.replace(/-/g, '')
      a.download = `成交量籌碼分析_${payload.target}_${payload.name}_${dTag}.xlsx`
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 4000)
    } catch (err: any) {
      setError(`匯出失敗：${err.message || err}`)
    } finally {
      setExporting(false)
    }
  }

  // Cleanup ECharts instances on unmount or theme change
  useEffect(() => {
    return () => {
      if (zoomRafRef.current) cancelAnimationFrame(zoomRafRef.current)
      Object.values(chartsRef.current).forEach((ch) => {
        if (ch && !ch.isDisposed()) ch.dispose()
      })
      chartsRef.current = {}
    }
  }, [theme])

  const getOrCreateChart = useCallback(
    (key: string): echarts.ECharts | null => {
      const el = chartElsRef.current[key]
      if (!el) return null
      const existing = chartsRef.current[key]
      if (existing && !existing.isDisposed() && existing.getDom() === el) return existing
      if (existing && !existing.isDisposed()) existing.dispose()
      const ch = echarts.init(el, isDark ? 'dark' : undefined, { renderer: 'canvas' })
      ch.group = SYNC_GROUP
      chartsRef.current[key] = ch
      return ch
    },
    [isDark],
  )

  const updateFrvpGraphics = useCallback(
    (ch: echarts.ECharts, rows: ChipRow[]) => {
      if (ch.isDisposed() || !frvpEnabled || !rows.length) {
        frvpGeomRef.current = null
        if (!ch.isDisposed()) ch.setOption({ graphic: [] }, { notMerge: false })
        return
      }
      const [fStartIdx, fEndIdx] = getFrvpIndexBounds(rows, frvpStartDate, frvpEndDate)
      const w = ch.getWidth()
      const h = ch.getHeight()
      const gLeft = GRID_LEFT
      const gRight = w - GRID_RIGHT
      const gTop = 28
      const gBot = h - 22
      const pxSafe = (idx: number) => {
        const px = ch.convertToPixel({ xAxisIndex: 0 }, idx)
        if (typeof px !== 'number' || !Number.isFinite(px)) {
          const [vs, ve] = getVisibleIndexBounds(rows, zoomRef.current)
          const span = Math.max(1, ve - vs)
          return Math.max(gLeft, Math.min(gRight, gLeft + ((idx - vs) / span) * (gRight - gLeft)))
        }
        return Math.max(gLeft, Math.min(gRight, px))
      }
      const leftX = pxSafe(fStartIdx)
      const rightX = pxSafe(fEndIdx)
      frvpGeomRef.current = { leftX, rightX, gTop, gBot, gLeft, gRight, fStartIdx, fEndIdx }
      const spanW = Math.max(0, rightX - leftX)
      const elems: any[] = [
        {
          id: 'frvp-line-l',
          type: 'line',
          z: 50,
          silent: true,
          shape: { x1: leftX, y1: gTop, x2: leftX, y2: gBot },
          style: { stroke: '#2563eb', lineWidth: 1.8, lineDash: [4, 3] },
        },
        {
          id: 'frvp-line-r',
          type: 'line',
          z: 50,
          silent: true,
          shape: { x1: rightX, y1: gTop, x2: rightX, y2: gBot },
          style: { stroke: '#2563eb', lineWidth: 1.8, lineDash: [4, 3] },
        },
        {
          id: 'frvp-pill-l',
          type: 'group',
          x: Math.max(gLeft + 2, leftX - 2),
          y: gTop + 2,
          z: 52,
          silent: true,
          children: [
            { type: 'rect', shape: { x: 0, y: 0, width: 26, height: 15, r: 3 }, style: { fill: '#2563eb' } },
            { type: 'text', style: { x: 13, y: 8, text: '◀起', fill: '#fff', font: 'bold 9.5px sans-serif', align: 'center', verticalAlign: 'middle' } },
          ],
        },
        {
          id: 'frvp-pill-r',
          type: 'group',
          x: Math.min(gRight - 28, rightX - 24),
          y: gTop + 2,
          z: 52,
          silent: true,
          children: [
            { type: 'rect', shape: { x: 0, y: 0, width: 26, height: 15, r: 3 }, style: { fill: '#2563eb' } },
            { type: 'text', style: { x: 13, y: 8, text: '迄▶', fill: '#fff', font: 'bold 9.5px sans-serif', align: 'center', verticalAlign: 'middle' } },
          ],
        },
      ]
      if (spanW >= 18) {
        elems.push({
          id: 'frvp-pan-bar',
          type: 'rect',
          z: 49,
          silent: true,
          shape: { x: leftX, y: gTop, width: spanW, height: 10 },
          style: { fill: 'rgba(37,99,235,0.2)' },
        })
      }
      ch.setOption({ graphic: elems }, { notMerge: false })
    },
    [frvpEnabled, frvpStartDate, frvpEndDate, getFrvpIndexBounds, getVisibleIndexBounds],
  )

  const attachFrvpDragHandlers = useCallback(
    (ch: echarts.ECharts) => {
      if ((ch as any)._frvpDragBound) return
      ;(ch as any)._frvpDragBound = true
      const zr = ch.getZr()

      const pixelToIdx = (relX: number) => {
        const rows = rowsRef.current
        if (!rows.length) return 0
        const g = frvpGeomRef.current
        const raw = ch.convertFromPixel({ xAxisIndex: 0 }, relX)
        let idx: number
        if (typeof raw !== 'number' || !Number.isFinite(raw)) {
          const [vs, ve] = getVisibleIndexBounds(rows, zoomRef.current)
          const gL = g ? g.gLeft : GRID_LEFT
          const gR = g ? g.gRight : ch.getWidth() - GRID_RIGHT
          const ratio = Math.max(0, Math.min(1, (relX - gL) / Math.max(1, gR - gL)))
          idx = Math.round(vs + ratio * (ve - vs))
        } else {
          idx = Math.round(raw)
        }
        return Math.max(0, Math.min(rows.length - 1, idx))
      }

      zr.on('mousemove', (ev: any) => {
        if (frvpDragRef.current || !frvpEnabledRef.current || !frvpGeomRef.current) return
        const mx = ev.offsetX
        const my = ev.offsetY
        const g = frvpGeomRef.current
        if (my >= g.gTop - 4 && my <= g.gBot) {
          if (Math.abs(mx - g.leftX) <= 10 || Math.abs(mx - g.rightX) <= 10) {
            zr.setCursorStyle('ew-resize')
            return
          }
          if (my <= g.gTop + 18 && mx > g.leftX + 10 && mx < g.rightX - 10) {
            zr.setCursorStyle('grab')
            return
          }
        }
        zr.setCursorStyle(ev.event?.shiftKey ? 'crosshair' : 'default')
      })

      zr.on('mousedown', (ev: any) => {
        if (!ev.event || ev.event.button !== 0) return
        const rows = rowsRef.current
        const g = frvpGeomRef.current
        if (!frvpEnabledRef.current || !rows.length || !g) return
        const mx = ev.offsetX
        const my = ev.offsetY
        let mode: 'left' | 'right' | 'pan' | 'brush' | null = null
        if (my >= g.gTop - 4 && my <= g.gBot) {
          if (Math.abs(mx - g.leftX) <= 10) mode = 'left'
          else if (Math.abs(mx - g.rightX) <= 10) mode = 'right'
          else if (my <= g.gTop + 18 && mx > g.leftX + 10 && mx < g.rightX - 10) mode = 'pan'
          else if (ev.event.shiftKey && mx >= g.gLeft && mx <= g.gRight) mode = 'brush'
        }
        if (!mode) return
        ev.event.preventDefault()
        ev.event.stopPropagation?.()
        const anchorIdx = pixelToIdx(mx)
        frvpDragRef.current = { mode, origStart: g.fStartIdx, origEnd: g.fEndIdx, anchorIdx, startMouseIdx: anchorIdx, rafId: 0 }
        const domEl = ch.getDom()
        const onMove = (me: PointerEvent) => {
          const d = frvpDragRef.current
          if (!d) return
          const rect = domEl.getBoundingClientRect()
          const curIdx = pixelToIdx(me.clientX - rect.left)
          if (d.rafId) cancelAnimationFrame(d.rafId)
          d.rafId = requestAnimationFrame(() => {
            if (!frvpDragRef.current) return
            frvpDragRef.current.rafId = 0
            const n = rows.length
            let ns = d.origStart
            let ne = d.origEnd
            if (d.mode === 'left') ns = Math.max(0, Math.min(d.origEnd, curIdx))
            else if (d.mode === 'right') ne = Math.min(n - 1, Math.max(d.origStart, curIdx))
            else if (d.mode === 'pan') {
              const span = d.origEnd - d.origStart
              ns = Math.max(0, Math.min(n - 1 - span, d.origStart + (curIdx - d.startMouseIdx)))
              ne = ns + span
            } else if (d.mode === 'brush') {
              ns = Math.min(d.anchorIdx, curIdx)
              ne = Math.max(d.anchorIdx, curIdx)
            }
            frvpCustomRef.current = true
            setFrvpStartDate(rows[ns].date)
            setFrvpEndDate(rows[ne].date)
          })
        }
        const onUp = () => {
          if (frvpDragRef.current?.rafId) cancelAnimationFrame(frvpDragRef.current.rafId)
          frvpDragRef.current = null
          window.removeEventListener('pointermove', onMove)
          window.removeEventListener('pointerup', onUp)
          zr.setCursorStyle('default')
        }
        window.addEventListener('pointermove', onMove)
        window.addEventListener('pointerup', onUp)
      })
    },
    [getVisibleIndexBounds],
  )

  const applyZoomToAll = useCallback((startPct: number, endPct: number) => {
    const ns = Math.max(0, Math.min(100, startPct))
    const ne = Math.max(ns + 0.5, Math.min(100, endPct))
    zoomRef.current = [ns, ne]
    setZoomRange([ns, ne])
    isSyncingZoomRef.current = true
    try {
      Object.values(chartsRef.current).forEach((ch) => {
        if (ch && !ch.isDisposed()) {
          ch.dispatchAction({ type: 'dataZoom', start: ns, end: ne })
        }
      })
    } finally {
      isSyncingZoomRef.current = false
    }
  }, [])

  const attachZoomListener = useCallback(
    (ch: echarts.ECharts) => {
      ch.off('datazoom')
      ch.on('datazoom', (params: any) => {
        if (isSyncingZoomRef.current) return
        const batch = params.batch ? params.batch[0] : params
        if (batch && typeof batch.start === 'number' && typeof batch.end === 'number') {
          zoomRef.current = [batch.start, batch.end]
          if (zoomRafRef.current) cancelAnimationFrame(zoomRafRef.current)
          zoomRafRef.current = requestAnimationFrame(() => {
            zoomRafRef.current = 0
            applyZoomToAll(zoomRef.current[0], zoomRef.current[1])
          })
        }
      })
    },
    [applyZoomToAll],
  )

  // Compute panel hint strings cleanly for header bars
  const panelHints = useMemo(() => {
    const rows = payload?.rows || []
    const out: Record<PanelId, string> = { kline: '', volume: '', foreign: '', creation: '', dealer: '', margin: '', sbl: '' }
    if (!rows.length) return out
    if (frvpEnabled) {
      const [fs, fe] = getFrvpIndexBounds(rows, frvpStartDate, frvpEndDate)
      const frvp = computeFrvpClient(rows, fs, fe, frvpBins)
      if (frvp) {
        out.kline = `FRVP(${rows[fs].date}~${rows[fe].date})：POC ${fmtN(frvp.pocPrice, 2)} ｜ VAH ${fmtN(frvp.vah, 2)} ｜ VAL ${fmtN(frvp.val, 2)}`
      }
    }
    const last = rows[rows.length - 1]
    out.volume = `最新 ${fmtInt(last.volume)} ${unitLabelShort}${last.amount_yi != null ? `（成交額 ${fmtN(last.amount_yi, 2)} 億）` : ''}`
    const mkDualHint = (prefix: string, tag = '', extra?: (r: ChipRow) => string) => {
      const hit = [...rows].reverse().find((r) => r[`${prefix}_net`] !== null && r[`${prefix}_net`] !== undefined)
      if (!hit) return `${tag}尚無此區間資料`
      return `${tag}最新(${hit.date}) ${fmtSigned(hit[`${prefix}_net`] as number, 0)} ${unitLabelShort} ｜ 累積 ${fmtSigned(hit[`${prefix}_cum`] as number, 0)} ${unitLabelShort}${extra ? extra(hit) : ''}`
    }
    out.foreign = mkDualHint('foreign')
    out.creation = mkDualHint('creation', '', (r) => (r.issued_lots != null ? ` ｜ 發行 ${fmtInt(r.issued_lots)} ${unitLabelShort}` : ''))
    const dPrefix = dealerSubView === 'self' ? 'dealer_self' : dealerSubView === 'hedge' ? 'dealer_hedge' : 'dealer'
    const dTag = dealerSubView === 'self' ? '自行買賣 ' : dealerSubView === 'hedge' ? '避險 ' : '合計 '
    out.dealer = mkDualHint(dPrefix, dTag)
    out.margin = mkDualHint('margin', '', (r) => (r.margin_balance != null ? ` ｜ 餘額 ${fmtInt(r.margin_balance)} ${unitLabelShort}` : ''))
    const lastBal = [...rows].reverse().find((r) => r.sbl_balance !== null && r.sbl_balance !== undefined)
    const lastSh = [...rows].reverse().find((r) => r.sbl_short_balance !== null && r.sbl_short_balance !== undefined)
    out.sbl = `借券餘額 ${lastBal ? `${fmtInt(lastBal.sbl_balance)} ${unitLabelShort}` : '—'} ｜ 賣出餘額 ${lastSh ? `${fmtInt(lastSh.sbl_short_balance)} ${unitLabelShort}` : '—'}`
    return out
  }, [payload, frvpEnabled, frvpStartDate, frvpEndDate, frvpBins, dealerSubView, unitLabelShort, getFrvpIndexBounds])

  // Render all visible ECharts panels whenever state changes
  useEffect(() => {
    if (activeSubTab !== 'charts' || !payload || !payload.rows.length) return
    const rows = payload.rows
    const dates = rows.map((r) => r.date)
    const [visS] = getVisibleIndexBounds(rows, zoomRef.current)
    const [fStartIdx, fEndIdx] = getFrvpIndexBounds(rows, frvpStartDate, frvpEndDate)
    const baseGrid = { left: GRID_LEFT, right: GRID_RIGHT, top: 28, bottom: 22 }
    const baseZoom: echarts.DataZoomComponentOption[] = [
      { type: 'inside', xAxisIndex: 0, start: zoomRef.current[0], end: zoomRef.current[1], zoomOnMouseWheel: false, moveOnMouseWheel: false, moveOnMouseMove: false },
    ]
    const baseLegend: echarts.LegendComponentOption = {
      top: 2,
      left: GRID_LEFT + 56,
      itemWidth: 14,
      itemHeight: 8,
      itemGap: 10,
      textStyle: { fontSize: 11, color: legendTextHex },
    }
    const baseXAxis: echarts.XAXisComponentOption = {
      type: 'category',
      data: dates,
      boundaryGap: true,
      axisLine: { lineStyle: { color: axisLineHex } },
      axisLabel: { fontSize: 10.5, color: axisTextHex },
      splitLine: { show: false },
    }

    // Bottom scrollbar chart
    const sbChart = getOrCreateChart('scrollbar')
    if (sbChart) {
      sbChart.setOption(
        {
          backgroundColor: 'transparent',
          animation: false,
          grid: { left: GRID_LEFT, right: GRID_RIGHT, top: 4, bottom: 26 },
          xAxis: { type: 'category', data: dates, show: false },
          yAxis: { type: 'value', scale: true, show: false },
          series: [{ type: 'line', data: rows.map((r) => r.close), showSymbol: false, lineStyle: { width: 1, color: '#64748b' }, areaStyle: { color: 'rgba(148,163,184,0.18)' } }],
          dataZoom: [
            {
              type: 'slider',
              xAxisIndex: 0,
              start: zoomRef.current[0],
              end: zoomRef.current[1],
              height: 22,
              bottom: 2,
              borderColor: axisLineHex,
              fillerColor: 'rgba(37,99,235,0.2)',
              handleStyle: { color: '#2563eb' },
              textStyle: { fontSize: 10.5, color: axisTextHex },
            },
          ],
        },
        true,
      )
      attachZoomListener(sbChart)
    }

    // Track 1: K-line + MA(5,10,20,60,120,240) + FRVP
    if (!panelCollapsed.kline) {
      const ch = getOrCreateChart('kline')
      if (ch) {
        const frvp = frvpEnabled ? computeFrvpClient(rows, fStartIdx, fEndIdx, frvpBins) : null
        const series: any[] = [
          {
            name: 'K線',
            type: 'candlestick',
            data: rows.map((r) => [r.open, r.close, r.low, r.high]),
            itemStyle: { color: upHex, color0: downHex, borderColor: upHex, borderColor0: downHex },
            markArea: frvp
              ? { silent: true, itemStyle: { color: 'rgba(37,99,235,0.07)' }, data: [[{ xAxis: rows[fStartIdx].date }, { xAxis: rows[fEndIdx].date }]] }
              : undefined,
            markLine: frvp
              ? {
                  symbol: 'none',
                  silent: true,
                  animation: false,
                  lineStyle: { type: 'dashed', width: 1.5 },
                  data: [
                    { yAxis: frvp.pocPrice, lineStyle: { color: '#ea580c', width: 1.8 }, label: { formatter: `POC ${fmtN(frvp.pocPrice, 2)}`, position: 'insideEndTop', color: '#ea580c', fontSize: 10.5, fontWeight: 'bold' } },
                    { yAxis: frvp.vah, lineStyle: { color: '#3b82f6', width: 1, type: 'dotted' }, label: { formatter: `VAH ${fmtN(frvp.vah, 2)}`, position: 'insideEndTop', color: '#3b82f6', fontSize: 10 } },
                    { yAxis: frvp.val, lineStyle: { color: '#3b82f6', width: 1, type: 'dotted' }, label: { formatter: `VAL ${fmtN(frvp.val, 2)}`, position: 'insideEndBottom', color: '#3b82f6', fontSize: 10 } },
                  ],
                }
              : undefined,
          },
        ]
        MA_DEFS.forEach((m) => {
          if (!maVisible[m.p]) return
          series.push({
            name: m.label,
            type: 'line',
            data: rows.map((r) => r[`ma${m.p}`]),
            showSymbol: false,
            lineStyle: { width: 1.3, color: m.color },
            itemStyle: { color: m.color },
          })
        })
        const navValidCount = rows.reduce((acc, r) => acc + (r.nav != null ? 1 : 0), 0)
        const showNavSeries = navVisible && navValidCount > 0
        if (showNavSeries) {
          series.push({
            name: '淨值',
            type: 'line',
            data: rows.map((r) => r.nav),
            connectNulls: true,
            showSymbol: navValidCount <= 20,
            symbolSize: 5,
            z: 5,
            lineStyle: { width: 2, color: '#06b6d4' },
            itemStyle: { color: '#06b6d4' },
          })
        }
        if (frvp && frvp.maxBinVol > 0) {
          series.push({
            name: 'FRVP',
            type: 'custom',
            silent: true,
            clip: false,
            z: 2,
            encode: { x: 0, y: [1, 2] },
            tooltip: { show: false },
            renderItem: (params: any, apiObj: any) => {
              const anchorX = apiObj.value(0)
              const pLow = apiObj.value(1)
              const pHigh = apiObj.value(2)
              const upV = apiObj.value(3)
              const dnV = apiObj.value(4)
              const totV = apiObj.value(5)
              const isPoc = apiObj.value(6) === 1
              const inVa = apiObj.value(7) === 1
              if (totV <= 0) return null
              const cLow = apiObj.coord([anchorX, pLow])
              const cHigh = apiObj.coord([anchorX, pHigh])
              const gTop = params.coordSys.y
              const gBot = params.coordSys.y + params.coordSys.height
              const y0 = Math.max(gTop, Math.min(cLow[1], cHigh[1]))
              const y1 = Math.min(gBot, Math.max(cLow[1], cHigh[1]))
              if (y1 <= y0) return null
              const h = Math.max(1.2, y1 - y0 - 0.5)
              const maxBarW = params.coordSys.width * 0.26
              const rightX = params.coordSys.x + params.coordSys.width
              const totalW = (totV / frvp.maxBinVol) * maxBarW
              const upW = (upV / frvp.maxBinVol) * maxBarW
              const dnW = Math.max(0, totalW - upW)
              const alpha = isPoc ? 0.68 : inVa ? 0.42 : 0.22
              const children: any[] = [
                { type: 'rect', shape: { x: rightX - totalW, y: y0, width: upW, height: h }, style: { fill: `rgba(220,38,38,${alpha})` } },
                { type: 'rect', shape: { x: rightX - dnW, y: y0, width: dnW, height: h }, style: { fill: `rgba(22,163,74,${alpha})` } },
              ]
              if (isPoc) {
                children.push({ type: 'rect', shape: { x: rightX - totalW, y: y0, width: totalW, height: h }, style: { fill: 'transparent', stroke: '#ea580c', lineWidth: 1.2 } })
              }
              return { type: 'group', children }
            },
            data: frvp.buckets.map((b) => [visS, b.low, b.high, b.upVol, b.downVol, b.totalVol, b.isPoc ? 1 : 0, b.inVa ? 1 : 0]),
          })
        }
        ch.setOption(
          {
            backgroundColor: 'transparent',
            animation: false,
            grid: baseGrid,
            legend: { ...baseLegend, data: ['K線', ...MA_DEFS.filter((m) => maVisible[m.p]).map((m) => m.label), ...(showNavSeries ? ['淨值'] : [])] },
            axisPointer: { link: [{ xAxisIndex: 'all' }] },
            tooltip: {
              trigger: 'axis',
              axisPointer: { type: 'cross' },
              textStyle: { fontSize: 11 },
              formatter: (params: any) => {
                if (!params?.length) return ''
                const r = rows[params[0].dataIndex]
                if (!r) return ''
                const cCls = r.change > 0 ? upHex : r.change < 0 ? downHex : legendTextHex
                const navLine = r.nav != null
                  ? `<div style="line-height:1.45;">${mkSwatch('#06b6d4', 'line')}淨值：<strong style="color:#06b6d4;">${fmtN(r.nav, 2)}</strong>${r.premium_discount_pct != null ? `（折溢價 ${fmtSigned(r.premium_discount_pct, 2, '%')}）` : ''}</div>`
                  : ''
                const maLines = MA_DEFS.filter((m) => maVisible[m.p] && r[`ma${m.p}`] != null)
                  .map((m) => `<div style="line-height:1.45;">${mkSwatch(m.color, 'line')}${m.label}：<strong style="color:${m.color};">${fmtN(r[`ma${m.p}`] as number, 2)}</strong></div>`)
                  .join('')
                return `<div style="font-size:11px;line-height:1.45;">
                  <div style="font-weight:700;margin-bottom:2px;">${r.date}</div>
                  <div>${mkSwatch(r.close >= r.open ? upHex : downHex, 'bar')}K線：開 ${fmtN(r.open, 2)} ｜ 高 ${fmtN(r.high, 2)} ｜ 低 ${fmtN(r.low, 2)} ｜ 收 <strong style="color:${cCls};">${fmtN(r.close, 2)}</strong></div>
                  <div>漲跌：<span style="color:${cCls};font-weight:700;">${fmtSigned(r.change, 2)} (${fmtSigned(r.change_pct, 2, '%')})</span> ｜ 量 ${fmtInt(r.volume)} ${unitLabelShort}</div>
                  ${navLine}
                  ${maLines}
                </div>`
              },
            },
            xAxis: baseXAxis,
            yAxis: { type: 'value', scale: true, axisLabel: { fontSize: 10.5, color: axisTextHex }, splitLine: { lineStyle: { color: splitLineHex } } },
            dataZoom: baseZoom,
            series,
          },
          true,
        )
        updateFrvpGraphics(ch, rows)
        attachFrvpDragHandlers(ch)
        attachZoomListener(ch)
      }
    }

    // Track 2: Volume
    if (!panelCollapsed.volume) {
      const ch = getOrCreateChart('volume')
      if (ch) {
        ch.setOption(
          {
            backgroundColor: 'transparent',
            animation: false,
            grid: baseGrid,
            legend: baseLegend,
            axisPointer: { link: [{ xAxisIndex: 'all' }] },
            tooltip: {
              trigger: 'axis',
              textStyle: { fontSize: 11 },
              formatter: (params: any) => {
                const r = rows[params[0].dataIndex]
                if (!r) return ''
                return `<div style="font-size:11px;line-height:1.45;">
                  <div style="font-weight:700;margin-bottom:2px;">${r.date}</div>
                  <div>${mkSwatch(r.close >= r.open ? upBarHex : downBarHex, 'bar')}成交量：<strong>${fmtInt(r.volume)}</strong> ${unitLabelShort}${r.amount_yi != null ? `（${fmtN(r.amount_yi, 2)} 億）` : ''}</div>
                  <div>${mkSwatch('#2563eb', 'line')}量MA5：${fmtInt(r.vol_ma5)} ${unitLabelShort}</div>
                  <div>${mkSwatch('#f59e0b', 'line')}量MA20：${fmtInt(r.vol_ma20)} ${unitLabelShort}</div>
                </div>`
              },
            },
            xAxis: baseXAxis,
            yAxis: { type: 'value', axisLabel: { fontSize: 10, color: axisTextHex, formatter: fmtAxisCompact }, splitLine: { lineStyle: { color: splitLineHex } } },
            dataZoom: baseZoom,
            series: [
              { name: '成交量', type: 'bar', data: rows.map((r) => ({ value: r.volume, itemStyle: { color: r.close >= r.open ? upBarHex : downBarHex } })) },
              { name: '量MA5', type: 'line', data: rows.map((r) => r.vol_ma5), showSymbol: false, lineStyle: { width: 1.2, color: '#2563eb' } },
              { name: '量MA20', type: 'line', data: rows.map((r) => r.vol_ma20), showSymbol: false, lineStyle: { width: 1.2, color: '#f59e0b' } },
            ],
          },
          true,
        )
        attachZoomListener(ch)
      }
    }

    // Tracks 3, 4, 5, 6: Dual-mode panels (foreign, creation, dealer, margin)
    // Mode 1: 淨額(條, LHS) + 累積(折線, RHS)
    // Mode 2: 買進(折線, LHS) + 賣出(折線, LHS) + 淨額(條, RHS)
    const dualConfigs: Array<{ id: DualPanelId; prefix: string; buyLbl: string; sellLbl: string; netLbl: string; cumLbl: string }> = [
      { id: 'foreign', prefix: 'foreign', buyLbl: '買進', sellLbl: '賣出', netLbl: '買賣超', cumLbl: '累積買賣超' },
      { id: 'creation', prefix: 'creation', buyLbl: '申購', sellLbl: '贖回', netLbl: '淨申贖', cumLbl: '累積淨申贖' },
      {
        id: 'dealer',
        prefix: dealerSubView === 'self' ? 'dealer_self' : dealerSubView === 'hedge' ? 'dealer_hedge' : 'dealer',
        buyLbl: '買進',
        sellLbl: '賣出',
        netLbl: '買賣超',
        cumLbl: '累積買賣超',
      },
      { id: 'margin', prefix: 'margin', buyLbl: '資買', sellLbl: '資賣', netLbl: '買賣超(增減)', cumLbl: '累積買賣超' },
    ]

    dualConfigs.forEach(({ id, prefix, buyLbl, sellLbl, netLbl, cumLbl }) => {
      if (panelCollapsed[id]) return
      const ch = getOrCreateChart(id)
      if (!ch) return
      const mode = panelModes[id]
      const buyData = rows.map((r) => r[`${prefix}_buy`] as number | null)
      const sellData = rows.map((r) => r[`${prefix}_sell`] as number | null)
      const netData = rows.map((r) => r[`${prefix}_net`] as number | null)
      const cumData = rows.map((r) => r[`${prefix}_cum`] as number | null)

      const series: any[] =
        mode === 1
          ? [
              {
                name: netLbl,
                type: 'bar',
                yAxisIndex: 0,
                z: 2,
                data: netData.map((v) => ({ value: v, itemStyle: { color: (v ?? 0) >= 0 ? upBarHex : downBarHex } })),
              },
              {
                name: cumLbl,
                type: 'line',
                yAxisIndex: 1,
                z: 3,
                showSymbol: false,
                connectNulls: true,
                data: cumData,
                lineStyle: { width: 1.9, color: '#3b82f6' },
                itemStyle: { color: '#3b82f6' },
              },
            ]
          : [
              {
                name: netLbl,
                type: 'bar',
                yAxisIndex: 1,
                z: 1,
                data: netData.map((v) => ({ value: v, itemStyle: { color: (v ?? 0) >= 0 ? upBarNetSoft : downBarNetSoft } })),
              },
              {
                name: buyLbl,
                type: 'line',
                yAxisIndex: 0,
                z: 3,
                showSymbol: false,
                connectNulls: true,
                data: buyData,
                lineStyle: { width: 1.8, color: upBarHex },
                itemStyle: { color: upBarHex },
              },
              {
                name: sellLbl,
                type: 'line',
                yAxisIndex: 0,
                z: 3,
                showSymbol: false,
                connectNulls: true,
                data: sellData,
                lineStyle: { width: 1.8, color: downBarHex },
                itemStyle: { color: downBarHex },
              },
            ]

      // Lock Y-axis tick scales across dealer sub-views (合計 / 自行買賣 / 避險)
      let y0Bounds: { min?: number; max?: number; interval?: number } = {}
      let y1Bounds: { min?: number; max?: number; interval?: number } = {}
      if (id === 'dealer') {
        const allNet: Array<number | null> = []
        const allCum: Array<number | null> = []
        const allBS: Array<number | null> = []
        for (const rw of rows) {
          allNet.push(rw.dealer_net, rw.dealer_self_net, rw.dealer_hedge_net)
          allCum.push(rw.dealer_cum, rw.dealer_self_cum, rw.dealer_hedge_cum)
          allBS.push(rw.dealer_buy, rw.dealer_sell, rw.dealer_self_buy, rw.dealer_self_sell, rw.dealer_hedge_buy, rw.dealer_hedge_sell)
        }
        if (mode === 1) {
          y0Bounds = computeNiceAxisBounds(allNet, true)
          y1Bounds = computeNiceAxisBounds(allCum, true)
        } else {
          y0Bounds = computeNiceAxisBounds(allBS, true)
          y1Bounds = computeNiceAxisBounds(allNet, true)
        }
      }

      ch.setOption(
        {
          backgroundColor: 'transparent',
          animation: false,
          grid: baseGrid,
          legend: baseLegend,
          axisPointer: { link: [{ xAxisIndex: 'all' }] },
          tooltip: {
            trigger: 'axis',
            textStyle: { fontSize: 11 },
            formatter: (params: any) => {
              const r = rows[params[0].dataIndex]
              if (!r) return ''
              const n = r[`${prefix}_net`] as number | null
              const b = r[`${prefix}_buy`] as number | null
              const s = r[`${prefix}_sell`] as number | null
              const cu = r[`${prefix}_cum`] as number | null
              const nClr = (n ?? 0) > 0 ? upHex : (n ?? 0) < 0 ? downHex : legendTextHex
              let html = `<div style="font-size:11px;line-height:1.45;"><div style="font-weight:700;margin-bottom:2px;">${r.date}</div>`
              if (mode === 1) {
                html += `<div>${mkSwatch((n ?? 0) >= 0 ? upBarHex : downBarHex, 'bar')}${netLbl}：<strong style="color:${nClr};">${fmtSigned(n, 0)}</strong> ${unitLabelShort}</div>`
                html += `<div>${mkSwatch('#3b82f6', 'line')}${cumLbl}：<strong>${fmtSigned(cu, 0)}</strong> ${unitLabelShort}</div>`
                html += `<div style="color:${axisTextHex};">${buyLbl} ${fmtN(b, 0)} ｜ ${sellLbl} ${fmtN(s, 0)} ${unitLabelShort}</div>`
              } else {
                html += `<div>${mkSwatch(upBarHex, 'line')}${buyLbl}：<strong>${fmtN(b, 0)}</strong> ${unitLabelShort}</div>`
                html += `<div>${mkSwatch(downBarHex, 'line')}${sellLbl}：<strong>${fmtN(s, 0)}</strong> ${unitLabelShort}</div>`
                html += `<div>${mkSwatch((n ?? 0) >= 0 ? upBarHex : downBarHex, 'bar')}${netLbl}：<strong style="color:${nClr};">${fmtSigned(n, 0)}</strong> ${unitLabelShort}</div>`
                html += `<div style="color:${axisTextHex};">累積：${fmtSigned(cu, 0)} ${unitLabelShort}</div>`
              }
              if (id === 'creation' && r.issued_lots != null) {
                html += `<div>發行總數：<strong>${fmtInt(r.issued_lots)} ${unitLabelShort}</strong></div>`
              }
              if (id === 'margin' && r.margin_balance != null) {
                html += `<div>融資餘額：<strong>${fmtInt(r.margin_balance)} ${unitLabelShort}</strong></div>`
              }
              if (id === 'dealer' && r.dealer_self_net != null) {
                html += `<div style="color:${axisTextHex};">自行 ${fmtSigned(r.dealer_self_net, 0)} ｜ 避險 ${fmtSigned(r.dealer_hedge_net, 0)} ${unitLabelShort}</div>`
              }
              html += `</div>`
              return html
            },
          },
          xAxis: baseXAxis,
          yAxis: [
            {
              type: 'value',
              name: mode === 1 ? `淨(${unitLabelShort})` : `買賣(${unitLabelShort})`,
              nameTextStyle: { fontSize: 10, color: axisTextHex },
              scale: false,
              axisLabel: { fontSize: 10, color: axisTextHex, formatter: fmtAxisCompact },
              splitLine: { lineStyle: { color: splitLineHex } },
              ...y0Bounds,
            },
            {
              type: 'value',
              name: mode === 1 ? `累積(${unitLabelShort})` : `淨(${unitLabelShort})`,
              nameTextStyle: { fontSize: 10, color: axisTextHex },
              scale: id === 'dealer' ? false : mode === 1,
              axisLabel: { fontSize: 10, color: axisTextHex, formatter: fmtAxisCompact },
              splitLine: { show: false },
              ...y1Bounds,
            },
          ],
          dataZoom: baseZoom,
          series,
        },
        true,
      )
      attachZoomListener(ch)
    })

    // Track 7: SBL (借券餘額 bar LHS, 借券賣出餘額 line LHS, 借券賣出比 dashed RHS)
    if (!panelCollapsed.sbl) {
      const ch = getOrCreateChart('sbl')
      if (ch) {
        ch.setOption(
          {
            backgroundColor: 'transparent',
            animation: false,
            grid: baseGrid,
            legend: baseLegend,
            axisPointer: { link: [{ xAxisIndex: 'all' }] },
            tooltip: {
              trigger: 'axis',
              textStyle: { fontSize: 11 },
              formatter: (params: any) => {
                const r = rows[params[0].dataIndex]
                if (!r) return ''
                return `<div style="font-size:11px;line-height:1.45;">
                  <div style="font-weight:700;margin-bottom:2px;">${r.date}</div>
                  <div>${mkSwatch('rgba(59,130,246,0.65)', 'bar')}借券餘額：<strong>${fmtInt(r.sbl_balance)}</strong> ${unitLabelShort}</div>
                  <div>${mkSwatch('#dc2626', 'line')}借券賣出餘額：<strong>${fmtInt(r.sbl_short_balance)}</strong> ${unitLabelShort}</div>
                  <div>${mkSwatch('#7c3aed', 'dashed')}借券賣出餘額/借券餘額：${r.sbl_ratio_pct != null ? `<strong style="color:#7c3aed;">${fmtN(r.sbl_ratio_pct, 2)}%</strong>` : '—'}</div>
                </div>`
              },
            },
            xAxis: baseXAxis,
            yAxis: [
              { type: 'value', name: unitLabelShort, nameTextStyle: { fontSize: 10, color: axisTextHex }, scale: true, axisLabel: { fontSize: 10, color: axisTextHex, formatter: fmtAxisCompact }, splitLine: { lineStyle: { color: splitLineHex } } },
              { type: 'value', name: '%', nameTextStyle: { fontSize: 10, color: axisTextHex }, scale: true, axisLabel: { fontSize: 10, color: axisTextHex, formatter: (v: number) => `${v.toFixed(1)}%` }, splitLine: { show: false } },
            ],
            dataZoom: baseZoom,
            series: [
              { name: '借券餘額', type: 'bar', yAxisIndex: 0, data: rows.map((r) => r.sbl_balance), itemStyle: { color: 'rgba(59,130,246,0.48)' } },
              { name: '借券賣出餘額', type: 'line', yAxisIndex: 0, data: rows.map((r) => r.sbl_short_balance), showSymbol: false, connectNulls: true, lineStyle: { width: 2, color: '#dc2626' }, itemStyle: { color: '#dc2626' } },
              { name: '借券賣出餘額/借券餘額', type: 'line', yAxisIndex: 1, data: rows.map((r) => r.sbl_ratio_pct), showSymbol: false, connectNulls: true, lineStyle: { width: 1.8, type: 'dashed', color: '#7c3aed' }, itemStyle: { color: '#7c3aed' } },
            ],
          },
          true,
        )
        attachZoomListener(ch)
      }
    }

    echarts.connect(SYNC_GROUP)
  }, [
    activeSubTab,
    payload,
    isDark,
    colorScheme,
    maVisible,
    navVisible,
    frvpEnabled,
    frvpBins,
    frvpStartDate,
    frvpEndDate,
    panelModes,
    dealerSubView,
    panelCollapsed,
    unitLabelShort,
    getOrCreateChart,
    getVisibleIndexBounds,
    getFrvpIndexBounds,
    updateFrvpGraphics,
    attachFrvpDragHandlers,
    attachZoomListener,
  ])

  // Resize all visible charts on window resize
  useEffect(() => {
    const onResize = () => {
      if (activeSubTab !== 'charts') return
      Object.values(chartsRef.current).forEach((ch) => {
        if (ch && !ch.isDisposed()) ch.resize()
      })
      if (chartsRef.current.kline && !chartsRef.current.kline.isDisposed() && payload?.rows?.length) {
        updateFrvpGraphics(chartsRef.current.kline, payload.rows)
      }
    }
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [activeSubTab, payload, updateFrvpGraphics])

  const startPanelResize = (pid: PanelId, ev: React.PointerEvent) => {
    ev.preventDefault()
    const startY = ev.clientY
    const startH = panelHeights[pid]
    const onMove = (me: PointerEvent) => {
      const nextH = Math.max(100, Math.min(720, Math.round(startH + (me.clientY - startY))))
      setPanelHeights((prev) => ({ ...prev, [pid]: nextH }))
      requestAnimationFrame(() => {
        const ch = chartsRef.current[pid]
        if (ch && !ch.isDisposed()) ch.resize()
      })
    }
    const onUp = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }

  // Dynamic custom column override for Sub-tab B based on current Scroll Bar zoom range
  const customOverride = useMemo(() => {
    const rows = payload?.rows || []
    if (!rows.length) return null
    const [s, e] = getVisibleIndexBounds(rows, zoomRange)
    const sub = rows.slice(s, e + 1)
    if (!sub.length) return null
    const volSum = sub.reduce((a, r) => a + (Number(r.volume) || 0), 0)
    const amtSumYi = sub.reduce((a, r) => a + (Number(r.amount_yi) || 0), 0)
    const sumKey = (k: string) => {
      let acc = 0
      let has = false
      for (const r of sub) {
        if (r[k] !== null && r[k] !== undefined) {
          acc += Number(r[k])
          has = true
        }
      }
      return has ? acc : null
    }
    const sumEstYi = (k: string) => {
      let acc = 0
      let has = false
      for (const r of sub) {
        if (r[k] !== null && r[k] !== undefined && r.close != null) {
          acc += (Number(r[k]) * Number(r.close)) / 1e5
          has = true
        }
      }
      return has ? acc : null
    }
    const pack = (k: string) => {
      const lots = sumKey(k)
      if (lots === null) return { lots: null, pct_vol: null, est_yi: null }
      return { lots, pct_vol: volSum > 0 ? (lots / volSum) * 100 : null, est_yi: sumEstYi(k) }
    }
    const foreign = pack('foreign_net')
    const creation = pack('creation_net')
    const dealer = pack('dealer_net')
    const dealer_self = pack('dealer_self_net')
    const dealer_hedge = pack('dealer_hedge_net')
    const margin = pack('margin_net')
    const short = pack('short_net')
    const sbl_balance = pack('sbl_balance_chg')
    const sbl_short = pack('sbl_short_chg')
    const hasInsti = foreign.pct_vol !== null || dealer.pct_vol !== null
    const hasCr = creation.pct_vol !== null
    const hasMs = margin.pct_vol !== null || short.pct_vol !== null
    let score: number | null = null
    if (hasInsti || hasCr || hasMs) {
      let w = 0
      let a = 0
      if (hasInsti) {
        a += 0.45 * (100 * Math.tanh(((foreign.pct_vol || 0) + (dealer.pct_vol || 0)) / 12))
        w += 0.45
      }
      if (hasCr) {
        a += 0.35 * (100 * Math.tanh((creation.pct_vol || 0) / 15))
        w += 0.35
      }
      if (hasMs) {
        a += 0.2 * (100 * Math.tanh(((margin.pct_vol || 0) - (short.pct_vol || 0)) / 6))
        w += 0.2
      }
      score = w > 0 ? Math.max(-100, Math.min(100, Math.round((a / w) * 10) / 10)) : 0
    }
    const vwap = volSum > 0 && amtSumYi > 0 ? (amtSumYi * 1e8) / (volSum * 1000) : null
    const closeAvg = sub.reduce((a, r) => a + Number(r.close || 0), 0) / sub.length
    const pAvg = (netKey: string, buyKey?: string, sellKey?: string) => {
      const valid = sub.filter((r) => r[netKey] !== null && r[netKey] !== undefined && r.close > 0)
      if (!valid.length) return null
      const netSum = valid.reduce((a, r) => a + Number(r[netKey]), 0)
      if (Math.abs(netSum) > 1e-9) {
        const sign = netSum > 0 ? 1 : -1
        let num = 0
        let den = 0
        for (const r of valid) {
          const v = Number(r[netKey])
          if ((v > 0) === (sign > 0)) {
            num += Number(r.close) * Math.abs(v)
            den += Math.abs(v)
          }
        }
        if (den > 0) return num / den
      }
      if (buyKey && sellKey) {
        let num = 0
        let den = 0
        for (const r of valid) {
          const w = Math.abs(Number(r[buyKey] || 0)) + Math.abs(Number(r[sellKey] || 0))
          if (w > 0) {
            num += Number(r.close) * w
            den += w
          }
        }
        if (den > 0) return num / den
      }
      return null
    }
    return {
      label: `${sub[0].date} ~ ${sub[sub.length - 1].date} (${sub.length}日)`,
      t1: {
        main_score: { lots: score, pct_vol: score, est_yi: score },
        foreign,
        creation,
        dealer,
        dealer_self,
        dealer_hedge,
        margin,
        short,
        sbl_balance,
        sbl_short,
      } as Record<string, { lots: number | null; pct_vol: number | null; est_yi: number | null }>,
      t2: {
        foreign_avg: pAvg('foreign_net', 'foreign_buy', 'foreign_sell'),
        creation_avg: pAvg('creation_net', 'creation_buy', 'creation_sell'),
        dealer_avg: pAvg('dealer_net', 'dealer_buy', 'dealer_sell'),
        margin_avg: pAvg('margin_net', 'margin_buy', 'margin_sell'),
        sbl_short_avg: pAvg('sbl_short_chg'),
        close_avg: closeAvg,
        vwap,
      } as Record<string, number | null>,
    }
  }, [payload, zoomRange, getVisibleIndexBounds])

  const lastRow = payload?.rows?.length ? payload.rows[payload.rows.length - 1] : null
  const navCount = useMemo(() => (payload?.rows || []).reduce((acc, r) => acc + (r.nav != null ? 1 : 0), 0), [payload])
  const [visStartIdx, visEndIdx] = payload?.rows?.length ? getVisibleIndexBounds(payload.rows, zoomRange) : [0, 0]
  const unitLabel = tableUnit === 'lots' ? '張數' : tableUnit === 'pct_vol' ? '占成交量%' : '估算億元'

  return (
    <div className="p-4 space-y-3">
      {/* Toolbar */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/50 p-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <div className="inline-flex rounded-lg overflow-hidden border border-slate-300 dark:border-slate-700">
            {RANGE_PRESETS.map((rp) => (
              <button
                key={rp.label}
                onClick={() => {
                  const ns = shiftMonthsIso(endDate || isoToday(), rp.months)
                  setRangePreset(rp.label)
                  setStartDate(ns)
                  fetchChip(ns, endDate, false)
                }}
                className={`px-2.5 py-1 text-xs font-bold transition ${
                  rangePreset === rp.label
                    ? 'bg-slate-800 dark:bg-sky-600 text-white'
                    : 'bg-white dark:bg-slate-950 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                }`}
              >
                {rp.label}
              </button>
            ))}
          </div>
          <input
            type="date"
            value={startDate}
            onChange={(e) => {
              setRangePreset('')
              setStartDate(e.target.value)
              fetchChip(e.target.value, endDate, false)
            }}
            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1 text-xs tabular-nums"
          />
          <span className="text-slate-400 text-xs">~</span>
          <input
            type="date"
            value={endDate}
            onChange={(e) => {
              setRangePreset('')
              setEndDate(e.target.value)
              fetchChip(startDate, e.target.value, false)
            }}
            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1 text-xs tabular-nums"
          />
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {!IS_STATIC_MODE && etf.market === 'TW' && (
            <button
              onClick={handleBackfill}
              disabled={loading}
              title="補齊選定區間所有缺少的 TWSE TWT72U 官方借券餘額逐日快取"
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-50"
            >
              補齊區間
            </button>
          )}
          <button
            onClick={() => {
              setTokenDraft(getStoredToken())
              setTokenModalOpen(true)
            }}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            <KeyRound size={12} /> Token
          </button>
          <button
            onClick={() => fetchChip(startDate, endDate, true)}
            disabled={loading}
            title="強制重新抓取最新資料"
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-50"
          >
            <RefreshCw size={12} className={loading ? 'animate-spin' : ''} /> 重抓
          </button>
          {!IS_STATIC_MODE && (
            <button
              onClick={handleExport}
              disabled={exporting || !payload?.rows?.length}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium disabled:opacity-50"
            >
              <Download size={12} /> {exporting ? '產製中...' : '匯出 Excel'}
            </button>
          )}
        </div>
      </div>

      {/* Target Banner */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/60 px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-extrabold">{etf.symbol} {etf.name}</span>
          <span className="px-2 py-0.5 rounded-full bg-blue-500/15 text-blue-600 dark:text-blue-300 font-semibold text-[11px]">
            {etf.market}/{etf.asset_class === 'BOND' ? '債' : '股'}
          </span>
          {lastRow && (
            <span className="font-semibold tabular-nums">
              最新 {fmtN(lastRow.close, 2)}{' '}
              <span className={deltaTextClass(lastRow.change)}>
                {fmtSigned(lastRow.change, 2)} ({fmtSigned(lastRow.change_pct, 2, '%')})
              </span>
              <span className="text-slate-500 font-normal ml-2">｜ {lastRow.date}（共 {payload?.rows.length} 交易日）</span>
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${
              payload?.sources_meta?.token_tier === 'paid'
                ? 'bg-amber-500/20 text-amber-600 dark:text-amber-300 border border-amber-500/40'
                : 'bg-slate-200 dark:bg-slate-800 text-slate-600 dark:text-slate-300'
            }`}
          >
            {payload?.sources_meta?.token_tier === 'paid' ? '★ FinMind 進階 Token 模式' : '免費雙軌模式 (FinMind/TWSE/本機DB)'}
          </span>
          {payload && payload.sources_meta.missing_official_dates > 0 && !IS_STATIC_MODE && (
            <button
              onClick={handleBackfill}
              className="px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-600 dark:text-amber-300 border border-amber-500/30 text-[11px] font-semibold hover:bg-amber-500/25"
            >
              尚缺 {payload.sources_meta.missing_official_dates} 日 TWT72U 借券餘額 → 點此補齊
            </button>
          )}
        </div>
      </div>

      {/* Sub-tabs & global controls */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/60 px-3 py-1.5 flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex rounded-lg bg-slate-100 dark:bg-slate-900 p-0.5 gap-1">
          <button
            onClick={() => setActiveSubTab('charts')}
            className={`px-3.5 py-1.5 rounded-md text-xs font-bold transition ${
              activeSubTab === 'charts' ? 'bg-slate-800 dark:bg-blue-600 text-white shadow-sm' : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
            }`}
          >
            A. 趨勢圖（7 軌）
          </button>
          <button
            onClick={() => setActiveSubTab('tables')}
            className={`px-3.5 py-1.5 rounded-md text-xs font-bold transition ${
              activeSubTab === 'tables' ? 'bg-slate-800 dark:bg-blue-600 text-white shadow-sm' : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
            }`}
          >
            B. 籌碼統計表
          </button>
        </div>

        {activeSubTab === 'charts' && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <button onClick={() => setPanelModes({ foreign: 1, creation: 1, dealer: 1, margin: 1 })} className="px-2 py-1 rounded border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800">
              全部模式1
            </button>
            <button onClick={() => setPanelModes({ foreign: 2, creation: 2, dealer: 2, margin: 2 })} className="px-2 py-1 rounded border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800">
              全部模式2
            </button>
            <button
              onClick={() => setPanelCollapsed({ kline: false, volume: false, foreign: false, creation: false, dealer: false, margin: false, sbl: false })}
              className="px-2 py-1 rounded border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              全部展開
            </button>
            <button
              onClick={() => setPanelCollapsed({ kline: false, volume: false, foreign: true, creation: true, dealer: true, margin: true, sbl: true })}
              className="px-2 py-1 rounded border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              僅留價量
            </button>
          </div>
        )}
      </div>

      {loading && (
        <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 px-3.5 py-2 text-xs text-blue-600 dark:text-blue-300 flex items-center gap-2">
          <RefreshCw size={13} className="animate-spin" /> {loadingMsg}
        </div>
      )}
      {error && (
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-600 dark:text-rose-300">
          {error}
        </div>
      )}

      {/* Sub-tab A: 7 synchronized charts */}
      {payload && payload.rows.length > 0 && activeSubTab === 'charts' && (
        <div className="space-y-2">
          {PANEL_DEFS.map((p) => {
            const collapsed = panelCollapsed[p.id]
            return (
              <div key={p.id} className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/70 overflow-hidden">
                <div className="px-3 py-1.5 bg-slate-50 dark:bg-slate-900/70 border-b border-slate-200 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2 text-xs">
                  <button
                    onClick={() => setPanelCollapsed((prev) => ({ ...prev, [p.id]: !prev[p.id] }))}
                    className="flex items-center gap-1.5 text-left"
                  >
                    {collapsed ? <ChevronRight size={14} className="text-slate-400" /> : <ChevronDown size={14} className="text-slate-400" />}
                    <span className="font-bold">{p.title}</span>
                    {panelHints[p.id] && <span className="text-[11px] text-slate-500 font-normal hidden sm:inline">{panelHints[p.id]}</span>}
                  </button>

                  <div className="flex flex-wrap items-center gap-2">
                    {p.id === 'kline' && (
                      <>
                        <div className="flex flex-wrap items-center gap-2 text-[11px] font-bold">
                          {MA_DEFS.map((m) => (
                            <label key={m.p} className="inline-flex items-center gap-1 cursor-pointer select-none" style={{ color: m.color }}>
                              <input
                                type="checkbox"
                                checked={Boolean(maVisible[m.p])}
                                onChange={(e) => setMaVisible((prev) => ({ ...prev, [m.p]: e.target.checked }))}
                                className="rounded"
                              />
                              {m.label}
                            </label>
                          ))}
                          <label
                            className="inline-flex items-center gap-1 cursor-pointer select-none"
                            style={{ color: '#06b6d4' }}
                            title={payload && navCount === 0 ? '目前未載入淨值資料；若剛更新程式請重啟本機後端，或點右上角「重抓」' : '顯示 ETF 淨值線 (NAV)'}
                          >
                            <input
                              type="checkbox"
                              checked={navVisible}
                              onChange={(e) => setNavVisible(e.target.checked)}
                              className="rounded"
                            />
                            淨值{payload && navCount === 0 ? '(無資料)' : ''}
                          </label>
                        </div>
                        <div className="inline-flex flex-wrap items-center gap-1.5 bg-blue-500/10 border border-blue-500/30 rounded px-2 py-0.5 text-[11px]">
                          <label className="inline-flex items-center gap-1 cursor-pointer font-bold text-blue-600 dark:text-blue-300">
                            <input type="checkbox" checked={frvpEnabled} onChange={(e) => setFrvpEnabled(e.target.checked)} className="rounded" />
                            FRVP
                          </label>
                          <select
                            value={frvpBins}
                            onChange={(e) => setFrvpBins(Number(e.target.value))}
                            className="rounded border border-blue-400/50 bg-white dark:bg-slate-950 px-1 py-0.5 text-[11px]"
                          >
                            {[20, 30, 40, 60, 80].map((b) => (
                              <option key={b} value={b}>{b}格</option>
                            ))}
                          </select>
                          <input
                            type="date"
                            value={frvpStartDate}
                            onChange={(e) => {
                              frvpCustomRef.current = true
                              const v = e.target.value
                              setFrvpStartDate(v)
                              if (frvpEndDate && v > frvpEndDate) setFrvpEndDate(v)
                            }}
                            className="rounded border border-blue-400/50 bg-white dark:bg-slate-950 px-1 py-0.5 text-[10.5px] tabular-nums"
                          />
                          <span className="text-slate-400">~</span>
                          <input
                            type="date"
                            value={frvpEndDate}
                            onChange={(e) => {
                              frvpCustomRef.current = true
                              const v = e.target.value
                              setFrvpEndDate(v)
                              if (frvpStartDate && v < frvpStartDate) setFrvpStartDate(v)
                            }}
                            className="rounded border border-blue-400/50 bg-white dark:bg-slate-950 px-1 py-0.5 text-[10.5px] tabular-nums"
                          />
                          <button
                            onClick={() => {
                              frvpCustomRef.current = false
                              setFrvpStartDate(payload.rows[0].date)
                              setFrvpEndDate(payload.rows[payload.rows.length - 1].date)
                            }}
                            className="px-1.5 py-0.5 rounded border border-blue-400/50 bg-white dark:bg-slate-950 text-blue-600 dark:text-blue-300 text-[10.5px] font-bold hover:bg-blue-500/15"
                          >
                            全區間
                          </button>
                          <span className="text-[10px] text-blue-500 hidden lg:inline" title="可拖曳圖中藍色「起/迄」虛線、頂部藍條平移，或按住 Shift 拖曳框選">↕可拖曳/Shift框選</span>
                        </div>
                      </>
                    )}

                    {p.dual && (
                      <>
                        {p.id === 'dealer' && (
                          <div className="inline-flex rounded bg-slate-200 dark:bg-slate-800 p-0.5 gap-0.5 text-[11px] font-bold">
                            {([['all', '合計'], ['self', '自行買賣'], ['hedge', '避險']] as Array<[DealerSubView, string]>).map(([k, lbl]) => (
                              <button
                                key={k}
                                onClick={() => setDealerSubView(k)}
                                className={`px-2 py-0.5 rounded transition ${
                                  dealerSubView === k
                                    ? 'bg-white dark:bg-slate-950 text-slate-900 dark:text-slate-100 shadow-sm'
                                    : 'text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200'
                                }`}
                              >
                                {lbl}
                              </button>
                            ))}
                          </div>
                        )}
                        <div className="inline-flex rounded bg-slate-200 dark:bg-slate-800 p-0.5 gap-0.5 text-[11px] font-bold">
                          <button
                            onClick={() => setPanelModes((prev) => ({ ...prev, [p.id as DualPanelId]: 1 }))}
                            className={`px-2 py-0.5 rounded transition ${
                              panelModes[p.id as DualPanelId] === 1
                                ? 'bg-white dark:bg-slate-950 text-slate-900 dark:text-slate-100 shadow-sm'
                                : 'text-slate-500 dark:text-slate-400'
                            }`}
                          >
                            模式1: 淨額+累積
                          </button>
                          <button
                            onClick={() => setPanelModes((prev) => ({ ...prev, [p.id as DualPanelId]: 2 }))}
                            className={`px-2 py-0.5 rounded transition ${
                              panelModes[p.id as DualPanelId] === 2
                                ? 'bg-white dark:bg-slate-950 text-slate-900 dark:text-slate-100 shadow-sm'
                                : 'text-slate-500 dark:text-slate-400'
                            }`}
                          >
                            模式2: 買賣線+淨額條
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                </div>

                {!collapsed && (
                  <>
                    <div style={{ height: panelHeights[p.id] }} className="w-full relative">
                      <div ref={(el) => { chartElsRef.current[p.id] = el }} className="w-full h-full" />
                    </div>
                    <div
                      onPointerDown={(e) => startPanelResize(p.id, e)}
                      title="上下拖曳調整圖表高度"
                      className="h-1.5 cursor-ns-resize bg-slate-100/70 dark:bg-slate-900 hover:bg-blue-500/40 transition flex items-center justify-center"
                    >
                      <span className="w-10 h-0.5 rounded bg-slate-300 dark:bg-slate-700" />
                    </div>
                  </>
                )}
              </div>
            )
          })}

          {/* Sticky shared timeline scrollbar */}
          <div className="sticky bottom-0 z-20 rounded-xl border border-slate-300 dark:border-slate-700 bg-white/95 dark:bg-slate-950/95 backdrop-blur px-3 py-2 shadow-lg">
            <div className="flex items-center justify-between text-[11px] mb-1">
              <span className="text-slate-600 dark:text-slate-300 tabular-nums">
                共用時間軸 Scroll Bar：{payload.rows[visStartIdx].date} ~ {payload.rows[visEndIdx].date}（{visEndIdx - visStartIdx + 1} / {payload.rows.length} 交易日）
              </span>
              <button
                onClick={() => applyZoomToAll(0, 100)}
                className="px-2 py-0.5 rounded border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                重置縮放 (100%)
              </button>
            </div>
            <div ref={(el) => { chartElsRef.current.scrollbar = el }} className="w-full h-12" />
          </div>
        </div>
      )}

      {/* Sub-tab B: Statistics tables */}
      {payload && payload.summary && activeSubTab === 'tables' && (
        <div className="space-y-3">
          {/* Table 1 */}
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/70 overflow-hidden">
            <button
              onClick={() => setStatCollapsed((p) => ({ ...p, table1: !p.table1 }))}
              className="w-full px-4 py-2.5 bg-slate-50 dark:bg-slate-900/70 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs"
            >
              <span className="flex items-center gap-1.5 font-bold">
                {statCollapsed.table1 ? <ChevronRight size={14} /> : <ChevronDown size={14} />}
                籌碼總表：誰在買、誰在賣（各週期）
              </span>
              <span className="text-slate-500">單位：{unitLabel}</span>
            </button>
            {!statCollapsed.table1 && (
              <div className="p-3.5 space-y-2.5">
                <div className="flex flex-wrap items-center gap-3 text-xs">
                  <span className="text-slate-500">單位：</span>
                  {([['lots', '張數'], ['pct_vol', '占成交量%'], ['est_yi', '估算億元']] as Array<[TableUnit, string]>).map(([u, lbl]) => (
                    <label key={u} className="inline-flex items-center gap-1 cursor-pointer">
                      <input type="radio" name="etfChipUnit" value={u} checked={tableUnit === u} onChange={() => setTableUnit(u)} />
                      {lbl}
                    </label>
                  ))}
                  <span className="ml-auto text-[11px] text-slate-500">「自選區間」連動趨勢圖 Scroll Bar 可見範圍</span>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead className="bg-slate-100 dark:bg-slate-900 text-slate-500">
                      <tr>
                        <th className="text-left px-3 py-2">項目</th>
                        {payload.summary.periods.map((pd) => (
                          <th key={pd.key} className="text-right px-2.5 py-2 whitespace-nowrap">
                            {pd.key === 'custom' ? (
                              <>
                                自選區間
                                <div className="text-[10px] font-normal text-slate-400">{customOverride?.label || payload.summary.custom_range_label}</div>
                              </>
                            ) : (
                              pd.label
                            )}
                          </th>
                        ))}
                        <th className="text-center px-2.5 py-2 whitespace-nowrap">連續</th>
                        <th className="text-right px-3 py-2 whitespace-nowrap">最新餘額({unitLabelShort})</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                      {payload.summary.table1.map((r) => (
                        <tr key={r.id} className={r.is_score ? 'bg-blue-500/5 font-bold' : r.is_subrow ? 'text-slate-500 dark:text-slate-400' : ''}>
                          <td className={`px-3 py-2 whitespace-nowrap ${r.is_subrow ? 'pl-6' : 'font-medium'}`}>{r.label}</td>
                          {payload.summary.periods.map((pd) => {
                            const cell = pd.key === 'custom' && customOverride?.t1[r.id] ? customOverride.t1[r.id] : r.values[pd.key]
                            const val = cell?.[tableUnit]
                            if (val === null || val === undefined || !Number.isFinite(val)) {
                              return <td key={pd.key} className="px-2.5 py-2 text-right text-slate-400">—</td>
                            }
                            const txt = r.is_score
                              ? fmtSigned(val, 1)
                              : tableUnit === 'lots'
                              ? `${val > 0 ? '+' : ''}${fmtInt(val)}`
                              : tableUnit === 'pct_vol'
                              ? fmtSigned(val, 2, '%')
                              : fmtSigned(val, 2)
                            return <td key={pd.key} className={`px-2.5 py-2 text-right tabular-nums ${deltaTextClass(val)}`}>{txt}</td>
                          })}
                          <td className="px-2.5 py-2 text-center whitespace-nowrap text-[11px]">{r.streak || '—'}</td>
                          <td className="px-3 py-2 text-right tabular-nums">{r.latest_balance_lots != null ? fmtInt(r.latest_balance_lots) : '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="text-[11px] text-slate-500 space-y-0.5 pt-1">
                  <div>
                    <strong>籌碼分數：</strong>{payload.summary.score_weights_note}（±20 以上為明顯買賣超，±55 以上為強力）。最新借券賣出/借券餘額比：
                    <b>{payload.summary.latest_sbl_ratio_pct != null ? `${fmtN(payload.summary.latest_sbl_ratio_pct, 2)}%` : '—'}</b>
                  </div>
                  <div>資料來源：{payload.sources_meta.insti} ｜ {payload.sources_meta.creation} ｜ {payload.sources_meta.sbl}</div>
                </div>
              </div>
            )}
          </div>

          {/* Table 2 */}
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/70 overflow-hidden">
            <button
              onClick={() => setStatCollapsed((p) => ({ ...p, table2: !p.table2 }))}
              className="w-full px-4 py-2.5 bg-slate-50 dark:bg-slate-900/70 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs"
            >
              <span className="flex items-center gap-1.5 font-bold">
                {statCollapsed.table2 ? <ChevronRight size={14} /> : <ChevronDown size={14} />}
                各週期平均價格（外資、贖回/申購、自營商、融資、借券與收盤價）
              </span>
              <span className="text-slate-500">最新收盤：{fmtN(payload.summary.latest_close, 2)}</span>
            </button>
            {!statCollapsed.table2 && (
              <div className="p-3.5 overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="bg-slate-100 dark:bg-slate-900 text-slate-500">
                    <tr>
                      <th className="text-left px-3 py-2">項目</th>
                      {payload.summary.periods.map((pd) => (
                        <th key={pd.key} className="text-right px-2.5 py-2 whitespace-nowrap">{pd.label}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                    {payload.summary.table2.map((r) => {
                      const showDiff = new Set(['foreign_avg', 'creation_avg', 'dealer_avg', 'margin_avg', 'sbl_short_avg']).has(r.id)
                      const refClose = payload.summary.latest_close
                      return (
                        <tr key={r.id}>
                          <td className="px-3 py-2 font-medium whitespace-nowrap">{r.label}</td>
                          {payload.summary.periods.map((pd) => {
                            const v = pd.key === 'custom' && customOverride?.t2[r.id] !== undefined ? customOverride.t2[r.id] : r.values[pd.key]
                            if (v === null || v === undefined || !Number.isFinite(v)) {
                              return <td key={pd.key} className="px-2.5 py-2 text-right text-slate-400">—</td>
                            }
                            const diffPct = showDiff && refClose && v > 0 ? ((refClose / v) - 1) * 100 : null
                            return (
                              <td key={pd.key} className="px-2.5 py-2 text-right tabular-nums">
                                {fmtN(v, 2)}
                                {diffPct !== null && (
                                  <div className={`text-[10px] ${deltaTextClass(diffPct)}`}>{fmtSigned(diffPct, 2, '%')}</div>
                                )}
                              </td>
                            )
                          })}
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Formula details */}
          <details className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/70 px-4 py-2.5 text-xs">
            <summary className="cursor-pointer font-semibold text-slate-700 dark:text-slate-200">
              籌碼分數 (±100) 計算方式與欄位說明（點擊展開／收合）
            </summary>
            <div className="mt-2 space-y-1.5 text-[11.5px] text-slate-500 dark:text-slate-400 leading-relaxed">
              <div>• 法人淨占比 = (外資 + 自營商合計) ÷ 區間成交量 × 100%（自行買賣／避險不重複計入）</div>
              <div>• 贖回/申購占比 = (發行單位數日變動張數) ÷ 區間成交量 × 100%（已內建分割保護，避免 1:4 分割產生假尖峰）</div>
              <div>• 資券淨占比 = (融資增減 - 融券增減) ÷ 區間成交量 × 100%</div>
              <div>• 正規化：以 <code>100 × tanh(...)</code> 壓縮至 ±100，權重依可用資料自動重配為 法人 45% + 申贖 35% + 資券 20%。</div>
              <div>• 自營商「合計 / 自行買賣 / 避險」切換時，系統會以三者全體極值鎖定左右 Y 軸刻度，方便直接比較量能差異。</div>
            </div>
          </details>
        </div>
      )}

      {/* Token Modal */}
      {tokenModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-md rounded-2xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-5 shadow-xl space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold">FinMind API Token 設定（選填）</h3>
              <button onClick={() => setTokenModalOpen(false)}><X size={16} className="text-slate-400" /></button>
            </div>
            <p className="text-xs text-slate-500 leading-relaxed">
              免費模式下即可完整抓取 K線/均線/FRVP、外資、自營商（含自行/避險）、贖回/申購、融資融券與 TWSE 借券餘額。填入 FinMind Token 可提高 API 額度上限（僅存於本機瀏覽器 `localStorage`）。
            </p>
            <input
              type="password"
              value={tokenDraft}
              onChange={(e) => setTokenDraft(e.target.value)}
              placeholder="貼上 FinMind Token（留白使用預設或系統設定）"
              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-xs"
            />
            <div className="flex justify-end gap-2 pt-1">
              <button
                onClick={() => {
                  setStoredToken('')
                  setTokenDraft('')
                  setTokenModalOpen(false)
                  fetchChip(startDate, endDate, true)
                }}
                className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                清除
              </button>
              <button
                onClick={() => setTokenModalOpen(false)}
                className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                取消
              </button>
              <button
                onClick={() => {
                  setStoredToken(tokenDraft)
                  setTokenModalOpen(false)
                  fetchChip(startDate, endDate, true)
                }}
                className="px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium"
              >
                儲存並重查
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
