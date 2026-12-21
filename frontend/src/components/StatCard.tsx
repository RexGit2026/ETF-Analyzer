import React from 'react'

interface StatCardProps {
  title: string
  value: string
  subtitle?: string
  accentClass?: string
  badge?: React.ReactNode
}

export function StatCard({ title, value, subtitle, accentClass = 'text-slate-900 dark:text-white', badge }: StatCardProps) {
  return (
    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-925 p-4 shadow-sm">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-slate-500 dark:text-slate-400">{title}</span>
        {badge}
      </div>
      <div className={`mt-2 text-2xl font-semibold tracking-tight tabular-nums ${accentClass}`}>{value}</div>
      {subtitle && <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">{subtitle}</div>}
    </div>
  )
}
