// Consumable stock-count shortages waiting for a committee member (never the one who counted).
// Shown on the Consumables tab and on Write-offs & Approvals, where the Committee does all its
// store approvals (2026-12-07). A decision refreshes the sidebar badges.
import React, { useCallback, useEffect, useState } from 'react'
import { AlertTriangle } from 'lucide-react'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { useAuth } from '../../../auth/AuthContext.jsx'
import { confirmDialog, promptDialog, toast } from '../../../components/common/Dialog.jsx'
import { tr, staffName } from '../../../i18n/LanguageContext.jsx'
import { isAdminUser } from './shared.jsx'
import { ApproverNote, canApprove } from '../../../components/admin/CommitteeMemberSelect.jsx'
import { usePushKey } from '../../../hooks/useFocusRow.js'
import { useNavigate } from 'react-router-dom'

const q3 = (n) => (n == null ? '—' : Number(n).toLocaleString('en-IN', { maximumFractionDigits: 3 }))
const errText = (ex, fallback) => tr(getErrorMessage(ex, fallback)).replace(/^Value error, /, '')
const changed = () => window.dispatchEvent(new Event('stores:changed'))

export default function ShortageApprovals({ onDone }) {
  const { user } = useAuth()
  const canDecide = user?.role === 'Committee' || isAdminUser(user)
  const [pending, setPending] = useState([])
  const [loadErr, setLoadErr] = useState('')     // a failed load is shown, never read as "nothing waiting" (2026-12-09)
  const navigate = useNavigate()
  const load = useCallback(() => StoresAPI.countPending().then((r) => {
    const items = r.items || []
    setPending(items); setLoadErr('')
    // An alert about a count shortage that is already decided (QA 2026-12-13, 7-24): it is no longer in
    // this box, so open the item's history on that entry instead of an empty list
    const p = new URLSearchParams(window.location.search)
    const focus = p.get('focus'), item = p.get('item')
    if (window.location.pathname.endsWith('/stores/missing') && focus && item && /^USE-/.test(focus) && !items.some((x) => x.code === focus)) {
      navigate(`/admin/stores/consumables?item=${encodeURIComponent(item)}&q=${encodeURIComponent(focus)}&focus=${encodeURIComponent(focus)}`, { replace: true })
    }
  }).catch((ex) => { setPending([]); setLoadErr(errText(ex, "Couldn't load — check your connection and retry.")) }), [navigate])
  const pushKey = usePushKey()       // an alert opened while already here reloads it (2026-12-10)
  useEffect(() => {
    load()
    window.addEventListener('stores:changed', load)
    return () => window.removeEventListener('stores:changed', load)
  }, [load, pushKey])

  async function decide(p, ok) {
    try {
      if (ok) {
        if (!(await confirmDialog({ title: `${tr('Approve shortage')} — ${p.code}`, confirmLabel: tr('Approve'),
          message: `${tr(p.item)}: ${q3(p.quantity)} ${tr(p.unit || '')} ${tr('comes off the balance.')} ${tr(p.notes || '')}` }))) return
        await StoresAPI.approveShortage(p.id); toast(tr('Approved.'))
      } else {
        const res = await promptDialog({ title: `${tr('Reject shortage')} — ${p.code}`, tone: 'danger', confirmLabel: tr('Reject'),
          fields: [{ k: 'reason', label: tr('Reason'), required: true, placeholder: tr('e.g. Recount tomorrow') }] })
        if (!res) return
        if (res.reason.trim().length < 5) { toast(tr('Enter the reason (at least 5 characters).'), 'error'); return }
        await StoresAPI.rejectShortage(p.id, res.reason.trim()); toast(tr('Rejected.'))
      }
      changed(); onDone?.()
    } catch (ex) { toast(errText(ex, ok ? 'Could not approve.' : 'Could not reject.'), 'error') }
  }

  if (loadErr) return (
    <div className="mb-4 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-[0.8125rem] text-red-700">
      <AlertTriangle size={14} className="inline mr-1" />{tr('Stock count shortages waiting for the committee')}: {loadErr}{' '}
      <button onClick={load} className="underline font-semibold">{tr('Retry')}</button></div>)
  if (!pending.length) return null
  return (
    // compact (2026-12-10): shown only while something waits; one line per shortage
    <div className="mb-3 rounded-lg border border-amber-200 bg-amber-50/70 px-3.5 py-2 text-[0.8125rem]">
      <div className="font-semibold text-amber-900 mb-1"><AlertTriangle size={14} className="inline mr-1" />{tr('Stock count shortages waiting for the committee')} ({pending.length})</div>
      {pending.map((p) => (
        <div key={p.id} data-focus-id={p.code} className="flex flex-wrap items-center gap-x-2 gap-y-1 py-1 px-1.5 -mx-1.5 rounded border-t border-amber-100 first:border-0">
          <span className="font-mono text-[0.8125rem]">{p.code}</span><b>{tr(p.item)}</b>
          <span>{tr('short')} {q3(p.quantity)} {tr(p.unit || '')}</span>
          <span className="text-gray-600 text-[0.8125rem]">{tr(p.notes || '')} — {staffName(p.created_by_name || p.created_by)}</span>
          <ApproverNote row={p} />
          {canDecide && canApprove(user, p, p.created_by) && (
            <span className="ml-auto flex gap-1.5">
              <button onClick={() => decide(p, true)} className="h-7 px-2.5 rounded-lg border border-emerald-300 text-emerald-700 hover:bg-emerald-50 text-[0.75rem] font-semibold">{tr('Approve')}</button>
              <button onClick={() => decide(p, false)} className="h-7 px-2.5 rounded-lg border border-gray-300 text-gray-700 hover:bg-gray-50 text-[0.75rem] font-semibold">{tr('Reject')}</button>
            </span>)}
        </div>))}
    </div>
  )
}
