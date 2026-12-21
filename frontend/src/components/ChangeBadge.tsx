import React from 'react'
import { useTheme } from '../contexts/ThemeContext'
import { STATUS_LABELS } from '../utils/format'

export function ChangeBadge({ status }: { status: string }) {
  const { upBg, downBg } = useTheme()
  const label = STATUS_LABELS[status] || status

  let cls = 'bg-slate-500/15 text-slate-600 dark:text-slate-300 border border-slate-500/30'
  if (status === 'NEW' || status === 'INCREASED' || status === 'ACTIVE_INCREASED') {
    cls = upBg
  } else if (status === 'REMOVED' || status === 'DECREASED' || status === 'ACTIVE_DECREASED') {
    cls = downBg
  } else if (status === 'FLOW_DRIVEN') {
    cls = 'bg-indigo-500/15 text-indigo-600 dark:text-indigo-300 border border-indigo-500/30'
  } else if (status === 'PRICE_DRIFT_ONLY') {
    cls = 'bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30'
  }

  return <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium whitespace-nowrap ${cls}`}>{label}</span>
}
