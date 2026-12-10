import React, { useCallback, useEffect, useRef, useState } from 'react'
import { X, Package, PackagePlus, PackageMinus, ShoppingBag, Trash2, IndianRupee, Wallet, Boxes, AlertTriangle } from 'lucide-react'
import { PageTitle, Pill, KpiGrid, StatTile, SearchInput, inr, fmtDate } from '../../../components/admin/ui.jsx'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { Select } from '../../../components/common/Field.jsx'
import ExportButtons from '../../../components/common/ExportButtons.jsx'
import TabBar from '../../../components/common/TabBar.jsx'
import { T, tr, personName, useLang } from '../../../i18n/LanguageContext.jsx'
import { Link } from 'react-router-dom'
import { staffName, sourceRef, StoresTabs, useStoresMeta, usePeriod, PeriodBar, PeriodWarning } from './shared.jsx'

const ist = (d) => d.toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
const q3 = (n) => (n == null ? '—' : Number(n).toLocaleString('en-IN', { maximumFractionDigits: 3 }))
const modeLabel = (m) => (m === 'UPI/QR Code' ? 'Online' : m || '')
const sum = (rows, k) => (rows || []).reduce((s, r) => s + (Number(r[k]) || 0), 0)
const SOURCES = ['Donated', 'Purchased', 'Opening & other']
// "Opening & other" is the API's value; the screens say "Opening stock" (2026-12-10)
const srcLabel = (s) => (s === 'Opening & other' ? 'Opening stock' : s)
// Where the remaining pieces are (the replay's state on the To date)
const POSITIONS = [['in_store', 'In store'], ['awaiting_placement', 'Awaiting placement'], ['issued', 'Issued'],
  ['in_auction', 'In auction'], ['in_open_sale', 'In Open Sale'], ['missing', 'Missing']]

// Columns: { key, label, right?, money?, cls?, render?(row) }. The same columns go to the Download.
const exportCols = (cols) => cols.map((c) => ({ key: c.key, label: c.label, ...(c.money ? { type: 'money' } : {}) }))

function ReportTable({ cols, rows, total, empty, onRow, rowKey, rowClass }) {
  const cell = (c, r) => (c.render ? c.render(r) : c.money ? (r[c.key] == null ? '—' : inr(r[c.key])) : (r[c.key] ?? '—'))
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[0.9375rem] tabular-nums">
        <thead>
          <tr className="bg-gray-50 text-left border-b border-gray-100">
            {cols.map((c) => <th key={c.key} scope="col" className={`px-3 py-2.5 text-[0.875rem] font-semibold text-gray-700 whitespace-nowrap ${c.right ? 'text-right' : ''}`}>{c.label}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {rows.map((r, i) => (
            <tr key={rowKey ? rowKey(r) : i} {...(onRow ? {
              onClick: () => onRow(r), tabIndex: 0, role: 'button',
              onKeyDown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onRow(r) } },
            } : {})} className={`${onRow ? 'cursor-pointer hover:bg-cream/50 focus:outline-none focus:bg-cream/50' : ''} ${rowClass ? rowClass(r) : ''}`}>
              {cols.map((c) => <td key={c.key} className={`px-3 py-2.5 ${c.right ? 'text-right whitespace-nowrap' : ''} ${c.cls || ''}`}>{cell(c, r)}</td>)}
            </tr>))}
          {!rows.length && <tr><td colSpan={cols.length} className="px-3 py-6 text-center text-gray-500 text-sm">{empty}</td></tr>}
        </tbody>
        {total && rows.length > 0 && (
          <tfoot>
            <tr className="border-t-2 border-gray-200 bg-gray-50 font-bold">
              {cols.map((c, i) => <td key={c.key} className={`px-3 py-2.5 ${c.right ? 'text-right whitespace-nowrap' : ''}`}>
                {i === 0 ? tr('Total') : total[c.key] == null ? '' : c.money ? inr(total[c.key]) : total[c.key]}</td>)}
            </tr>
          </tfoot>)}
      </table>
    </div>
  )
}

