import React, { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Boxes, Store, Gavel, BadgeIndianRupee, Archive, Search, PackageOpen, XCircle, Tags, AlertTriangle, MapPin, Send, SearchX, MoreHorizontal, List, LayoutGrid, X } from 'lucide-react'
import { PageTitle, StatTile, KpiGrid, FilterPanel, FilterField, FilterActions, Pill, Pager, inr, num, fmtDate } from '../../../components/admin/ui.jsx'
import { useFilterParams } from '../../../hooks/useUrlState.js'
import TabBar from '../../../components/common/TabBar.jsx'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { canAccessKey } from '../../../auth/access.js'
import { useAuth } from '../../../auth/AuthContext.jsx'
import { TableStates } from '../../../components/common/states.jsx'
import { Select, Checkbox } from '../../../components/common/Field.jsx'
import { promptDialog, toast } from '../../../components/common/Dialog.jsx'
import { T, tr, personName, useLang, gramUnit } from '../../../i18n/LanguageContext.jsx'
import { itemPath, STATUS_TONE, STATUSES, AWAITING, ISSUED, MISSING, KEPT, WRITEOFF_REQ, StickerSheet, BundleBadge, canWriteStores, canPrintStickers, canDamageStock, canPlaceStock, canIssueStock, staffName, useStoresMeta, sourceRef, DeityBadge, StoresTabs } from './shared.jsx'
import { IssueDrawer } from './issue.jsx'
import { memberField } from '../../../components/admin/CommitteeMemberSelect.jsx'

const SIZE = 25
// Stock Register tabs (2026-11-16): what the temple holds / what has left for good
const IN_HAND = ['In Store', ISSUED, 'In Auction', 'In Open Sale', MISSING, WRITEOFF_REQ, AWAITING]
const GONE_OUT = ['Sold', 'Written Off', KEPT, 'Used Up']
const CHIP = { 'In Store': [Store, '#059669'], [ISSUED]: [Send, '#8a1c1c'], 'In Auction': [Gavel, '#d97706'], 'In Open Sale': [BadgeIndianRupee, '#7c3aed'],
  [MISSING]: [SearchX, '#dc2626'], [WRITEOFF_REQ]: [AlertTriangle, '#b45309'], [AWAITING]: [MapPin, '#c2410c'],
  Sold: [BadgeIndianRupee, '#2563eb'], 'Written Off': [Archive, '#6b7280'], [KEPT]: [Send, '#6b7280'],
  'Used Up': [Archive, '#6b7280'] }   // a bundle used up — without it the chip row crashed the page (2026-12-07)
const ALWAYS = ['In Store', ISSUED, MISSING, 'Sold', 'Written Off']
// Plain names on this screen (2026-12-12): "Issued" is "Lent out" (the menu says Items Lent Out); a piece with no
// location yet is "Not placed yet" — the stored status values do not change
const statusLabel = (st) => (st === ISSUED ? 'Lent out' : st === AWAITING ? 'Not placed yet' : st)
// Source words as on Stock Reports and the menu ("Purchased Items") — 2026-12-12; the stored values stay Bought / Other
const ORIGIN_LABEL = { Donated: 'Donated', Bought: 'Purchased', Other: 'Opening stock' }

// Where a piece came from, with its proof — two short lines
function cameFrom(r, lang) {
  const c = r.came_from || {}
  const date = r.received_on ? fmtDate(r.received_on) : ''
  if (c.kind === 'Donated') return [`${tr('Donated')}${c.who ? ` · ${personName({ name: c.who }, lang)}` : ''}`, [sourceRef(r), date]]
  if (c.kind === 'Hundi') return [tr('Hundi'), [c.ref, date]]
  if (c.kind === 'Bought') return [`${tr('Purchased')}${c.who ? ` · ${c.who}` : ''}`, [c.bill ? `${tr('Bill')} ${c.bill}` : c.ref, date]]
  return [tr(!c.kind || c.kind === 'Manual entry' ? 'Purchased item' : c.kind), [c.ref, c.verified_by && `${tr('verified by')} ${staffName(c.verified_by)}`]]
}

