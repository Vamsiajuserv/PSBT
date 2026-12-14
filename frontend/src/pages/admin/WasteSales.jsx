import React, { useEffect, useState, useCallback, useMemo, useRef } from 'react'
import {
  Plus, X, Eye, Printer, Search, Minus, Check, User, RotateCcw,
  IndianRupee, CalendarDays, ShoppingCart, FileText, Calculator,
  CheckCircle, XCircle, Clock, Ban,
} from 'lucide-react'
import { toast, promptDialog } from '../../components/common/Dialog.jsx'
import { useFilterableSortableTable, SortFilterPanel, SortableFilterableTh, filtersToParam } from '../../components/common/SortableTable.jsx'
import { PageTitle, StatTile, KpiGrid, Pager, inr, num, fmtDate, FilterPanel } from '../../components/admin/ui.jsx'
import { Receipt, amountInWords } from '../../components/common/Receipt.jsx'
import { te } from '../../lib/telugu.js'
import { WasteAPI, VendorsAPI, CommitteeAPI, DevoteesAPI, WasteMaterialsAPI, SettingsAPI, getErrorMessage } from '../../api/client.js'
import { addDaysISO } from '../../lib/planTerms.js'
import { useAuth } from '../../auth/AuthContext.jsx'
import { TableStates } from '../../components/common/states.jsx'
import ExportButtons from '../../components/common/ExportButtons.jsx'
import { colFilters } from '../../lib/exportGuard.js'
import { monthStartISO, todayISO as periodToday } from '../../lib/period.js'
import { nowLocalIST, todayIST } from '../../lib/slots.js'
import ResetButton from '../../components/common/ResetButton.jsx'
import CommitteeMemberSelect, { ApproverNote, canApprove } from '../../components/admin/CommitteeMemberSelect.jsx'
import usePickList from '../../hooks/usePickList.js'
import { Select, DateField, DateTimeField, NumberField, CountryCodeSelect, getCountryDigits, Combobox } from '../../components/common/Field.jsx'
import { T, tr, trLocal, clock12, personName, useLang, getLang, staffName } from '../../i18n/LanguageContext.jsx'
import { sanitizeName, sanitizePhone, validateName, validatePhone } from '../../lib/validation.js'
import { PrintMobileToggle, usePrintMobile } from '../../components/admin/PrintMobile.jsx'
import { useFilterParams } from '../../hooks/useUrlState.js'
import { useFocusRow } from '../../hooks/useFocusRow.js'

