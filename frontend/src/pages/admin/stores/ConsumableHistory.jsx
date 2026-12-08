import React, { useEffect, useState } from 'react'
import { FileDown, FileSpreadsheet, RotateCcw, Search } from 'lucide-react'
import { Pager, Pill, fmtDate, fmtStamp } from '../../../components/admin/ui.jsx'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { useAuth } from '../../../auth/AuthContext.jsx'
import { TableStates } from '../../../components/common/states.jsx'
import { DateField, Select } from '../../../components/common/Field.jsx'
import { toast } from '../../../components/common/Dialog.jsx'
import { T, tr, personName, useLang } from '../../../i18n/LanguageContext.jsx'
import { guardExport } from '../../../lib/exportGuard.js'
import { exportReportToPdf } from '../../../lib/pdf.js'
import { exportReportToExcel } from '../../../lib/excel.js'
import { staffName, storeDetail, sourceRef, useStoresMeta } from './shared.jsx'

// History tab of Consumables (client picked design 1, 2026-12-08): every item's receipts, uses, moves and
// donations still waiting at the store, newest first, with filters, totals for the view, PDF / Excel.
const SIZE = 50
const WHAT = ['Donated', 'Purchased', 'Opening & other', 'Used', 'Moved', 'Waiting']
const WHAT_TONE = { Donated: 'blue', Purchased: 'violet', 'Opening & other': 'amber', Used: 'red', Moved: 'gray', Waiting: 'amber' }
const STATUS_TONE = { Cancelled: 'gray', Rejected: 'gray', 'Pending approval': 'amber' }
const NONE = { category_id: '', what: '', location_id: '', from: '', to: '', q: '' }
const q3 = (n) => (n == null ? '' : Number(n).toLocaleString('en-IN', { maximumFractionDigits: 3 }))
const place = (n) => (n ? tr(n) : tr('No location'))

function details(e, lang) {
  if (e.kind === 'Donation') return personName({ name: e.detail }, lang)
  if (e.kind === 'Move') return `${q3(e.moved)} ${tr(e.unit || '')} · ${place(e.from)} → ${place(e.to)}`
  return storeDetail(e.detail)
}
const where = (e) => (e.kind === 'Move' ? `${place(e.from)} → ${place(e.to)}` : e.location ? tr(e.location) : '')

