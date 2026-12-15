import { Trash2 } from 'lucide-react'
import { useEffect, useRef } from 'react'
import Markdown from 'react-markdown'
import { api } from '../api'
import { Composer } from '../components/Composer'
import { Button, Empty, Panel, useData, when } from '../components/ui'
import { openExternal } from '../shell'
import { type PlanStep, useStore } from '../store'

function Text({ children }: { children: string }) {
  return (
    <div className="prose-chat">
      {/* Images are blocked: loading one from a reply could leak data to its host. */}
      <Markdown disallowedElements={['img']} components={{
        a: ({ href, children }) => <a href={href} onClick={(e) => { e.preventDefault(); if (href) void openExternal(href) }}>{children}</a>,
      }}>{children}</Markdown>
    </div>
  )
}

const MARK = { waiting: '○', running: '◉', done: '✓', blocked: '!', skipped: '–' }
const WORDS = { waiting: 'Waiting', running: 'Working', done: 'Done', blocked: 'Blocked', skipped: 'Skipped' }

export function PlanList({ steps }: { steps: PlanStep[] }) {
  return (
    <ol className="plan" aria-label="Plan">
      {steps.map((s, i) => (
        <li key={i} data-status={s.status}>
          <span className="plan-mark" aria-hidden>{MARK[s.status]}</span>
          <span className="min-w-0"><span className="block">{s.title}</span><span className="dim block truncate text-sm">{WORDS[s.status]}{s.skill && `, using ${s.skill}`}</span></span>
        </li>
      ))}
    </ol>
  )
}

export function Transcript() {
  const { messages, stream, busy, activity, plan, planning } = useStore()
  const end = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)
  useEffect(() => { if (pinned.current) end.current?.scrollIntoView?.({ block: 'end' }) }, [messages, stream, activity])
  return (
    <div className="transcript min-h-0 flex-1 overflow-y-auto px-5 py-6" onScroll={(e) => {
      const box = e.currentTarget
      pinned.current = box.scrollHeight - box.scrollTop - box.clientHeight < 80
    }}>
      <div className="mx-auto flex max-w-3xl flex-col gap-5">
        {messages.map((m) => (
          <article key={m.id} aria-label={m.role === 'user' ? 'You' : 'CY3ER CAT'}
            className={m.role === 'user' ? 'ml-auto max-w-[80%] rounded-xl bg-[#0d4a78e6] px-4 py-2.5 whitespace-pre-wrap wrap-anywhere' : m.meta.error ? 'bubble text-rose-300' : 'bubble'}>
            {m.meta.plan?.length > 0 && <div className="mb-3"><PlanList steps={m.meta.plan} /></div>}
            {m.role === 'user' ? m.content : <Text>{m.content}</Text>}
          </article>
        ))}
        {plan.length > 0 && <div className="bubble w-full"><PlanList steps={plan} /></div>}
        {stream && <article aria-label="CY3ER CAT" className="bubble"><Text>{stream}</Text></article>}
        {busy && <p className="dim flex items-center gap-2 text-sm"><span className="live-dot" />{activity?.action ?? (planning ? 'Making a plan' : 'Thinking')}</p>}
        <div ref={end} />
      </div>
    </div>
  )
}

export function ChatHistory({ onOpen }: { onOpen?: () => void }) {
  const { conversation, open, attempt, tick } = useStore()
  const { data, state, reload } = useData<any[]>('chat', [])
  useEffect(() => { void reload() }, [conversation, tick, reload])
  const show = (id: string | null) => attempt(async () => { await open(id); onOpen?.() })
  return (
    <Panel title="Your conversations" action={<Button kind="primary" onClick={() => show(null)}>New chat</Button>}>
      {data.map((c) => (
        <div key={c.id} className="row">
          <button className="min-w-0 flex-1 truncate py-1 text-left hover:text-sky-200" onClick={() => show(c.id)}>{c.title} <span className="dim ml-2 text-sm">{when(c.created_at)}</span></button>
          <button className="dim p-2 hover:text-rose-300" aria-label={`Delete ${c.title}`} onClick={() => confirm(`Delete "${c.title}"?`) && attempt(async () => {
            await api(`chat/${c.id}`, 'DELETE')
            if (c.id === conversation) await open(null)
            await reload()
          })}><Trash2 size={16} /></button>
        </div>
      ))}
      {!data.length && <Empty state={state}>No conversations yet.</Empty>}
    </Panel>
  )
}

const IDEAS = ['How is my computer doing?', 'Build me a small website', 'Remind me to drink water in 30 minutes', 'வணக்கம்! இன்று என்ன செய்யலாம்?']

export function ChatRoom() {
  const { messages, stream, busy, send, online } = useStore()
  return (
    <div className="flex h-full min-h-0 flex-col">
      {messages.length || stream || busy ? <Transcript /> : (
        <div className="grid min-h-0 flex-1 place-content-center gap-5 p-6 text-center">
          <h2 className="text-2xl font-semibold">What are we creating today, Chief?</h2>
          <div className="flex flex-wrap justify-center gap-2">{IDEAS.map((t) => <button key={t} className="suggest" disabled={!online} onClick={() => send(t)}>{t}</button>)}</div>
        </div>
      )}
      <div className="p-4"><Composer /></div>
    </div>
  )
}
