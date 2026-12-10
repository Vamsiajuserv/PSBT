import React, { useEffect, useRef, useState } from 'react'
import { Pager, Pill, SearchInput, fmtDate, fmtStamp } from '../../../components/admin/ui.jsx'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { TableStates } from '../../../components/common/states.jsx'
import { Select } from '../../../components/common/Field.jsx'
import ExportButtons from '../../../components/common/ExportButtons.jsx'
import { T, tr, personName, useLang } from '../../../i18n/LanguageContext.jsx'
import { staffName, storeDetail, sourceRef, useStoresMeta, usePeriod, PeriodBar, PeriodWarning } from './shared.jsx'

// History tab of Consumables (client picked design 1, 2026-12-08): every item's receipts, uses, moves and
// donations still waiting at the store, newest first, with filters, totals for the view, PDF / Excel.
// Redesign (client, 2026-12-10): the period chips (This month first), "Written off" as its own kind, the
// totals as a small table per item, Search applies by itself, one Download with the totals on top.
const SIZE = 50
const MAX = 5000            // the whole filtered view is loaded once (pages and the Download come from it)
const WHAT = ['Donated', 'Purchased', 'Opening & other', 'Used', 'Written off', 'Moved', 'Waiting']
const WHAT_TONE = { Donated: 'blue', Purchased: 'violet', 'Opening & other': 'amber', Used: 'red', 'Written off': 'orange', Moved: 'gray', Waiting: 'amber' }
// "Opening & other" is the API's value; the screen says "Opening stock"
const whatLabel = (w) => (w === 'Opening & other' ? 'Opening stock' : w)
const STATUS_TONE = { Cancelled: 'gray', Rejected: 'gray', 'Pending approval': 'amber' }
const NONE = { category_id: '', what: '', location_id: '' }
const q3 = (n) => (n == null ? '' : Number(n).toLocaleString('en-IN', { maximumFractionDigits: 3 }))
const place = (n) => (n ? tr(n) : tr('No location'))

function details(e, lang) {
  if (e.kind === 'Donation') return personName({ name: e.detail }, lang)
  if (e.kind === 'Move') return `${q3(e.moved)} ${tr(e.unit || '')} · ${place(e.from)} → ${place(e.to)}`
  return storeDetail(e.detail)
}
const where = (e) => (e.kind === 'Move' ? `${place(e.from)} → ${place(e.to)}` : e.location ? tr(e.location) : '')

