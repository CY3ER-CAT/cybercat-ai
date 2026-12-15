import { invoke, isTauri } from '@tauri-apps/api/core'

let base = 'http://127.0.0.1:8737'
let token = ''

/** The desktop shell hands over the local token. In a dev browser it comes from the URL fragment. */
export async function connect(): Promise<void> {
  if (isTauri()) {
    ;({ url: base, token } = await invoke<{ url: string; token: string }>('connection'))
  } else {
    const given = new URLSearchParams(location.hash.slice(1))
    if (given.get('token')) {
      sessionStorage.token = given.get('token')
      sessionStorage.port = given.get('port') ?? '8737'
      history.replaceState(null, '', location.pathname)
    }
    token = sessionStorage.token ?? ''
    base = `http://127.0.0.1:${sessionStorage.port ?? 8737}`
  }
}

export async function api<T = any>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch(`${base}/api/v1/${path}`, {
    method,
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = data?.detail
    throw new Error(typeof detail === 'string' ? detail : 'That request was not valid')
  }
  return data
}

export function listen(onEvent: (event: any) => void, onState: (online: boolean) => void): () => void {
  let socket: WebSocket
  let closed = false
  let timer = 0
  let lost = 0
  let tries = 0
  const open = async () => {
    await connect().catch(() => {})
    if (closed) return
    socket = new WebSocket(base.replace('http', 'ws') + '/ws')
    socket.onopen = () => {
      socket.send(token)
      clearTimeout(lost)
      lost = 0
      tries = 0
      onState(true)
    }
    socket.onmessage = (message) => onEvent(JSON.parse(message.data))
    socket.onclose = () => {
      if (closed) return
      // Short drops reconnect by themselves; only report one that lasts.
      if (!lost) lost = window.setTimeout(() => onState(false), 4000)
      timer = window.setTimeout(open, tries++ < 20 ? 150 : 1500) // quick at first: the service takes under a second to start
    }
  }
  void open()
  return () => {
    closed = true
    clearTimeout(timer)
    clearTimeout(lost)
    socket?.close()
  }
}
