import { Bot, Brain, ClipboardList, Code2, FolderKanban, Globe, LayoutDashboard, Maximize, MessageSquare, Mic, Monitor, PictureInPicture2, Settings as Cog, Shield, Smartphone, Workflow } from 'lucide-react'
import { type ComponentType, useEffect } from 'react'
import { api, listen } from './api'
import { ApprovalDialog } from './components/ApprovalDialog'
import { Composer } from './components/Composer'
import { Reactor } from './components/Reactor'
import { Button } from './components/ui'
import { Chat, Transcript } from './pages/Chat'
import { Automation, Computer, Memory, Remote, Settings, Voice } from './pages/Control'
import { Agents, Dashboard, History, Projects, Research, Security, Studio } from './pages/Work'
import { setCompact, toggleFullscreen } from './shell'
import { useStore } from './store'

const PAGES: [string, string, ComponentType<{ size?: number }>, ComponentType][] = [
  ['dashboard', 'Dashboard', LayoutDashboard, Dashboard], ['chat', 'AI Chat', MessageSquare, Chat], ['voice', 'Voice Assistant', Mic, Voice],
  ['projects', 'Projects', FolderKanban, Projects], ['studio', 'Development Studio', Code2, Studio], ['computer', 'Computer Control', Monitor, Computer],
  ['remote', 'Remote Devices', Smartphone, Remote], ['automation', 'Automation', Workflow, Automation], ['research', 'Research', Globe, Research],
  ['security', 'Cybersecurity', Shield, Security], ['memory', 'Memory', Brain, Memory], ['agents', 'AI Agents', Bot, Agents],
  ['history', 'Task History', ClipboardList, History], ['settings', 'Settings', Cog, Settings],
]

function StopButton() {
  const { stopped, attempt, online } = useStore()
  return <Button kind={stopped ? 'primary' : 'danger'} disabled={!online} onClick={() => attempt(() => api(stopped ? 'system/resume' : 'system/stop', 'POST'))}>{stopped ? 'Resume' : 'STOP'}</Button>
}

function Meter({ label, value, note }: { label: string; value: number; note?: string }) {
  return (
    <div className="mb-3"><div className="flex justify-between text-sm"><span className="dim">{label}</span><span>{note ?? `${Math.round(value)}%`}</span></div>
      <div className="mt-1 h-1 rounded bg-[#12283b]"><div className={`h-full rounded ${value > 90 ? 'bg-rose-400' : 'bg-arc'}`} style={{ width: `${Math.min(value, 100)}%` }} /></div></div>
  )
}

function StatusPanel() {
  const { system, model, online, voice, stopped } = useStore()
  const fact = (label: string, value: string) => <div className="flex justify-between gap-3 py-1 text-sm"><span className="dim">{label}</span><span className="truncate text-right">{value}</span></div>
  return (
    <aside className="hidden w-60 flex-none overflow-y-auto border-l border-line p-4 xl:block" aria-label="System status">
      {system && <><Meter label="CPU" value={system.cpu} /><Meter label="Memory" value={system.memory} /><Meter label="Storage" value={system.storage} note={`${Math.round(system.storage_free / 1e9)} GB free`} /></>}
      <div className="mt-4">
        {fact('Model', model?.name.split('/').slice(1).join('/') ?? 'Automatic')}
        {fact('Runs', model ? (model.local ? 'On this computer' : 'In the cloud') : 'Not used yet')}
        {fact('Service', online ? (stopped ? 'Paused' : 'Running') : 'Offline')}
        {fact('Running jobs', String(system?.running ?? 0))}
        {fact('Microphone', voice.microphone_active ? 'On' : 'Off')}
        {fact('Remote access', system?.remote.running ? 'On' : 'Off')}
      </div>
    </aside>
  )
}

export function App() {
  const { online, page, go, compact, toast, settings, handle, sync, attempt } = useStore()
  useEffect(() => listen(handle, (up) => {
    useStore.setState(up ? { online: true } : { online: false, busy: false, approvals: [] })
    if (up) void sync().catch(() => {})
  }), [handle, sync])
  useEffect(() => {
    if (!online) return
    const timer = setInterval(() => { if (!document.hidden) api('system').then((system) => useStore.setState({ system, stopped: system.stopped }), () => {}) }, 5000)
    return () => clearInterval(timer)
  }, [online])
  const resize = (value: boolean) => attempt(async () => { await setCompact(value); useStore.setState({ compact: value }) })
  const Page = PAGES.find(([id]) => id === page)![3]
  const motion = settings.motion ?? 'full'
  return (
    <div className="flex h-full flex-col" data-motion={motion}>
      <header className="flex flex-none items-center justify-between gap-3 border-b border-line px-4 py-2" data-tauri-drag-region>
        <span className="font-display text-lg font-semibold tracking-wide text-sky-200">CY3ER CAT</span>
        <div className="flex items-center gap-2">
          <button className="icon" aria-label={compact ? 'Full window' : 'Compact window'} onClick={() => resize(!compact)}><PictureInPicture2 size={18} /></button>
          {!compact && <button className="icon" aria-label="Toggle full screen" onClick={() => attempt(async () => { await toggleFullscreen() })}><Maximize size={18} /></button>}
          <StopButton />
        </div>
      </header>
      {!online && <p role="alert" className="bg-[#3a2208] px-4 py-2 text-sm text-amber-200">Connecting to the CY3ER CAT service...</p>}
      <div className="flex min-h-0 flex-1">
        {!compact && (
          <nav aria-label="Main" className="w-14 flex-none overflow-y-auto border-r border-line p-2 md:w-52">
            {PAGES.map(([id, label, Icon]) => (
              <button key={id} title={label} aria-label={label} aria-current={page === id ? 'page' : undefined} onClick={() => go(id)}
                className={`mb-0.5 flex w-full items-center gap-3 rounded-md px-2.5 py-2 text-left hover:bg-[#0f2436] ${page === id ? 'bg-[#12304a] text-sky-200' : 'dim'}`}>
                <Icon size={18} /><span className="hidden truncate md:inline">{label}</span>
              </button>
            ))}
          </nav>
        )}
        <div className="flex min-w-0 flex-1 flex-col">
          <main className="min-h-0 flex-1 overflow-y-auto">
            {compact ? <div className="flex h-full flex-col"><Reactor className="h-40 flex-none" /><Transcript /></div>
              : page === 'chat' ? <Chat />
              : page === 'dashboard' ? <Dashboard />
              : <div key={page} className="page mx-auto flex max-w-4xl flex-col gap-4 p-5"><h1 className="text-2xl font-semibold">{PAGES.find(([id]) => id === page)![1]}</h1><Page /></div>}
          </main>
          <Composer />
        </div>
        {!compact && <StatusPanel />}
      </div>
      <ApprovalDialog />
      {toast && <div role={toast.error ? 'alert' : 'status'} className={`fixed bottom-32 left-1/2 z-10 max-w-lg -translate-x-1/2 rounded-lg border px-4 py-2.5 ${toast.error ? 'border-rose-700 bg-[#3a0d17]' : 'border-sky-800 bg-[#0b2234]'}`}>{toast.text}</div>}
    </div>
  )
}
