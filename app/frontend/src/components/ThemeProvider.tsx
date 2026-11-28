import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { ThemeContext } from '@/hooks/useTheme'

function initial(): boolean {
  try {
    const v = localStorage.getItem('theme')
    if (v) return v === 'dark'
  } catch {
    /* storage blocked */
  }
  return false // light theme by default
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [dark, setDark] = useState(initial)
  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark)
    try {
      localStorage.setItem('theme', dark ? 'dark' : 'light')
    } catch {
      /* ignore */
    }
  }, [dark])
  const toggle = useCallback(() => setDark((d) => !d), [])
  return <ThemeContext.Provider value={{ dark, toggle, setDark }}>{children}</ThemeContext.Provider>
}