export default function ConsumableHistory({ items }) {
  const { lang } = useLang()
  const { locations } = useStoresMeta()
  const period = usePeriod('month')
  const { start, end } = period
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

  // The whole filtered view, reloaded by itself (300 ms pause) when the period or a filter changes
  useEffect(() => {
    if (!start || !end) return undefined
    const n = ++seq.current
    const t = setTimeout(() => {
      setLoading(true); setErr('')
      StoresAPI.consumableHistory({ category_id: f.category_id || undefined, what: f.what || undefined, location_id: f.location_id || undefined,
        date_from: start, date_to: end, q: q || undefined, page: 1, size: MAX })
        .then((d) => { if (n === seq.current) { setData(d); setPage(1) } })
        .catch((ex) => { if (n === seq.current) { setErr(tr(getErrorMessage(ex, "Couldn't load — check your connection and retry."))); setData(null) } })
        .finally(() => { if (n === seq.current) setLoading(false) })
    }, 300)
    return () => clearTimeout(t)
  }, [f, q, start, end, retry])

  const itemName = items.find((i) => String(i.category_id) === String(f.category_id))?.name
  const locName = locations.find((l) => String(l.id) === String(f.location_id))?.name
  const filtered = Object.values(f).some((v) => v !== '') || !!q
  const all = data?.items || []
  const rows = all.slice((page - 1) * SIZE, page * SIZE)
  const periodText = data && start ? `${fmtDate(start)} – ${fmtDate(end)}` : ''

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
  const fileRows = all.map((e) => ({ date: fmtDate(e.date), item: `${tr(e.item)} (${tr(e.unit || '')})`, what: tr(whatLabel(e.what)) + (STATUS_TONE[e.status] ? ` — ${tr(e.status)}` : ''),
    ref: e.donation_code ? `${e.donation_code} · ${e.ref}` : e.ref, detail: details(e, lang),
    in: e.in != null ? q3(e.in) : e.waiting != null ? `(${q3(e.waiting)} ${tr('waiting')})` : '', out: e.out != null ? q3(e.out) : '',
    balance: q3(e.balance), where: where(e), by: staffName(e.by) }))

  const label = 'text-[0.8125rem] font-semibold text-gray-600'
  const th = 'px-3 py-2.5 text-[0.875rem] font-semibold text-gray-700 whitespace-nowrap'
  return (
    <div>
      {/* Period + filters: the list reloads by itself (as on the Stock Report) */}
      <div className="bg-white rounded-xl border border-gray-100 shadow-sm px-4 py-3 mb-4 flex flex-wrap items-end gap-x-4 gap-y-3">
        <PeriodBar period={period} />
        <div className="w-full sm:w-44"><label className={label}><T>Item</T></label>
          <Select className="input !py-2 text-[0.875rem]" value={f.category_id} onChange={(e) => set('category_id', e.target.value)}>
            <option value="">{tr('All items')}</option>{items.map((i) => <option key={i.category_id} value={i.category_id}>{tr(i.name)}</option>)}</Select></div>
        <div className="w-full sm:w-44"><label className={label}><T>What happened</T></label>
          <Select className="input !py-2 text-[0.875rem]" value={f.what} onChange={(e) => set('what', e.target.value)}>
            <option value="">{tr('All')}</option>{WHAT.map((w) => <option key={w} value={w}>{tr(whatLabel(w))}</option>)}</Select></div>
        <div className="w-full sm:w-44"><label className={label}><T>Location</T></label>
          <Select className="input !py-2 text-[0.875rem]" value={f.location_id} onChange={(e) => set('location_id', e.target.value)}>
            <option value="">{tr('All')}</option>{locations.map((l) => <option key={l.id} value={l.id}>{tr(l.name)}</option>)}</Select></div>
        <div className="w-full sm:w-56"><label className={label}><T>Search</T></label>
          <SearchInput value={find} onChange={setFind} placeholder={tr('Receipt, donor, purpose…')} aria-label={tr('Search')} /></div>
        {filtered && <button type="button" onClick={() => { setF(NONE); setFind(''); setPage(1) }}
          className="text-[0.8125rem] font-semibold text-maroon-700 hover:underline pb-2.5"><T>Clear filters</T></button>}
        <div className="sm:ml-auto pb-0.5">
          {data && <ExportButtons label={tr('Download')} title={`${tr('Consumable Stock')} — ${tr('History')} — ${periodText}${filterText ? ` — ${filterText}` : ''}`}
            columns={fileCols} rows={fileRows} summary={summary} screen="Consumables History" start={start} end={end}
            filters={activeFilters} available={data.total} />}
        </div>
      </div>
      <PeriodWarning period={period} />

      {/* Totals per item for this view (replaced a run-on sentence, 2026-12-10). A cancelled or rejected entry,
          or a count shortage waiting for the committee, is listed below but not counted. */}
      {totals.length > 0 && (
        <div className={`mb-4 bg-white rounded-xl border border-gray-100 shadow-sm overflow-x-auto ${loading ? 'opacity-60' : ''}`}>
          <div className="px-4 py-2.5 border-b border-gray-100 flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="font-serif text-lg font-bold text-maroon-800"><T>Totals</T></h3>
            <span className="text-[0.8125rem] text-gray-500">{periodText}{filterText ? ` · ${filterText}` : ''}</span>
          </div>
          <table className="w-full text-[0.9375rem] tabular-nums">
            <thead><tr className="bg-gray-50 text-left border-b border-gray-100">
              {totalCols.map(([k, l], i) => <th key={k} scope="col" className={`${th} ${i > 1 ? 'text-right' : ''}`}>{tr(l)}</th>)}</tr></thead>
            <tbody className="divide-y divide-gray-100">
              {totals.map((t) => (
                <tr key={t.category_id}>
                  <td className="px-3 py-2 font-semibold text-gray-800">{tr(t.item)}</td>
                  <td className="px-3 py-2 text-gray-600">{tr(t.unit || '—')}</td>
                  <td className={`px-3 py-2 text-right ${t.in ? 'text-emerald-700' : 'text-gray-400'}`}>{t.in ? `+${q3(t.in)}` : '0'}</td>
                  <td className={`px-3 py-2 text-right ${t.used ? 'text-red-600' : 'text-gray-400'}`}>{t.used ? `−${q3(t.used)}` : '0'}</td>
                  <td className={`px-3 py-2 text-right ${t.written_off ? 'text-orange-700' : 'text-gray-400'}`}>{t.written_off ? `−${q3(t.written_off)}` : '0'}</td>
                  <td className={`px-3 py-2 text-right ${t.waiting ? 'text-amber-700' : 'text-gray-400'}`}>{q3(t.waiting) || '0'}</td>
                </tr>))}
            </tbody>
          </table>
        </div>)}

      <div className={`bg-white rounded-xl border border-gray-100 shadow-sm overflow-x-auto ${loading && data ? 'opacity-60' : ''}`}>
        <table className="w-full text-[0.9375rem]">
          <thead><tr className="bg-gray-50 text-left border-b border-gray-100">
            <th scope="col" className={th}>{tr('Date')}</th><th scope="col" className={th}>{tr('Item')}</th>
            <th scope="col" className={th}>{tr('What happened')}</th><th scope="col" className={th}>{tr('Donor / purpose')}</th>
            <th scope="col" className={`${th} text-right`}>{tr('Qty')}</th><th scope="col" className={`${th} text-right`}>{tr('Balance')}</th>
            <th scope="col" className={th}>{tr('Where')}</th><th scope="col" className={th}>{tr('By')}</th>
          </tr></thead>
          <tbody className="divide-y divide-gray-100">
            {(err || !rows.length) && <TableStates loading={loading && !data} error={err} colSpan={8} onRetry={() => setRetry((r) => r + 1)}
              empty={filtered ? tr('Nothing matches these filters.') : tr('Nothing was received or used in this period.')} />}
            {!err && rows.map((e, k) => {
              const off = e.status === 'Cancelled' || e.status === 'Rejected'
              return (
                <tr key={`${e.kind}-${e.ref}-${k}`} className={off ? 'text-gray-400' : 'hover:bg-gray-50/60'}>
                  <td className="px-3 py-2.5 whitespace-nowrap">{fmtDate(e.date)}</td>
                  <td className="px-3 py-2.5 font-semibold text-gray-800">{tr(e.item)}</td>
                  <td className="px-3 py-2.5"><Pill tone={WHAT_TONE[e.what] || 'gray'}>{tr(whatLabel(e.what))}</Pill>
                    {STATUS_TONE[e.status] && <span className="ml-1"><Pill tone={STATUS_TONE[e.status]}>{tr(e.status)}</Pill></span>}
                    <div className="font-mono text-[0.8125rem] text-gray-500 mt-0.5">{sourceRef(e, e.ref)}</div></td>
                  <td className="px-3 py-2.5 text-[0.875rem]">{details(e, lang)}
                    {e.expiry_date && <div className="text-[0.8125rem] text-amber-700">{tr('Expiry date')} {fmtDate(e.expiry_date)}</div>}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap">
                    {e.in != null && <span className="text-emerald-700">+{q3(e.in)}</span>}
                    {e.out != null && <span className={e.what === 'Written off' ? 'text-orange-700' : 'text-red-600'}>−{q3(e.out)}</span>}
                    {e.waiting != null && <span className="text-amber-700">{q3(e.waiting)} {tr('waiting')}</span>}
                    {' '}<span className="text-[0.8125rem] text-gray-500">{tr(e.unit || '')}</span></td>
                  <td className="px-3 py-2.5 text-right tabular-nums">{q3(e.balance)}</td>
                  <td className="px-3 py-2.5 text-[0.875rem]">{where(e)}</td>
                  <td className="px-3 py-2.5 text-[0.8125rem] text-gray-600">{staffName(e.by)}<div className="text-gray-500">{fmtStamp(e.at)}</div></td>
                </tr>)
            })}
          </tbody>
        </table>
      </div>
      {all.length > SIZE && <Pager page={page} size={SIZE} total={all.length} onPage={setPage} unit={tr('entries')} />}
      {data?.total > all.length && <div className="mt-2 text-[0.8125rem] text-amber-800">{tr('Showing the newest {n} entries — choose a shorter period to see the rest.').replace('{n}', all.length)}</div>}
    </div>
  )
}
