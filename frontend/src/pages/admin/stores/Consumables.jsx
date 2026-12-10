import React, { Fragment, useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { X, MinusCircle, BookOpen, CalendarDays, Ban, Printer, Receipt as ReceiptIcon, Trash2, Pencil, AlertTriangle, RotateCcw, ClipboardCheck, ArrowRightLeft, Clock, ChevronRight, ChevronDown } from 'lucide-react'
import { PageTitle, Pill, fmtDate, fmtStamp } from '../../../components/admin/ui.jsx'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { useAuth } from '../../../auth/AuthContext.jsx'
import { TableStates } from '../../../components/common/states.jsx'
import { NumberField, DateField, Combobox, Select } from '../../../components/common/Field.jsx'
import { promptDialog, confirmDialog, toast } from '../../../components/common/Dialog.jsx'
import { T, tr, personName, useLang, getLang } from '../../../i18n/LanguageContext.jsx'
import { canWriteStores, canManageStores, isAdminUser, staffName, storeDetail, sourceRef, sourceSplit, useStoresMeta, StoresTabs } from './shared.jsx'
import { useTemple } from '../../../lib/SiteContext.jsx'
import ShortageApprovals from './ShortageApprovals.jsx'
import ConsumableHistory from './ConsumableHistory.jsx'
import { guardExport } from '../../../lib/exportGuard.js'
import ResetButton from '../../../components/common/ResetButton.jsx'

const PURPOSES = ['Nithya Pooja – Deepam', 'Abhishekam', 'Annadanam', 'Prasadam', 'Festival', 'Homam', 'Other']
const KIND_TONE = { Donation: 'blue', 'Manual entry': 'amber', Use: 'red', Move: 'gray' }
// Where a consumable is kept (2026-11-27): "Oil Room 5 L · Kitchen 3 L"; stock from before then has no location
const placeName = (name) => (name ? tr(name) : tr('No location'))
const whereText = (locs, unit) => (locs || []).map((l) => `${placeName(l.location)} ${q3(l.left)} ${tr(unit || '')}`).join(' · ')
const NONE = 'none'          // the select value for stock with no location
// Where a receipt came from (ledger "Source" filter and pill)
const SOURCES = ['Donated', 'Purchased', 'Opening & other']
const SOURCE_TONE = { Donated: 'blue', Purchased: 'violet', 'Opening & other': 'amber' }
const todayISO = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
const errText = (ex, fallback) => tr(getErrorMessage(ex, fallback)).replace(/^Value error, /, '')
const q3 = (n) => (n == null ? '—' : Number(n).toLocaleString('en-IN', { maximumFractionDigits: 3 }))
const changed = () => window.dispatchEvent(new Event('stores:changed'))   // sidebar badges
// Batch status: Expired / Soon (≤ 7 days) red, Watch (≤ 30 days) amber
const EXP_TONE = { Expired: 'red', Soon: 'red', Watch: 'amber', OK: 'green', 'No date': 'gray' }
const daysText = (b) => (b.days_left == null ? tr('No date') : b.days_left < 0 ? `${tr('Expired')} ${-b.days_left} ${tr('days ago')}`
  : b.days_left === 0 ? tr('Expires today') : `${b.days_left} ${tr('days')}`)
// Ledger rows that never touched the balance (a count shortage awaiting approval or rejected, a cancelled use):
// greyed with their status, as on the History tab (2026-12-09)
const LEDGER_OFF = { Cancelled: 'gray', Rejected: 'gray', 'Pending approval': 'amber' }
export function ExpiryPill({ b }) {
  return <Pill tone={EXP_TONE[b.status] || 'gray'}>{daysText(b)}</Pill>
}

export default function Consumables() {
  const { user } = useAuth()
  const { lang } = useLang()
  const canWrite = canWriteStores(user)
  const isAdmin = canManageStores(user)   // Administrator or Stores Officer: start date, cancel a use
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')
  const [useFor, setUseFor] = useState(null)
  const [ledger, setLedger] = useState(null)
  const NO_LEDGER_FILTER = { q: '', kind: '', source: '', from: '', to: '' }
  const [lf, setLf] = useState(NO_LEDGER_FILTER)    // ledger filters (the whole ledger is loaded; filtered here)
  const [startEdit, setStartEdit] = useState(null)
  const [slip, setSlip] = useState(null)
  // ?tab=batches opens Batches & Expiry (the Overview's "Expiring soon" — 2026-12-07)
  // ?tab=history opens History (client picked design 1, 2026-12-08)
  const [tab, setTab] = useState(() => { const t = new URLSearchParams(window.location.search).get('tab'); return ['batches', 'history'].includes(t) ? t : 'balance' })
  const [moveFor, setMoveFor] = useState(null)   // { item, from, to, quantity, note }
  const [saving, setSaving] = useState(false)    // one click = one Record use / Move (2026-12-09)
  const busy = useRef(false)                     // …even on a fast double click (state is not set yet)
  const [formErr, setFormErr] = useState('')
  const { activeLocations } = useStoresMeta()
  // ▸ Quick look (2026-11-27): an item's row opens in place — who gave it (last 5) beside what it was used for
  const [quick, setQuick] = useState({})          // { category id: ledger | 'loading' | 'error' }
  const fetchQuick = (cid) => StoresAPI.ledger(cid).then((d) => setQuick((q) => (cid in q ? { ...q, [cid]: d } : q)))
    .catch(() => setQuick((q) => (cid in q ? { ...q, [cid]: 'error' } : q)))
  const toggleQuick = (cid) => {
    if (cid in quick) { setQuick(({ [cid]: _, ...rest }) => rest); return }
    setQuick((q) => ({ ...q, [cid]: 'loading' })); fetchQuick(cid)
  }
  // Print the ledger as it is filtered on screen; the Audit Trail records it
  const [printHeading, setPrintHeading] = useState('')
  async function printLedger() {
    const heading = await guardExport({ screen: 'Consumable Ledger', format: 'Print', start: lf.from || undefined, end: lf.to || undefined,
      filters: [['Item', ledger.name], ['Search', lf.q], ['Source', lf.source]].filter(([, v]) => v), count: ledgerView.rows.length, user })
    if (heading == null) return
    setPrintHeading(heading)
    setTimeout(() => window.print(), 50)
  }
  const navigate = useNavigate()

  // Physical count: shortages waiting for a committee member — ShortageApprovals (also on Write-offs & Approvals)
  const load = useCallback(() => {
    setLoading(true); setLoadErr('')
    return StoresAPI.consumables().then((d) => { setData(d); setQuick((q) => { Object.keys(q).forEach((cid) => fetchQuick(Number(cid))); return q }) })
      .catch((ex) => { setLoadErr(errText(ex, "Couldn't load — check your connection and retry.")); setData(null) })
      .finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])
  const openLedger = (cid) => StoresAPI.ledger(cid).then((d) => { if (ledger?.category_id !== d.category_id) setLf(NO_LEDGER_FILTER); setLedger(d) }).catch((ex) => toast(errText(ex, 'Could not load the ledger.'), 'error'))
  // ?item=<category id>&q=DON-… (from a donation in the Donations list) opens that item's ledger on the receipt
  const [params] = useSearchParams()
  useEffect(() => {
    const cid = Number(params.get('item'))
    if (cid) openLedger(cid).then(() => setLf({ ...NO_LEDGER_FILTER, q: params.get('q') || '' }))
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Every field checked here first (form rules, 2026-12-09); the server refuses the same
  const whyCantRecordUse = (u) => {
    const q = Number(u.quantity)
    const max = u.from ? leftAt(u.item, u.from) : u.item.remaining
    return !(q > 0) ? tr('Enter a quantity above zero.')
      : !u.from ? tr('Choose the location it is taken from.')
      : q > max + 1e-9 ? `${tr('Only')} ${q3(max)} ${tr(u.item.unit || '')} ${tr('left')}.`
      : !u.used_on ? tr('Enter the date.')
      : u.used_on > todayISO() ? tr('The date of use cannot be in the future.')
      : data?.start_date && u.used_on < data.start_date ? `${tr('Donations are counted from')} ${fmtDate(data.start_date)}.`
      : !u.purpose.trim() ? tr('Say what it was used for.') : ''
  }
  const moveWhy = (m) => {
    const q = Number(m.quantity)
    const max = m.from ? leftAt(m.item, m.from) : m.item.remaining
    return !m.from ? tr('Choose the location it is taken from.')
      : !m.to ? tr('Choose an active location to move it to.')
      : m.to === m.from ? tr('It is already kept there — choose another location.')
      : !(q > 0) ? tr('Enter a quantity above zero.')
      : q > max + 1e-9 ? `${tr('Only')} ${q3(max)} ${tr(m.item.unit || '')} ${tr('left')}.` : ''
  }
  async function saveUse(e) {
    e.preventDefault()
    if (busy.current) return
    const why = whyCantRecordUse(useFor)
    if (why) { setFormErr(why); return }
    busy.current = true; setSaving(true); setFormErr('')
    try {
      const r = await StoresAPI.recordUse({
        category_id: useFor.item.category_id, quantity: Number(useFor.quantity), purpose: useFor.purpose.trim(),
        issued_to: useFor.issued_to.trim() || null, used_on: useFor.used_on, notes: useFor.notes.trim() || null,
        // stock with no location yet (older stock) is taken from wherever it expires first
        location_id: useFor.from && useFor.from !== NONE ? Number(useFor.from) : null,
      })
      toast(`${r.code}: ${tr('recorded')} · ${q3(r.remaining)} ${tr(r.unit || '')} ${tr('left')}`)
      setUseFor(null); setSlip(r.slip); load(); changed()
    } catch (ex) { setFormErr(errText(ex, 'Could not record the use.')) }
    finally { busy.current = false; setSaving(false) }
  }
  // Move between locations: the balance stays, the best-before dates go with it
  async function saveMove(e) {
    e.preventDefault()
    if (busy.current) return
    const why = moveWhy(moveFor)
    if (why) { setFormErr(why); return }
    busy.current = true; setSaving(true); setFormErr('')
    try {
      const r = await StoresAPI.moveConsumable({ category_id: moveFor.item.category_id, quantity: Number(moveFor.quantity),
        from_location_id: moveFor.from === NONE ? null : Number(moveFor.from), to_location_id: Number(moveFor.to),
        note: moveFor.note.trim() || null })
      toast(`${r.code}: ${tr('moved')} · ${whereText(r.locations, moveFor.item.unit)}`)
      setMoveFor(null); load()
    } catch (ex) { setFormErr(errText(ex, 'Could not move it.')) }
    finally { busy.current = false; setSaving(false) }
  }
  const locKey = (l) => (l.location_id == null ? NONE : String(l.location_id))
  const leftAt = (item, key) => (item.locations || []).find((l) => locKey(l) === key)?.left ?? 0
  const openUse = (i) => setFormErr('') || setUseFor({ item: i, quantity: '', purpose: '', issued_to: '', used_on: todayISO(), notes: '',
    from: (i.locations || []).length === 1 ? locKey(i.locations[0]) : '' })
  const openMove = (i) => setFormErr('') || setMoveFor({ item: i, from: (i.locations || []).length === 1 ? locKey(i.locations[0]) : '', to: '', quantity: '', note: '' })
  const openSlip = (id) => StoresAPI.useSlip(id).then(setSlip).catch((ex) => toast(errText(ex, 'Could not load the issue slip.'), 'error'))
  async function cancelUse(entry) {
    const res = await promptDialog({ title: `${tr('Cancel use')} ${entry.ref}`, tone: 'danger', confirmLabel: tr('Cancel entry'),
      message: tr('The entry stays in the ledger, marked cancelled, and its quantity goes back into stock.'),
      fields: [{ k: 'reason', label: tr('Reason'), required: true, placeholder: tr('e.g. Entered twice by mistake') }] })
    if (!res) return
    if (res.reason.trim().length < 5) { toast(tr('Enter the reason (at least 5 characters).'), 'error'); return }
    try { await StoresAPI.cancelUse(entry.id, res.reason.trim()); toast(tr('Cancelled.')); load(); changed(); openLedger(ledger.category_id) }
    catch (ex) { toast(errText(ex, 'Could not cancel the entry.'), 'error') }
  }
  // Count what is on the shelf: matches / short (committee approves) / extra (manual entry, committee verifies)
  async function countItem(i) {
    const res = await promptDialog({ title: `${tr('Count stock')} — ${tr(i.name)}`, confirmLabel: tr('Save count'),
      message: `${tr('In the book')}: ${q3(i.remaining)} ${tr(i.unit || '')}. ${tr('Enter what is actually there.')}`,
      fields: [{ k: 'counted', label: `${tr('Counted')} (${tr(i.unit || '')})`, type: 'number', prefix: '', required: true },
               { k: 'note', label: tr('Note'), placeholder: tr('e.g. Monthly count, Store Room B') }] })
    if (!res) return
    if (!(Number(res.counted) >= 0) || String(res.counted).trim() === '') { toast(tr('Enter what is actually there.'), 'error'); return }
    try {
      const r = await StoresAPI.countStock(i.category_id, { counted: Number(res.counted), note: (res.note || '').trim() || null })
      toast(r.result === 'Matches' ? tr('The count matches the book.')
        : r.result === 'Short' ? `${r.code}: ${q3(-r.difference)} ${tr(i.unit || '')} ${tr('short — sent to the committee.')}`
          : `${r.code}: ${q3(r.difference)} ${tr(i.unit || '')} ${tr('extra — sent to the committee to verify.')}`)
      load(); changed()
    } catch (ex) { toast(errText(ex, 'Could not save the count.'), 'error') }
  }
  async function writeOff(i) {
    const res = await promptDialog({ title: `${tr('Write off expired')} — ${tr(i.name)}`, tone: 'danger', confirmLabel: tr('Write off'),
      message: `${q3(i.expired_left)} ${tr(i.unit || '')} ${tr('is past its expiry date. It is taken out of stock and shown in the ledger as "Expired — written off".')}`,
      fields: [{ k: 'quantity', label: `${tr('Quantity')} (${tr(i.unit || '')})`, required: true, type: 'number', prefix: '', defaultValue: String(i.expired_left) },
        { k: 'reason', label: tr('Reason'), required: true, placeholder: tr('e.g. Expired, smells bad') }] })
    if (!res) return
    if (!(Number(res.quantity) > 0)) { toast(tr('Enter a quantity above zero.'), 'error'); return }
    if (Number(res.quantity) > i.expired_left + 1e-9) { toast(`${tr('Only')} ${q3(i.expired_left)} ${tr(i.unit || '')} ${tr('is past its expiry date.')}`, 'error'); return }
    if (res.reason.trim().length < 5) { toast(tr('Enter the reason (at least 5 characters).'), 'error'); return }
    try { const r = await StoresAPI.writeOffExpired(i.category_id, { quantity: Number(res.quantity), reason: res.reason.trim() }); toast(`${r.code}: ${tr('written off')}`); load(); changed() }
    catch (ex) { toast(errText(ex, 'Could not write it off.'), 'error') }
  }
  async function saveStart(e) {
    e.preventDefault()
    if (busy.current) return
    if (!startEdit) { toast(tr('Enter the date.'), 'error'); return }
    if (startEdit > todayISO()) { toast(tr('The start date cannot be in the future.'), 'error'); return }
    busy.current = true; setSaving(true)
    try { await StoresAPI.setConsumablesStart(startEdit); toast(tr('Start date saved.')); setStartEdit(null); load() }
    catch (ex) { toast(errText(ex, 'Could not change the start date.'), 'error') }
    finally { busy.current = false; setSaving(false) }
  }

  const items = data?.items || []
  // Ledger filters: the running balance stays the item's real balance on that day
  const ledgerView = (() => {
    if (!ledger) return { rows: [], inSum: 0, outSum: 0 }
    const q = lf.q.trim().toLowerCase()
    const rows = ledger.entries.filter((e) => (!lf.from || (e.date && e.date >= lf.from)) && (!lf.to || (e.date && e.date <= lf.to))
      && (!lf.kind || (lf.kind === 'in' ? e.in != null : e.out != null))
      && (!lf.source || e.source === lf.source)
      && (!q || `${e.ref} ${e.donation_code || ''} ${e.detail || ''} ${e.by || ''}`.toLowerCase().includes(q)))
    const active = rows.filter((e) => e.status === 'Active')
    return { rows, inSum: active.reduce((t, e) => t + (e.in || 0), 0), outSum: active.reduce((t, e) => t + (e.out || 0), 0) }
  })()

  return (
    <div>
      <PageTitle middle={<StoresTabs group="stock" />} title={tr('Consumables')} subtitle={tr('Oil, ghee, rice and other items used in the temple — received, used and what is left.')}
        help={canWrite ? tr('Stock already in the store is entered once as an opening balance (Purchased Items), verified by the committee.') : undefined} />

      <div className="flex flex-wrap items-center gap-1 mb-3">
        {[['balance', 'Balance'], ['history', 'History'], ['batches', 'Batches & Expiry']].map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} className={`px-4 py-2 rounded-lg text-[0.8125rem] font-semibold ${tab === k ? 'bg-maroon-700 text-cream' : 'text-gray-600 hover:bg-gray-100'}`}>{tr(l)}</button>))}
        {data && (
        <div className="ml-auto flex flex-wrap items-center gap-x-2 gap-y-1 text-[0.75rem] text-gray-500">
          <CalendarDays size={13} className="text-blue-600" />
          <span>{tr('Donations are counted from')} <b className="text-gray-700">{fmtDate(data.start_date)}</b></span>
          {isAdminUser(user) && startEdit === null && <button onClick={() => setStartEdit(data.start_date)} className="text-maroon-700 font-semibold hover:underline"><T>Change</T></button>}
          {isAdmin && startEdit !== null && (
            <form onSubmit={saveStart} className="flex items-center gap-2">
              <div className="w-[10rem]"><DateField required max={todayISO()} value={startEdit} onChange={(e) => setStartEdit(e.target.value)} className="input !py-1.5" /></div>
              {/* inline edit with no other way to close it: Cancel stays, left of Save (form rules, 2026-12-09) */}
              <button type="button" disabled={saving} onClick={() => setStartEdit(null)} className="btn-outline !py-1.5 !px-3 text-[0.78rem] disabled:opacity-40"><T>Cancel</T></button>
              <button disabled={saving || !startEdit} className="btn-maroon !py-1.5 !px-3 text-[0.78rem] disabled:opacity-60">{saving ? tr('Saving…') : tr('Save')}</button>
            </form>
          )}
        </div>
        )}
      </div>

      <ShortageApprovals onDone={load} />
      {tab === 'history' ? <ConsumableHistory items={data?.items || []} /> : tab === 'batches' ? <Batches canEdit={isAdmin} /> : (
      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
            <th className="px-4 py-3 font-semibold">{tr('Item')}</th><th className="px-4 py-3 font-semibold">{tr('Unit')}</th>
            <th className="px-4 py-3 font-semibold text-right">{tr('Received')}</th><th className="px-4 py-3 font-semibold text-right">{tr('Used')}</th>
            <th className="px-4 py-3 font-semibold text-right">{tr('Remaining')}</th><th className="px-4 py-3 font-semibold">{tr('Where kept')}</th><th className="px-4 py-3 font-semibold">{tr('Next expiry')}</th><th className="px-4 py-3 font-semibold">{tr('Actions')}</th>
          </tr></thead>
          <tbody className="divide-y divide-gray-100">
            {items.map((i) => (
              <Fragment key={i.category_id}>
              <tr className={i.category_id in quick ? 'bg-maroon-50/30' : 'hover:bg-gray-50/60'}>
                <td className="px-4 py-3"><button type="button" onClick={() => toggleQuick(i.category_id)} aria-expanded={i.category_id in quick}
                    title={tr('Who gave it and what it was used for')} className="inline-flex items-center gap-1 font-semibold text-gray-800 hover:text-maroon-700">
                    {i.category_id in quick ? <ChevronDown size={15} /> : <ChevronRight size={15} />}{tr(i.name)}</button>
                  {i.pending_manual > 0 && <div className="text-[0.6875rem] text-amber-700">{i.pending_manual} {tr('purchased item(s) waiting for committee')}</div>}
                  {i.waiting > 0 && <div className="text-[0.6875rem] text-amber-700"><Clock size={11} className="inline mr-0.5" />{tr('Waiting')}: {q3(i.waiting)} {tr(i.unit || '')} {tr('not received at the store yet')}</div>}</td>
                <td className="px-4 py-3 text-gray-600">{tr(i.unit || '—')}</td>
                <td className="px-4 py-3 text-right tabular-nums">{q3(i.received)}
                  {i.received > 0 && <div className="text-[0.6875rem] text-gray-500 whitespace-nowrap">{sourceSplit(i.received_donations, i.received_purchased, i.received_other, i.purchased_amount)}</div>}</td>
                <td className="px-4 py-3 text-right tabular-nums">{q3(i.used)}</td>
                <td className="px-4 py-3 text-right tabular-nums"><b>{q3(i.remaining)}</b>{i.low && <span className="ml-2"><Pill tone="red">{tr('Low')}</Pill></span>}</td>
                <td className="px-4 py-3 text-[0.8125rem] text-gray-700">{(i.locations || []).length
                  ? i.locations.map((l) => <div key={locKey(l)} className="whitespace-nowrap"><span className={l.location ? '' : 'text-gray-400'}>{placeName(l.location)}</span> <b className="tabular-nums">{q3(l.left)}</b></div>)
                  : <span className="text-gray-400">—</span>}</td>
                <td className="px-4 py-3 whitespace-nowrap">{i.next_expiry ? <><ExpiryPill b={i.next_expiry} /><div className="text-[0.6875rem] text-gray-500 mt-0.5">{fmtDate(i.next_expiry.expiry_date)} · {q3(i.next_expiry.left)} {tr(i.unit || '')}</div></>
                  : <span className="text-[0.75rem] text-gray-400">{i.track_expiry ? tr('No date entered') : '—'}</span>}</td>
                <td className="px-4 py-3"><div className="flex gap-1.5 flex-nowrap">
                  <button onClick={() => openLedger(i.category_id)} title={tr('Ledger')} aria-label={tr('Ledger')} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-800 hover:text-maroon-700"><BookOpen size={15} /></button>
                  {canWrite && i.remaining > 0 && <button onClick={() => openMove(i)} title={tr('Move to another location')} aria-label={tr('Move to another location')} className="w-8 h-8 grid place-items-center rounded-lg border border-blue-200 text-blue-700 hover:bg-blue-50"><ArrowRightLeft size={15} /></button>}
                  {canWrite && i.remaining > 0 && <button onClick={() => openUse(i)} title={tr('Record use')} aria-label={tr('Record use')} className="w-8 h-8 grid place-items-center rounded-lg border border-red-200 text-red-600 hover:bg-red-50"><MinusCircle size={15} /></button>}
                  {isAdmin && <button onClick={() => countItem(i)} title={tr('Count stock')} aria-label={tr('Count stock')} className="w-8 h-8 grid place-items-center rounded-lg border border-blue-200 text-blue-700 hover:bg-blue-50"><ClipboardCheck size={15} /></button>}
                  {isAdmin && i.expired_left > 0 && <button onClick={() => writeOff(i)} title={tr('Write off expired')} aria-label={tr('Write off expired')} className="w-8 h-8 grid place-items-center rounded-lg border border-red-200 text-red-600 hover:bg-red-50"><Trash2 size={15} /></button>}
                </div></td>
              </tr>
              {i.category_id in quick && (
                <tr><td colSpan={8} className="px-4 pb-4 pt-0 bg-maroon-50/30">
                  <QuickLook item={i} data={quick[i.category_id]} lang={lang} onLedger={() => openLedger(i.category_id)} onRetry={() => fetchQuick(i.category_id)} />
                </td></tr>)}
              </Fragment>
            ))}
            {items.length === 0 && <TableStates colSpan={8} loading={loading} error={loadErr} onRetry={load} empty={isAdminUser(user) ? tr('No quantity items. Set Tracking = Quantity in Donation Master.') : tr('No quantity items yet.')} />}
          </tbody>
        </table>
      </div>)}

      {useFor && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/40" onClick={() => !saving && setUseFor(null)} />
          <form onSubmit={saveUse} className="relative bg-white rounded-xl shadow-2xl w-full max-w-md">
            <div className="px-5 py-4 border-b border-gray-100 flex items-start justify-between">
              <div><h3 className="font-serif text-lg font-bold text-maroon-800"><T>Record use</T></h3>
                <div className="text-[0.75rem] text-gray-500">{tr(useFor.item.name)} · {q3(useFor.item.remaining)} {tr(useFor.item.unit || '')} {tr('left')}</div></div>
              <button type="button" disabled={saving} onClick={() => setUseFor(null)} className="text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={18} /></button>
            </div>
            <div className="px-5 py-4 grid grid-cols-2 gap-3">
              <div><label className="label">{tr('Quantity used')} ({tr(useFor.item.unit || '')}) *</label>
                <NumberField required min="0" max={String(useFor.from ? leftAt(useFor.item, useFor.from) : useFor.item.remaining)} step="0.001" value={useFor.quantity} onChange={(e) => setUseFor({ ...useFor, quantity: e.target.value })} /></div>
              <div><label className="label"><T>Date *</T></label>
                <DateField required min={data.start_date} max={todayISO()} value={useFor.used_on} onChange={(e) => setUseFor({ ...useFor, used_on: e.target.value })} /></div>
              <div className="col-span-2"><label className="label"><T>From which location *</T></label>
                <Select required className="input" value={useFor.from} onChange={(e) => setUseFor({ ...useFor, from: e.target.value })}>
                  <option value="">{tr('Select')}</option>
                  {(useFor.item.locations || []).map((l) => <option key={locKey(l)} value={locKey(l)}>{placeName(l.location)} ({q3(l.left)} {tr(useFor.item.unit || '')})</option>)}
                </Select></div>
              <div className="col-span-2"><label className="label"><T>Used for *</T></label>
                <Combobox required value={useFor.purpose} onChange={(e) => setUseFor({ ...useFor, purpose: e.target.value })} options={PURPOSES.map((p) => ({ value: p, label: tr(p) }))} placeholder={tr('Select or type')} className="input" /></div>
              <div className="col-span-2"><label className="label"><T>Issued to</T></label>
                <input className="input" maxLength={120} value={useFor.issued_to} onChange={(e) => setUseFor({ ...useFor, issued_to: e.target.value })} placeholder={tr('e.g. Poojari Venkatesh')} /></div>
              <div className="col-span-2"><label className="label"><T>Notes</T></label>
                <input className="input" maxLength={500} value={useFor.notes} onChange={(e) => setUseFor({ ...useFor, notes: e.target.value })} /></div>
              {useFor.item.next_expiry && <div className="col-span-2 text-[0.75rem] text-gray-500">{tr('Taken from the batch that expires first')}: {useFor.item.next_expiry.ref} ({fmtDate(useFor.item.next_expiry.expiry_date)})</div>}
            </div>
            {/* Reset · Record use (form rules, 2026-12-09): six fields, so Reset; no Cancel — the X closes it */}
            <div className="px-5 py-4 border-t border-gray-100">
              {formErr && <div className="text-[0.75rem] text-red-600 mb-2">{formErr}</div>}
              <div className="flex gap-3">
              <ResetButton onReset={() => { openUse(useFor.item) }} disabled={saving} className="justify-center !px-3 shrink-0" />
              <button disabled={saving} className="btn-maroon flex-1 justify-center disabled:opacity-60"><MinusCircle size={15} className="mr-1" />{saving ? tr('Saving…') : tr('Record use')}</button>
              </div>
            </div>
          </form>
        </div>
      )}

      {moveFor && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/40" onClick={() => !saving && setMoveFor(null)} />
          <form onSubmit={saveMove} className="relative bg-white rounded-xl shadow-2xl w-full max-w-md">
            <div className="px-5 py-4 border-b border-gray-100 flex items-start justify-between">
              <div><h3 className="font-serif text-lg font-bold text-maroon-800">{tr('Move')} — {tr(moveFor.item.name)}</h3>
                <div className="text-[0.75rem] text-gray-500">{whereText(moveFor.item.locations, moveFor.item.unit)}</div></div>
              <button type="button" disabled={saving} onClick={() => setMoveFor(null)} className="text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={18} /></button>
            </div>
            <div className="px-5 py-4 grid grid-cols-2 gap-3">
              <div className="col-span-2"><label className="label"><T>From *</T></label>
                <Select required className="input" value={moveFor.from} onChange={(e) => setMoveFor({ ...moveFor, from: e.target.value })}>
                  <option value="">{tr('Select')}</option>
                  {(moveFor.item.locations || []).map((l) => <option key={locKey(l)} value={locKey(l)}>{placeName(l.location)} ({q3(l.left)} {tr(moveFor.item.unit || '')})</option>)}
                </Select></div>
              <div className="col-span-2"><label className="label"><T>To *</T></label>
                <Select required className="input" value={moveFor.to} onChange={(e) => setMoveFor({ ...moveFor, to: e.target.value })}>
                  <option value="">{tr('Select')}</option>
                  {activeLocations.filter((l) => String(l.id) !== moveFor.from).map((l) => <option key={l.id} value={l.id}>{tr(l.name)}</option>)}
                </Select></div>
              <div className="col-span-2"><label className="label">{tr('Quantity')} ({tr(moveFor.item.unit || '')}) *</label>
                <NumberField required min="0" step="0.001" max={String(moveFor.from ? leftAt(moveFor.item, moveFor.from) : moveFor.item.remaining)}
                  value={moveFor.quantity} onChange={(e) => setMoveFor({ ...moveFor, quantity: e.target.value })} /></div>
              <div className="col-span-2"><label className="label"><T>Note</T></label>
                <input className="input" maxLength={300} value={moveFor.note} onChange={(e) => setMoveFor({ ...moveFor, note: e.target.value })} placeholder={tr('e.g. For this week\'s Annadanam')} /></div>
              <div className="col-span-2 text-[0.75rem] text-gray-500">{tr('The balance does not change; best-before dates move with it.')}</div>
            </div>
            {/* one main button (form rules, 2026-12-09): no Cancel — the X closes it */}
            <div className="px-5 py-4 border-t border-gray-100">
              {formErr && <div className="text-[0.75rem] text-red-600 mb-2">{formErr}</div>}
              <button disabled={saving} className="btn-maroon w-full justify-center disabled:opacity-60"><ArrowRightLeft size={15} className="mr-1" />{saving ? tr('Saving…') : tr('Move')}</button>
            </div>
          </form>
        </div>
      )}

      {ledger && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="absolute inset-0 bg-black/30" onClick={() => setLedger(null)} />
          <div id="print-area" className="relative w-full max-w-3xl bg-white h-full overflow-y-auto shadow-2xl flex flex-col">
            <div className="px-6 py-5 border-b border-gray-100 flex items-start justify-between">
              <div><h3 className="font-serif text-xl font-bold text-maroon-800">{tr(ledger.name)} — <T>Ledger</T></h3>
                {printHeading && <p className="hidden print:block text-[0.75rem] text-gray-600">{printHeading}</p>}
                {(ledger.locations || []).length > 0 && <p className="text-[0.75rem] text-gray-600">{tr('Where kept')}: {whereText(ledger.locations, ledger.unit)}</p>}
                <p className="text-[0.8125rem] text-gray-500 mt-0.5">{tr('Received')} {q3(ledger.received)} · {tr('Used')} {q3(ledger.used)} · {tr('Remaining')} <b>{q3(ledger.remaining)} {tr(ledger.unit || '')}</b> · {tr('from')} {fmtDate(ledger.start_date)}</p>
                {ledger.received > 0 && <p className="text-[0.75rem] text-gray-500">{tr('Received')}: {sourceSplit(ledger.received_donations, ledger.received_purchased, ledger.received_other, ledger.purchased_amount)}</p>}</div>
              <div className="flex items-center gap-3 no-print">
                <button onClick={printLedger} disabled={!ledgerView.rows.length} className="btn-outline !py-2 disabled:opacity-50"><Printer size={15} />{' '}<T>Print</T></button>
                <button onClick={() => setLedger(null)} className="text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={20} /></button>
              </div>
            </div>
            <div className="px-6 py-3 flex flex-wrap items-end gap-3 border-b border-gray-100 bg-gray-50/40 no-print">
              <div className="flex-1 min-w-[10rem]"><label className="block text-[0.75rem] text-gray-500 mb-1"><T>Search</T></label>
                <input className="input" value={lf.q} onChange={(e) => setLf({ ...lf, q: e.target.value })} placeholder={tr('Receipt, donor, purpose…')} /></div>
              <div className="w-[8.5rem]"><label className="block text-[0.75rem] text-gray-500 mb-1"><T>Show</T></label>
                <Select className="input" value={lf.kind} onChange={(e) => setLf({ ...lf, kind: e.target.value })}>
                  <option value="">{tr('All')}</option><option value="in">{tr('Received')}</option><option value="out">{tr('Used')}</option></Select></div>
              <div className="w-[10rem]"><label className="block text-[0.75rem] text-gray-500 mb-1"><T>Source</T></label>
                <Select className="input" value={lf.source} onChange={(e) => setLf({ ...lf, source: e.target.value })}>
                  <option value="">{tr('All')}</option>{SOURCES.map((x) => <option key={x} value={x}>{tr(x)}</option>)}</Select></div>
              <div className="w-[9.5rem]"><label className="block text-[0.75rem] text-gray-500 mb-1"><T>From</T></label>
                <DateField value={lf.from} max={lf.to || undefined} onChange={(e) => setLf({ ...lf, from: e.target.value })} className="input" /></div>
              <div className="w-[9.5rem]"><label className="block text-[0.75rem] text-gray-500 mb-1"><T>To</T></label>
                <DateField value={lf.to} min={lf.from || undefined} onChange={(e) => setLf({ ...lf, to: e.target.value })} className="input" /></div>
              {Object.values(lf).some((v) => v !== '') && <button type="button" onClick={() => setLf(NO_LEDGER_FILTER)} className="btn-outline !py-2.5"><RotateCcw size={14} />{' '}<T>Clear</T></button>}
            </div>
            {Object.values(lf).some((v) => v !== '') && (
              <div className="px-6 py-2.5 text-[0.8125rem] text-gray-700 border-b border-gray-100">
                {tr('In this view')}: <b className="text-emerald-700">+{q3(ledgerView.inSum)}</b> {tr('received')} · <b className="text-red-600">−{q3(ledgerView.outSum)}</b> {tr('used')} {tr(ledger.unit || '')} · {ledgerView.rows.length} {tr('entries')}</div>)}
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
                  <th className="px-4 py-3 font-semibold">{tr('Date')}</th><th className="px-4 py-3 font-semibold">{tr('Entry')}</th>
                  <th className="px-4 py-3 font-semibold">{tr('Details')}</th><th className="px-4 py-3 font-semibold text-right">{tr('In')}</th>
                  <th className="px-4 py-3 font-semibold text-right">{tr('Out')}</th><th className="px-4 py-3 font-semibold text-right">{tr('Balance')}</th><th className="px-2 py-3 no-print"></th>
                </tr></thead>
                <tbody className="divide-y divide-gray-100">
                  {ledgerView.rows.map((e, k) => (
                    <tr key={k} className={e.status === 'Cancelled' ? 'text-gray-400 line-through' : LEDGER_OFF[e.status] ? 'text-gray-400' : ''}>
                      <td className="px-4 py-2.5 whitespace-nowrap">{fmtDate(e.date)}</td>
                      <td className="px-4 py-2.5"><Pill tone={e.status === 'Waiting' ? 'amber' : SOURCE_TONE[e.source] || KIND_TONE[e.kind] || 'gray'}>{tr(e.status === 'Waiting' ? 'Waiting' : e.kind === 'Use' ? 'Used' : e.kind === 'Move' ? 'Moved' : e.source || (e.kind === 'Manual entry' ? 'Purchased item' : e.kind))}</Pill>{LEDGER_OFF[e.status] && <span className="ml-1"><Pill tone={LEDGER_OFF[e.status]}>{tr(e.status)}</Pill></span>}<div className="font-mono text-[0.7rem] text-gray-500 mt-0.5">{sourceRef(e, e.ref)}</div></td>
                      <td className="px-4 py-2.5 text-[0.8125rem]">{e.kind === 'Donation' ? personName({ name: e.detail }, lang)
                        : e.kind === 'Move' ? `${q3(e.moved)} ${tr(ledger.unit || '')} · ${placeName(e.from)} → ${placeName(e.to)}`
                        : storeDetail(e.detail)}
                        {e.status === 'Waiting' && <div className="text-[0.6875rem] text-amber-700">{q3(e.waiting)} {tr(ledger.unit || '')} {tr('not received at the store yet')}</div>}
                        {e.kind !== 'Move' && e.location && <div className="text-[0.6875rem] text-gray-600">{e.kind === 'Use' ? tr('From') : tr('Kept in')}: {tr(e.location)}</div>}
                        {e.expiry_date && <div className="text-[0.6875rem] text-amber-700">{tr('Expiry date')} {fmtDate(e.expiry_date)}</div>}
                        <div className="text-[0.6875rem] text-gray-400">{staffName(e.by)} · {fmtStamp(e.at)}</div></td>
                      <td className="px-4 py-2.5 text-right tabular-nums text-emerald-700">{e.in != null ? `+${q3(e.in)}` : ''}</td>
                      <td className={`px-4 py-2.5 text-right tabular-nums ${LEDGER_OFF[e.status] ? '' : 'text-red-600'}`}>{e.out != null ? `−${q3(e.out)}` : ''}</td>
                      <td className="px-4 py-2.5 text-right tabular-nums font-semibold">{q3(e.balance)}</td>
                      <td className="px-2 py-2.5 no-print"><div className="flex gap-1">
                        {e.kind === 'Use' && <button onClick={() => openSlip(e.id)} title={tr('Issue slip')} aria-label={tr('Issue slip')} className="w-7 h-7 grid place-items-center rounded-lg border border-blue-200 text-blue-700 hover:bg-blue-50"><ReceiptIcon size={13} /></button>}
                        {isAdmin && e.kind === 'Use' && e.status === 'Active' && (
                        <button onClick={() => cancelUse(e)} title={tr('Cancel use')} aria-label={tr('Cancel use')} className="w-7 h-7 grid place-items-center rounded-lg border border-gray-200 text-red-500 hover:border-red-300"><Ban size={13} /></button>)}</div></td>
                    </tr>
                  ))}
                  {ledgerView.rows.length === 0 && <tr><td colSpan={7} className="px-4 py-10 text-center text-gray-500">{ledger.entries.length ? tr('No entries match these filters.') : tr('Nothing received or used yet.')}</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
      {slip && <IssueSlip slip={slip} onClose={() => setSlip(null)} />}
    </div>
  )
}