// The ⋯ menu of a row: fixed position so the table's scroll box does not clip it
function RowMenu({ actions }) {
  const [at, setAt] = useState(null)
  const btn = useRef(null)
  useEffect(() => {
    if (!at) return undefined
    const close = () => setAt(null)
    window.addEventListener('scroll', close, true); window.addEventListener('resize', close)
    return () => { window.removeEventListener('scroll', close, true); window.removeEventListener('resize', close) }
  }, [at])
  if (!actions.length) return null
  return (
    <>
      <button ref={btn} title={tr('More actions')} aria-label={tr('More actions')} aria-haspopup="menu" aria-expanded={!!at}
        onClick={() => { const b = btn.current.getBoundingClientRect(); setAt({ top: b.bottom + 4, right: window.innerWidth - b.right }) }}
        className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-700 hover:bg-gray-50"><MoreHorizontal size={15} /></button>
      {at && <>
        <div className="fixed inset-0 z-40" onClick={() => setAt(null)} />
        <div role="menu" style={{ top: at.top, right: at.right }} className="fixed z-50 w-max min-w-[12rem] bg-white rounded-lg border border-gray-200 shadow-lg py-1">
          {actions.map(([label, Icon, run, tone]) => (
            <button key={label} role="menuitem" onClick={() => { setAt(null); run() }}
              className={`w-full text-left px-3 py-2 text-[0.8125rem] inline-flex items-center gap-2 hover:bg-gray-50 ${tone || 'text-gray-800'}`}><Icon size={14} />{label}</button>))}
        </div></>}
    </>
  )
}
const errText = (ex, fallback) => tr(getErrorMessage(ex, fallback)).replace(/^Value error, /, '')

