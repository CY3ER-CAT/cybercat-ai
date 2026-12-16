import { type FormEvent, useState } from 'react'
import { api } from '../api'
import { Button, Panel, Toggle, useData } from '../components/ui'
import { openExternal } from '../shell'
import { useStore } from '../store'

const Open = ({ url, children }: { url: string; children: string }) => <Button onClick={() => void openExternal(url)}>{children}</Button>

type Service = { id: string; name: string; hint: string; sign_in: 'page' | 'github' | 'key'; key_page: string; connected: boolean; waiting: boolean }

function Services({ services, reload }: { services: Service[]; reload: () => Promise<unknown> }) {
  const { attempt, notify } = useStore()
  const [asking, setAsking] = useState('')
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState('')
  const run = async (id: string, job: () => Promise<unknown>) => { setBusy(id); const ok = await attempt(async () => { await job(); await reload() }); setBusy(''); return ok }
  const connect = (s: Service) => run(s.id, async () => { const { text } = await api(`connections/apps/${s.id}`, 'POST'); notify(text); if (text.includes('key page')) setAsking(s.id) })
  return (
    <Panel title="Your services">
      <p>Say "connect to Vercel" or press Connect. The service's own page opens, and you press Allow.</p>
      <div className="mt-3 grid gap-x-6 sm:grid-cols-2">
        {[...services].sort((a, b) => Number(b.connected) - Number(a.connected)).map((s) => (
          <div className="row flex-wrap" key={s.id}>
            <div><strong>{s.name}</strong> {s.connected && <span className="text-cyan-300">Connected</span>}<p className="dim text-sm">{s.hint}</p></div>
            {s.connected ? <Button disabled={busy === s.id} aria-label={`Disconnect ${s.name}`} onClick={() => run(s.id, () => api(`connections/apps/${s.id}`, 'DELETE'))}>Disconnect</Button>
              : <span className="flex gap-2">{s.sign_in !== 'page' && asking !== s.id && <Button aria-label={`Paste a key for ${s.name}`} onClick={() => setAsking(s.id)}>Paste key</Button>}<Button aria-label={`Connect ${s.name}`} disabled={busy === s.id} onClick={() => connect(s)}>{s.waiting ? 'Open page again' : busy === s.id ? 'Opening...' : 'Connect'}</Button></span>}
            {asking === s.id && !s.connected && <form className="flex w-full gap-2" onSubmit={async (e) => { e.preventDefault(); if (await run(s.id, () => api(`connections/apps/${s.id}/key`, 'POST', { key }))) { setKey(''); setAsking('') } }}><input className="field flex-1" type="password" autoComplete="off" autoFocus placeholder={`${s.name} key`} aria-label={`${s.name} key`} value={key} onChange={(e) => setKey(e.target.value)} required minLength={8} /><Button type="submit" kind="primary" disabled={busy === s.id}>Save</Button></form>}
          </div>
        ))}
      </div>
      <p className="dim mt-3 text-sm">I look things up by myself, but ask before changing anything, and deleting can only be approved at this computer. Sign-ins stay in this computer's credential store.</p>
    </Panel>
  )
}

