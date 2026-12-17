import React, { useEffect, useState, useCallback } from 'react'
import { useParams, useNavigate, useLocation, Link } from 'react-router-dom'
import {
  ArrowLeft, Printer, User, Landmark, IndianRupee, CreditCard, ClipboardList,
  Ticket, Calendar, CalendarDays, Tag, CheckCircle2, UserCog, Clock, XCircle, AlertCircle,
} from 'lucide-react'
import { PageTitle, fmtDate, fmtStamp } from '../../components/admin/ui.jsx'
import { LoadingBlock, ErrorBlock } from '../../components/common/states.jsx'
import { TicketShell, TF } from '../../components/admin/BookingTicket.jsx'
import { PoojaHistoryAPI, getErrorMessage } from '../../api/client.js'
import { PrintMobileToggle, usePrintMobile } from '../../components/admin/PrintMobile.jsx'
import { T, tr, personName, useLang, stamp, teText, clock12 } from '../../i18n/LanguageContext.jsx'

const money2 = (n) => Number(n || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const shortPooja = (name) => (name || '').replace(/^Shri Shirdi Sai Baba\s+/i, '').split(' ').slice(-1)[0]
const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x }
const weekday = (d) => (d ? stamp(new Date(d).toLocaleDateString('en-US', { timeZone: 'Asia/Kolkata', weekday: 'long' })) : '')
const modeLabel = (m) => tr(m === 'UPI' || m === 'UPI/QR Code' || m === 'Online' ? 'Online' : (m || 'Cash'))
function durDays(pl) { const n = (pl?.plan_name || '').toLowerCase(); if (n.includes('life')) return null; if (pl?.duration_days) return pl.duration_days; if (n.includes('monthly')) return 30; if (n.includes('year')) return 365; return 1 }
// Same validity as Booking Details (2026-12-08): the booking's own end date wins — a festival plan
// joined mid-festival ends with the festival; else the plan's length from the pooja date.
function validityRange(pl, from, until) { if (until && from) { const d = Math.round((new Date(until) - new Date(from)) / 86400000) + 1; return `${d} ${tr(d > 1 ? 'Days' : 'Day')} (${fmtDate(from)} ${tr('to')} ${fmtDate(until)})` } const d = durDays(pl); if (d === null || !from) return tr('Lifetime'); const to = addDays(from, d - 1); return `${d} ${tr(d > 1 ? 'Days' : 'Day')} (${fmtDate(from)} ${tr('to')} ${fmtDate(to)})` }
// Completion (Completed | Ongoing | Cancelled) sets the colour and wording — it always said "completed" (2026-12-08)
const DONE_TONE = {
  Completed: { box: 'bg-emerald-50 border-emerald-200', text: 'text-emerald-700', icon: CheckCircle2, note: 'Pooja Completed Successfully' },
  Cancelled: { box: 'bg-red-50 border-red-200', text: 'text-red-700', icon: XCircle, note: 'This booking was cancelled.' },
  Ongoing: { box: 'bg-amber-50 border-amber-200', text: 'text-amber-700', icon: AlertCircle, note: 'Pooja not yet performed.' },
}
const validityShort = (pl) => { const n = (pl?.plan_name || '').toLowerCase(); if (n.includes('daily')) return tr('1 Day'); if (n.includes('monthly')) return tr('1 Month'); if (n.includes('life')) return tr('Lifetime'); if (n.includes('one')) return tr('One-Time'); if (n.includes('year')) return tr('1 Year'); return pl?.frequency || tr('Selected Date') }

