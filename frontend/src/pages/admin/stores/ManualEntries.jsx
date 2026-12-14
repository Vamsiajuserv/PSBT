import React, { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useFocusRow, usePushKey } from '../../../hooks/useFocusRow.js'
import { Plus, X, CheckCircle2, XCircle, Tag, Search, RotateCcw } from 'lucide-react'
import { PageTitle, Pill, Pager, fmtStamp, fmtDate, FilterPanel } from '../../../components/admin/ui.jsx'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { useAuth } from '../../../auth/AuthContext.jsx'
import { TableStates } from '../../../components/common/states.jsx'
import { Select, NumberField, DateField } from '../../../components/common/Field.jsx'
import { confirmDialog, promptDialog, toast } from '../../../components/common/Dialog.jsx'
import { T, tr, personName, useLang } from '../../../i18n/LanguageContext.jsx'
import { TagItemsDrawer, canManageStores, useStoresMeta, staffName } from './shared.jsx'
import ResetButton from '../../../components/common/ResetButton.jsx'
import CommitteeMemberSelect, { ApproverNote, canApprove } from '../../../components/admin/CommitteeMemberSelect.jsx'
import { addDaysISO } from '../../../lib/planTerms.js'
import { validatePhone } from '../../../lib/validation.js'

// One screen for stock that did not come from a donation (Bought Items merged in, 2026-11-16).
// "Temple purchase" is shown as "Bought from a shop": with a bill no. it counts at once (the bill is the
// proof); without a bill — and every other source — a committee member verifies it.
const BOUGHT = 'Temple purchase'
const SOURCES = [BOUGHT, 'Opening balance (physical count)', 'Old stock in store', 'Received without receipt', 'Other']
const sourceLabel = (s) => (s === BOUGHT ? 'Bought from a shop' : s)
const todayIST = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
const BILL_BACK_DAYS = 30            // a bill date at most 30 days back (client, 2026-12-10)
const SIZE = 25
const NO_FILTER = { status: '', q: '', category_id: '', source: '', date_from: '', date_to: '' }
const STATUS_TONE = { 'Pending Verification': 'amber', Verified: 'green', Rejected: 'red' }
const errText = (ex, fallback) => tr(getErrorMessage(ex, fallback)).replace(/^Value error, /, '')
const empty = () => ({ category_id: '', quantity: '', source: SOURCES[0], donor_name: '', donor_mobile: '', location_id: '', reason: '', expiry_date: '',
  shop_name: '', bill_no: '', bill_date: todayIST(), bill_amount: '', committee_member_id: '' })

