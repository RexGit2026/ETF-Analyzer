export function formatCompactCurrency(val: number | null | undefined, currency = 'TWD', showSign = false): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '-'
  const sign = showSign && val > 0 ? '+' : val < 0 ? '-' : ''
  const abs = Math.abs(val)
  const prefix = currency === 'USD' ? '$' : 'NT$'
  if (currency === 'TWD') {
    if (abs >= 1e8) return `${sign}${prefix}${(abs / 1e8).toFixed(2)}億`
    if (abs >= 1e4) return `${sign}${prefix}${(abs / 1e4).toFixed(1)}萬`
    return `${sign}${prefix}${abs.toFixed(0)}`
  }
  if (abs >= 1e9) return `${sign}${prefix}${(abs / 1e9).toFixed(2)}B`
  if (abs >= 1e6) return `${sign}${prefix}${(abs / 1e6).toFixed(2)}M`
  if (abs >= 1e3) return `${sign}${prefix}${(abs / 1e3).toFixed(1)}K`
  return `${sign}${prefix}${abs.toFixed(0)}`
}

export function formatNumber(val: number | null | undefined, decimals = 0, showSign = false): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '-'
  const sign = showSign && val > 0 ? '+' : ''
  return `${sign}${val.toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })}`
}

export function formatPct(val: number | null | undefined, decimals = 2, showSign = false): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '-'
  const sign = showSign && val > 0 ? '+' : ''
  return `${sign}${val.toFixed(decimals)}%`
}

export function formatCompactQty(val: number | null | undefined, showSign = false): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '-'
  const sign = showSign && val > 0 ? '+' : val < 0 ? '-' : ''
  const abs = Math.abs(val)
  if (abs >= 1e9) return `${sign}${(abs / 1e9).toFixed(2)}B`
  if (abs >= 1e6) return `${sign}${(abs / 1e6).toFixed(2)}M`
  if (abs >= 1e3) return `${sign}${(abs / 1e3).toFixed(1)}K`
  return `${sign}${abs.toFixed(0)}`
}

export const STATUS_LABELS: Record<string, string> = {
  NEW: '新納入',
  REMOVED: '剔除',
  INCREASED: '增持',
  DECREASED: '減持',
  ACTIVE_INCREASED: '主動增持',
  ACTIVE_DECREASED: '主動減持',
  FLOW_DRIVEN: '申贖帶動',
  PRICE_DRIFT_ONLY: '純價格漂移',
  UNCHANGED: '未變動',
  SNAPSHOT: '快照',
}

export const HOLDING_TYPE_LABELS: Record<string, string> = {
  EQUITY: '股票',
  BOND: '債券',
  CASH: '現金/約當',
  DERIVATIVE: '期貨/衍生',
  OTHER: '其他',
}