export default function PoojaHistoryDetails() {
  const [showMobile] = usePrintMobile()   // "Show mobile number on print" — remembered on this computer
  const { lang } = useLang()
  const { id } = useParams()
  const nav = useNavigate()
  // Back to the list with the filters it was opened from (2026-12-08)
  const listUrl = '/admin/pooja-history' + (useLocation().state?.back || '')
  const [d, setD] = useState(null)
  const [loadErr, setLoadErr] = useState('')
  const load = useCallback(() => {
    setLoadErr('')
    PoojaHistoryAPI.detail(id).then(setD).catch((ex) => { setD(null); setLoadErr(getErrorMessage(ex, tr("Couldn't load this pooja record — check your connection and retry."))) })
  }, [id])
  useEffect(() => { load() }, [load])
  if (loadErr) return <ErrorBlock message={loadErr} onRetry={load} />
  if (!d) return <LoadingBlock />

  const dev = d.devotee || {}, plan = d.plan || {}, pr = d.poojari || {}
  const ticketNo = d.ticket_no || d.receipt_no
  const mode = modeLabel(d.payment_method)
  // From the raw method: the label is translated (and says "Online"), so the UTR row never showed
  const isUpi = ['UPI', 'UPI/QR Code', 'Online'].includes(d.payment_method)
  const validRange = validityRange(plan, d.scheduled_date, d.valid_until)
  const completed = d.completion === 'Completed'
  const tone = DONE_TONE[d.completion] || DONE_TONE.Ongoing
  const DoneIcon = tone.icon

  return (
    <div className="print-modal">
      <div className="text-[0.75rem] text-gray-400 mb-1 no-print"><Link to={listUrl} className="hover:text-maroon-600"><T>Pooja History</T></Link> › <span className="text-gray-500"><T>Pooja History Details</T></span></div>
      <div className="no-print"><PageTitle title={tr("Pooja History Details")} actions={<button onClick={() => nav(listUrl)} className="btn-outline !py-2.5"><ArrowLeft size={15} />{' '}<T>Back to Pooja History List</T></button>} /></div>

      {/* Final status only — Booking ID / ticket / dates are on the ticket and in section 3 (2026-12-08) */}
      <div className="mb-5 flex no-print">
        <div className={`flex items-center gap-3 border rounded-lg px-4 py-2 ${tone.box}`}>
          <DoneIcon size={26} className={tone.text} />
          <div><div className="text-[0.6875rem] text-gray-500"><T>Final Status</T></div><div className={`text-[0.9375rem] font-extrabold leading-none ${tone.text}`}>{tr((d.completion || '').toUpperCase())}</div><div className="text-[0.625rem] max-sm:text-[0.75rem] text-gray-400 mt-0.5">{tr(tone.note)}</div></div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {/* Left column */}
        <div className="space-y-5">
          <Section n="1" icon={User} title={tr("Devotee Details")}>
            <Row label={tr("Devotee Name")} value={personName(dev, lang)} />
            <Row label={tr("Mobile Number")} value={dev.mobile} />
            <Row label={tr("Email (if any)")} value={dev.email || '—'} />
          </Section>
          <Section n="2" icon={Landmark} title={tr("Pooja & Plan Details")}>
            <Row label={tr("Pooja Name")} value={d.pooja_name} />
            <Row label={tr("Plan")} value={`${tr(plan.plan_name || '')} ${tr(shortPooja(d.pooja_name))}`} />
            <Row label={tr("Plan Type")} value={plan.plan_name} />
            <Row label={tr("Rate Type")} value={plan.rate_type} />
            <Row label={tr("Plan Description")} value={`${tr(plan.plan_name || '')} ${tr(d.pooja_name || '')} ${tr('for')} ${tr(validityShort(plan))}`.trim()} />
          </Section>
          <Section n="3" icon={CalendarDays} title={tr("Booking & Validity Details")}>
            <Row label={tr("Pooja Date")} value={`${fmtDate(d.scheduled_date)} (${weekday(d.scheduled_date)})`} />
            <Row label={tr("Booking Date & Time")} value={fmtStamp(d.created_at)} />
            <Row label={tr("Validity")} value={validRange} />
            <Row label={tr("Completion Status")} value={<span className={`inline-flex items-center gap-1.5 font-semibold ${tone.text}`}><DoneIcon size={14} /> {tr(d.completion)}</span>} />
          </Section>
          {pr.name && (
            <Section n="4" icon={UserCog} title={tr("Poojari Details")}>
              <Row label={tr("Poojari Name")} value={personName(pr, lang)} />
              {completed && <div className="bg-emerald-50/60 border border-emerald-100 rounded-lg px-3.5 py-2.5 text-[0.78125rem] text-gray-600 flex items-center gap-2 mt-1"><CheckCircle2 size={15} className="text-emerald-600 shrink-0" />{' '}<T>Pooja was performed by the assigned Poojari.</T></div>}
            </Section>
          )}
        </div>

        {/* Right column */}
        <div className="space-y-5">
          <div id="print-area">
            <TicketShell code={d.booking_code} categories={d.category}>
              <TF icon={ClipboardList} label={tr("Booking ID")} value={d.booking_code} mono />
              <TF icon={Ticket} label={tr("Ticket Number")} value={ticketNo} mono />
              <TF icon={User} label={tr("Devotee")} value={personName(dev, lang)} sub={showMobile ? dev.mobile : undefined} />
              <TF icon={Landmark} label={tr("Pooja")} value={d.pooja_name} />
              <TF icon={CalendarDays} label={tr("Plan")} value={`${tr(plan.plan_name || '')} ${tr(shortPooja(d.pooja_name))}`} />
              <TF icon={Tag} label={tr("Plan Type")} value={plan.plan_name} />
            {d.time_slot && <TF icon={Clock} label={tr("Time Slot")} value={clock12(d.time_slot)} />}
              <TF icon={Calendar} label={tr("Pooja Date")} value={fmtDate(d.scheduled_date)} />
              <TF icon={CheckCircle2} label={tr("Status")} value={<span className={tone.text}>{tr(d.completion)}</span>} />
              <TF icon={IndianRupee} label={tr("Rate Type")} value={plan.rate_type} />
              <TF icon={IndianRupee} label={tr("Amount Paid (₹)")} value={money2(d.amount)} />
            </TicketShell>
          </div>

          <Section n="5" icon={IndianRupee} title={tr("Amount Details")}>
            <Row label={tr("Rate (₹)")} value={money2(plan.rate_amount)} />
            <div className="flex text-[0.84375rem] pt-1"><span className="text-maroon-700 font-bold w-44 shrink-0"><T>Total Amount Paid (₹)</T></span><span className="text-gray-400 mr-3">:</span><span className="text-maroon-700 font-extrabold">{money2(d.amount)}</span></div>
          </Section>
          <Section n="6" icon={CreditCard} title={tr("Payment Details")}>
            <Row label={tr("Payment Mode")} value={mode} />
            {isUpi && <Row label={tr("UTR / Transaction ID")} value={<span className="text-emerald-700 font-mono">{d.payment_ref}</span>} />}
            <Row label={tr("Payment Date & Time")} value={fmtStamp(d.created_at)} />
            {/* The real payment_status, as on Booking Details (2026-12-08) */}
            <Row label={tr("Payment Status")} value={d.payment_status === 'Paid'
              ? <span className="inline-flex items-center gap-1.5 text-emerald-700 font-semibold"><CheckCircle2 size={14} />{' '}<T>Payment Successful</T></span>
              : <span className={`inline-flex items-center gap-1.5 font-semibold ${d.payment_status === 'Failed' ? 'text-red-700' : 'text-amber-700'}`}><AlertCircle size={14} />{' '}{d.payment_status === 'Failed' ? tr('Payment failed') : tr('Payment Pending')}</span>} />
            {d.payment_status === 'Paid' && <div className="bg-emerald-50/60 border border-emerald-100 rounded-lg px-3.5 py-2.5 text-[0.78125rem] text-gray-600 flex items-center gap-2 mt-1"><CheckCircle2 size={15} className="text-emerald-600 shrink-0" /> {tr('Payment received successfully on')} {fmtStamp(d.created_at)}.</div>}
          </Section>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 justify-center mt-6 no-print">
        <PrintMobileToggle />
        <button onClick={() => window.print()} className="btn-outline"><Printer size={15} />{' '}<T>Print Ticket / Receipt</T></button>
      </div>
    </div>
  )
}

function Section({ n, icon: Icon, title, children }) {
  return <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-5"><div className="flex items-center gap-2 text-maroon-700 mb-4"><Icon size={18} /><h3 className="font-serif text-lg font-bold">{n}. {title}</h3></div><div className="space-y-3">{children}</div></div>
}
function Row({ label, value }) {
  value = typeof value === 'string' ? teText(value) : value

  return <div className="flex text-[0.84375rem]"><span className="text-gray-500 w-44 shrink-0">{label}</span><span className="text-gray-400 mr-3">:</span><span className="text-gray-800 font-medium">{value ?? '—'}</span></div>
}
