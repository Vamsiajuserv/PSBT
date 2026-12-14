import React, { useEffect, useRef, useState } from 'react'
import { Pager, Pill, SearchInput, FilterField, fmtDate, fmtStamp } from '../../../components/admin/ui.jsx'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { TableStates } from '../../../components/common/states.jsx'
import { Select } from '../../../components/common/Field.jsx'
import ExportButtons from '../../../components/common/ExportButtons.jsx'
import { T, tr, personName, useLang } from '../../../i18n/LanguageContext.jsx'
import { staffName, storeDetail, sourceRef, useStoresMeta } from './shared.jsx'

// History tab of Consumables (client picked design 1, 2026-12-08): every item's receipts, uses, moves and
// donations still waiting at the store, newest first, with filters, totals for the view, PDF / Excel.
// Redesign (client, 2026-12-10): the period chips (This month first), "Written off" as its own kind, the
// totals as a small table per item, Search applies by itself, one Download with the totals on top.
// 2026-12-11 (client): no period here — the newest entries first; the figures for a period are the Consumable
// Stock Report's. The per-item totals are only in the Download now; Balance · History · Expiry (tabs) lead
// the filter row.
const SIZE = 50
const MAX = 5000            // the whole filtered view is loaded once (pages and the Download come from it)
const WHAT = ['Donated', 'Purchased', 'Opening & other', 'Used', 'Written off', 'Moved', 'Waiting']
const WHAT_TONE = { Donated: 'blue', Purchased: 'violet', 'Opening & other': 'amber', Used: 'red', 'Written off': 'orange', Moved: 'gray', Waiting: 'amber' }
// "Opening & other" is the API's value; the screen says "Opening stock"
const whatLabel = (w) => (w === 'Opening & other' ? 'Opening stock' : w)
const STATUS_TONE = { Cancelled: 'gray', Rejected: 'gray', 'Pending approval': 'amber' }
const NONE = { category_id: '', what: '', location_id: '' }
const q3 = (n) => (n == null ? '' : Number(n).toLocaleString('en-IN', { maximumFractionDigits: 3 }))
const place = (n) => (n ? tr(n) : tr('Location not set'))   // stock from before locations (2026-12-12)

function details(e, lang) {
  if (e.kind === 'Donation') return personName({ name: e.detail }, lang)
  if (e.kind === 'Move') return ''   // the quantity is in Qty and the two places in Where (2026-12-12)
  return storeDetail(e.detail)
}
const where = (e) => (e.kind === 'Move' ? `${place(e.from)} → ${place(e.to)}` : e.location ? tr(e.location) : '')

