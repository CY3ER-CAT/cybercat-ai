import { create } from 'zustand'
import { api } from './api'
import { colorAskedFor, feel, feeling, feltNow, moodAskedFor, moodOfChief, moodOfSpeech } from './mood'

export type Message = { id: string; conversation_id: string; role: 'user' | 'assistant'; content: string; meta: Record<string, any> }
export type Approval = {
  id: string; tool: string; level: number; action: string; reason: string; target: string
  files: string[]; commands: string[]; preview: string; expected: string; origin: string
}
export type CoreState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'working' | 'approval' | 'error' | 'offline'
export type PlanStep = { title: string; agent: string; skill: string | null; status: 'waiting' | 'running' | 'done' | 'blocked' | 'skipped' }
type Activity = { tool: string; action: string; status: string }

type State = {
  online: boolean; stopped: boolean; page: string; compact: boolean
  conversation: string | null; messages: Message[]; stream: string; busy: boolean; pondering: boolean
  plan: PlanStep[]; planning: boolean
  openTab: string | null; met: boolean; micStarting: boolean; claudeUsed: number | null
  activity: Activity | null; approvals: Approval[]; model: { name: string; local: boolean } | null
  voice: { mode: string; muted: boolean; speaking: boolean; microphone_active: boolean }
  settings: Record<string, any>; system: any; toast: { text: string; error: boolean } | null; tick: number
  go: (page: string) => void
  notify: (text: string, error?: boolean) => void
  attempt: (job: () => Promise<unknown>, done?: string) => Promise<boolean>
  send: (text: string, options?: { model?: string; images?: string[] }) => Promise<boolean>
  open: (id: string | null) => Promise<void>
  sync: () => Promise<void>
  handle: (event: any) => void
}

/** Live loudness. Kept out of the store so it never redraws the interface. */
export const sound = { lips: [] as [number, number][], step: 0.04, started: 0 }

/** Mouth shape right now, blended between measured frames: [open, round(-1)..wide(1)]. */
export function mouthNow(now = performance.now()): [number, number] {
  // The audio player needs a moment to start, so the lips wait for it.
  const at = ((now - sound.started) / 1000 - 0.12) / sound.step
  const a = sound.lips[Math.floor(at)]
  if (at < 0 || !a) return [0, 0]
  const b = sound.lips[Math.floor(at) + 1] ?? [0, 0]
  const f = at % 1
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f]
}

/** The cat's face answers Chief at once, before any words do. */
const react = (text: string) => {
  const asked = moodAskedFor(text)
  const color = colorAskedFor(text)
  if (color) feeling.color = color === 'normal' ? null : color
  if (asked) feel(asked, 9, true)
  else feel(moodOfChief(text), 4)
}

export const MODES = { normal: '#1d9bff', hacker: '#19ff6a', monster: '#b03bff' } as const
export type Mode = keyof typeof MODES

let toastTimer = 0

