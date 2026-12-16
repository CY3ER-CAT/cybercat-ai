import { useState } from 'react'
import { api } from '../api'
import { Button, Empty, Panel, Toggle, useData, when } from '../components/ui'
import { appPath } from '../shell'
import { useStore } from '../store'

const save = (changes: Record<string, unknown>) =>
  useStore.getState().attempt(async () => useStore.setState({ settings: await api('settings', 'PATCH', changes) }))

export function Voice() {
  const { voice, settings, attempt, conversation } = useStore()
  const { data } = useData<any>('voice', { microphones: [], voices: [] })
  const mode = (next: string) => attempt(async () => useStore.setState({ voice: await api('voice', 'POST', { mode: next, conversation_id: conversation }) }))
  const voices = (language: string) => [...new Map<string, any>(data.voices.filter((v: any) => v.language.startsWith(language)).map((v: any) => [v.name, v])).values()].map((v) => <option key={v.name} value={v.name}>{v.label}</option>)
  return (
    <>
      <Panel>
        <div className="mt-3 flex flex-wrap justify-center gap-2">
          {voice.mode === 'off' ? (
            <><Button kind="primary" onClick={() => mode('conversation')}>Start talking</Button><Button onClick={() => mode('wake')}>Wait for "Hey Cyber Cat"</Button></>
          ) : (
            <><Button onClick={() => attempt(async () => useStore.setState({ voice: await api('voice/mute', 'POST', { muted: !voice.muted }) }))}>{voice.muted ? 'Unmute' : 'Mute'}</Button><Button kind="danger" onClick={() => mode('off')}>Turn microphone off</Button></>
          )}
        </div>
        <p className="dim mt-3 text-center text-sm">Speech is recognised on this computer. Audio is never saved, and speech without the wake phrase is discarded.</p>
        {data.error && <p className="mt-2 text-center text-rose-300">{data.error}</p>}
      </Panel>
      <Panel title="Voice settings">
        <div className="grid gap-4 sm:grid-cols-2">
          <label>English voice<select className="select mt-1 block w-full" value={settings.voice_en ?? 'af_heart'} onChange={(e) => save({ voice_en: e.target.value })}>{voices('en')}</select></label>
          <label>Tamil voice<select className="select mt-1 block w-full" value={settings.voice_ta ?? 'ta_0'} onChange={(e) => save({ voice_ta: e.target.value })}>{voices('ta')}</select></label>
          <label>Spoken language<select className="select mt-1 block w-full" value={settings.voice_language ?? 'auto'} onChange={(e) => save({ voice_language: e.target.value })}><option value="auto">Detect English or Tamil</option><option value="en">English</option><option value="ta">Tamil</option></select></label>
          <label>Microphone<select className="select mt-1 block w-full" value={settings.microphone ?? ''} onChange={(e) => save({ microphone: e.target.value === '' ? null : Number(e.target.value) })}><option value="">System default</option>{data.microphones.map((m: any) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
          <label>Speed<input type="range" className="mt-1 block w-full" min={90} max={320} step={5} defaultValue={settings.voice_rate ?? 185} onPointerUp={(e) => save({ voice_rate: Number(e.currentTarget.value) })} onKeyUp={(e) => save({ voice_rate: Number(e.currentTarget.value) })} /></label>
          <label>Volume<input type="range" className="mt-1 block w-full" min={0} max={1} step={0.05} defaultValue={settings.voice_volume ?? 1} onPointerUp={(e) => save({ voice_volume: Number(e.currentTarget.value) })} onKeyUp={(e) => save({ voice_volume: Number(e.currentTarget.value) })} /></label>
        </div>
        <Toggle label='Always listen for "wake up bro" while asleep' hint="Keeps the microphone on during sleep. Anything else it hears is thrown away." checked={!!settings.wake_by_voice} onChange={(wake_by_voice) => save({ wake_by_voice })} />
        <Toggle label="Greet me when I open the app" checked={settings.greeting ?? true} onChange={(greeting) => save({ greeting })} />
        <Toggle label="Let me interrupt by talking" hint="Use headphones, or I may hear my own voice." checked={!!settings.barge_in} onChange={(barge_in) => save({ barge_in })} />
        <div className="mt-2 flex gap-2">
          <Button onClick={() => attempt(() => api('voice/speak', 'POST', { text: "Hey Chief! I'm right here. What are we creating today?" }))}>Test English</Button>
          <Button onClick={() => attempt(() => api('voice/speak', 'POST', { text: 'வணக்கம்! இன்று என்ன செய்யலாம்?' }))}>Test Tamil</Button>
        </div>
      </Panel>
    </>
  )
}

export function Computer() {
  const { attempt } = useStore()
  const permissions = useData<any>('computer/permissions', {})
  const [output, setOutput] = useState('')
  const [app, setApp] = useState('')
  const run = (tool: string, args = {}) => attempt(async () => {
    setOutput('Working...')
    try {
      const { output } = await api('computer/run', 'POST', { tool, args })
      try { setOutput(JSON.stringify(JSON.parse(output), null, 2)) } catch { setOutput(output) }
    } catch (error) { setOutput(''); throw error }
  })
  const missing = Object.entries(permissions.data).filter(([, v]) => v === false).map(([k]) => k.replace('_', ' '))
  return (
    <>
      <Panel title="System permissions">
        {permissions.data.unsupported ? <p>{permissions.data.unsupported}</p> : missing.length ? (
          <><p>Not granted yet: {missing.join(', ')}. I need these to see windows and use the mouse and keyboard.</p><Button kind="primary" className="mt-3" onClick={() => attempt(async () => { await api('computer/permissions', 'POST'); await permissions.reload() })}>Ask the system</Button></>
        ) : <p className="dim">{permissions.state === 'ready' ? 'Accessibility and screen recording are granted.' : 'Checking...'}</p>}
      </Panel>
      <Panel title="Try it">
        <form className="mb-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); void run('open_app', { name: app }) }}>
          <input className="field flex-1" value={app} onChange={(e) => setApp(e.target.value)} placeholder="Application name" aria-label="Application name" required /><Button type="submit">Open</Button>
        </form>
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => run('list_windows')}>List windows</Button><Button onClick={() => run('list_processes')}>List processes</Button>
          <Button onClick={() => run('read_window')}>Read front window</Button><Button onClick={() => run('read_screen')}>Read the screen</Button>
        </div>
        {output && <pre className="code mt-3 max-h-96">{output}</pre>}
        <p className="dim mt-3 text-sm">Clicks, typing and shortcuts always ask you first. For multi-step jobs, just tell me in chat.</p>
      </Panel>
    </>
  )
}

export function Remote() {
  const { attempt, settings } = useStore()
  const remote = useData<any>('remote', { running: false, addresses: [] })
  const devices = useData<any[]>('devices', [])
  const [address, setAddress] = useState('')
  const [code, setCode] = useState('')
  const [levels, setLevels] = useState<Record<string, number>>({})
  const chosen = address || remote.data.addresses[0]?.address
  return (
    <>
      <Panel title="Remote access" action={remote.data.running
        ? <Button kind="danger" onClick={() => attempt(async () => { await api('remote', 'POST', { enabled: false }); setCode(''); await remote.reload() })}>Turn off</Button>
        : <Button kind="primary" disabled={!chosen} onClick={() => attempt(async () => { await api('remote', 'POST', { enabled: true, address: chosen }); await remote.reload() })}>Turn on</Button>}>
        {remote.data.running ? (
          <>
            <p>On your phone, open <strong className="select-all">{remote.data.url}</strong>, including the https part.</p>
            <p className="dim mt-1 text-sm">Page does not load? This Wi-Fi is probably blocking it. Connect this computer to your phone's hotspot, then turn remote access off and on again.</p>
            <p className="dim mt-2 text-sm">The browser will warn about the certificate because this computer made it. Compare its SHA-256 fingerprint before continuing:</p>
            <code className="mt-1 block text-xs break-all">{remote.data.fingerprint}</code>
            <div className="mt-4 flex items-center gap-4"><Button onClick={() => attempt(async () => setCode((await api('remote/pairing', 'POST')).code))}>Create pairing code</Button>{code && <span><strong className="font-mono text-2xl tracking-widest">{code}</strong> <span className="dim text-sm">valid for 5 minutes, one use</span></span>}</div>
          </>
        ) : (
          <>
            <p className="dim mb-3">Off. Your phone and computer must be on the same network. College, hostel and public Wi-Fi usually block this, so there, turn on your phone's hotspot and connect this computer to it. Telegram under Apps is another way.</p>
            <label>Listen on <select className="select" value={chosen} onChange={(e) => setAddress(e.target.value)}>{remote.data.addresses.map((a: any) => <option key={a.address} value={a.address}>{a.address} ({a.kind})</option>)}</select></label>
          </>
        )}
        <div className="mt-3"><Toggle label="Allow remote screenshots" hint="Approved devices at level 2 or above can view your screen." checked={!!settings.remote_screenshots} onChange={(remote_screenshots) => save({ remote_screenshots })} /></div>
      </Panel>
      <Panel title="Devices">
        {devices.data.map((d) => (
          <div className="row flex-wrap" key={d.id}>
            <div><strong>{d.name}</strong> <span className="dim text-sm">{d.os} {d.status}</span><p className="dim text-sm">Last seen: {when(d.last_seen_at)}. Level {d.max_level}. Active sessions: {d.active_sessions}</p></div>
            {d.status !== 'revoked' && <div className="flex gap-2">
              {d.status === 'pending' && <>
                <select className="select" aria-label="Permission level" value={levels[d.id] ?? 1} onChange={(e) => setLevels({ ...levels, [d.id]: Number(e.target.value) })}><option value={1}>1: Read only</option><option value={2}>2: Safe actions</option><option value={3}>3: Change projects</option><option value={4}>4: External actions</option></select>
                <Button kind="primary" onClick={() => attempt(async () => { await api(`devices/${d.id}/approve`, 'POST', { max_level: levels[d.id] ?? 1 }); await devices.reload() })}>Approve</Button>
              </>}
              <Button kind="danger" onClick={() => attempt(async () => { await api(`devices/${d.id}`, 'DELETE'); await devices.reload() })}>Revoke</Button>
            </div>}
          </div>
        ))}
        {!devices.data.length && <Empty state={devices.state}>No devices paired.</Empty>}
      </Panel>
    </>
  )
}

export function Automation() {
  const { system, attempt, sync, stopped, voice } = useStore()
  return (
    <>
      <Panel title="Background service">
        <Toggle label="Start when I log in" hint="Opens quietly in the menu bar or tray." checked={!!system?.service.start_at_login}
          onChange={(enabled) => attempt(async () => { await api('system/startup', 'POST', { enabled, app_path: enabled ? await appPath() : '' }); await sync() })} />
        <Toggle label='Listen for "Hey Cyber Cat"' hint="Keeps the microphone on while enabled." checked={voice.mode === 'wake'}
          onChange={(on) => attempt(async () => useStore.setState({ voice: await api('voice', 'POST', { mode: on ? 'wake' : 'off' }) }))} />
        <Toggle label="Sleep" hint="Turns off the microphone, chat and every tool until you press Resume." checked={stopped} onChange={(on) => attempt(() => api(on ? 'system/stop' : 'system/resume', 'POST'))} />
        <p className="dim mt-2 text-sm">Closing the window keeps me running in the menu bar or tray. Choose Quit there to shut down fully.</p>
      </Panel>
      <Panel title="When I ask first">
        <ul className="flex flex-col gap-1.5"><li>Level 1 and 2, reading and safe actions: run right away.</li><li>Level 3, changing files: runs right away only in my workspace and projects you marked "Edit without asking".</li><li>Level 4, anything that reaches other people or accounts: always asks.</li><li>Level 5, deleting or system changes: always asks, and only at this computer.</li><li>Clicks and typing: always ask.</li></ul>
      </Panel>
    </>
  )
}

export function Memory() {
  const { attempt, settings: _ } = useStore()
  const { data, state, reload } = useData<any[]>('memory', [])
  const [content, setContent] = useState('')
  const [category, setCategory] = useState('personal')
  const [editing, setEditing] = useState<any>(null)
  const change = (job: () => Promise<unknown>) => attempt(async () => { await job(); await reload() })
  const download = () => attempt(async () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(await api('memory/export'), null, 2)], { type: 'application/json' }))
    Object.assign(document.createElement('a'), { href: url, download: 'cy3er-cat-memory.json' }).click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  })
  return (
    <Panel title="What I remember" action={<Button onClick={download} disabled={!data.length}>Export</Button>}>
      <form className="mb-4 flex flex-wrap gap-2" onSubmit={async (e) => { e.preventDefault(); if (await change(() => api('memory', 'POST', { content, category }))) setContent('') }}>
        <input className="field flex-1" value={content} onChange={(e) => setContent(e.target.value)} placeholder="I prefer Django for backends" aria-label="New memory" required />
        <select className="select" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">{['personal', 'project', 'conversation', 'technical'].map((c) => <option key={c}>{c}</option>)}</select>
        <Button type="submit" kind="primary">Remember</Button>
      </form>
      {data.map((m) => (
        <div className="row" key={m.id}>
          {editing?.id === m.id ? (
            <form className="flex flex-1 gap-2" onSubmit={async (e) => { e.preventDefault(); if (await change(() => api(`memory/${m.id}`, 'PUT', { content: editing.content, category: m.category, project_id: m.project_id }))) setEditing(null) }}>
              <input className="field flex-1" autoFocus value={editing.content} aria-label="Edit memory" onChange={(e) => setEditing({ ...editing, content: e.target.value })} /><Button type="submit">Save</Button><Button onClick={() => setEditing(null)}>Cancel</Button>
            </form>
          ) : (
            <><span className="min-w-0 wrap-anywhere">{m.content} <span className="dim text-sm">{m.category}{m.source === 'observed' && ', learned'}</span></span><span className="flex flex-none gap-2"><Button onClick={() => setEditing(m)}>Edit</Button><Button onClick={() => change(() => api(`memory/${m.id}`, 'DELETE'))}>Forget</Button></span></>
          )}
        </div>
      ))}
      {!data.length && <Empty state={state}>Nothing yet. Tell me "remember that..." and it will show up here.</Empty>}
    </Panel>
  )
}

