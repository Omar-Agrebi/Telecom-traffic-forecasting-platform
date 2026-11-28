import { createContext, useContext } from 'react'

export interface ThemeCtx {
  dark: boolean
  toggle: () => void
  setDark: (v: boolean) => void
}

export const ThemeContext = createContext<ThemeCtx>({ dark: false, toggle: () => {}, setDark: () => {} })

export const useTheme = () => useContext(ThemeContext)
