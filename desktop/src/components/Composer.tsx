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

export function Composer() {
  const { busy, voice, conversation, online, send, attempt, notify } = useStore()
  const [text, setText] = useState('')
  const [model, setModel] = useState('auto')
  const [files, setFiles] = useState<{ name: string; image?: string; text?: string }[]>([])
  const picker = useRef<HTMLInputElement>(null)
  const { data: models } = useData<any[]>('models', [])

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
  const setVoice = (mode: string) => attempt(async () => {
    const status = await api('voice', 'POST', { mode, conversation_id: conversation })
    useStore.setState({ voice: status })
  })
  const stop = () => attempt(async () => {
    await api('voice/interrupt', 'POST')
    if (conversation) await api(`chat/${conversation}/cancel`, 'POST')
  })

  return (
    <footer className="border-t border-line px-4 py-3">
      {files.length > 0 && (
        <ul className="mb-2 flex flex-wrap gap-2">
          {files.map((f, i) => <li key={i}><button className="chip" aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((_, n) => n !== i))}>{f.name} ×</button></li>)}
        </ul>
      )}
      <div className="flex items-end gap-2">
        <button className="icon" aria-label="Attach files" onClick={() => picker.current?.click()}><Paperclip size={18} /></button>
        <input ref={picker} type="file" multiple hidden onChange={(e) => attach(e.target.files)} />
        <textarea
          className="field max-h-40 min-h-11 flex-1 resize-none" rows={1} value={text} aria-label="Message"
          placeholder={online ? 'Message CY3ER CAT in English or Tamil' : 'Waiting for the service...'} disabled={!online}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void submit() }
          }}
        />
        <button className={`icon ${voice.microphone_active ? 'icon-live' : ''}`} aria-pressed={voice.mode !== 'off'}
          aria-label={voice.mode === 'off' ? 'Start voice conversation' : 'Turn microphone off'}
          onClick={() => setVoice(voice.mode === 'off' ? 'conversation' : 'off')}>
          {voice.mode === 'off' ? <MicOff size={18} /> : <Mic size={18} />}
        </button>
        {busy || voice.speaking
          ? <button className="icon icon-danger" aria-label="Stop response" onClick={stop}><Square size={18} /></button>
          : <button className="icon icon-primary" aria-label="Send" onClick={submit} disabled={!online || (!text.trim() && !files.length)}><Send size={18} /></button>}
      </div>
      <div className="mt-2 flex items-center justify-between gap-3 text-sm">
        <label className="dim flex items-center gap-2">Model
          <select className="select" value={model} onChange={(e) => setModel(e.target.value)}>
            <option value="auto">Automatic</option>
            {models.filter((m) => m.enabled && !m.name.includes('embed')).map((m) => <option key={m.key} value={m.key}>{m.name}{m.local ? '' : ' (cloud)'}</option>)}
          </select>
        </label>
        {voice.microphone_active && <span className="flex items-center gap-2 text-cyan-300"><span className="live-dot" />Microphone on{voice.mode === 'wake' && ': say "Hey Cyber Cat"'}</span>}
      </div>
    </footer>
  )
}
