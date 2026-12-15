import { useEffect, useRef } from 'react'
import { api } from '../api'
import { useStore } from '../store'
import { Button } from './ui'

const RISK = ['', 'Read only', 'Safe', 'Changes files or apps', 'Affects things outside this computer', 'High risk']

export function ApprovalDialog() {
  const approval = useStore((s) => s.approvals[0])
  const waiting = useStore((s) => s.approvals.length)
  const attempt = useStore((s) => s.attempt)
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    if (approval) dialog.current?.showModal?.()
  }, [approval?.id])
  if (!approval) return null
  const decide = (approve: boolean) => attempt(async () => {
    await api(`approvals/${approval.id}`, 'POST', { approve })
    useStore.setState((s) => ({ approvals: s.approvals.filter((a) => a.id !== approval.id) }))
  })
  const cancelTask = () => attempt(async () => {
    const id = useStore.getState().conversation
    await decide(false)
    if (id) await api(`chat/${id}/cancel`, 'POST')
  })
  return (
    <dialog key={approval.id} ref={dialog} className="approval" aria-labelledby="approval-title" onCancel={(e) => e.preventDefault()}>
      <p className="text-sm text-amber-300">Level {approval.level}: {RISK[approval.level]}{waiting > 1 && ` (${waiting - 1} more waiting)`}</p>
      <h2 id="approval-title" className="mt-1 text-lg font-semibold break-words">{approval.action}</h2>
      <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
        {approval.reason && <><dt className="dim">You asked</dt><dd className="line-clamp-3">{approval.reason}</dd></>}
        {approval.target && <><dt className="dim">Target</dt><dd className="break-all">{approval.target}</dd></>}
        {approval.files.length > 0 && <><dt className="dim">Files</dt><dd className="break-all">{approval.files.join(', ')}</dd></>}
        {approval.commands.length > 0 && <><dt className="dim">Command</dt><dd><code className="break-all">{approval.commands.join('\n')}</code></dd></>}
        {approval.expected && <><dt className="dim">Result</dt><dd>{approval.expected}</dd></>}
        <dt className="dim">Requested by</dt><dd>{approval.origin === 'local' ? 'This computer' : `Remote device ${approval.origin.slice(0, 8)}`}</dd>
      </dl>
      {approval.preview && <pre className="code mt-4 max-h-64">{approval.preview}</pre>}
      <p className="dim mt-4 text-sm">Approving covers this one action only.</p>
      <div className="mt-4 flex justify-end gap-2">
        <Button onClick={cancelTask} className="mr-auto">Cancel task</Button>
        <Button onClick={() => decide(false)} autoFocus>Reject</Button>
        <Button kind="primary" onClick={() => decide(true)}>Approve</Button>
      </div>
    </dialog>
  )
}
