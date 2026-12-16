import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'

const api = vi.fn()
let windowOpen = false
vi.mock('./api', () => ({ api: (...a: any[]) => api(...a), listen: (_e: any, up: any) => { up(true); return () => {} }, connect: async () => {} }))
vi.mock('./shell', async (real) => ({ ...(await real<object>()), isOpen: async () => windowOpen }))
vi.mock('./scene/Scene', () => ({ Scene: () => null }))
import { App } from './App'
import { COLORS, colorAskedFor, FACES, feel, feeling, feltNow, moodAskedFor, moodOfChief, moodOfSpeech } from './mood'
import { coreState, mouthNow, sound, useStore } from './store'

const first = useStore.getState()
const system = { cpu: 5, memory: 50, storage: 40, storage_free: 2e11, stopped: false, running: 0, remote: { running: false }, service: { start_at_login: false }, voice: first.voice }
const replies: Record<string, any> = { system, settings: { onboarded: true }, 'skills?q=': { total: 0, folders: [], skills: [] }, remote: { running: false, addresses: [] }, voice: { microphones: [], voices: [] }, 'security/audit': { integrity: { ok: true }, entries: [] }, 'computer/permissions': {}, connections: { gmail: null, telegram: {}, apps: [] }, learning: { learned: 0, habits: {} }, brain: { brain: 'local', claude: { signed_in: true, plan: 'pro' } } }
const approval = { id: 'a1', tool: 'trash', level: 5, action: 'Move /x to the Trash', reason: 'clean up', target: '/x', files: ['/x'], commands: [], preview: '', expected: '', origin: 'local' }

beforeEach(() => {
  globalThis.matchMedia = (() => ({ matches: true })) as any
  useStore.setState(first, true)
  api.mockReset().mockImplementation(async (path: string, method = 'GET') => (method === 'GET' ? (replies[path] ?? []) : path === 'chat' ? { conversation_id: 'c1' } : {}))
})
afterEach(cleanup)

test('every place and tab opens, and Escape returns home', async () => {
  render(<App />)
  let pages = 0
  for (const name of ['Chat', 'Build', 'My computer', 'Voice', 'Memory', 'Settings']) {
    await userEvent.click(screen.getAllByRole('button', { name: new RegExp(`^${name}`) })[0])
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(name)
    const tabs = screen.queryAllByRole('tab')
    for (const tab of tabs) {
      await userEvent.click(tab)
      expect(tab.getAttribute('aria-selected')).toBe('true')
    }
    pages += tabs.length || 1
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('heading', { level: 1 })).toBeNull()
  }
  expect(pages).toBe(17)
})

test('first run shows setup until it is dismissed', async () => {
  replies.settings = { onboarded: null }
  api.mockImplementation(async (path: string, method = 'GET') => (method === 'PATCH' ? { onboarded: true } : (replies[path] ?? [])))
  render(<App />)
  await userEvent.click(await screen.findByRole('button', { name: 'Skip' }))
  expect(api).toHaveBeenCalledWith('settings', 'PATCH', { onboarded: true })
  expect(await screen.findByText('Turn microphone on')).toBeTruthy()
  replies.settings = { onboarded: true }
})

test('approval shows the action and sends only the chosen decision', async () => {
  render(<App />)
  await screen.findByText(/CPU 5%/)
  useStore.getState().handle({ type: 'approval', approval })
  expect(await screen.findByText('Move /x to the Trash')).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Reject', hidden: true }))
  expect(api).toHaveBeenCalledWith('approvals/a1', 'POST', { approve: false })
  expect(useStore.getState().approvals).toHaveLength(0)
})

test('message text survives a failed send', async () => {
  api.mockImplementation(async (path: string, method = 'GET') => { if (method === 'POST') throw new Error('No model'); return replies[path] ?? [] })
  useStore.setState({ page: 'chats' })
  render(<App />)
  const box = await screen.findByLabelText('Message')
  await userEvent.type(box, 'hello{Enter}')
  expect(await screen.findByText('No model')).toBeTruthy()
  expect((box as HTMLTextAreaElement).value).toBe('hello')
})

test('home shows no chat until Chat is opened, even during a conversation', async () => {
  replies['chat/c1'] = { messages: [{ id: 'm', conversation_id: 'c1', role: 'assistant', content: 'Secret reply', meta: {} }], busy: false }
  useStore.setState({ conversation: 'c1' })
  render(<App />)
  await screen.findByText(/CPU 5%/)
  expect(screen.queryByText('Secret reply')).toBeNull()
  expect(screen.queryByLabelText('Message')).toBeNull()
  await userEvent.click(screen.getAllByRole('button', { name: /^Chat/ })[0])
  expect(await screen.findByText('Secret reply')).toBeTruthy()
  expect(screen.getByLabelText('Message')).toBeTruthy()
})

