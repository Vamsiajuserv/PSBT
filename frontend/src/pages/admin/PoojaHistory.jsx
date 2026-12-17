import React, { useEffect, useState, useCallback, useRef } from 'react'
import { useNavigate, useLocation } from 'react-router-dom'
import {
  Search, RotateCcw, Eye, X, Printer, Flame, CalendarCheck, Users, Infinity as InfinityIcon,
  CheckCircle2, XCircle, Clock, Download,
} from 'lucide-react'
import { toast } from '../../components/common/Dialog.jsx'
import { TableStates, LOAD_ERROR } from '../../components/common/states.jsx'
import { useFilterableSortableTable, SortFilterPanel, SortableFilterableTh, StackedSortTh, filtersToParam } from '../../components/common/SortableTable.jsx'
import { PageTitle, StatTile, KpiGrid, Pill, Pager, num, fmtDate, FilterPanel } from '../../components/admin/ui.jsx'
import { PoojaHistoryAPI, PoojasAPI, getErrorMessage } from '../../api/client.js'
import { Select, DateField } from '../../components/common/Field.jsx'
import { T, tr, personName, useLang, stamp, clock12 } from '../../i18n/LanguageContext.jsx'
import TempleHeading, { TempleTitle } from '../../components/common/TempleHeading.jsx'
import { useFilterParams } from '../../hooks/useUrlState.js'
import { includeMobile, PrintMobileToggle } from '../../components/admin/PrintMobile.jsx'
import { useAuth } from '../../auth/AuthContext.jsx'
import { guardExport, colFilters } from '../../lib/exportGuard.js'
import { monthStartISO, todayISO as periodToday } from '../../lib/period.js'

const PLAN_TONE = { Daily: 'blue', Monthly: 'green', 'Life Long': 'orange', 'One-Time': 'violet',
  'Full Month': 'violet', '30-Day': 'violet', 'Yearly Once': 'orange', 'Yearly Thrice': 'orange' }
