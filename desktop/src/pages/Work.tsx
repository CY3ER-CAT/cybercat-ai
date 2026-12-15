import { useState } from 'react'
import { api } from '../api'
import { Button, Empty, Panel, Toggle, useData, when } from '../components/ui'
import { useStore } from '../store'
import { openExternal } from '../shell'

const askAgent = (text: string) => {
  const s = useStore.getState()
  s.go('chats')
  void s.send(text)
}

export function Projects() {
  const attempt = useStore((s) => s.attempt)
  const projects = useData<any[]>('projects', [])
  const tasks = useData<any[]>('tasks', [])
  const [path, setPath] = useState('')
  const [title, setTitle] = useState('')
  const change = (job: () => Promise<unknown>, done?: string) => attempt(async () => { await job(); await Promise.all([projects.reload(), tasks.reload()]) }, done)
  return (
    <>
      <Panel title="Projects">
        <p className="dim mb-3">I can only touch folders listed here, plus my own CY3ER-Workspace folder.</p>
        <form className="mb-3 flex gap-2" onSubmit={async (e) => { e.preventDefault(); if (await change(() => api('projects', 'POST', { path }), 'Project added')) setPath('') }}>
          <input className="field flex-1" value={path} onChange={(e) => setPath(e.target.value)} placeholder="~/my-project" aria-label="Project folder" required />
          <Button type="submit" kind="primary">Add project</Button>
        </form>
        {projects.data.map((p) => (
          <div className="row flex-wrap" key={p.id}>
            <div className="min-w-0"><strong>{p.name}</strong> <span className="dim text-sm">{p.stack.join(', ')}</span><p className="dim truncate text-sm">{p.path}</p></div>
            <div className="flex items-center gap-4">
              <Toggle label="Edit without asking" checked={p.trusted} onChange={(trusted) => change(() => api(`projects/${p.id}`, 'PATCH', { trusted }))} />
              <Button onClick={() => askAgent(`Check my project "${p.name}" at ${p.path}: inspect it, look at recent git changes, run its tests if it has any, and report what needs attention.`)}>Check it</Button>
              <Button onClick={() => confirm(`Remove ${p.name} from the list? Its files stay where they are.`) && change(() => api(`projects/${p.id}`, 'DELETE'))}>Remove</Button>
            </div>
          </div>
        ))}
        {!projects.data.length && <Empty state={projects.state}>No projects yet. Add a folder to get started.</Empty>}
      </Panel>
      <Panel title="Tasks">
        <form className="mb-3 flex gap-2" onSubmit={async (e) => { e.preventDefault(); if (await change(() => api('tasks', 'POST', { title }))) setTitle('') }}>
          <input className="field flex-1" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="New task" aria-label="New task" required />
          <Button type="submit">Add task</Button>
        </form>
        {tasks.data.map((t) => (
          <div className="row" key={t.id}>
            <span className={t.status === 'done' ? 'dim line-through' : ''}>{t.title}{t.due_at && <span className="dim ml-2 text-sm">{when(t.due_at)}</span>}</span>
            <span className="flex gap-2">
              <select className="select" aria-label={`Status of ${t.title}`} value={t.status} onChange={(e) => change(() => api(`tasks/${t.id}`, 'PATCH', { status: e.target.value }))}>
                {['todo', 'doing', 'blocked', 'done'].map((s) => <option key={s}>{s}</option>)}
              </select>
              <Button onClick={() => change(() => api(`tasks/${t.id}`, 'DELETE'))}>Delete</Button>
            </span>
          </div>
        ))}
        {!tasks.data.length && <Empty state={tasks.state}>No tasks yet.</Empty>}
      </Panel>
    </>
  )
}

/** One form that hands a job to a specific agent. */
function Job({ agent, label, placeholder, button }: { agent: string; label: string; placeholder: string; button: string }) {
  const { go, attempt, open, busy } = useStore()
  const [goal, setGoal] = useState('')
  return (
    <form onSubmit={(e) => {
      e.preventDefault()
      void attempt(async () => {
        const { conversation_id } = await api('chat', 'POST', { text: goal, agent })
        await open(conversation_id)
        go('chats')
      })
    }}>
      <label className="mb-2 block" htmlFor={agent}>{label}</label>
      <textarea id={agent} className="field mb-3 w-full" rows={4} value={goal} onChange={(e) => setGoal(e.target.value)} placeholder={placeholder} required />
      <Button type="submit" kind="primary" disabled={busy}>{button}</Button>
    </form>
  )
}