// Fallback only — the material list comes from the Waste Material Master.
const DEFAULT_MATERIALS = ['Coconut Shells', 'Flowers', 'Banana Leaves', 'Cardboard', 'Plastic', 'Waste Oil', 'Metal Scrap', 'Old Cloth', 'Waste Papers']
const UNITS = ['Kilogram (kg)', 'Tonne', 'Piece', 'Bundle']
// The temple's clock (IST), whatever time zone the browser is set to (2026-12-10)
const nowLocal = () => nowLocalIST()
// Parse datetime as UTC (server returns naive ISO without 'Z')
const parseUTC = (s) => (s && String(s).includes('T')) ? new Date(String(s) + (String(s).endsWith('Z') ? '' : 'Z')) : null
// paid_at is the IST clock time typed in the form, so show it as-is; only the
// server's created_at (UTC) needs converting.
const fmtTime = (paid, created) => {
  const m = paid && String(paid).match(/T(\d{2}):(\d{2})/)
  if (m) return clock12(new Date(2000, 0, 1, +m[1], +m[2]).toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' }))
  const d = parseUTC(created)
  if (!d || isNaN(d.getTime())) return ''
  return clock12(d.toLocaleTimeString('en-US', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit' }))
}
const modeLabel = (m) => tr(m === 'UPI/QR Code' ? 'Online' : m)
const unitShort = (u) => { const m = /\(([^)]+)\)/.exec(u || ''); return m ? m[1] : (u || '').toLowerCase() }
const money2 = (n) => Number(n || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

// Amount in words, in the screen's language (shared with the receipt's amount box).
const toWords = (n) => amountInWords(n, getLang() === 'te')

const emptyForm = (mat) => ({ vendor_id: '', vendor_name: '', devotee_id: null, buyer_name: '', mobile: '', material: mat?.name || DEFAULT_MATERIALS[0], materialCustom: false, unit: mat?.unit || 'Kilogram (kg)', quantity: 1, rate: mat?.default_rate ? String(mat.default_rate) : '', mode: 'Cash', txn_ref: '', paid_at: nowLocal(), committee_member_id: '' })

export default function WasteSales() {
  useFocusRow()                    // an alert's ?focus=<sale code> highlights its row (2026-12-10)
  const [showMobile] = usePrintMobile()   // "Show mobile number on print" — remembered on this computer
  const { lang } = useLang()
  const { user } = useAuth()
  const isAdmin = ['Admin', 'Administrator'].includes(user?.role)   // only the Administrator enters an earlier payment time
  // Committee only verifies sales; the backend rejects their writes
  const canWrite = !['Accountant', 'Committee'].includes(user?.role)
  // Only Admin, Committee, Accountant can see amounts in reports
  const canSeeAmounts = ['Admin', 'Administrator', 'Committee', 'Accountant'].includes(user?.role)
  const SIZE = 15
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(true)
  const [reloadTrigger, setReloadTrigger] = useState(0)
  const [loadErr, setLoadErr] = useState('')
  const [total, setTotal] = useState(0)
  const [stats, setStats] = useState(null)
  const [drawer, setDrawer] = useState(null)
  // The Administrator's back-date limit — the donations setting (client, 2026-12-10)
  const [backdays, setBackdays] = useState(7)
  useEffect(() => {
    if (!isAdmin) return
    SettingsAPI.config().then((c) => { if (Number.isInteger(c?.donation_backdate_days)) setBackdays(c.donation_backdate_days) }).catch(() => {})
  }, [isAdmin])
  const [printDoc, setPrintDoc] = useState(null)
  const [fieldErrors, setFieldErrors] = useState({})
  const [vendors, setVendors] = useState([])
  const [materials, setMaterials] = useState([])   // Waste Material Master (active + inactive)
  const [verifyModal, setVerifyModal] = useState(null)
  const [rejectModal, setRejectModal] = useState(null)
  const [rejectReason, setRejectReason] = useState('')
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)          // one click saves once (FORM-RULES 2026-12-09)
  const [formErr, setFormErr] = useState('') // the drawer's problem, one line above its buttons
  const [deciding, setDeciding] = useState(false)   // Verify / Reject: one click decides once

  // State for all filtered records (for export when date filter applied)
  const [allFilteredData, setAllFilteredData] = useState([])
  const [loadingExport, setLoadingExport] = useState(false)

  // Committee role check for verification
  // Committee (one member) or the Administrator verifies / rejects a sale
  const isCommittee = ['Committee', 'Admin', 'Administrator'].includes(user?.role)

  // filters - persisted in URL for state preservation across navigation
  const {
    q, setQ, material, setMaterial, mode, setMode, verification,
    start, setStart, end, setEnd, page, setPage, setFilters, applied: A, appliedKey, apply,
  } = useFilterParams({
    q: '', material: '', mode: '', verification: '', start: monthStartISO(), end: periodToday(), page: 1,   // opens on this month (2026-11-26)
  }, { blankable: ['start', 'end'], draft: ['q', 'material', 'mode', 'start', 'end'] })
  // The fields are a draft until Apply; the list and Download use only the APPLIED filters (A) (2026-12-10)

  // Sortable table columns with filtering support
  const sortColumns = [
    { key: 'code', label: 'Receipt No.', type: 'text' },
    { key: 'paid_at', label: 'Date & Time', type: 'date' },
    { key: 'buyer_name', label: 'Buyer Name', type: 'text' },
    { key: 'material', label: 'Material Type', type: 'text' },
    { key: 'weight_kg', label: 'Quantity', type: 'num' },
    { key: 'amount', label: 'Amount (₹)', type: 'money' },
    { key: 'mode', label: 'Payment Mode', type: 'text', filterable: true, filterOptions: ['Cash', { value: 'UPI/QR Code', label: 'Online' }] },
    { key: 'verification_status', label: 'Verification', type: 'text', filterable: true, filterOptions: ['Verified', 'Pending', 'Rejected'] },
  ]

  // Columns shown (2026-11-15: the table fits a desktop without sideways scrolling) — date under
  // the receipt, quantity under the material, payment mode under the amount (mode still filters above)
  const SHOWN = { code: 'Receipt / Date', buyer_name: 'Buyer Name', material: 'Material / Quantity', amount: 'Amount (₹)', verification_status: 'Verification' }

  // Verification status badge
  const statusBadge = (status) => {
    const s = status || 'Pending'
    if (s === 'Verified') return <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[0.6875rem] font-semibold bg-emerald-50 text-emerald-700"><CheckCircle size={12} /> {tr('Verified')}</span>
    if (s === 'Rejected') return <span title={tr('Rejected — still counted until voided')} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[0.6875rem] font-semibold bg-red-50 text-red-700"><XCircle size={12} /> {tr('Rejected — still counted until voided')}</span>
    return <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[0.6875rem] font-semibold bg-amber-50 text-amber-700"><Clock size={12} /> {tr('Pending')}</span>
  }

  // Verify sale handler
  const handleVerify = async () => {
    if (!verifyModal || deciding) return
    setDeciding(true)
    try {
      await WasteAPI.verify(verifyModal.id, {})
      setVerifyModal(null)
      load()
    } catch (ex) {
      toast(getErrorMessage(ex, tr('Verification failed')), 'error')   // the app's message, not the browser's (4-19)
    } finally { setDeciding(false) }
  }

  // Reject sale handler
  const handleReject = async () => {
    if (!rejectModal || !rejectReason.trim() || deciding) return
    setDeciding(true)
    try {
      await WasteAPI.reject(rejectModal.id, { reason: rejectReason.trim() })
      setRejectModal(null); setRejectReason('')
      load()
    } catch (ex) {
      toast(getErrorMessage(ex, tr('Rejection failed')), 'error')
    } finally { setDeciding(false) }
  }

  // Check if user can verify a sale (not creator)
  // Bill only for a sale the Committee has verified (client, 2026-11-27)
  // Administrator voids a wrong / rejected sale (QA 2026-12-13, 4-9): a rejected sale stays in the day's
  // cash until it is voided (4-8). Reason at least 5 characters; the server refuses a closed day.
  async function voidSale(s) {
    const res = await promptDialog({
      title: `${tr('Void sale')} ${s.code}?`,
      message: tr('The sale stays in the register as voided and drops out of collections. This cannot be undone.'),
      tone: 'danger', confirmLabel: tr('Void sale'), cancelLabel: tr('Keep sale'),
      fields: [{ k: 'reason', label: tr('Reason'), required: true, placeholder: tr('Why is this sale being voided?') }],
    })
    if (!res) return
    if ((res.reason || '').trim().length < 5) { toast(tr('Enter the reason (at least 5 characters).'), 'error'); return }
    try { await WasteAPI.removeSale(s.id, res.reason.trim()); toast(tr('Sale voided.')); load() }
    catch (ex) { toast(getErrorMessage(ex, tr('Could not void this sale.')), 'error') }
  }
  const canPrintBill = (sale) => !!sale && sale.status !== 'Void' && sale.verification_status === 'Verified'

  const canVerifySale = (sale) => {
    if (!isCommittee) return false
    if (sale.status === 'Void') return false
    if (sale.verification_status === 'Verified') return false
    if (sale.verification_status === 'Rejected') return false   // decided — re-rejecting re-alerted (2026-12-08)
    // only the member chosen on the sale (or the Administrator, on their behalf) — 2026-12-10
    return canApprove(user, sale, sale.created_by)
  }
  const {
    filteredSortedRows,
    sorts, handleColumnClick, removeSort, clearSorts, getSortIndex, getSortDirection,
    filters, toggleFilterValue, clearFilter, clearAllFilters, getFilterValues, setFilter,
  } = useFilterableSortableTable(rows, sortColumns, [], verification ? { verification_status: [verification] } : {}, { manualSort: true, manualFilter: true })
  // An alert link (?verification=Pending) sets the Verification column filter, then leaves the URL (2026-12-08)
  useEffect(() => {
    if (!verification) return
    if (String(filters.verification_status || '') !== verification) setFilter('verification_status', [verification])
    setFilters({ verification: '' })
  }, [verification]) // eslint-disable-line react-hooks/exhaustive-deps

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

  // Fetch all data for export when the filters are applied (Apply / Clear / a link) or a column filter changes
  useEffect(() => {
    if (A.start || A.end) {
      setLoadingExport(true)
      WasteAPI.sales({ q: A.q, material: A.material, mode: A.mode, start: A.start, end: A.end, page: 1, size: 10000, col_filters: filtersToParam(filters) })
        .then((d) => {
          const items = d.items || []
          items.sort((a, b) => (a.sale_date || '').localeCompare(b.sale_date || ''))
          setAllFilteredData(items)
        })
        .catch(() => {
          toast(tr('Failed to fetch all records'), 'error')
          setAllFilteredData([])
        })
        .finally(() => setLoadingExport(false))
    } else {
      setAllFilteredData([])
    }
  }, [appliedKey, reloadTrigger]) // eslint-disable-line react-hooks/exhaustive-deps

  const load = useCallback(async () => {
    setLoading(true); setLoadErr('')
    try {
      const [d, s] = await Promise.all([
        WasteAPI.sales({ q: A.q, material: A.material, mode: A.mode, start: A.start, end: A.end, page, size: SIZE, sort_by: sorts[0]?.key || 'paid_at', sort_dir: sorts[0]?.direction || 'desc', col_filters: filtersToParam(filters) }),
        WasteAPI.stats().catch(() => null),
      ])
      setRows(d.items); setTotal(d.total); if (s) setStats(s)
    } catch (ex) {
      setLoadErr(getErrorMessage(ex, tr("Couldn't load sales — check your connection and retry.")))
      setRows([])
    } finally {
      setLoading(false)
    }
  }, [A.q, A.material, A.mode, A.start, A.end, page, sorts, filters])
  // Load on initial mount, page changes, applied filters, or reload trigger. A link opened while
  // already here (an alert, the sidebar) changes appliedKey too, so it loads at once (useFilterParams).
  useEffect(() => { load() }, [page, appliedKey, reloadTrigger, listTrigger]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    VendorsAPI.list()
      .then((r) => { const arr = Array.isArray(r) ? r : (r.items || []); setVendors(arr) })
      .catch(() => toast(tr('Failed to load vendors'), 'error'))
    WasteMaterialsAPI.list()
      .then((r) => { const arr = Array.isArray(r) ? r : (r.items || []); setMaterials(arr) })
      .catch(() => toast(tr('Failed to load other materials'), 'error'))
    // committee members for "Committee member to approve" come from <CommitteeMemberSelect> (2026-12-10)
  }, [])

  // Devotee search for registered devotees who can also buy waste materials (Item 33)
  const [devQ, setDevQ] = useState('')
  const [devResults, setDevResults] = useState([])
  const devPick = usePickList(devResults, (d) => onPickDevotee(d))
  useEffect(() => {
    if (!drawer || drawer.devotee_id || devQ.trim().length < 1) { setDevResults([]); return }
    const t = setTimeout(() => {
      // Use lookup endpoint - available to all authenticated users (no module restriction)
      DevoteesAPI.lookup({ q: devQ.trim(), size: 8 })
        .then((r) => setDevResults(r.items || []))
        .catch(() => setDevResults([]))
    }, 250)
    return () => clearTimeout(t)
  }, [devQ, drawer])
  const onPickDevotee = (d) => {
    setM({ devotee_id: d.id, buyer_name: d.name, mobile: d.mobile || '', vendor_id: '', vendor_name: '' })
    setDevQ(''); setDevResults([])
  }
  const clearDevotee = () => {
    setM({ devotee_id: null, buyer_name: '', mobile: '' })
  }

  const setM = (patch) => setDrawer((d) => ({ ...d, ...patch }))
  const amount = drawer ? (Number(drawer.quantity) || 0) * (Number(drawer.rate) || 0) : 0
  const selectedVendor = drawer && drawer.vendor_id ? vendors.find((v) => String(v.id) === String(drawer.vendor_id)) : null
  // Active master materials feed the sale form; the filter lists every master
  // material (incl. inactive) so older sales can still be filtered.
  const activeMaterials = materials.filter((x) => x.active).sort((a, b) => a.id - b.id)  // master order (WMAT-0001 first)
  const masterNames = activeMaterials.length ? activeMaterials.map((x) => x.name) : DEFAULT_MATERIALS
  const filterNames = materials.length ? [...new Set(materials.map((x) => x.name))].sort((a, b) => a.localeCompare(b)) : DEFAULT_MATERIALS
  const findMaterial = (name) => materials.find((x) => x.name.toLowerCase() === String(name || '').trim().toLowerCase())
  // Display name: the master's Telugu spelling when set, else the glossary/English.
  // Buyers are people or vendor firms: a dictionary hit wins, else the name reads transliterated
  // (never sent to the translation API — names are not machine-translated).
  const buyerLabel = (name) => trLocal(name) || personName({ name }, lang)
  const matLabel = (name) => (lang === 'te' && findMaterial(name)?.name_te) || tr(name)
  const materialOptions = (selectedVendor && selectedVendor.material_types
    ? selectedVendor.material_types.split(',').map((s) => s.trim()).filter(Boolean)
    : masterNames).map((n) => ({ value: n, label: matLabel(n) }))
  // Picking a master material pre-fills its unit and default rate (both stay editable).
  const materialDefaults = (name) => {
    const mm = findMaterial(name)
    if (!mm) return {}
    return { unit: mm.unit || 'Kilogram (kg)', ...(mm.default_rate ? { rate: String(mm.default_rate) } : {}) }
  }
  const openNewSale = () => { setFormErr(''); setDrawer(emptyForm(activeMaterials[0])) }
  const onVendor = (id) => {
    if (!id) { setM({ vendor_id: '', vendor_name: '', devotee_id: null }); return }
    const v = vendors.find((x) => String(x.id) === String(id))
    if (!v) return
    const mats = (v.material_types || '').split(',').map((s) => s.trim()).filter(Boolean)
    const mat = mats[0] || masterNames[0]
    setM({ vendor_id: v.id, vendor_name: v.name, buyer_name: v.name, mobile: v.phone || '', material: mat, ...materialDefaults(mat), materialCustom: false, devotee_id: null })
  }

  async function save(e) {
    e.preventDefault()
    if (saving || savingRef.current) return
    const m = drawer
    setFormErr('')

    // Validate fields only for walk-in buyers (not vendor or devotee selected)
    if (!m.vendor_id && !m.devotee_id) {
      const errors = {}
      const nameResult = validateName(m.buyer_name)
      if (!nameResult.valid) errors.buyer_name = nameResult.error

      const phoneResult = validatePhone(m.mobile)
      if (!phoneResult.valid) errors.mobile = phoneResult.error

      if (Object.keys(errors).length > 0) {
        setFieldErrors(errors)
        return
      }
    }
    setFieldErrors({})
    // Every field is checked before sending; the message shows above the buttons (FORM-RULES 2026-12-09)
    const err = !(m.buyer_name || m.vendor_name || '').trim() ? tr("Enter the buyer's name.")
      // digits only = a mobile typed into the name box — refused like Auction / Open Sale (QA 2026-12-13, 4-16)
      : !/\p{L}/u.test(m.buyer_name || m.vendor_name || '') ? tr("Enter the buyer's name in letters — it goes on the receipt.")
      : !(m.material || '').trim() ? tr('Material type is required')
      : !(Number(m.quantity) > 0) ? tr('Quantity must be greater than zero.')
      : !(Number(m.rate) > 0) ? tr('Rate must be greater than zero.')
      // One UTR rule on every bill (2026-11-15)
      : m.mode === 'UPI/QR Code' && !/^[A-Za-z0-9]{6,40}$/.test((m.txn_ref || '').trim()) ? tr('The UTR must be 6–40 letters and digits.')
      : isAdmin && m.paid_at && String(m.paid_at).slice(0, 10) > nowLocal().slice(0, 10) ? tr('The date cannot be in the future.')
      // Today: the time cannot be later than now either (2026-12-10)
      : isAdmin && m.paid_at && String(m.paid_at).slice(0, 16) > nowLocal() ? tr('The payment time cannot be later than now.')
      // Same back-date limit as donations (client, 2026-12-10)
      : isAdmin && m.paid_at && String(m.paid_at).slice(0, 10) < addDaysISO(todayIST(), -backdays) ? tr('Administrator: up to {n} days back (Settings › Donations & Payments).').replace('{n}', backdays)
      : !m.committee_member_id ? tr('Choose the committee member who will verify this sale.')
      : ''
    if (err) { setFormErr(err); return }

    savingRef.current = true
    setSaving(true)
    try {
      const created = await WasteAPI.createSale({
        vendor_id: m.vendor_id || null,
        vendor_name: m.vendor_name || m.buyer_name || null,
        devotee_id: m.devotee_id || null,
        buyer_name: m.buyer_name, mobile: m.mobile, material: m.material, unit: m.unit,
        weight_kg: Number(m.quantity), rate: Number(m.rate), amount,
        mode: m.mode, txn_ref: m.mode === 'UPI/QR Code' ? (m.txn_ref.trim() || null) : null,
        paid_at: isAdmin ? (m.paid_at || null) : null,   // Counter Staff: the sale is recorded as paid now
        committee_member_id: Number(m.committee_member_id),
      })
      // The bill is printed only after the Committee verifies the sale (client, 2026-11-27)
      setDrawer(null); setDevQ(''); load()
      toast(tr('Sale saved ({code}). Print the bill after the Committee verifies it.').replace('{code}', created?.code || ''), 'success')
    } catch (ex) {
      setFormErr(getErrorMessage(ex, tr('Could not save the sale. Please try again.')))
    } finally { savingRef.current = false; setSaving(false) }
  }

  const ALL_EXPORT_COLS = [{ key: 'code', label: tr('Sale ID') }, { key: 'vendor_name', label: tr('Buyer / Vendor') }, { key: 'material', label: tr('Material') },
    { key: 'weight_kg', label: tr('Quantity') }, { key: 'unit', label: tr('Unit') }, { key: 'rate', label: tr('Rate (₹)'), type: 'money' },   // units differ by material (4-21)
    { key: 'amount', label: tr('Amount (₹)'), type: 'money' }, { key: 'mode', label: tr('Mode') }]
  // Hide money columns for non-finance roles
  const EXPORT_COLS = canSeeAmounts ? ALL_EXPORT_COLS : ALL_EXPORT_COLS.filter(c => c.type !== 'money')
  // Use allFilteredData when date filter applied (ALL records), otherwise use current page
  const dataForExport = (A.start || A.end) ? allFilteredData : displayRows
  const labelled = dataForExport.map(r => ({ ...r, mode: r.mode === 'UPI/QR Code' ? 'Online' : r.mode }))
  const exportRows = canSeeAmounts ? labelled : labelled.map(r => ({ ...r, rate: null, amount: null }))
  // The same money rule as Daily Closing and Reports: a paid sale counts until it is voided — a
  // rejected sale too (the vendor paid), until the Administrator voids it (QA 2026-12-13, 4-8)
  const exportTotal = canSeeAmounts ? { code: 'Total', amount: dataForExport
    .filter((r) => r.status === 'Paid')
    .reduce((s, r) => s + Number(r.amount || 0), 0) } : null
  return (
    <div>
      <PageTitle title={tr("Other Sales")} subtitle={tr("Record other material sales and print receipts.")}
        actions={<span className="flex !flex-wrap items-center gap-2 !shrink min-w-0"><ExportButtons title={tr("Other Material Sales Register")} columns={EXPORT_COLS} rows={exportRows} total={exportTotal}
          screen="Other Material Sales Register" start={A.start} end={A.end} available={total} filters={[['Search', A.q], ['Material', A.material], ['Payment mode', A.mode], ...colFilters(filters, sortColumns)]} />{canWrite ? <button onClick={openNewSale} className="btn-maroon !py-2.5"><Plus size={16} />{' '}<T>Record Other Material Sale</T></button> : <span className="px-2.5 py-1 rounded-full text-[0.6875rem] font-semibold bg-blue-50 text-blue-700"><T>View only</T></span>}</span>} />

      {user?.role !== 'Counter Staff' && (
        <KpiGrid>
          <StatTile icon={IndianRupee} color="#8a1c1c" bg="bg-maroon-50" title={tr("Total Sales Amount")} value={stats ? inr(stats.total_amount) : '—'} sub={tr("All Time")} />
          <StatTile icon={CalendarDays} color="#059669" bg="bg-emerald-50" title={tr("Today's Sales Amount")} value={stats ? inr(stats.today_amount) : '—'} sub={`${tr('Today')} (${fmtDate(new Date().toISOString())})`} />
          <StatTile icon={Clock} color="#d97706" bg="bg-amber-50" title={tr("Pending Verification")} value={stats ? num(stats.pending) : '—'} sub={tr("Awaiting committee review")} />
          <StatTile icon={CheckCircle} color="#059669" bg="bg-emerald-50" title={tr("Verified")} value={stats ? num(stats.verified) : '—'} sub={tr("Committee approved")} />
          <StatTile icon={Ban} color="#6b7280" bg="bg-gray-50" title={tr("Voided / Rejected")} value={stats ? num((stats.voided || 0) + (stats.rejected || 0)) : '—'} sub={tr("Rejected sales stay counted until voided")} />
        </KpiGrid>
      )}

      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        <FilterPanel>
        <div className="px-5 py-5 flex flex-wrap items-end gap-3">
          <div className="flex-1 min-w-[10rem]">
            <label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>Search by Buyer Name / Mobile / Receipt No.</T></label>
            <div className="relative"><Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr("Search here…")} className="input !pl-9" /></div>
          </div>
          <div className="w-[9.5rem]">
            <label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>From</T></label>
            <DateField value={start} onChange={(e) => { setStart(e.target.value); if (end && e.target.value > end) setEnd('') }} className="input" />
          </div>
          <div className="w-[9.5rem]">
            <label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>To</T></label>
            <DateField value={end} onChange={(e) => setEnd(e.target.value)} min={start} className="input" />
          </div>
          <div className="w-[9rem]">
            <label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>Material Type</T></label>
            <Select value={material} onChange={(e) => setMaterial(e.target.value)} className="input"><option value="">{tr("All")}</option>{filterNames.map((m) => <option key={m} value={m}>{matLabel(m)}</option>)}</Select>
          </div>
          <div className="w-[9rem]">
            <label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>Payment Mode</T></label>
            <Select value={mode} onChange={(e) => setMode(e.target.value)} className="input"><option value="">{tr("All")}</option><option value="Cash">{tr("Cash")}</option><option value="UPI/QR Code">{tr("Online")}</option></Select>
          </div>
          <button onClick={() => apply({ page: 1 })} className="btn-maroon !py-2.5 shrink-0"><Search size={14} />{' '}<T>Apply</T></button>
          <button onClick={() => setFilters({ q: '', material: '', mode: '', start: '', end: '', page: 1 })} className="btn-outline !py-2.5 shrink-0"><RotateCcw size={14} />{' '}<T>Clear</T></button>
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
              {sortColumns.filter((col) => SHOWN[col.key]).map((col) => (
                <SortableFilterableTh
                  key={col.key}
                  colKey={col.key}
                  label={tr(SHOWN[col.key])}
                  type={col.type}
                  // Number columns: left-aligned like their cells, so the figures sit directly under the
                  // title (a right-aligned title is pushed left by its hidden sort icon).
                  className={col.type === 'money' || col.type === 'num' ? '!text-left' : ''}
                  filterable={col.filterable}
                  filterOptions={col.filterOptions}
                  onSort={handleColumnClick}
                  sortIndex={getSortIndex(col.key)}
                  sortDirection={getSortDirection(col.key)}
                  multiSort={sorts.length > 1}
                  filterValues={getFilterValues(col.key)}
                  onToggleFilter={toggleFilterValue}
                  onClearFilter={clearFilter}
                />
              ))}
              <th className="px-4 py-3 font-semibold whitespace-nowrap">{tr('Actions')}</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100">
              {displayRows.map((s) => (
                <tr key={s.id} data-focus-id={s.code} className={`hover:bg-gray-50/60 ${s.status === 'Void' ? 'opacity-50' : ''}`}>
                  <td className="px-4 py-3 whitespace-nowrap"><div className="font-mono text-[0.75rem] text-gray-500">{s.code}</div>
                    <div className="text-gray-700 text-[0.8125rem]">{fmtDate(s.paid_at || s.created_at)} <span className="text-[0.6875rem] text-gray-400">{fmtTime(s.paid_at, s.created_at)}</span></div></td>
                  <td className="px-4 py-3"><div className="font-semibold text-gray-800">{buyerLabel(s.buyer_name)}</div><div className="text-[0.6875rem] text-gray-400">{s.mobile || ''}</div></td>
                  <td className="px-4 py-3 text-gray-700">{matLabel(s.material)}<div className="text-[0.75rem] text-gray-500">{money2(s.weight_kg)} {tr(unitShort(s.unit))}</div></td>
                  <td className="px-4 py-3 font-semibold text-gray-800 whitespace-nowrap">{canSeeAmounts ? `₹${money2(s.amount)}` : '—'}<div className="text-[0.75rem] font-normal text-gray-500">{modeLabel(s.mode)}</div></td>
                  <td className="px-4 py-3">{s.status === 'Void' ? <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[0.6875rem] font-semibold bg-gray-100 text-gray-500"><Ban size={12} /> {tr('Voided')}</span> : statusBadge(s.verification_status)}
                    {s.status !== 'Void' && (s.verification_status || 'Pending') === 'Pending' && <ApproverNote row={s} className="mt-1" />}</td>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-1.5 text-gray-800">
                      {/* One button — both opened the same bill: Print Bill once verified, else View (2026-12-08) */}
                      {canPrintBill(s)
                        ? <button onClick={() => setPrintDoc(s)} title={tr("Print Bill")} className="w-8 h-8 grid place-items-center rounded-lg border border-maroon-200 text-maroon-700 hover:bg-maroon-50 hover:border-maroon-400"><Printer size={15} /></button>
                        : <button onClick={() => setPrintDoc(s)} title={tr("View")} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 hover:text-maroon-700 hover:border-maroon-300"><Eye size={15} /></button>}
                      {canVerifySale(s) && (
                        <>
                          <button onClick={() => setVerifyModal(s)} title={tr("Verify")} className="w-8 h-8 grid place-items-center rounded-lg border border-emerald-200 text-emerald-600 hover:bg-emerald-50 hover:border-emerald-400"><CheckCircle size={15} /></button>
                          <button onClick={() => { setRejectModal(s); setRejectReason('') }} title={tr("Reject")} className="w-8 h-8 grid place-items-center rounded-lg border border-red-200 text-red-500 hover:bg-red-50 hover:border-red-400"><XCircle size={15} /></button>
                        </>
                      )}
                      {isAdmin && s.status !== 'Void' && (
                        <button onClick={() => voidSale(s)} title={tr('Void sale')} aria-label={tr('Void sale')} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-500 hover:text-red-600 hover:bg-red-50 hover:border-red-300"><Ban size={15} /></button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
              {rows.length === 0 && <TableStates colSpan={6} loading={loading} error={loadErr} onRetry={load} empty={tr("No sales records found.")} />}
            </tbody>
          </table>
        </div>
        <div className="px-5 py-3.5 border-t border-gray-100 flex items-center justify-between">
          <Pager page={page} size={SIZE} total={total} onPage={setPage} unit={tr("records")} />
        </div>
      </div>

      {/* ── Record Waste Material Sale drawer ── */}
      {drawer && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="absolute inset-0 bg-black/30" onClick={() => setDrawer(null)} />
          <form onSubmit={save} className="relative w-full max-w-md bg-white h-full overflow-y-auto shadow-2xl flex flex-col">
            <div className="px-6 py-5 border-b border-gray-100 flex items-start justify-between">
              <div><h3 className="font-serif text-xl font-bold text-maroon-800"><T>Record Other Material Sale</T></h3>
                <p className="text-[0.8125rem] text-gray-500 mt-0.5"><T>Enter sale details, accept payment and generate receipt.</T></p></div>
              <button type="button" onClick={() => setDrawer(null)} className="text-gray-400 hover:text-maroon-700"><X size={20} /></button>
            </div>
            <div className="px-6 py-5 space-y-6 flex-1">
              {/* 1. Buyer Details */}
              <div>
                <div className="text-maroon-700 font-semibold text-[0.875rem] mb-3"><T>1. Buyer Details</T></div>
                <div className="mb-4">
                  <label className="label"><T>Vendor</T></label>
                  <Select className="input" value={drawer.vendor_id} onChange={(e) => onVendor(e.target.value)}>
                    <option value="">{tr("Other / walk-in buyer / devotee")}</option>
                    {vendors.filter((v) => v.active).map((v) => <option key={v.id} value={v.id}>{personName(v, lang)}{v.phone ? ` — ${v.phone}` : ''}</option>)}
                  </Select>
                </div>
                {drawer.vendor_id ? (
                  <div className="grid grid-cols-2 gap-4">
                    <div><label className="label"><T>Buyer Name</T></label><input disabled className="input bg-gray-50" value={drawer.buyer_name} /></div>
                    <div><label className="label"><T>Mobile Number</T></label><input disabled className="input bg-gray-50" value={drawer.mobile} /></div>
                  </div>
                ) : drawer.devotee_id ? (
                  /* Devotee selected - show as linked devotee */
                  <div className="flex items-center gap-3 border border-emerald-200 rounded-xl px-3.5 py-3 bg-emerald-50/50">
                    <div className="w-10 h-10 rounded-full bg-emerald-600 text-white grid place-items-center"><User size={18} /></div>
                    <div className="flex-1 min-w-0">
                      <div className="font-semibold text-gray-800 truncate">{staffName(drawer.buyer_name)}</div>
                      <div className="text-[0.75rem] text-emerald-600">{drawer.mobile || tr('Registered Devotee')}</div>
                    </div>
                    <button type="button" onClick={clearDevotee} className="text-emerald-600 hover:text-emerald-900"><X size={18} /></button>
                  </div>
                ) : (
                  <div className="space-y-4">
                    {/* Devotee search option (Item 33) */}
                    <div>
                      <label className="label"><T>Search Registered Devotee</T></label>
                      <div className="relative">
                        <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
                        <input className="input !pl-9" placeholder={tr("Search by name or mobile (min 2 chars)…")} value={devQ} onChange={(e) => setDevQ(e.target.value)} onKeyDown={devPick.onKeyDown} />
                        {devResults.length > 0 && (
                          <div className="absolute z-20 mt-1 w-full bg-white border border-gray-100 rounded-lg shadow-lg py-1 max-h-48 overflow-y-auto">
                            {devResults.map((d, i) => (
                              <button type="button" key={d.id} onClick={() => onPickDevotee(d)} {...devPick.rowProps(i)} className={`pick-row ${devPick.rowClass(i)} w-full text-left px-3 py-2 flex items-center gap-2`}>
                                <span className="pick-avatar transition-colors w-7 h-7 rounded-full bg-emerald-100 text-emerald-700 grid place-items-center text-[0.75rem] font-bold">{d.name[0]}</span>
                                <span><span className="pick-name font-semibold text-gray-800 text-[0.8125rem]">{personName(d, lang)}</span><span className="block text-[0.6875rem] text-gray-400">{d.code} · {d.mobile}</span></span>
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                      <p className="text-[0.6875rem] text-gray-400 mt-1"><T>Or enter details manually below</T></p>
                    </div>
                    <div className="space-y-4">
                      <div>
                        <label className="label"><T>Buyer Name *</T></label>
                        <input required maxLength={120} className={`input ${fieldErrors.buyer_name ? 'border-red-400' : ''}`} placeholder={tr("Buyer Name")} value={drawer.buyer_name} onChange={(e) => { setFieldErrors((p) => ({ ...p, buyer_name: null })); setM({ buyer_name: sanitizeName(e.target.value) }) }} />
                        {fieldErrors.buyer_name && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors.buyer_name}</div>}
                      </div>
                      <div>
                        <label className="label"><T>Mobile Number *</T></label>
                        <div className="flex">
                          <CountryCodeSelect value={drawer.country_code || '+91'} onChange={(e) => { setM({ country_code: e.target.value }); setFieldErrors((p) => ({ ...p, mobile: null })) }} />
                          <input required className={`input flex-1 !rounded-l-none ${fieldErrors.mobile ? 'border-red-400' : ''}`} placeholder={tr("Mobile Number")} maxLength={getCountryDigits(drawer.country_code || '+91')} value={drawer.mobile} onChange={(e) => {
                            const cleaned = sanitizePhone(e.target.value)
                            setM({ mobile: cleaned })
                            if ((drawer.country_code || '+91') === '+91') {
                              if (cleaned.length === 10) {
                                const validation = validatePhone(cleaned)
                                setFieldErrors((p) => ({ ...p, mobile: validation.valid ? null : tr('Invalid Mobile Number') }))
                              } else if (cleaned.length >= 1 && cleaned.length < 10) {
                                setFieldErrors((p) => ({ ...p, mobile: tr('Please Enter 10 digits Mobile Number') }))
                              } else {
                                setFieldErrors((p) => ({ ...p, mobile: null }))
                              }
                            } else {
                              setFieldErrors((p) => ({ ...p, mobile: null }))
                            }
                          }} />
                        </div>
                        {fieldErrors.mobile && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors.mobile}</div>}
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {/* 2. Material Details */}
              <div>
                <div className="text-maroon-700 font-semibold text-[0.875rem] mb-3"><T>2. Material Details</T></div>
                <div className="grid grid-cols-2 gap-4">
                  <div><label className="label"><T>Material Type *</T></label>
                    <Combobox
                      value={drawer.material}
                      onChange={(e) => setM({ material: e.target.value, materialCustom: false, ...materialDefaults(e.target.value) })}
                      options={materialOptions}
                      placeholder={tr("Select or type material")}
                      className="input"
                    />
                  </div>
                  <div><label className="label"><T>Unit *</T></label><Select className="input" value={drawer.unit} onChange={(e) => setM({ unit: e.target.value })}>{UNITS.map((u) => <option key={u}>{u}</option>)}</Select></div>
                </div>
                <div className="grid grid-cols-2 gap-4 mt-4">
                  <div><label className="label"><T>Quantity *</T></label>
                    <div className="flex items-center border border-gray-200 rounded-lg overflow-hidden">
                      <button type="button" onClick={() => setM({ quantity: Math.max(0, (Number(drawer.quantity) || 0) - 1) })} className="w-10 h-11 grid place-items-center text-gray-500 hover:bg-gray-50 border-r border-gray-200"><Minus size={15} /></button>
                      <input type="number" step="0.01" min="0" value={drawer.quantity} onChange={(e) => setM({ quantity: e.target.value })} className="no-spin flex-1 w-full text-center font-semibold text-gray-800 outline-none h-11" />
                      <button type="button" onClick={() => setM({ quantity: (Number(drawer.quantity) || 0) + 1 })} className="w-10 h-11 grid place-items-center text-gray-500 hover:bg-gray-50 border-l border-gray-200"><Plus size={15} /></button>
                    </div>
                  </div>
                  <div><label className="label"><T>Rate per Unit (₹) *</T></label><NumberField required step="0.01" min="0" prefix="₹" placeholder={tr("0.00")} value={drawer.rate} onChange={(e) => setM({ rate: e.target.value })} /></div>
                </div>
                <div className="bg-amber-50/70 border border-amber-200 rounded-xl px-4 py-3.5 mt-4 flex items-center gap-3">
                  <div className="w-10 h-10 rounded-full bg-amber-100 text-amber-700 grid place-items-center shrink-0"><Calculator size={18} /></div>
                  <div>
                    <div className="text-[0.75rem] text-gray-500"><T>Calculated Amount</T></div>
                    <div className="text-2xl font-extrabold text-gray-800 leading-none mt-0.5">₹ {money2(amount)}</div>
                    <div className="text-[0.6875rem] text-gray-400 mt-1">{money2(drawer.quantity)} {tr(unitShort(drawer.unit))} × ₹{money2(drawer.rate)} {tr('per')} {tr(unitShort(drawer.unit))}</div>
                  </div>
                </div>
              </div>

              {/* 3. Payment Details */}
              <div>
                <div className="text-maroon-700 font-semibold text-[0.875rem] mb-3"><T>3. Payment Details</T></div>
                <label className="label"><T>Payment Mode *</T></label>
                <div className="flex gap-6 mt-1 mb-4">
                  {['Cash', 'UPI/QR Code'].map((mo) => (
                    <label key={mo} className="flex items-center gap-2 text-sm text-gray-700"><input type="radio" name="pmode" className="accent-maroon-700" checked={drawer.mode === mo} onChange={() => setM({ mode: mo })} /> {tr(mo === 'UPI/QR Code' ? 'Online' : mo)}</label>
                  ))}
                </div>
                {drawer.mode === 'UPI/QR Code' && (
                  <div className="mb-4"><label className="label"><T>Online Transaction ID / UTR *</T></label>
                    <div className="relative"><input required maxLength={40} className="input pr-9 font-mono" placeholder={tr("Enter online transaction ID / UTR")} value={drawer.txn_ref} onChange={(e) => setM({ txn_ref: e.target.value.replace(/[^A-Za-z0-9]/g, '') })} />
                      {drawer.txn_ref && <span className="absolute right-3 top-1/2 -translate-y-1/2 w-5 h-5 rounded-full bg-emerald-500 text-white grid place-items-center"><Check size={12} /></span>}</div>
                  </div>
                )}
                {isAdmin
                  ? <div className="mb-4"><label className="label"><T>Sale / Payment Date & Time *</T></label>
                      <DateTimeField required min={addDaysISO(todayIST(), -backdays)} max={todayIST()} value={drawer.paid_at} onChange={(e) => setM({ paid_at: e.target.value })} />
                      <div className="text-[0.6875rem] text-gray-500 mt-1">{tr('Administrator: up to {n} days back (Settings › Donations & Payments).').replace('{n}', backdays)}</div></div>
                  : <div className="mb-4 text-[0.75rem] text-gray-500"><T>Recorded as paid now.</T></div>}
                {/* ONE committee member, from the master, verifies it — only they (or the Administrator) can (2026-12-10) */}
                <CommitteeMemberSelect className="mb-4" label="Committee member to approve *" value={drawer.committee_member_id}
                  onChange={(v) => setM({ committee_member_id: v })} />
                <div className="bg-emerald-50/70 border border-emerald-200 rounded-xl px-4 py-3.5 flex items-center gap-3">
                  <div className="w-9 h-9 rounded-full bg-emerald-100 text-emerald-700 grid place-items-center shrink-0"><IndianRupee size={17} /></div>
                  <div className="flex-1">
                    <div className="text-[0.75rem] text-gray-500"><T>Total Amount</T></div>
                    <div className="text-xl font-extrabold text-gray-800 leading-none">₹ {money2(amount)}</div>
                  </div>
                  <div className="text-right max-w-[52%]">
                    <div className="text-[0.6875rem] text-gray-400"><T>Amount In Words</T></div>
                    <div className="text-[0.71875rem] text-gray-600 font-medium leading-tight">{toWords(amount)}</div>
                  </div>
                </div>
              </div>
            </div>
            {/* Reset · main (FORM-RULES 2026-12-09); no Cancel — the X / a click outside closes the drawer.
                No bill here: it is printed only after the Committee verifies the sale (client, 2026-11-27) */}
            <div className="px-6 py-4 border-t border-gray-100 sticky bottom-0 bg-white">
              {formErr && <div className="text-[0.75rem] text-red-600 mb-2">{formErr}</div>}
              <div className="flex gap-3">
              {/* Reset (client, 2026-11-20): back to a freshly opened sale form */}
              <ResetButton onReset={() => { openNewSale(); setDevQ(''); setDevResults([]); setFieldErrors({}) }} disabled={saving} className="justify-center shrink-0" />
              <button type="submit" disabled={saving} className="btn-maroon flex-1 justify-center disabled:opacity-60">{saving ? tr('Saving…') : <>{tr('Save & Send for Verification')} <Check size={15} /></>}</button>
              </div>
            </div>
          </form>
        </div>
      )}

      {printDoc && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4 overflow-y-auto print-modal" onClick={() => setPrintDoc(null)}>
          <div onClick={(e) => e.stopPropagation()} className="w-full max-w-lg my-auto">
            {/* not verified → no print area, so even Ctrl+P prints nothing */}
            <div id={canPrintBill(printDoc) ? 'print-area' : undefined}>
              <Receipt title={tr("Other Material Sale Receipt")} titleTe="ఇతర పదార్థ విక్రయ రసీదు" no={printDoc.code} subNo={fmtDate(printDoc.paid_at || printDoc.created_at)} subNoLabel="Date" amount={printDoc.amount}
                rows={[
                  { en: 'Buyer', value: printDoc.buyer_name, valueTe: buyerLabel(printDoc.buyer_name) },
                  ...(showMobile && printDoc.mobile ? [{ en: 'Mobile', value: printDoc.mobile }] : []),
                  { en: 'Material', value: printDoc.material, valueTe: findMaterial(printDoc.material)?.name_te || te(printDoc.material) },
                  { en: 'Quantity', value: `${money2(printDoc.weight_kg)} ${unitShort(printDoc.unit)}`, valueTe: `${money2(printDoc.weight_kg)} ${tr(unitShort(printDoc.unit))}` },
                  { en: 'Rate', value: `₹${money2(printDoc.rate)} / ${unitShort(printDoc.unit)}`, valueTe: `₹${money2(printDoc.rate)} / ${tr(unitShort(printDoc.unit))}` },
                  { en: 'Payment Mode', value: modeLabel(printDoc.mode) },
                  ...(printDoc.txn_ref ? [{ en: 'Transaction', value: printDoc.txn_ref, valueTe: printDoc.txn_ref }] : []),
                  { en: 'Verification', value: printDoc.verification_status || 'Pending' },
                  ...(printDoc.verified_by ? [{ en: 'Verified By', value: `${printDoc.verified_by} on ${fmtDate(printDoc.verified_at)}`, valueTe: `${personName({ name: printDoc.verified_by }, 'te')} · ${fmtDate(printDoc.verified_at)}` }] : []),
                  ...(printDoc.rejection_reason ? [{ en: 'Rejection Reason', value: printDoc.rejection_reason }] : []),
                ]}
                showTerms={false}
                footerNote={toWords(printDoc.amount)} />
            </div>
            <div className="flex flex-wrap items-center gap-2 justify-center mt-4 no-print">
              {canPrintBill(printDoc) && <PrintMobileToggle className="mr-1" />}
              {canPrintBill(printDoc)
                ? <button onClick={() => window.print()} className="btn-maroon"><Printer size={15} />{' '}<T>Print Bill</T></button>
                : <span className="self-center text-[0.8125rem] text-amber-700">{printDoc.status === 'Void' || printDoc.verification_status === 'Rejected'
                    ? tr('No bill for a rejected or voided sale.') : tr('The bill can be printed after the Committee verifies this sale.')}</span>}
              <button onClick={() => setPrintDoc(null)} className="btn-outline"><T>Close</T></button>
            </div>
          </div>
        </div>
      )}

      {/* ── Verify Modal ── */}
      {verifyModal && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-md">
            <div className="px-6 py-5 border-b border-gray-100 flex items-center gap-3">
              <div className="w-10 h-10 rounded-full bg-emerald-100 text-emerald-600 grid place-items-center"><CheckCircle size={20} /></div>
              <div>
                <h3 className="font-serif text-lg font-bold text-gray-800"><T>Verify Other Sale</T></h3>
                <p className="text-[0.8125rem] text-gray-500">{verifyModal.code}</p>
              </div>
            </div>
            <div className="px-6 py-5">
              <div className="bg-gray-50 rounded-xl p-4 space-y-2 text-[0.8125rem]">
                <div className="flex justify-between"><span className="text-gray-500"><T>Buyer</T>:</span><span className="font-semibold text-gray-800">{staffName(verifyModal.buyer_name)}</span></div>
                <div className="flex justify-between"><span className="text-gray-500"><T>Material</T>:</span><span className="text-gray-700">{matLabel(verifyModal.material)} — {money2(verifyModal.weight_kg)} {tr(unitShort(verifyModal.unit))}</span></div>
                <div className="flex justify-between"><span className="text-gray-500"><T>Amount</T>:</span><span className="font-semibold text-gray-800">₹{money2(verifyModal.amount)} ({tr(verifyModal.mode)})</span></div>
                <div className="flex justify-between"><span className="text-gray-500"><T>Recorded by</T>:</span><span className="text-gray-700">{staffName(verifyModal.created_by) || '—'}</span></div>
              </div>
              {isAdmin && verifyModal.committee_member_id && String(user?.committee_member_id) !== String(verifyModal.committee_member_id) && (
                <p className="text-[0.8125rem] text-amber-700 mt-3">{tr('You approve on behalf of {name}.').replace('{name}', personName({ name: verifyModal.committee_member_name, name_te: verifyModal.committee_member_name_te }, lang))}</p>)}
              <p className="text-[0.8125rem] text-gray-600 mt-4"><T>By verifying, you confirm that this sale transaction is accurate and complete.</T></p>
            </div>
            <div className="px-6 py-4 border-t border-gray-100 flex gap-3">
              <button onClick={() => setVerifyModal(null)} disabled={deciding} className="btn-outline flex-1 justify-center disabled:opacity-50"><T>Cancel</T></button>
              <button onClick={handleVerify} disabled={deciding} className="btn-maroon flex-1 justify-center !bg-emerald-600 hover:!bg-emerald-700 disabled:opacity-60">{deciding ? tr('Saving…') : <><CheckCircle size={15} /> <T>Verify Sale</T></>}</button>
            </div>
          </div>
        </div>
      )}

      {/* ── Reject Modal ── */}
      {rejectModal && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-md">
            <div className="px-6 py-5 border-b border-gray-100 flex items-center gap-3">
              <div className="w-10 h-10 rounded-full bg-red-100 text-red-600 grid place-items-center"><XCircle size={20} /></div>
              <div>
                <h3 className="font-serif text-lg font-bold text-gray-800"><T>Reject Other Sale</T></h3>
                <p className="text-[0.8125rem] text-gray-500">{rejectModal.code}</p>
              </div>
            </div>
            <div className="px-6 py-5">
              <div className="bg-gray-50 rounded-xl p-4 space-y-2 text-[0.8125rem] mb-4">
                <div className="flex justify-between"><span className="text-gray-500"><T>Buyer</T>:</span><span className="font-semibold text-gray-800">{staffName(rejectModal.buyer_name)}</span></div>
                <div className="flex justify-between"><span className="text-gray-500"><T>Material</T>:</span><span className="text-gray-700">{matLabel(rejectModal.material)} — {money2(rejectModal.weight_kg)} {tr(unitShort(rejectModal.unit))}</span></div>
                <div className="flex justify-between"><span className="text-gray-500"><T>Amount</T>:</span><span className="font-semibold text-gray-800">₹{money2(rejectModal.amount)}</span></div>
              </div>
              <label className="label"><T>Rejection Reason *</T></label>
              <textarea className="input min-h-[80px]" maxLength={500} placeholder={tr("Enter reason for rejection…")} value={rejectReason} onChange={(e) => setRejectReason(e.target.value)} />
            </div>
            {/* a greyed-out main button says why (FORM-RULES 2026-12-09) */}
            {!rejectReason.trim() && <div className="px-6 text-[0.6875rem] text-gray-400 text-right"><T>Enter the reason to reject.</T></div>}
            <div className="px-6 py-4 border-t border-gray-100 flex gap-3">
              <button onClick={() => { setRejectModal(null); setRejectReason('') }} disabled={deciding} className="btn-outline flex-1 justify-center disabled:opacity-50"><T>Cancel</T></button>
              <button onClick={handleReject} disabled={!rejectReason.trim() || deciding} className="btn-maroon flex-1 justify-center !bg-red-600 hover:!bg-red-700 disabled:opacity-50">{deciding ? tr('Saving…') : <><XCircle size={15} /> <T>Reject Sale</T></>}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