function Card({ title, sub, actions, children }) {
  return (
    <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
      <div className="px-4 sm:px-5 py-3.5 border-b border-gray-100 flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h3 className="font-serif text-lg font-bold text-maroon-800">{title}</h3>
          {sub && <div className="text-[0.8125rem] text-gray-500">{sub}</div>}
        </div>
        {actions}
      </div>
      {children}
    </div>
  )
}

// Right-side panel (full width on a phone) with one item's details
function SidePanel({ title, sub, onClose, children }) {
  useEffect(() => {
    const k = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [onClose])
  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-label={title}>
      <div className="absolute inset-0 bg-black/30" onClick={onClose} />
      <div className="relative w-full sm:max-w-3xl bg-white h-full overflow-y-auto shadow-2xl flex flex-col">
        <div className="sticky top-0 z-10 bg-white px-4 sm:px-6 py-4 border-b border-gray-100 flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="font-serif text-xl font-bold text-maroon-800">{title}</h3>
            {sub && <div className="text-[0.8125rem] text-gray-500 mt-0.5">{sub}</div>}
          </div>
          <button type="button" onClick={onClose} className="text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={20} /></button>
        </div>
        <div className="px-4 sm:px-6 py-4 space-y-4 flex-1">{children}</div>
      </div>
    </div>
  )
}

