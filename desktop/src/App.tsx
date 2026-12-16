import { ArrowLeft, ChevronDown, Maximize, PictureInPicture2, SquarePen, Volume2, VolumeX } from 'lucide-react'
import { type ComponentType, lazy, Suspense, useEffect, useState } from 'react'
import { api, listen } from './api'
import { ApprovalDialog } from './components/ApprovalDialog'
import { opened, setMic } from './components/Composer'
import { Button } from './components/ui'
import { ChatHistory, ChatRoom } from './pages/Chat'
import { Connect, Learning } from './pages/Connect'
import { Automation, Computer, Memory, Remote, Settings, Voice } from './pages/Control'
import { Home } from './pages/Home'
import { Agents, History, Projects, Research, Security, Skills, Studio } from './pages/Work'
import { isOpen, onWindow, setCompact, toggleFullscreen } from './shell'
import { coreState, type CoreState, useStore } from './store'

const Scene = lazy(() => import('./scene/Scene').then((m) => ({ default: m.Scene })))

/** Six places, each with a few tabs. */
const PLACES: Record<string, { title: string; tabs: [string, ComponentType<{ onOpen?: () => void }>][] }> = {
  chats: { title: 'Chat', tabs: [['Chat', ChatRoom], ['History', ChatHistory]] },
  build: { title: 'Build', tabs: [['Projects', Projects], ['Code', Studio], ['Research', Research]] },
  computer: { title: 'My computer', tabs: [['Control', Computer], ['Automation', Automation], ['Apps', Connect], ['Phone', Remote]] },
  voice: { title: 'Voice', tabs: [['Voice', Voice]] },
  memory: { title: 'Memory', tabs: [['What I know', Memory], ['Learning', Learning], ['What I did', History]] },
  settings: { title: 'Settings', tabs: [['General', Settings], ['Agents', Agents], ['Skills', Skills], ['Security', Security]] },
}
const LABEL: Record<CoreState, string> = {
  idle: 'Ready, Chief', listening: 'Listening', thinking: 'Thinking', speaking: 'Speaking', working: 'Working',
  approval: 'I need your approval', error: 'Asleep. Press Resume to wake me', offline: 'Waking up',
}

function Place({ id }: { id: string }) {
  const [tab, setTab] = useState(0)
  const go = useStore((s) => s.go)
  const { title, tabs } = PLACES[id]
  const wanted = useStore((s) => s.openTab)
  useEffect(() => {
    const at = tabs.findIndex(([name]) => name === wanted)
    if (at < 0) return
    setTab(at)
    useStore.setState({ openTab: null })
  }, [wanted, tabs])
  const Page = tabs[tab][1]
  return (
    <section className="drawer absolute inset-y-0 right-0 flex w-full flex-col md:w-[62%]" aria-label={title}>
      <header className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-line px-5 pt-16 pb-3">
        <button className="top-button" onClick={() => go('home')}><ArrowLeft size={18} />Back</button>
        <h1 className="text-2xl font-semibold">{title}</h1>
        {id === 'chats' && <button className="top-button" onClick={() => { setTab(0); void useStore.getState().open(null) }}><SquarePen size={16} />New chat</button>}
        {tabs.length > 1 && <div role="tablist" className="flex gap-1">{tabs.map(([name], i) => <button key={name} role="tab" aria-selected={i === tab} className="tab" onClick={() => setTab(i)}>{name}</button>)}</div>}
      </header>
      <div className={Page === ChatRoom ? 'min-h-0 flex-1' : 'flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-5'} role={tabs.length > 1 ? 'tabpanel' : undefined}><Page key={tab} onOpen={() => setTab(0)} /></div>
    </section>
  )
}

function Status() {
  const { system, model, voice, online } = useStore()
  if (!online || !system) return null
  const fact = (label: string, value: string) => <div className="flex justify-between gap-6 py-1"><dt className="dim">{label}</dt><dd>{value}</dd></div>
  return (
    <details className="pointer-events-auto relative">
      <summary className="top-button list-none">{system.memory > 92 ? <span className="text-amber-300">Memory {Math.round(system.memory)}%</span> : <span>CPU {Math.round(system.cpu)}%</span>}<ChevronDown size={16} /></summary>
      <dl className="absolute right-0 z-20 mt-2 w-72 rounded-xl border border-[#2b6288] bg-[#081522] p-4 shadow-2xl">
        {fact('CPU', `${Math.round(system.cpu)}%`)}{fact('Memory', `${Math.round(system.memory)}%`)}{fact('Free storage', `${Math.round(system.storage_free / 1e9)} GB`)}
        {fact('AI model', model?.name.split('/').slice(1).join('/') ?? 'Automatic')}{fact('Runs', model ? (model.local ? 'On this computer' : 'In the cloud') : 'Not used yet')}
        {fact('Running jobs', String(system.running))}{fact('Microphone', voice.microphone_active ? 'On' : 'Off')}{fact('Phone access', system.remote.running ? 'On' : 'Off')}
      </dl>
    </details>
  )
}

