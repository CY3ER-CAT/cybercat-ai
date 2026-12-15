import { Brain, Check, Hammer, MessageSquare, Mic, Monitor, Settings } from 'lucide-react'
import { type ComponentType, useState } from 'react'
import { api } from '../api'
import { Button, Panel, useData } from '../components/ui'
import { type Mode, MODES, useStore } from '../store'
import { Transcript } from './Chat'

type Entry = [page: string, title: string, hint: string, icon: ComponentType<{ size?: number }>]
const LEFT: Entry[] = [
  ['chats', 'Chats', 'Pick up where we left', MessageSquare],
  ['build', 'Build', 'Projects and research', Hammer],
  ['computer', 'My computer', 'Apps and phone access', Monitor],
]
const RIGHT: Entry[] = [
  ['voice', 'Voice', 'Talk hands-free', Mic],
  ['memory', 'Memory', 'What I know about you', Brain],
  ['settings', 'Settings', 'Models and security', Settings],
]
const IDEAS = ['How is my computer doing?', 'Build me a small website', 'Remind me to drink water in 30 minutes', 'வணக்கம்! இன்று என்ன செய்யலாம்?']

function Cards({ side, entries }: { side: 'left' | 'right'; entries: Entry[] }) {
  const go = useStore((s) => s.go)
  return (
    <div className="stage flex flex-col gap-5">
      {entries.map(([page, title, hint, Icon]) => (
        <button key={page} className={`card3d card3d-${side}`} onClick={() => go(page)}>
          <span className="card3d-icon"><Icon size={22} /></span>
          <span><span className="font-display block text-lg leading-tight font-semibold">{title}</span><span className="dim text-sm">{hint}</span></span>
        </button>
      ))}
    </div>
  )
}

/** First-run checklist. Each step shows its real state and one button that fixes it. */
function Setup() {
  const { attempt, settings, voice } = useStore()
  const models = useData<any[]>('models', [])
  const permissions = useData<any>('computer/permissions', {})
  const [busy, setBusy] = useState('')
  const ready = models.data.some((m) => m.enabled && !m.name.includes('embed'))
  const control = !Object.values(permissions.data).includes(false)
  if (settings.onboarded !== null || models.state !== 'ready') return null
  const run = async (name: string, job: () => Promise<unknown>) => { setBusy(name); await attempt(job); setBusy('') }
  const steps = [
    { name: 'brain', title: 'AI brain', done: ready, hint: ready ? 'Ready on this computer' : 'Needs the free Ollama app with a model', label: 'Connect',
      job: async () => {
        if (!(await api('providers/ollama/test', 'POST').catch(() => null))?.models) {
          await api('computer/run', 'POST', { tool: 'open_app', args: { name: 'Ollama' } })
          await new Promise((r) => setTimeout(r, 4000))
          const { models: count } = await api('providers/ollama/test', 'POST')
          if (!count) throw new Error('Ollama is open but has no model. In Terminal, run: ollama pull qwen3.5:9b')
        }
        await models.reload()
      } },
    { name: 'voice', title: 'Voice', done: voice.mode !== 'off', hint: 'Optional. The first use downloads 480 MB', label: 'Turn on', job: async () => useStore.setState({ voice: await api('voice', 'POST', { mode: 'conversation' }) }) },
    { name: 'control', title: 'Computer control', done: permissions.state === 'ready' && control, hint: 'Optional. Lets me click and type after you approve', label: 'Allow', job: async () => { await api('computer/permissions', 'POST'); await permissions.reload() } },
  ]
  return (
    <div className="setup pointer-events-auto mx-auto w-full max-w-xl">
      <Panel title="Hi Chief! Let's get you set up" action={<Button kind={ready ? 'primary' : 'normal'} onClick={() => attempt(async () => useStore.setState({ settings: await api('settings', 'PATCH', { onboarded: true }) }))}>{ready ? 'Start' : 'Skip'}</Button>}>
        {steps.map((s) => (
          <div className="row" key={s.name}>
            <div><strong>{s.title}</strong><p className="dim text-sm">{s.hint}</p></div>
            {s.done ? <span className="flex items-center gap-1 text-cyan-300"><Check size={18} />Ready</span> : <Button disabled={!!busy} onClick={() => run(s.name, s.job)}>{busy === s.name ? 'Working...' : s.label}</Button>}
          </div>
        ))}
      </Panel>
    </div>
  )
}

export function ModeSwitch() {
  const { settings, attempt, online } = useStore()
  const active = settings.mode ?? 'normal'
  return (
    <div role="radiogroup" aria-label="Cat mode" className="modes">
      {(Object.keys(MODES) as Mode[]).map((mode) => (
        <button key={mode} role="radio" aria-checked={mode === active} disabled={!online} style={{ '--mode': MODES[mode] } as React.CSSProperties}
          onClick={() => attempt(() => api('settings/mode', 'POST', { mode }))}><span />{mode[0].toUpperCase() + mode.slice(1)}</button>
      ))}
    </div>
  )
}

export function Home() {
  const { messages, stream, busy, send, settings, online } = useStore()
  const talking = messages.length > 0 || !!stream || busy
  const setup = online && settings.onboarded === null
  return (
    <div className="pointer-events-none flex h-full min-h-0 flex-col justify-end">
      {talking ? (
        <div className="mx-auto flex max-h-[46%] min-h-0 w-full max-w-4xl flex-col"><Transcript /></div>
      ) : (
        <>
          <nav aria-label="Main" className="hidden min-h-0 flex-1 items-center justify-between px-[3vw] lg:flex"><Cards side="left" entries={LEFT} /><Cards side="right" entries={RIGHT} /></nav>
          <nav aria-label="Main" className="flex flex-wrap justify-center gap-2 px-4 pb-4 lg:hidden">{[...LEFT, ...RIGHT].map(([page, title]) => <button key={page} className="suggest" onClick={() => useStore.getState().go(page)}>{title}</button>)}</nav>
          {setup ? <div className="px-4 pb-4"><Setup /></div> : (
            <div className="flex flex-wrap justify-center gap-2 px-4 pb-5">{IDEAS.map((t) => <button key={t} className="suggest" disabled={!online} onClick={() => send(t)}>{t}</button>)}</div>
          )}
        </>
      )}
    </div>
  )
}
