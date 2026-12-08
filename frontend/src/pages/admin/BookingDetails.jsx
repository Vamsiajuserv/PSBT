import React, { useEffect, useState, useCallback } from 'react'
import { useParams, useNavigate, useLocation, Link } from 'react-router-dom'
import {
  ArrowLeft, Printer, Download, User, Landmark, IndianRupee, CreditCard, ClipboardList,
  Ticket, Calendar, UserCheck, Building2, CheckCircle2, ShieldCheck, CalendarDays, Tag, Info, Clock,
} from 'lucide-react'
import { PageTitle, inr, fmtDate, fmtStamp } from '../../components/admin/ui.jsx'
import { LoadingBlock, ErrorBlock } from '../../components/common/states.jsx'
import { TicketShell, TF } from '../../components/admin/BookingTicket.jsx'
import { PoojaHistoryAPI } from '../../api/client.js'
import { useAuth } from '../../auth/AuthContext.jsx'
import { toast } from '../../components/common/Dialog.jsx'
import { T, tr, trLocal, personName, useLang, teText, clock12 } from '../../i18n/LanguageContext.jsx'
import { halfLabel } from '../../lib/halfSlots.js'
import { festTicketNote } from '../../lib/festivalPlan.js'
import { PrintMobileToggle, usePrintMobile } from '../../components/admin/PrintMobile.jsx'
import { statusChip } from '../../lib/bookingStatus.js'

const money2 = (n) => Number(n || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const shortPooja = (name) => (name || '').replace(/^Shri Shirdi Sai Baba\s+/i, '').split(' ').slice(-1)[0]
const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x }
const modeLabel = (m) => tr(m === 'UPI' || m === 'UPI/QR Code' || m === 'Online' ? 'Online' : (m || 'Cash'))
function durDays(pl) {
  const n = (pl?.plan_name || '').toLowerCase()
  if (n.includes('life')) return null
  if (pl?.duration_days) return pl.duration_days
  if (n.includes('monthly')) return 30
  if (n.includes('year')) return 365
  return 1
}
const validityShort = (pl) => { const n = (pl?.plan_name || '').toLowerCase(); if (n.includes('daily')) return tr('1 Day'); if (n.includes('monthly')) return tr('1 Month'); if (n.includes('life')) return tr('Lifetime'); if (n.includes('one')) return tr('One-Time'); if (n.includes('year')) return tr('1 Year'); return pl?.frequency || tr('Selected Date') }
// The booking's own end date wins — a festival plan joined mid-festival ends with the festival (2026-11-26)
function validityRange(pl, from, until) { if (until && from) { const d = Math.round((new Date(until) - new Date(from)) / 86400000) + 1; return `${d} ${tr(d > 1 ? 'Days' : 'Day')} (${fmtDate(from)} ${tr('to')} ${fmtDate(until)})` } const d = durDays(pl); if (d === null || !from) return tr('Lifetime'); const to = addDays(from, d - 1); return `${d} ${tr(d > 1 ? 'Days' : 'Day')} (${fmtDate(from)} ${tr('to')} ${fmtDate(to)})` }
const bookedBy = (u) => (u === 'admin' ? { name: tr('Administrator'), sub: tr('Super Admin') } : { name: u || '—', sub: tr('Staff') })

