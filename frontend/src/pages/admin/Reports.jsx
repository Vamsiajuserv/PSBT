import React, { useEffect, useMemo, useState } from 'react'
import {
  Search, RotateCcw, FileText, FileSpreadsheet, Flame, HandCoins,
  Wallet, FileBarChart, CalendarCheck, CalendarDays,
  ArrowUp, ArrowDown, Boxes, Droplets, Warehouse, ChevronDown,
} from 'lucide-react'
import { toast } from '../../components/common/Dialog.jsx'
import { PageTitle, FilterField, num } from '../../components/admin/ui.jsx'
import { LOAD_ERROR } from '../../components/common/states.jsx'
import { ReportsAPI, getErrorMessage } from '../../api/client.js'
import { exportReportToExcel } from '../../lib/excel.js'
import { exportReportToPdf } from '../../lib/pdf.js'
import { DateField, Select } from '../../components/common/Field.jsx'
import { T, tr } from '../../i18n/LanguageContext.jsx'
import { reportText } from '../../lib/reportText.js'
import { useFilterParams } from '../../hooks/useUrlState.js'
import { useAuth } from '../../auth/AuthContext.jsx'
import { guardExport } from '../../lib/exportGuard.js'
import { includeMobile, usePrintMobile, PrintMobileToggle } from '../../components/admin/PrintMobile.jsx'

