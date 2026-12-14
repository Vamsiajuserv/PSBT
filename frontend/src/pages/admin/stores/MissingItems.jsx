import React, { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useFocusRow, usePushKey } from '../../../hooks/useFocusRow.js'
import { SearchX, Hourglass, CheckCircle2, XCircle, Search, RotateCcw, X } from 'lucide-react'
import { PageTitle, Pill, Pager, inr, fmtDate, fmtStamp, num, FilterPanel, parseAsUTC } from '../../../components/admin/ui.jsx'
import TabBar from '../../../components/common/TabBar.jsx'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { useAuth } from '../../../auth/AuthContext.jsx'
import { TableStates } from '../../../components/common/states.jsx'
import { Select, DateField } from '../../../components/common/Field.jsx'
import { promptDialog, confirmDialog, toast } from '../../../components/common/Dialog.jsx'
import { T, tr, personName, useLang, gramUnit } from '../../../i18n/LanguageContext.jsx'
import ShortageApprovals from './ShortageApprovals.jsx'
import { ApproverNote, canApprove, memberField } from '../../../components/admin/CommitteeMemberSelect.jsx'
import { itemPath, canFollowMissing, canDecideLost, staffName, useStoresMeta, piecesText } from './shared.jsx'

const qty = (n) => Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 3 })
const errText = (ex, fallback) => tr(getErrorMessage(ex, fallback)).replace(/^Value error, /, '')
const changed = () => window.dispatchEvent(new Event('stores:changed'))
const SIZE = 25
const NO_FILTER = { q: '', kind: '', category_id: '', location_id: '', date_from: '', date_to: '' }
const CASE_TONE = { Missing: 'red', 'Write-off requested': 'amber', 'Change requested': 'amber', Found: 'green', Lost: 'gray', Rejected: 'green', Approved: 'green' }
// Damaged: a write-off asked for; Correction / Weight: a change to a gold / silver piece (2026-11-15)
const KIND_LABEL = { Damaged: 'Damaged', Correction: 'Gold / silver correction', Weight: 'Weight changed on return' }
const isChange = (c) => c.kind === 'Correction' || c.kind === 'Weight'
const isMissing = (c) => !c.kind || c.kind === 'Missing'
// An approved damaged write-off is stored as "Lost": shown as what it is (2026-12-07)
const statusLabel = (c) => (c.status === 'Lost' ? (c.kind === 'Damaged' ? 'Written off (damaged)' : 'Written off (lost)') : c.status)