export default function StockRegister() {
  const { user } = useAuth()
  const { lang } = useLang()
  const canWrite = canWriteStores(user)
  const canDamage = canDamageStock(user)   // ask to write off: Store Manager + Administrator (Committee approves)
  const canPlace = canPlaceStock(user)     // Store Manager + Administrator
  const canIssue = canIssueStock(user)     // Store Manager + Administrator
  const canPrint = canPrintStickers(user)  // print a sticker again: not Counter Staff (2026-11-27)
  // Issue from the register again (client, 2026-12-07): a row's Issue, or tick In Store pieces → Issue selected.
  // Items Lent Out keeps the slips and the returns.
  const canPick = canPrint || canPlace || canIssue   // the tick boxes serve Print stickers, Place selected and Issue selected
  const canTag = canAccessKey(user, 'stores/pending')
  const { categories, locations, activeLocations } = useStoresMeta()
  const tagged = categories.filter((c) => c.tracking === 'Tagged')

  // Clean-up (user, 2026-12-12) — the screen follows the app's list template:
  //  • ONE row of status chips (In hand and its statuses · Gone out and its statuses) instead of the In hand /
  //    Gone out tabs plus a second chip row;
  //  • ONE labelled filter bar, the same for "List of pieces" and "Count by item type", with Apply + Clear like
  //    every other register (the boxes are a draft until Apply — FilterActions marks unapplied changes);
  //  • the filters live in the URL (survive Back / refresh). Links still open it filtered: ?status=In Store,
  //    ?q=DON-…, ?deity_used=true, ?origin=Bought, ?location_id=3.
  // held: '' (automatic: In hand, or everything while searching) · in · out · all
  const {
    q, setQ, category_id: categoryId, setCategory_id: setCategoryId, location_id: locationId, setLocation_id: setLocationId,
    origin, setOrigin, deity_used: deityUsed, setDeity_used: setDeityUsed, applied: A, appliedKey, apply, pending, setFilters,
  } = useFilterParams({ q: '', category_id: '', location_id: '', origin: '', deity_used: '', status: '', held: '', view: 'pieces', page: 1 },
    { draft: ['q', 'category_id', 'location_id', 'origin', 'deity_used'] })
  const status = STATUSES.includes(A.status) ? A.status : ''
  const view = A.view === 'byitem' ? 'byitem' : 'pieces'
  const held = status ? (GONE_OUT.includes(status) ? 'out' : 'in')
    : ['in', 'out', 'all'].includes(A.held) ? A.held : (A.q ? 'all' : 'in')   // a search looks at every piece (2026-12-08)
  const page = Math.max(1, Number(A.page) || 1)
  const boxes = { q: A.q, category_id: /^\d+$/.test(A.category_id) ? A.category_id : '', location_id: /^\d+$/.test(A.location_id) ? A.location_id : '',
    origin: ['Donated', 'Bought', 'Other'].includes(A.origin) ? A.origin : '', deity_used: ['true', 'false'].includes(A.deity_used) ? A.deity_used : '' }
  const boxParams = Object.fromEntries(Object.entries(boxes).filter(([, v]) => v))

  const [byItem, setByItem] = useState(null)
  const [rows, setRows] = useState([])
  const [total, setTotal] = useState(0)
  const [sum, setSum] = useState(null)
  const [pendingCount, setPendingCount] = useState(null)
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')
  const [picked, setPicked] = useState({})
  const [stickers, setStickers] = useState(null)
  const [moveFor, setMoveFor] = useState(null)
  const [placeFor, setPlaceFor] = useState(null)   // { items: [...], location_id, note }
  const [placing, setPlacing] = useState(false)          // Place or Move in progress
  const busy = useRef(false)                               // one click saves once
  const [issueFor, setIssueFor] = useState(null)   // pieces to issue

  const listKey = `${appliedKey}|${status}|${held}|${page}`
  const load = useCallback(async () => {
    setLoading(true); setLoadErr('')
    try {
      const [d, s] = await Promise.all([
        StoresAPI.items({ ...boxParams, ...(status ? { status } : {}), ...(held !== 'all' ? { held } : {}), page, size: SIZE }),
        // the chips count what the filter boxes show (not the chip itself) — 2026-12-07
        StoresAPI.summary(boxParams),
      ])
      setRows(d.items); setTotal(d.total); setSum(s)
    } catch (ex) {
      setLoadErr(errText(ex, "Couldn't load the stock register — check your connection and retry."))
      setRows([])
    } finally { setLoading(false) }
  }, [listKey]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load() }, [load])
  useEffect(() => {
    if (view !== 'byitem') return
    setByItem(null)
    StoresAPI.itemsByType(boxParams)
      .then((d) => setByItem(d.items)).catch((ex) => { setByItem([]); toast(errText(ex, 'Could not load the summary.'), 'error') })
  }, [view, appliedKey]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { StoresAPI.pending().then((r) => setPendingCount(r.total)).catch(() => setPendingCount(null)) }, [])
  useEffect(() => { setPicked({}) }, [listKey])

  const by = sum?.by_status || {}
  const c = (s) => by[s]?.count ?? 0
  const pickedRows = rows.filter((r) => picked[r.id])
  const pickedAwaiting = pickedRows.filter((r) => r.status === AWAITING)
  const emptyBundle = (r) => r.bundle && r.pieces < 1   // every piece is out in its parts (PAN-00051/2 …)
  const issuable = (r) => r.status === 'In Store' && !emptyBundle(r)
  const pickedInStore = pickedRows.filter(issuable)
  const groupTotal = (list) => list.reduce((n, st) => n + c(st), 0)
  // the chips count PIECES, the list has one row per tag — a bundle is one row with several pieces, so the
  // two differ; say both when they do (the chip said 56, the list "48 pieces" — 2026-12-12)
  const shownPieces = status ? c(status) : groupTotal(held === 'out' ? GONE_OUT : held === 'all' ? [...IN_HAND, ...GONE_OUT] : IN_HAND)
  const bundled = sum && total !== shownPieces
  const showStatus = (st) => setFilters({ status: st, held: '', page: 1 })
  const showGroup = (h) => setFilters({ status: '', held: h, page: 1 })
  const doApply = () => apply({ page: 1, ...(q.trim() ? { held: 'all', status: '' } : held === 'all' && !status ? { held: '' } : {}) })
  const clear = () => setFilters({ q: '', category_id: '', location_id: '', origin: '', deity_used: '', page: 1, ...(held === 'all' ? { held: '' } : {}) })
  const catName = tagged.find((x) => String(x.id) === boxes.category_id)?.name
  const locName = locations.find((l) => String(l.id) === boxes.location_id)?.name
  // what the boxes filter now, in words — under the bar, with "Clear filters"
  const activeText = [boxes.q && `${tr('Search')}: "${boxes.q}"`, catName && `${tr('Item type')}: ${tr(catName)}`, boxes.location_id && `${tr('Location')}: ${locName ? tr(locName) : '…'}`,
    boxes.origin && `${tr('Source')}: ${tr(ORIGIN_LABEL[boxes.origin])}`,
    boxes.deity_used && `${tr('Used for the deity')}: ${tr(boxes.deity_used === 'true' ? 'Yes' : 'No')}`].filter(Boolean)
  const rowActions = (r) => [
    // [menu label, icon, action, colour, short label for the row's button]
    canIssue && issuable(r) && [tr('Issue'), Send, () => setIssueFor([r]), 'text-maroon-700', tr('Issue')],
    canPlace && r.status === AWAITING && [tr('Place in a location'), MapPin, () => setPlaceFor({ items: [r], location_id: '', note: '' }), 'text-orange-700', tr('Place')],
    canWrite && ['In Store', 'In Open Sale'].includes(r.status) && !emptyBundle(r) && [tr('Move to another location'), PackageOpen, () => setMoveFor({ item: r, location_id: '' }), 'text-blue-700', tr('Move')],
    canDamage && ['In Store', AWAITING].includes(r.status) && !emptyBundle(r) && [tr('Ask to write off'), XCircle, () => writeOff(r), 'text-red-600', tr('Write off')],
  ].filter(Boolean)
  // the notices that used to be loose links over the filters — one small box (2026-12-12)
  const notices = sum ? [
    canTag && pendingCount > 0 && { key: 'tag', text: `${num(pendingCount)} ${tr('donation receipt(s) are waiting to be tagged')}`, to: '/admin/stores/pending', go: tr('Tag now') },
    sum.deity_used_in_store > 0 && { key: 'deity', text: `${num(sum.deity_used_in_store)} ${tr('piece(s) used for the deity are back in the store')}`, go: tr('Show them'),
      run: () => setFilters({ q: '', category_id: '', location_id: '', origin: '', deity_used: 'true', status: 'In Store', held: '', view: 'pieces', page: 1 }) },
    canAccessKey(user, 'stores/manual') && sum.pending_manual > 0 && { key: 'manual', text: `${num(sum.pending_manual)} ${tr('purchased item(s) waiting for committee')}`,
      to: '/admin/stores/manual?status=Pending%20Verification', go: tr('Open') },
  ].filter(Boolean) : []

  async function writeOff(item) {
    const res = await promptDialog({
      title: `${tr('Ask to write off')} — ${item.tag_id}`, tone: 'danger', confirmLabel: tr('Send to committee'),
      message: tr('A committee member approves it in Write-offs & Approvals. Until then the item stays in the register and cannot be issued or sold.'),
      // a bundle: only the damaged pieces (1 torn pancha of 8) — 2026-11-27
      fields: [...(item.bundle ? [{ k: 'pieces', label: `${tr('How many?')} (1 – ${item.pieces})`, type: 'number', prefix: '', required: true, defaultValue: '1' }] : []),
        { k: 'reason', label: tr('Reason'), required: true, placeholder: tr('e.g. Torn, cannot be used') },
        await memberField(lang)],      // ONE member decides it (2026-12-10)
    })
    if (!res) return
    if (res.reason.trim().length < 5) { toast(tr('Enter the reason (at least 5 characters).'), 'error'); return }
    if (!res.committee_member_id) { toast(tr('Choose the committee member who will approve the write-off.'), 'error'); return }
    const n = item.bundle ? Number(res.pieces) : null
    if (item.bundle && !(Number.isInteger(n) && n >= 1 && n <= item.pieces)) { toast(`${item.tag_id}: ${tr('enter how many pieces — 1 to')} ${item.pieces}.`, 'error'); return }
    try { await StoresAPI.writeOff(item.id, res.reason.trim(), n, Number(res.committee_member_id)); toast(tr('Sent to the committee for approval.')); load(); window.dispatchEvent(new Event('stores:changed')) }
    catch (ex) { toast(errText(ex, 'Could not write off this piece.'), 'error') }
  }

  async function doPlace(e) {
    e.preventDefault()
    if (busy.current || !placeFor.location_id) return
    busy.current = true; setPlacing(true)
    try {
      const res = await StoresAPI.place({ ids: placeFor.items.map((i) => i.id), location_id: Number(placeFor.location_id),
        note: placeFor.note.trim() || null })
      toast(`${res.items.length} ${tr('piece(s) placed in')} ${tr(res.items[0]?.location || '')}.`)
      setPlaceFor(null); setPicked({}); load()
      window.dispatchEvent(new Event('stores:changed'))   // sidebar badge
    } catch (ex) { toast(errText(ex, 'Could not place these pieces.'), 'error') }
    finally { busy.current = false; setPlacing(false) }
  }

  async function doMove(e) {
    e.preventDefault()
    if (busy.current || !moveFor.location_id) return
    busy.current = true; setPlacing(true)
    try {
      await StoresAPI.move(moveFor.item.id, { location_id: Number(moveFor.location_id) })
      toast(tr('Moved.')); setMoveFor(null); load()
    } catch (ex) { toast(errText(ex, 'Could not move this piece.'), 'error') }
    finally { busy.current = false; setPlacing(false) }
  }

  const chip = (st) => (
    <StatTile key={st} icon={(CHIP[st] || [Boxes])[0]} color={(CHIP[st] || [, '#6b7280'])[1]} title={tr(statusLabel(st))} value={sum ? num(c(st)) : '—'}
      active={status === st} onClick={() => showStatus(st)} />)
  const shownIn = (list) => list.filter((st) => !sum || c(st) > 0 || ALWAYS.includes(st))

  return (
    <div>
      {/* 2026-12-08 (client): the "Track item" box went — the search below finds a piece by its ID (or a sticker
          scan), and its row opens the history. 2026-12-10: the General Stock | Consumable Stock tabs moved to
          their own centred row under the title, so they sit in the same place on both screens */}
      <PageTitle middle={<StoresTabs group="stock" />} title={tr('Stock Register')} subtitle={tr('Every tagged piece — where it is and where it went.')}
        actions={<span className="inline-flex flex-wrap items-center gap-2">
          {canPlace && pickedAwaiting.length > 0 && <button onClick={() => setPlaceFor({ items: pickedAwaiting, location_id: '', note: '' })} className="btn-outline !py-2.5 !border-orange-300 !text-orange-700"><MapPin size={15} />{' '}{tr('Place selected')} ({pickedAwaiting.length})</button>}
          {canPrint && <button disabled={!pickedRows.length} onClick={() => setStickers(pickedRows)} title={pickedRows.length ? undefined : tr('Tick pieces first')} className="btn-outline !py-2.5 disabled:opacity-50 disabled:cursor-not-allowed"><Tags size={15} />{' '}{tr('Print stickers')}{pickedRows.length > 0 && ` (${pickedRows.length})`}</button>}
          {/* Issue items moved here from Items Lent Out; Manual Stock Entry went (Purchased Items is in the menu) — 2026-12-08 */}
          {/* one button: "Issue selected (3)" when pieces are ticked, else "Issue items" (search / scan in the drawer) */}
          {canIssue && <button onClick={() => setIssueFor(pickedInStore)} className="btn-maroon !py-2.5"><Send size={16} />{' '}
            {pickedInStore.length ? `${tr('Issue selected')} (${pickedInStore.length})` : tr('Issue items')}</button>}
        </span>} />

      {/* 2026-12-08: the "Register balances" bar shows only when the numbers do not add up */}
      {sum && !sum.balanced && (
        <div className="mb-3 inline-flex items-center gap-1.5 text-[0.8125rem] font-semibold rounded-lg px-4 py-2 border bg-red-50 border-red-200 text-red-700">
          <AlertTriangle size={15} />{tr('Received')} {num(sum.received)} ≠ {STATUSES.map((st) => `${tr(statusLabel(st))} ${num(c(st))}`).join(' + ')}</div>)}
      {notices.length > 0 && (
        <div role="status" className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-[0.8125rem] text-amber-900 space-y-1">
          {notices.map((n) => (
            <div key={n.key} className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
              <AlertTriangle size={14} className="text-amber-600 shrink-0" aria-hidden="true" /><span>{n.text}</span>
              {n.to ? <Link to={n.to} className="font-semibold text-maroon-700 hover:underline">{n.go} →</Link>
                : <button type="button" onClick={n.run} className="font-semibold text-maroon-700 hover:underline">{n.go} →</button>}
            </div>))}
        </div>)}

      {/* ONE row of status chips (2026-12-12): what the temple holds, then what has left for good */}
      {view === 'pieces' && <KpiGrid variant="chips" label={tr('Pieces by status')} className="mb-3 items-center">
        <StatTile icon={Boxes} color="#8a1c1c" title={tr('All')} value={sum ? num(groupTotal([...IN_HAND, ...GONE_OUT])) : '—'}
          active={!status && held === 'all'} onClick={() => showGroup('all')} />
        {/* each group stays together when the row wraps: In hand and its statuses, then Gone out and its statuses */}
        <span className="inline-flex flex-wrap sm:flex-wrap max-sm:flex-nowrap gap-2 shrink-0 sm:pl-2 sm:border-l sm:border-gray-200">
          <StatTile icon={Store} color="#059669" title={tr('In hand')} sub={tr('Everything the temple still holds')} value={sum ? num(groupTotal(IN_HAND)) : '—'}
            active={!status && held === 'in'} onClick={() => showGroup('in')} />
          {shownIn(IN_HAND).map(chip)}
        </span>
        <span className="inline-flex flex-wrap sm:flex-wrap max-sm:flex-nowrap gap-2 shrink-0 sm:pl-2 sm:border-l sm:border-gray-200">
          <StatTile icon={Archive} color="#6b7280" title={tr('Gone out')} sub={tr('Sold, written off or kept — no longer with the temple')} value={sum ? num(groupTotal(GONE_OUT)) : '—'}
            active={!status && held === 'out'} onClick={() => showGroup('out')} />
          {shownIn(GONE_OUT).map(chip)}
        </span>
      </KpiGrid>}

      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        {/* the view first, like Balance · History · Expiry on Consumable Stock */}
        <div className="px-5 pt-4 flex flex-wrap items-center justify-between gap-2">
          <TabBar size="sm" align="start" iconOnlyOnPhone label={tr('View')} value={view} onChange={(v) => setFilters({ view: v, page: 1 })}
            items={[['pieces', tr('List of pieces'), List], ['byitem', tr('Count by item type'), LayoutGrid]].map(([k, label, Icon]) => ({ value: k, label, icon: Icon }))} />
          {view === 'pieces' && !loading && !loadErr && <span className="text-[0.8125rem] text-gray-500" title={bundled ? tr('A bundle is one entry with several pieces') : undefined}>{bundled ? `${num(total)} ${tr('entries')} · ${num(shownPieces)} ${tr('pieces')}` : `${num(total)} ${tr(total === 1 ? 'piece' : 'pieces')}`}</span>}
        </div>
        <FilterPanel active={activeText.length}>
        <div className="px-5 py-4 flex flex-wrap items-end gap-3">
          <FilterField label="Search ID, donor, receipt or bill" className="flex-1 min-w-[12rem]">
            <div className="relative"><Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
              <input className="input !pl-9" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && doApply()} placeholder={tr('e.g. PAN-00003 or a name')} /></div></FilterField>
          <FilterField label="Item type" className="w-[10rem]">
            <Select className="input" value={categoryId} onChange={(e) => setCategoryId(e.target.value)}><option value="">{tr('All')}</option>{tagged.map((x) => <option key={x.id} value={x.id}>{tr(x.name)}</option>)}</Select></FilterField>
          <FilterField label="Location" className="w-[9rem]">
            <Select className="input" value={locationId} onChange={(e) => setLocationId(e.target.value)}><option value="">{tr('All')}</option>{locations.map((l) => <option key={l.id} value={l.id}>{tr(l.name)}</option>)}</Select></FilterField>
          <FilterField label="Source" className="w-[9rem]">
            <Select className="input" value={origin} onChange={(e) => setOrigin(e.target.value)}><option value="">{tr('All')}</option>
              {Object.entries(ORIGIN_LABEL).map(([v, l]) => <option key={v} value={v}>{tr(l)}</option>)}</Select></FilterField>
          <FilterField label="Used for the deity" className="w-[9rem]">
            <Select className="input" value={deityUsed} onChange={(e) => setDeityUsed(e.target.value)}><option value="">{tr('All')}</option>
              <option value="true">{tr('Yes')}</option><option value="false">{tr('No')}</option></Select></FilterField>
          <FilterActions onApply={doApply} onClear={clear} pending={pending} />
        </div>
        </FilterPanel>
        {activeText.length > 0 && (
          <div className="px-5 pb-3 -mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[0.8125rem] text-gray-600">
            <span className="font-semibold text-gray-700">{tr('Filtered by')}:</span><span>{activeText.join(' · ')}</span>
            <button type="button" onClick={clear} className="font-semibold text-maroon-700 hover:underline"><T>Clear filters</T></button>
          </div>)}
        {view === 'byitem' ? (
        <div className="overflow-x-auto border-t border-gray-100">
          <table className="w-full text-sm">
            <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
              <th className="px-4 py-3 font-semibold">{tr('Item type')}</th>
              {[tr('In Store'), tr('Lent out'), tr('In auction / sale'), tr('Missing'), tr('In hand'), tr('Gone out')].map((h) => <th key={h} className="px-4 py-3 font-semibold text-right whitespace-nowrap">{h}</th>)}
            </tr></thead>
            <tbody className="divide-y divide-gray-100">
              {(byItem || []).map((x) => (
                <tr key={x.category_id} className="hover:bg-gray-50/60 cursor-pointer" title={tr('Show these pieces')}
                  onClick={() => setFilters({ category_id: String(x.category_id), view: 'pieces', status: '', held: '', page: 1 })}>
                  <td className="px-4 py-3 font-semibold text-maroon-800">{tr(x.name)}</td>
                  {[x.in_store, x.issued, x.on_sale, x.missing].map((n, i) => <td key={i} className={`px-4 py-3 text-right tabular-nums ${n ? (i === 3 ? 'text-red-700 font-semibold' : 'text-gray-800') : 'text-gray-300'}`}>{num(n)}</td>)}
                  <td className="px-4 py-3 text-right tabular-nums font-bold text-gray-900">{num(x.in_hand)}
                    {x.weighed && x.grams_in_hand > 0 && <span className="block text-[0.6875rem] font-normal text-gray-500">{num(x.grams_in_hand)} {gramUnit()}</span>}</td>
                  <td className={`px-4 py-3 text-right tabular-nums ${x.gone_out ? 'text-gray-600' : 'text-gray-300'}`}>{num(x.gone_out)}</td>
                </tr>))}
              {!(byItem || []).length && <TableStates colSpan={7} loading={byItem === null}
                empty={activeText.length ? tr('Nothing matches these filters.') : canWrite ? tr('No pieces found. Tag items from Donation Items.') : tr('No pieces found.')} />}
            </tbody>
          </table>
          {(byItem || []).length > 0 && <div className="px-5 py-3 border-t border-gray-100 text-[0.75rem] text-gray-500">{tr('Click an item type to list its pieces.')}</div>}
        </div>
        ) : (
        <div className="overflow-x-auto border-t border-gray-100">
          <table className="w-full text-sm">
            <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
              {canPick && <th className="px-3 py-3 w-8"><Checkbox aria-label={tr('Select all')} checked={rows.length > 0 && rows.every((r) => picked[r.id])} onChange={() => { const all = rows.every((r) => picked[r.id]); setPicked(all ? {} : Object.fromEntries(rows.map((r) => [r.id, true]))) }} /></th>}
              <th className="px-3 py-3 font-semibold">{tr('Piece')}</th>
              <th className="px-3 py-3 font-semibold">{tr('Came from')}</th>
              <th className="px-3 py-3 font-semibold">{tr('Where now')}</th>
              <th className="px-3 py-3 font-semibold">{tr('Status')}</th>
              <th className="px-3 py-3 font-semibold text-right">{tr('Value')}</th>
              <th className="px-3 py-3" aria-label={tr('Actions')} />
            </tr></thead>
            <tbody className="divide-y divide-gray-100">
              {rows.map((r) => {
                const [from, proof] = cameFrom(r, lang)
                const [main, ...more] = rowActions(r)
                return (
                <tr key={r.id} className="hover:bg-gray-50/60 align-top">
                  {canPick && <td className="px-3 py-3"><Checkbox aria-label={r.tag_id} checked={!!picked[r.id]} onChange={() => setPicked((p) => ({ ...p, [r.id]: !p[r.id] }))} /></td>}
                  <td className="px-3 py-3"><div className="flex items-center gap-2 flex-wrap"><Link className="font-mono text-[0.78rem] text-maroon-700 font-semibold hover:underline whitespace-nowrap" title={tr('Open its history')} to={itemPath(r.tag_id)}>{r.tag_id}</Link>
                    <BundleBadge item={r} />{r.deity_used && <DeityBadge item={r} />}</div>
                    <div className="text-[0.8125rem] font-semibold text-gray-800 mt-0.5">{tr(r.description || r.item_name)}</div>
                    <div className="text-[0.6875rem] text-gray-500">{[r.description && tr(r.item_name), tr(r.details), r.weight_g ? `${num(r.weight_g)} ${gramUnit()}` : ''].filter(Boolean).join(' · ')}</div></td>
                  <td className="px-3 py-3 min-w-[11rem]"><div className="text-[0.8125rem] text-gray-800">{from}</div>
                    <div className="text-[0.6875rem] text-gray-500">{proof.filter(Boolean).join(' · ')}</div></td>
                  <td className="px-3 py-3 min-w-[8rem] text-[0.8125rem] text-gray-700">{emptyBundle(r) ? <span className="text-gray-500">{tr('All its pieces are out in parts')}<span className="block text-[0.6875rem]">{tr('Shelf')}: {tr(r.location || '—')}</span></span>
                    : ['In Store', 'In Open Sale'].includes(r.status) ? tr(r.location || '—')
                    : r.status === AWAITING ? <span className="text-orange-700">{tr('Not placed yet')}</span>
                    : r.status === ISSUED && r.issue ? <span className="text-maroon-800">{tr('With')} {staffName(r.issue.issued_to)}
                        <span className="block text-[0.6875rem] text-gray-500">{canAccessKey(user, 'stores/issue') ? <Link to="/admin/stores/issue" className="font-mono hover:underline">{r.issue.code}</Link> : <span className="font-mono">{r.issue.code}</span>}{r.issue.return_by ? <> · {tr('return by')} {fmtDate(r.issue.return_by)}</> : null}</span></span>
                    : r.status === 'In Auction' ? <span>{tr('In auction')}{r.last_auction_code && <span className="block text-[0.6875rem] font-mono text-gray-500">{r.last_auction_code}</span>}</span>
                    : [MISSING, WRITEOFF_REQ].includes(r.status) ? <span className="text-red-700">{tr('Last at')} {tr(r.location || '—')}
                        {r.missing && <span className="block text-[0.6875rem] text-gray-500">{canAccessKey(user, 'stores/missing') ? <Link to="/admin/stores/missing" className="font-mono hover:underline">{r.missing.check_code}</Link> : <span className="font-mono">{r.missing.check_code}</span>} · {tr(r.missing.status)}</span>}</span>
                    : r.status === 'Sold' && r.sold_via === 'Open Sale' ? <span className="text-gray-500">{tr('Sold in Open Sale')}{r.open_sale_receipt && <span className="block text-[0.6875rem] font-mono">{r.open_sale_receipt}</span>}</span>
                    : r.status === 'Sold' && r.last_auction_code ? <span className="text-gray-500">{tr('Sold in')} <span className="font-mono text-[0.75rem]">{r.last_auction_code}</span></span>
                    : <span className="text-gray-300">—</span>}</td>
                  <td className="px-3 py-3 whitespace-nowrap"><Pill tone={STATUS_TONE[r.status] || 'gray'}>{tr(statusLabel(r.status))}</Pill>
                    {r.unsold_count > 0 && <div className="text-[0.6875rem] text-orange-700 mt-0.5">{tr('Unsold')} ×{r.unsold_count}</div>}</td>
                  <td className="px-3 py-3 text-right tabular-nums whitespace-nowrap">{r.sold_amount != null
                    ? <>{inr(r.sold_amount)}<span className="block text-[0.6875rem] text-gray-500">{tr('sold')}</span></>
                    : r.est_value ? <>{inr(r.est_value)}<span className="block text-[0.6875rem] text-gray-500">{tr('est.')}</span></>
                    : <span className="text-gray-300">—</span>}</td>
                  {/* the row's main action is a button; the rest stay in ⋯ (2026-12-12) */}
                  <td className="px-3 py-3"><div className="flex items-center gap-1.5 justify-end whitespace-nowrap">
                    {main && <button type="button" onClick={main[2]} title={main[0]}
                      className={`h-8 px-3 rounded-lg border border-gray-200 hover:bg-gray-50 text-[0.8125rem] font-semibold inline-flex items-center gap-1.5 ${main[3] || 'text-gray-800'}`}>
                      {React.createElement(main[1], { size: 14 })}{main[4]}</button>}
                    <RowMenu actions={more} />
                  </div></td>
                </tr>)
              })}
              {rows.length === 0 && <TableStates colSpan={7} loading={loading} error={loadErr} onRetry={load}
                empty={activeText.length || status ? tr('Nothing matches these filters.') : held === 'out' ? tr('Nothing has gone out yet.') : (canWrite ? tr('No pieces found. Tag items from Donation Items.') : tr('No pieces found.'))} />}
            </tbody>
          </table>
        </div>
        )}
        {view === 'pieces' && <div className="px-5 py-3.5 border-t border-gray-100 flex items-center justify-between">
          <Pager page={page} size={SIZE} total={total} onPage={(p) => setFilters({ page: p })} unit={bundled ? tr('entries') : tr('pieces')} />
        </div>}
      </div>

      {moveFor && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/40" onClick={() => !placing && setMoveFor(null)} />
          <form onSubmit={doMove} className="relative bg-white rounded-xl shadow-2xl w-full max-w-sm">
            <div className="px-5 py-4 border-b border-gray-100 relative pr-12">
              <button type="button" disabled={placing} onClick={() => setMoveFor(null)} className="absolute right-4 top-4 text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={20} /></button><h3 className="font-serif text-lg font-bold text-maroon-800"><T>Move piece</T></h3>
              <div className="text-[0.75rem] text-gray-500"><span className="font-mono">{moveFor.item.tag_id}</span> · {tr('now at')} {tr(moveFor.item.location || '—')}</div></div>
            <div className="px-5 py-4"><label className="label"><T>New location *</T></label>
              <Select required className="input" value={moveFor.location_id} onChange={(e) => setMoveFor({ ...moveFor, location_id: e.target.value })}>
                <option value="">{tr('Select')}</option>{activeLocations.filter((l) => l.id !== moveFor.item.location_id).map((l) => <option key={l.id} value={l.id}>{tr(l.name)}</option>)}
              </Select></div>
            {/* one main button (form rules, 2026-12-09): no Cancel — the X and a click outside close it */}
            <div className="px-5 py-4 border-t border-gray-100">
              {!moveFor.location_id && <div className="text-[0.6875rem] text-gray-400 text-right mb-2"><T>Choose an active store location.</T></div>}
              <button type="submit" disabled={placing || !moveFor.location_id} className="btn-maroon w-full justify-center disabled:opacity-60">{placing ? tr('Saving…') : tr('Move')}</button>
            </div>
          </form>
        </div>
      )}
      {placeFor && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/40" onClick={() => !placing && setPlaceFor(null)} />
          <form onSubmit={doPlace} className="relative bg-white rounded-xl shadow-2xl w-full max-w-md">
            <div className="px-5 py-4 border-b border-gray-100 relative pr-12">
              <button type="button" disabled={placing} onClick={() => setPlaceFor(null)} className="absolute right-4 top-4 text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={20} /></button><h3 className="font-serif text-lg font-bold text-maroon-800"><T>Place in location</T></h3>
              <div className="text-[0.75rem] text-gray-500 mt-0.5">{placeFor.items.length} {tr('piece(s)')}: <span className="font-mono">{placeFor.items.slice(0, 8).map((i) => i.tag_id).join(', ')}{placeFor.items.length > 8 ? ' …' : ''}</span></div></div>
            <div className="px-5 py-4 space-y-4">
              <div><label className="label"><T>Location *</T></label>
                <Select required autoFocus className="input" value={placeFor.location_id} onChange={(e) => setPlaceFor({ ...placeFor, location_id: e.target.value })}>
                  <option value="">{tr('Select')}</option>{activeLocations.map((l) => <option key={l.id} value={l.id}>{tr(l.name)}</option>)}
                </Select></div>
              <div><label className="label"><T>Note</T></label>
                <input className="input" maxLength={200} value={placeFor.note} onChange={(e) => setPlaceFor({ ...placeFor, note: e.target.value })} placeholder={tr('e.g. Top shelf, box 3')} /></div>
              <p className="text-[0.75rem] text-gray-500"><T>Each piece's history records who placed it, where and when.</T></p>
            </div>
            {/* one main button (form rules, 2026-12-09): no Cancel — the X and a click outside close it */}
            <div className="px-5 py-4 border-t border-gray-100">
              {!placeFor.location_id && <div className="text-[0.6875rem] text-gray-400 text-right mb-2"><T>Choose the store location for these pieces.</T></div>}
              <button type="submit" disabled={placing || !placeFor.location_id} className="btn-maroon w-full justify-center disabled:opacity-60"><MapPin size={15} className="mr-1" />{placing ? tr('Saving…') : tr('Place')}</button>
            </div>
          </form>
        </div>
      )}
      {issueFor && <IssueDrawer preset={issueFor} onClose={() => { setIssueFor(null); setPicked({}); load() }} />}
      {stickers && <StickerSheet items={stickers} title={tr('Selected pieces')} onClose={() => setStickers(null)} />}
    </div>
  )
}