export function Studio() {
  const history = useData<any[]>('automation/history', [])
  const runs = history.data.filter((h) => ['run_command', 'write_file', 'edit_file'].includes(h.tool))
  return (
    <>
      <Panel title="Start a build"><Job agent="software" label="What should I build or fix?" placeholder="Build a Django REST API for a library, with tests" button="Start building" /></Panel>
      <Panel title="Commands and edits">
        {runs.slice(0, 30).map((r) => (
          <details className="row block" key={r.id}>
            <summary className="cursor-pointer">{r.tool === 'run_command' ? r.args.command?.join(' ') : `${r.tool === 'edit_file' ? 'Edited' : 'Wrote'} ${r.args.path}`} <span className="dim text-sm">{r.status}, {(r.duration_ms / 1000).toFixed(1)}s</span></summary>
            <pre className="code mt-2 max-h-72">{r.output || 'No output'}</pre>
          </details>
        ))}
        {!runs.length && <Empty state={history.state}>Commands I run and files I change show up here with their full output.</Empty>}
      </Panel>
    </>
  )
}

export function Research() {
  const attempt = useStore((s) => s.attempt)
  const { data, state, reload } = useData<any[]>('research', [])
  return (
    <>
      <Panel title="New research"><Job agent="research" label="What should I look into?" placeholder="Compare PostgreSQL and SQLite for a small desktop app, and save a report" button="Start research" /></Panel>
      <Panel title="Saved reports">
        {data.map((d) => (
          <details className="row block" key={d.id}>
            <summary className="cursor-pointer">{d.title} <span className="dim text-sm">{when(d.created_at)}</span></summary>
            <div className="mt-2 whitespace-pre-wrap">{d.body}</div>
            <ul className="mt-3 text-sm">{d.sources.map((s: string) => <li key={s}><button className="text-left break-all text-sky-300 underline" onClick={() => openExternal(s)}>{s}</button></li>)}</ul>
            <Button className="mt-3" onClick={() => attempt(async () => { await api(`research/${d.id}`, 'DELETE'); await reload() })}>Delete report</Button>
          </details>
        ))}
        {!data.length && <Empty state={state}>Ask me to save a report and it will be kept here with its sources.</Empty>}
      </Panel>
    </>
  )
}

export function Security() {
  const { attempt } = useStore()
  const projects = useData<any[]>('projects', [])
  const findings = useData<any[]>('security/findings', [])
  const audit = useData<any>('security/audit', { integrity: { ok: true }, entries: [] })
  const [scanning, setScanning] = useState('')
  const tone: Record<string, string> = { high: 'text-rose-300', medium: 'text-amber-300', low: 'text-sky-300' }
  return (
    <>
      <Panel title="Review a project">
        <p className="dim mb-3">Checks code for risky patterns and looks up dependencies at osv.dev. Only package names and versions leave this computer.</p>
        {projects.data.map((p) => (
          <div className="row" key={p.id}><span>{p.name}</span>
            <Button disabled={!!scanning} onClick={async () => {
              setScanning(p.id)
              await attempt(async () => { await api('computer/run', 'POST', { tool: 'security_scan', args: { path: p.path } }); await findings.reload() }, 'Review finished')
              setScanning('')
            }}>{scanning === p.id ? 'Reviewing...' : 'Review'}</Button>
          </div>
        ))}
        {!projects.data.length && <Empty state={projects.state}>Add a project first.</Empty>}
      </Panel>
      <Panel title="Findings">
        {findings.data.map((f) => <div className="row" key={f.id}><div className="min-w-0"><span className={tone[f.severity]}>{f.severity}</span> {f.rule} <span className="dim text-sm break-all">{f.location}</span><p className="dim text-sm">{f.detail}</p></div></div>)}
        {!findings.data.length && <Empty state={findings.state}>No findings recorded.</Empty>}
      </Panel>
      <Panel title="Audit log" action={<span className={audit.data.integrity.ok ? 'text-sm text-cyan-300' : 'text-sm text-rose-300'}>{audit.data.integrity.ok ? 'Log intact' : `Log altered at entry ${audit.data.integrity.broken_at}`}</span>}>
        <div className="max-h-96 overflow-y-auto">
          {audit.data.entries.map((e: any) => <div className="row text-sm" key={e.seq}><span className="min-w-0 break-all">{e.event} <span className="dim">{Object.entries(e.detail).map(([k, v]) => `${k}: ${v}`).join(', ')}</span></span><span className="dim flex-none">{when(e.created_at)}</span></div>)}
        </div>
      </Panel>
    </>
  )
}