// ▸ Quick look under an item's row: the last 5 receipts (who gave it, how much, where it is kept — and
// donations still waiting at the store) beside the last 5 uses. The full record is the Ledger.
function QuickLook({ item, data, lang, onLedger, onRetry }) {
  if (data === 'loading') return <div className="py-4 text-[0.8125rem] text-gray-500"><T>Loading...</T></div>
  if (data === 'error' || !data) return <div className="py-4 text-[0.8125rem] text-red-600">{tr("Couldn't load — check your connection and retry.")} <button onClick={onRetry} className="underline font-semibold"><T>Retry</T></button></div>
  const newest = (a, b) => (b.date || '').localeCompare(a.date || '') || (b.at || '').localeCompare(a.at || '')
  const got = data.entries.filter((e) => e.in != null && e.status === 'Active').sort(newest).slice(0, 5)
  const waiting = data.entries.filter((e) => e.status === 'Waiting')
  const used = data.entries.filter((e) => e.kind === 'Use' && e.status === 'Active').sort(newest).slice(0, 5)
  const unit = tr(item.unit || '')
  const who = (e) => (e.kind === 'Donation' ? personName({ name: e.detail }, lang) : tr(e.source === 'Purchased' ? 'Purchase' : 'Opening & other'))
  const usedFor = (e) => tr((e.detail || '').split(' — ')[0].split(' · ')[0])
  const issuedTo = (e) => { const m = /— issued to ([^·]+)/.exec(e.detail || ''); return m ? staffName(m[1].trim()) : '' }
  const cell = 'py-1.5 pr-3 text-[0.8125rem]'
  return (
    <div className="rounded-lg border border-gray-200 bg-white">
      <div className="grid md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-gray-100">
        <div className="px-4 py-3">
          <div className="text-[0.6875rem] font-bold uppercase tracking-wide text-emerald-700 mb-1">{tr('Received from')} <span className="text-gray-400 font-normal normal-case">({tr('last 5')})</span></div>
          <table className="w-full"><tbody>
            {got.map((e, k) => (
              <tr key={k}><td className={`${cell} whitespace-nowrap text-gray-500`}>{fmtDate(e.date)}</td>
                <td className={`${cell} font-semibold text-gray-800`}>{who(e)}<div className="font-mono text-[0.6875rem] font-normal text-gray-400">{sourceRef(e, e.ref)}</div></td>
                <td className={`${cell} text-right tabular-nums whitespace-nowrap text-emerald-700`}>+{q3(e.in)} {unit}</td>
                <td className={`${cell} text-gray-600`}>{placeName(e.location)}</td></tr>))}
            {waiting.map((e, k) => (
              <tr key={`w${k}`} className="text-amber-700"><td className={`${cell} whitespace-nowrap`}>{fmtDate(e.date)}</td>
                <td className={`${cell} font-semibold`}><Clock size={11} className="inline mr-0.5" />{personName({ name: e.detail }, lang)}<div className="font-mono text-[0.6875rem] font-normal">{sourceRef(e, e.ref)}</div></td>
                <td className={`${cell} text-right tabular-nums whitespace-nowrap`}>{q3(e.waiting)} {unit}</td>
                <td className={cell}>{tr('Waiting at store')}</td></tr>))}
            {!got.length && !waiting.length && <tr><td className={`${cell} text-gray-400`}>{tr('Nothing received yet.')}</td></tr>}
          </tbody></table>
        </div>
        <div className="px-4 py-3">
          <div className="text-[0.6875rem] font-bold uppercase tracking-wide text-red-600 mb-1">{tr('Used for')} <span className="text-gray-400 font-normal normal-case">({tr('last 5')})</span></div>
          <table className="w-full"><tbody>
            {used.map((e, k) => (
              <tr key={k}><td className={`${cell} whitespace-nowrap text-gray-500`}>{fmtDate(e.date)}</td>
                <td className={`${cell} font-semibold text-gray-800`}>{usedFor(e)}{issuedTo(e) && <div className="text-[0.6875rem] font-normal text-gray-500">{issuedTo(e)}</div>}</td>
                <td className={`${cell} text-right tabular-nums whitespace-nowrap text-red-600`}>−{q3(e.out)} {unit}</td>
                <td className={`${cell} text-gray-600`}>{e.location ? tr(e.location) : ''}</td></tr>))}
            {!used.length && <tr><td className={`${cell} text-gray-400`}>{tr('Nothing used yet.')}</td></tr>}
          </tbody></table>
        </div>
      </div>
      <div className="px-4 py-2 border-t border-gray-100 text-right">
        <button onClick={onLedger} className="inline-flex items-center gap-1.5 text-[0.8125rem] font-semibold text-maroon-700 hover:underline"><BookOpen size={14} />{tr('Open full Ledger')}</button>
      </div>
    </div>
  )
}