test('opening the app wakes the cat and no button turns the microphone off', async () => {
  windowOpen = true
  replies.system = { ...system, voice: { ...first.voice, mode: 'conversation', microphone_active: true } }
  render(<App />)
  await waitFor(() => expect(api).toHaveBeenCalledWith('system/open', 'POST'))
  act(() => useStore.setState({ voice: { ...first.voice, mode: 'conversation', microphone_active: true } as any, micStarting: false }))
  expect(await screen.findByText("I'm listening, Chief")).toBeTruthy()
  expect(screen.queryByRole('button', { name: /microphone/i })).toBeNull()
  windowOpen = false
  replies.system = system
})

test('asleep, only Resume wakes the cat by hand', async () => {
  replies.system = { ...system, stopped: true }
  render(<App />)
  await userEvent.click(await screen.findByRole('button', { name: 'Resume' }))
  expect(api).toHaveBeenCalledWith('system/resume', 'POST')
  useStore.setState({ page: 'chats' })
  expect((await screen.findByLabelText('Message') as HTMLTextAreaElement).disabled).toBe(true)
  replies.system = system
})

test('a plan shows its steps and skills while it runs', async () => {
  useStore.setState({ page: 'chats', busy: true })
  render(<App />)
  useStore.getState().handle({ type: 'plan', steps: [{ title: 'Write page', agent: 'software', skill: 'design-taste', status: 'done' }, { title: 'Test page', agent: 'software', skill: null, status: 'running' }] })
  expect(await screen.findByText('Write page')).toBeTruthy()
  expect(screen.getByText('Done, using design-taste')).toBeTruthy()
  expect(screen.getByText('Working')).toBeTruthy()
})

test('mouth plays its shapes in time and rests closed', () => {
  Object.assign(sound, { lips: [[0, 0], [1, 1]], step: 0.1, started: 1000 })
  expect(mouthNow(1000)).toEqual([0, 0])
  expect(mouthNow(1170)[0]).toBeCloseTo(0.5)
  expect(mouthNow(5000)).toEqual([0, 0])
})

test('stop button calls emergency stop', async () => {
  render(<App />)
  await userEvent.click(screen.getByRole('button', { name: 'STOP' }))
  expect(api).toHaveBeenCalledWith('system/stop', 'POST')
})

test('streamed text is replaced by the final message, and other chats are ignored', () => {
  useStore.setState({ conversation: 'c1' })
  const { handle } = useStore.getState()
  handle({ type: 'token', conversation_id: 'c1', text: 'Hi' })
  handle({ type: 'token', conversation_id: 'other', text: 'NO' })
  expect(useStore.getState().stream).toBe('Hi')
  const message = { id: 'm', conversation_id: 'c1', role: 'assistant', content: 'Hi Chief', meta: {} }
  handle({ type: 'message', message })
  handle({ type: 'message', message })
  expect(useStore.getState()).toMatchObject({ stream: '', messages: [message] })
})

test('the core shows the most important state first', () => {
  const base = { ...first, online: true }
  expect(coreState(base)).toBe('idle')
  expect(coreState({ ...base, busy: true, approvals: [approval] })).toBe('approval')
  expect(coreState({ ...base, approvals: [approval], stopped: true })).toBe('error')
  expect(coreState({ ...base, online: false })).toBe('offline')
})

test('reloading the open conversation never blanks it', async () => {
  const message = { id: 'm', conversation_id: 'c1', role: 'assistant' as const, content: 'Hi', meta: {} }
  useStore.setState({ conversation: 'c1', messages: [message] })
  api.mockResolvedValue({ messages: [message], busy: false })
  const loading = useStore.getState().open('c1')
  expect(useStore.getState().messages).toHaveLength(1)
  await loading
  expect(useStore.getState().messages).toHaveLength(1)
})

test('a mode announced by the service updates the cat', async () => {
  render(<App />)
  await screen.findByText(/CPU 5%/)
  useStore.getState().handle({ type: 'mode', mode: 'hacker', text: 'Hacker mode activated, Chief.' })
  expect(await screen.findByText('Hacker mode activated, Chief.')).toBeTruthy()
  expect(useStore.getState().settings.mode).toBe('hacker')
})

test('choosing Claude as the brain', async () => {
  useStore.setState({ page: 'settings' })
  render(<App />)
  await userEvent.click(await screen.findByRole('radio', { name: 'Claude (pro)' }))
  expect(api).toHaveBeenCalledWith('brain', 'POST', { brain: 'claude' })
})

test('connecting a Telegram bot shows the pairing command', async () => {
  replies.connections = { gmail: null, telegram: { username: 'my_cat_bot', paired: false }, apps: [] }
  api.mockImplementation(async (path: string, method = 'GET') => (path === 'connections/telegram/code' ? { code: '12345678' } : method === 'GET' ? (replies[path] ?? []) : {}))
  useStore.setState({ page: 'computer' })
  render(<App />)
  await userEvent.click(await screen.findByRole('tab', { name: 'Apps' }))
  await userEvent.click(await screen.findByRole('button', { name: 'Show code' }))
  expect(await screen.findByText('/start 12345678')).toBeTruthy()
})

