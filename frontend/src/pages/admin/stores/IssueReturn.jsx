import React, { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Send, AlertTriangle, PackageMinus, Undo2, Search, RotateCcw, Receipt as ReceiptIcon } from 'lucide-react'
import { PageTitle, StatTile, KpiGrid, Pager, fmtDate, fmtStamp, num, parseAsUTC } from '../../../components/admin/ui.jsx'
import TabBar from '../../../components/common/TabBar.jsx'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { useAuth } from '../../../auth/AuthContext.jsx'
import { TableStates } from '../../../components/common/states.jsx'
import { T, tr, gramUnit } from '../../../i18n/LanguageContext.jsx'
import { itemPath, canIssueStock, staffName, useStoresMeta, itemsText } from './shared.jsx'
import { PieceIssueSlip, ReturnDialog, SlipStatus } from './issue.jsx'

const SIZE = 25
const qty = (n) => Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 3 })

// Items Lent Out (was "Issue & Return", renamed 2026-12-07): pieces lent out of the store (abhishekam, alankaram, festivals…)
// and their return. Only the Store Manager and the Administrator issue and take returns;
// other Stores roles see the register.
export default function IssueReturn() {
  const { user } = useAuth()
  const canIssue = canIssueStock(user)
  const { activeLocations } = useStoresMeta()
  // ?tab=overdue (the Overview's "N overdue") opens the overdue slips (2026-12-07)
  const [tab, setTab] = useState(() => { const t = new URLSearchParams(window.location.search).get('tab'); return ['out', 'overdue', 'history'].includes(t) ? t : 'out' })
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState(0)
  const [q, setQ] = useState('')
  const [applied, setApplied] = useState('')
  const [rows, setRows] = useState([])
  const [sum, setSum] = useState(null)
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')
  const [returning, setReturning] = useState(null)
  const [printing, setPrinting] = useState(null)

  const load = useCallback(() => {
    setLoading(true); setLoadErr('')
    Promise.all([StoresAPI.issueSlips({ tab, q: applied, page, size: SIZE }), StoresAPI.issueSummary()])
      .then(([d, s]) => { setRows(d.items || []); setTotal(d.total ?? (d.items || []).length); setSum(s) })
      .catch((ex) => { setRows([]); setTotal(0); setLoadErr(tr(getErrorMessage(ex, 'Could not load the issue register.'))) })
      .finally(() => setLoading(false))
  }, [tab, applied, page])
  const showTab = (k) => { setTab(k); setPage(1) }
  const search = (v) => { setQ(v); setApplied(v); setPage(1) }
  useEffect(() => { load() }, [load])


  return (
    <div>
      {/* Issuing moved to the Stock Register (client, 2026-12-08): this screen tracks who has what and takes returns */}
      <PageTitle title={tr('Items Lent Out')} subtitle={tr('Who has lent-out items and when they come back.')} />

      <KpiGrid>
        <StatTile icon={PackageMinus} color="#8a1c1c" bg="bg-maroon-50" title={tr('Out now')} value={sum ? `${num(sum.out_now)} ${tr('item(s)')}` : '—'} sub={tr('Issued, not yet back')} onClick={() => showTab('out')} />
        <StatTile icon={AlertTriangle} color="#dc2626" bg="bg-red-50" title={tr('Overdue')} value={sum ? num(sum.overdue) : '—'} sub={tr('Past the return date')} onClick={() => showTab('overdue')} />
        <StatTile icon={Send} color="#2563eb" bg="bg-blue-50" title={tr('Issued today')} value={sum ? num(sum.issued_today) : '—'} sub={tr('Items')} />
        <StatTile icon={Undo2} color="#059669" bg="bg-emerald-50" title={tr('Returned today')} value={sum ? num(sum.returned_today) : '—'} sub={tr('Items')} />
      </KpiGrid>

      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        <div className="px-5 py-4 flex flex-wrap items-center gap-3 border-b border-gray-100">
          <TabBar size="sm" align="start" label={tr('Show')} value={tab} onChange={showTab}
            items={[['out', 'Out now'], ['overdue', 'Overdue'], ['history', 'History']].map(([k, l]) => ({ value: k, label: tr(l) }))} />
          <form onSubmit={(e) => { e.preventDefault(); search(q) }} className="ml-auto flex w-full sm:w-auto items-center gap-2">
            <div className="relative flex-1 sm:w-72"><Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
              <input className="input !pl-9" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr('ISS-0004, SLV-00002, name…')} /></div>
            <button className="btn-maroon !py-2.5 shrink-0"><Search size={14} />{' '}<T>Search</T></button>
            {applied && <button type="button" onClick={() => search('')} className="btn-outline !py-2.5 shrink-0"><RotateCcw size={14} />{' '}<T>Clear</T></button>}
          </form>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
              {['Slip', 'Items', 'Issued to', 'Purpose', 'Issued', 'Return by', 'Status', 'Actions'].map((h) => <th key={h} className="px-3 py-3 font-semibold whitespace-nowrap">{tr(h)}</th>)}
            </tr></thead>
            <tbody className="divide-y divide-gray-100">
              {rows.map((s) => (
                <tr key={s.id} className={s.overdue ? 'bg-red-50/60' : 'hover:bg-gray-50/60'}>
                  <td className="px-3 py-3 font-mono text-[0.78rem] font-semibold text-maroon-700 whitespace-nowrap">{s.code}</td>
                  <td className="px-3 py-3"><div className="space-y-0.5">{s.lines.map((l) => (
                    // a returned line is marked "✓ Returned", no longer struck through (it read as deleted — 2026-12-07)
                    <div key={l.id} className={`text-[0.8125rem] ${l.returned_at ? 'text-gray-600' : 'text-gray-800'}`}>
                      <Link to={itemPath(l.tag_id)} className="font-mono font-semibold hover:underline">{l.tag_id}</Link>{' '}
                      {tr(l.description || l.item_name)}{itemsText(l)}{l.weight_g != null && <span className="text-gray-500"> · {qty(l.weight_g)} {gramUnit()}</span>}
                      {/* a kept piece never came back: "Kept by poojari", not "✓ Returned" (2026-12-09) */}
                      {l.returned_at && (l.condition === 'Kept'
                        ? <span className="ml-1.5 text-[0.6875rem] font-semibold text-amber-700 whitespace-nowrap">{tr('Kept by poojari')} {fmtDate(parseAsUTC(l.returned_at))}</span>
                        : <span className="ml-1.5 text-[0.6875rem] font-semibold text-emerald-700 whitespace-nowrap">✓ {tr('Returned')} {fmtDate(parseAsUTC(l.returned_at))}</span>)}
                      {l.returned_at && l.condition === 'Damaged' && <span className="text-red-600"> ({tr('Damaged')})</span>}
                      {/* a bundle line partly kept: how many came back and how many the poojari kept (QA 2026-12-13, 5-12) */}
                      {l.returned_at && l.condition !== 'Kept' && l.kept > 0 && <span className="text-amber-700 text-[0.75rem]"> · {l.back} {tr('back')} · {l.kept} {tr('kept by poojari')}</span>}
                    </div>))}</div></td>
                  <td className="px-3 py-3 text-gray-800">{staffName(s.issued_to)}</td>
                  <td className="px-3 py-3 text-gray-700">{tr(s.purpose)}</td>
                  <td className="px-3 py-3 whitespace-nowrap text-[0.8125rem] text-gray-600">{fmtStamp(s.issued_at)}<div className="text-[0.6875rem] text-gray-400">{staffName(s.issued_by)}</div></td>
                  <td className={`px-3 py-3 whitespace-nowrap font-semibold ${s.overdue ? 'text-red-700' : 'text-gray-800'}`}>{s.return_by ? fmtDate(s.return_by) : <span className="text-gray-400">—</span>}{s.overdue && ' ⚠'}</td>
                  <td className="px-3 py-3"><SlipStatus s={s} />{s.out > 0 && s.out < s.lines.length && <div className="text-[0.6875rem] text-gray-500 mt-0.5">{s.out} {tr('still out')}</div>}</td>
                  <td className="px-3 py-3"><div className="flex items-center gap-1.5">
                    <button onClick={() => setPrinting(s)} title={tr('Issue slip')} aria-label={tr('Issue slip')} className="w-8 h-8 grid place-items-center rounded-lg border border-blue-200 text-blue-700 hover:bg-blue-50"><ReceiptIcon size={15} /></button>
                    {canIssue && s.out > 0 && <button onClick={() => setReturning(s)} className="h-8 px-2.5 inline-flex items-center gap-1 rounded-lg border border-emerald-300 text-emerald-700 hover:bg-emerald-50 text-[0.75rem] font-semibold whitespace-nowrap"><Undo2 size={14} />{tr('Return')}</button>}
                  </div></td>
                </tr>))}
              {rows.length === 0 && <TableStates colSpan={8} loading={loading} error={loadErr} onRetry={load}
                empty={applied ? tr('No slips match this search.') : tab === 'overdue' ? tr('Nothing is overdue.') : (
                  <>{tab === 'out' ? tr('Nothing is out on issue.') : tr('No issue slips yet.')}
                    {canIssue && <div className="mt-2"><Link to="/admin/stores/register" className="text-maroon-700 font-semibold hover:underline">{tr('Issue pieces from the Stock Register')} →</Link></div>}</>)} />}
            </tbody>
          </table>
        </div>
        <div className="px-5 py-3.5 border-t border-gray-100 flex items-center justify-between">
          <Pager page={page} size={SIZE} total={total} onPage={setPage} unit={tr('slips')} />
        </div>
      </div>

      {returning && <ReturnDialog slip={returning} locations={activeLocations} onClose={() => setReturning(null)} onDone={() => { setReturning(null); load() }} />}
      {printing && <PieceIssueSlip slip={printing} onClose={() => setPrinting(null)} />}
    </div>
  )
}
