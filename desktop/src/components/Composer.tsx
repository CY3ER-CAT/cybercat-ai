import { Mic, MicOff, Paperclip, Send, Square } from 'lucide-react'
import { useRef, useState } from 'react'
import { api } from '../api'
import { useStore } from '../store'
import { useData } from './ui'

async function toPng(file: File): Promise<string> {
  const image = await createImageBitmap(file)
  const scale = Math.min(1, 1600 / Math.max(image.width, image.height))
  const canvas = document.createElement('canvas')
  canvas.width = image.width * scale
  canvas.height = image.height * scale
  canvas.getContext('2d')!.drawImage(image, 0, 0, canvas.width, canvas.height)
  return canvas.toDataURL('image/png').split(',')[1]
}

export const stopReply = () => {
  const { attempt, conversation } = useStore.getState()
  return attempt(async () => {
    await api('voice/interrupt', 'POST')
    if (conversation) await api(`chat/${conversation}/cancel`, 'POST')
  })
}

export const setMic = async (mode: string) => {
  const { attempt, conversation } = useStore.getState()
  useStore.setState({ micStarting: mode !== 'off' })
  await attempt(async () => useStore.setState({ voice: await api('voice', 'POST', { mode, conversation_id: conversation }) }))
  useStore.setState({ micStarting: false })
}

export function MicButton({ large = false }: { large?: boolean }) {
  const { voice, online: connected, stopped, micStarting } = useStore()
  const online = connected && !stopped
  const on = voice.mode !== 'off'
  const label = on ? 'Turn microphone off' : 'Talk to CY3ER CAT'
  return (
    <button className={`mic ${large ? 'mic-large' : ''} ${voice.microphone_active ? 'mic-on' : ''}`} aria-pressed={on} disabled={!online || micStarting} aria-label={label} title={label}
      onClick={() => setMic(on ? 'off' : 'conversation')}>
      {on ? <Mic size={large ? 34 : 24} /> : <MicOff size={large ? 34 : 24} />}
    </button>
  )
}

export function Composer() {
  const { compact, busy, voice, online: connected, stopped, send, notify } = useStore()
  const [text, setText] = useState('')
  const [model, setModel] = useState('auto')
  const [files, setFiles] = useState<{ name: string; image?: string; text?: string }[]>([])
  const online = connected && !stopped
  const picker = useRef<HTMLInputElement>(null)
  const { data: models } = useData<any[]>('models', [])
  const claudeOnly = useStore((s) => s.settings.brain === 'claude')

  const submit = async () => {
    const message = [text.trim(), ...files.filter((f) => f.text).map((f) => `Attached file ${f.name}:\n\`\`\`\n${f.text}\n\`\`\``)].filter(Boolean).join('\n\n')
    const images = files.flatMap((f) => f.image ?? [])
    if ((!message && !images.length) || busy) return
    setText('')
    const ok = await send(message || 'What is in this image?', { images, model: model === 'auto' ? undefined : model })
    if (ok) setFiles([])
    else setText(text)
  }
  const attach = async (list: FileList | null) => {
    for (const file of list ?? []) {
      try {
        if (file.type.startsWith('image/')) {
          const image = await toPng(file)
          setFiles((f) => [...f, { name: file.name, image }].slice(-4))
        } else if (file.size < 40_000) {
          const content = await file.text()
          if (content.includes('\0')) throw new Error()
          setFiles((f) => [...f, { name: file.name, text: content }].slice(-4))
        } else notify(`${file.name} is over 40 KB. Add its folder as a project instead.`, true)
      } catch {
        notify(`${file.name} is not a readable image or text file`, true)
      }
    }
    if (picker.current) picker.current.value = ''
  }
  const talking = voice.mode !== 'off'
  return (
    <div className="dock">
      {files.length > 0 && (
        <ul className="flex flex-wrap gap-2 px-2 pb-2">
          {files.map((f, i) => <li key={i}><button className="chip" aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((_, n) => n !== i))}>{f.name} ×</button></li>)}
        </ul>
      )}
      <div className="flex items-end gap-2">
        <MicButton />
        <textarea
          className="min-h-12 max-h-40 min-w-0 flex-1 resize-none bg-transparent px-2 py-3 text-base outline-none" rows={1} value={text} aria-label="Message"
          placeholder={stopped ? 'Asleep. Press Resume to wake me' : !online ? 'Waking up...' : voice.mode === 'wake' ? 'Say "Hey Cyber Cat"' : talking ? 'Listening...' : compact ? 'Ask me anything' : 'Ask me anything, in English or Tamil'} disabled={!online}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void submit() }
          }}
        />
        <button className="dock-icon" aria-label="Attach files" title="Attach files" onClick={() => picker.current?.click()}><Paperclip size={20} /></button>
        <input ref={picker} type="file" multiple hidden onChange={(e) => attach(e.target.files)} />
        {busy || voice.speaking
          ? <button className="dock-icon bg-[#6e1829]" aria-label="Stop response" title="Stop" onClick={stopReply}><Square size={20} /></button>
          : <button className="dock-icon dock-send" aria-label="Send" title="Send" onClick={submit} disabled={!online || (!text.trim() && !files.length)}><Send size={20} /></button>}
      </div>
      {!claudeOnly && models.filter((m) => m.enabled && !m.name.includes('embed')).length > 1 && (
        <label className="dim flex items-center justify-end gap-2 px-2 pt-1 text-sm">Model
          <select className="select" value={model} onChange={(e) => setModel(e.target.value)}>
            <option value="auto">Automatic</option>
            {models.filter((m) => m.enabled && !m.name.includes('embed')).map((m) => <option key={m.key} value={m.key}>{m.name}{m.local ? '' : ' (cloud)'}</option>)}
          </select>
        </label>
      )}
    </div>
  )
}
