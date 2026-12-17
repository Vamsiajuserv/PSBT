import React, { useEffect, useState, useCallback, useMemo, useRef } from 'react'
import { Link } from 'react-router-dom'
import {
  Plus, X, Eye, Pencil, Search, RotateCcw, Phone, Mail, Printer, ChevronRight,
  Users, CalendarPlus, HeartHandshake, HandHeart,
  Flame, UtensilsCrossed, Gavel, ArrowUp, ArrowDown, ChevronsUpDown,
} from 'lucide-react'
import { useSortableTable, SortPanel } from '../../components/common/SortableTable.jsx'
import { PageTitle, StatTile, KpiGrid, Pill, Pager, inr, num, fmtDate, fmtStamp, FilterPanel } from '../../components/admin/ui.jsx'
import { TableStates, LOAD_ERROR } from '../../components/common/states.jsx'
import { DevoteesAPI, getErrorMessage } from '../../api/client.js'
import { useAuth } from '../../auth/AuthContext.jsx'
import { isAdminRole } from '../../auth/access.js'
import { statusPill } from '../../lib/bookingStatus.js'
import { Select, DateField, CountryCodeSelect, Combobox, getCountryDigits } from '../../components/common/Field.jsx'
import { T, tr, personName, useLang, teText, teAddress, stamp } from '../../i18n/LanguageContext.jsx'
import { sanitizeName, sanitizePhone, validateName, validatePhone, validateEmail, validatePAN } from '../../lib/validation.js'
import { toast } from '../../components/common/Dialog.jsx'
import ResetButton from '../../components/common/ResetButton.jsx'
import usePickList from '../../hooks/usePickList.js'
import { useTemple } from '../../lib/SiteContext.jsx'
import { templeHeading } from '../../lib/templeName.js'
import TempleHeading from '../../components/common/TempleHeading.jsx'
import { useFilterParams } from '../../hooks/useUrlState.js'
import { PrintMobileToggle, usePrintMobile } from '../../components/admin/PrintMobile.jsx'
import { todayIST } from '../../lib/slots.js'

const EMPTY = { name: '', mobile: '', email: '', city: '', gothram: '', nakshatram: '', pan_number: '', address: '', preferred_language: 'English', dob: '', status: 'Active', notes: '' }
const PAGE_SIZE = 20
const PLAN_TONE = { Daily: 'blue', Monthly: 'green', 'One-Time': 'violet', 'Life Long': 'orange', 'Full Month': 'violet' }

const TABS = ['Overview', 'Pooja History', 'Donation History', 'Other Activities']

// Gothram (Gotra) names - ancient sage lineages (52 Gotras - All India)
const GOTHRAMS = [
  'Agastya', 'Alambayana', 'Angirasa', 'Atri', 'Babhravya', 'Bharadwaja', 'Bhargava',
  'Bhrigu', 'Daksha', 'Dhananjaya', 'Garga', 'Gautama', 'Harita', 'Jamadagni',
  'Jamadagnya', 'Kanva', 'Kapi', 'Kapisthala', 'Kashyapa', 'Katyayana', 'Kaundinya',
  'Kaushika', 'Kousika', 'Kratu', 'Kutsa', 'Lohita', 'Mandavya', 'Marichi', 'Matanga',
  'Moudgalya', 'Mudgala', 'Nidruva', 'Parashara', 'Pulaha', 'Pulastya', 'Rouhitya',
  'Salihotra', 'Sandilya', 'Sankritya', 'Saunaka', 'Savarni', 'Shandilya', 'Srivatsa',
  'Upamanyu', 'Vadula', 'Vashishtha', 'Vatsa', 'Vatsya', 'Vishnu', 'Vishnuvriddha',
  'Vishwamitra', 'Yaska'
]

// Nakshatram (Birth Star) names
const NAKSHATRAMS = [
  'Ashwini', 'Bharani', 'Krittika', 'Rohini', 'Mrigashira', 'Ardra', 'Punarvasu',
  'Pushya', 'Ashlesha', 'Magha', 'Purva Phalguni', 'Uttara Phalguni', 'Hasta',
  'Chitra', 'Swati', 'Vishakha', 'Anuradha', 'Jyeshtha', 'Mula', 'Purva Ashadha',
  'Uttara Ashadha', 'Shravana', 'Dhanishta', 'Shatabhisha', 'Purva Bhadrapada',
  'Uttara Bhadrapada', 'Revati'
]

// Major cities in India
const CITIES = [
  'Hyderabad', 'Secunderabad', 'Warangal', 'Nizamabad', 'Karimnagar', 'Khammam',
  'Mahbubnagar', 'Nalgonda', 'Adilabad', 'Medak', 'Rangareddy', 'Sangareddy',
  'Siddipet', 'Mancherial', 'Ramagundam', 'Suryapet', 'Miryalaguda', 'Jagtial',
  'Visakhapatnam', 'Vijayawada', 'Guntur', 'Tirupati', 'Nellore', 'Kakinada',
  'Rajahmundry', 'Kadapa', 'Kurnool', 'Anantapur', 'Eluru', 'Ongole',
  'Chennai', 'Bangalore', 'Mumbai', 'Pune', 'Delhi', 'Kolkata', 'Ahmedabad',
  'Jaipur', 'Lucknow', 'Indore', 'Bhopal', 'Nagpur', 'Surat', 'Coimbatore',
  'Madurai', 'Mysore', 'Mangalore', 'Kochi', 'Thiruvananthapuram', 'Other'
]

// Escape HTML to prevent XSS when generating print HTML
const escapeHtml = (str) => {
  if (str == null) return ''
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;')
}

