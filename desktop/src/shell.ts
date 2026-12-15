import { invoke, isTauri } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'

export const desktop = isTauri()

export async function openExternal(url: string): Promise<void> {
  if (!/^https?:\/\//.test(url)) return
  if (desktop) await invoke('open_url', { url })
  else window.open(url, '_blank', 'noopener,noreferrer')
}
export const setCompact = (compact: boolean) => (desktop ? invoke('set_compact', { compact }) : Promise.resolve())
export const toggleFullscreen = () => (desktop ? invoke('toggle_fullscreen') : document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen())
export const appPath = () => (desktop ? invoke<string>('app_path') : Promise.reject(new Error('Open the desktop app to change this')))
/** Runs when the window is shown again from the menu bar or Dock. */
export const onOpened = (job: () => void) => { if (desktop) void listen('opened', job) }