// Two tabs (client, 2026-12-08): General Stock (/admin/stores/report) and Consumable Stock (/report/consumables).
// Both routes render this screen, so the period chosen stays when switching tabs.
// Redesign (client, 2026-12-10): period chips + filters that reload by themselves, summary cards, a 6-column
// table with a Total row, "where the pieces are" on the To date, one Download, details in a side panel.
export default function StockReport({ view = 'tagged' }) {
  const consumables = view === 'consumables'
  const { lang } = useLang()
  const { categories, locations } = useStoresMeta()
  const period_ = usePeriod('month')            // the period chips (shared with Consumable Stock)
  const [cat, setCat] = useState('')
  const [loc, setLoc] = useState('')
  const [src, setSrc] = useState('')
  const [search, setSearch] = useState('')
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(false)
  const [panel, setPanel] = useState(null)          // the row whose details are open
  const [detail, setDetail] = useState(null)
  const [ptab, setPtab] = useState('received')
  const seq = useRef(0)

  // Item types differ between the tabs: a choice made on the other tab does not carry over
  useEffect(() => { setCat(''); setSearch(''); setPanel(null) }, [view])

  const { start, end } = period_
  const locId = consumables ? '' : loc        // consumables have one balance per item: no location split

  // Reload as soon as the period or a filter changes (short pause, so typing a date does not fire each key)
  useEffect(() => {
    if (!start || !end) return undefined
    const n = ++seq.current
    const t = setTimeout(() => {
      setLoading(true); setErr('')
      StoresAPI.report({ start, end, category_id: cat, location_id: locId, source: src })
        .then((r) => { if (n === seq.current) setData(r) })
        .catch((ex) => { if (n === seq.current) { setErr(tr(getErrorMessage(ex, 'Could not load the report.'))); setData(null) } })
        .finally(() => { if (n === seq.current) setLoading(false) })
    }, 300)
    return () => clearTimeout(t)
  }, [start, end, cat, locId, src])

  // The open panel follows the report on screen (period / filters)
  useEffect(() => {
    if (!panel || !data) return undefined
    let live = true
    setDetail(null)
    const p = consumables
      ? StoresAPI.consumableHistory({ category_id: panel.category_id, date_from: data.start, date_to: data.end, size: 5000 })
      : StoresAPI.reportDetail({ category_id: panel.category_id, start: data.start, end: data.end, location_id: locId, source: src })
    p.then((r) => { if (live) setDetail(r) })
      .catch((ex) => { if (live) setDetail({ error: tr(getErrorMessage(ex, 'Could not load the details.')) }) })
    return () => { live = false }
  }, [panel, data]) // eslint-disable-line react-hooks/exhaustive-deps
  const closePanel = useCallback(() => { setPanel(null); setDetail(null) }, [])
  const openPanel = (r, tab) => { setPtab(tab || (consumables ? 'moves' : 'received')); setPanel(r) }

  const today = ist(new Date())
  const period = data ? `${fmtDate(data.start)} – ${fmtDate(data.end)}` : ''
  const onDate = data && data.end === today ? tr('today') : fmtDate(data?.end)
  const kindCats = categories.filter((c) => c.tracking === (consumables ? 'Quantity' : 'Tagged'))
  const catName = kindCats.find((c) => String(c.id) === String(cat))?.name
  const locName = locations.find((l) => String(l.id) === String(locId))?.name
  const needle = search.trim().toLowerCase()
  // [label, value] in English — the Download pop-up and heading translate them
  const activeFilters = [
    cat && catName && ['Item type', catName],
    locId && locName && ['Location', locName],
    src && ['Source', srcLabel(src)],
    consumables && needle && ['Search', search.trim()],
  ].filter(Boolean)
  const filterText = activeFilters.map(([l, v]) => `${tr(l)}: ${tr(v)}`).join(' · ')
  const reportName = tr(consumables ? 'Consumable Stock' : 'General Stock')
  const nFilters = activeFilters.length

  // ── General Stock ──
  const tagged = data?.tagged || []
  const tTotal = Object.fromEntries(['opening', 'received', 'sold', 'sold_open_sale', 'out', 'closing', 'unsold_returned',
    ...POSITIONS.map(([k]) => k)].map((k) => [k, sum(tagged, k)]))
  const posCols = POSITIONS.filter(([k]) => tTotal[k] > 0)
  const nameCol = (label) => ({ key: 'name', label, render: (r) => <span className="font-semibold text-maroon-800 whitespace-nowrap">{tr(r.name)}</span> })
  const mainCols = [
    nameCol(tr('Item type')),
    { key: 'opening', label: tr('Opening'), right: 1 },
    { key: 'received', label: tr('Received'), right: 1 },
    { key: 'sold', label: tr('Sold'), right: 1, render: (r) => <>{r.sold}{r.sold_open_sale > 0 && <div className="text-[0.75rem] text-violet-700">{tr('of which Open Sale')} {r.sold_open_sale}</div>}</> },
    { key: 'out', label: tr('Written off'), right: 1 },
    { key: 'closing', label: tr('Closing'), right: 1, cls: 'font-bold' },
  ]
  const whereCols = [
    nameCol(tr('Item type')),
    ...posCols.map(([k, l]) => ({ key: k, label: tr(l), right: 1, cls: k === 'missing' ? 'text-red-700 font-semibold' : '' })),
    { key: 'closing', label: tr('Total'), right: 1, cls: 'font-bold' },
  ]
  const whereRows = tagged.filter((r) => r.closing > 0)
  // The one Download: the two tables on screen side by side (each "where" column says its date)
  const generalExport = {
    cols: [...exportCols(mainCols), ...posCols.map(([k, l]) => ({ key: k, label: `${tr(l)} — ${onDate}` }))],
    rows: tagged.map((r) => ({ ...r, name: tr(r.name) })),
    total: { ...tTotal, name: tr('Total') },
  }

  // ── Consumable Stock ──
  const qAll = data?.quantity || []
  const qRows = qAll.filter((r) => !needle || r.name.toLowerCase().includes(needle) || tr(r.name).toLowerCase().includes(needle))
  const showOther = src ? src === 'Opening & other' : qRows.some((r) => r.received_other)
  const qCols = [
    { key: 'name', label: tr('Item'), render: (r) => <span className="font-semibold text-gray-800">{r.name}{r.low && <span className="ml-2 align-middle"><Pill tone="red">{tr('Low stock')}</Pill></span>}</span> },
    { key: 'unit', label: tr('Unit') },
    { key: 'opening', label: tr('Opening'), right: 1 },
    (!src || src === 'Donated') && { key: 'received_donated', label: tr('Received: Donated'), right: 1 },
    (!src || src === 'Purchased') && { key: 'received_purchased', label: tr('Received: Purchased'), right: 1 },
    showOther && { key: 'received_other', label: tr('Opening stock'), right: 1 },
    { key: 'used', label: tr('Used'), right: 1 },
    { key: 'written_off', label: tr('Expired / Written off'), right: 1 },
    { key: 'closing', label: tr('Closing'), right: 1, render: (r) => <b className={r.low ? 'text-red-700' : ''}>{r.closing}</b> },
  ].filter(Boolean)
  const qView = qRows.map((r) => ({
    raw: r, category_id: r.category_id, low: r.low, name: tr(r.name), unit: tr(r.unit || '—'),
    opening: q3(r.opening), received_donated: q3(r.received_donated), received_purchased: q3(r.received_purchased),
    received_other: q3(r.received_other), used: q3(r.used), written_off: q3(r.written_off), closing: q3(r.closing),
  }))
  const qCount = (f) => qRows.filter(f).length

  const download = data && (consumables
    ? <ExportButtons title={`${tr('Stock Report')} — ${reportName} — ${period}${filterText ? ` — ${filterText}` : ''}`}
        columns={exportCols(qCols)} rows={qView} screen="Stock Report (Consumable Stock)" start={data.start} end={data.end} filters={activeFilters} />
    : <ExportButtons title={`${tr('Stock Report')} — ${reportName} — ${period}${filterText ? ` — ${filterText}` : ''}`}
        columns={generalExport.cols} rows={generalExport.rows} total={generalExport.total} screen="Stock Report (General Stock)"
        start={data.start} end={data.end} filters={activeFilters} />)

  return (
    <div>
      <PageTitle title={tr('Stock Report')} subtitle={tr('Stock in, out and left for any period.')}
        help={<ul className="list-disc pl-4 space-y-0.5">
          <li>{tr('Pick a period and filters — the report updates by itself. Click an item for its details.')}</li>
          <li>{tr('Written off includes pieces kept by the poojari.')}</li>
          <li>{tr('Location: the pieces kept there on the To date. Consumables are not split by location.')}</li>
          <li>{tr('Source on Consumable Stock lists the items that received stock from that source; their figures are for the whole item.')}</li>
          {data?.consumables_from && <li>{tr('Consumable donations are counted from {date}.').replace('{date}', fmtDate(data.consumables_from))}</li>}
        </ul>} />
      <StoresTabs group="reports" />

      {/* Period + filters: the report reloads by itself */}
      <div className="bg-white rounded-xl border border-gray-100 shadow-sm px-4 py-3 mb-4 flex flex-wrap items-end gap-x-4 gap-y-3">
        <PeriodBar period={period_} />
        <div className="w-full sm:w-48"><label className="text-[0.8125rem] font-semibold text-gray-600"><T>Item type</T></label>
          <Select className="input !py-2 text-[0.875rem]" value={String(cat)} onChange={(e) => setCat(e.target.value)} aria-label={tr('Item type')}>
            <option value="">{tr('All item types')}</option>
            {kindCats.map((c) => <option key={c.id} value={String(c.id)}>{tr(c.name)}</option>)}
          </Select></div>
        {!consumables && (
          <div className="w-full sm:w-48"><label className="text-[0.8125rem] font-semibold text-gray-600"><T>Location</T></label>
            <Select className="input !py-2 text-[0.875rem]" value={String(loc)} onChange={(e) => setLoc(e.target.value)} aria-label={tr('Location')}>
              <option value="">{tr('All locations')}</option>
              {locations.map((l) => <option key={l.id} value={String(l.id)}>{tr(l.name)}</option>)}
            </Select></div>)}
        <div className="w-full sm:w-44"><label className="text-[0.8125rem] font-semibold text-gray-600"><T>Source</T></label>
          <Select className="input !py-2 text-[0.875rem]" value={src} onChange={(e) => setSrc(e.target.value)} aria-label={tr('Source')}>
            <option value="">{tr('All sources')}</option>
            {SOURCES.map((s) => <option key={s} value={s}>{tr(srcLabel(s))}</option>)}
          </Select></div>
        {consumables && (
          <div className="w-full sm:w-52"><label className="text-[0.8125rem] font-semibold text-gray-600"><T>Search</T></label>
            <SearchInput value={search} onChange={setSearch} placeholder={tr('Item name')} aria-label={tr('Search')} /></div>)}
        {nFilters > 0 && (
          <button type="button" onClick={() => { setCat(''); setLoc(''); setSrc(''); setSearch('') }}
            className="text-[0.8125rem] font-semibold text-maroon-700 hover:underline pb-2.5"><T>Clear filters</T></button>)}
        <div className="sm:ml-auto pb-0.5">{download}</div>
      </div>
      <PeriodWarning period={period_} />
      {err && <div className="mb-4 text-sm text-red-700 bg-red-50 border border-red-100 rounded-lg px-4 py-3">{err}</div>}
      {loading && !data && <div className="text-sm text-gray-500"><T>Loading...</T></div>}

      {data && !consumables && (
        <div className={`space-y-4 ${loading ? 'opacity-60' : ''}`}>
          <KpiGrid variant="cards">
            <StatTile icon={Package} title={tr('Opening')} value={tTotal.opening} />
            <StatTile icon={PackagePlus} color="#047857" bg="bg-emerald-50" title={tr('Received')} value={tTotal.received} />
            <StatTile icon={ShoppingBag} color="#6d28d9" bg="bg-violet-50" title={tr('Sold')} value={tTotal.sold}
              sub={tTotal.sold_open_sale ? `${tr('of which Open Sale')} ${tTotal.sold_open_sale}` : undefined} />
            <StatTile icon={Trash2} color="#b91c1c" bg="bg-red-50" title={tr('Written off')} value={tTotal.out} />
            <StatTile icon={Boxes} title={tr('Closing')} value={tTotal.closing} />
            <StatTile icon={IndianRupee} color="#b45309" bg="bg-amber-50" title={tr('Value in store')} value={inr(data.totals.value_in_store)} />
            <StatTile icon={Wallet} color="#047857" bg="bg-emerald-50" title={tr('Amount realised')} value={inr(data.totals.realised)} />
          </KpiGrid>
          <Card title={tr('Tagged pieces')} sub={`${period} · ${tr('Click an item type for details.')}`}>
            <ReportTable cols={mainCols} rows={tagged} total={tTotal} rowKey={(r) => r.category_id} onRow={(r) => openPanel(r)}
              empty={nFilters ? tr('Nothing matches these filters.') : tr('No tagged pieces yet.')} />
          </Card>
          <Card title={data.end === today ? tr('Where the pieces are today') : tr('Where the pieces are on {date}').replace('{date}', onDate)}
            sub={tTotal.unsold_returned > 0 ? tr('{n} pieces came back unsold from auction in this period.').replace('{n}', tTotal.unsold_returned) : undefined}>
            <ReportTable cols={whereCols} rows={whereRows} total={tTotal} rowKey={(r) => r.category_id} onRow={(r) => openPanel(r, 'where')}
              empty={tr('Nothing left in stock.')} />
          </Card>
        </div>)}

      {data && consumables && (
        <div className={`space-y-4 ${loading ? 'opacity-60' : ''}`}>
          <KpiGrid variant="cards">
            <StatTile icon={Package} title={tr('Items')} value={qRows.length} />
            <StatTile icon={PackagePlus} color="#047857" bg="bg-emerald-50" title={tr('Received')} value={qCount((r) => r.received > 0)} sub={tr('items')} />
            <StatTile icon={PackageMinus} color="#6d28d9" bg="bg-violet-50" title={tr('Used')} value={qCount((r) => r.used > 0)} sub={tr('items')} />
            <StatTile icon={Trash2} color="#b45309" bg="bg-amber-50" title={tr('Expired / written off')} value={qCount((r) => r.written_off > 0)} sub={tr('items')} />
            <StatTile icon={AlertTriangle} color="#b91c1c" bg="bg-red-50" title={tr('Low stock')}
              value={<span className={qCount((r) => r.low) ? 'text-red-700' : ''}>{qCount((r) => r.low)}</span>} sub={tr('items')} />
          </KpiGrid>
          <Card title={tr('Consumables')}
            sub={`${period} · ${src ? tr('Items that received {source} stock; figures are for the whole item.').replace('{source}', tr(srcLabel(src))) : tr('Click an item for its movements.')}`}
            actions={<Link to="/admin/stores/consumables" className="text-[0.875rem] font-semibold text-maroon-700 hover:underline">{tr('Open Consumable Stock')} →</Link>}>
            <ReportTable cols={qCols} rows={qView} rowKey={(r) => r.category_id} onRow={(r) => openPanel(r)}
              rowClass={(r) => (r.low ? 'bg-red-50/40' : '')}
              empty={needle || nFilters ? tr('Nothing matches these filters.') : tr('No consumables received or used yet.')} />
          </Card>
        </div>)}

      {panel && (consumables
        ? <ConsumablePanel row={panel} detail={detail} period={period} data={data} filters={activeFilters} onClose={closePanel} />
        : <TaggedPanel row={panel} detail={detail} period={period} data={data} onDate={onDate} tab={ptab} setTab={setPtab}
            filters={activeFilters.filter(([l]) => l !== 'Item type')} lang={lang} onClose={closePanel} />)}
    </div>
  )
}

