import React, { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { X, MinusCircle, Ban, Printer, Receipt as ReceiptIcon, Trash2, Pencil, RotateCcw, ClipboardCheck, ArrowRightLeft, Clock, FileBarChart } from 'lucide-react'
import { PageTitle, Pill, SearchInput, FilterField, fmtDate, fmtStamp } from '../../../components/admin/ui.jsx'
import ExportButtons from '../../../components/common/ExportButtons.jsx'
import { canAccessKey } from '../../../auth/access.js'
import TabBar from '../../../components/common/TabBar.jsx'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { useAuth } from '../../../auth/AuthContext.jsx'
import { TableStates } from '../../../components/common/states.jsx'
import { NumberField, DateField, Combobox, Select } from '../../../components/common/Field.jsx'
import { promptDialog, confirmDialog, toast } from '../../../components/common/Dialog.jsx'
import { T, tr, personName, useLang, getLang } from '../../../i18n/LanguageContext.jsx'
import { canWriteStores, canManageStores, isAdminUser, staffName, storeDetail, sourceRef, sourceSplit, useStoresMeta, StoresTabs } from './shared.jsx'
import { useTemple } from '../../../lib/SiteContext.jsx'
import TempleHeading from '../../../components/common/TempleHeading.jsx'
import ShortageApprovals from './ShortageApprovals.jsx'
import { memberField } from '../../../components/admin/CommitteeMemberSelect.jsx'
import ConsumableHistory from './ConsumableHistory.jsx'
import { guardExport } from '../../../lib/exportGuard.js'
import ResetButton from '../../../components/common/ResetButton.jsx'
import { addDaysISO } from '../../../lib/planTerms.js'
import { useFocusRow, usePushKey } from '../../../hooks/useFocusRow.js'

const PURPOSES = ['Nithya Pooja – Deepam', 'Abhishekam', 'Annadanam', 'Prasadam', 'Festival', 'Homam', 'Other']
const KIND_TONE = { Donation: 'blue', 'Manual entry': 'amber', Use: 'red', Move: 'gray', 'Written off': 'orange' }
// Where a consumable is kept (2026-11-27): "Oil Room 5 L · Kitchen 3 L"; stock from before then has no location
const placeName = (name) => (name ? tr(name) : tr('Location not set'))   // stock from before locations (was "No location", 2026-12-12)
const whereText = (locs, unit) => (locs || []).map((l) => `${placeName(l.location)} ${q3(l.left)} ${tr(unit || '')}`).join(' · ')
const NONE = 'none'          // the select value for stock with no location
// Where a receipt came from (item history "Source" filter and pill). "Opening & other" is the API's
// value; the screen says "Opening stock" (2026-12-10)
const SOURCES = ['Donated', 'Purchased', 'Opening & other']
const SOURCE_TONE = { Donated: 'blue', Purchased: 'violet', 'Opening & other': 'amber' }
export const srcLabel = (s) => (s === 'Opening & other' ? 'Opening stock' : s)
// Balance tab quick filters (2026-12-10): low stock now, or a lot expiring within 30 days (or expired)
const EXPIRING_DAYS = 30
const expiringSoon = (i) => i.next_expiry && i.next_expiry.days_left != null && i.next_expiry.days_left <= EXPIRING_DAYS
const todayISO = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
// A use can be dated at most 30 days back (client, 2026-12-10) — and not before the counting start
const USE_BACK_DAYS = 30
const minUseDay = (start) => { const m = addDaysISO(todayISO(), -USE_BACK_DAYS); return start && start > m ? start : m }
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
// An item history row: its label / colour, its details, and the Download's columns (2026-12-10)
const entryLabel = (e) => (e.status === 'Waiting' ? 'Waiting' : e.what === 'Written off' ? 'Written off' : e.kind === 'Use' ? 'Used'
  : e.kind === 'Move' ? 'Moved' : e.source ? srcLabel(e.source) : e.kind === 'Manual entry' ? 'Purchased item' : e.kind)
const entryTone = (e) => (e.status === 'Waiting' ? 'amber' : e.what === 'Written off' ? 'orange' : SOURCE_TONE[e.source] || KIND_TONE[e.kind] || 'gray')
const entryDetail = (e, unit, lang) => (e.kind === 'Donation' ? personName({ name: e.detail }, lang)
  : e.kind === 'Move' ? `${q3(e.moved)} ${tr(unit || '')} · ${placeName(e.from)} → ${placeName(e.to)}` : storeDetail(e.detail))
const LEDGER_FILE_COLS = [['date', 'Date'], ['entry', 'Entry'], ['ref', 'Receipt / slip'], ['detail', 'Details'], ['where', 'Where'],
  ['in', 'In'], ['out', 'Out'], ['balance', 'Balance'], ['by', 'By']]
const ledgerFileRows = (rows, unit, lang) => rows.map((e) => ({
  date: fmtDate(e.date), entry: tr(entryLabel(e)) + (LEDGER_OFF[e.status] ? ` — ${tr(e.status)}` : ''),
  ref: e.donation_code ? `${e.donation_code} · ${e.ref}` : e.ref, detail: entryDetail(e, unit, lang),
  where: e.kind === 'Move' ? `${placeName(e.from)} → ${placeName(e.to)}` : e.location ? tr(e.location) : '',
  in: e.in != null ? q3(e.in) : e.waiting != null ? `(${q3(e.waiting)} ${tr('waiting')})` : '', out: e.out != null ? q3(e.out) : '',
  balance: q3(e.balance), by: staffName(e.by_name || e.by),
}))

export function ExpiryPill({ b }) {
  return <Pill tone={EXP_TONE[b.status] || 'gray'}>{daysText(b)}</Pill>
}

export default function Consumables() {
  const { user } = useAuth()
  const { lang } = useLang()
  const canWrite = canWriteStores(user)
  const canManage = canManageStores(user)   // Administrator or Store Manager: start date, cancel a use
  const canReport = canAccessKey(user, 'stores/report/consumables')   // not Counter Staff
  // Balance tab = the stock in the store NOW (client, 2026-12-11): no period here — the figures for a period
  // are the Consumable Stock Report's ("Full report")
  const [search, setSearch] = useState('')
  const [only, setOnly] = useState('')             // quick filter: '' | 'low' | 'expiring'
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')
  const [useFor, setUseFor] = useState(null)
  const [ledger, setLedger] = useState(null)
  const NO_LEDGER_FILTER = { q: '', kind: '', source: '', location: '', from: '', to: '' }
  const [lf, setLf] = useState(NO_LEDGER_FILTER)    // item history filters (the whole history is loaded; filtered here)
  const [startEdit, setStartEdit] = useState(null)
  const [slip, setSlip] = useState(null)
  // ?tab=batches opens Expiry (the Overview's "Expiring soon" — 2026-12-07; tab renamed 2026-12-10, link kept)
  // ?tab=history opens History (client picked design 1, 2026-12-08)
  const [tab, setTab] = useState(() => { const t = new URLSearchParams(window.location.search).get('tab'); return ['batches', 'history'].includes(t) ? t : 'balance' })
  const [moveFor, setMoveFor] = useState(null)   // { item, from, to, quantity, note }
  const [saving, setSaving] = useState(false)    // one click = one Record use / Move (2026-12-09)
  const busy = useRef(false)                     // …even on a fast double click (state is not set yet)
  const [formErr, setFormErr] = useState('')
  const { activeLocations } = useStoresMeta()
  // An item's row opens its Item history (the ▸ quick look and the row's "More" menu went, 2026-12-11:
  // Record use · Move · Count stock · Write off are buttons at the top of the item history)
  // Print / download the item history as it is filtered on screen; the Audit Trail records it
  const [printHeading, setPrintHeading] = useState('')
  const ledgerFilters = () => (ledger ? [['Item', ledger.name], ['Search', lf.q], ['Show', lf.kind === 'in' ? 'Received' : lf.kind === 'out' ? 'Used' : ''],
    ['Source', srcLabel(lf.source)], ['Location', lf.location === NONE ? 'Location not set' : lf.location]].filter(([, v]) => v) : [])
  async function printLedger() {
    const heading = await guardExport({ screen: 'Consumable Item History', format: 'Print', start: lf.from || undefined, end: lf.to || undefined,
      filters: ledgerFilters(), count: ledgerView.rows.length, user })
    if (heading == null) return
    setPrintHeading(heading)
    setTimeout(() => window.print(), 50)
  }

  // Physical count: shortages waiting for a committee member — ShortageApprovals (also on Write-offs & Approvals)
  const seq = useRef(0)
  const load = useCallback(() => {
    const n = ++seq.current
    setLoading(true); setLoadErr('')
    return StoresAPI.consumables()
      .then((d) => { if (n === seq.current) setData(d) })
      .catch((ex) => { if (n === seq.current) { setLoadErr(errText(ex, "Couldn't load — check your connection and retry.")); setData(null) } })
      .finally(() => { if (n === seq.current) setLoading(false) })
  }, [])
  useEffect(() => { load() }, [load])
  // init: filters to open with (a row click opens it unfiltered)
  const openLedger = (cid, init) => StoresAPI.ledger(cid).then((d) => { if (init || ledger?.category_id !== d.category_id) setLf({ ...NO_LEDGER_FILTER, ...(init || {}) }); setLedger(d) })
    .catch((ex) => toast(errText(ex, 'Could not load the item history.'), 'error'))
  const openHistory = (cid) => openLedger(cid, {})
  // after a change made from the item history, its figures and entries reload too
  const refreshLedger = () => { if (ledger) openLedger(ledger.category_id) }
  // ?item=<category id>&q=DON-… (from a donation in the Donations list) opens that item's ledger on the receipt
  // — also an alert (a rejected stock count: ?item=…&q=CNT-…&focus=CNT-…, its entry highlighted), and again
  // when one is clicked while already here (2026-12-10)
  const [params] = useSearchParams()
  useFocusRow()
  const pushKey = usePushKey()
  useEffect(() => {
    const cid = Number(params.get('item'))
    if (cid) openLedger(cid).then(() => setLf({ ...NO_LEDGER_FILTER, q: params.get('q') || '' }))
    if (pushKey) load()
  }, [pushKey]) // eslint-disable-line react-hooks/exhaustive-deps

  // Every field checked here first (form rules, 2026-12-09); the server refuses the same
  const whyCantRecordUse = (u) => {
    if (!u.item) return tr('Choose the item.')
    const q = Number(u.quantity)
    const max = u.from ? leftAt(u.item, u.from) : u.item.remaining
    return !(q > 0) ? tr('Enter a quantity above zero.')
      : !u.from ? tr('Choose the location it is taken from.')
      : q > max + 1e-9 ? `${tr('Only')} ${q3(max)} ${tr(u.item.unit || '')} ${tr('left')}.`
      : !u.used_on ? tr('Enter the date.')
      : u.used_on > todayISO() ? tr('The date of use cannot be in the future.')
      : u.used_on < addDaysISO(todayISO(), -USE_BACK_DAYS) ? tr('The date of use can be at most {n} days back.').replace('{n}', USE_BACK_DAYS)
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
      setUseFor(null); setSlip(r.slip); load(); refreshLedger(); changed()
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
      setMoveFor(null); load(); refreshLedger()
    } catch (ex) { setFormErr(errText(ex, 'Could not move it.')) }
    finally { busy.current = false; setSaving(false) }
  }
  const locKey = (l) => (l.location_id == null ? NONE : String(l.location_id))
  const leftAt = (item, key) => (item.locations || []).find((l) => locKey(l) === key)?.left ?? 0
  // The header's "Record use" opens it with an item picker first (pick: true); a row's menu, for that item
  const openUse = (i, pick = false) => setFormErr('') || setUseFor({ item: i, pick, quantity: '', purpose: '', issued_to: '', used_on: todayISO(), notes: '',
    from: i && (i.locations || []).length === 1 ? locKey(i.locations[0]) : '' })
  const openMove = (i) => setFormErr('') || setMoveFor({ item: i, from: (i.locations || []).length === 1 ? locKey(i.locations[0]) : '', to: '', quantity: '', note: '' })
  const openSlip = (id) => StoresAPI.useSlip(id).then(setSlip).catch((ex) => toast(errText(ex, 'Could not load the issue slip.'), 'error'))
  async function cancelUse(entry) {
    const res = await promptDialog({ title: `${tr('Cancel use')} ${entry.ref}`, tone: 'danger', confirmLabel: tr('Cancel entry'),
      message: tr('The entry stays in the item history, marked cancelled, and its quantity goes back into stock.'),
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
               { k: 'note', label: tr('Note'), placeholder: tr('e.g. Monthly count, Store Room B') },
               // a difference waits for ONE committee member (2026-12-10) — not needed when the count matches
               { ...(await memberField(lang)), required: false, note: 'Needed only when the count does not match the book.' }] })
    if (!res) return
    if (!(Number(res.counted) >= 0) || String(res.counted).trim() === '') { toast(tr('Enter what is actually there.'), 'error'); return }
    const differs = Math.abs(Number(res.counted) - Number(i.remaining || 0)) >= 0.001
    if (differs && !res.committee_member_id) { toast(tr('The count does not match the book — choose the committee member who will approve it.'), 'error'); return }
    try {
      const r = await StoresAPI.countStock(i.category_id, { counted: Number(res.counted), note: (res.note || '').trim() || null,
        committee_member_id: res.committee_member_id ? Number(res.committee_member_id) : null })
      toast(r.result === 'Matches' ? tr('The count matches the book.')
        : r.result === 'Short' ? `${r.code}: ${q3(-r.difference)} ${tr(i.unit || '')} ${tr('short — sent to the committee.')}`
          : `${r.code}: ${q3(r.difference)} ${tr(i.unit || '')} ${tr('extra — sent to the committee to verify.')}`)
      load(); refreshLedger(); changed()
    } catch (ex) { toast(errText(ex, 'Could not save the count.'), 'error') }
  }
  async function writeOff(i) {
    const res = await promptDialog({ title: `${tr('Write off expired')} — ${tr(i.name)}`, tone: 'danger', confirmLabel: tr('Write off'),
      message: `${q3(i.expired_left)} ${tr(i.unit || '')} ${tr('is past its expiry date. It is taken out of stock and shown in the item history as "Written off".')}`,
      fields: [{ k: 'quantity', label: `${tr('Quantity')} (${tr(i.unit || '')})`, required: true, type: 'number', prefix: '', defaultValue: String(i.expired_left) },
        { k: 'reason', label: tr('Reason'), required: true, placeholder: tr('e.g. Expired, smells bad') }] })
    if (!res) return
    if (!(Number(res.quantity) > 0)) { toast(tr('Enter a quantity above zero.'), 'error'); return }
    if (Number(res.quantity) > i.expired_left + 1e-9) { toast(`${tr('Only')} ${q3(i.expired_left)} ${tr(i.unit || '')} ${tr('is past its expiry date.')}`, 'error'); return }
    if (res.reason.trim().length < 5) { toast(tr('Enter the reason (at least 5 characters).'), 'error'); return }
    try { const r = await StoresAPI.writeOffExpired(i.category_id, { quantity: Number(res.quantity), reason: res.reason.trim() }); toast(`${r.code}: ${tr('written off')}`); load(); refreshLedger(); changed(); return true }
    catch (ex) { toast(errText(ex, 'Could not write it off.'), 'error') }
    return false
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
  // Item history filters: the running balance stays the item's real balance on that day. The totals line
  // always shows what the chosen dates / filters add up to (2026-12-10).
  const ledgerView = (() => {
    if (!ledger) return { rows: [], inSum: 0, usedSum: 0, offSum: 0 }
    const q = lf.q.trim().toLowerCase()
    const atPlace = (e) => (lf.location === NONE ? !(e.location || e.from || e.to) : [e.location, e.from, e.to].includes(lf.location))
    const rows = ledger.entries.filter((e) => (!lf.from || (e.date && e.date >= lf.from)) && (!lf.to || (e.date && e.date <= lf.to))
      && (!lf.kind || (lf.kind === 'in' ? e.in != null : e.out != null))
      && (!lf.source || e.source === lf.source)
      && (!lf.location || atPlace(e))
      && (!q || `${e.ref} ${e.donation_code || ''} ${e.detail || ''} ${e.by || ''}`.toLowerCase().includes(q)))
    const active = rows.filter((e) => e.status === 'Active')
    const add = (f) => active.reduce((t, e) => t + (f(e) || 0), 0)
    return { rows, inSum: add((e) => e.in), usedSum: add((e) => (e.what === 'Written off' ? 0 : e.out)), offSum: add((e) => (e.what === 'Written off' ? e.out : 0)) }
  })()
  // the places an item's history mentions (for its Location filter)
  const ledgerPlaces = ledger ? [...new Set(ledger.entries.flatMap((e) => [e.location, e.from, e.to]).filter(Boolean))].sort() : []
  const ledgerHasNoPlace = ledger ? ledger.entries.some((e) => e.kind !== 'Move' && !e.location) : false

  // ── Balance tab: the stock in the store now (2026-12-11) ──
  const needle = search.trim().toLowerCase()
  const shown = items.filter((i) => (!needle || i.name.toLowerCase().includes(needle) || tr(i.name).toLowerCase().includes(needle))
    && (only !== 'low' || i.low) && (only !== 'expiring' || expiringSoon(i)))
  const nLow = items.filter((i) => i.low).length
  const nExpiring = items.filter(expiringSoon).length
  const nextExpText = (i) => (i.next_expiry ? `${fmtDate(i.next_expiry.expiry_date)} · ${q3(i.next_expiry.left)} ${tr(i.unit || '')}` : '')
  // [label, value] in English — the Download pop-up and heading translate them
  const activeFilters = [needle && ['Search', search.trim()], only === 'low' && ['Show', 'Low stock'],
    only === 'expiring' && ['Show', 'Expiring in 30 days']].filter(Boolean)
  const filterText = activeFilters.map(([l, v]) => `${tr(l)}: ${tr(v)}`).join(' · ')
  const fileCols = [['name', 'Item'], ['left', 'In stock'], ['unit', 'Unit'], ['where', 'Where kept'], ['next_expiry', 'Next expiry'], ['waiting', 'Waiting at store']]
    .map(([key, label]) => ({ key, label: tr(label) }))
  const fileRows = shown.map((i) => ({ name: tr(i.name) + (i.low ? ` (${tr('Low stock')})` : ''), left: q3(i.remaining), unit: tr(i.unit || ''),
    where: whereText(i.locations, i.unit), next_expiry: nextExpText(i), waiting: i.waiting > 0 ? q3(i.waiting) : '' }))
  const th = 'px-4 py-2.5 text-[0.8125rem] font-semibold text-gray-600 whitespace-nowrap'
  const ledgerItem = ledger ? items.find((i) => i.category_id === ledger.category_id) : null
  // Balance · History · Expiry — the first thing in each tab's tool row (2026-12-11: no row of its own)
  const subTabs = <TabBar size="sm" align="start" label={tr('Show')} value={tab} onChange={setTab}
    items={[['balance', 'Balance'], ['history', 'History'], ['batches', 'Expiry']].map(([k, l]) => ({ value: k, label: tr(l) }))} />

  return (
    <div>
      <PageTitle middle={<StoresTabs group="stock" />} title={tr('Stock Register')} subtitle={tr('Oil, ghee, rice and more — received, used and left.')}
        help={<div className="space-y-1.5">
          <p>{tr('Click an item to see its history and to record a use, move it, count it or write off expired stock.')}</p>
          {canWrite && <p>{tr('Existing stock: add it once as an opening balance in Purchased Items.')}</p>}
          {/* the counting start date; the Administrator can change it */}
          {data && (
            <div className="flex flex-wrap items-center gap-2">
              <span>{tr('Donations are counted from')} <b>{fmtDate(data.start_date)}</b>.</span>
              {isAdminUser(user) && startEdit === null && <button type="button" onClick={() => setStartEdit(data.start_date)} className="btn-outline !py-1 !px-2.5 text-[0.8125rem]"><T>Change</T></button>}
              {canManage && startEdit !== null && (
                <form onSubmit={saveStart} className="flex items-center gap-2">
                  <div className="w-[10rem]"><DateField required max={todayISO()} value={startEdit} onChange={(e) => setStartEdit(e.target.value)} className="input !py-1.5" /></div>
                  {/* inline edit with no other way to close it: Cancel stays, left of Save (form rules, 2026-12-09) */}
                  <button type="button" disabled={saving} onClick={() => setStartEdit(null)} className="btn-outline !py-1.5 !px-3 text-[0.8125rem] disabled:opacity-40"><T>Cancel</T></button>
                  <button disabled={saving || !startEdit} className="btn-maroon !py-1.5 !px-3 text-[0.8125rem] disabled:opacity-60">{saving ? tr('Saving…') : tr('Save')}</button>
                </form>)}
            </div>)}
        </div>}
        actions={<>
          {canReport && <Link to="/admin/stores/report?category=consumables&report=Consumable+Summary" className="btn-outline !py-2"><FileBarChart size={15} />{' '}{tr('Full report')}</Link>}
          {canWrite && <button type="button" onClick={() => openUse(null, true)} className="btn-maroon"><MinusCircle size={15} className="mr-1" />{tr('Record use')}</button>}
        </>} />

      <ShortageApprovals onDone={load} />
      {tab === 'history' ? <ConsumableHistory items={items} tabs={subTabs} /> : tab === 'batches' ? <Batches canEdit={canManage} items={items} onWriteOff={writeOff} tabs={subTabs} /> : (
      <div className={`bg-white rounded-xl border border-gray-100 shadow-sm ${loading && data ? 'opacity-60' : ''}`}>
        {/* the same two rows on Balance, History and Expiry (2026-12-12): the tabs with Download at the right,
            then the labelled filters */}
        <div className="px-4 py-3 border-b border-gray-100 space-y-3">
          <div className="flex flex-wrap items-center gap-3">
            {subTabs}
            <div className="ml-auto">
              {data && <ExportButtons label={tr('Download')} title={`${tr('Consumable Stock')} — ${fmtDate(todayISO())}${filterText ? ` — ${filterText}` : ''}`}
                columns={fileCols} rows={fileRows} screen="Consumable Stock" noDates filters={activeFilters} />}
            </div>
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <FilterField label="Search item" className="w-full sm:w-56"><SearchInput value={search} onChange={setSearch} placeholder={tr('e.g. Ghee')} aria-label={tr('Search item')} /></FilterField>
            <FilterField label="Show">
              <TabBar size="sm" align="start" label={tr('Show')} value={only} onChange={setOnly}
                items={[{ value: '', label: tr('All items') },
                  { value: 'low', label: tr('Low stock'), count: nLow || undefined, alert: true },
                  { value: 'expiring', label: tr('Expiring'), count: nExpiring || undefined, alert: true, title: tr('Expires within 30 days, or already expired') }]} /></FilterField>
            {activeFilters.length > 0 && (
              <button type="button" onClick={() => { setSearch(''); setOnly('') }} className="pb-2.5 text-[0.8125rem] font-semibold text-maroon-700 hover:underline"><T>Clear filters</T></button>)}
          </div>
        </div>
        <div className="overflow-x-auto">
        <table className="w-full text-[0.9375rem]">
          <thead><tr className="bg-gray-50 text-left border-b border-gray-100">
            <th scope="col" className={th}>{tr('Item')}</th>
            <th scope="col" className={`${th} text-right`}>{tr('In stock')}</th>
            <th scope="col" className={th}>{tr('Where kept')}</th>
            <th scope="col" className={th}>{tr('Next expiry')}</th>
            <th scope="col" className={th}><span className="sr-only">{tr('Actions')}</span></th>
          </tr></thead>
          <tbody className="divide-y divide-gray-100">
            {shown.map((i) => (
              <tr key={i.category_id} data-focus-id={`item-${i.category_id}`} onClick={() => openHistory(i.category_id)}
                className="hover:bg-maroon-50/30 cursor-pointer align-top">
                <td className="px-4 py-3 min-w-[12rem]">
                  <button type="button" onClick={(e) => { e.stopPropagation(); openHistory(i.category_id) }}
                    className="font-semibold text-gray-800 hover:text-maroon-700 hover:underline text-left">{tr(i.name)}</button>
                  {i.low && <span className="ml-2 align-middle"><Pill tone="red">{tr('Low stock')}</Pill></span>}
                  {i.waiting > 0 && <div className="text-[0.8125rem] text-amber-700 mt-0.5"><Clock size={12} className="inline mr-1" />{q3(i.waiting)} {tr(i.unit || '')} {tr('not received at the store yet')}</div>}
                  {i.pending_manual > 0 && <div className="text-[0.8125rem] text-amber-700 mt-0.5">{i.pending_manual} {tr('purchased item(s) waiting for committee')}</div>}
                </td>
                <td className="px-4 py-3 text-right whitespace-nowrap tabular-nums">
                  <b className={`text-[1rem] ${i.low ? 'text-red-700' : i.remaining > 0 ? 'text-gray-900' : 'text-gray-400'}`}>{q3(i.remaining)}</b>
                  {' '}<span className="text-[0.8125rem] text-gray-500">{tr(i.unit || '')}</span></td>
                <td className="px-4 py-3 text-[0.875rem] text-gray-700">{(i.locations || []).length
                  ? (i.locations || []).map((l) => <div key={locKey(l)} className="whitespace-nowrap">{placeName(l.location)}: <span className="text-gray-500 tabular-nums">{q3(l.left)} {tr(i.unit || '')}</span></div>)
                  : <span className="text-gray-400">—</span>}</td>
                <td className="px-4 py-3 whitespace-nowrap">{i.next_expiry ? <><ExpiryPill b={i.next_expiry} /><div className="text-[0.8125rem] text-gray-500 mt-0.5">{nextExpText(i)}</div></>
                  : <span className="text-[0.8125rem] text-gray-400">{i.track_expiry && i.remaining > 0 ? tr('No date entered') : '—'}</span>}</td>
                <td className="px-4 py-3 text-right whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                  {canWrite && i.remaining > 0 && <button type="button" onClick={() => openUse(i)}
                    className="h-8 px-3 rounded-lg border border-maroon-200 text-maroon-700 hover:bg-maroon-50 text-[0.8125rem] font-semibold inline-flex items-center gap-1.5"><MinusCircle size={14} />{tr('Record use')}</button>}
                </td>
              </tr>
            ))}
            {shown.length === 0 && (items.length === 0
              ? <TableStates colSpan={5} loading={loading} error={loadErr} onRetry={load} empty={isAdminUser(user) ? tr('No quantity items. Set Tracking = Quantity in Donation Master.') : tr('No quantity items yet.')} />
              : <tr><td colSpan={5} className="px-4 py-8 text-center text-gray-500 text-sm">{tr('Nothing matches these filters.')}</td></tr>)}
          </tbody>
        </table>
        </div>
      </div>)}

      {useFor && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/40" onClick={() => !saving && setUseFor(null)} />
          <form onSubmit={saveUse} className="relative bg-white rounded-xl shadow-2xl w-full max-w-md">
            <div className="px-5 py-4 border-b border-gray-100 flex items-start justify-between">
              <div><h3 className="font-serif text-lg font-bold text-maroon-800"><T>Record use</T></h3>
                {useFor.item && <div className="text-[0.8125rem] text-gray-500">{tr(useFor.item.name)} · {q3(useFor.item.remaining)} {tr(useFor.item.unit || '')} {tr('left')}</div>}</div>
              <button type="button" disabled={saving} onClick={() => setUseFor(null)} className="text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={18} /></button>
            </div>
            {/* from the page header: choose the item first (2026-12-10) */}
            {useFor.pick && (
              <div className="px-5 pt-4"><label className="label"><T>Item *</T></label>
                <Select required className="input" value={useFor.item ? String(useFor.item.category_id) : ''}
                  onChange={(e) => { const i = items.find((x) => String(x.category_id) === e.target.value); setFormErr(''); setUseFor(i ? { ...useFor, item: i, quantity: '', from: (i.locations || []).length === 1 ? locKey(i.locations[0]) : '' } : { ...useFor, item: null, from: '' }) }}>
                  <option value="">{tr('Select')}</option>
                  {items.filter((i) => i.remaining > 0).map((i) => <option key={i.category_id} value={String(i.category_id)}>{tr(i.name)} ({q3(i.remaining)} {tr(i.unit || '')})</option>)}
                </Select></div>)}
            {useFor.item && (
            <div className="px-5 py-4 grid grid-cols-2 gap-3">
              <div><label className="label">{tr('Quantity used')} ({tr(useFor.item.unit || '')}) *</label>
                <NumberField required min="0" max={String(useFor.from ? leftAt(useFor.item, useFor.from) : useFor.item.remaining)} step="0.001" value={useFor.quantity} onChange={(e) => setUseFor({ ...useFor, quantity: e.target.value })} /></div>
              <div><label className="label"><T>Date *</T></label>
                <DateField required min={minUseDay(data.start_date)} max={todayISO()} value={useFor.used_on} onChange={(e) => setUseFor({ ...useFor, used_on: e.target.value })} />
                <div className="text-[0.8125rem] text-gray-500 mt-1">{tr('Up to {n} days back; not on a day closed in Stores Day Closing.').replace('{n}', USE_BACK_DAYS)}</div></div>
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
              {useFor.item.next_expiry && useFor.item.next_expiry.status !== 'Expired' && <div className="col-span-2 text-[0.8125rem] text-gray-500">{tr('Taken from the lot that expires first')}: {useFor.item.next_expiry.ref} ({fmtDate(useFor.item.next_expiry.expiry_date)})</div>}
              {/* expired stock is never used — only written off (2026-12-11) */}
              {useFor.item.expired_left > 0 && <div className="col-span-2 text-[0.8125rem] text-amber-700">{q3(useFor.item.expired_left)} {tr(useFor.item.unit || '')} {tr('is past its expiry date and is not used — write it off from the item history.')}</div>}
            </div>)}
            {/* Reset · Record use (form rules, 2026-12-09): six fields, so Reset; no Cancel — the X closes it */}
            <div className="px-5 py-4 border-t border-gray-100">
              {formErr && <div className="text-[0.8125rem] text-red-600 mb-2">{formErr}</div>}
              <div className="flex gap-3">
              <ResetButton onReset={() => { openUse(useFor.pick ? null : useFor.item, useFor.pick) }} disabled={saving} className="justify-center !px-3 shrink-0" />
              <button disabled={saving} className="btn-maroon flex-1 justify-center disabled:opacity-60"><MinusCircle size={15} className="mr-1" />{saving ? tr('Saving…') : tr('Record use')}</button>
              </div>
            </div>
          </form>
        </div>
      )}

      {moveFor && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/40" onClick={() => !saving && setMoveFor(null)} />
          <form onSubmit={saveMove} className="relative bg-white rounded-xl shadow-2xl w-full max-w-md">
            <div className="px-5 py-4 border-b border-gray-100 flex items-start justify-between">
              <div><h3 className="font-serif text-lg font-bold text-maroon-800">{tr('Move')} — {tr(moveFor.item.name)}</h3>
                <div className="text-[0.8125rem] text-gray-500">{whereText(moveFor.item.locations, moveFor.item.unit)}</div></div>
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
              <div className="col-span-2 text-[0.8125rem] text-gray-500">{tr('The balance does not change; best-before dates move with it.')}</div>
            </div>
            {/* one main button (form rules, 2026-12-09): no Cancel — the X closes it */}
            <div className="px-5 py-4 border-t border-gray-100">
              {formErr && <div className="text-[0.8125rem] text-red-600 mb-2">{formErr}</div>}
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
              <div><h3 className="font-serif text-xl font-bold text-maroon-800">{tr(ledger.name)} — <T>Item history</T></h3>
                {printHeading && <p className="hidden print:block text-[0.8125rem] text-gray-600">{printHeading}</p>}
                {(ledger.locations || []).length > 0 && <p className="text-[0.8125rem] text-gray-600">{tr('Where kept')}: {whereText(ledger.locations, ledger.unit)}</p>}
                <p className="text-[0.8125rem] text-gray-500 mt-0.5">{tr('In stock now')}: <b className="text-gray-800">{q3(ledger.remaining)} {tr(ledger.unit || '')}</b> · {tr('counted from')} {fmtDate(ledger.start_date)}</p>
                {ledgerItem && ledgerItem.received > 0 && <p className="text-[0.8125rem] text-gray-500">{tr('Received in all')}: {sourceSplit(ledgerItem.received_donations, ledgerItem.received_purchased, ledgerItem.received_other, ledgerItem.purchased_amount)}</p>}
                {/* the item's actions (were the row's "More" menu, 2026-12-11) */}
                {ledgerItem && (canWrite || canManage) && (
                  <div className="flex flex-wrap gap-2 mt-3 no-print">
                    {canWrite && ledgerItem.remaining > 0 && <button type="button" onClick={() => openUse(ledgerItem)} className="btn-maroon !py-1.5 !px-3 text-[0.8125rem]"><MinusCircle size={14} className="mr-1" />{tr('Record use')}</button>}
                    {canWrite && ledgerItem.remaining > 0 && <button type="button" onClick={() => openMove(ledgerItem)} className="btn-outline !py-1.5 !px-3 text-[0.8125rem]"><ArrowRightLeft size={14} className="mr-1" />{tr('Move')}</button>}
                    {canManage && <button type="button" onClick={() => countItem(ledgerItem)} className="btn-outline !py-1.5 !px-3 text-[0.8125rem]"><ClipboardCheck size={14} className="mr-1" />{tr('Count stock')}</button>}
                    {canManage && ledgerItem.expired_left > 0 && <button type="button" onClick={() => writeOff(ledgerItem)} className="btn-outline !py-1.5 !px-3 text-[0.8125rem] !border-red-200 !text-red-700"><Trash2 size={14} className="mr-1" />{tr('Write off expired')}</button>}
                  </div>)}</div>
              <div className="flex items-center gap-2 no-print">
                <ExportButtons title={`${tr(ledger.name)} — ${tr('Item history')}${lf.from || lf.to ? ` — ${lf.from ? fmtDate(lf.from) : '…'} – ${lf.to ? fmtDate(lf.to) : '…'}` : ''}`}
                  columns={LEDGER_FILE_COLS.map(([key, label]) => ({ key, label: tr(label) }))} rows={ledgerFileRows(ledgerView.rows, ledger.unit, lang)}
                  total={{ date: tr('Total'), in: q3(ledgerView.inSum), out: q3(ledgerView.usedSum + ledgerView.offSum) }}
                  screen="Consumable Item History" start={lf.from || undefined} end={lf.to || undefined} filters={ledgerFilters()} />
                <button onClick={printLedger} disabled={!ledgerView.rows.length} className="btn-outline !py-2 text-[0.75rem] disabled:opacity-50"><Printer size={14} />{' '}<T>Print</T></button>
                <button onClick={() => setLedger(null)} className="ml-1 text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={20} /></button>
              </div>
            </div>
            <div className="px-6 py-3 flex flex-wrap items-end gap-3 border-b border-gray-100 bg-gray-50/40 no-print">
              <div className="flex-1 min-w-[10rem]"><label className="block text-[0.8125rem] text-gray-600 mb-1"><T>Search</T></label>
                <input className="input" value={lf.q} onChange={(e) => setLf({ ...lf, q: e.target.value })} placeholder={tr('Receipt, donor, purpose…')} /></div>
              <div className="w-[8.5rem]"><label className="block text-[0.8125rem] text-gray-600 mb-1"><T>Show</T></label>
                <Select className="input" value={lf.kind} onChange={(e) => setLf({ ...lf, kind: e.target.value })}>
                  <option value="">{tr('All')}</option><option value="in">{tr('Received')}</option><option value="out">{tr('Used or written off')}</option></Select></div>
              <div className="w-[10rem]"><label className="block text-[0.8125rem] text-gray-600 mb-1"><T>Source</T></label>
                <Select className="input" value={lf.source} onChange={(e) => setLf({ ...lf, source: e.target.value })}>
                  <option value="">{tr('All')}</option>{SOURCES.map((x) => <option key={x} value={x}>{tr(srcLabel(x))}</option>)}</Select></div>
              <div className="w-[10rem]"><label className="block text-[0.8125rem] text-gray-600 mb-1"><T>Location</T></label>
                <Select className="input" value={lf.location} onChange={(e) => setLf({ ...lf, location: e.target.value })}>
                  <option value="">{tr('All')}</option>{ledgerPlaces.map((p) => <option key={p} value={p}>{tr(p)}</option>)}
                  {ledgerHasNoPlace && <option value={NONE}>{tr('Location not set')}</option>}</Select></div>
              <div className="w-[9.5rem]"><label className="block text-[0.8125rem] text-gray-600 mb-1"><T>From</T></label>
                <DateField value={lf.from} max={lf.to || undefined} onChange={(e) => setLf({ ...lf, from: e.target.value })} className="input" /></div>
              <div className="w-[9.5rem]"><label className="block text-[0.8125rem] text-gray-600 mb-1"><T>To</T></label>
                <DateField value={lf.to} min={lf.from || undefined} onChange={(e) => setLf({ ...lf, to: e.target.value })} className="input" /></div>
              {Object.values(lf).some((v) => v !== '') && <button type="button" onClick={() => setLf(NO_LEDGER_FILTER)} className="btn-outline !py-2.5"><RotateCcw size={14} />{' '}<T>Clear</T></button>}
            </div>
            {/* totals for the dates and filters chosen — always shown (2026-12-10) */}
            <div className="px-6 py-2.5 text-[0.875rem] text-gray-700 border-b border-gray-100 flex flex-wrap gap-x-4 gap-y-1">
              <span className="text-gray-500">{lf.from || lf.to ? `${lf.from ? fmtDate(lf.from) : '…'} – ${lf.to ? fmtDate(lf.to) : '…'}` : tr('All dates')}:</span>
              <span><b className="text-emerald-700">+{q3(ledgerView.inSum)}</b> {tr('received')}</span>
              <span><b className="text-red-600">−{q3(ledgerView.usedSum)}</b> {tr('used')}</span>
              <span><b className="text-orange-700">−{q3(ledgerView.offSum)}</b> {tr('written off')}</span>
              <span className="text-gray-500">{tr(ledger.unit || '')} · {ledgerView.rows.length} {tr('entries')}</span></div>
            <div className="overflow-x-auto">
              <table className="w-full text-[0.875rem]">
                <thead><tr className="bg-gray-50 text-left border-b border-gray-100 text-[0.8125rem] text-gray-700">
                  <th className="px-4 py-2.5 font-semibold">{tr('Date')}</th><th className="px-4 py-2.5 font-semibold">{tr('Entry')}</th>
                  <th className="px-4 py-2.5 font-semibold">{tr('Details')}</th><th className="px-4 py-2.5 font-semibold text-right">{tr('In')}</th>
                  <th className="px-4 py-2.5 font-semibold text-right">{tr('Out')}</th><th className="px-4 py-2.5 font-semibold text-right">{tr('Balance')}</th><th className="px-2 py-2.5 no-print"></th>
                </tr></thead>
                <tbody className="divide-y divide-gray-100">
                  {ledgerView.rows.map((e, k) => (
                    <tr key={k} data-focus-id={e.ref} className={e.status === 'Cancelled' ? 'text-gray-400 line-through' : LEDGER_OFF[e.status] ? 'text-gray-400' : ''}>
                      <td className="px-4 py-2.5 whitespace-nowrap">{fmtDate(e.date)}</td>
                      <td className="px-4 py-2.5"><Pill tone={entryTone(e)}>{tr(entryLabel(e))}</Pill>{LEDGER_OFF[e.status] && <span className="ml-1"><Pill tone={LEDGER_OFF[e.status]}>{tr(e.status)}</Pill></span>}<div className="font-mono text-[0.8125rem] text-gray-500 mt-0.5">{sourceRef(e, e.ref)}</div></td>
                      <td className="px-4 py-2.5 text-[0.875rem]">{entryDetail(e, ledger.unit, lang)}
                        {e.status === 'Waiting' && <div className="text-[0.8125rem] text-amber-700">{q3(e.waiting)} {tr(ledger.unit || '')} {tr('not received at the store yet')}</div>}
                        {e.kind !== 'Move' && e.location && <div className="text-[0.8125rem] text-gray-600">{e.kind === 'Use' ? tr('From') : tr('Kept in')}: {tr(e.location)}</div>}
                        {e.expiry_date && <div className="text-[0.8125rem] text-amber-700">{tr('Expiry date')} {fmtDate(e.expiry_date)}</div>}
                        <div className="text-[0.8125rem] text-gray-500">{staffName(e.by_name || e.by)} · {fmtStamp(e.at)}</div></td>
                      <td className="px-4 py-2.5 text-right tabular-nums text-emerald-700">{e.in != null ? `+${q3(e.in)}` : ''}</td>
                      <td className={`px-4 py-2.5 text-right tabular-nums ${LEDGER_OFF[e.status] ? '' : 'text-red-600'}`}>{e.out != null ? `−${q3(e.out)}` : ''}</td>
                      <td className="px-4 py-2.5 text-right tabular-nums font-semibold">{q3(e.balance)}</td>
                      <td className="px-2 py-2.5 no-print"><div className="flex gap-1">
                        {e.kind === 'Use' && <button onClick={() => openSlip(e.id)} title={tr('Issue slip')} aria-label={tr('Issue slip')} className="w-7 h-7 grid place-items-center rounded-lg border border-blue-200 text-blue-700 hover:bg-blue-50"><ReceiptIcon size={13} /></button>}
                        {canManage && e.kind === 'Use' && e.status === 'Active' && (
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
            <TempleHeading nameClass="font-serif text-lg font-bold text-maroon-800" placeClass="text-sm text-gray-600" />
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

// Expiry (was "Batches & Expiry", 2026-12-10): every lot (receipt) with stock left and its best-before date,
// soonest first, for the next 7 / 30 / 90 days or all. The Store Manager can add or correct a date
// (receipts made without one) and write off an expired lot's item right from its row.
const WINDOWS = [['7', 'Next 7 days'], ['30', 'Next 30 days'], ['90', 'Next 90 days'], ['all', 'All with stock']]
function Batches({ canEdit, items = [], onWriteOff, tabs }) {
  const [win, setWin] = useState('30')
  const [cat, setCat] = useState('')
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [edit, setEdit] = useState(null)
  const [saving, setSaving] = useState(false)
  const busy = useRef(false)                     // one click saves once
  const load = useCallback(() => {
    setLoading(true); setErr('')
    StoresAPI.batches(win === 'all' ? { show: 'all' } : { show: 'expiring', days: Number(win) }).then((d) => setRows(d.items || []))
      .catch((ex) => { setRows([]); setErr(errText(ex, 'Could not load the lots.')) }).finally(() => setLoading(false))
  }, [win])
  useEffect(() => { load() }, [load])
  const shown = rows.filter((b) => !cat || String(b.category_id) === cat)
  const winLabel = tr(WINDOWS.find(([k]) => k === win)[1])
  const catName = items.find((i) => String(i.category_id) === cat)?.name
  const fileCols = [['name', 'Item'], ['lot', 'Lot'], ['from', 'From'], ['where', 'Kept in'], ['received', 'Received'],
    ['left', 'Left'], ['quantity', 'Quantity received'], ['unit', 'Unit'], ['expiry', 'Expiry date'], ['status', 'Status']].map(([key, label]) => ({ key, label: tr(label) }))
  const fileRows = shown.map((b) => ({ name: tr(b.name), lot: sourceRef(b, b.ref), from: `${b.source ? `${tr(srcLabel(b.source))} · ` : ''}${b.kind === 'Donation' ? staffName(b.detail) : tr(b.detail || '')}`,
    where: placeName(b.location), received: fmtDate(b.received), left: q3(b.left), quantity: q3(b.quantity), unit: tr(b.unit || ''),
    expiry: b.expiry_date ? fmtDate(b.expiry_date) : '—', status: daysText(b) }))
  const writeOffItem = async (b) => {
    const item = items.find((i) => i.category_id === b.category_id)
    if (item && onWriteOff && await onWriteOff(item)) load()
  }
  // the date can be cleared (blank); one before the lot was received is refused here and on the server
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
      {/* two rows (2026-12-11): tabs · Download, then the window and item */}
      <div className="px-4 py-3 border-b border-gray-100 space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        {tabs}
        <div className="ml-auto">
          <ExportButtons label={tr('Download')} title={`${tr('Consumable Stock')} — ${tr('Expiry')} — ${winLabel}${catName ? ` — ${tr(catName)}` : ''}`}
            columns={fileCols} rows={fileRows} screen="Consumable Stock — Expiry" noDates
            filters={[['Expiring', winLabel], catName && ['Item', catName]].filter(Boolean)} />
        </div>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <FilterField label="Item" className="w-full sm:w-48">
          <Select className="input" value={cat} onChange={(e) => setCat(e.target.value)} aria-label={tr('Item')}>
            <option value="">{tr('All items')}</option>
            {items.map((i) => <option key={i.category_id} value={String(i.category_id)}>{tr(i.name)}</option>)}
          </Select></FilterField>
        <FilterField label="Expiring">
          <TabBar size="sm" align="start" label={tr('Expiring')} value={win} onChange={setWin}
            items={WINDOWS.map(([value, label]) => ({ value, label: tr(label), title: value === 'all' ? undefined : tr('Expired lots are always listed') }))} /></FilterField>
        {(cat || win !== '30') && <button type="button" onClick={() => { setCat(''); setWin('30') }} className="pb-2.5 text-[0.8125rem] font-semibold text-maroon-700 hover:underline"><T>Clear filters</T></button>}
      </div>
        <div className="text-[0.8125rem] text-gray-500">{tr('Uses take from the lot that expires first. Expired lots are always listed.')}</div>
      </div>
      <div className="overflow-x-auto"><table className="w-full text-[0.9375rem]">
        <thead><tr className="bg-gray-50 text-left border-b border-gray-100">
          {['Item', 'Lot', 'Received', 'Left', 'Expiry date', 'Status', ''].map((h) => <th key={h} scope="col" className={`px-3 py-2.5 text-[0.875rem] font-semibold text-gray-700 whitespace-nowrap ${h === 'Left' ? 'text-right' : ''}`}>{h ? tr(h) : <span className="sr-only">{tr('Actions')}</span>}</th>)}</tr></thead>
        <tbody className="divide-y divide-gray-100">
          {shown.map((b) => (
            <tr key={`${b.kind}-${b.id}-${b.location_id ?? NONE}-${b.left}`} className={b.status === 'Expired' ? 'bg-red-50/60' : ''}>
              <td className="px-3 py-2.5 font-semibold text-gray-800">{tr(b.name)}</td>
              <td className="px-3 py-2.5"><span className="font-mono text-[0.8125rem]">{sourceRef(b, b.ref)}</span><div className="text-[0.8125rem] text-gray-500">{b.source && <b className="font-semibold">{tr(srcLabel(b.source))} · </b>}{b.kind === 'Donation' ? staffName(b.detail) : tr(b.detail)}</div>
                <div className="text-[0.8125rem] text-gray-600">{tr('Kept in')}: {placeName(b.location)}</div></td>
              <td className="px-3 py-2.5 whitespace-nowrap">{fmtDate(b.received)}</td>
              <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap"><b>{q3(b.left)}</b> <span className="text-gray-500">/ {q3(b.quantity)} {tr(b.unit || '')}</span></td>
              <td className="px-3 py-2.5 whitespace-nowrap">{b.expiry_date ? fmtDate(b.expiry_date) : '—'}</td>
              <td className="px-3 py-2.5"><ExpiryPill b={b} /></td>
              <td className="px-3 py-2.5"><div className="flex items-center justify-end gap-2 whitespace-nowrap">
                {canEdit && b.status === 'Expired' && (
                  <button type="button" onClick={() => writeOffItem(b)} className="h-8 px-3 rounded-lg border border-red-200 text-red-700 hover:bg-red-50 text-[0.8125rem] font-semibold inline-flex items-center gap-1.5"><Trash2 size={14} />{tr('Write off')}</button>)}
                {canEdit && <button onClick={() => setEdit({ ...b, expiry_date: b.expiry_date || '' })} title={tr('Set expiry date')} aria-label={tr('Set expiry date')}
                  className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-700 hover:text-maroon-700"><Pencil size={14} /></button>}
              </div></td>
            </tr>))}
          {!shown.length && (rows.length
            ? <tr><td colSpan={7} className="px-4 py-8 text-center text-gray-500 text-sm">{tr('Nothing matches these filters.')}</td></tr>
            : <TableStates colSpan={7} loading={loading} error={err} onRetry={load}
                empty={win === 'all' ? tr('No stock left in any lot.') : tr('Nothing expires in the next {n} days.').replace('{n}', win)} />)}
        </tbody></table></div>
      {edit && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/40" onClick={() => !saving && setEdit(null)} />
          <form onSubmit={saveDate} className="relative bg-white rounded-xl shadow-2xl w-full max-w-sm">
            <div className="px-5 py-4 border-b border-gray-100 relative pr-12">
              <button type="button" disabled={saving} onClick={() => setEdit(null)} className="absolute right-4 top-4 text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={18} /></button><h3 className="font-serif text-lg font-bold text-maroon-800"><T>Expiry date</T></h3>
              <div className="text-[0.8125rem] text-gray-500">{tr(edit.name)} · {sourceRef(edit, edit.ref)} · {tr('received')} {fmtDate(edit.received)}</div></div>
            <div className="px-5 py-4"><DateField min={edit.received || undefined} value={edit.expiry_date} onChange={(e) => setEdit({ ...edit, expiry_date: e.target.value })} /></div>
            {/* one main button (form rules, 2026-12-09): no Cancel — the X and a click outside close it */}
            <div className="px-5 py-4 border-t border-gray-100">
              {dateWhy && <div className="text-[0.8125rem] text-red-600 mb-2">{dateWhy}</div>}
              <button disabled={saving || !!dateWhy} className="btn-maroon w-full justify-center disabled:opacity-60">{saving ? tr('Saving…') : tr('Save')}</button>
            </div>
          </form>
        </div>)}
    </div>
  )
}
