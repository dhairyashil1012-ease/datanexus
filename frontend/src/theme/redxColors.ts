import { useEffect, useState } from 'react'

export type ThemeMode = 'light' | 'dark'

const THEME_STORAGE_KEY = 'rx-theme'
const THEME_CHANGE_EVENT = 'rx-theme-change'

export const rxVar = (token: string) =>
  getComputedStyle(document.documentElement).getPropertyValue(`--rx-${token}`).trim()

export const chartPalette = [
  '#006ACC',
  '#22A06B',
  '#F2AE40',
  '#A259FF',
  '#FE4C0F',
  '#FC54BC',
  '#549BDD',
  '#7EE2B8',
]

export const severity = {
  critical: '#DF1C41',
  high: '#FE4C0F',
  medium: '#F2AE40',
  low: '#006ACC',
  resolved: '#22A06B',
  muted: '#868C98',
} as const

export function getTheme(): ThemeMode {
  if (typeof document !== 'undefined') {
    const attr = document.documentElement.dataset.theme
    if (attr === 'dark' || attr === 'light') return attr
  }
  if (typeof window !== 'undefined') {
    const saved = localStorage.getItem(THEME_STORAGE_KEY)
    if (saved === 'dark' || saved === 'light') return saved
    if (window.matchMedia('(prefers-color-scheme: dark)').matches) return 'dark'
  }
  return 'light'
}

export function setTheme(t: ThemeMode) {
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = t
  }
  if (typeof window !== 'undefined') {
    localStorage.setItem(THEME_STORAGE_KEY, t)
    window.dispatchEvent(new CustomEvent(THEME_CHANGE_EVENT, { detail: t }))
  }
}

export function initTheme() {
  const saved =
    typeof window !== 'undefined'
      ? (localStorage.getItem(THEME_STORAGE_KEY) as ThemeMode | null)
      : null
  const preferred =
    typeof window !== 'undefined' && window.matchMedia('(prefers-color-scheme: dark)').matches
      ? 'dark'
      : 'light'
  setTheme(saved ?? preferred)
}

export function useTheme(): [ThemeMode, (t: ThemeMode) => void, () => void] {
  const [theme, setThemeState] = useState<ThemeMode>(() => getTheme())

  useEffect(() => {
    const sync = () => setThemeState(getTheme())
    window.addEventListener(THEME_CHANGE_EVENT, sync)
    const observer = new MutationObserver(sync)
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme'],
    })
    return () => {
      window.removeEventListener(THEME_CHANGE_EVENT, sync)
      observer.disconnect()
    }
  }, [])

  const updateTheme = (next: ThemeMode) => {
    setTheme(next)
    setThemeState(next)
  }

  const toggleTheme = () => {
    updateTheme(theme === 'dark' ? 'light' : 'dark')
  }

  return [theme, updateTheme, toggleTheme]
}
