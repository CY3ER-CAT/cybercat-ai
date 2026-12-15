import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'

const api = vi.fn()
vi.mock('./api', () => ({ api: (...a: any[]) => api(...a), listen: (_e: any, up: any) => { up(true); return () => {} }, connect: async () => {} }))
vi.mock('./components/Reactor', () => ({ Reactor: () => null }))
import { App } from './App'
import { coreState, useStore } from './store'

const first = useStore.getState()
const system = { cpu: 5, memory: 50, storage: 40, storage_free: 2e11, stopped: false, running: 0, remote: { running: false }, service: { start_at_login: false }, voice: first.voice }
const replies: Record<string, any> = { system, settings: {}, remote: { running: false, addresses: [] }, voice: { microphones: [], voices: [] }, 'security/audit': { integrity: { ok: true }, entries: [] }, 'computer/permissions': {} }
const approval = { id: 'a1', tool: 'trash', level: 5, action: 'Move /x to the Trash', reason: 'clean up', target: '/x', files: ['/x'], commands: [], preview: '', expected: '', origin: 'local' }

beforeEach(() => {
  globalThis.matchMedia = (() => ({ matches: true })) as any
  useStore.setState(first, true)
  api.mockReset().mockImplementation(async (path: string, method = 'GET') => (method === 'GET' ? (replies[path] ?? []) : path === 'chat' ? { conversation_id: 'c1' } : {}))
})
afterEach(cleanup)

test('every page opens', async () => {
  render(<App />)
  const buttons = screen.getAllByRole('button').filter((b) => b.closest('nav'))
  expect(buttons).toHaveLength(14)
  for (const button of buttons) {
    await userEvent.click(button)
    expect(button.getAttribute('aria-current')).toBe('page')
  }
})

test('approval shows the action and sends only the chosen decision', async () => {
  render(<App />)
  await screen.findByText(/GB free/)
  useStore.getState().handle({ type: 'approval', approval })
  expect(await screen.findByText('Move /x to the Trash')).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Reject', hidden: true }))
  expect(api).toHaveBeenCalledWith('approvals/a1', 'POST', { approve: false })
  expect(useStore.getState().approvals).toHaveLength(0)
})

test('message text survives a failed send', async () => {
  api.mockImplementation(async (path: string, method = 'GET') => { if (method === 'POST') throw new Error('No model'); return replies[path] ?? [] })
  render(<App />)
  const box = await screen.findByLabelText('Message')
  await userEvent.type(box, 'hello{Enter}')
  expect(await screen.findByText('No model')).toBeTruthy()
  expect((box as HTMLTextAreaElement).value).toBe('hello')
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