function TaggedPanel({ row, detail, period, data, onDate, tab, setTab, filters, lang, onClose }) {
  const name = tr(row.name)
  const ok = detail && !detail.error
  const remPos = ok ? POSITIONS.filter(([k]) => sum(detail.remaining, k) > 0) : []
  const tabs = !ok ? {} : {
    received: {
      label: tr('Received'), count: sum(detail.received, 'count'), empty: tr('Nothing received in this period.'),
      cols: [{ key: 'pieces', label: tr('Pieces') }, { key: 'count', label: tr('Count'), right: 1 }, { key: 'donor', label: tr('Donor') },
        { key: 'ref', label: tr('Receipt') }, { key: 'date', label: tr('Tagged on') }],
      rows: detail.received.map((x) => ({ pieces: x.pieces, count: x.count, donor: x.donor ? personName({ name: x.donor }, lang) : '—', ref: sourceRef(x) || '—', date: fmtDate(x.date) })),
      total: { count: sum(detail.received, 'count') },
    },
    sold: {
      label: tr('Sold'), count: sum(detail.sold, 'pieces'), empty: tr('Nothing sold in this period.'),
      cols: [{ key: 'piece', label: tr('Piece') }, { key: 'auction', label: tr('Auction / Open Sale') }, { key: 'buyer', label: tr('Buyer') },
        { key: 'amount', label: tr('Amount (₹)'), right: 1, money: 1 },
        { key: 'payment', label: tr('Payment'), render: (r) => (r.paid ? <><Pill tone="green">{tr('Paid')}</Pill> <span className="text-[0.75rem] text-gray-500">{r.payInfo}</span></> : <Pill tone="amber">{r.payment}</Pill>) },
        { key: 'date', label: tr('Date') }],
      rows: detail.sold.map((x) => ({
        piece: x.tag_id + (x.pieces > 1 ? ` × ${x.pieces}` : ''), auction: x.auction === 'Open Sale' ? tr('Open Sale') : (x.auction || '—'),
        buyer: x.buyer ? personName({ name: x.buyer }, lang) : '—', amount: x.amount, paid: x.payment === 'Paid',
        payInfo: [tr(modeLabel(x.payment_mode)), x.receipt_no].filter(Boolean).join(' · '),
        payment: x.payment === 'Paid' ? [tr('Paid'), tr(modeLabel(x.payment_mode)), x.receipt_no].filter(Boolean).join(' · ') : tr(x.payment || 'Pending'),
        date: fmtDate(x.date),
      })),
      total: { amount: sum(detail.sold, 'amount') },
    },
    written: {
      label: tr('Written off'), count: sum(detail.written_off, 'pieces'), empty: tr('Nothing written off in this period.'),
      cols: [{ key: 'piece', label: tr('Piece') }, { key: 'reason', label: tr('Reason') }, { key: 'by', label: tr('By') }, { key: 'date', label: tr('Date') }],
      rows: detail.written_off.map((x) => ({ piece: x.tag_id + (x.pieces > 1 ? ` × ${x.pieces}` : ''), reason: tr(x.reason || '—'), by: staffName(x.by) || '—', date: fmtDate(x.date) })),
    },
    auctions: {
      label: tr('Auctions'), count: detail.auctions.length, empty: tr('No auctions of this item in this period.'),
      cols: [{ key: 'code', label: tr('Auction') }, { key: 'date', label: tr('Date') }, { key: 'pieces', label: tr('Pieces'), right: 1 },
        { key: 'sold', label: tr('Sold'), right: 1 }, { key: 'unsold', label: tr('Unsold → back'), right: 1 },
        { key: 'amount', label: tr('Amount (₹)'), right: 1, money: 1 }, { key: 'paid', label: tr('Paid') }, { key: 'status', label: tr('Status') }],
      rows: detail.auctions.map((x) => ({ code: x.code, date: fmtDate(x.date), pieces: x.pieces, sold: x.sold ?? '—', unsold: x.unsold ?? '—',
        amount: x.amount, paid: x.paid, status: `${tr(x.status === 'Completed' ? 'Sold' : x.status)} · ${tr(x.verification)}` })),
      total: { pieces: sum(detail.auctions, 'pieces'), amount: sum(detail.auctions, 'amount') },
    },
    where: {
      label: tr('Where it is'), count: POSITIONS.reduce((s, [k]) => s + sum(detail.remaining, k), 0),
      empty: tr('Nothing left in stock.'),
      cols: [{ key: 'location', label: tr('Location') }, ...remPos.map(([k, l]) => ({ key: k, label: tr(l), right: 1 })),
        { key: 'total', label: tr('Total'), right: 1, cls: 'font-bold' }, { key: 'unsold', label: tr('Came back unsold before'), cls: 'font-mono text-[0.75rem] text-orange-700' }],
      rows: detail.remaining.map((x) => ({
        ...x, location: x.location === '—' && x.awaiting_placement ? tr('Not placed yet') : tr(x.location),
        total: POSITIONS.reduce((s, [k]) => s + (x[k] || 0), 0), unsold: x.unsold_before.join(', ') || '—',
      })),
      total: Object.fromEntries([...remPos.map(([k]) => [k, sum(detail.remaining, k)]),
        ['total', POSITIONS.reduce((s, [k]) => s + sum(detail.remaining, k), 0)]]),
    },
  }
  const cur = tabs[tab]
  const heading = tab === 'where' ? (data.end === ist(new Date()) ? tr('Where the pieces are today') : tr('Where the pieces are on {date}').replace('{date}', onDate)) : null
  return (
    <SidePanel title={name} sub={period} onClose={onClose}>
      {!detail ? <div className="text-sm text-gray-500"><T>Loading...</T></div>
        : detail.error ? <div className="text-sm text-red-700 bg-red-50 border border-red-100 rounded-lg px-4 py-3">{detail.error}</div>
          : (<>
            <TabBar size="sm" align="start" label={name} value={tab} onChange={setTab}
              items={Object.entries(tabs).map(([value, t]) => ({ value, label: t.label, count: t.count }))} />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-[0.875rem] font-semibold text-gray-700">{heading || cur.label}</div>
              <ExportButtons title={`${name} — ${cur.label} — ${period}`} columns={exportCols(cur.cols)} rows={cur.rows} total={cur.total ? { ...cur.total, [cur.cols[0].key]: tr('Total') } : undefined}
                screen="Stock Report — details" start={data.start} end={data.end} filters={[['Item type', row.name], ...filters]} />
            </div>
            <div className="rounded-lg border border-gray-100"><ReportTable cols={cur.cols} rows={cur.rows} total={cur.total} empty={cur.empty} /></div>
          </>)}
    </SidePanel>
  )
}