export function App() {
  const s = useStore()
  const { online, page, go, compact, toast, settings, handle, sync, attempt, stopped, voice, activity } = s
  const state = coreState(s)
  useEffect(() => listen(handle, (up) => {
    useStore.setState(up ? { online: true } : { online: false, busy: false, approvals: [] })
    if (!up) return
    void sync().catch(() => {}).then(async () => {
      if (useStore.getState().met) return // only when the app opens, not at every reconnection
      useStore.setState({ met: true })
      if (await isOpen()) await opened()
    })
  }), [handle, sync])
  useEffect(() => {
    onWindow('opened', () => void opened())
    onWindow('closed', () => void setMic('off'))
  }, [])
  useEffect(() => {
    if (!online) return
    const timer = setInterval(() => { if (!document.hidden) api('system').then((system) => useStore.setState({ system, stopped: system.stopped }), () => {}) }, 5000)
    return () => clearInterval(timer)
  }, [online])
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape' && !useStore.getState().approvals.length) go('home') }
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  }, [go])
  const resize = (value: boolean) => attempt(async () => { await setCompact(value); useStore.setState({ compact: value, page: 'home' }) })
  const step = s.plan.findIndex((x) => x.status === 'running')
  const line = step >= 0 ? `Step ${step + 1} of ${s.plan.length}: ${s.plan[step].title}` : s.planning ? 'Making a plan' : state === 'working' && activity ? activity.action : stopped && voice.mode === 'asleep' ? 'Asleep, listening for "wake up bro"' : LABEL[state]
  const place = page in PLACES
  return (
    <div className="relative h-full overflow-hidden" data-motion={settings.motion ?? 'full'}>
      <Suspense><Scene view={compact ? 'compact' : place ? 'panel' : 'home'} /></Suspense>

      {place ? <Place key={page} id={page} /> : (
        <div className="absolute inset-0 flex flex-col pt-14">
          <p role="status" className="mx-auto max-w-[90%] truncate rounded-lg bg-[#04101bcc] px-4 py-1 text-base text-sky-200">{line}</p>
          <main className="min-h-0 flex-1"><Home /></main>
        </div>
      )}

      <header className="pointer-events-none absolute inset-x-0 top-0 z-10 flex items-center justify-between gap-3 px-4 py-2.5">
        <div className="pointer-events-auto flex items-center gap-3">
          <button className="font-display cursor-pointer text-lg font-semibold tracking-wide text-sky-100" aria-label="CY3ER CAT, home" onClick={() => go('home')}>CY3ER CAT</button>
        </div>
        <div className="flex items-center gap-2">
          {voice.microphone_active && <span className="flex items-center gap-2 text-sm text-cyan-200"><span className="live-dot" />{!compact && 'Microphone on'}</span>}
          {!compact && <Status />}
          <button className={`top-button ${settings.cat_silent ? 'text-amber-300' : ''}`} aria-pressed={!!settings.cat_silent} disabled={!online} title={settings.cat_silent ? 'Let the cat speak' : 'Mute the cat. It still listens and answers in text'}
            onClick={() => attempt(async () => useStore.setState({ settings: await api('settings', 'PATCH', { cat_silent: !settings.cat_silent }) }))}>
            {settings.cat_silent ? <VolumeX size={18} /> : <Volume2 size={18} />}<span className={compact ? 'sr-only' : ''}>{settings.cat_silent ? 'Cat muted' : 'Mute cat'}</span>
          </button>
          <button className="top-button" aria-label={compact ? 'Full window' : 'Small window'} title={compact ? 'Full window' : 'Small window'} onClick={() => resize(!compact)}><PictureInPicture2 size={18} /></button>
          {!compact && <button className="top-button" aria-label="Full screen" title="Full screen" onClick={() => attempt(async () => { await toggleFullscreen() })}><Maximize size={18} /></button>}
          <Button className="pointer-events-auto h-10 rounded-[11px]!" kind={stopped ? 'primary' : 'danger'} disabled={!online} title={stopped ? 'Let CY3ER CAT work again' : 'Stop everything now'} onClick={() => attempt(() => api(stopped ? 'system/resume' : 'system/stop', 'POST'))}>{stopped ? 'Resume' : 'STOP'}</Button>
        </div>
      </header>

      <ApprovalDialog />
      {toast && <div role={toast.error ? 'alert' : 'status'} className={`fixed top-28 left-1/2 z-30 max-w-lg -translate-x-1/2 rounded-xl border px-4 py-2.5 shadow-2xl ${toast.error ? 'border-rose-700 bg-[#3a0d17]' : 'border-sky-700 bg-[#0b2a40]'}`}>{toast.text}</div>}
    </div>
  )
}