const ROLES: [string, string][] = [['fast', 'Conversation'], ['coding', 'Programming'], ['reasoning', 'Planning'], ['research', 'Research'], ['voice', 'Voice'], ['tamil', 'Tamil'], ['vision', 'Images']]

function Brain() {
  const { attempt, settings } = useStore()
  const { data, state, reload } = useData<any>('brain', { brain: 'local', claude: { signed_in: false, plan: null } })
  const [busy, setBusy] = useState(false)
  const used = useStore((s) => s.claudeUsed)
  const choose = async (brain: string) => { setBusy(true); await attempt(async () => { await api('brain', 'POST', { brain }); await reload() }); setBusy(false) }
  const claude = data.brain === 'claude'
  return (
    <Panel title="My brain">
      <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="AI brain">
        <Button role="radio" aria-checked={claude} kind={claude ? 'primary' : 'normal'} disabled={busy || state !== 'ready'} onClick={() => choose('claude')}>Claude{data.claude.plan ? ` (${data.claude.plan})` : ''}</Button>
        <Button role="radio" aria-checked={!claude} kind={claude ? 'normal' : 'primary'} disabled={busy || state !== 'ready'} onClick={() => choose('local')}>On this computer</Button>
      </div>
      <p className="dim mt-3 text-sm">{claude
        ? 'Every question goes to Claude through Claude Code on this computer, using your own sign-in and your plan\'s limits. What I read for a job, such as files, is sent to Claude too.'
        : data.claude.signed_in ? 'Questions are answered by the local model. Claude Code is signed in and ready if you want it.' : 'To use Claude, install Claude Code and run "claude auth login" in Terminal.'}</p>
      {claude && <label className="mt-3 block">Model<select className="select ml-3" value={settings.claude_model ?? 'sonnet'} onChange={(e) => save({ claude_model: e.target.value })}><option value="sonnet">Sonnet (recommended)</option><option value="opus">Opus (strongest, uses your limit faster)</option><option value="haiku">Haiku (fastest)</option></select></label>}
      {claude && used !== null && <p className="dim mt-3 text-sm">{Math.round(used * 100)}% of your current 5-hour Claude limit is used.</p>}
    </Panel>
  )
}