// Printed when stock leaves the store: the issuer and the person who took it both sign
function IssueSlip({ slip, onClose }) {
  const temple = useTemple()
  const cancelled = slip.status === 'Cancelled'
  const row = (k, v) => v ? <div className="flex justify-between gap-3"><span className="text-gray-500">{k}:</span><span className="font-semibold text-right">{v}</span></div> : null
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/40 no-print" onClick={onClose} />
      <div className="relative bg-white rounded-xl shadow-2xl w-full max-w-md">
        <div id="print-area" className="px-6 py-5 relative">
          <div className="text-center border-b border-dashed border-gray-300 pb-3 mb-3">
            <div className="font-serif text-lg font-bold text-maroon-800">{getLang() === 'te' ? (temple?.nameTelugu || 'శ్రీ షిర్డీ సాయిబాబా దేవస్థానం') : (temple?.name || 'Shri Shirdi Sai Baba Temple')}</div>
            {getLang() !== 'te' && <div className="text-sm text-gray-600">{temple?.nameTelugu || 'శ్రీ షిర్డీ సాయిబాబా దేవస్థానం'}</div>}
            <div className="font-semibold text-gray-800 mt-2"><T>Store Issue Slip</T></div>
          </div>
          {cancelled && <div className="mb-3 text-center text-red-700 font-bold border-2 border-red-300 rounded-lg py-1"><T>CANCELLED</T>{slip.cancel_reason && <div className="text-[0.75rem] font-normal">{tr(slip.cancel_reason)} — {staffName(slip.cancelled_by)}</div>}</div>}
          <div className="space-y-2 text-[0.875rem]">
            {row(tr('Slip No'), slip.code)}
            {row(tr('Date'), fmtDate(slip.used_on))}
            {row(tr('Item'), tr(slip.item))}
            <div className="flex justify-between text-lg font-bold border-y border-gray-200 py-2"><span><T>Quantity issued</T>:</span><span className="text-maroon-700">{q3(slip.quantity)} {tr(slip.unit || '')}</span></div>
            {row(tr('From'), slip.location ? tr(slip.location) : null)}
            {row(tr('Purpose'), tr(slip.purpose))}
            {row(tr('Issued to'), staffName(slip.issued_to))}
            {row(tr('Issued by'), staffName(slip.issued_by))}
            {row(tr('Notes'), tr(slip.notes))}
            {slip.batch_note && <div className="text-[0.75rem] text-gray-500">{slip.batch_note}</div>}
          </div>
          <div className="grid grid-cols-2 gap-6 mt-10 text-center text-[0.75rem] text-gray-600">
            <div className="border-t border-gray-400 pt-1"><T>Issued by (signature)</T></div>
            <div className="border-t border-gray-400 pt-1"><T>Received by (signature)</T></div>
          </div>
          <div className="mt-4 text-center text-[0.6875rem] text-gray-400">{fmtStamp(slip.created_at)}</div>
        </div>
        <div className="px-5 py-4 border-t border-gray-100 flex gap-3 no-print">
          <button onClick={onClose} className="btn-outline flex-1 justify-center"><T>Close</T></button>
          <button onClick={() => window.print()} className="btn-maroon flex-1 justify-center"><Printer size={16} className="mr-1" /><T>Print</T></button>
        </div>
      </div>
    </div>
  )
}