test('a service connects through its own page, and the service can open the Apps tab', async () => {
  const vercel = { id: 'vercel', name: 'Vercel', hint: '', sign_in: 'page', key_page: '', connected: false, waiting: false }
  replies.connections = { gmail: null, telegram: {}, apps: [vercel] }
  api.mockImplementation(async (path: string, method = 'GET') => (method === 'GET' ? (replies[path] ?? []) : { text: 'I opened the page' }))
  render(<App />)
  await screen.findByText(/CPU 5%/)
  act(() => useStore.getState().handle({ type: 'show', page: 'computer', tab: 'Apps' }))
  await userEvent.click(await screen.findByRole('button', { name: 'Connect Vercel' }))
  expect(api).toHaveBeenCalledWith('connections/apps/vercel', 'POST')
  expect(await screen.findByText('I opened the page')).toBeTruthy()
})

test('the face follows the words', () => {
  const said: [string, string | null][] = [['Good morning, Chief.', 'happy'], ['Vercel is connected, Chief.', null], ['Opened WhatsApp, Chief.', null], ['YouTube is open and ready.', null], ['GitHub is not connected.', 'sad'], ["Sorry, I couldn't open that.", 'sad'],
    ['Careful, that email looks suspicious.', 'worried'], ['Wow, that is a lot of files!', 'surprised'], ['Shall I send it?', 'curious'], ["You're welcome, Chief.", 'love'], ['மன்னிக்கவும் Chief', 'sad'], ['The sky is blue.', null]]
  for (const [text, mood] of said) expect([text, moodOfSpeech(text)]).toEqual([text, mood])
  expect(moodOfChief('thank you so much')).toBe('love')
  expect(moodAskedFor('show me an angry face')).toBe('angry')
  expect(moodAskedFor('smile!')).toBe('happy')
  expect(moodAskedFor('make a website about happy dogs and then check that every page works')).toBeNull()
})

test('an expression Chief asked for is not talked over, and then fades', () => {
  feel('angry', 9, true, 1000)
  feel('happy', 4, false, 2000)
  expect(feltNow(2000)).toBe('angry')
  expect(feltNow(10_001)).toBeNull()
  feel('happy', 4, false, 10_002)
  expect(feltNow(10_003)).toBe('happy')
})

test('a voice question shows the thinking face until the answer', () => {
  useStore.setState({ online: true })
  useStore.getState().handle({ type: 'voice', state: 'thinking' })
  expect(coreState(useStore.getState())).toBe('thinking')
  useStore.getState().handle({ type: 'voice', state: 'speaking' })
  expect(coreState(useStore.getState())).toBe('speaking')
})

test('the face chosen by the AI wins over guessing from words', () => {
  Object.assign(feeling, { mood: null, until: 0, held: false })
  useStore.getState().handle({ type: 'lips', shapes: [[0, 0]], step: 0.04, text: 'Sorry, I could not resist that joke.', face: 'laugh' })
  expect(feltNow()).toBe('laugh')
  useStore.getState().handle({ type: 'lips', shapes: [[0, 0]], step: 0.04, text: 'Good morning!', face: 'neutral' })
  expect(feltNow()).toBe('neutral')
  expect(FACES.neutral.smile).toBe(0)
})

test('Chief can choose a colour, but work about colours is left alone', () => {
  expect(colorAskedFor('Show me your angry face with red color.')).toBe(COLORS.red)
  expect(colorAskedFor('turn purple')).toBe(COLORS.purple)
  expect(colorAskedFor('go back to your normal colour')).toBe('normal')
  for (const text of ['make the button red', 'build a red website for you', 'I like red apples', 'what is the weather']) expect(colorAskedFor(text)).toBeNull()
  expect(moodAskedFor('show mw your angry face')).toBe('angry')
})

test('the cat can be muted and then answers in text on Home', async () => {
  replies.settings = { onboarded: true }
  const normal = api.getMockImplementation()!
  api.mockImplementation(async (path: string, method = 'GET', body?: any) => (path === 'settings' && method === 'PATCH' ? { onboarded: true, ...body } : normal(path, method)))
  render(<App />)
  await waitFor(() => expect(useStore.getState().settings.onboarded).toBe(true))
  act(() => useStore.setState({ messages: [{ id: 'm', conversation_id: 'c', role: 'assistant', content: 'It is **noon**, Chief.', meta: {} }] }))
  expect(screen.queryByLabelText('Answer')).toBeNull()
  await userEvent.click(screen.getByRole('button', { name: 'Mute cat' }))
  expect(api).toHaveBeenCalledWith('settings', 'PATCH', { cat_silent: true })
  expect(screen.getByLabelText('Answer').textContent).toBe('It is noon, Chief.')
  await userEvent.click(screen.getByRole('button', { name: 'Cat muted' }))
  expect(screen.queryByLabelText('Answer')).toBeNull()
})
