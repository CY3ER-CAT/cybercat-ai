import { type ReactNode, useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { useStore } from '../store'

export function Button({ kind = 'normal', ...props }: React.ComponentProps<'button'> & { kind?: 'normal' | 'primary' | 'danger' }) {
  return <button type="button" {...props} className={`btn btn-${kind} ${props.className ?? ''}`} />
}

export function Panel({ title, action, children, className = '' }: { title?: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`panel ${className}`}>
      {title && <header className="mb-3 flex items-center justify-between gap-3"><h2 className="text-base font-semibold">{title}</h2>{action}</header>}
      {children}
    </section>
  )
}

/** Loads a list and reloads it when the backend reports a change. */
export function useData<T>(path: string, initial: T) {
  const [data, setData] = useState<T>(initial)
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const online = useStore((s) => s.online)
  const tick = useStore((s) => s.tick)
  const reload = useCallback(() => api<T>(path).then((d) => { setData(d); setState('ready') }, () => setState('error')), [path])
  useEffect(() => { if (online) void reload() }, [reload, online, tick])
  return { data, state, reload }
}

export function Empty({ state, children }: { state: string; children: ReactNode }) {
  return <p className="dim py-3">{state === 'loading' ? 'Loading...' : state === 'error' ? 'Could not load this. Check that the service is running.' : children}</p>
}

export const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : 'Never')

export function Toggle({ label, hint, checked, onChange }: { label: string; hint?: string; checked: boolean; onChange: (value: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-start justify-between gap-4 py-2">
      <span>{label}{hint && <span className="dim block text-sm">{hint}</span>}</span>
      <input type="checkbox" role="switch" className="switch" checked={checked} onChange={(e) => onChange(e.target.checked)} />
    </label>
  )
}