// Batches & Expiry: every receipt with stock left and its best-before date, soonest first.
// The Stores Officer can add or correct a date (receipts made without one).
function Batches({ canEdit }) {
  const [show, setShow] = useState('expiring')
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [edit, setEdit] = useState(null)
  const [saving, setSaving] = useState(false)
  const busy = useRef(false)                     // one click saves once
  const load = useCallback(() => {
    setLoading(true); setErr('')
    StoresAPI.batches({ show, days: 30 }).then((d) => setRows(d.items || []))
      .catch((ex) => { setRows([]); setErr(errText(ex, 'Could not load the batches.')) }).finally(() => setLoading(false))
  }, [show])
  useEffect(() => { load() }, [load])
  // the date can be cleared (blank); one before the batch was received is refused here and on the server
  const dateWhy = edit && edit.expiry_date && edit.received && edit.expiry_date < String(edit.received).slice(0, 10)
    ? tr('The best-before date cannot be before the day it was received.') : ''
  async function saveDate(e) {
    e.preventDefault()
    if (busy.current || dateWhy) return
    busy.current = true; setSaving(true)
    try { await StoresAPI.setBatchExpiry(edit.kind, edit.id, edit.expiry_date || null); toast(tr('Expiry date saved.')); setEdit(null); load(); changed() }
    catch (ex) { toast(errText(ex, 'Could not save the date.'), 'error') }
    finally { busy.current = false; setSaving(false) }
  }
  return (
    <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
      <div className="px-5 py-3 flex flex-wrap items-center gap-4 border-b border-gray-100 text-[0.8125rem]">
        {[['expiring', 'Expiring in 30 days'], ['all', 'All batches with stock']].map(([k, l]) => (
          <label key={k} className="inline-flex items-center gap-2 text-gray-700"><input type="radio" name="batch-show" className="accent-maroon-700" checked={show === k} onChange={() => setShow(k)} />{tr(l)}</label>))}
        <span className="text-[0.75rem] text-gray-500 ml-auto">{tr('Uses take from the batch that expires first.')}</span>
      </div>
      <div className="overflow-x-auto"><table className="w-full text-sm">
        <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
          {['Item', 'Batch', 'Received', 'Left', 'Expiry date', 'Status', ''].map((h) => <th key={h} className={`px-4 py-3 font-semibold ${h === 'Left' ? 'text-right' : ''}`}>{tr(h)}</th>)}</tr></thead>
        <tbody className="divide-y divide-gray-100">
          {rows.map((b) => (
            <tr key={`${b.kind}-${b.id}-${b.location_id ?? NONE}-${b.left}`} className={b.status === 'Expired' ? 'bg-red-50/60' : ''}>
              <td className="px-4 py-2.5 font-semibold text-gray-800">{tr(b.name)}</td>
              <td className="px-4 py-2.5"><span className="font-mono text-[0.78rem]">{sourceRef(b, b.ref)}</span><div className="text-[0.6875rem] text-gray-500">{b.source && <b className="font-semibold">{tr(b.source)} · </b>}{b.kind === 'Donation' ? staffName(b.detail) : tr(b.detail)}</div>
                <div className="text-[0.6875rem] text-gray-600">{tr('Kept in')}: {placeName(b.location)}</div></td>
              <td className="px-4 py-2.5 whitespace-nowrap">{fmtDate(b.received)}</td>
              <td className="px-4 py-2.5 text-right tabular-nums whitespace-nowrap"><b>{q3(b.left)}</b> <span className="text-gray-500">/ {q3(b.quantity)} {tr(b.unit || '')}</span></td>
              <td className="px-4 py-2.5 whitespace-nowrap">{b.expiry_date ? fmtDate(b.expiry_date) : '—'}</td>
              <td className="px-4 py-2.5"><ExpiryPill b={b} /></td>
              <td className="px-4 py-2.5">{canEdit && <button onClick={() => setEdit({ ...b, expiry_date: b.expiry_date || '' })} title={tr('Set expiry date')} aria-label={tr('Set expiry date')}
                className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-700 hover:text-maroon-700"><Pencil size={14} /></button>}</td>
            </tr>))}
          {!rows.length && <TableStates colSpan={7} loading={loading} error={err} onRetry={load}
            empty={show === 'expiring' ? tr('Nothing expires in the next 30 days.') : tr('No stock left in any batch.')} />}
        </tbody></table></div>
      {rows.some((b) => b.status === 'Expired') && <div className="px-5 py-2.5 border-t border-gray-100 text-[0.75rem] text-red-700"><AlertTriangle size={13} className="inline mr-1" />{tr('Expired stock: use "Write off expired" on the Balance tab.')}</div>}
      {edit && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/40" onClick={() => !saving && setEdit(null)} />
          <form onSubmit={saveDate} className="relative bg-white rounded-xl shadow-2xl w-full max-w-sm">
            <div className="px-5 py-4 border-b border-gray-100 relative pr-12">
              <button type="button" disabled={saving} onClick={() => setEdit(null)} className="absolute right-4 top-4 text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={18} /></button><h3 className="font-serif text-lg font-bold text-maroon-800"><T>Expiry date</T></h3>
              <div className="text-[0.75rem] text-gray-500">{tr(edit.name)} · {sourceRef(edit, edit.ref)} · {tr('received')} {fmtDate(edit.received)}</div></div>
            <div className="px-5 py-4"><DateField min={edit.received || undefined} value={edit.expiry_date} onChange={(e) => setEdit({ ...edit, expiry_date: e.target.value })} /></div>
            {/* one main button (form rules, 2026-12-09): no Cancel — the X and a click outside close it */}
            <div className="px-5 py-4 border-t border-gray-100">
              {dateWhy && <div className="text-[0.75rem] text-red-600 mb-2">{dateWhy}</div>}
              <button disabled={saving || !!dateWhy} className="btn-maroon w-full justify-center disabled:opacity-60">{saving ? tr('Saving…') : tr('Save')}</button>
            </div>
          </form>
        </div>)}
    </div>
  )
}
