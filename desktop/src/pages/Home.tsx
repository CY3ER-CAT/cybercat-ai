import { Brain, Check, Hammer, MessageSquare, Mic, Monitor, Settings } from 'lucide-react'
import { type ComponentType, useState } from 'react'
import { api } from '../api'
import { setMic, stopReply } from '../components/Composer'
import { Button, Panel, useData } from '../components/ui'
import { useStore } from '../store'

type Entry = [page: string, title: string, hint: string, icon: ComponentType<{ size?: number }>]
const LEFT: Entry[] = [
  ['chats', 'Chat', 'Type to me and see replies', MessageSquare],
  ['build', 'Build', 'Projects and research', Hammer],
  ['computer', 'My computer', 'Apps and phone access', Monitor],
]
const RIGHT: Entry[] = [
  ['voice', 'Voice', 'Talk hands-free', Mic],
  ['memory', 'Memory', 'What I know about you', Brain],
  ['settings', 'Settings', 'Models and security', Settings],
]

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
          if (!count) throw new Error('Ollama is open but has no model. In Terminal, run: ollama pull qwen3.5:2b')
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

/** With its voice off, the cat's latest answer is shown here instead. */
function Caption() {
  const text = useStore((s) => s.stream || s.messages.filter((m) => m.role === 'assistant').at(-1)?.content)
  const silent = useStore((s) => s.settings.cat_silent)
  if (!silent || !text) return null
  return <p aria-label="Answer" aria-live="polite" className="max-h-40 w-full max-w-2xl overflow-y-auto rounded-xl bg-[#04101be6] px-4 py-3 text-center whitespace-pre-wrap text-sky-100">{text.replace(/<\/?face[^>]*>|[*_`#]/g, '')}</p>
}

/** Only the cat and its places. Conversations live behind Chat. */
export function Home() {
  const { busy, voice, settings, online, compact, go, stopped, micStarting } = useStore()
  const setup = online && settings.onboarded === null && !compact
  const places = [...LEFT, ...RIGHT]
  return (
    <div className="pointer-events-none flex h-full min-h-0 flex-col justify-end">
      {!compact && <nav aria-label="Main" className="hidden min-h-0 flex-1 items-center justify-between px-[3vw] lg:flex"><Cards side="left" entries={LEFT} /><Cards side="right" entries={RIGHT} /></nav>}
      {setup && <div className="px-4 pb-4"><Setup /></div>}
      <nav aria-label="Places" className={`flex flex-wrap justify-center gap-2 px-4 pb-4 ${compact ? '' : 'lg:hidden'}`}>{(compact ? places.slice(0, 1) : places).map(([page, title]) => <button key={page} className="suggest" onClick={() => go(page)}>{title}</button>)}</nav>
      <div className="pointer-events-auto flex flex-col items-center gap-3 px-4 pb-6">
        <Caption />
        {micStarting ? <p className="dim text-sm">Starting microphone...</p>
          : stopped ? <p className="dim text-sm">{voice.mode === 'asleep' ? 'Say "wake up bro" or "awake me bro"' : 'Press Resume to wake me'}</p>
          : busy || voice.speaking ? <button className="suggest" onClick={stopReply}>Stop talking</button>
          : online && voice.mode === 'off' ? <button className="suggest" onClick={() => setMic('conversation')}>Turn microphone on</button>
          : <p className="dim text-sm">{!online ? 'Waking up' : voice.mode === 'wake' ? 'Say "Hey Cyber Cat"' : "I'm listening, Chief"}</p>}
      </div>
    </div>
  )
}