export default function BookingDetails() {
  const [showMobile] = usePrintMobile()   // "Show mobile number on print" — remembered on this computer
  const { lang } = useLang()
  const { id } = useParams()
  const nav = useNavigate()
  // Back to the list with the filters it was opened from (All bookings keeps them in the URL)
  const listUrl = '/admin/bookings' + (useLocation().state?.back || '')
  const { user } = useAuth()
  const [d, setD] = useState(null)
  const [loadErr, setLoadErr] = useState('')
  const load = useCallback(() => {
    setLoadErr('')
    PoojaHistoryAPI.detail(id).then(setD).catch((ex) => { setD(null); setLoadErr(ex?.detail || "Couldn't load this booking — check your connection and retry.") })
  }, [id])
  useEffect(() => { load() }, [load])
  if (loadErr) return <ErrorBlock message={loadErr} onRetry={load} />
  if (!d) return <LoadingBlock />

  const dev = d.devotee || {}
  const plan = d.plan || {}
  const bb = bookedBy(d.booked_by)
  const ticketNo = d.ticket_no || d.receipt_no
  const mode = modeLabel(d.payment_method)
  const isUpi = mode.includes('UPI')
  const validRange = validityRange(plan, d.scheduled_date, d.valid_until)
  const festNote = festTicketNote(d, fmtDate)

  return (
    <div className="print-modal">
      <div className="text-[0.75rem] text-gray-400 mb-1 no-print"><Link to={listUrl} className="hover:text-maroon-600"><T>Pooja Management</T></Link> › <Link to={listUrl} className="hover:text-maroon-600"><T>Bookings</T></Link> › <span className="text-gray-500"><T>Booking Details</T></span></div>
      <div className="no-print"><PageTitle title={tr("Booking Details")} actions={<>
        <button onClick={() => nav(listUrl)} className="btn-outline !py-2.5"><ArrowLeft size={15} />{' '}<T>Back to Bookings List</T></button>
      </>} /></div>

      {/* Summary strip */}
      <div className="bg-amber-50/40 border border-amber-100 rounded-xl px-5 py-4 mb-5 flex flex-wrap items-center gap-x-8 gap-y-4 no-print">
        <Meta icon={ClipboardList} label={tr("Booking ID")} value={<span className="font-mono">{d.booking_code}</span>} />
        <Meta icon={Ticket} label={tr("Ticket Number")} value={<span className="font-mono">{ticketNo}</span>} />
        <Meta icon={Calendar} label={tr("Booking Date")} value={fmtStamp(d.created_at)} />
        <Meta icon={UserCheck} label={tr("Booked By")} value={trLocal(bb.name) || personName(bb, lang)} sub={`(${tr(bb.sub)})`} />
        <Meta icon={Building2} label={tr("Booking Source")} value={d.source === 'Counter' ? tr('Counter Booking') : tr('Online Booking')} />
        <div className="ml-auto"><span className={`inline-flex items-center gap-1.5 text-[0.8125rem] font-bold border rounded-lg px-3 py-1.5 ${statusChip(d.status || 'Confirmed')}`}>{d.status === 'Completed' && <CheckCircle2 size={15} />} {tr((d.status || 'Confirmed').toUpperCase())}</span></div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {/* Left column */}
        <div className="space-y-5 no-print">
          <Section n="1" icon={User} title={tr("Devotee Details")}>
            <Row label={tr("Devotee Name")} value={personName(dev, lang)} />
            <Row label={tr("Mobile Number")} value={dev.mobile} />
            <Row label={tr("Email (if any)")} value={dev.email || '—'} />
          </Section>

          <Section n="2" icon={Landmark} title={tr("Pooja & Plan Details")}>
            <Row label={tr("Pooja Name")} value={d.pooja_name} />
            <Row label={tr("Plan")} value={`${tr(plan.plan_name || '')} ${tr(shortPooja(d.pooja_name))}`} />
            <Row label={tr("Plan Type")} value={tr(plan.plan_name)} />
            <Row label={tr("Rate Type")} value={tr(plan.rate_type)} />
            <Row label={tr("Validity")} value={validRange} />
            {(d.perform_dates || '').includes(',') && <Row label={tr("Pooja dates")} value={d.perform_dates.split(',').map((x) => fmtDate(x)).join(' · ')} />}
            <Row label={tr("Plan Description")} value={`${tr(plan.plan_name || '')} ${tr(d.pooja_name || '')} ${tr('for')} ${tr(validityShort(plan))}`.trim()} />
          </Section>

          <Section n="3" icon={IndianRupee} title={tr("Amount Details")}>
            <Row label={tr("Rate (₹)")} value={money2(plan.rate_amount)} />
            <div className="flex text-[0.84375rem] pt-1"><span className="text-maroon-700 font-bold w-44 shrink-0"><T>Total Amount Paid (₹)</T></span><span className="text-gray-400 mr-3">:</span><span className="text-maroon-700 font-extrabold">{money2(d.amount)}</span></div>
          </Section>

          <Section n="4" icon={CreditCard} title={tr("Payment Details")}>
            <Row label={tr("Payment Mode")} value={mode} />
            {isUpi && <Row label={tr("UTR / Transaction ID")} value={<span className="text-emerald-700 font-mono">{d.payment_ref}</span>} />}
            <Row label={tr("Payment Date & Time")} value={fmtStamp(d.created_at)} />
            <Row label={tr("Payment Status")} value={<span className="inline-flex items-center gap-1.5 text-emerald-700 font-semibold"><CheckCircle2 size={14} />{' '}<T>Payment Successful</T></span>} />
            <div className="bg-emerald-50/60 border border-emerald-100 rounded-lg px-3.5 py-2.5 text-[0.78125rem] text-gray-600 flex items-center gap-2 mt-1"><CheckCircle2 size={15} className="text-emerald-600 shrink-0" />{' '}<T>Payment has been received successfully.</T></div>
          </Section>
        </div>

        {/* Right — ticket */}
        <div id="print-area">
          <TicketShell code={d.booking_code} categories={d.category}>
            <TF icon={ClipboardList} label={tr("Booking ID")} value={d.booking_code} mono />
            <TF icon={Ticket} label={tr("Ticket Number")} value={ticketNo} mono />
            <TF icon={User} label={tr("Devotee")} value={personName(dev, lang)} sub={showMobile ? dev.mobile : undefined} />
            <TF icon={Landmark} label={tr("Pooja")} value={d.pooja_name} />
            <TF icon={CalendarDays} label={tr("Plan")} value={`${tr(plan.plan_name || '')} ${tr(shortPooja(d.pooja_name))}`} />
            <TF icon={Tag} label={tr("Plan Type")} value={tr(plan.plan_name)} />
            {d.time_slot && <TF icon={Clock} label={tr("Time Slot")} value={clock12(d.time_slot)} />}
            {d.batch_slot && <TF icon={Clock} label={tr("Pooja slot")} value={halfLabel(d.batch_slot)} />}
            <TF icon={Calendar} label={tr("Booking Date")} value={fmtDate(d.created_at)} sub={fmtStamp(d.created_at).split(', ')[1]} />
            <TF icon={ShieldCheck} label={tr("Validity")} value={tr(validityShort(plan))} sub={validRange.includes('(') ? validRange.slice(validRange.indexOf('(')) : ''} />
            {festNote && <TF icon={CalendarDays} label={tr("Festival plan")} value={festNote} wide />}
            <TF icon={IndianRupee} label={tr("Rate Type")} value={tr(plan.rate_type)} />
            <TF icon={IndianRupee} label={tr("Amount Paid (₹)")} value={money2(d.amount)} />
            <TF icon={CreditCard} label={tr("Payment Mode")} value={mode} />
            <TF icon={Ticket} label={tr("UTR / Transaction ID")} value={isUpi ? <span className="text-emerald-700 font-mono text-[0.75rem]">{d.payment_ref}</span> : '—'} />
            <TF icon={Calendar} label={tr("Payment Date & Time")} value={fmtStamp(d.created_at)} />
            <TF icon={CheckCircle2} label={tr("Payment Status")} value={<span className="inline-flex items-center gap-1 text-[0.75rem] font-semibold text-emerald-700"><CheckCircle2 size={12} />{' '}<T>Payment Successful</T></span>} />
          </TicketShell>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 justify-center mt-6 no-print">
        <PrintMobileToggle />
        <button onClick={() => window.print()} className="btn-outline"><Printer size={15} />{' '}<T>Print Ticket / Receipt</T></button>
        <button onClick={() => window.print()} className="btn-outline"><Download size={15} />{' '}<T>Download PDF</T></button>
        <button onClick={() => nav(listUrl)} className="btn-maroon"><ArrowLeft size={15} />{' '}<T>Back to Bookings List</T></button>
      </div>
      <div className="mt-4 flex items-center gap-2 text-[0.8125rem] text-gray-500 bg-blue-50/60 border border-blue-100 rounded-lg px-4 py-2.5 no-print"><ShieldCheck size={15} className="text-blue-500" />{' '}<T>All bookings are subject to temple rules and availability.</T></div>
    </div>
  )
}

function Meta({ icon: Icon, label, value, sub }) {
  value = typeof value === 'string' ? teText(value) : value

  return (
    <div className="flex items-center gap-2.5">
      <Icon size={18} className="text-maroon-500 shrink-0" />
      <div><div className="text-[0.6875rem] text-gray-400">{label}</div><div className="text-[0.8125rem] text-gray-800 font-semibold">{value}{sub && <span className="text-gray-400 font-normal"> {sub}</span>}</div></div>
    </div>
  )
}
function Section({ n, icon: Icon, title, children }) {
  return (
    <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-5">
      <div className="flex items-center gap-2 text-maroon-700 mb-4"><Icon size={18} /><h3 className="font-serif text-lg font-bold">{n}. {title}</h3></div>
      <div className="space-y-3">{children}</div>
    </div>
  )
}
function Row({ label, value }) {
  value = typeof value === 'string' ? teText(value) : value

  return <div className="flex text-[0.84375rem]"><span className="text-gray-500 w-44 shrink-0">{label}</span><span className="text-gray-400 mr-3">:</span><span className="text-gray-800 font-medium">{value ?? '—'}</span></div>
}