export default function ManualEntries() {
  const { user } = useAuth()
  const { lang } = useLang()
  const canWrite = canManageStores(user)   // Store Manager + Administrator (2026-11-16)
  const isCommittee = user?.role === 'Committee' || ['Admin', 'Administrator'].includes(user?.role)
  const { categories, activeLocations } = useStoresMeta()
  // Tagged items are then tagged piece by piece; Quantity items just add to the Consumables balance
  const material = categories.filter((c) => c.tracking === 'Tagged' || c.tracking === 'Quantity')
  const trackingOf = (cid) => categories.find((c) => c.id === cid)?.tracking
  // ?source=Temple purchase (old "Bought Items" links) or ?status=Pending Verification (the "waiting for
  // committee" links and alerts — 2026-12-08) opens the list already filtered
  const [params] = useSearchParams()
  // an alert opens its entry: ?q=<entry no.>&focus=<entry no.> (2026-12-10) — highlighted, any status
  useFocusRow()
  const pushKey = usePushKey()
  const start = { ...NO_FILTER, ...(SOURCES.includes(params.get('source')) && { source: params.get('source') }),
    ...(params.get('status') in STATUS_TONE && { status: params.get('status') }), ...(params.get('q') && { q: params.get('q') }) }
  const [f, setF] = useState(start)
  const [applied, setApplied] = useState(start)
  // an alert clicked while already here applies its filter (2026-12-08) — even the same one again (2026-12-10)
  const urlStatus = params.get('status')
  const urlQ = params.get('q')
  useEffect(() => {
    if (urlStatus in STATUS_TONE || urlQ) {
      const z = { ...NO_FILTER, ...(urlStatus in STATUS_TONE && { status: urlStatus }), ...(urlQ && { q: urlQ }) }
      setF(z); setApplied(z); setPage(1)
    }
  }, [urlStatus, urlQ, pushKey]) // eslint-disable-line react-hooks/exhaustive-deps
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState(0)
  const [rows, setRows] = useState([])
  // Actions only when some row on this page has one — no empty column for a view-only role (2026-12-08) nor for
  // the Committee on a page with nothing waiting (QA 2026-12-13, 5-20)
  const canVerifyRow = (m) => isCommittee && m.status === 'Pending Verification' && canApprove(user, m, m.created_by)
  const canTagRow = (m) => canWrite && m.status === 'Verified' && trackingOf(m.category_id) === 'Tagged' && !m.tagging?.complete
  const rowActs = rows.some((m) => canVerifyRow(m) || canTagRow(m))
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')
  const [drawer, setDrawer] = useState(null)
  const [saving, setSaving] = useState(false)
  const busy = useRef(false)                    // one click saves once
  const [err, setErr] = useState('')
  const [tagging, setTagging] = useState(null)
  // ?new=1 opens the form at once (2026-12-07; no screen links to it since 2026-12-08 — kept for bookmarks)
  const [, setParams] = useSearchParams()
  useEffect(() => {
    if (params.get('new') === '1' && canWrite) { setDrawer(empty()); setParams((p) => { p.delete('new'); return p }, { replace: true }) }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const load = useCallback(() => {
    setLoading(true); setLoadErr('')
    const params = Object.fromEntries(Object.entries(applied).filter(([, v]) => v !== ''))
    return StoresAPI.manual({ ...params, page, size: SIZE }).then((r) => { setRows(r.items || []); setTotal(r.total ?? (r.items || []).length) })
      .catch((ex) => { setLoadErr(errText(ex, "Couldn't load — check your connection and retry.")); setRows([]); setTotal(0) })
      .finally(() => setLoading(false))
  }, [applied, page])
  const apply = (z) => { setF(z); setPage(1); setApplied(z) }
  const filtered = Object.values(applied).some((v) => v !== '')
  useEffect(() => { load() }, [load])

  const cat = material.find((c) => String(c.id) === String(drawer?.category_id))
  const isQty = cat?.tracking === 'Quantity'
  async function save(e) {
    e.preventDefault()
    if (busy.current) return
    const bought = drawer.source === BOUGHT
    // every field checked here first (form rules, 2026-12-09); the server refuses the same
    const q = Number(drawer.quantity)
    const problem = !cat ? tr('Choose a material item from Donation Master.')
      : !(q > 0) ? tr('Enter a quantity above zero.')
      : !isQty && !cat.weight && !Number.isInteger(q) ? tr('Enter a whole number of pieces.')
      : !isQty && !drawer.location_id ? tr('Choose the store location for these pieces.')
      : isQty && drawer.expiry_date && drawer.expiry_date < todayIST() ? tr('This stock is already past its best-before date — do not add it to stock.')
      : bought && drawer.bill_date && drawer.bill_date > todayIST() ? tr('The bill date cannot be in the future.')
      : bought && drawer.bill_date && drawer.bill_date < addDaysISO(todayIST(), -BILL_BACK_DAYS) ? tr('The bill date can be at most {n} days back.').replace('{n}', BILL_BACK_DAYS)
      : !bought && drawer.donor_mobile.trim() && !validatePhone(drawer.donor_mobile.trim()).valid ? validatePhone(drawer.donor_mobile.trim()).error
      : !bought && drawer.reason.trim().length < 5 ? tr('Enter the reason (at least 5 characters).')
      // without a bill no.: ONE committee member verifies it (2026-12-10)
      : !(bought && drawer.bill_no.trim()) && !drawer.committee_member_id ? tr('Choose the committee member who will verify this entry.') : ''
    if (problem) { setErr(problem); return }
    busy.current = true; setSaving(true); setErr('')
    try {
      const m = await StoresAPI.createManual({
        category_id: Number(drawer.category_id), quantity: Number(drawer.quantity), source: drawer.source,
        donor_name: drawer.donor_name.trim() || null, donor_mobile: drawer.donor_mobile.trim() || null,
        location_id: isQty ? null : Number(drawer.location_id), reason: drawer.reason.trim() || null,
        expiry_date: isQty && drawer.expiry_date ? drawer.expiry_date : null,
        committee_member_id: !(bought && drawer.bill_no.trim()) ? Number(drawer.committee_member_id) : null,
        ...(bought ? { shop_name: drawer.shop_name.trim() || null, bill_no: drawer.bill_no.trim() || null,
          // the bill date is kept with or without a bill no. (QA 2026-12-13, 5-15: it was dropped silently)
          bill_date: drawer.bill_date || null, bill_amount: drawer.bill_amount !== '' ? Number(drawer.bill_amount) : null } : {}),
      })
      toast(m.status === 'Verified' ? `${m.code}: ${isQty ? tr('added to Consumables.') : tr('saved — now give each piece its ID.')}`
        : `${m.code} ${tr('sent to the committee for verification.')}`)
      if (m.status === 'Verified' && !isQty) setTagging({ type: 'Manual', id: m.id })
      setDrawer(null); load()
    } catch (ex) { setErr(errText(ex, 'Could not save the entry.')) }
    finally { busy.current = false; setSaving(false) }
  }

  async function verify(m) {
    const ok = await confirmDialog({ title: `${tr('Verify')} ${m.code}`, confirmLabel: tr('Verify'),
      message: `${tr(m.item_name)} · ${m.quantity} ${tr(m.unit || '')} — ${tr(m.reason)}. ${tr('After verification the pieces can be tagged and counted in stock.')}` })
    if (!ok) return
    try { await StoresAPI.verifyManual(m.id); toast(tr('Verified.')); load() }
    catch (ex) { toast(errText(ex, 'Could not verify.'), 'error') }
  }
  async function reject(m) {
    const res = await promptDialog({ title: `${tr('Reject')} ${m.code}`, tone: 'danger', confirmLabel: tr('Reject'),
      fields: [{ k: 'reason', label: tr('Reason'), required: true }] })
    if (!res) return
    try { await StoresAPI.rejectManual(m.id, res.reason.trim()); toast(tr('Rejected.')); load() }
    catch (ex) { toast(errText(ex, 'Could not reject.'), 'error') }
  }

  return (
    <div>
      <PageTitle title={tr('Purchased Items')} subtitle={tr('Stock bought or entered without a donation.')}
        help={tr('With a bill no.: counted at once. Without a bill: a committee member verifies it first.')}
        actions={canWrite && <button onClick={() => { setErr(''); setDrawer(empty()) }} className="btn-maroon !py-2.5"><Plus size={16} />{' '}<T>Add Purchased Item</T></button>} />
      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        <FilterPanel>
        {/* 2026-12-11: no field labels (each box says "All statuses", "From"…); row 1 = search + status, item,
            source; row 2 = the two dates together with Apply / Clear — nothing left alone on a line */}
        <form onSubmit={(e) => { e.preventDefault(); apply(f) }} className="px-5 py-3 flex flex-wrap items-center gap-2 border-b border-gray-100">
          <div className="relative w-full sm:w-auto sm:flex-1 sm:min-w-[14rem]"><Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" aria-hidden="true" />
            <input className="input !pl-9" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} aria-label={tr('Search entry, item, donor or reason')}
              title={tr('Search entry, item, donor or reason')} placeholder={tr('MSE-0004, pancha, shop…')} /></div>
          <div className="w-full sm:w-[11rem]"><Select className="input" aria-label={tr('Status')} title={tr('Status')} value={f.status} onChange={(e) => apply({ ...f, status: e.target.value })}>
            <option value="">{tr('All Status')}</option>{Object.keys(STATUS_TONE).map((x) => <option key={x} value={x}>{tr(x)}</option>)}</Select></div>
          <div className="w-full sm:w-[10rem]"><Select className="input" aria-label={tr('Item')} title={tr('Item')} value={f.category_id} onChange={(e) => setF({ ...f, category_id: e.target.value })}><option value="">{tr('All items')}</option>
            {material.map((c) => <option key={c.id} value={c.id}>{tr(c.name)}</option>)}</Select></div>
          <div className="w-full sm:w-[11rem]"><Select className="input" aria-label={tr('Source')} title={tr('Source')} value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })}><option value="">{tr('All sources')}</option>
            {SOURCES.map((x) => <option key={x} value={x}>{tr(sourceLabel(x))}</option>)}</Select></div>
          <div className="basis-full h-0" aria-hidden="true" />
          <div className="w-full sm:w-auto flex items-center gap-1.5" role="group" aria-label={tr('Entered from')}>
            <span className="text-[0.8125rem] text-gray-500 whitespace-nowrap"><T>Entered</T></span>
            <div className="flex-1 sm:flex-none sm:w-[8.5rem]"><DateField value={f.date_from} max={f.date_to || undefined} placeholder={tr('From')} title={tr('Entered from')} onChange={(e) => setF({ ...f, date_from: e.target.value })} className="input" /></div>
            <span className="text-gray-400" aria-hidden="true">–</span>
            <div className="flex-1 sm:flex-none sm:w-[8.5rem]"><DateField value={f.date_to} min={f.date_from || undefined} placeholder={tr('To')} title={tr('To')} onChange={(e) => setF({ ...f, date_to: e.target.value })} className="input" /></div>
          </div>
          <div className="flex gap-2 shrink-0">
            <button className="btn-maroon !py-2.5"><Search size={14} />{' '}<T>Apply</T></button>
            <button type="button" onClick={() => apply(NO_FILTER)} className="btn-outline !py-2.5"><RotateCcw size={14} />{' '}<T>Clear</T></button>
          </div>
        </form>
        </FilterPanel>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
              <th className="px-4 py-3 font-semibold">{tr('Entry')}</th><th className="px-4 py-3 font-semibold">{tr('Item')}</th>
              <th className="px-4 py-3 font-semibold">{tr('Source')}</th><th className="px-4 py-3 font-semibold">{tr('Reason')}</th>
              <th className="px-4 py-3 font-semibold">{tr('Status')}</th>{rowActs && <th className="px-4 py-3 font-semibold">{tr('Actions')}</th>}
            </tr></thead>
            <tbody className="divide-y divide-gray-100">
              {rows.map((m) => (
                <tr key={m.id} data-focus-id={m.code} className="hover:bg-gray-50/60 align-top">
                  <td className="px-4 py-3"><div className="font-mono text-[0.78rem]">{m.code}</div><div className="text-[0.6875rem] text-gray-400">{staffName(m.created_by_name || m.created_by)} · {fmtStamp(m.created_at)}</div></td>
                  <td className="px-4 py-3"><div className="font-semibold text-gray-800">{tr(m.item_name)}</div><div className="text-[0.75rem] text-gray-500">{m.quantity} {tr(m.unit || '')} · {tr(m.location || '—')}</div>
                    {m.expiry_date && <div className="text-[0.6875rem] text-amber-700">{tr('Expiry date')} {fmtDate(m.expiry_date)}</div>}</td>
                  <td className="px-4 py-3 text-gray-700">{tr(sourceLabel(m.source))}{m.donor_name && <div className="text-[0.75rem] text-gray-500">{personName({ name: m.donor_name }, lang)}</div>}
                    {m.source === BOUGHT && (m.shop_name || m.bill_no) && <div className="text-[0.75rem] text-gray-500">{[m.shop_name, m.bill_no && `${tr('Bill')} ${m.bill_no}`, m.bill_amount != null && `₹${Number(m.bill_amount).toLocaleString('en-IN')}`].filter(Boolean).join(' · ')}</div>}</td>
                  <td className="px-4 py-3 text-gray-700 max-w-[18rem]">{tr(m.reason)}</td>
                  <td className="px-4 py-3"><Pill tone={STATUS_TONE[m.status]}>{tr(m.status)}</Pill>
                    {m.verified_by && <div className="text-[0.6875rem] text-gray-500 mt-1">{staffName(m.verified_by_name || m.verified_by)}</div>}
                    {m.status === 'Pending Verification' && <ApproverNote row={m} className="mt-1" />}
                    {m.rejection_reason && <div className="text-[0.6875rem] text-red-600 mt-1">{tr(m.rejection_reason)}</div>}
                    {m.tagging && <div className={`text-[0.6875rem] mt-1 ${m.tagging.complete ? 'text-emerald-700' : 'text-amber-700'}`}>
                      {m.tagging.complete ? `✓ ${tr('All tagged')}` : `${tr('Tagged')} ${m.tagging.done} / ${m.tagging.needed}`}</div>}</td>
                  {rowActs && (
                  <td className="px-4 py-3"><div className="flex gap-1.5 flex-nowrap">
                    {canVerifyRow(m) && (<>
                      <button onClick={() => verify(m)} title={tr('Verify')} aria-label={tr('Verify')} className="w-8 h-8 grid place-items-center rounded-lg border border-emerald-200 text-emerald-700 hover:bg-emerald-50"><CheckCircle2 size={15} /></button>
                      <button onClick={() => reject(m)} title={tr('Reject')} aria-label={tr('Reject')} className="w-8 h-8 grid place-items-center rounded-lg border border-red-200 text-red-600 hover:bg-red-50"><XCircle size={15} /></button>
                    </>)}
                    {canTagRow(m) && <button onClick={() => setTagging({ type: 'Manual', id: m.id })} title={tr('Tag items')} aria-label={tr('Tag items')} className="w-8 h-8 grid place-items-center rounded-lg border border-maroon-200 text-maroon-700 hover:bg-maroon-50"><Tag size={15} /></button>}
                  </div></td>)}
                </tr>
              ))}
              {rows.length === 0 && <TableStates colSpan={rowActs ? 6 : 5} loading={loading} error={loadErr} onRetry={load}
                empty={filtered ? tr('No entries match these filters.') : tr('No purchased items.')} />}
            </tbody>
          </table>
        </div>
        <div className="px-5 py-3.5 border-t border-gray-100 flex items-center justify-between">
          <Pager page={page} size={SIZE} total={total} onPage={setPage} unit={tr('entries')} />
        </div>
      </div>

      {drawer && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="absolute inset-0 bg-black/30" onClick={() => !saving && setDrawer(null)} />
          <form onSubmit={save} className="relative w-full max-w-md bg-white h-full overflow-y-auto shadow-2xl flex flex-col">
            <div className="px-6 py-5 border-b border-gray-100 flex items-start justify-between">
              <div><h3 className="font-serif text-xl font-bold text-maroon-800"><T>Add Purchased Item</T></h3>
                {/* bought with a bill no. counts at once — only the rest waits for the committee (2026-12-07) */}
                <p className="text-[0.8125rem] text-gray-500 mt-0.5">{drawer.source === BOUGHT && drawer.bill_no.trim()
                  ? tr('For items with no donation receipt. With a bill no. it counts at once — the bill is the proof.')
                  : tr('For items with no donation receipt. A committee member verifies it before it counts.')}</p></div>
              <button type="button" disabled={saving} onClick={() => setDrawer(null)} className="text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={20} /></button>
            </div>
            <div className="px-6 py-5 space-y-4 flex-1">
              <div><label className="label"><T>Item type *</T></label>
                <Select required className="input" value={drawer.category_id} onChange={(e) => setDrawer({ ...drawer, category_id: e.target.value })}>
                  <option value="">{tr('Select')}</option>{material.map((c) => <option key={c.id} value={c.id}>{tr(c.name)} ({c.tracking === 'Tagged' ? c.id_prefix : tr('Quantity')})</option>)}
                </Select></div>
              <div><label className="label">{isQty ? `${tr('Quantity')} (${tr(cat.unit || '')}) *` : cat?.weight ? <T>Total weight (g) *</T> : <T>Number of pieces *</T>}</label>
                <NumberField required min="0" step={cat?.weight || isQty ? '0.001' : '1'} value={drawer.quantity} onChange={(e) => setDrawer({ ...drawer, quantity: e.target.value })} /></div>
              <div><label className="label"><T>Source *</T></label>
                <Select className="input" value={drawer.source} onChange={(e) => setDrawer({ ...drawer, source: e.target.value })}>{SOURCES.map((s) => <option key={s} value={s}>{tr(sourceLabel(s))}</option>)}</Select></div>
              {drawer.source === BOUGHT ? (
                <div className="rounded-lg border border-gray-200 p-3 space-y-3">
                  <div><label className="label"><T>Shop name</T></label>
                    <input className="input" maxLength={120} value={drawer.shop_name} onChange={(e) => setDrawer({ ...drawer, shop_name: e.target.value })} placeholder={tr('e.g. Sri Rama Stores')} /></div>
                  <div className="grid grid-cols-2 gap-3">
                    <div><label className="label"><T>Bill no.</T></label>
                      <input className="input" maxLength={60} value={drawer.bill_no} onChange={(e) => setDrawer({ ...drawer, bill_no: e.target.value })} /></div>
                    <div><label className="label"><T>Bill date</T></label>
                      <DateField min={addDaysISO(todayIST(), -BILL_BACK_DAYS)} max={todayIST()} value={drawer.bill_date} onChange={(e) => setDrawer({ ...drawer, bill_date: e.target.value })} /></div>
                  </div>
                  <div><label className="label"><T>Bill amount (optional)</T></label>
                    <NumberField min="0" step="1" prefix="₹" value={drawer.bill_amount} onChange={(e) => setDrawer({ ...drawer, bill_amount: e.target.value })} /></div>
                  <div className={`text-[0.75rem] rounded px-2.5 py-1.5 ${drawer.bill_no.trim() ? 'bg-emerald-50 text-emerald-800' : 'bg-amber-50 text-amber-800'}`}>
                    {drawer.bill_no.trim() ? tr('With a bill no. it counts at once.') : tr('No bill no.: a committee member verifies it first.')}</div>
                </div>
              ) : (
              <div className="grid grid-cols-2 gap-3">
                <div><label className="label"><T>Donor (optional)</T></label><input className="input" maxLength={120} value={drawer.donor_name} onChange={(e) => setDrawer({ ...drawer, donor_name: e.target.value })} /></div>
                <div><label className="label"><T>Mobile (optional)</T></label><input className="input" inputMode="numeric" maxLength={10} value={drawer.donor_mobile} onChange={(e) => setDrawer({ ...drawer, donor_mobile: e.target.value.replace(/\D/g, '') })} /></div>
              </div>)}
              {isQty && cat?.track_expiry && <div><label className="label">{tr('Expiry date (optional)')}</label>
                <DateField min={new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })} value={drawer.expiry_date} onChange={(e) => setDrawer({ ...drawer, expiry_date: e.target.value })} /></div>}
              {!isQty && <div><label className="label"><T>Store location *</T></label>
                <Select required className="input" value={drawer.location_id} onChange={(e) => setDrawer({ ...drawer, location_id: e.target.value })}>
                  <option value="">{tr('Select')}</option>{activeLocations.map((l) => <option key={l.id} value={l.id}>{tr(l.name)}</option>)}
                </Select></div>}
              <div><label className="label">{drawer.source === BOUGHT ? <T>Note (optional)</T> : <T>Reason *</T>}</label>
                <textarea required={drawer.source !== BOUGHT} minLength={drawer.source === BOUGHT ? undefined : 5} maxLength={500} rows={3} className="input" value={drawer.reason} onChange={(e) => setDrawer({ ...drawer, reason: e.target.value })} placeholder={tr('e.g. Found in store during October audit, not on record')} /></div>
              {!(drawer.source === BOUGHT && drawer.bill_no.trim()) && (
                <CommitteeMemberSelect label="Committee member to verify *" value={drawer.committee_member_id}
                  onChange={(v) => setDrawer({ ...drawer, committee_member_id: v })} />)}
              <div className="text-[0.75rem] text-gray-600 bg-blue-50/60 border border-blue-100 rounded-lg px-3 py-2"><T>Oil, ghee, rice already in store: choose "Opening balance (physical count)".</T></div>
            </div>
            {/* Reset · Save / Send for verification (form rules, 2026-12-09): no Cancel — the drawer's X closes it */}
            <div className="px-6 py-4 border-t border-gray-100 sticky bottom-0 bg-white">
              {err && <div className="text-[0.75rem] text-red-600 mb-2">{err}</div>}
              <div className="flex gap-3">
              {/* Reset (client, 2026-11-20): back to a freshly opened entry */}
              <ResetButton onReset={() => { setDrawer(empty()); setErr('') }} disabled={saving} className="justify-center !px-3 shrink-0" />
              <button disabled={saving} className="btn-maroon flex-1 justify-center disabled:opacity-60">{saving ? tr('Saving…') : drawer.source === BOUGHT && drawer.bill_no.trim() ? <T>Save</T> : <T>Send for verification</T>}</button>
              </div>
            </div>
          </form>
        </div>
      )}
      {tagging && <TagItemsDrawer source={tagging} onClose={() => { setTagging(null); load() }} />}
    </div>
  )
}