export function Agents() {
  const { data, state } = useData<any[]>('agents', [])
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {data.map((a) => (
        <Panel key={a.id} title={a.name}>
          <p>{a.description}</p>
          <details className="mt-3 text-sm"><summary className="dim cursor-pointer">{a.tools.length} tools, up to level {a.max_level}</summary><p className="dim mt-2">{a.tools.join(', ')}</p></details>
        </Panel>
      ))}
      {!data.length && <Empty state={state}>No agents.</Empty>}
    </div>
  )
}

export function History() {
  const tasks = useData<any[]>('agents/tasks', [])
  const tools = useData<any[]>('automation/history', [])
  return (
    <>
      <Panel title="Jobs">
        {tasks.data.map((t) => <details className="row block" key={t.id}><summary className="cursor-pointer">{t.goal.slice(0, 140)} <span className="dim text-sm">{t.agent}, {t.status}, {when(t.created_at)}</span></summary><p className="mt-2 whitespace-pre-wrap">{t.result || 'No result yet'}</p></details>)}
        {!tasks.data.length && <Empty state={tasks.state}>No jobs yet.</Empty>}
      </Panel>
      <Panel title="Tool use">
        {tools.data.map((t) => <div className="row text-sm" key={t.id}><span className="min-w-0 truncate">{t.tool} <span className="dim">{JSON.stringify(t.args).slice(0, 160)}</span></span><span className="dim flex-none">level {t.level}, {t.status}</span></div>)}
        {!tools.data.length && <Empty state={tools.state}>No tools used yet.</Empty>}
      </Panel>
    </>
  )
}

export function Skills() {
  const { attempt, go, send, stopped } = useStore()
  const [query, setQuery] = useState('')
  const [folder, setFolder] = useState('')
  const { data, state, reload } = useData<any>(`skills?q=${encodeURIComponent(query)}`, { total: 0, folders: [], skills: [] })
  const setFolders = (skill_folders: string[]) => attempt(async () => { await api('settings', 'PATCH', { skill_folders }); await reload() })
  return (
    <>
      <Panel title={`Skills (${data.total})`}>
        <p className="dim mb-3">Guides I can follow for specialist work. I pick the right one myself. They give advice only: your approvals still apply.</p>
        <input className="field mb-2 w-full" type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search skills" aria-label="Search skills" />
        {data.skills.map((s: any) => (
          <div className="row" key={s.name}>
            <div className="min-w-0"><strong>{s.name}</strong><p className="dim line-clamp-2 text-sm">{s.description}</p></div>
            <Button disabled={stopped} onClick={() => { go('chats'); void send(`Read the skill "${s.name}" and tell me in a few sentences what you can do for me with it.`) }}>Ask</Button>
          </div>
        ))}
        {!data.skills.length && <Empty state={state}>{query ? 'No skill matches that.' : 'No skills found. Add a folder that contains them.'}</Empty>}
      </Panel>
      <Panel title="Skill folders">
        <p className="dim mb-3">Add only folders you trust. Skills can be folders with a SKILL.md file, or OpenJarvis recipes.</p>
        {data.folders.map((f: string) => <div className="row" key={f}><span className="break-all">{f}</span><Button onClick={() => setFolders(data.folders.filter((x: string) => x !== f))}>Remove</Button></div>)}
        <form className="mt-3 flex gap-2" onSubmit={async (e) => { e.preventDefault(); if (await setFolders([...data.folders, folder])) setFolder('') }}>
          <input className="field flex-1" value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="~/my-skills" aria-label="Skill folder" required /><Button type="submit">Add folder</Button>
        </form>
      </Panel>
    </>
  )
}