function ConsumablePanel({ row, detail, period, data, filters, onClose }) {
  const name = row.name
  const ok = detail && !detail.error
  const unit = tr(row.raw?.unit || '')
  const cols = [
    { key: 'date', label: tr('Date') }, { key: 'what', label: tr('What') },
    { key: 'in', label: tr('In'), right: 1 }, { key: 'out', label: tr('Out'), right: 1 },
    { key: 'ref', label: tr('Ref') }, { key: 'detail', label: tr('Details'), cls: 'text-[0.8125rem] text-gray-600 min-w-[14rem]' },
    { key: 'by', label: tr('By') }, { key: 'expiry', label: tr('Best before') }, { key: 'location', label: tr('Location') },
  ]
  const rows = ok ? detail.items.map((x) => ({
    date: fmtDate(x.date),
    what: tr(x.what) + (x.status && !['Active', 'Waiting'].includes(x.status) ? ` (${tr(x.status)})` : ''),
    in: x.in != null ? q3(x.in) : x.waiting ? `${q3(x.waiting)} ${tr('waiting')}` : '—',
    out: x.out != null ? q3(x.out) : '—',
    ref: x.ref || x.donation_code || '—', detail: x.detail || '—', by: staffName(x.by) || '—',
    expiry: x.expiry_date ? fmtDate(x.expiry_date) : '—',
    location: x.what === 'Moved' ? `${x.from || '—'} → ${x.to || '—'}` : (x.location ? tr(x.location) : '—'),
  })) : []
  const t = ok ? (detail.totals || [])[0] : null
  const total = t ? { in: q3(t.in), out: q3(t.used + (t.written_off || 0)) } : undefined   // used + written off
  return (
    <SidePanel title={name} sub={`${period}${unit ? ` · ${unit}` : ''}`} onClose={onClose}>
      {!detail ? <div className="text-sm text-gray-500"><T>Loading...</T></div>
        : detail.error ? <div className="text-sm text-red-700 bg-red-50 border border-red-100 rounded-lg px-4 py-3">{detail.error}</div>
          : (<>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-[0.875rem] font-semibold text-gray-700">{tr('Movements')} <span className="text-gray-500 font-normal">({rows.length})</span></div>
              <ExportButtons title={`${name} — ${tr('Movements')} — ${period}`} columns={exportCols(cols)} rows={rows}
                total={total ? { ...total, date: tr('Total') } : undefined}
                screen="Stock Report — details" start={data.start} end={data.end} filters={[['Item type', row.raw?.name], ...filters.filter(([l]) => l !== 'Item type' && l !== 'Search')]} />
            </div>
            <div className="text-[0.75rem] text-gray-500">{tr('A cancelled or rejected entry is listed but not counted.')}</div>
            <div className="rounded-lg border border-gray-100"><ReportTable cols={cols} rows={rows} total={total} empty={tr('Nothing came in or went out in this period.')} /></div>
          </>)}
    </SidePanel>
  )
}
