import React, { createContext, useContext, useEffect, useState } from 'react'
import type { ColorScheme, ThemeMode } from '../types'

interface ThemeContextValue {
  theme: ThemeMode
  colorScheme: ColorScheme
  toggleTheme: () => void
  toggleColorScheme: () => void
  setTheme: (t: ThemeMode) => void
  setColorScheme: (c: ColorScheme) => void
  upText: string
  downText: string
  upBg: string
  downBg: string
  upHex: string
  downHex: string
  deltaTextClass: (val: number | null | undefined) => string
}

const ThemeContext = createContext<ThemeContextValue | null>(null)

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [theme, setTheme] = useState<ThemeMode>(() => {
    const saved = localStorage.getItem('etf_theme')
    return saved === 'light' ? 'light' : 'dark'
  })
  const [colorScheme, setColorScheme] = useState<ColorScheme>(() => {
    const saved = localStorage.getItem('etf_color_scheme')
    return saved === 'us_green_up' ? 'us_green_up' : 'tw_red_up'
  })

  useEffect(() => {
    const root = document.documentElement
    if (theme === 'dark') {
      root.classList.add('dark')
    } else {
      root.classList.remove('dark')
    }
    localStorage.setItem('etf_theme', theme)
  }, [theme])

  useEffect(() => {
    localStorage.setItem('etf_color_scheme', colorScheme)
  }, [colorScheme])

  const isTw = colorScheme === 'tw_red_up'
  const upText = isTw ? 'text-rose-500 dark:text-rose-400' : 'text-emerald-600 dark:text-emerald-400'
  const downText = isTw ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-500 dark:text-rose-400'
  const upBg = isTw
    ? 'bg-rose-500/15 text-rose-600 dark:text-rose-300 border border-rose-500/30'
    : 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30'
  const downBg = isTw
    ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30'
    : 'bg-rose-500/15 text-rose-600 dark:text-rose-300 border border-rose-500/30'
  const upHex = isTw ? '#f43f5e' : '#10b981'
  const downHex = isTw ? '#10b981' : '#f43f5e'

  const deltaTextClass = (val: number | null | undefined) => {
    if (val === null || val === undefined || Math.abs(val) < 1e-6) {
      return 'text-slate-500 dark:text-slate-400'
    }
    return val > 0 ? upText : downText
  }

  return (
    <ThemeContext.Provider
      value={{
        theme,
        colorScheme,
        toggleTheme: () => setTheme((prev) => (prev === 'dark' ? 'light' : 'dark')),
        toggleColorScheme: () => setColorScheme((prev) => (prev === 'tw_red_up' ? 'us_green_up' : 'tw_red_up')),
        setTheme,
        setColorScheme,
        upText,
        downText,
        upBg,
        downBg,
        upHex,
        downHex,
        deltaTextClass,
      }}
    >
      {children}
    </ThemeContext.Provider>
  )
}

export function useTheme() {
  const ctx = useContext(ThemeContext)
  if (!ctx) throw new Error('useTheme must be used inside ThemeProvider')
  return ctx
}