// Write-offs & Approvals (was Missing Items): every store decision the Committee makes — a damaged or lost
// piece to write off, a gold / silver change, a consumable count shortage — approved by someone other than
// whoever asked. Missing pieces are followed up here too: Found → back In Store, or Report lost.
export default function MissingItems() {
  const { user } = useAuth()
  const { lang } = useLang()
  const canFollow = canFollowMissing(user)
  const canDecide = canDecideLost(user)
  const rowActs = canFollow || canDecide        // no empty Actions column for a view-only role (2026-12-08)
  const { categories, locations, activeLocations } = useStoresMeta()
  const tagged = categories.filter((c) => c.tracking === 'Tagged')
  // An alert opens its piece: ?q=<piece ID>&focus=<piece ID> (or ?focus=<count no.> for a consumable count
  // shortage above the list) — also when clicked while already here (2026-12-10)
  useFocusRow()
  const pushKey = usePushKey()
  const [params] = useSearchParams()
  const fromUrl = () => ({ ...NO_FILTER, q: params.get('q') || '' })
  const [tab, setTab] = useState('open')
  const [part, setPart] = useState('')            // Open only: '' all | awaiting | missing (the chips, 2026-12-11)
  const [f, setF] = useState(fromUrl)
  const [applied, setApplied] = useState(fromUrl)
  const [page, setPage] = useState(1)
  useEffect(() => {
    if (!pushKey) return
    const z = fromUrl(); setTab('open'); setPart(''); setF(z); setPage(1); setApplied(z)
  }, [pushKey]) // eslint-disable-line react-hooks/exhaustive-deps
  const [total, setTotal] = useState(0)
  const [rows, setRows] = useState([])
  const [sum, setSum] = useState(null)
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')
  const [foundFor, setFoundFor] = useState(null)   // { case, location_id, note }
  const [saving, setSaving] = useState(false)
  const busy = useRef(false)                        // one click saves once

  const load = useCallback(() => {
    setLoading(true); setLoadErr('')
    const params = Object.fromEntries(Object.entries(applied).filter(([, v]) => v !== ''))
    const status = tab === 'open' ? (part || 'open') : 'closed'
    Promise.all([StoresAPI.missing({ ...params, status, page, size: SIZE }), StoresAPI.missingSummary()])
      .then(([d, s]) => {
        setRows(d.items || []); setTotal(d.total ?? (d.items || []).length); setSum(s)
        // an alert opened after the piece was already decided: its row is in Closed, not Open (2026-12-11)
        if (!(d.items || []).length && status === 'open' && applied.q && new URLSearchParams(window.location.search).get('focus')) setTab('closed')
      })
      .catch((ex) => { setRows([]); setTotal(0); setLoadErr(errText(ex, 'Could not load the write-offs and approvals.')) })
      .finally(() => setLoading(false))
  }, [tab, part, applied, page])
  useEffect(() => { load() }, [load])
  const apply = (z) => { setF(z); setPage(1); setApplied(z) }
  // Open / Closed, a chip, or Clear (z): the filters typed but not applied are kept unless cleared
  const showList = (t, p, z) => { setTab(t); setPart(t === 'open' ? p : ''); setPage(1); if (z) apply(z) }
  const filtered = Object.values(applied).some((v) => v !== '')
  const done = (msg) => { toast(msg); changed(); load() }

  async function found(e) {
    e.preventDefault()
    if (busy.current || !foundFor.location_id) return
    busy.current = true; setSaving(true)
    try {
      await StoresAPI.markFound(foundFor.case.id, { location_id: Number(foundFor.location_id), note: foundFor.note.trim() || null })
      setFoundFor(null); done(`${foundFor.case.tag_id}: ${tr('found — back in store.')}`)
    } catch (ex) { toast(errText(ex, 'Could not mark this piece found.'), 'error') }
    finally { busy.current = false; setSaving(false) }
  }
  async function reportLost(c) {
    const res = await promptDialog({ title: `${tr('Report lost')} — ${c.tag_id}`, tone: 'danger', confirmLabel: tr('Send to committee'),
      message: tr('The committee decides. The piece stays Missing until they approve the write-off.'),
      fields: [{ k: 'reason', label: tr('Reason'), required: true, placeholder: tr('e.g. Not found after 2 checks') },
        await memberField(lang)] })      // ONE member decides it (2026-12-10)
    if (!res) return
    if (res.reason.trim().length < 5) { toast(tr('Enter the reason (at least 5 characters).'), 'error'); return }
    if (!res.committee_member_id) { toast(tr('Choose the committee member who will approve the write-off.'), 'error'); return }
    try { await StoresAPI.reportLost(c.id, res.reason.trim(), Number(res.committee_member_id)); done(`${c.tag_id}: ${tr('write-off sent to the committee.')}`) }
    catch (ex) { toast(errText(ex, 'Could not send the write-off.'), 'error') }
  }
  async function approve(c) {
    const ok = await confirmDialog({ title: `${tr(isChange(c) ? 'Approve change' : 'Approve write-off')} — ${c.tag_id}`, tone: 'danger', confirmLabel: tr('Approve'),
      message: isChange(c) ? `${tr(c.item_name)} — ${tr(c.report_reason)}. ${tr('The new value is saved on the piece.')}`
        : `${tr(c.item_name)}${piecesText(c)}${c.weight_g != null ? ` · ${qty(c.weight_g)} ${gramUnit()}` : ''} · ${inr(c.est_value || 0)} — ${tr(c.report_reason)}. ${c.kind === 'Damaged' ? tr('The piece is written off as damaged.') : tr('The piece is written off as lost.')}` })
    if (!ok) return
    try { await StoresAPI.approveLost(c.id); done(`${c.tag_id}: ${isChange(c) ? tr('change approved.') : c.kind === 'Damaged' ? tr('written off as damaged.') : tr('written off as lost.')}`) }
    catch (ex) { toast(errText(ex, 'Could not approve.'), 'error') }
  }
  async function reject(c) {
    const res = await promptDialog({ title: `${tr(isChange(c) ? 'Reject change' : 'Reject write-off')} — ${c.tag_id}`, confirmLabel: tr('Reject'),
      message: isChange(c) ? tr('The piece keeps its present details.') : c.kind === 'Damaged' ? tr('The piece stays in the store.') : tr('The piece stays Missing and the search goes on.'),
      fields: [{ k: 'reason', label: tr('Reason'), required: true, placeholder: tr('e.g. Search the old shed first') }] })
    if (!res) return
    if (res.reason.trim().length < 5) { toast(tr('Enter the reason (at least 5 characters).'), 'error'); return }
    try { await StoresAPI.rejectLost(c.id, res.reason.trim()); done(`${c.tag_id}: ${isMissing(c) ? tr('write-off rejected — still missing.') : tr('rejected.')}`) }
    catch (ex) { toast(errText(ex, 'Could not reject.'), 'error') }
  }


  return (
    <div>
      <PageTitle title={tr('Write-offs & Approvals')} subtitle={tr('Write-offs and gold / silver changes for approval.')}
        help={tr('The Committee approves or rejects each one.')} />
      {tab === 'open' && <ShortageApprovals />}
      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        {/* 2026-12-11 (client: "filters are bad"): the four number cards went. Row 1 = Open | Closed at the
            left, then the Open list's two parts as chips that filter it (Awaiting committee / Missing now — the
            same counts as before) or the month's closed figures, and the search. Row 2 = the other filters,
            the two dates together, Apply / Clear at its end. On a phone row 2 folds behind "Filters". */}
        <form onSubmit={(e) => { e.preventDefault(); apply(f) }} className="border-b border-gray-100">
          <div className="px-5 pt-4 pb-3 flex flex-wrap items-center gap-2">
            <TabBar size="sm" align="start" className="shrink-0" label={tr('Show')} value={tab} onChange={(k) => showList(k, '')}
              items={[{ value: 'open', label: tr('Open'), count: sum ? num(sum.awaiting_committee + sum.missing_now + (sum.shortages_waiting || 0)) : null }, { value: 'closed', label: tr('Closed') }]} />
            {tab === 'open' ? (
              <div role="group" aria-label={tr('Show')} className="flex flex-wrap items-center gap-2">
                {/* the count shortages waiting in the box above are committee approvals too (QA 2026-12-13, 6-9) */}
                {[['awaiting', Hourglass, '#b45309', 'Awaiting committee', sum ? sum.awaiting_committee + (sum.shortages_waiting || 0) : null, 'Write-offs, gold / silver changes and stock count shortages to approve'],
                  ['missing', SearchX, '#dc2626', 'Missing now', sum?.missing_now, 'Not found yet — keep looking']].map(([k, Icon, color, label, n, hint]) => {
                  const on = part === k
                  return (
                    <button key={k} type="button" aria-pressed={on} title={tr(hint)} onClick={() => showList('open', on ? '' : k)}
                      className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[0.8125rem] font-semibold whitespace-nowrap transition ${on
                        ? 'bg-maroon-700 border-maroon-700 text-cream' : 'bg-white border-gray-200 text-gray-700 hover:border-maroon-300 hover:text-maroon-700'}`}>
                      <Icon size={14} aria-hidden="true" style={on ? undefined : { color }} />{tr(label)}
                      <span className={`min-w-[1.5rem] px-1.5 rounded-full text-[0.75rem] tabular-nums ${on ? 'bg-cream/20' : 'bg-gray-100 text-gray-800'}`}>{n == null ? '—' : num(n)}</span>
                    </button>)
                })}
              </div>
            ) : sum && (
              <span className="text-[0.8125rem] text-gray-600">{tr('This month')}: <b className="text-gray-800 tabular-nums">{num(sum.found_month)}</b> {tr('found')}
                {' · '}<b className="text-gray-800 tabular-nums">{num(sum.lost_month + (sum.damaged_month || 0))}</b> {tr('written off')}
                {' '}({num(sum.lost_month)} {tr('lost')} · {num(sum.damaged_month || 0)} {tr('damaged')})</span>
            )}
            <div className="relative w-full sm:w-auto sm:flex-1 sm:min-w-[14rem] sm:max-w-[22rem] sm:ml-auto">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" aria-hidden="true" />
              <input className="input !pl-9" aria-label={tr('Search ID, item or donor')} value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })}
                placeholder={tr('Search ID, item or donor')} /></div>
          </div>
          <FilterPanel active={[applied.kind, applied.category_id, applied.location_id, applied.date_from, applied.date_to].filter(Boolean).length}>
          <div className="px-5 pb-4 flex flex-wrap items-center gap-2">
            <div className="w-full sm:w-[8.75rem]"><Select className="input" aria-label={tr('Kind')} title={tr('Kind')} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
              <option value="">{tr('All kinds')}</option>
              <option value="Damaged">{tr('Damaged')}</option><option value="Missing">{tr('Missing')}</option><option value="Change">{tr('Gold / silver change')}</option></Select></div>
            <div className="w-full sm:w-[9.5rem]"><Select className="input" aria-label={tr('Item type')} title={tr('Item type')} value={f.category_id} onChange={(e) => setF({ ...f, category_id: e.target.value })}>
              <option value="">{tr('All item types')}</option>{tagged.map((x) => <option key={x.id} value={x.id}>{tr(x.name)}</option>)}</Select></div>
            <div className="w-full sm:w-[8.75rem]"><Select className="input" aria-label={tr('Last place')} title={tr('Last place')} value={f.location_id} onChange={(e) => setF({ ...f, location_id: e.target.value })}>
              <option value="">{tr('All places')}</option>{locations.map((l) => <option key={l.id} value={l.id}>{tr(l.name)}</option>)}</Select></div>
            {/* the date the write-off / change was asked for, or the piece found missing */}
            <div className="w-full sm:w-auto flex items-center gap-1.5">
              <span className="text-[0.8125rem] text-gray-500 whitespace-nowrap"><T>Asked</T></span>
              <div className="flex-1 sm:flex-none sm:w-[8rem]"><DateField value={f.date_from} max={f.date_to || undefined} placeholder={tr('From')} title={tr('Asked from')} onChange={(e) => setF({ ...f, date_from: e.target.value })} className="input" /></div>
              <span className="text-gray-400" aria-hidden="true">–</span>
              <div className="flex-1 sm:flex-none sm:w-[8rem]"><DateField value={f.date_to} min={f.date_from || undefined} placeholder={tr('To')} title={tr('To')} onChange={(e) => setF({ ...f, date_to: e.target.value })} className="input" /></div>
            </div>
            <div className="flex gap-2 shrink-0">
              <button className="btn-maroon !py-2.5"><Search size={14} />{' '}<T>Apply</T></button>
              <button type="button" onClick={() => showList(tab, '', NO_FILTER)} className="btn-outline !py-2.5"><RotateCcw size={14} />{' '}<T>Clear</T></button>
            </div>
          </div>
          </FilterPanel>
        </form>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
              {['ID', 'Item', 'Last place', 'Kind', 'Days', 'Value', 'Status', ...(rowActs ? ['Actions'] : [])].map((h) => <th key={h} className="px-3 py-3 font-semibold whitespace-nowrap">{tr(h)}</th>)}
            </tr></thead>
            <tbody className="divide-y divide-gray-100">
              {rows.map((c) => (
                <tr key={c.id} data-focus-id={c.tag_id} className="hover:bg-gray-50/60 align-top">
                  <td className="px-3 py-3 font-mono text-[0.78rem] whitespace-nowrap"><Link className="text-maroon-700 font-semibold hover:underline" to={itemPath(c.tag_id)}>{c.tag_id}</Link></td>
                  <td className="px-3 py-3"><div className="font-semibold text-gray-800">{tr(c.description || c.item_name)}{piecesText(c)}</div>
                    <div className="text-[0.6875rem] text-gray-500">{[tr(c.item_name), c.weight_g != null ? `${qty(c.weight_g)} ${gramUnit()}` : '', personName({ name: c.donor_name }, lang)].filter(Boolean).join(' · ')}</div></td>
                  <td className="px-3 py-3 text-gray-700">{tr(c.location || '—')}</td>
                  <td className="px-3 py-3 whitespace-nowrap text-[0.8125rem]"><Pill tone={isMissing(c) ? 'red' : 'orange'}>{tr(KIND_LABEL[c.kind] || 'Missing')}</Pill>
                    <div className="text-[0.6875rem] text-gray-500 mt-0.5">{isMissing(c) && c.check_code ? `${c.check_code} · ` : ''}{fmtDate(parseAsUTC(c.missing_since))}</div></td>
                  {/* days missing — only for a piece not found; a write-off or change shows its date only */}
                  <td className="px-3 py-3 tabular-nums">{isMissing(c) && c.status === 'Missing' ? (c.days ?? '—') : '—'}</td>
                  <td className="px-3 py-3 tabular-nums">{c.est_value != null ? inr(c.est_value) : '—'}</td>
                  <td className="px-3 py-3"><Pill tone={CASE_TONE[c.status] || 'gray'}>{tr(statusLabel(c))}</Pill>
                    {['Write-off requested', 'Change requested'].includes(c.status) && <><div className="text-[0.6875rem] text-gray-600 mt-1">{tr(c.report_reason)} — {staffName(c.reported_by)}</div><ApproverNote row={c} /></>}
                    {c.status === 'Approved' && <div className="text-[0.6875rem] text-gray-600 mt-1">{tr(c.report_reason)} — {tr('Approved by')} {staffName(c.decided_by)}</div>}
                    {c.status === 'Missing' && c.decision_note && <div className="text-[0.6875rem] text-amber-700 mt-1">{tr('Write-off rejected')}: {tr(c.decision_note)} — {staffName(c.decided_by)}</div>}
                    {c.status === 'Found' && <div className="text-[0.6875rem] text-gray-600 mt-1">{tr(c.found_location || '')} · {staffName(c.found_by)} · {fmtStamp(c.found_at)}{c.found_note ? ` · ${tr(c.found_note)}` : ''}</div>}
                    {c.status === 'Lost' && <div className="text-[0.6875rem] text-gray-600 mt-1">{tr(c.report_reason)} — {tr('Approved by')} {staffName(c.decided_by)}</div>}
                    {c.status === 'Rejected' && <div className="text-[0.6875rem] text-gray-600 mt-1">{isChange(c) ? tr('Not changed') : tr('Kept in store')}: {tr(c.decision_note)} — {staffName(c.decided_by)}</div>}</td>
                  {rowActs && (
                  <td className="px-3 py-3"><div className="flex flex-wrap items-center gap-1.5">
                    {canFollow && (!c.kind || c.kind === 'Missing') && (c.status === 'Missing' || c.status === 'Write-off requested') && (
                      <button onClick={() => setFoundFor({ case: c, location_id: c.location_id ? String(c.location_id) : '', note: '' })} className="h-8 px-2.5 inline-flex items-center gap-1 rounded-lg border border-emerald-300 text-emerald-700 hover:bg-emerald-50 text-[0.75rem] font-semibold whitespace-nowrap"><CheckCircle2 size={14} />{tr('Found')}</button>)}
                    {canFollow && c.status === 'Missing' && (
                      <button onClick={() => reportLost(c)} className="h-8 px-2.5 inline-flex items-center gap-1 rounded-lg border border-red-200 text-red-600 hover:bg-red-50 text-[0.75rem] font-semibold whitespace-nowrap"><XCircle size={14} />{tr('Report lost')}</button>)}
                    {canDecide && ['Write-off requested', 'Change requested'].includes(c.status) && canApprove(user, c, c.reported_by_user) && (<>
                      <button onClick={() => approve(c)} className="h-8 px-2.5 rounded-lg border border-red-300 text-red-700 hover:bg-red-50 text-[0.75rem] font-semibold">{tr('Approve')}</button>
                      <button onClick={() => reject(c)} className="h-8 px-2.5 rounded-lg border border-gray-300 text-gray-700 hover:bg-gray-50 text-[0.75rem] font-semibold">{tr('Reject')}</button>
                    </>)}
                  </div></td>)}
                </tr>))}
              {rows.length === 0 && <TableStates colSpan={rowActs ? 8 : 7} loading={loading} error={loadErr} onRetry={load}
                empty={filtered ? tr('No pieces match these filters.') : tab === 'open' ? (sum?.shortages_waiting ? tr('Only the stock count shortages above are waiting.') : tr('Nothing is waiting here.')) : tr('No closed cases yet.')} />}
            </tbody>
          </table>
        </div>
        <div className="px-5 py-3.5 border-t border-gray-100 flex items-center justify-between">
          <Pager page={page} size={SIZE} total={total} onPage={setPage} unit={tr('pieces')} />
        </div>
      </div>

      {foundFor && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/40" onClick={() => !saving && setFoundFor(null)} />
          <form onSubmit={found} className="relative bg-white rounded-xl shadow-2xl w-full max-w-md">
            <div className="px-5 py-4 border-b border-gray-100 relative pr-12">
              <button type="button" disabled={saving} onClick={() => setFoundFor(null)} className="absolute right-4 top-4 text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={20} /></button><h3 className="font-serif text-lg font-bold text-maroon-800"><T>Mark found</T> — {foundFor.case.tag_id}</h3>
              <div className="text-[0.75rem] text-gray-500">{tr('Last place')}: {tr(foundFor.case.location || '—')}</div></div>
            <div className="px-5 py-4 space-y-4">
              <div><label className="label"><T>Put back in *</T></label>
                <Select required className="input" value={foundFor.location_id} onChange={(e) => setFoundFor({ ...foundFor, location_id: e.target.value })}>
                  <option value="">{tr('Select')}</option>{activeLocations.map((l) => <option key={l.id} value={l.id}>{tr(l.name)}</option>)}
                </Select></div>
              <div><label className="label"><T>Note</T></label>
                <input className="input" maxLength={200} value={foundFor.note} onChange={(e) => setFoundFor({ ...foundFor, note: e.target.value })} placeholder={tr('e.g. Found behind the cupboard')} /></div>
            </div>
            {/* one main button (form rules, 2026-12-09): no Cancel — the X and a click outside close it */}
            <div className="px-5 py-4 border-t border-gray-100">
              {!foundFor.location_id && <div className="text-[0.6875rem] text-gray-400 text-right mb-2"><T>Choose an active store location.</T></div>}
              <button disabled={saving || !foundFor.location_id} className="btn-maroon w-full justify-center disabled:opacity-60"><CheckCircle2 size={15} className="mr-1" />{saving ? tr('Saving…') : tr('Mark found')}</button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