/** Accounts and apps the cat can work with, and the phone through Telegram. */
export function Connect() {
  const { attempt } = useStore()
  const { data, reload } = useData<any>('connections', { gmail: null, telegram: {}, apps: [] })
  const [address, setAddress] = useState('')
  const [secret, setSecret] = useState('')
  const [token, setToken] = useState('')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState('')
  const run = async (name: string, job: () => Promise<unknown>, done?: string) => { setBusy(name); const ok = await attempt(async () => { await job(); await reload() }, done); setBusy(''); return ok }
  const gmail = async (e: FormEvent) => { e.preventDefault(); if (await run('gmail', () => api('connections/gmail', 'POST', { address, app_password: secret }), 'Gmail is connected')) setSecret('') }
  const telegram = async (e: FormEvent) => { e.preventDefault(); if (await run('telegram', async () => setCode((await api('connections/telegram', 'POST', { token })).code))) setToken('') }
  const bot = data.telegram
  return (
    <>
      <Services services={data.apps} reload={reload} />
      <Panel title="Phone control with Telegram" action={bot.username && <Button kind="danger" disabled={!!busy} onClick={() => run('telegram', async () => { await api('connections/telegram', 'DELETE'); setCode('') })}>Disconnect</Button>}>
        {!bot.username ? (
          <>
            <p>Message me from your phone, wherever you are.</p>
            <ol className="dim my-3 list-decimal pl-5 text-sm"><li>In Telegram, open @BotFather and send /newbot. Choose any name.</li><li>Copy the token it gives you and paste it here.</li></ol>
            <form className="flex flex-wrap gap-2" onSubmit={telegram}><input className="field flex-1" type="password" autoComplete="off" placeholder="Bot token" aria-label="Telegram bot token" value={token} onChange={(e) => setToken(e.target.value)} required /><Button type="submit" kind="primary" disabled={!!busy}>{busy === 'telegram' ? 'Connecting...' : 'Connect'}</Button><Open url="https://t.me/BotFather">Open BotFather</Open></form>
          </>
        ) : bot.paired ? (
          <p>Connected. Message <strong>@{bot.username}</strong> from your phone. I answer only you.</p>
        ) : (
          <>
            <p>On your phone, open <strong>@{bot.username}</strong> in Telegram and send:</p>
            {code && <p className="my-3 font-mono text-2xl select-all">/start {code}</p>}
            <div className="mt-3 flex gap-2"><Button onClick={() => attempt(async () => setCode((await api('connections/telegram/code', 'POST')).code))}>{code ? 'New code' : 'Show code'}</Button><Button onClick={() => reload()}>I sent it</Button></div>
            {code && <p className="dim mt-2 text-sm">Valid for 5 minutes.</p>}
          </>
        )}
        {bot.error && <p className="mt-2 text-rose-300">{bot.error}</p>}
        <p className="dim mt-3 text-sm">This computer must be on, awake and on a network that allows Telegram; some college Wi-Fi blocks it. Messages pass through Telegram. Anything risky still asks you first.</p>
      </Panel>
      <Panel title="Gmail" action={data.gmail && <Button kind="danger" disabled={!!busy} onClick={() => run('gmail', () => api('connections/gmail', 'DELETE'))}>Disconnect</Button>}>
        {data.gmail ? <p>Connected as <strong>{data.gmail}</strong>. Try "any important emails today?"</p> : (
          <>
            <p>Find, read and send email. I always show you an email before it is sent.</p>
            <p className="dim my-3 text-sm">Google needs an app password, not your normal one. Turn on 2-Step Verification, then create one called CY3ER CAT.</p>
            <form className="flex flex-wrap gap-2" onSubmit={gmail}><input className="field flex-1" type="email" placeholder="you@gmail.com" aria-label="Gmail address" value={address} onChange={(e) => setAddress(e.target.value)} required /><input className="field flex-1" type="password" autoComplete="off" placeholder="16-letter app password" aria-label="Gmail app password" value={secret} onChange={(e) => setSecret(e.target.value)} required minLength={16} /><Button type="submit" kind="primary" disabled={!!busy}>{busy === 'gmail' ? 'Checking...' : 'Connect'}</Button><Open url="https://myaccount.google.com/apppasswords">Create app password</Open></form>
          </>
        )}
        <p className="dim mt-3 text-sm">The password stays in this computer's credential store. Emails I read for you are sent to the AI model you chose.</p>
      </Panel>
      <Panel title="WhatsApp, Telegram and Instagram chats">
        <p>Ready, nothing to set up. Say "WhatsApp Ravi that I'll be late". I open the chat with the message written, and you press Send.</p>
        <p className="dim mt-2 text-sm">I can't read these chats or send by myself: they don't allow it for personal accounts, and workarounds can get you banned. Instagram doesn't let me fill in the text, so you paste it.</p>
      </Panel>
    </>
  )
}

const PART: Record<string, string> = { morning: 'Mornings', afternoon: 'Afternoons', evening: 'Evenings', night: 'Nights' }

export function Learning() {
  const { attempt, settings } = useStore()
  const { data, reload } = useData<any>('learning', { learned: 0, habits: {} })
  const on = !!settings.observe
  return (
    <Panel title="Learning about you" action={<Button kind="danger" onClick={() => attempt(async () => { await api('learning', 'DELETE'); await reload() }, 'Forgotten')}>Forget what I learned</Button>}>
      <Toggle label="Learn from how I use you" hint="I keep lasting facts and preferences from what you tell me, and which apps you use at what time of day." checked={on} onChange={(observe) => attempt(async () => useStore.setState({ settings: await api('settings', 'PATCH', { observe }) }))} />
      <p className="mt-2">{data.learned ? `${data.learned} things learned. See, edit or delete them under What I know.` : on ? 'Nothing learned yet. It builds up as we talk.' : 'Learning is off.'}</p>
      {Object.entries(data.habits as Record<string, string[]>).map(([part, apps]) => <p key={part} className="mt-1"><span className="dim">{PART[part]}:</span> {apps.join(', ')}</p>)}
      <p className="dim mt-3 text-sm">I never record your screen, typing, window titles or files for this. It stops while I'm asleep. To use it, what I learned and app names are sent to the AI model you chose.</p>
    </Panel>
  )
}