export default function ConsumableHistory({ items }) {
  const { user } = useAuth()
  const { lang } = useLang()
  const { locations } = useStoresMeta()
  const [f, setF] = useState(NONE)
  const [find, setFind] = useState('')
  const [page, setPage] = useState(1)
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const set = (k, v) => { setF((x) => ({ ...x, [k]: v })); setPage(1) }
  const params = (extra) => ({ category_id: f.category_id || undefined, what: f.what || undefined, location_id: f.location_id || undefined,
    date_from: f.from || undefined, date_to: f.to || undefined, q: f.q || undefined, ...extra })

  useEffect(() => {
    setLoading(true); setErr('')
    StoresAPI.consumableHistory(params({ page, size: SIZE })).then(setData)
      .catch((ex) => { setErr(getErrorMessage(ex, "Couldn't load — check your connection and retry.")); setData(null) })
      .finally(() => setLoading(false))
  }, [f, page]) // eslint-disable-line react-hooks/exhaustive-deps

  const itemName = items.find((i) => String(i.category_id) === String(f.category_id))?.name
  const locName = locations.find((l) => String(l.id) === String(f.location_id))?.name
  const filtered = Object.values(f).some((v) => v !== '')

  // PDF / Excel of the whole filtered view (not just this page); the Audit Trail records it
  async function exportAll(format) {
    try {
      const all = await StoresAPI.consumableHistory(params({ page: 1, size: 5000 }))
      const heading = await guardExport({ screen: 'Consumables History', format, start: f.from || undefined, end: f.to || undefined,
        filters: [['Item', itemName && tr(itemName)], ['What happened', f.what && tr(f.what)], ['Location', locName && tr(locName)], ['Search', f.q]],
        count: all.items.length, available: all.total, user })
      if (heading == null) return
      const rows = all.items.map((e) => ({ date: fmtDate(e.date), item: `${tr(e.item)} (${tr(e.unit || '')})`, what: tr(e.what) + (STATUS_TONE[e.status] ? ` — ${tr(e.status)}` : ''),
        ref: e.donation_code ? `${e.donation_code} · ${e.ref}` : e.ref, detail: details(e, lang),
        in: e.in ?? (e.waiting != null ? `(${q3(e.waiting)})` : ''), out: e.out ?? '', balance: e.balance, where: where(e), by: staffName(e.by) }))
      const columns = [{ key: 'date', label: tr('Date') }, { key: 'item', label: tr('Item') }, { key: 'what', label: tr('What happened') },
        { key: 'ref', label: tr('Receipt / slip') }, { key: 'detail', label: tr('Donor / purpose') }, { key: 'in', label: tr('In') },
        { key: 'out', label: tr('Out') }, { key: 'balance', label: tr('Balance') }, { key: 'where', label: tr('Where') }, { key: 'by', label: tr('By') }]
      await (format === 'PDF' ? exportReportToPdf : exportReportToExcel)({ title: tr('Consumables History'), subtitle: heading, columns, rows })
    } catch (ex) { toast(tr(getErrorMessage(ex, 'Could not prepare the file.')), 'error') }
  }

  const label = 'block text-[0.75rem] text-gray-500 mb-1'
  return (
    <div>
      <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-3 mb-3 flex flex-wrap items-end gap-3">
        <div className="w-[9.5rem]"><label className={label}><T>From</T></label>
          <DateField value={f.from} max={f.to || undefined} onChange={(e) => set('from', e.target.value)} className="input" /></div>
        <div className="w-[9.5rem]"><label className={label}><T>To</T></label>
          <DateField value={f.to} min={f.from || undefined} onChange={(e) => set('to', e.target.value)} className="input" /></div>
        <div className="w-[10rem]"><label className={label}><T>Item</T></label>
          <Select className="input" value={f.category_id} onChange={(e) => set('category_id', e.target.value)}>
            <option value="">{tr('All items')}</option>{items.map((i) => <option key={i.category_id} value={i.category_id}>{tr(i.name)}</option>)}</Select></div>
        <div className="w-[10rem]"><label className={label}><T>What happened</T></label>
          <Select className="input" value={f.what} onChange={(e) => set('what', e.target.value)}>
            <option value="">{tr('All')}</option>{WHAT.map((w) => <option key={w} value={w}>{tr(w)}</option>)}</Select></div>
        <div className="w-[10rem]"><label className={label}><T>Location</T></label>
          <Select className="input" value={f.location_id} onChange={(e) => set('location_id', e.target.value)}>
            <option value="">{tr('All')}</option>{locations.map((l) => <option key={l.id} value={l.id}>{tr(l.name)}</option>)}</Select></div>
        <form onSubmit={(e) => { e.preventDefault(); set('q', find.trim()) }} className="flex-1 min-w-[12rem] flex items-end gap-2">
          <div className="flex-1"><label className={label}><T>Search</T></label>
            <input className="input" value={find} onChange={(e) => setFind(e.target.value)} placeholder={tr('Receipt, donor, purpose…')} /></div>
          <button className="btn-outline !py-2.5"><Search size={14} />{' '}<T>Search</T></button>
        </form>
        {filtered && <button type="button" onClick={() => { setF(NONE); setFind(''); setPage(1) }} className="btn-outline !py-2.5"><RotateCcw size={14} />{' '}<T>Clear</T></button>}
        {data?.total > 0 && (
          <span className="inline-flex gap-1.5 ml-auto">
            <button type="button" onClick={() => exportAll('PDF')} className="btn-outline !py-2.5 text-[0.75rem]" title={tr('Download PDF')}><FileDown size={14} />{' '}<T>PDF</T></button>
            <button type="button" onClick={() => exportAll('Excel')} className="btn-outline !py-2.5 text-[0.75rem]" title={tr('Download Excel')}><FileSpreadsheet size={14} />{' '}<T>Excel</T></button>
          </span>)}
      </div>

      {data?.totals?.length > 0 && (
        <div className="mb-3 px-4 py-2.5 rounded-xl bg-maroon-50/40 border border-maroon-100 text-[0.8125rem] text-gray-700">
          {tr('This view')}: {data.totals.map((t, k) => (
            <span key={t.category_id}>{k > 0 && ' · '}<b>{tr(t.item)}</b>{' '}
              {t.in > 0 && <span className="text-emerald-700">+{q3(t.in)} {tr(t.unit || '')}</span>}
              {t.used > 0 && <span className="text-red-600"> −{q3(t.used)} {tr(t.unit || '')} {tr('used')}</span>}
              {t.waiting > 0 && <span className="text-amber-700"> {q3(t.waiting)} {tr(t.unit || '')} {tr('waiting')}</span>}
              {!t.in && !t.used && !t.waiting && <span className="text-gray-500">{tr('moved only')}</span>}
            </span>))}
        </div>)}

      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
            <th className="px-4 py-3 font-semibold">{tr('Date')}</th><th className="px-4 py-3 font-semibold">{tr('Item')}</th>
            <th className="px-4 py-3 font-semibold">{tr('What happened')}</th><th className="px-4 py-3 font-semibold">{tr('Donor / purpose')}</th>
            <th className="px-4 py-3 font-semibold text-right">{tr('Qty')}</th><th className="px-4 py-3 font-semibold text-right">{tr('Balance')}</th>
            <th className="px-4 py-3 font-semibold">{tr('Where')}</th><th className="px-4 py-3 font-semibold">{tr('By')}</th>
          </tr></thead>
          <tbody className="divide-y divide-gray-100">
            {(loading || err || !data?.items?.length) && <TableStates loading={loading} error={err} colSpan={8} onRetry={() => setF((x) => ({ ...x }))}
              empty={filtered ? tr('Nothing matches these filters.') : tr('Nothing has been received or used yet.')} />}
            {!loading && !err && (data?.items || []).map((e, k) => {
              const off = e.status === 'Cancelled' || e.status === 'Rejected'
              return (
                <tr key={`${e.kind}-${e.ref}-${k}`} className={off ? 'text-gray-400' : 'hover:bg-gray-50/60'}>
                  <td className="px-4 py-2.5 whitespace-nowrap">{fmtDate(e.date)}</td>
                  <td className="px-4 py-2.5 font-semibold text-gray-800">{tr(e.item)}</td>
                  <td className="px-4 py-2.5"><Pill tone={WHAT_TONE[e.what] || 'gray'}>{tr(e.what)}</Pill>
                    {STATUS_TONE[e.status] && <span className="ml-1"><Pill tone={STATUS_TONE[e.status]}>{tr(e.status)}</Pill></span>}
                    <div className="font-mono text-[0.7rem] text-gray-500 mt-0.5">{sourceRef(e, e.ref)}</div></td>
                  <td className="px-4 py-2.5 text-[0.8125rem]">{details(e, lang)}
                    {e.expiry_date && <div className="text-[0.6875rem] text-amber-700">{tr('Expiry date')} {fmtDate(e.expiry_date)}</div>}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums whitespace-nowrap">
                    {e.in != null && <span className="text-emerald-700">+{q3(e.in)}</span>}
                    {e.out != null && <span className="text-red-600">−{q3(e.out)}</span>}
                    {e.waiting != null && <span className="text-amber-700">{q3(e.waiting)} {tr('waiting')}</span>}
                    {' '}<span className="text-[0.75rem] text-gray-500">{tr(e.unit || '')}</span></td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{q3(e.balance)}</td>
                  <td className="px-4 py-2.5 text-[0.8125rem]">{where(e)}</td>
                  <td className="px-4 py-2.5 text-[0.75rem] text-gray-600">{staffName(e.by)}<div className="text-gray-400">{fmtStamp(e.at)}</div></td>
                </tr>)
            })}
          </tbody>
        </table>
      </div>
      {data?.total > SIZE && <Pager page={page} size={SIZE} total={data.total} onPage={setPage} unit={tr('entries')} />}
    </div>
  )
}
