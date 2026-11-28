export const PALETTE_EVENT = 'open-command-palette'
export const openPalette = () => window.dispatchEvent(new Event(PALETTE_EVENT))