export const useStore = create<State>((set, get) => ({
  online: false, stopped: false, page: 'home', compact: false,
  conversation: null, messages: [], stream: '', busy: false, pondering: false,
  plan: [], planning: false, openTab: null, met: false, micStarting: false, claudeUsed: null,
  activity: null, approvals: [], model: null,
  voice: { mode: 'off', muted: false, speaking: false, microphone_active: false },
  settings: {}, system: null, toast: null, tick: 0,

  go: (page) => set({ page }),

  notify: (text, error = false) => {
    clearTimeout(toastTimer)
    set({ toast: { text, error } })
    toastTimer = window.setTimeout(() => set({ toast: null }), error ? 8000 : 4000)
  },

  attempt: async (job, done) => {
    try {
      await job()
      if (done) get().notify(done)
      return true
    } catch (error) {
      get().notify(error instanceof TypeError ? 'The CY3ER CAT service is not responding' : (error as Error).message, true)
      return false
    }
  },

  send: async (text, options = {}) => {
    react(text)
    set({ busy: true, stream: '' })
    const ok = await get().attempt(async () => {
      const { conversation_id } = await api('chat', 'POST', { text, conversation_id: get().conversation, ...options })
      if (get().conversation !== conversation_id) {
        set({ conversation: conversation_id })
        await get().open(conversation_id)
      }
    })
    if (!ok) set({ busy: false })
    return ok
  },

  open: async (id) => {
    // Reloading the same conversation keeps it on screen until the fresh copy arrives.
    if (id !== get().conversation) set({ conversation: id, messages: [], stream: '', busy: false, activity: null })
    if (!id) return
    const data = await api(`chat/${id}`)
    if (get().conversation === id) set({ messages: data.messages, busy: data.busy })
  },

  sync: async () => {
    const [system, approvals, settings] = await Promise.all([api('system'), api('approvals'), api('settings')])
    set({ system, approvals, settings, stopped: system.stopped, voice: system.voice })
    const id = get().conversation
    if (id) await get().open(id)
  },

  handle: (event) => {
    const state = get()
    const mine = event.conversation_id === state.conversation
    switch (event.type) {
      case 'token':
        if (mine) set({ stream: state.stream + event.text, busy: true })
        break
      case 'message': {
        const message: Message = event.message
        // A voice turn can open its own conversation; follow it when nothing else is on screen.
        if (message.conversation_id !== state.conversation) {
          if (message.meta.voice && !state.busy) void state.open(message.conversation_id).catch(() => {})
          break
        }
        if (state.messages.some((m) => m.id === message.id)) break
        if (message.role === 'assistant') { if (!feltNow()) feel(moodOfSpeech(message.content.slice(0, 500)), 5) } // an answer made without the AI has no expression of its own
        set({ messages: [...state.messages, message], stream: message.role === 'assistant' ? '' : state.stream })
        break
      }
      case 'brain':
      case 'settings':
        void state.sync().catch(() => {})
        break
      case 'face':
        feel(event.mood, 6)
        break
      case 'heard':
        react(event.text)
        break
      case 'plan':
        set({ plan: event.steps, planning: !!event.making })
        break
      case 'idle':
        set({ plan: [], planning: false, pondering: false })
        if (mine) set({ busy: false, stream: '', activity: null })
        break
      case 'connections':
        set({ tick: state.tick + 1 })
        break
      case 'show':
        set({ page: event.page, openTab: event.tab })
        break
      case 'claude_usage':
        set({ claudeUsed: event.used })
        break
      case 'model':
        set({ model: { name: event.model, local: event.local } })
        break
      case 'tool':
        set({ activity: event.status === 'running' ? event : null })
        break
      case 'approval':
        if (!state.approvals.some((a) => a.id === event.approval.id)) set({ approvals: [...state.approvals, event.approval] })
        break
      case 'approval_resolved':
        set({ approvals: state.approvals.filter((a) => a.id !== event.id) })
        break
      case 'stopped':
        set({ stopped: event.value })
        break
      case 'lips':
        if (event.text) feel(event.face ?? moodOfSpeech(event.text), event.shapes.length * event.step + 2.5)
        Object.assign(sound, { lips: event.shapes, step: event.step, started: performance.now() })
        break
      case 'voice': {
        const { type: _type, state: phase, detail, ...rest } = event
        set({ voice: { ...state.voice, ...rest, speaking: phase === 'speaking' }, pondering: phase === 'thinking' || (state.pondering && !['speaking', 'idle', 'off', 'error'].includes(phase)) })
        if (phase === 'error') state.notify(detail, true)
        break
      }
      case 'device':
        state.notify(`${event.device.name} wants to pair. Review it under Remote Devices.`)
        set({ tick: state.tick + 1 })
        break
      case 'mode':
        set({ settings: { ...state.settings, mode: event.mode } })
        state.notify(event.text)
        break
      case 'notice':
        state.notify(event.text)
        break
      case 'task':
        set({ tick: state.tick + 1 })
    }
  },
}))

export function coreState(s: State): CoreState {
  if (!s.online) return 'offline'
  if (s.stopped) return 'error'
  if (s.approvals.length) return 'approval'
  if (s.voice.speaking) return 'speaking'
  if (s.activity) return 'working'
  if (s.busy || s.pondering) return 'thinking'
  if (s.voice.microphone_active) return 'listening'
  return 'idle'
}