// Calendar dates in the temple's time zone (IST). toISOString() is UTC, which
// before 5:30 AM IST is still yesterday — and shifts local month-ends back a day.
const ymd = (d) => d.toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })   // YYYY-MM-DD
const today = () => ymd(new Date())
const firstOfMonth = () => today().slice(0, 8) + '01'
// Week runs Monday → today.
const thisWeekStart = () => {
  const [y, m, d] = today().split('-').map(Number)
  const dt = new Date(Date.UTC(y, m - 1, d))
  dt.setUTCDate(d - ((dt.getUTCDay() + 6) % 7))
  return dt.toISOString().slice(0, 10)
}
const lastMonthRange = () => {
  const [y, m] = today().split('-').map(Number)
  const py = m === 1 ? y - 1 : y, pm = m === 1 ? 12 : m - 1
  const lastDay = new Date(Date.UTC(py, pm, 0)).getUTCDate()
  const mm = String(pm).padStart(2, '0')
  return [`${py}-${mm}-01`, `${py}-${mm}-${String(lastDay).padStart(2, '0')}`]
}
// Dates, IDs and receipt numbers stay on one line — wide registers wrapped "15 Oct 2026" over three (2026-12-12)
const NOWRAP = new Set(['date', 'tag', 'code', 'receipt_no', 'receipt', 'ref', 'return_by', 'returned_on', 'best_before', 'ticket', 'booking_code', 'unit'])
// Long text gets room to read — the stock reports' "Batch taken" wrapped one word per line (2026-12-12)
const WIDE = new Set(['batch', 'reason', 'notes'])
const money2 = (n) => Number(n || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

// 4 consolidated categories — icons for the list's group headings
const CAT_ICON = {
  pooja: { icon: Flame, color: '#8a1c1c', bg: 'bg-maroon-50', desc: tr('Bookings, schedules, poojari performance') },
  donation: { icon: HandCoins, color: '#059669', bg: 'bg-emerald-50', desc: tr('Donations, annadanam, 80G certificates') },
  collection: { icon: Wallet, color: '#d97706', bg: 'bg-amber-50', desc: tr('Hundi, auction, other sales') },
  general: { icon: FileBarChart, color: '#2563eb', bg: 'bg-blue-50', desc: tr('Consolidated summaries, trends') },
  // Stock reports (2026-12-12): a group on this screen, and the two groups of Stores → Stock Reports
  stores: { icon: Warehouse, color: '#7c3aed', bg: 'bg-violet-50', desc: tr('Stock in, out and left') },
  tagged: { icon: Boxes, color: '#8a1c1c', bg: 'bg-maroon-50', desc: tr('General Stock') },   // the menu's names (2026-12-10)
  consumables: { icon: Droplets, color: '#059669', bg: 'bg-emerald-50', desc: tr('Consumable Stock') },
}

export default function Reports() {
  return <ReportsView api={ReportsAPI} title={tr('Reports')} subtitle={tr('Generate, view and export reports for all temple activities.')} />
}

// The Reports screen, reusable (2026-12-12): Stores → Stock Reports is the same screen with its own
// catalog / generate API, the Stores tabs in the title row and optional filters (item type, location,
// source) — `filters`: [{ key, param, all, options: [{ value, label }] }]; the catalog's `filters`
// map says which of them each report uses (the others are hidden for it).
// amountRoles: who sees the ₹ columns (the Stock Report has always shown values to the Store Manager).
export function ReportsView({ api, title, subtitle, middle, help, filters = [], amountRoles = ['Admin', 'Administrator', 'Committee', 'Accountant'] }) {
  const { user } = useAuth()
  const canSeeAmounts = amountRoles.includes(user?.role)
  const [cats, setCats] = useState([])
  const [appliesTo, setAppliesTo] = useState({})
  // filters - persisted in URL for state preservation across navigation
  const {
    start, setStart, end, setEnd, category, setCategory, report, setReport, rq, setRq, f1, setF1, f2, setF2, f3, setF3, f4, setF4,
  } = useFilterParams({
    start: firstOfMonth(), end: today(), category: '', report: '', rq: '',   // opens on this month (2026-11-26)
    f1: '', f2: '', f3: '', f4: '',                                          // the optional filters, in order
  }, { blankable: ['start', 'end'] })
  const fVals = [f1, f2, f3, f4], fSet = [setF1, setF2, setF3, setF4]
  // the filters the chosen report uses, with their values
  const shownFilters = filters.map((f, i) => ({ ...f, value: fVals[i], set: fSet[i] }))
    .filter((f) => (appliesTo[report] || []).includes(f.key))
  const filterParams = () => Object.fromEntries(shownFilters.filter((f) => f.value).map((f) => [f.param, f.value]))
  const [result, setResult] = useState(null)
  // What the report on screen was generated for — Download describes THIS, not dates typed since (2026-12-10)
  const [gen, setGen] = useState(null)
  // Mobile column: on screen as before; in Excel / PDF / print only when an admin ticked "Include mobile numbers"
  const [mobileOn] = usePrintMobile()
  const noPrint = (c) => (c.key === 'mobile' && !mobileOn ? ' print:hidden' : '')
  const [loading, setLoading] = useState(false)
  const [loadErr, setLoadErr] = useState('')
  const [sorts, setSorts] = useState([]) // [{key, direction: 'asc'|'desc'}]
  const [sortDropdown, setSortDropdown] = useState(null) // column key for open dropdown

  // ── Sorting helpers ──
  const applySort = (colKey, direction) => {
    setSorts([{ key: colKey, direction }])
    setSortDropdown(null)
  }

  const getSortDirection = (colKey) => sorts.find((s) => s.key === colKey)?.direction

  // Smart sorting based on column type. Only real date formats are treated as dates —
  // Date.parse is far too lenient (it reads "RCPT-1952" or "70.7%" as dates).
  const parseValue = (val, colType) => {
    if (val == null || val === '' || val === '—' || val === '-') return null
    if (colType === 'money' || colType === 'num' || colType === 'number') {
      const n = typeof val === 'string' ? parseFloat(val.replace(/[₹,\s]/g, '')) : val
      return isNaN(n) ? null : n
    }
    const str = String(val).trim()
    if (/^-?\d+(\.\d+)?%$/.test(str)) return parseFloat(str)          // percentages
    const dateMatch = str.match(/^(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})/)    // "06 Oct 2026"
    if (dateMatch) {
      const months = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, sept: 8, oct: 9, nov: 10, dec: 11 }
      const m = months[dateMatch[2].toLowerCase().slice(0, 3)]
      if (m !== undefined) {
        // Keep the time when present ("06 Oct 2026 04:43 PM") so same-day rows order by time
        const t = str.slice(dateMatch[0].length).match(/(\d{1,2}):(\d{2})\s*([AaPp][Mm])?/)
        let h = t ? Number(t[1]) : 0
        if (t?.[3]) h = (h % 12) + (/p/i.test(t[3]) ? 12 : 0)
        return new Date(dateMatch[3], m, dateMatch[1], h, t ? Number(t[2]) : 0).getTime()
      }
    }
    if (/^\d{4}-\d{2}-\d{2}/.test(str)) {                                // ISO dates
      const d = Date.parse(str)
      if (!isNaN(d)) return d
    }
    return str.toLowerCase()
  }

  const sortedRows = useMemo(() => {
    if (!result?.rows || sorts.length === 0) return result?.rows || []
    const colMap = Object.fromEntries((result.columns || []).map((c) => [c.key, c.type]))
    return [...result.rows].sort((a, b) => {
      for (const { key, direction } of sorts) {
        const colType = colMap[key] || 'text'
        const aVal = parseValue(a[key], colType)
        const bVal = parseValue(b[key], colType)
        // Handle nulls
        if (aVal === null && bVal === null) continue
        if (aVal === null) return direction === 'asc' ? 1 : -1
        if (bVal === null) return direction === 'asc' ? -1 : 1
        // Compare
        let cmp = 0
        if (typeof aVal === 'number' && typeof bVal === 'number') {
          cmp = aVal - bVal
        } else if (typeof aVal !== typeof bVal) {
          cmp = typeof aVal === 'number' ? -1 : 1   // numbers / dates before text (e.g. dates before "Lifetime")
        } else {
          cmp = String(aVal).localeCompare(String(bVal))
        }
        if (cmp !== 0) return direction === 'asc' ? cmp : -cmp
      }
      return 0
    })
  }, [result?.rows, result?.columns, sorts])

  useEffect(() => {
    api.catalog().then((r) => {
      setCats(r.categories); setAppliesTo(r.filters || {})
      // Keep a category/report already in the URL (refresh, back navigation);
      // fall back to the first category only when it is missing or unknown.
      const cat = r.categories.find((c) => c.key === category) || r.categories[0]
      setCategory(cat.key)
      setReport(cat.reports.includes(report) ? report : cat.reports[0])
    }).catch((ex) => setLoadErr(getErrorMessage(ex, tr("Couldn't load reports — check your connection and retry."))))
  }, []) // eslint-disable-line react-hooks/exhaustive-deps -- once, with the URL selection at mount

  // Every report, grouped by category; a search looks across all of them (2026-12-08)
  // below 1024 px the reports list is a picker that opens on tap (UI audit 2026-12-16, P-2); from 1024 px it is always open
  const [pickerOpen, setPickerOpen] = useState(false)
  const reportGroup = cats.find((c) => c.key === category && c.reports.includes(report)) || cats.find((c) => c.reports.includes(report))

  const groupedList = useMemo(() => {
    const q = rq.trim().toLowerCase()
    return cats.map((c) => ({ key: c.key, label: c.label, reports: q ? c.reports.filter((r) => r.toLowerCase().includes(q)) : c.reports }))
      .filter((g) => g.reports.length)
  }, [cats, rq])

  async function generate(rep = report, s = start, e = end) {
    if (!rep) { setLoadErr(tr('Please select a report.')); return }
    setLoading(true); setLoadErr(''); setResult(null)
    try {
      const out = await api.generate({ report: rep, start: s, end: e, ...filterParams() })
      if (!out || !out.columns) {
        setLoadErr(tr('Invalid response from server.'))
      } else {
        setResult(out); setGen({ report: rep, start: s, end: e }); setLoadErr('')
        setSorts([]) // No default sort
      }
    } catch (ex) {
      toast(tr('Report generation failed'), 'error')
      setLoadErr(getErrorMessage(ex, LOAD_ERROR))
    } finally { setLoading(false) }
  }

  function setToday() { const t = today(); setStart(t); setEnd(t) }
  useEffect(() => { if (report) generate(report, start, end) }, [report, f1, f2, f3, f4]) // eslint-disable-line

  function pickReport(name, cat) {
    setCategory(cat); setReport(name); setSorts([])
    // phone / tablet: the list folds back into the "Report" picker, so the chosen report is right below it
    // (UI audit 2026-12-16, P-2; it used to scroll past the whole list — QA 2026-12-13, 7-27)
    setPickerOpen(false)
  }
  function reset() { setStart(firstOfMonth()); setEnd(today()); setRq(''); setSorts([]); fSet.forEach((f) => f('')); if (cats[0]) { setCategory(cats[0].key); setReport(cats[0].reports[0]) } }

  const [exporting, setExporting] = useState(false)
  // Download first says what is taken (report, period, records); the file heading repeats it with who
  // took it; the Audit Trail records it (client, 2026-11-26)
  async function withHeading(format) {
    const g = gen || {}
    const heading = await guardExport({ screen: g.report || report || 'Report', format,   // English name: the Audit Trail accepts known screens only (7-19); the pop-up translates it
      // blank From / To: the server used its default period (1st of the month → today) — say that, not "all dates" (QA 2026-12-13, 7-9)
      start: result?.range?.start || g.start || '', end: result?.range?.end || g.end || '', count: result?.rows?.length || 0, user })
    if (heading == null) return null
    const columns = includeMobile(user) ? result.columns : (result.columns || []).filter((c) => c.key !== 'mobile')
    const fText = shownFilters.filter((f) => f.value).map((f) => f.options.find((o) => String(o.value) === f.value)?.label).filter(Boolean).join(' · ')
    return { ...result, columns, subtitle: [result.subtitle, fText, heading].filter(Boolean).join(' · ') }
  }
  async function exportExcel() {
    if (!result?.rows?.length || exporting) return
    const doc = await withHeading('Excel')
    if (!doc) return
    setExporting(true)
    try { await exportReportToExcel(doc) } finally { setExporting(false) }
  }
  async function exportPdf() {
    if (!result?.rows?.length) return
    const doc = await withHeading('PDF')
    if (doc) exportReportToPdf(doc)
  }

  // Text cells read in the active language (see lib/reportText.js).
  const cell = (col, row, isTotal) => {
    if (isTotal && row?.[col.key] === 'Total') return tr('Total')
    const v = row[col.key]
    if (col.type === 'money') return canSeeAmounts ? ((isTotal ? '₹ ' : '') + money2(v)) : '—'
    if (col.type === 'text') return reportText(col, v)
    if (col.type === 'num') return v === '' || v == null ? '' : num(v)
    return v
  }

  return (
    <div>
      {/* (2026-12-08) One way to pick a report — the grouped list on the left. The category tiles and the
          Category / Report Name dropdowns repeated it and were removed; dates + Generate sit in a bar under the title. */}
      <PageTitle title={title} subtitle={subtitle} middle={middle} help={help} />
      {/* Period bar (2026-12-11): quick presets · From – To · Reset / Generate in one tidy row under the title
          (they sat scattered at the right of the title on two uneven lines) */}
      <div className="mb-5 bg-white rounded-xl border border-gray-100 shadow-sm px-4 py-3 flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <button onClick={setToday} className="h-8 px-2.5 rounded-md border border-gray-200 bg-white text-[0.75rem] font-medium text-gray-600 hover:bg-maroon-50 hover:text-maroon-700 hover:border-maroon-200 transition-colors"><T>Today</T></button>
          <button onClick={() => { setStart(thisWeekStart()); setEnd(today()) }} className="h-8 px-2.5 rounded-md border border-gray-200 bg-white text-[0.75rem] font-medium text-gray-600 hover:bg-maroon-50 hover:text-maroon-700 hover:border-maroon-200 transition-colors"><T>This Week</T></button>
          <button onClick={() => { setStart(firstOfMonth()); setEnd(today()) }} className="h-8 px-2.5 rounded-md border border-gray-200 bg-white text-[0.75rem] font-medium text-gray-600 hover:bg-maroon-50 hover:text-maroon-700 hover:border-maroon-200 transition-colors"><T>This Month</T></button>
          <button onClick={() => { const [a, b] = lastMonthRange(); setStart(a); setEnd(b) }} className="h-8 px-2.5 rounded-md border border-gray-200 bg-white text-[0.75rem] font-medium text-gray-600 hover:bg-maroon-50 hover:text-maroon-700 hover:border-maroon-200 transition-colors"><T>Last Month</T></button>
          <button onClick={() => { setStart(today().slice(0, 4) + '-01-01'); setEnd(today()) }} className="h-8 px-2.5 rounded-md border border-gray-200 bg-white text-[0.75rem] font-medium text-gray-600 hover:bg-maroon-50 hover:text-maroon-700 hover:border-maroon-200 transition-colors"><T>This Year</T></button>
        </div>
        <div className="flex flex-wrap items-center gap-2 xl:ml-auto">
          <label className="inline-flex items-center gap-2 text-[0.75rem] text-gray-500"><T>From</T>
            <span className="w-[9.5rem]"><DateField value={start} onChange={(e) => { setStart(e.target.value); if (end && e.target.value > end) setEnd('') }} className="input !py-1.5" /></span></label>
          <label className="inline-flex items-center gap-2 text-[0.75rem] text-gray-500"><T>To</T>
            <span className="w-[9.5rem]"><DateField value={end} onChange={(e) => setEnd(e.target.value)} min={start} className="input !py-1.5" /></span></label>
          <div className="flex items-center gap-2 shrink-0">
            <button onClick={reset} className="btn-outline !py-2 !px-3 !text-[0.8125rem]"><RotateCcw size={14} />{' '}<T>Reset</T></button>
            <button onClick={() => generate(report, start, end)} className="btn-maroon !py-2 !px-3 !text-[0.8125rem]"><Search size={14} />{' '}<T>Generate</T></button>
          </div>
        </div>
        {/* The filters this report uses (Stock Reports): a change regenerates at once. Each box has its label
            above it, like the registers' filter bars (2026-12-12) */}
        {shownFilters.length > 0 && (
          <div className="w-full flex flex-wrap items-end gap-3 pt-2 border-t border-gray-100">
            {shownFilters.map((f) => (
              <FilterField key={f.key} label={f.label || f.all} className="w-full sm:w-auto sm:min-w-[10rem] sm:max-w-[13rem]">
                <Select className="input !py-1.5 text-[0.8125rem]" value={f.value} onChange={(e) => f.set(e.target.value)} aria-label={f.label ? tr(f.label) : f.all}>
                  <option value="">{f.all}</option>
                  {f.options.map((o) => <option key={o.value} value={String(o.value)}>{o.label}</option>)}
                </Select>
              </FilterField>))}
            {shownFilters.some((f) => f.value) && (
              <button type="button" onClick={() => shownFilters.forEach((f) => f.set(''))} className="text-[0.8125rem] font-semibold text-maroon-700 hover:underline px-1 pb-2"><T>Clear filters</T></button>)}
          </div>)}
      </div>

      {/* Reports list (every report, grouped by category) + result */}
      <div className="grid grid-cols-1 lg:grid-cols-[300px_1fr] gap-5">
        <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-4 lg:sticky lg:top-4 lg:self-start lg:max-h-[calc(100vh-120px)] lg:overflow-y-auto scrollbar-thin">
          <div className="font-serif text-lg font-bold text-maroon-800 mb-3 max-lg:hidden"><T>Reports List</T></div>
          {/* phone / tablet: the chosen report, tap to change — opens the same grouped list with its search */}
          <button type="button" onClick={() => setPickerOpen((o) => !o)} aria-expanded={pickerOpen} aria-controls="reports-list"
            className="lg:hidden w-full flex items-center gap-3 text-left rounded-lg border border-gold-300 bg-gold-50/40 px-3 py-2.5 hover:bg-gold-50">
            {(() => { const cfg = CAT_ICON[reportGroup?.key] || CAT_ICON.pooja; const Icon = cfg.icon; return <Icon size={18} style={{ color: cfg.color }} className="shrink-0" /> })()}
            <span className="min-w-0 flex-1">
              <span className="block text-[0.75rem] font-semibold uppercase tracking-wide text-gray-500">{tr('Report')}{reportGroup ? ` · ${tr(reportGroup.label)}` : ''}</span>
              <span className="block font-semibold text-maroon-800 text-[0.9375rem] leading-snug">{report ? tr(report) : tr('Select a report')}</span>
            </span>
            <span className="shrink-0 inline-flex items-center gap-1 text-[0.8125rem] font-semibold text-maroon-700">{pickerOpen ? tr('Close') : tr('Change')}<ChevronDown size={16} className={`transition-transform ${pickerOpen ? 'rotate-180' : ''}`} /></span>
          </button>
          <div id="reports-list" className={pickerOpen ? 'max-lg:mt-3' : 'max-lg:hidden'}>
          <div className="relative mb-3"><Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
            <input value={rq} onChange={(e) => setRq(e.target.value)} placeholder={tr("Search reports…")} className="input !pl-9" /></div>
          <div className="space-y-3">
            {groupedList.map((g) => {
              const cfg = CAT_ICON[g.key] || CAT_ICON.pooja; const Icon = cfg.icon
              return (
                <div key={g.key}>
                  <div className="flex items-center gap-2 px-1 mb-1 text-[0.75rem] font-bold uppercase tracking-wide text-gray-500">
                    <Icon size={14} style={{ color: cfg.color }} /> {tr(g.label)}
                  </div>
                  <div className="space-y-0.5">
                    {g.reports.map((name) => (
                      <button key={name} onClick={() => pickReport(name, g.key)}
                        className={`w-full text-left px-3 py-2 rounded-lg text-[0.8125rem] transition-colors ${report === name ? 'bg-maroon-50 text-maroon-700 font-semibold' : 'text-gray-600 hover:bg-gray-50'}`}>
                        {tr(name)}
                      </button>
                    ))}
                  </div>
                </div>
              )
            })}
          </div>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden" id="print-area">
          <div className="px-5 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-gray-100">
            <div className="min-w-0">
              <h3 className="font-serif text-lg font-bold text-maroon-800">{result?.title ? tr(result.title) : tr('Select a report')}</h3>
              {result?.subtitle && <p className="text-[0.8125rem] text-gray-500 mt-0.5">{tr(result.subtitle)}</p>}
            </div>
            <div className="flex flex-wrap items-center gap-2 no-print shrink-0">
              {result?.columns?.some((c) => c.key === 'mobile') && <PrintMobileToggle />}
              <button onClick={exportPdf} disabled={!result?.rows?.length} className="btn-outline !py-2 whitespace-nowrap text-red-600 border-red-200 disabled:opacity-60"><FileText size={15} />{' '}<T>Export PDF</T></button>
              <button onClick={exportExcel} disabled={!result?.rows?.length || exporting} className="btn-outline !py-2 whitespace-nowrap text-emerald-700 border-emerald-200 disabled:opacity-60"><FileSpreadsheet size={15} /> {exporting ? tr('Exporting…') : tr('Export Excel')}</button>
            </div>
          </div>
          {/* Click outside to close dropdown */}
          {sortDropdown && <div className="fixed inset-0 z-10" onClick={() => setSortDropdown(null)} />}
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
                {(result?.columns || []).map((c) => {
                  const sortDir = getSortDirection(c.key)
                  const isSorted = !!sortDir
                  const isDropdownOpen = sortDropdown === c.key
                  return (
                    <th key={c.key} className={`relative px-5 py-3 font-semibold whitespace-nowrap ${c.type !== 'text' ? 'text-right' : ''}${noPrint(c)}`}>
                      <button
                        onClick={() => setSortDropdown(isDropdownOpen ? null : c.key)}
                        className={`inline-flex items-center gap-1 cursor-pointer select-none hover:text-maroon-700 transition-colors ${isSorted ? 'text-maroon-700' : ''}`}
                      >
                        {tr(c.label)}
                        {isSorted && (
                          <span className="text-maroon-600">
                            {sortDir === 'desc' ? <ArrowDown size={12} /> : <ArrowUp size={12} />}
                          </span>
                        )}
                      </button>
                      {/* Sort Dropdown */}
                      {isDropdownOpen && (
                        <div className={`absolute top-full mt-1 z-20 bg-white rounded-lg shadow-lg border border-gray-200 py-1 min-w-[140px] ${c.type !== 'text' ? 'right-0' : 'left-0'}`}>
                          <button
                            onClick={() => applySort(c.key, 'asc')}
                            className={`w-full text-left px-3 py-2 text-[0.8125rem] flex items-center gap-2 transition-colors ${sortDir === 'asc' ? 'bg-maroon-50 text-maroon-700 font-medium' : 'text-gray-700 hover:bg-gray-50'}`}
                          >
                            <ArrowUp size={14} />
                            <span>A → Z</span>
                          </button>
                          <button
                            onClick={() => applySort(c.key, 'desc')}
                            className={`w-full text-left px-3 py-2 text-[0.8125rem] flex items-center gap-2 transition-colors ${sortDir === 'desc' ? 'bg-maroon-50 text-maroon-700 font-medium' : 'text-gray-700 hover:bg-gray-50'}`}
                          >
                            <ArrowDown size={14} />
                            <span>Z → A</span>
                          </button>
                        </div>
                      )}
                    </th>
                  )
                })}
              </tr></thead>
              <tbody className="divide-y divide-gray-100">
                {loading && <tr><td colSpan={(result?.columns?.length) || 1} className="px-5 py-12 text-center text-gray-600 text-sm"><T>Loading…</T></td></tr>}
                {!loading && loadErr && (
                  <tr><td colSpan={(result?.columns?.length) || 1} className="px-5 py-12 text-center">
                    <div className="text-sm text-red-600 mb-3">{tr(loadErr)}</div>
                    <button onClick={() => generate(report, start, end)} className="btn-outline !py-1.5 mx-auto"><Search size={14} />{' '}<T>Retry</T></button>
                  </td></tr>
                )}
                {!loading && !loadErr && result?.columns?.length > 0 && sortedRows.map((row, i) => (
                  <tr key={i} className="hover:bg-gray-50/60">
                    {result.columns.map((c) => <td key={c.key} className={`px-5 py-3 ${NOWRAP.has(c.key) || c.type === 'money' ? 'whitespace-nowrap ' : WIDE.has(c.key) ? 'min-w-[15rem] ' : ''}${c.type !== 'text' ? 'text-right tabular-nums text-gray-700' : 'text-gray-700'} ${c.key === result.columns[0].key ? 'font-medium text-gray-800' : ''}${noPrint(c)}`}>{cell(c, row)}</td>)}
                  </tr>
                ))}
                {/* no Total row over an empty report (QA 2026-12-13, 7-20) */}
                {!loading && !loadErr && result?.columns?.length > 0 && result?.total && sortedRows.length > 0 && (
                  <tr className="bg-amber-50/60 font-bold text-gray-800">
                    {result.columns.map((c) => <td key={c.key} className={`px-5 py-3 ${c.type !== 'text' ? 'text-right tabular-nums whitespace-nowrap' : ''}${noPrint(c)}`}>{cell(c, result.total, true)}</td>)}
                  </tr>
                )}
                {!loading && !loadErr && result && sortedRows.length === 0 && <tr><td colSpan={result.columns?.length || 1} className="px-5 py-12 text-center text-gray-600"><T>No records for the selected period.</T></td></tr>}
                {!loading && !loadErr && !result && <tr><td className="px-5 py-12 text-center text-gray-600"><T>Choose a report and click Generate.</T></td></tr>}
              </tbody>
            </table>
          </div>
          {result?.rows && sortedRows.length > 0 && <div className="px-5 py-3.5 border-t border-gray-100 text-[0.8125rem] text-gray-500">{tr('Showing')} 1 {tr('to')} {sortedRows.length} {tr('of')} {sortedRows.length} {tr('records')}</div>}
        </div>
      </div>
    </div>
  )
}