const COMPLETION_TONE = { Completed: 'green', Cancelled: 'red', Ongoing: 'amber' }
const COMPLETION_LABEL = { Completed: 'Completed', Cancelled: 'Cancelled', Ongoing: 'Ongoing' }
const COMPLETION_ICON = { Completed: CheckCircle2, Cancelled: XCircle, Ongoing: Clock }
const STATUS_CLS = { green: 'bg-emerald-50 text-emerald-700', red: 'bg-red-50 text-red-700', amber: 'bg-amber-50 text-amber-700' }
function StatusPill({ completion }) {
  const I = COMPLETION_ICON[completion]
  return <span className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[0.6875rem] font-semibold ${STATUS_CLS[COMPLETION_TONE[completion]]}`}><I size={11} /> {tr(COMPLETION_LABEL[completion])}</span>
}
const monthLabel = () => stamp(new Date().toLocaleDateString('en-US', { timeZone: 'Asia/Kolkata', month: 'short', year: 'numeric' }))
  .replace(/[A-Za-z]{3,}/g, (w) => tr(w))
const startOf = (slot) => (slot ? slot.split('-')[0].trim() : '')

// Date helper
const todayISO = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })

export default function PoojaHistory() {
  const { lang } = useLang()
  const { user } = useAuth()
  const nav = useNavigate()
  const location = useLocation()
  const SIZE = 15

  // Only Admin, Committee, Accountant can see amounts in print
  const canSeeAmounts = ['Admin', 'Administrator', 'Committee', 'Accountant'].includes(user?.role)
  const [rows, setRows] = useState([])
  const [total, setTotal] = useState(0)
  const [stats, setStats] = useState(null)
  const [poojas, setPoojas] = useState([])

  // filters - persisted in URL for state preservation across navigation
  const {
    q, setQ, pooja, setPooja, plan, setPlan, status, setStatus,
    start, setStart, end, setEnd, page, setPage, setFilters, applied, appliedKey, apply,
  } = useFilterParams({
    q: '', pooja: '', plan: '', status: '',
    start: monthStartISO(), end: periodToday(), page: 1,   // opens on this month (2026-11-26)
  }, { blankable: ['start', 'end'], draft: ['q', 'pooja', 'plan', 'status', 'start', 'end'] })
  // The fields are a draft until Apply; the list, Download and Print all use the APPLIED filters (2026-12-10)
  const A = applied
  const [printHeading, setPrintHeading] = useState('')
  // What a Download / Print is about to take — for the pop-up, the file heading and the Audit Trail
  const exportFilters = () => [['Search', A.q], ['Pooja', A.pooja], ['Plan', A.plan], ['Status', A.status], ...colFilters(filters, sortColumns)]
  const [showPrintModal, setShowPrintModal] = useState(false)
  const [reloadTrigger, setReloadTrigger] = useState(0)
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')

  // Handle date change - DEF-006: Clear end date if new start is after current end
  const handleStartChange = (e) => {
    const newStart = e.target.value
    setStart(newStart)
    if (end && newStart > end) setEnd('')
  }
  const handleEndChange = (e) => {
    setEnd(e.target.value)
  }

  // State for all filtered records (for download/print when date filter applied)
  const [printData, setPrintData] = useState([])
  const [loadingAll, setLoadingAll] = useState(false)

  // Fetch ALL filtered records for download/print — always, not just the page on screen (it used to
  // export only the visible 20 rows when no date was picked). null = the fetch failed: nothing is exported.
  // Sorts by scheduled_date ascending (oldest first: 01-10, 02-10, 03-10...)
  const fetchAllFiltered = async () => {
    setLoadingAll(true)
    try {
      const sortDir = 'asc' // Always ascending for print (oldest first)
      const d = await PoojaHistoryAPI.list({ q: A.q, pooja: A.pooja, plan: A.plan, status: A.status, start: A.start, end: A.end, page: 1, size: 10000, col_filters: filtersToParam(filters), sort_by: 'scheduled_date', sort_dir: sortDir })
      const items = d.items || []
      // Sort by scheduled_date ascending (oldest first)
      items.sort((a, b) => {
        const dateA = a.scheduled_date || ''
        const dateB = b.scheduled_date || ''
        return dateA.localeCompare(dateB)
      })
      return items
    } catch (err) {
      toast(tr('Failed to fetch all records'), 'error')
      return null
    } finally {
      setLoadingAll(false)
    }
  }

  // Handle print button click - fetch all data first if filter applied
  const handlePrint = async () => {
    if (!displayRows.length) return
    const data = await fetchAllFiltered()
    if (!data) return
    const heading = await guardExport({ screen: 'Pooja History', format: 'Print', start: A.start, end: A.end, filters: exportFilters(), count: data.length, available: total, user })
    if (heading == null) return
    setPrintHeading(heading)
    setPrintData(data)
    setShowPrintModal(true)
  }

  // Download CSV export - fetches ALL filtered records when date filter is applied
  // Hides amounts for non-finance roles
  const downloadCSV = async () => {
    if (!displayRows.length) return

    const dataToExport = await fetchAllFiltered()
    if (!dataToExport?.length) return
    const heading = await guardExport({ screen: 'Pooja History', format: 'CSV', start: A.start, end: A.end, filters: exportFilters(), count: dataToExport.length, available: total, user })
    if (heading == null) return

    // Mobile only when an admin ticked "Include mobile numbers" (2026-12-10) — never for Counter Staff etc.
    const withMobile = includeMobile(user)
    const headers = ['Receipt No', 'Ticket No', 'Devotee', ...(withMobile ? ['Mobile'] : []), 'Pooja', 'Plan', 'Date',
      ...(canSeeAmounts ? ['Amount'] : []), 'Status']
    const csvRows = [`"${tr('Pooja History')} — ${heading.replace(/"/g, '""')}"`, '', headers.join(',')]
    for (const r of dataToExport) {
      const row = [
        r.receipt_no || r.booking_code,
        r.ticket_no || '',
        `"${(r.devotee_name || '').replace(/"/g, '""')}"`,
        ...(withMobile ? [r.mobile || ''] : []),
        `"${(r.pooja_name || '').replace(/"/g, '""')}"`,
        r.plan_name || '',
        r.scheduled_date || '',
        ...(canSeeAmounts ? [r.amount || 0] : []),
        r.completion || 'Ongoing',
      ]
      csvRows.push(row.join(','))
    }
    const blob = new Blob(['\uFEFF' + csvRows.join('\n')], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `Pooja_History_${A.start || 'all'}_to_${A.end || 'all'}.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  // Sortable table columns with filtering support
  const sortColumns = [
    { key: 'booking_code', label: 'Booking ID', type: 'text' },
    { key: 'devotee_name', label: 'Devotee Name', type: 'text' },
    { key: 'pooja_name', label: 'Pooja Name', type: 'text' },
    { key: 'plan_name', label: 'Plan', type: 'text', filterable: true, filterOptions: ['One-Time', 'Daily', 'Monthly', 'Life Long'] },
    { key: 'poojari_name', label: 'Poojari Name', type: 'text' },
    { key: 'scheduled_date', label: 'Pooja Date', type: 'date' },   // was "Performed On" — it is the pooja date (2026-12-08)
    { key: 'ticket_no', label: 'Ticket No.', type: 'text' },
    { key: 'completion', label: 'Status', type: 'text', filterable: true, filterOptions: ['Completed', 'Ongoing', 'Cancelled'] },
  ]
  const {
    filteredSortedRows,
    sorts, handleColumnClick, removeSort, clearSorts, getSortIndex, getSortDirection,
    filters, toggleFilterValue, clearFilter, clearAllFilters, getFilterValues,
  } = useFilterableSortableTable(rows, sortColumns, [], {}, { manualSort: true, manualFilter: true })

  // Sorting and column filters run on the server so they cover every record, not just the
  // visible page; changing either reloads from page 1. With no column chosen the date
  // column is used — oldest first when a date filter is applied, newest first otherwise.
  const [listTrigger, setListTrigger] = useState(0)
  const prevSortsRef = useRef(sorts)
  const prevFiltersRef = useRef(filters)
  useEffect(() => {
    const filtersChanged = prevFiltersRef.current !== filters
    if (prevSortsRef.current === sorts && !filtersChanged) return
    prevSortsRef.current = sorts
    prevFiltersRef.current = filters
    setPage(1)
    // A filter change also refreshes the export data; a sort change only reloads the list
    if (filtersChanged) setReloadTrigger((t) => t + 1)
    else setListTrigger((t) => t + 1)
  }, [sorts, filters]) // eslint-disable-line react-hooks/exhaustive-deps
  const displayRows = filteredSortedRows

  const load = useCallback(async () => {
    // A failed load shows an error with Retry (it used to be swallowed, leaving an empty / stale list)
    setLoading(true); setLoadErr('')
    try {
      const [d, s] = await Promise.all([
        PoojaHistoryAPI.list({ q: A.q, pooja: A.pooja, plan: A.plan, status: A.status, start: A.start, end: A.end, page, size: SIZE, sort_by: sorts[0]?.key || 'scheduled_date', sort_dir: sorts[0]?.direction || 'desc', col_filters: filtersToParam(filters) }),
        PoojaHistoryAPI.stats().catch(() => null),
      ])
      setRows(Array.isArray(d?.items) ? d.items : []); setTotal(d?.total ?? 0); if (s) setStats(s)
    } catch (ex) {
      setLoadErr(getErrorMessage(ex, LOAD_ERROR)); setRows([]); setTotal(0)
    } finally { setLoading(false) }
  }, [A.q, A.pooja, A.plan, A.status, A.start, A.end, page, sorts, filters])
  // Load on initial mount, page changes, applied filters (Apply / Clear / a link), or reload trigger
  useEffect(() => { load() }, [page, appliedKey, reloadTrigger, listTrigger]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { PoojasAPI.list().then((r) => setPoojas(r.items || [])).catch(() => toast(tr('Failed to load poojas'), 'error')) }, [])
  const planNames = [...new Set(poojas.flatMap((p) => (p.plans || []).map((pl) => pl.plan_name)))]

  // The details page's Back returns here with the same filters (2026-12-08)
  function open(id) { nav(`/admin/pooja-history/${id}`, { state: { back: location.search } }) }

  return (
    <div>
      {/* Subtitle row dropped (2026-12-08) */}
      <PageTitle title={tr("Pooja History")} actions={<>
        <PrintMobileToggle />
        <button onClick={downloadCSV} disabled={!displayRows.length} className="btn-outline !py-2 !px-3 text-sm disabled:!opacity-100" title={tr("Download CSV")}>
          <Download size={15} /> <T>Download</T>
        </button>
        <button onClick={handlePrint} disabled={!displayRows.length || loadingAll} className="btn-outline !py-2 !px-3 text-sm disabled:!opacity-100" title={tr("Print History")}>
          <Printer size={15} /> {loadingAll ? <T>Loading...</T> : <T>Print</T>}
        </button>
      </>} />

      {user?.role !== 'Counter Staff' && (
        <KpiGrid>
          <StatTile icon={Flame} color="#ea580c" bg="bg-orange-50" title={tr("Total Completed Poojas")}
            value={stats ? num(stats.total_completed) : '—'} sub={tr("All time completed poojas")} />
          <StatTile icon={CalendarCheck} color="#059669" bg="bg-emerald-50" title={tr("Completed This Month")}
            value={stats ? num(stats.completed_this_month) : '—'} sub={`${tr('Poojas completed in')} ${monthLabel()}`} />
          <StatTile icon={Users} color="#d97706" bg="bg-amber-50" title={tr("Devotees Served")}
            value={stats ? num(stats.devotees_served) : '—'} sub={tr("Unique devotees served")} />
          <StatTile icon={InfinityIcon} color="#7c3aed" bg="bg-violet-50" title={tr("Active Long-Term Poojas")}
            value={stats ? num(stats.active_long_term) : '—'} sub={tr("Life Long & Monthly poojas")} />
        </KpiGrid>
      )}

      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        {/* Compact toolbar like All bookings — one row, no field labels (2026-12-08) */}
        <FilterPanel active={[A.q, A.pooja, A.plan, A.status].filter(Boolean).length}>
        <div className="px-4 py-3 border-b border-gray-100 flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5" role="group" aria-label={tr('Pooja Date')}>
            <div className="w-[9.25rem]"><DateField value={start} onChange={handleStartChange} className="input !py-1.5" aria-label={tr('From')} placeholder={tr('From')} /></div>
            <span className="text-gray-400 text-sm">–</span>
            <div className="w-[9.25rem]"><DateField value={end} onChange={handleEndChange} min={start} className="input !py-1.5" aria-label={tr('To')} placeholder={tr('To')} /></div>
          </div>
          {/* 2026-12-11: two even rows below 1680px (dates + search; then pooja, plan, status with Apply / Clear)
              so Apply / Clear are never left alone on a line; one row on a wider screen */}
          <div className="relative w-full sm:w-auto sm:flex-1 sm:min-w-[12rem]"><Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" aria-hidden="true" />
            <input value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') apply({ page: 1 }) }}
              placeholder={tr("Devotee / Booking ID / Ticket No.")} title={tr("Devotee / Booking ID / Ticket No.")} aria-label={tr('Search')} className="input !py-1.5 !pl-9" /></div>
          <div className="basis-full h-0 min-[1680px]:hidden" aria-hidden="true" />
          <div className="w-[10rem]"><Select value={pooja} onChange={(e) => setPooja(e.target.value)} className="input !py-1.5" aria-label={tr('Pooja')}><option value="">{tr("All Poojas")}</option>{poojas.map((p) => <option key={p.id} value={p.name}>{tr(p.name)}</option>)}</Select></div>
          <div className="w-[8.5rem]"><Select value={plan} onChange={(e) => setPlan(e.target.value)} className="input !py-1.5" aria-label={tr('Plan')}><option value="">{tr("All Plans")}</option>{planNames.map((p) => <option key={p} value={p}>{tr(p)}</option>)}</Select></div>
          <div className="w-[8.5rem]"><Select value={status} onChange={(e) => setStatus(e.target.value)} className="input !py-1.5" aria-label={tr('Status')}><option value="">{tr("All Status")}</option><option value="Completed">{tr("Completed")}</option><option value="Ongoing">{tr("Ongoing")}</option><option value="Cancelled">{tr("Cancelled")}</option></Select></div>
          <div className="flex gap-2 shrink-0">
            <button onClick={() => apply({ page: 1 })} className="btn-maroon !py-1.5"><Search size={14} />{' '}<T>Apply</T></button>
            <button onClick={() => { setFilters({ q: '', pooja: '', plan: '', status: '', start: '', end: '', page: 1 }); clearSorts(); clearAllFilters() }} className="btn-outline !py-1.5"><RotateCcw size={14} />{' '}<T>Clear</T></button>
          </div>
        </div>
        </FilterPanel>

        <SortFilterPanel
          sorts={sorts}
          filters={filters}
          columns={sortColumns}
          onToggleSort={handleColumnClick}
          onRemoveSort={removeSort}
          onClearSorts={clearSorts}
          onClearFilter={clearFilter}
          onClearAllFilters={clearAllFilters}
        />
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
              {/* Ticket No. sits under the Booking ID (UI audit 2026-12-16, P-3: the table fits at 1280 / 1366); both still sort */}
              {sortColumns.map((col) => col.key === 'ticket_no' ? null : col.key === 'booking_code' ? (
                <StackedSortTh key={col.key}
                  parts={[col, sortColumns.find((c) => c.key === 'ticket_no')].map((c) => ({ ...c, label: tr(c.label) }))}
                  onSort={handleColumnClick} getSortIndex={getSortIndex} getSortDirection={getSortDirection} multiSort={sorts.length > 1} className="!px-2.5 xl:!px-4" />
              ) : (
                <SortableFilterableTh
                  key={col.key}
                  colKey={col.key}
                  label={tr(col.label)}
                  type={col.type}
                  filterable={col.filterable}
                  filterOptions={col.filterOptions}
                  onSort={handleColumnClick}
                  sortIndex={getSortIndex(col.key)}
                  sortDirection={getSortDirection(col.key)}
                  multiSort={sorts.length > 1}
                  filterValues={getFilterValues(col.key)}
                  onToggleFilter={toggleFilterValue}
                  onClearFilter={clearFilter}
                  className="!px-2.5 xl:!px-4"
                />
              ))}
              <th className="px-2.5 xl:px-4 py-3 font-semibold whitespace-nowrap">{tr('Actions')}</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100">
              {displayRows.map((b) => (
                <tr key={b.id} className="hover:bg-gray-50/60">
                  <td className="px-2.5 xl:px-4 py-3 font-mono text-[0.75rem] text-gray-500"><div>{b.booking_code}</div><div className="whitespace-nowrap text-gray-500 mt-0.5">{b.ticket_no || '—'}</div></td>
                  <td className="px-2.5 xl:px-4 py-3 font-semibold text-gray-800">{personName({ name: b.devotee_name, name_te: b.devotee_name_te }, lang)}</td>
                  <td className="px-2.5 xl:px-4 py-3 text-gray-700">{tr(b.pooja_name)}</td>
                  <td className="px-2.5 xl:px-4 py-3 whitespace-nowrap">{b.plan_name ? <Pill tone={PLAN_TONE[b.plan_name] || 'gray'}>{tr(b.plan_name)}</Pill> : <span className="text-gray-300">—</span>}</td>
                  <td className="px-2.5 xl:px-4 py-3 text-gray-600">{b.poojari_name ? personName({ name: b.poojari_name }, lang) : '—'}</td>
                  <td className="px-2.5 xl:px-4 py-3 whitespace-nowrap"><div className="text-gray-700 text-[0.8125rem]">{fmtDate(b.scheduled_date)}</div><div className="text-[0.6875rem] text-gray-400">{clock12(startOf(b.time_slot))}</div></td>
                  <td className="px-2.5 xl:px-4 py-3"><StatusPill completion={b.completion} /></td>
                  <td className="px-2.5 xl:px-4 py-3">
                    <button onClick={() => open(b.id)} title={tr("View details")} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-800 hover:text-maroon-700 hover:border-maroon-300"><Eye size={15} /></button>
                  </td>
                </tr>
              ))}
              {rows.length === 0 && <TableStates colSpan={8} loading={loading} error={loadErr} onRetry={load} empty={tr('No pooja records found.')} />}
            </tbody>
          </table>
        </div>
        <div className="px-5 py-3.5 border-t border-gray-100 flex items-center justify-between">
          <Pager page={page} size={SIZE} total={total} onPage={setPage} unit={tr("records")} />
        </div>
      </div>

      {/* Print History Modal */}
      {showPrintModal && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4 overflow-y-auto print-modal" onClick={() => setShowPrintModal(false)}>
          <div onClick={(e) => e.stopPropagation()} className="bg-white rounded-xl shadow-xl w-full max-w-4xl my-auto max-h-[90vh] overflow-hidden flex flex-col">
            {/* Header - hidden in print */}
            <div className="px-6 py-4 border-b border-gray-100 flex items-center justify-between no-print">
              <div>
                <h3 className="font-bold text-gray-900 text-lg"><T>Print Pooja History</T></h3>
                <p className="text-sm text-gray-500">{printHeading}</p>
              </div>
              <button onClick={() => setShowPrintModal(false)} className="text-gray-400 hover:text-maroon-700"><X size={20} /></button>
            </div>

            {/* Printable Content */}
            <div className="flex-1 overflow-y-auto p-6" id="print-history-area">
              {/* Temple Header */}
              <div className="text-center mb-6 print-header">
                <div className="flex items-center justify-center gap-3 mb-2">
                  <img src="/images/temple-logo.png" alt={tr("Shri Shirdi Sai Prem Samaj")} className="w-12 h-12 rounded-full object-cover" onError={(e) => e.target.style.display = 'none'} />
                  <div>
                    <TempleHeading as="h1" nameClass="font-serif text-xl font-bold text-maroon-800" placeClass="text-sm text-gray-600" />
                  </div>
                </div>
                <h2 className="text-lg font-semibold text-gray-800 mt-4"><T>Pooja History Report</T></h2>
                {/* What this printout covers — period, filters, records, who printed it (2026-11-26) */}
                <p className="text-sm text-gray-600">{printHeading}</p>
              </div>

              {/* Summary Stats */}
              <div className={`grid ${canSeeAmounts ? 'grid-cols-4' : 'grid-cols-3'} gap-4 mb-6 print-stats`}>
                <div className="bg-gray-50 rounded-lg p-3 text-center">
                  <div className="text-2xl font-bold text-gray-800">{printData.length}</div>
                  <div className="text-xs text-gray-500"><T>Total Records</T></div>
                </div>
                <div className="bg-emerald-50 rounded-lg p-3 text-center">
                  <div className="text-2xl font-bold text-emerald-700">{printData.filter(r => r.completion === 'Completed').length}</div>
                  <div className="text-xs text-emerald-600"><T>Completed</T></div>
                </div>
                <div className="bg-amber-50 rounded-lg p-3 text-center">
                  <div className="text-2xl font-bold text-amber-700">{printData.filter(r => r.completion === 'Ongoing').length}</div>
                  <div className="text-xs text-amber-600"><T>Ongoing</T></div>
                </div>
                {canSeeAmounts && (
                  <div className="bg-blue-50 rounded-lg p-3 text-center">
                    <div className="text-2xl font-bold text-blue-700">₹{printData.reduce((s, r) => s + (r.amount || 0), 0).toLocaleString('en-IN')}</div>
                    <div className="text-xs text-blue-600"><T>Total Amount</T></div>
                  </div>
                )}
              </div>

              {/* Table */}
              <table className="w-full text-sm border border-gray-200 print-table">
                <thead>
                  <tr className="bg-gray-100 text-left text-xs uppercase text-gray-700">
                    <th className="px-3 py-2 border-b font-semibold">{tr('Receipt')}</th>
                    <th className="px-3 py-2 border-b font-semibold">{tr('Devotee')}</th>
                    <th className="px-3 py-2 border-b font-semibold">{tr('Pooja')}</th>
                    <th className="px-3 py-2 border-b font-semibold">{tr('Plan')}</th>
                    <th className="px-3 py-2 border-b font-semibold">{tr('Date')}</th>
                    {canSeeAmounts && <th className="px-3 py-2 border-b font-semibold text-right">{tr('Amount')}</th>}
                    <th className="px-3 py-2 border-b font-semibold">{tr('Status')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {printData.map((r) => (
                    <tr key={r.id} className="hover:bg-gray-50">
                      <td className="px-3 py-2 font-mono text-xs text-gray-600">{r.receipt_no || r.booking_code}</td>
                      <td className="px-3 py-2 text-gray-800">{personName({ name: r.devotee_name }, lang)}</td>
                      <td className="px-3 py-2 text-gray-700">{tr(r.pooja_name)}</td>
                      <td className="px-3 py-2 text-gray-600">{r.plan_name ? tr(r.plan_name) : '—'}</td>
                      <td className="px-3 py-2 text-gray-700 whitespace-nowrap">{fmtDate(r.scheduled_date)}</td>
                      {canSeeAmounts && <td className="px-3 py-2 text-gray-800 font-semibold text-right">₹{(r.amount || 0).toLocaleString('en-IN')}</td>}
                      <td className="px-3 py-2">
                        <span className={`text-xs font-medium ${r.completion === 'Completed' ? 'text-emerald-700' : r.completion === 'Cancelled' ? 'text-red-600' : 'text-amber-600'}`}>
                          {tr(r.completion)}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
                {canSeeAmounts && (
                  <tfoot>
                    <tr className="bg-gray-50 font-semibold">
                      <td colSpan={5} className="px-3 py-2 text-right text-gray-700"><T>Total</T>:</td>
                      <td className="px-3 py-2 text-right text-maroon-700">₹{printData.reduce((s, r) => s + (r.amount || 0), 0).toLocaleString('en-IN')}</td>
                      <td></td>
                    </tr>
                  </tfoot>
                )}
              </table>

              {/* Footer */}
              <div className="mt-6 pt-4 border-t border-gray-200 text-center text-xs text-gray-500 print-footer">
                <p><T>Generated on</T>: {stamp(new Date().toLocaleString('en-GB', { timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: true }))}</p>
                <p className="mt-1"><TempleTitle /> · {tr('Pooja History Report')}</p>
              </div>
            </div>

            {/* Actions - hidden in print */}
            <div className="px-6 py-4 border-t border-gray-100 flex justify-end gap-3 no-print">
              <button onClick={() => setShowPrintModal(false)} className="btn-outline"><T>Close</T></button>
              <button onClick={() => window.print()} className="btn-maroon"><Printer size={15} /> <T>Print Report</T></button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
