import { Plus, Trash2 } from 'lucide-react'
import { useEffect, useRef } from 'react'
import Markdown from 'react-markdown'
import { api } from '../api'
import { Button, Empty, useData } from '../components/ui'
import { openExternal } from '../shell'
import { useStore } from '../store'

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

export function Transcript() {
  const { messages, stream, busy, activity } = useStore()
  const end = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)
  useEffect(() => { if (pinned.current) end.current?.scrollIntoView?.({ block: 'end' }) }, [messages, stream, activity])
  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4" onScroll={(e) => {
      const box = e.currentTarget
      pinned.current = box.scrollHeight - box.scrollTop - box.clientHeight < 80
    }}>
      <div className="mx-auto flex max-w-3xl flex-col gap-5">
        {messages.map((m) => (
          <article key={m.id} aria-label={m.role === 'user' ? 'You' : 'CY3ER CAT'}
            className={m.role === 'user' ? 'ml-auto max-w-[80%] rounded-xl bg-[#0d3a5c] px-4 py-2.5 whitespace-pre-wrap wrap-anywhere' : m.meta.error ? 'text-rose-300' : ''}>
            {m.role === 'user' ? m.content : <Text>{m.content}</Text>}
          </article>
        ))}
        {stream && <article aria-label="CY3ER CAT"><Text>{stream}</Text></article>}
        {busy && <p className="dim flex items-center gap-2 text-sm"><span className="live-dot" />{activity?.action ?? 'Thinking'}</p>}
        <div ref={end} />
      </div>
    </div>
  )
}

export function Chat() {
  const { conversation, open, attempt, messages, tick } = useStore()
  const { data, state, reload } = useData<any[]>('chat', [])
  useEffect(() => { void reload() }, [conversation, tick, reload])
  return (
    <div className="flex h-full min-h-0">
      <aside className="hidden w-56 flex-none flex-col border-r border-line p-3 lg:flex">
        <Button onClick={() => open(null)} className="mb-3 flex items-center justify-center gap-2"><Plus size={16} />New chat</Button>
        <ul className="min-h-0 flex-1 overflow-y-auto">
          {data.map((c) => (
            <li key={c.id} className="group flex items-center">
              <button className={`min-w-0 flex-1 truncate rounded px-2 py-1.5 text-left text-sm hover:bg-[#0f2436] ${c.id === conversation ? 'bg-[#12304a]' : ''}`} onClick={() => attempt(() => open(c.id))}>{c.title}</button>
              <button className="dim p-1.5 opacity-0 group-hover:opacity-100 focus:opacity-100" aria-label={`Delete ${c.title}`} onClick={() => confirm(`Delete "${c.title}"?`) && attempt(async () => {
                await api(`chat/${c.id}`, 'DELETE')
                if (c.id === conversation) await open(null)
                await reload()
              })}><Trash2 size={14} /></button>
            </li>
          ))}
        </ul>
        {!data.length && <Empty state={state}>No conversations yet.</Empty>}
      </aside>
      {messages.length ? <Transcript /> : <div className="grid flex-1 place-items-center p-6 text-center"><div><h1 className="text-2xl font-semibold">What are we creating today, Chief?</h1><p className="dim mt-2">Ask a question, or give me a job. I'll ask before anything risky.</p></div></div>}
    </div>
  )
}