export default function ConsumableHistory({ items, tabs }) {
  const { lang } = useLang()
  const { locations } = useStoresMeta()
  const [f, setF] = useState(NONE)
  const [find, setFind] = useState('')            // the Search box; applied after a short pause, like the other filters
  const [page, setPage] = useState(1)
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [retry, setRetry] = useState(0)
  const seq = useRef(0)
  const set = (k, v) => { setF((x) => ({ ...x, [k]: v })); setPage(1) }
  const q = find.trim()

  // The whole filtered view, reloaded by itself (300 ms pause) when a filter changes
  useEffect(() => {
    const n = ++seq.current
    const t = setTimeout(() => {
      setLoading(true); setErr('')
      StoresAPI.consumableHistory({ category_id: f.category_id || undefined, what: f.what || undefined, location_id: f.location_id || undefined,
        q: q || undefined, page: 1, size: MAX })
        .then((d) => { if (n === seq.current) { setData(d); setPage(1) } })
        .catch((ex) => { if (n === seq.current) { setErr(tr(getErrorMessage(ex, "Couldn't load — check your connection and retry."))); setData(null) } })
        .finally(() => { if (n === seq.current) setLoading(false) })
    }, 300)
    return () => clearTimeout(t)
  }, [f, q, retry])

  const itemName = items.find((i) => String(i.category_id) === String(f.category_id))?.name
  const locName = locations.find((l) => String(l.id) === String(f.location_id))?.name
  const filtered = Object.values(f).some((v) => v !== '') || !!q
  const all = data?.items || []
  const rows = all.slice((page - 1) * SIZE, page * SIZE)

  // [label, value] in English — the Download pop-up and heading translate them
  const activeFilters = [itemName && ['Item', itemName], f.what && ['What happened', whatLabel(f.what)],
    locName && ['Location', locName], q && ['Search', q]].filter(Boolean)
  const filterText = activeFilters.map(([l, v]) => `${tr(l)}: ${tr(v)}`).join(' · ')
  // Per-item totals: on screen and at the top of the Download
  const totals = data?.totals || []
  const totalCols = [['item', 'Item'], ['unit', 'Unit'], ['in', 'Received'], ['used', 'Used'], ['written_off', 'Written off'], ['waiting', 'Waiting']]
  const summary = totals.length ? {
    title: tr('Totals'),
    columns: totalCols.map(([key, label], i) => ({ key, label: tr(label), ...(i > 1 ? { type: 'num' } : {}) })),
    rows: totals.map((t) => ({ item: tr(t.item), unit: tr(t.unit || ''), in: t.in, used: t.used, written_off: t.written_off || 0, waiting: t.waiting })),
  } : undefined
  const fileCols = [['date', 'Date'], ['item', 'Item'], ['what', 'What happened'], ['ref', 'Receipt / slip'], ['detail', 'Donor / purpose'],
    ['in', 'In'], ['out', 'Out'], ['balance', 'Balance'], ['where', 'Where'], ['by', 'By']].map(([key, label]) => ({ key, label: tr(label) }))
  const fileRows = all.map((e) => ({ date: fmtDate(e.date), item: `${tr(e.item)} (${tr(e.unit || '')})`, what: tr(e.found_in_count ? 'Found in count' : whatLabel(e.what)) + (STATUS_TONE[e.status] ? ` — ${tr(e.status)}` : '') + (e.moved != null ? ` (${q3(e.moved)})` : ''),
    ref: e.donation_code ? `${e.donation_code} · ${e.ref}` : e.ref, detail: details(e, lang),
    in: e.in != null ? q3(e.in) : e.waiting != null ? `(${q3(e.waiting)} ${tr('waiting')})` : '', out: e.out != null ? q3(e.out) : '',
    balance: q3(e.balance), where: where(e), by: staffName(e.by_name || e.by) }))

  const th = 'px-3 py-2.5 text-[0.875rem] font-semibold text-gray-700 whitespace-nowrap'
  return (
    <div>
      <div className="bg-white rounded-xl border border-gray-100 shadow-sm">
      {/* the same two rows on Balance, History and Expiry (2026-12-12): the tabs with Download at the right, then
          the labelled filters (the filter row sat inside the tab row before, so it wrapped oddly); the list reloads by itself */}
      <div className="px-4 py-3 border-b border-gray-100 space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          {tabs}
          <div className="ml-auto">
            {data && <ExportButtons label={tr('Download')} title={`${tr('Consumable Stock')} — ${tr('History')}${filterText ? ` — ${filterText}` : ''}`}
              columns={fileCols} rows={fileRows} summary={summary} screen="Consumables History" noDates
              filters={activeFilters} available={data.total} />}
          </div>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <FilterField label="Item" className="w-full sm:w-44"><Select className="input" value={f.category_id} onChange={(e) => set('category_id', e.target.value)}>
            <option value="">{tr('All items')}</option>{items.map((i) => <option key={i.category_id} value={i.category_id}>{tr(i.name)}</option>)}</Select></FilterField>
          <FilterField label="What happened" className="w-full sm:w-44"><Select className="input" value={f.what} onChange={(e) => set('what', e.target.value)}>
            <option value="">{tr('All entries')}</option>{WHAT.map((w) => <option key={w} value={w}>{tr(whatLabel(w))}</option>)}</Select></FilterField>
          <FilterField label="Location" className="w-full sm:w-44"><Select className="input" value={f.location_id} onChange={(e) => set('location_id', e.target.value)}>
            <option value="">{tr('All locations')}</option>{locations.map((l) => <option key={l.id} value={l.id}>{tr(l.name)}</option>)}</Select></FilterField>
          <FilterField label="Search" className="w-full sm:w-64"><SearchInput value={find} onChange={setFind} placeholder={tr('Receipt, donor, purpose, name…')} aria-label={tr('Search')} /></FilterField>
          {filtered && <button type="button" onClick={() => { setF(NONE); setFind(''); setPage(1) }}
            className="pb-2.5 text-[0.8125rem] font-semibold text-maroon-700 hover:underline"><T>Clear filters</T></button>}
        </div>
      </div>
      <div className={`overflow-x-auto ${loading && data ? 'opacity-60' : ''}`}>
        <table className="w-full text-[0.9375rem]">
          <thead><tr className="bg-gray-50 text-left border-b border-gray-100">
            <th scope="col" className={th}>{tr('Date')}</th><th scope="col" className={th}>{tr('Item')}</th>
            <th scope="col" className={th}>{tr('What happened')}</th><th scope="col" className={th}>{tr('Donor / purpose')}</th>
            <th scope="col" className={`${th} text-right`}>{tr('Qty')}</th><th scope="col" className={`${th} text-right`}>{tr('Balance')}</th>
            <th scope="col" className={th}>{tr('Where')}</th><th scope="col" className={th}>{tr('By')}</th>
          </tr></thead>
          <tbody className="divide-y divide-gray-100">
            {(err || !rows.length) && <TableStates loading={loading && !data} error={err} colSpan={8} onRetry={() => setRetry((r) => r + 1)}
              empty={filtered ? tr('Nothing matches these filters.') : tr('Nothing received or used yet.')} />}
            {!err && rows.map((e, k) => {
              const off = e.status === 'Cancelled' || e.status === 'Rejected'
              return (
                <tr key={`${e.kind}-${e.ref}-${k}`} className={off ? 'text-gray-400' : 'hover:bg-gray-50/60'}>
                  <td className="px-3 py-2.5 whitespace-nowrap">{fmtDate(e.date)}</td>
                  <td className="px-3 py-2.5 font-semibold text-gray-800">{tr(e.item)}</td>
                  <td className="px-3 py-2.5"><Pill tone={WHAT_TONE[e.what] || 'gray'}>{tr(e.found_in_count ? 'Found in count' : whatLabel(e.what))}</Pill>
                    {STATUS_TONE[e.status] && <span className="ml-1"><Pill tone={STATUS_TONE[e.status]}>{tr(e.status)}</Pill></span>}
                    <div className="font-mono text-[0.8125rem] text-gray-500 mt-0.5">{sourceRef(e, e.ref)}</div></td>
                  <td className="px-3 py-2.5 text-[0.875rem]">{details(e, lang)}
                    {e.expiry_date && <div className="text-[0.8125rem] text-amber-700">{tr('Expiry date')} {fmtDate(e.expiry_date)}</div>}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap">
                    {e.in != null && <span className="text-emerald-700">+{q3(e.in)}</span>}
                    {e.out != null && <span className={e.what === 'Written off' ? 'text-orange-700' : 'text-red-600'}>−{q3(e.out)}</span>}
                    {e.waiting != null && <span className="text-amber-700">{q3(e.waiting)} {tr('waiting')}</span>}
                    {e.moved != null && <span className="text-gray-700" title={tr('Moved between locations — the balance does not change')}>⇄ {q3(e.moved)}</span>}
                    {' '}<span className="text-[0.8125rem] text-gray-500">{tr(e.unit || '')}</span></td>
                  <td className="px-3 py-2.5 text-right tabular-nums">{q3(e.balance)}</td>
                  <td className="px-3 py-2.5 text-[0.875rem] whitespace-nowrap">{where(e)}</td>
                  <td className="px-3 py-2.5 text-[0.8125rem] text-gray-600 whitespace-nowrap">{staffName(e.by_name || e.by)}<div className="text-gray-500">{fmtStamp(e.at)}</div></td>
                </tr>)
            })}
          </tbody>
        </table>
      </div>
      </div>
      {all.length > SIZE && <Pager page={page} size={SIZE} total={all.length} onPage={setPage} unit={tr('entries')} />}
      {data?.total > all.length && <div className="mt-2 text-[0.8125rem] text-amber-800">{tr('Showing the newest {n} entries — choose an item or use the Consumable Stock Report for older ones.').replace('{n}', all.length)}</div>}
    </div>
  )
}