export function Settings() {
  const { attempt, settings } = useStore()
  const providers = useData<any[]>('providers', [])
  const models = useData<any[]>('models', [])
  const usage = useData<any[]>('models/usage', [])
  const [keys, setKeys] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState('')
  const change = (job: () => Promise<unknown>, done?: string) => attempt(async () => { await job(); await Promise.all([providers.reload(), models.reload()]) }, done)
  const routes = settings.routes ?? {}
  const usable = models.data.filter((m) => m.enabled && !m.name.includes('embed'))
  return (
    <>
      <Brain />
      <Panel title="AI providers">
        <Toggle label="Allow cloud models" hint="When off, every conversation stays on this computer." checked={!!settings.allow_cloud} onChange={(allow_cloud) => save({ allow_cloud })} />
        {providers.data.map((p) => (
          <div className="row flex-wrap" key={p.id}>
            <div><strong>{({ ollama: 'Ollama', openai: 'OpenAI', gemini: 'Google Gemini', anthropic: 'Anthropic' } as Record<string, string>)[p.name] ?? p.name}</strong> <span className="dim text-sm">{p.local ? 'On this computer' : p.has_key ? 'Key saved' : 'No key'}</span></div>
            <div className="flex flex-wrap items-center gap-2">
              {!p.local && <form className="flex gap-2" onSubmit={async (e) => { e.preventDefault(); if (await change(() => api(`providers/${p.name}`, 'PATCH', { api_key: keys[p.name], enabled: true }), 'Key saved in your system credential store')) setKeys({ ...keys, [p.name]: '' }) }}>
                <input className="field" type="password" autoComplete="off" placeholder={p.has_key ? 'Replace key' : 'API key'} aria-label={`${p.name} API key`} value={keys[p.name] ?? ''} onChange={(e) => setKeys({ ...keys, [p.name]: e.target.value })} required minLength={8} /><Button type="submit">Save key</Button>
              </form>}
              {p.has_key && <Button onClick={() => change(() => api(`providers/${p.name}/key`, 'DELETE'))}>Remove key</Button>}
              <Button disabled={!!busy || (!p.local && !p.has_key)} onClick={async () => { setBusy(p.name); await change(() => api(`providers/${p.name}/test`, 'POST'), `${p.name} is connected`); setBusy('') }}>{busy === p.name ? 'Testing...' : 'Test'}</Button>
            </div>
          </div>
        ))}
      </Panel>
      <Panel title="Model for each kind of work">
        <p className="dim mb-3">Anything you describe as private always uses a local model.</p>
        <div className="grid gap-3 sm:grid-cols-2">
          {ROLES.map(([role, label]) => (
            <label key={role}>{label}<select className="select mt-1 block w-full" value={routes[role] ?? ''} onChange={(e) => { const next = { ...routes }; if (e.target.value) next[role] = e.target.value; else delete next[role]; void save({ routes: next }) }}>
              <option value="">Local default</option>{usable.map((m) => <option key={m.key} value={m.key}>{m.name}{m.local ? '' : ' (cloud)'}</option>)}
            </select></label>
          ))}
        </div>
      </Panel>
      <Panel title="Usage">
        {usage.data.map((u) => <div className="row" key={u.provider + u.model}><span>{u.model}</span><span className="dim text-sm">{u.requests} requests, {(u.input_tokens + u.output_tokens).toLocaleString()} tokens, {u.unpriced ? 'price not set' : `$${(u.cost_usd ?? 0).toFixed(4)}`}</span></div>)}
        {!usage.data.length && <Empty state={usage.state}>No model use yet.</Empty>}
      </Panel>
      <Panel title="Appearance and data">
        <label>Motion<select className="select ml-3" value={settings.motion ?? 'full'} onChange={(e) => save({ motion: e.target.value })}><option value="reduced">Still 3D</option><option value="full">Moving 3D</option><option value="low">Low resource</option></select></label>
        <div className="mt-4"><Button onClick={() => attempt(async () => { const { path } = await api('system/backup', 'POST'); useStore.getState().notify(`Backup saved to ${path}`) })}>Back up database</Button></div>
      </Panel>
    </>
  )
}