// Print devotee data based on selected section
// showMobile: only when an admin ticked "Include mobile numbers" (2026-12-10)
function printDevoteeSection(dev, stats, temple, tab, data, canSeeAmounts = true, lang = 'en', showMobile = false) {
  // Labels go through tr(); free-text values through esc(tr(..)) so known
  // vocabulary (poojas, funds, statuses) prints in the active language too.
  const L = (s) => escapeHtml(tr(s))
  const V = (s) => escapeHtml(s ? tr(s) : '—')
  const fmtDatePrint = (s) => s ? stamp(new Date(s).toLocaleDateString('en-GB', {timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', year: 'numeric'})) : '—'
  const inrPrint = (n) => canSeeAmounts ? ('₹' + Number(n || 0).toLocaleString('en-IN')) : '—'

  const baseStyles = `
    * { margin: 0; padding: 0; box-sizing: border-box; }
    body { font-family: 'Segoe UI', Arial, sans-serif; padding: 30px; max-width: 800px; margin: 0 auto; color: #000; }
    .header { text-align: center; padding-bottom: 15px; margin-bottom: 20px; border-bottom: 2px solid #7b1111; }
    .temple-name { font-size: 20px; font-weight: bold; margin-bottom: 3px; color: #7b1111; }
    .temple-name-te { font-size: 14px; margin-bottom: 5px; }
    .temple-address { font-size: 11px; color: #333; }
    .devotee-info { background: #f9f9f9; border: 1px solid #ddd; border-radius: 6px; padding: 12px 16px; margin-bottom: 20px; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 10px; }
    .devotee-info div { font-size: 13px; }
    .devotee-info strong { color: #7b1111; }
    .section { border: 1px solid #ddd; margin-bottom: 20px; border-radius: 6px; overflow: hidden; }
    .section-title { background: #7b1111; color: #fff; padding: 10px 16px; font-weight: bold; font-size: 14px; text-transform: uppercase; letter-spacing: 1px; }
    .data-table { width: 100%; border-collapse: collapse; font-size: 12px; }
    .data-table thead { background: #f5f5f5; }
    .data-table th { padding: 10px 12px; text-align: left; font-weight: 600; border-bottom: 2px solid #ddd; white-space: nowrap; }
    .data-table td { padding: 10px 12px; border-bottom: 1px solid #eee; }
    .data-table tbody tr:hover { background: #fafafa; }
    .data-table .amount { font-weight: 600; color: #059669; }
    .data-table .status { display: inline-block; padding: 2px 8px; border-radius: 12px; font-size: 11px; font-weight: 600; }
    .status-completed { background: #d1fae5; color: #059669; }
    .status-confirmed { background: #fef3c7; color: #b45309; }
    .status-pending { background: #f3f4f6; color: #4b5563; }
    .status-cancelled { background: #fee2e2; color: #dc2626; }
    .total-row { background: #f9f9f9; font-weight: bold; }
    .total-row td { border-top: 2px solid #ddd; padding: 12px; }
    .footer { text-align: center; padding: 20px 0; margin-top: 10px; border-top: 1px solid #eee; }
    .blessing { font-weight: 600; font-size: 16px; color: #7b1111; margin-bottom: 8px; }
    .footer-text { font-size: 11px; color: #666; }
    @media print {
      body { padding: 15px; }
      .data-table thead { display: table-header-group; }
      .data-table tbody { display: table-row-group; }
      .section { page-break-inside: auto; }
      .data-table tr { page-break-inside: avoid; }
    }
  `

  // In Telugu the temple's Telugu name is the heading (no English line above it).
  const brand = templeHeading(temple, lang)
  const templeTitle = brand.title
  const headerHtml = `
    <div class="header">
      <img src="/images/temple-logo.png" alt="${escapeHtml(templeTitle)}" style="width: 60px; height: 60px; border-radius: 50%; margin-bottom: 8px; object-fit: cover;" onerror="this.style.display='none'" />
      <div class="temple-name">${escapeHtml(templeTitle)}</div>
      <div class="temple-name-te">${escapeHtml(brand.place)}</div>
      <div class="temple-address">${escapeHtml((lang === 'te' && temple?.addressTe) || temple?.address || tr('Dwarkapuri Colony, Punjagutta, Hyderabad, Telangana'))}</div>
    </div>
    <div class="devotee-info">
      <div><strong>${L('Name')}:</strong> ${escapeHtml(personName(dev, lang))}</div>
      <div><strong>${L('ID')}:</strong> ${escapeHtml(dev.code)}</div>
      ${showMobile ? `<div><strong>${L('Phone')}:</strong> ${escapeHtml(dev.mobile)}</div>` : ''}
      <div><strong>${L('Status')}:</strong> ${V(dev.status)}</div>
    </div>
  `

  const footerHtml = `
    <div class="footer">
      <div class="blessing">|| ${L('Om Shri Sai Ram')} ||</div>
      <div class="footer-text">${L('This is a computer-generated document.')}</div>
      <div class="footer-text">${L('Printed on')}: ${stamp(new Date().toLocaleDateString('en-GB', {timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: true}))}</div>
    </div>
  `

  let contentHtml = ''
  let title = 'Devotee Summary'

  if (tab === 'Overview') {
    title = 'Devotee Summary'
    contentHtml = `
      <div class="section">
        <div class="section-title">${L('Activity Summary')}</div>
        <table class="data-table">
          <thead><tr><th>${L('Category')}</th><th>${L('Count')}</th><th>${L('Amount')}</th></tr></thead>
          <tbody>
            <tr><td>${L('Pooja Bookings')}</td><td>${stats?.bookings?.count || 0}</td><td class="amount">${inrPrint(stats?.bookings?.amount || 0)}</td></tr>
            <tr><td>${L('Donations')}</td><td>${stats?.donations?.count || 0}</td><td class="amount">${inrPrint(stats?.donations?.amount || 0)}</td></tr>
            <tr><td>${L('Annadanam')}</td><td>${stats?.annadanam?.count || 0} (${stats?.annadanam?.persons || 0} ${L('persons')})</td><td class="amount">${inrPrint(stats?.annadanam?.amount || 0)}</td></tr>
            <tr><td>${L('Auction Purchases')}</td><td>${stats?.auction?.count || 0}</td><td class="amount">${inrPrint(stats?.auction?.amount || 0)}</td></tr>
          </tbody>
        </table>
      </div>
    `
  } else if (tab === 'Pooja History') {
    title = 'Pooja History'
    const bookings = data.bookings || []
    const totalAmount = bookings.reduce((sum, b) => sum + Number(b.amount || 0), 0)
    contentHtml = `
      <div class="section">
        <div class="section-title">${L('Pooja History')} (${bookings.length} ${L('Records')})</div>
        <table class="data-table">
          <thead><tr><th>${L('Booking ID')}</th><th>${L('Pooja Name')}</th><th>${L('Plan')}</th><th>${L('Date')}</th><th>${L('Amount')}</th><th>${L('Status')}</th></tr></thead>
          <tbody>
            ${bookings.length === 0 ? `<tr><td colspan="6" style="text-align:center;padding:20px;color:#666;">${L('No pooja bookings found.')}</td></tr>` :
              bookings.map(b => `
                <tr>
                  <td>${escapeHtml(b.booking_code)}</td>
                  <td>${V(b.pooja)}</td>
                  <td>${V(b.plan)}</td>
                  <td>${fmtDatePrint(b.scheduled_date)}</td>
                  <td class="amount">${inrPrint(b.amount)}</td>
                  <td><span class="status status-${(b.status || '').toLowerCase()}">${V(b.status)}</span></td>
                </tr>
              `).join('')}
            ${bookings.length > 0 ? `<tr class="total-row"><td colspan="4" style="text-align:right;"><strong>${L('Total')} (${bookings.length} ${L('bookings')}):</strong></td><td class="amount">${inrPrint(totalAmount)}</td><td></td></tr>` : ''}
          </tbody>
        </table>
      </div>
    `
  } else if (tab === 'Donation History') {
    title = 'Donation History'
    const donations = data.donations || []
    const totalAmount = donations.reduce((sum, d) => sum + Number(d.amount || 0), 0)
    contentHtml = `
      <div class="section">
        <div class="section-title">${L('Donation History')} (${donations.length} ${L('Records')})</div>
        <table class="data-table">
          <thead><tr><th>${L('Receipt No.')}</th><th>${L('Category')}</th><th>${L('Type')}</th><th>${L('Amount')}</th><th>${L('Mode')}</th><th>80G</th><th>${L('Date')}</th></tr></thead>
          <tbody>
            ${donations.length === 0 ? `<tr><td colspan="7" style="text-align:center;padding:20px;color:#666;">${L('No donations found.')}</td></tr>` :
              donations.map(d => `
                <tr>
                  <td>${escapeHtml(d.receipt_no)}</td>
                  <td>${V(d.fund)}</td>
                  <td>${V(d.type)}</td>
                  <td class="amount">${inrPrint(d.amount)}</td>
                  <td>${V(d.mode)}</td>
                  <td>${d.g80 ? L('Yes') : '—'}</td>
                  <td>${fmtDatePrint(d.date)}</td>
                </tr>
              `).join('')}
            ${donations.length > 0 ? `<tr class="total-row"><td colspan="3" style="text-align:right;"><strong>${L('Total')} (${donations.length} ${L('donations')}):</strong></td><td class="amount">${inrPrint(totalAmount)}</td><td colspan="3"></td></tr>` : ''}
          </tbody>
        </table>
      </div>
    `
  } else if (tab === 'Other Activities') {
    title = 'Other Activities'
    const annadanam = data.annadanam || []
    const auction = data.auction || []
    const annadanamTotal = annadanam.reduce((sum, a) => sum + Number(a.amount || 0), 0)
    const auctionTotal = auction.reduce((sum, a) => sum + Number(a.amount || 0), 0)
    contentHtml = `
      ${annadanam.length > 0 ? `
      <div class="section">
        <div class="section-title">${L('Annadanam Sponsorships')} (${annadanam.length} ${L('Records')})</div>
        <table class="data-table">
          <thead><tr><th>${L('ID')}</th><th>${L('Beneficiaries (Plates)')}</th><th>${L('Occasion')}</th><th>${L('Amount')}</th><th>${L('Date')}</th></tr></thead>
          <tbody>
            ${annadanam.map(a => `
              <tr>
                <td>${escapeHtml(a.code)}</td>
                <td>${a.plates}</td>
                <td>${V(a.occasion)}</td>
                <td class="amount">${inrPrint(a.amount)}</td>
                <td>${fmtDatePrint(a.date)}</td>
              </tr>
            `).join('')}
            <tr class="total-row"><td colspan="3" style="text-align:right;"><strong>${L('Total')} (${annadanam.length} ${L('sponsorships')}):</strong></td><td class="amount">${inrPrint(annadanamTotal)}</td><td></td></tr>
          </tbody>
        </table>
      </div>
      ` : ''}
      ${auction.length > 0 ? `
      <div class="section">
        <div class="section-title">${L('Auction Purchases')} (${auction.length} ${L('Records')})</div>
        <table class="data-table">
          <thead><tr><th>${L('ID')}</th><th>${L('Item')}</th><th>${L('Winning Amount')}</th><th>${L('Status')}</th><th>${L('Date')}</th></tr></thead>
          <tbody>
            ${auction.map(a => `
              <tr>
                <td>${escapeHtml(a.code)}</td>
                <td>${V(a.item)}</td>
                <td class="amount">${inrPrint(a.amount)}</td>
                <td><span class="status status-${(a.status || '').toLowerCase()}">${V(a.status)}</span></td>
                <td>${fmtDatePrint(a.date)}</td>
              </tr>
            `).join('')}
            <tr class="total-row"><td colspan="2" style="text-align:right;"><strong>${L('Total')} (${auction.length} ${L('purchases')}):</strong></td><td class="amount">${inrPrint(auctionTotal)}</td><td colspan="2"></td></tr>
          </tbody>
        </table>
      </div>
      ` : ''}
      ${annadanam.length === 0 && auction.length === 0 ? `<div class="section"><div class="section-title">${L('Other Activities')}</div><p style="padding:20px;text-align:center;color:#666;">${L('No other activities found.')}</p></div>` : ''}
    `
  }

  const html = `
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="utf-8" />
      <title>${L(title)} - ${escapeHtml(dev.code)}</title>
      <style>${baseStyles}</style>
    </head>
    <body>
      ${headerHtml}
      ${contentHtml}
      ${footerHtml}
    </body>
    </html>
  `
  const win = window.open('', '_blank', 'width=850,height=750')
  win.document.write(html)
  win.document.close()
  win.focus()
  setTimeout(() => { win.print(); win.close() }, 300)
}

export default function Devotees() {
  const { lang } = useLang()
  const { user } = useAuth()
  const isAdmin = isAdminRole(user)
  // Counter Staff and Administrator add / edit devotees (server: Devotees write). Delete stays Administrator-only.
  const canWrite = isAdmin || user?.role === 'Counter Staff'
  // Only Admin, Committee, Accountant can see amounts in reports
  const canSeeAmounts = ['Admin', 'Administrator', 'Committee', 'Accountant'].includes(user?.role)
  const [rows, setRows] = useState([])
  const [total, setTotal] = useState(0)
  const [stats, setStats] = useState(null)
  const [modal, setModal] = useState(null)
  const [detail, setDetail] = useState(null)
  const [tab, setTab] = useState('Overview')

  // filters - persisted in URL for state preservation across navigation
  const {
    q, setQ, city, setCity, status, setStatus, page, setPage, setFilters, applied: A, appliedKey, apply,
  } = useFilterParams({
    q: '', city: '', status: '', page: 1,
  }, { draft: ['q', 'city', 'status'] })   // fields wait for Apply; the list uses A (2026-12-10)
  const [saving, setSaving] = useState(false)
  const [saveErr, setSaveErr] = useState('')
  const [fieldErrors, setFieldErrors] = useState({})
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')
  const [reloadTrigger, setReloadTrigger] = useState(0)

  // Autocomplete search state
  const [suggestions, setSuggestions] = useState([])
  const [showSuggestions, setShowSuggestions] = useState(false)
  const sugPick = usePickList(suggestions, (d) => { setShowSuggestions(false); openDetail(d.id) }, { open: showSuggestions })
  const searchRef = useRef(null)

  // Autocomplete: search when user types 2+ characters
  useEffect(() => {
    if (q.trim().length < 2) {
      setSuggestions([])
      setShowSuggestions(false)
      return
    }
    const timer = setTimeout(() => {
      DevoteesAPI.lookup({ q: q.trim(), size: 8 })
        .then((r) => {
          setSuggestions(r.items || [])
          setShowSuggestions(true)
        })
        .catch(() => setSuggestions([]))
    }, 250)
    return () => clearTimeout(timer)
  }, [q])

  // Close suggestions when clicking outside
  useEffect(() => {
    const handleClickOutside = (e) => {
      if (searchRef.current && !searchRef.current.contains(e.target)) {
        setShowSuggestions(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  // Sortable table columns
  const sortColumns = [
    { key: 'code', label: 'Devotee ID', type: 'text' },
    { key: 'name', label: 'Devotee Name', type: 'text' },
    { key: 'mobile', label: 'Mobile Number', type: 'text' },
    { key: 'city', label: 'City / Location', type: 'text' },
    { key: 'registered_on', label: 'Registered On', type: 'date' },
    { key: 'status', label: 'Status', type: 'text' },
  ]
  const { sortedRows, sorts, handleColumnClick, removeSort, clearSorts, getSortIndex, getSortDirection } = useSortableTable(rows, sortColumns, [], { manualSort: true })

  // Server-side sorting: the first entry in `sorts` becomes sort_by/sort_dir so the whole
  // result set is ordered before pagination (no column chosen → search relevance / newest first).
  const prevSortsRef = useRef(sorts)
  useEffect(() => {
    if (prevSortsRef.current === sorts) return
    prevSortsRef.current = sorts
    if (page !== 1) setPage(1)
    else setReloadTrigger((t) => t + 1)
  }, [sorts]) // eslint-disable-line react-hooks/exhaustive-deps

  const load = useCallback(async () => {
    setLoading(true); setLoadErr('')
    try {
      const [s, list] = await Promise.all([
        DevoteesAPI.stats().catch(() => null),
        DevoteesAPI.list({ q: A.q, city: A.city, status: A.status, page, size: PAGE_SIZE, sort_by: sorts[0]?.key || '', sort_dir: sorts[0]?.direction || 'desc' }),
      ])
      if (s) setStats(s)
      setRows(Array.isArray(list?.items) ? list.items : [])
      setTotal(list?.total ?? 0)
    } catch (ex) {
      setLoadErr(getErrorMessage(ex, LOAD_ERROR)); setRows([]); setTotal(0)
    } finally { setLoading(false) }
  }, [A.q, A.city, A.status, page, sorts])
  // Apply starts the new search from page 1 (it used to stay on e.g. page 5 of the old results)
  const applyFilters = () => apply({ page: 1 })
  // Load on initial mount, page changes, applied filters (Apply / Clear / a link), or reload trigger
  useEffect(() => { load() }, [page, appliedKey, reloadTrigger]) // eslint-disable-line react-hooks/exhaustive-deps

  const [allCities, setAllCities] = useState([])
  useEffect(() => { DevoteesAPI.list({ size: 500 }).then((r) => setAllCities([...new Set((r?.items || []).map((d) => d.city).filter(Boolean))].sort())).catch(() => toast(tr('Failed to load cities'), 'error')) }, [])

  async function save(e) {
    e.preventDefault()
    if (saving) return

    // Validate fields
    const errors = {}
    const nameResult = validateName(modal.data.name)
    if (!nameResult.valid) errors.name = nameResult.error
    if (/[A-Za-z]/.test(modal.data.name_te || '')) errors.name_te = tr('Type the name in Telugu letters, or leave it blank.')

    const phoneResult = validatePhone(modal.data.mobile)
    if (!phoneResult.valid) errors.mobile = phoneResult.error

    if (modal.data.email) {
      const emailResult = validateEmail(modal.data.email)
      if (!emailResult.valid) errors.email = emailResult.error
    }
    const panResult = validatePAN(modal.data.pan_number)
    if (!panResult.valid) errors.pan_number = panResult.error
    // a date of birth cannot be in the future (FORM-RULES 2026-12-09; the server checks the same)
    if (modal.data.dob && modal.data.dob > todayIST()) errors.dob = tr('The date of birth cannot be in the future.')
    else if (modal.data.dob && modal.data.dob < '1900-01-01') errors.dob = tr('Check the year of the date of birth.')

    if (Object.keys(errors).length > 0) {
      setFieldErrors(errors)
      setSaveErr(tr('Please fix the errors above.'))
      return
    }

    setFieldErrors({})
    setSaving(true); setSaveErr('')
    try {
      // Clean data before sending - convert empty strings to null for optional fields
      const cleanData = { ...modal.data }
      if (!cleanData.dob) cleanData.dob = null
      if (!cleanData.email) cleanData.email = null
      if (!cleanData.name_te) cleanData.name_te = null
      if (!cleanData.address) cleanData.address = null
      if (!cleanData.city) cleanData.city = null
      if (!cleanData.gothram) cleanData.gothram = null
      if (!cleanData.nakshatram) cleanData.nakshatram = null
      if (!cleanData.pan_number) cleanData.pan_number = null
      if (!cleanData.notes) cleanData.notes = null

      if (modal.mode === 'create') await DevoteesAPI.create(cleanData)
      else await DevoteesAPI.update(cleanData.id, cleanData)
      setModal(null); load()
    } catch (err) {
      setSaveErr(getErrorMessage(err, tr('Could not save the devotee. A duplicate mobile number is the usual cause.')))
    } finally {
      setSaving(false)
    }
  }
  function openDetail(id) {
    setTab('Overview')
    DevoteesAPI.detail(id)
      .then(setDetail)
      .catch((err) => {
        toast(getErrorMessage(err, tr('Could not load devotee details. Please try again.')), 'error')
      })
  }

  return (
    <div>
      <PageTitle title={tr("Devotee Management")} subtitle={tr("Devotee records and their activity.")}
        actions={canWrite && <button onClick={() => { setSaveErr(''); setModal({ mode: 'create', data: { ...EMPTY } }) }} className="btn-maroon !py-2.5"><Plus size={16} />{' '}<T>Add New Devotee</T></button>} />

      {user?.role !== 'Counter Staff' && (
        <KpiGrid role="region" aria-label={tr("Devotee statistics")}>
          <StatTile icon={Users} color="#ea580c" bg="bg-orange-50" title={tr("Total Devotees")}
            value={stats ? num(stats.total) : '—'} sub={tr("All registered devotees")} />
          <StatTile icon={CalendarPlus} color="#059669" bg="bg-emerald-50" title={tr("Recent Registrations")}
            value={stats ? num(stats.recent_registrations) : '—'} sub={tr("Registered in last 30 days")} />
          <StatTile icon={HeartHandshake} color="#7c3aed" bg="bg-violet-50" title={tr("Devotees with Donations")}
            value={stats ? num(stats.with_donations) : '—'} sub={tr("Devotees who donated")} />
          <StatTile icon={HandHeart} color="#2563eb" bg="bg-blue-50" title={tr("Total Annadanam Beneficiaries")}
            value={stats ? num(stats.annadanam_beneficiaries) : '—'} sub={tr("Through devotee sponsorships")} />
        </KpiGrid>
      )}

      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        <FilterPanel>
        <div className="px-4 sm:px-5 py-4 sm:py-5 flex flex-wrap items-end gap-3">
          <div className="flex-1 min-w-[12rem]" ref={searchRef}>
            <label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>Search by Devotee Name / Mobile Number</T></label>
            <div className="relative">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" aria-hidden="true" />
              <input
                value={q}
                onChange={(e) => setQ(e.target.value)}
                onKeyDown={sugPick.onKeyDown}
                onFocus={() => q.trim().length >= 2 && suggestions.length > 0 && setShowSuggestions(true)}
                placeholder={tr("Search name or mobile number…")}
                aria-label={tr("Search devotees")}
                className="input !pl-9 focus:outline-none focus:ring-2 focus:ring-gold-400 focus:border-transparent"
              />
              {showSuggestions && suggestions.length > 0 && (
                <div className="absolute z-30 mt-1 w-full bg-white border border-gray-200 rounded-lg shadow-lg py-1 max-h-64 overflow-y-auto">
                  {suggestions.map((d, i) => (
                    <button
                      type="button"
                      key={d.id}
                      {...sugPick.rowProps(i)}
                      onClick={() => {
                        setShowSuggestions(false)
                        openDetail(d.id)
                      }}
                      className={`pick-row ${sugPick.rowClass(i)} w-full text-left px-3 py-2 flex items-center gap-2`}
                    >
                      <span className="pick-avatar w-8 h-8 rounded-full bg-amber-50 text-amber-700 grid place-items-center text-[0.75rem] font-bold shrink-0 transition-colors">
                        {(d.name || '?')[0].toUpperCase()}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="pick-name font-semibold text-gray-800 text-[0.8125rem] block truncate">{personName(d, lang)}</span>
                        <span className="text-[0.6875rem] text-gray-400">{d.code} · {d.mobile}</span>
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
          <div className="w-[9rem]">
            <label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>City / Location</T></label>
            <Select value={city} onChange={(e) => setCity(e.target.value)} className="input" aria-label={tr("Filter by city")}><option value="">{tr("All Cities")}</option>{allCities.map((c) => <option key={c} value={c}>{tr(c)}</option>)}</Select>
          </div>
          <div className="w-[8rem]">
            <label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>Status</T></label>
            <Select value={status} onChange={(e) => setStatus(e.target.value)} className="input" aria-label={tr("Filter by status")}><option value="">{tr("All Status")}</option><option value="Active">{tr("Active")}</option><option value="Inactive">{tr("Inactive")}</option></Select>
          </div>
          <button onClick={applyFilters} className="btn-maroon !py-2.5 shrink-0"><Search size={14} />{' '}<T>Apply</T></button>
          <button onClick={() => setFilters({ q: '', city: '', status: '', page: 1 })} className="btn-outline !py-2.5 shrink-0"><RotateCcw size={14} />{' '}<T>Clear</T></button>
        </div>
        </FilterPanel>

        <SortPanel sorts={sorts} columns={sortColumns} onToggle={handleColumnClick} onRemove={removeSort} onClear={clearSorts} />
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
              {sortColumns.map((col) => {
                const sortIdx = getSortIndex(col.key)
                const sortDir = getSortDirection(col.key)
                const isSorted = sortIdx >= 0
                return (
                  <th key={col.key} onClick={(e) => handleColumnClick(col.key, e)}
                    className={`group px-4 py-3 font-semibold whitespace-nowrap cursor-pointer select-none hover:bg-gray-100/80 transition-colors ${isSorted ? 'text-maroon-700 bg-maroon-50/50' : ''}`}
                    title={tr("Sort")}>
                    <span className="inline-flex items-center gap-0.5">
                      {tr(col.label)}
                      {isSorted ? (
                        <span className="inline-flex items-center gap-0.5 text-maroon-600 ml-1">
                          {sorts.length > 1 && sortIdx > 0 && <span className="text-[0.5625rem] font-bold">{sortIdx + 1}</span>}
                          {sortDir === 'desc' ? <ArrowDown size={13} strokeWidth={2.5} /> : <ArrowUp size={13} strokeWidth={2.5} />}
                        </span>
                      ) : (
                        <span className="inline-flex items-center text-gray-400 ml-1 opacity-0 group-hover:opacity-100 transition-opacity">
                          <ChevronsUpDown size={14} strokeWidth={2} />
                        </span>
                      )}
                    </span>
                  </th>
                )
              })}
              <th className="px-4 py-3 font-semibold whitespace-nowrap">{tr('Actions')}</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100">
              {sortedRows.map((d) => (
                <tr key={d.id} className="hover:bg-gray-50/60">
                  <td className="px-4 py-3.5 font-mono text-[0.75rem] text-gray-500">{d.code}</td>
                  <td className="px-4 py-3.5 font-semibold text-gray-800">{personName(d, lang)}</td>
                  <td className="px-4 py-3.5 text-gray-600">{d.mobile}</td>
                  <td className="px-4 py-3.5 text-gray-600">{d.city ? tr(d.city.trim()) : '—'}</td>
                  <td className="px-4 py-3.5 text-gray-500 text-[0.8125rem]">{fmtDate(d.registered_on)}</td>
                  <td className="px-4 py-3.5"><Pill tone={d.status === 'Active' ? 'green' : 'gray'}>{d.status}</Pill></td>
                  <td className="px-4 py-3.5">
                    <div className="flex gap-1">
                      <button type="button" onClick={() => openDetail(d.id)} title={tr("View details")} aria-label={`${tr("View details for")} ${personName(d, lang)}`} className="w-6 h-6 grid place-items-center rounded border border-gray-200 text-gray-600 hover:text-maroon-700 hover:border-maroon-300 hover:bg-maroon-50 transition-colors"><Eye size={13} aria-hidden="true" /></button>
                      {canWrite && <button type="button" onClick={() => { setSaveErr(''); setModal({ mode: 'edit', data: { ...d }, orig: { ...d } }) }} title={tr("Edit devotee")} aria-label={`${tr("Edit")} ${personName(d, lang)}`} className="w-6 h-6 grid place-items-center rounded border border-gray-200 text-gray-600 hover:text-maroon-700 hover:border-maroon-300 hover:bg-maroon-50 transition-colors"><Pencil size={13} aria-hidden="true" /></button>}
                    </div>
                  </td>
                </tr>
              ))}
              {rows.length === 0 && <TableStates colSpan={7} loading={loading} error={loadErr} onRetry={load} empty={tr("No devotees found.")} />}
            </tbody>
          </table>
        </div>
        <div className="px-5 py-3.5 border-t border-gray-100 flex items-center justify-between">
          <Pager page={page} size={PAGE_SIZE} total={total} onPage={setPage} unit={tr("devotees")} />
        </div>
      </div>

      {detail && <DevoteeDrawer d={detail} tab={tab} setTab={setTab} onClose={() => setDetail(null)} canSeeAmounts={canSeeAmounts} />}

      {modal && (
        <div className="fixed inset-0 bg-black/40 z-50 grid place-items-center p-3 sm:p-4" onClick={() => setModal(null)} role="dialog" aria-modal="true" aria-labelledby="devotee-modal-title">
          <form onClick={(e) => e.stopPropagation()} onSubmit={save} className="bg-white rounded-xl shadow-xl p-4 sm:p-6 w-full max-w-lg max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between mb-4">
              <h3 id="devotee-modal-title" className="font-serif text-lg sm:text-xl font-bold text-maroon-800">{modal.mode === 'create' ? tr('Add New Devotee') : tr('Edit Devotee')}</h3>
              <button type="button" onClick={() => setModal(null)} aria-label={tr("Close")} className="text-gray-400 hover:text-maroon-700 focus:outline-none focus:ring-2 focus:ring-maroon-500 rounded-lg p-1"><X size={18} aria-hidden="true" /></button>
            </div>
            <div className="grid sm:grid-cols-2 gap-3">
              <div>
                <label className="label"><T>Full Name</T> *</label>
                <input required maxLength={120} className={`input ${fieldErrors.name ? 'border-red-400' : ''}`} value={modal.data.name || ''}
                  onChange={(e) => { setFieldErrors((p) => ({ ...p, name: null })); setModal({ ...modal, data: { ...modal.data, name: sanitizeName(e.target.value) } }) }}
                  placeholder={tr("Full Name")} />
                {fieldErrors.name && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors.name}</div>}
              </div>
              <div>
                <label className="label"><T>Full Name (Telugu)</T></label>
                <input maxLength={160} className={`input ${fieldErrors.name_te ? 'border-red-400' : ''}`} lang="te" placeholder="ఉదా. విష్ణు" value={modal.data.name_te || ''}
                  onChange={(e) => { setFieldErrors((p) => ({ ...p, name_te: null })); setModal({ ...modal, data: { ...modal.data, name_te: sanitizeName(e.target.value) } }) }} />
                {fieldErrors.name_te && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors.name_te}</div>}
              </div>
              <div className="sm:col-span-2">
                <label className="label"><T>Mobile</T> *</label>
                <div className="flex">
                  <CountryCodeSelect
                    value={modal.data.country_code || '+91'}
                    onChange={(e) => setModal({ ...modal, data: { ...modal.data, country_code: e.target.value } })}
                  />
                  <input required className={`input flex-1 !rounded-l-none ${fieldErrors.mobile ? 'border-red-400' : ''}`} value={modal.data.mobile || ''}
                    onChange={(e) => { setFieldErrors((p) => ({ ...p, mobile: null })); setModal({ ...modal, data: { ...modal.data, mobile: sanitizePhone(e.target.value) } }) }}
                    placeholder={tr("Mobile Number")} maxLength={getCountryDigits(modal.data.country_code || '+91')} />
                </div>
                {fieldErrors.mobile && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors.mobile}</div>}
              </div>
              <div className="sm:col-span-2">
                <label className="label"><T>Email</T></label>
                <input type="text" inputMode="email" autoComplete="email" maxLength={160} className={`input ${fieldErrors.email ? 'border-red-400' : ''}`} value={modal.data.email || ''}
                  onChange={(e) => { setFieldErrors((p) => ({ ...p, email: null })); setModal({ ...modal, data: { ...modal.data, email: e.target.value } }) }} />
                {fieldErrors.email && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors.email}</div>}
              </div>
              <div>
                <label className="label"><T>City</T></label>
                <Combobox
                  value={modal.data.city || ''}
                  onChange={(e) => setModal({ ...modal, data: { ...modal.data, city: e.target.value } })}
                  options={CITIES}
                  placeholder={tr("Select or type City")}
                />
              </div>
              <div>
                <label className="label"><T>Gothram</T></label>
                <Combobox
                  value={modal.data.gothram || ''}
                  onChange={(e) => setModal({ ...modal, data: { ...modal.data, gothram: e.target.value } })}
                  options={GOTHRAMS}
                  placeholder={tr("Select or type Gothram")}
                />
              </div>
              <div>
                <label className="label"><T>Nakshatram</T></label>
                <Combobox
                  value={modal.data.nakshatram || ''}
                  onChange={(e) => setModal({ ...modal, data: { ...modal.data, nakshatram: e.target.value } })}
                  options={NAKSHATRAMS}
                  placeholder={tr("Select or type Nakshatram")}
                />
              </div>
              <div>
                <label className="label"><T>PAN Number</T></label>
                <input className={`input uppercase ${fieldErrors.pan_number ? 'border-red-400' : ''}`} maxLength={10} placeholder={tr("e.g. ABCDE1234F")} value={modal.data.pan_number || ''} onChange={(e) => { setFieldErrors((p) => ({ ...p, pan_number: null })); setModal({ ...modal, data: { ...modal.data, pan_number: e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, '') } }) }} />
                {fieldErrors.pan_number
                  ? <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors.pan_number}</div>
                  : <div className="text-[0.6875rem] text-gray-400 mt-0.5"><T>Required for 80G receipts above ₹50,000</T></div>}
              </div>
              <div><label className="label"><T>Date of Birth</T></label>
                <DateField className="input" value={modal.data.dob || ''} min="1900-01-01" max={todayIST()} onChange={(e) => { setFieldErrors((p) => ({ ...p, dob: null })); setModal({ ...modal, data: { ...modal.data, dob: e.target.value } }) }} />
                {fieldErrors.dob && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors.dob}</div>}
              </div>
              <div><label className="label"><T>Status</T></label>
                <Select className="input" value={modal.data.status || 'Active'} onChange={(e) => setModal({ ...modal, data: { ...modal.data, status: e.target.value } })}><option value="Active">{tr("Active")}</option><option value="Inactive">{tr("Inactive")}</option></Select>
              </div>
              <div><label className="label"><T>Preferred Language</T></label>
                <Select className="input" value={modal.data.preferred_language || 'English'} onChange={(e) => setModal({ ...modal, data: { ...modal.data, preferred_language: e.target.value } })}><option value="English">{tr("English")}</option><option value="Telugu">{tr("Telugu")}</option></Select>
              </div>
              <div className="sm:col-span-2"><label className="label"><T>Address</T></label><input maxLength={500} className="input" value={modal.data.address || ''} onChange={(e) => setModal({ ...modal, data: { ...modal.data, address: e.target.value } })} /></div>
              <div className="sm:col-span-2"><label className="label"><T>Notes</T></label>
                <textarea rows={3} maxLength={1000} className="input" value={modal.data.notes || ''} onChange={(e) => setModal({ ...modal, data: { ...modal.data, notes: e.target.value } })} /></div>
            </div>
            {saveErr && <div className="mt-3 text-[0.75rem] text-red-600">{saveErr}</div>}
            {/* Reset · main (FORM-RULES 2026-12-09); no Cancel — the X / a click outside closes the popup */}
            <div className="flex justify-end gap-2 mt-5">
              {/* Reset (client, 2026-11-20): back to the empty form (new) or the devotee's saved details (edit) */}
              <ResetButton disabled={saving}
                dirty={Object.entries(modal.data).some(([k, v]) => (v ?? '') !== ((modal.orig || EMPTY)[k] ?? ''))}
                onReset={() => { setSaveErr(''); setFieldErrors({}); setModal(modal.orig ? { ...modal, data: { ...modal.orig } } : { mode: 'create', data: { ...EMPTY } }) }} />
              <button type="submit" disabled={saving} className="btn-maroon disabled:opacity-60">{saving ? tr('Saving…') : (modal.mode === 'create' ? tr('Create Devotee') : tr('Save Changes'))}</button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}

function DevoteeDrawer({ d, tab, setTab, onClose, canSeeAmounts }) {
  const { lang } = useLang()
  const [showMobile] = usePrintMobile()   // phone on the printout only when an admin ticked it (2026-12-10)
  const temple = useTemple()
  const dev = d.devotee || {}
  const initials = (dev.name || '?').split(' ').map((w) => w[0]).join('').slice(0, 2).toUpperCase()

  const bookings = d.bookings || []
  const donations = d.donations || []
  const annadanam = d.annadanam || []
  const auction = d.auction || []
  const stats = d.stats || { bookings: { count: 0 }, donations: { amount: 0 }, annadanam: { persons: 0 }, auction: { count: 0 } }

  const recent = useMemo(() => {
    const items = [
      ...bookings.map((b) => ({ icon: Flame, tone: 'bg-blue-50 text-blue-600', title: tr('Pooja Booking'), sub: `${tr(b.pooja)}${b.plan ? ` (${tr(b.plan)})` : ''}`, date: b.scheduled_date || b.booked_on, amount: b.amount })),
      ...donations.map((x) => ({ icon: HandHeart, tone: 'bg-emerald-50 text-emerald-600', title: tr('Donation'), sub: tr(x.fund), date: x.date, amount: x.amount })),
      ...annadanam.map((a) => ({ icon: UtensilsCrossed, tone: 'bg-orange-50 text-orange-600', title: tr('Annadanam Sponsorship'), sub: `${a.plates} ${tr('Beneficiaries')}`, date: a.date, amount: a.amount })),
      ...auction.map((a) => ({ icon: Gavel, tone: 'bg-violet-50 text-violet-600', title: tr('Auction Purchase'), sub: tr(a.item), date: a.date, amount: a.amount })),
    ].filter((x) => x.date)
    items.sort((a, b) => new Date(b.date) - new Date(a.date))
    return items.slice(0, 6)
  }, [bookings, donations, annadanam, auction])

  const SUMMARY = [
    { icon: Flame, tone: 'bg-orange-50 text-orange-600', label: tr('Pooja Bookings'), value: num(stats.bookings?.count || 0) },
    { icon: HandHeart, tone: 'bg-emerald-50 text-emerald-600', label: tr('Donations'), value: canSeeAmounts ? inr(stats.donations?.amount || 0) : '—' },
    { icon: UtensilsCrossed, tone: 'bg-amber-50 text-amber-600', label: tr('Annadanam'), value: num(stats.annadanam?.persons || 0), sub: tr('Beneficiaries') },
    { icon: Gavel, tone: 'bg-violet-50 text-violet-600', label: tr('Auction Purchases'), value: num(stats.auction?.count || 0) },
  ]

  return (
    <div className="fixed inset-0 z-50 flex justify-end print:static print:block">
      <div className="absolute inset-0 bg-black/30 print:hidden" onClick={onClose} />
      <div className="relative w-full max-w-sm bg-white h-full overflow-y-auto shadow-2xl flex flex-col print:max-w-none print:shadow-none print:overflow-visible">
        <div className="px-4 py-3 border-b border-gray-100 flex items-start justify-between print:hidden">
          <div><h3 className="font-serif text-base font-bold text-maroon-800"><T>Devotee Details</T></h3>
            <p className="text-[0.6875rem] text-gray-500"><T>View devotee profile and activity history.</T></p></div>
          <button type="button" onClick={onClose} className="text-gray-400 hover:text-maroon-700"><X size={16} /></button>
        </div>

        <div className="px-4 py-3 flex-1 print:hidden">
          {/* Identity */}
          <div className="flex items-start gap-2">
            <div className="w-9 h-9 rounded-full bg-amber-50 grid place-items-center text-amber-700 text-sm font-bold shrink-0">{initials}</div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5 flex-wrap"><span className="font-bold text-sm text-gray-800">{personName(dev, lang)}</span>
                <Pill tone={dev.status === 'Active' ? 'green' : 'gray'}>{dev.status}</Pill></div>
              <div className="mt-1 space-y-0.5 text-[0.75rem] text-gray-600">
                <div className="flex items-center gap-1.5"><Phone size={11} className="text-maroon-500" /> {dev.mobile}</div>
                {dev.email && <div className="flex items-center gap-1.5"><Mail size={11} className="text-maroon-500" /> {dev.email}</div>}
              </div>
            </div>
          </div>

          {/* Meta grid */}
          <div className="grid grid-cols-2 gap-x-2 gap-y-2 mt-3 pt-3 border-t border-gray-100">
            <Meta label={tr("Devotee ID")} value={dev.code} />
            <Meta label={tr("City / Location")} value={dev.city || '—'} />
            <Meta label={tr("Address")} value={dev.address ? teAddress(dev.address) : '—'} wide />
            <Meta label={tr("Email")} value={dev.email || '—'} />
            <Meta label={tr("Gothram")} value={dev.gothram || '—'} />
            <Meta label={tr("Nakshatram")} value={dev.nakshatram || '—'} />
            {dev.pan_number && <Meta label={tr("PAN Number")} value={dev.pan_number} />}
            <Meta label={tr("Registered On")} value={fmtDate(dev.registered_on)} />
            <Meta label={tr("Status")} value={<Pill tone={dev.status === 'Active' ? 'green' : 'gray'}>{dev.status}</Pill>} />
          </div>

          {/* Section Dropdown */}
          <div className="flex items-center gap-2 mt-3 pt-3 border-t border-gray-100">
            <label className="text-[0.75rem] font-medium text-gray-500"><T>Section</T>:</label>
            <Select
              value={tab}
              onChange={(e) => setTab(e.target.value)}
              className="!py-1.5 !px-2.5 !text-[0.75rem] font-semibold flex-1"
            >
              {TABS.map((t) => (
                <option key={t} value={t}>{tr(t)}</option>
              ))}
            </Select>
          </div>

          {tab === 'Overview' && (
            <div className="mt-3">
              <div className="text-[0.75rem] font-bold text-gray-700 mb-2"><T>Activity Summary</T></div>
              <div className="grid grid-cols-4 gap-1.5">
                {SUMMARY.map((s) => (
                  <div key={s.label} className="border border-gray-100 rounded px-1.5 py-1.5 text-center">
                    <div className="text-[0.625rem] max-sm:text-[0.75rem] uppercase text-gray-500 font-medium leading-tight">{s.label}</div>
                    <div className="text-[0.75rem] font-bold text-gray-800 mt-0.5">{s.value}</div>
                    {s.sub && <div className="text-[0.625rem] max-sm:text-[0.75rem] text-gray-500">{s.sub}</div>}
                  </div>
                ))}
              </div>

              <div className="flex items-center justify-between mt-4 mb-1.5">
                <div className="text-[0.75rem] font-bold text-gray-700"><T>Recent Activities</T></div>
                <Link to={`/admin/devotees/${dev.id}`} className="text-[0.6875rem] font-semibold text-maroon-600 hover:underline"><T>View full profile →</T></Link>
              </div>
              <div className="divide-y divide-gray-100">
                {recent.map((r, i) => {
                  const Icon = r.icon
                  return (
                    <div key={i} className="flex items-center gap-1.5 py-1.5">
                      <div className={`w-5 h-5 rounded-full grid place-items-center shrink-0 ${r.tone}`}><Icon size={10} /></div>
                      <div className="min-w-0 flex-1"><div className="text-[0.6875rem] font-semibold text-gray-800 leading-tight">{r.title}</div><div className="text-[0.625rem] max-sm:text-[0.75rem] text-gray-400 truncate">{r.sub}</div></div>
                      <div className="text-right shrink-0"><div className="text-[0.625rem] max-sm:text-[0.75rem] text-gray-500 whitespace-nowrap">{fmtDate(r.date)}</div><div className="text-[0.6875rem] font-bold text-gray-700">{canSeeAmounts ? inr(r.amount) : '—'}</div></div>
                      <ChevronRight size={11} className="text-gray-300 shrink-0" />
                    </div>
                  )
                })}
                {recent.length === 0 && <div className="py-4 text-center text-gray-500 text-xs"><T>No recent activities.</T></div>}
              </div>
            </div>
          )}

          {tab === 'Pooja History' && (
            <DrawerTable cols={['Booking ID', 'Pooja', 'Plan', 'Date', 'Amount', 'Status']} empty={tr("No pooja bookings.")}>
              {bookings.map((b) => (
                <tr key={b.booking_code} className="hover:bg-gray-50/60">
                  <td className="px-3 py-2.5 font-mono text-[0.71875rem] text-gray-500">{b.booking_code}</td>
                  <td className="px-3 py-2.5 font-semibold text-gray-800">{tr(b.pooja)}</td>
                  <td className="px-3 py-2.5"><Pill tone={PLAN_TONE[b.plan] || 'gray'}>{b.plan ? tr(b.plan) : '—'}</Pill></td>
                  <td className="px-3 py-2.5 text-gray-500 text-[0.75rem]">{fmtDate(b.scheduled_date)}</td>
                  <td className="px-3 py-2.5 font-semibold text-gray-800">{canSeeAmounts ? inr(b.amount) : '—'}</td>
                  <td className="px-3 py-2.5"><Pill tone={statusPill(b.status)}>{tr(b.status)}</Pill></td>
                </tr>
              ))}
            </DrawerTable>
          )}

          {tab === 'Donation History' && (
            <DrawerTable cols={['Receipt', 'Category', 'Type', 'Amount', 'Date']} empty={tr("No donations.")}>
              {donations.map((x) => (
                <tr key={x.receipt_no} className="hover:bg-gray-50/60">
                  <td className="px-3 py-2.5 font-mono text-[0.71875rem] text-maroon-600">{x.receipt_no}</td>
                  <td className="px-3 py-2.5 text-gray-700">{tr(x.fund)}</td>
                  <td className="px-3 py-2.5 text-gray-500">{tr(x.type)}</td>
                  <td className="px-3 py-2.5 font-semibold text-emerald-700">{canSeeAmounts ? inr(x.amount) : '—'}</td>
                  <td className="px-3 py-2.5 text-gray-500 text-[0.75rem]">{fmtDate(x.date)}</td>
                </tr>
              ))}
            </DrawerTable>
          )}

          {tab === 'Other Activities' && (
            <DrawerTable cols={[tr('Type'), tr('Detail'), tr('Amount'), tr('Date')]} empty={tr("No other activities.")}>
              {[...annadanam.map((a) => ({ k: 'an' + a.code, type: tr('Annadanam'), detail: `${a.plates} ${tr('Beneficiaries')} · ${a.occasion ? tr(a.occasion) : ''}`, amount: a.amount, date: a.date })),
                ...auction.map((a) => ({ k: 'au' + a.code, type: tr('Auction'), detail: tr(a.item), amount: a.amount, date: a.date }))].map((r) => (
                <tr key={r.k} className="hover:bg-gray-50/60">
                  <td className="px-3 py-2.5 font-semibold text-gray-800">{r.type}</td>
                  <td className="px-3 py-2.5 text-gray-600">{r.detail}</td>
                  <td className="px-3 py-2.5 font-semibold text-gray-800">{canSeeAmounts ? inr(r.amount) : '—'}</td>
                  <td className="px-3 py-2.5 text-gray-500 text-[0.75rem]">{fmtDate(r.date)}</td>
                </tr>
              ))}
            </DrawerTable>
          )}
        </div>

        <div className="px-4 py-2 border-t border-gray-100 flex gap-2 sticky bottom-0 bg-white print:hidden">
          <PrintMobileToggle className="text-xs" />
          <button type="button" onClick={() => printDevoteeSection(dev, stats, temple, tab, { bookings, donations, annadanam, auction }, canSeeAmounts, lang, showMobile)} className="btn-outline flex-1 justify-center text-xs py-1.5"><Printer size={12} />{' '}<T>Print</T></button>
          <button type="button" onClick={onClose} className="btn-maroon flex-1 justify-center text-xs py-1.5"><T>Close</T></button>
        </div>

        {/* Print-only Devotee Summary - Hidden on screen via CSS, visible only when printing */}
        <div id="print-area" className="hidden">
          <div style={{ width: '170mm', margin: '0 auto', fontFamily: 'Arial, sans-serif', color: '#000', lineHeight: '1.8' }}>

            {/* Temple Header - No Border */}
            <div style={{ padding: '15px 20px', marginBottom: '25px', textAlign: 'center' }}>
              <img src="/images/temple-logo.png" alt={templeHeading(temple, lang).title} style={{ width: '70px', height: '70px', borderRadius: '50%', marginBottom: '10px', objectFit: 'cover' }} onError={(e) => e.target.style.display = 'none'} />
              <TempleHeading nameStyle={{ fontWeight: 'bold', fontSize: '22px', marginBottom: '3px' }} placeStyle={{ fontSize: '15px', marginBottom: '5px' }} />
              <div style={{ fontSize: '14px', color: '#333' }}>{(lang === 'te' && temple?.addressTe) || temple?.address || tr('Dwarkapuri Colony, Punjagutta, Hyderabad, Telangana')}</div>
            </div>

            {/* Devotee Details - Bordered with Title */}
            <div style={{ border: '2px solid #000', marginBottom: '20px' }}>
              <div style={{ background: '#f5f5f5', borderBottom: '2px solid #000', padding: '12px 20px', textAlign: 'center' }}>
                <div style={{ fontWeight: 'bold', fontSize: '18px', textTransform: 'uppercase', letterSpacing: '2px' }}>{tr('Devotee Summary')}</div>
                <div style={{ fontSize: '13px', color: '#555', marginTop: '5px' }}>{tr('ID')}: {dev.code}</div>
              </div>
              <table style={{ width: '100%', fontSize: '16px', borderCollapse: 'collapse' }}>
                <tbody>
                  <tr><td style={{ padding: '12px 20px', color: '#555', width: '150px', borderBottom: '1px solid #ddd' }}>{tr('Name')}:</td><td style={{ padding: '12px 20px', fontWeight: '600', borderBottom: '1px solid #ddd' }}>{personName(dev, lang)}</td></tr>
                  {showMobile && <tr><td style={{ padding: '12px 20px', color: '#555', borderBottom: '1px solid #ddd' }}>{tr('Phone')}:</td><td style={{ padding: '12px 20px', borderBottom: '1px solid #ddd' }}>{dev.mobile || '—'}</td></tr>}
                  <tr><td style={{ padding: '12px 20px', color: '#555', borderBottom: '1px solid #ddd' }}>{tr('Email')}:</td><td style={{ padding: '12px 20px', borderBottom: '1px solid #ddd' }}>{dev.email || '—'}</td></tr>
                  <tr><td style={{ padding: '12px 20px', color: '#555', borderBottom: '1px solid #ddd' }}>{tr('City')}:</td><td style={{ padding: '12px 20px', borderBottom: '1px solid #ddd' }}>{dev.city || '—'}</td></tr>
                  <tr><td style={{ padding: '12px 20px', color: '#555', borderBottom: '1px solid #ddd' }}>{tr('Registered On')}:</td><td style={{ padding: '12px 20px', borderBottom: '1px solid #ddd' }}>{fmtDate(dev.registered_on)}</td></tr>
                  <tr><td style={{ padding: '12px 20px', color: '#555' }}>{tr('Status')}:</td><td style={{ padding: '12px 20px', fontWeight: '600' }}>{tr(dev.status)}</td></tr>
                </tbody>
              </table>
            </div>

            {/* Activity Summary - Bordered */}
            <div style={{ border: '2px solid #000', marginBottom: '25px' }}>
              <div style={{ background: '#f5f5f5', borderBottom: '2px solid #000', padding: '12px 20px', textAlign: 'center' }}>
                <div style={{ fontWeight: 'bold', fontSize: '18px', textTransform: 'uppercase', letterSpacing: '2px' }}>{tr('Activity Summary')}</div>
              </div>
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead>
                  <tr>
                    <th style={{ borderRight: '1px solid #ccc', borderBottom: '1px solid #ccc', padding: '15px 10px', fontSize: '14px', fontWeight: '600' }}>{tr('Pooja Bookings')}</th>
                    <th style={{ borderRight: '1px solid #ccc', borderBottom: '1px solid #ccc', padding: '15px 10px', fontSize: '14px', fontWeight: '600' }}>{tr('Donations')}</th>
                    <th style={{ borderRight: '1px solid #ccc', borderBottom: '1px solid #ccc', padding: '15px 10px', fontSize: '14px', fontWeight: '600' }}>{tr('Annadanam')}</th>
                    <th style={{ borderBottom: '1px solid #ccc', padding: '15px 10px', fontSize: '14px', fontWeight: '600' }}>{tr('Auction')}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td style={{ borderRight: '1px solid #ccc', padding: '20px 10px', textAlign: 'center', fontWeight: 'bold', fontSize: '28px' }}>{stats.bookings?.count || 0}</td>
                    <td style={{ borderRight: '1px solid #ccc', padding: '20px 10px', textAlign: 'center', fontWeight: 'bold', fontSize: '28px' }}>{stats.donations?.count || 0}</td>
                    <td style={{ borderRight: '1px solid #ccc', padding: '20px 10px', textAlign: 'center', fontWeight: 'bold', fontSize: '28px' }}>{stats.annadanam?.persons || 0}</td>
                    <td style={{ padding: '20px 10px', textAlign: 'center', fontWeight: 'bold', fontSize: '28px' }}>{stats.auction?.count || 0}</td>
                  </tr>
                </tbody>
              </table>
            </div>

            {/* Footer - No Border */}
            <div style={{ padding: '20px', textAlign: 'center' }}>
              <div style={{ fontWeight: '600', fontSize: '18px', color: '#000' }}>|| {tr('Om Shri Sai Ram')} ||</div>
              <div style={{ fontSize: '13px', color: '#000', marginTop: '10px' }}>{tr('This is a computer-generated summary.')}</div>
              <div style={{ fontSize: '13px', color: '#000', marginTop: '5px' }}>{tr('Printed on')}: {stamp(new Date().toLocaleDateString('en-GB', { timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', year: 'numeric' }))}</div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

function Meta({ label, value, wide }) {
  value = typeof value === 'string' ? teText(value) : value

  return (
    <div className={wide ? 'col-span-2' : ''}>
      <div className="text-[0.6875rem] text-gray-400 mb-0.5">{label}</div>
      <div className="text-[0.8125rem] text-gray-800 font-medium">{value ?? '—'}</div>
    </div>
  )
}
function DrawerTable({ cols, children, empty }) {
  const body = React.Children.toArray(children)
  return (
    <div className="mt-4 border border-gray-100 rounded-xl overflow-hidden">
      <div className="overflow-x-auto overflow-y-auto max-h-[50vh]">
        <table className="w-full text-sm">
          <thead className="sticky top-0 z-10"><tr className="bg-gray-50 text-left text-[0.65625rem] uppercase tracking-wide text-gray-700">{cols.map((c) => <th key={c} className="px-3 py-2.5 font-semibold whitespace-nowrap border-b border-gray-200">{tr(c)}</th>)}</tr></thead>
          <tbody className="divide-y divide-gray-100 bg-white">{body.length ? body : <tr><td colSpan={cols.length} className="px-3 py-8 text-center text-gray-600">{empty}</td></tr>}</tbody>
        </table>
      </div>
    </div>
  )
}
