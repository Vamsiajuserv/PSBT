import React, { useEffect, useMemo, useRef, useState } from 'react'
import { inr as inrShared } from '../../components/admin/ui.jsx'
import { useNavigate, useOutletContext } from 'react-router-dom'
import {
  Printer, Plus, Receipt as ReceiptIcon, Search, User, X, IndianRupee, Loader2, AlertTriangle, Clock,
  Check, Flame, CalendarDays, Moon, Car, ShieldCheck, FileText, RotateCcw, CheckCircle2, ChevronDown, ChevronUp, UserPlus, CalendarPlus,
} from 'lucide-react'
import { PageHeader } from '../../components/common/UI.jsx'
import { TicketShell, TF } from '../../components/admin/BookingTicket.jsx'
import { Combobox, CountryCodeSelect, getCountryDigits } from '../../components/common/Field.jsx'
import { PoojasAPI, DevoteesAPI, BookingsAPI, FestivalsAPI, AlmanacAPI, getErrorMessage } from '../../api/client.js'
import { useAuth } from '../../auth/AuthContext.jsx'
import { canAccessKey } from '../../auth/access.js'
import PaymentQr from '../../components/common/PaymentQr.jsx'
import { toast, confirmDialog } from '../../components/common/Dialog.jsx'
import usePickList from '../../hooks/usePickList.js'
import { T, tr, useLang, personName, stamp, teTerm, clock12 } from '../../i18n/LanguageContext.jsx'
import { sanitizePhone, sanitizeName, validatePhone, sanitizeVehicle, validateName } from '../../lib/validation.js'
import { GOTHRAMS, NAKSHATRAMS, RASHIS } from '../../lib/sankalpam.js'
import { planValidUntil, planSpan, addDaysISO } from '../../lib/planTerms.js'
import { festDaysLeftMsg, festTicketNote } from '../../lib/festivalPlan.js'
import { useActivePlans, activeTag } from '../../lib/activePlans.js'
import ParticipantsInput from '../../components/common/ParticipantsInput.jsx'
import { slotIsOver, slotPeriod, isRange, isTempleHours, NOTE_VEHICLE, closedSlotMsg } from '../../lib/slots.js'
import { PrintMobileToggle, usePrintMobile } from '../../components/admin/PrintMobile.jsx'
import { halfLabel, halfRange, halfPeriod, PERIODS } from '../../lib/halfSlots.js'

// ── Constants ──
const CATS = ['All', 'Daily', 'Monthly', 'Long-Term', 'Occasion', 'Festival', 'Vehicle']


// ── Utility Functions ──
const inr = (n) => '₹ ' + inrShared(n).slice(1)   // the shared rule: paise shown as 2 decimals, Indian grouping (QA 2026-12-13)
const todayISO = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' }) // Returns YYYY-MM-DD in IST
const stampNow = () => stamp(new Date().toLocaleString('en-GB', { timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: true }))
const fmtDate = (d) => {
  if (!d) return '—'
  const date = new Date(d)
  if (isNaN(date.getTime())) return '—'
  return date.toLocaleDateString('en-GB', { timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', year: 'numeric' })
}


// Plans tied to Pournami (e.g. Sai Vratam) are booked only on almanac Pournami days.
const isPournamiPlan = (item) => item?.tithi_type === 'Pournami'

// Date and validity shown for a pooja in the live booking panel
const cartLineWhen = (item, festEnd) => {
  // Counter lines are for today only (2026-12-10: Monthly / Life Long no longer start tomorrow here)
  const from = item.scheduled_date || todayISO()
  const day = from === todayISO() ? tr('Today') : stamp(fmtDate(from))
  const pournami = isPournamiPlan(item) ? ` (${tr('Pournami')})` : ''
  let end = planValidUntil(item, from)
  if (festEnd && end && end > festEnd) end = festEnd     // a festival plan ends with the festival (client, 2026-11-26)
  if (end === null) return `${day}${pournami} · ${tr('Lifetime')}`
  if (end !== from) return `${day}${pournami} – ${stamp(fmtDate(end))}`
  return `${day}${pournami}`
}

// Validity text for one billed line (lifetime / monthly / yearly plans only)
const lineValidity = (l) => {
  const b = l.booking || {}
  const pn = (l.plan_name || b.plan_name || '').toLowerCase()
  if (pn.includes('life')) return tr('Lifetime')
  if (pn.includes('month') || pn.includes('year')) {
    const from = stamp(fmtDate(b.scheduled_date || l.scheduled_date || todayISO()))
    return `${from} → ${b.valid_until ? stamp(fmtDate(b.valid_until)) : tr('As per plan')}`
  }
  return null
}

const validityRange = (plan, fromDate) => {
  const from = fromDate || todayISO()
  const end = planValidUntil(plan, from)
  if (end === null) return tr('Lifetime')
  return `${stamp(fmtDate(from))} ${tr('to')} ${stamp(fmtDate(end))}`
}

const calcExpiry = (bookedDate, planName) => {
  if (!bookedDate) return null
  const d = new Date(bookedDate)
  if (isNaN(d.getTime())) return null
  const pn = (planName || '').toLowerCase()
  if (pn.includes('life')) return tr('Lifetime')
  if (pn.includes('year')) { d.setFullYear(d.getFullYear() + 1); return fmtDate(d) }
  if (pn.includes('monthly') || pn.includes('month')) { d.setDate(d.getDate() + 30); return fmtDate(d) }
  return null
}

// Fixed pooja timings (Pooja Master): the slot this line keeps on `date` — its current
// one while still open, else the first open slot ('' when today's are all over).
// Counter Billing is strictly TODAY for every pooja (client, 2026-12-10): Monthly / Life Long plans no
// longer start tomorrow once their time is over — like every other pooja they go to Advance Booking.
const openSlotsOf = (item, date) => (item.time_slots || []).filter((s) => !slotIsOver(s, date))
// Today's time for this pooja is over (every fixed time has started / every range has ended). Pournami
// plans have their own note (counterPournamiBlock).
const overToday = (item) => !isPournamiPlan(item) && (item?.time_slots || []).length > 0
  && openSlotsOf(item, todayISO()).length === 0
// The tile's note, and the cart / server's one naming the pooja and its time
const OVER_NOTE = "Today's time for this pooja is over — book it in Advance Booking."
const overMsg = (item) => {
  const times = (item.time_slot ? [item.time_slot] : (item.time_slots || [])).map(clock12).join(', ')
  return tr("Today's time for {name} is over — book it in Advance Booking.")
    .replace('{name}', `${teTerm(item.pooja_name || '')}${times ? ` (${times})` : ''}`)
}
// Pooja search: case, spaces and hyphens ignored; a category word also finds its poojas —
// "long term" / "lifelong" → Long-Term, "occasional" / "special" → Occasion (2026-12-10)
const squash = (s) => String(s || '').toLowerCase().replace(/[\s\-_/]+/g, '')
const CAT_WORDS = { 'Long-Term': ['longterm', 'lifelong', 'life'], Occasion: ['occasion', 'occasional', 'special'] }
const searchText = (s) => squash(`${s.pooja_name} ${s.name_te || ''} ${s.plan_name} ${s.category || ''} ${(CAT_WORDS[s.category] || []).join(' ')}`)
const matchesQuery = (s, q) => { const k = squash(q); return !k || searchText(s).includes(k) }
const pickSlot = (item, date) => {
  const open = openSlotsOf(item, date)
  return open.includes(item.time_slot) ? item.time_slot : (open[0] || '')
}
// Lines whose date the operator can change (see BookingItemDetails); the rest are for today
// Today is Pournami but this plan's fixed time is over (Sai Vratam after 9:00 AM) → today is not
// offered; the line says the slot expired and to book the next Pournami in advance (client, 2026-11-25)
const tithiTodayOver = (item) => (item?.time_slots || []).length > 0 && item.time_slots.every((s) => slotIsOver(s, todayISO()))
// Counter Billing books a Pournami plan only for TODAY — on a Pournami day before its time.
// Otherwise it is refused with a note to book the next Pournami from Advance Booking (client, 2026-11-25).
const pournamiChoicesFor = (item, dates) => (tithiTodayOver(item) ? [] : dates.filter((d) => d.event_date === todayISO()))
const pournamiExpiredFor = (item, dates) => tithiTodayOver(item) && dates.some((d) => d.event_date === todayISO())
const counterPournamiBlock = (item, dates) => {
  if (!dates.length) return tr('Pournami dates could not be loaded. Refresh the page.')
  const t = todayISO()
  const next = dates.find((d) => d.event_date > t)
  // One message for both cases — not a Pournami today, or its time is over (client, 2026-11-26)
  const closed = closedSlotMsg(item.pooja_name, item.time_slots, next ? stamp(fmtDate(next.event_date)) : '')
  if (!dates.some((d) => d.event_date === t) || tithiTodayOver(item)) return closed
  return null
}
// Counter Billing books TODAY's poojas only (client, 2026-11-26): a festival outside its window → this
// message; a time that is over today → overMsg; future dates go through Advance Booking.
const closedMsg = (item) => closedSlotMsg(item.pooja_name, item.time_slots)
const slotLabel = (s) => (isTempleHours(s) ? `${tr('Temple hours')} ${clock12(s)}` : clock12(s))

// Determine if pooja requires additional booking details
const requiresBookingDetails = (category, planName) => {
  if (category === 'Monthly' || category === 'Festival' || category === 'Occasion' || category === 'Long-Term') return true
  const pn = (planName || '').toLowerCase()
  if (pn.includes('life') || pn.includes('year') || pn.includes('monthly')) return true
  return false
}

// ── Main Component ──
export default function Counter() {
  const { lang } = useLang()
  const { role } = useOutletContext()
  // No "view-only" mode here (2026-12-08): access.js keeps Accountant / Committee off this screen
  const { user } = useAuth()
  const navigate = useNavigate()
  const canAdvance = canAccessKey(user, 'bookings/new')


  // ── Pooja Catalogue ──
  const [catalog, setCatalog] = useState([])
  const [sevaQ, setSevaQ] = useState('')
  const [catalogErr, setCatalogErr] = useState('')

  // Reloaded whenever the window comes back into view, so a pooja / plan switched off elsewhere
  // disappears from the tiles (2026-12-10); the server refuses it anyway.
  const [catalogRev, setCatalogRev] = useState(0)
  useEffect(() => {
    const again = () => { if (document.visibilityState === 'visible') setCatalogRev((n) => n + 1) }
    window.addEventListener('focus', again)
    document.addEventListener('visibilitychange', again)
    return () => { window.removeEventListener('focus', again); document.removeEventListener('visibilitychange', again) }
  }, [])
  // A minute tick: a pooja whose time passes while the screen is open greys out on its own
  const [, setClockTick] = useState(0)
  useEffect(() => {
    const t = setInterval(() => setClockTick((n) => n + 1), 30000)
    return () => clearInterval(t)
  }, [])
  useEffect(() => {
    PoojasAPI.list()
      .then((r) => {
        const flat = []
        for (const p of (r.items || [])) {
          for (const pl of (p.plans || [])) {
            flat.push({
              key: `${p.id}-${pl.id}`,
              pooja_id: p.id, pooja_name: p.name, name_te: p.name_te, category: p.category,
              plan_id: pl.id, plan_name: pl.plan_name, tithi_type: pl.tithi_type,
              time_slots: Array.isArray(pl.time_slots) ? pl.time_slots : [],
              committee: !!pl.committee_decided,
              fee: pl.fee == null ? null : Number(pl.fee),
              duration_days: pl.duration_days, validity_type: pl.validity_type, validity_value: pl.validity_value,
              plans: p.plans,
            })
          }
        }
        setCatalog(flat)
        setCatalogErr('')
      })
      .catch((e) => setCatalogErr(getErrorMessage(e, tr('Could not load the pooja catalogue.'))))
  }, [catalogRev])

  // ── Festival Windows ──
  const [festivals, setFestivals] = useState([])
  useEffect(() => {
    FestivalsAPI.list().then((r) => setFestivals(r.items || r || [])).catch(() => {})
  }, [])

  const festivalFor = (entry) => {
    if (entry.category !== 'Festival') return null
    const t = todayISO()
    const linked = festivals.filter((f) => f.status === 'Active' && f.start_date && f.end_date && (f.pooja_ids || []).includes(entry.pooja_id))
    if (!linked.length) return { none: true }
    const current = linked.find((f) => f.start_date <= t && t <= f.end_date)
    if (current) return { date: t, name: current.name, fest: current }
    const upcoming = linked.filter((f) => f.start_date > t).sort((a, b) => a.start_date.localeCompare(b.start_date))[0]
    if (upcoming) return { date: upcoming.start_date, name: upcoming.name, fest: upcoming }
    return { past: true, windows: linked.map((f) => `${teTerm(f.name)} (${f.start_date} – ${f.end_date})`).join(', ') }
  }

  // ── Pournami Dates ──
  const [pournamiDates, setPournamiDates] = useState([])
  useEffect(() => {
    const from = todayISO()
    AlmanacAPI.pournamis(from, addDaysISO(from, 120))
      .then((r) => setPournamiDates((r.items || []).filter((d) => d.event_date >= from).slice(0, 4)))   // 3 shown + today, which may be over
      .catch(() => setPournamiDates([]))
  }, [])

  // ── Category Filter ──
  const [cat, setCat] = useState('All')
  const filtered = useMemo(() => {
    return catalog.filter((s) => {
      let catMatch = false
      if (cat === 'All') catMatch = true
      else if (cat === 'Daily') catMatch = s.category === 'Daily' && /daily|per day/i.test(s.plan_name || '')
      else if (cat === 'Monthly') catMatch = /monthly/i.test(s.plan_name || '')
      else if (cat === 'Long-Term') catMatch = s.category === 'Long-Term' || /life|year|long/i.test(s.plan_name || '')
      else catMatch = s.category === cat
      return catMatch && matchesQuery(s, sevaQ)
    })
  }, [catalog, sevaQ, cat])

  // ── Devotee State ──
  const [mobile, setMobile] = useState('')
  const [mobileError, setMobileError] = useState('')
  const [countryCode, setCountryCode] = useState('+91')
  const [name, setName] = useState('')
  const [mobileResults, setMobileResults] = useState(null)
  const [showMobileDropdown, setShowMobileDropdown] = useState(false)
  const mobPick = usePickList(mobileResults, (d) => pickDevotee(d), { open: showMobileDropdown })
  const [devotee, setDevotee] = useState(null)
  const [lookedUpMobile, setLookedUpMobile] = useState('')
  const searchRef = useRef(0)

  useEffect(() => {
    const m = mobile.trim()
    if (m.length < 4 || devotee) { setMobileResults(null); setShowMobileDropdown(false); return }
    const seq = ++searchRef.current
    const t = setTimeout(() => {
      // Use lookup endpoint - available to all authenticated users (no module restriction)
      DevoteesAPI.lookup({ q: m, size: 8 })
        .then((r) => {
          if (seq === searchRef.current) {
            const matches = (r.items || []).filter(d => d.mobile && d.mobile.includes(m))
            // One devotee per phone: a full number match links that devotee automatically
            const exact = matches.find((d) => d.mobile === m)
            if (exact) { pickDevotee(exact); return }
            setMobileResults(matches)
            setShowMobileDropdown(matches.length > 0)
            setLookedUpMobile(m)
          }
        })
        .catch(() => { if (seq === searchRef.current) { setMobileResults([]); setShowMobileDropdown(false); setLookedUpMobile(m) } })
    }, 250)
    return () => clearTimeout(t)
  }, [mobile, devotee])

  // ── Sankalpam (Transaction-Level Shared) ──
  const [gothram, setGothram] = useState('')
  const [nakshatram, setNakshatram] = useState('')
  const [rasi, setRasi] = useState('')
  const [beneficiary, setBeneficiary] = useState('')
  const [participants, setParticipants] = useState([])
  const [specialNotes, setSpecialNotes] = useState('')
  const [sankalpamExpanded, setSankalpamExpanded] = useState(false)
  // Check if Sankalpam data is filled
  const hasSankalpamData = gothram || nakshatram || rasi || beneficiary || participants.length > 0 || specialNotes

  // ── Reset Confirmation State ──
  const [showResetConfirm, setShowResetConfirm] = useState(false)

  // The devotee whose saved Sankalpam is being loaded — a late answer for another devotee is ignored
  const pickedIdRef = useRef(null)
  const pickDevotee = (d) => {
    pickedIdRef.current = d.id
    setDevotee(d)
    setMobile(d.mobile || '')
    setMobileError('')
    setName(d.name)
    // Gothram / Nakshatram / Rasi come from the devotee's saved details at once (2026-12-10 — was a
    // "Use Saved Details" button); a different devotee replaces them. They stay editable, and what is
    // billed is saved back on the devotee for next time.
    setGothram(d.gothram || '')
    setNakshatram(d.nakshatram || '')
    setRasi(d.rasi || '')
    setMobileResults(null)
    setShowMobileDropdown(false)
    // The lookup endpoint returns only id/name/mobile, so fetch the full record for saved Sankalpam
    DevoteesAPI.get(d.id)
      .then((full) => {
        if (pickedIdRef.current !== d.id) return
        setDevotee((prev) => (prev?.id === d.id ? { ...prev, ...full } : prev))
        // Fill only what is still empty — a value typed meanwhile is kept
        if (full?.gothram) setGothram((v) => v || full.gothram)
        if (full?.nakshatram) setNakshatram((v) => v || full.nakshatram)
        if (full?.rasi) setRasi((v) => v || full.rasi)
        if (full?.gothram || full?.nakshatram || full?.rasi) setSankalpamExpanded(true)
      })
      .catch(() => {})
  }

  const clearDevotee = () => {
    pickedIdRef.current = null
    setDevotee(null)
    setMobile('')
    setMobileError('')
    setName('')
    setGothram('')
    setNakshatram('')
    setRasi('')
    setBeneficiary('')
    setParticipants([])
    setSpecialNotes('')
    setMobileResults(null)
    setShowMobileDropdown(false)
  }

  // Left empty, the server copies these from the devotee's saved details onto the booking
  const savedGothram = !gothram.trim() ? (devotee?.gothram || '') : ''
  const savedNakshatram = !nakshatram.trim() ? (devotee?.nakshatram || '') : ''

  // Mobile + name filled in and valid
  const devoteeDetailsComplete = !!name.trim() && !mobileError &&
    (countryCode === '+91' ? mobile.trim().length === 10 : !!mobile.trim())
  // Only call it new once the lookup for this exact number has come back empty
  const isNewDevotee = devoteeDetailsComplete && !devotee && lookedUpMobile === mobile.trim()

  // Open Sankalpam once the devotee's mobile and name are entered
  useEffect(() => {
    if (devoteeDetailsComplete) setSankalpamExpanded(true)
  }, [devoteeDetailsComplete])

  const handleMobileChange = (val) => {
    const cleaned = sanitizePhone(val)
    setMobile(cleaned)
    setError('')
    if (countryCode === '+91') {
      if (cleaned.length === 10) {
        const validation = validatePhone(cleaned)
        setMobileError(validation.valid ? '' : tr('Invalid Mobile Number'))
      } else if (cleaned.length >= 1 && cleaned.length < 10) {
        setMobileError(tr('Please Enter 10 digits Mobile Number'))
      } else {
        setMobileError('')
      }
    } else {
      setMobileError('')
    }
    // The number no longer matches the picked devotee → it is a different (new) devotee: clear
    // everything that came with the old one — name, Sankalpam, beneficiary, participants, notes
    // (client, 2026-11-25). The number just typed stays.
    if (devotee && cleaned !== devotee.mobile) {
      pickedIdRef.current = null
      setDevotee(null)
      setName('')
      setGothram('')
      setNakshatram('')
      setRasi('')
      setBeneficiary('')
      setParticipants([])
      setSpecialNotes('')
    }
  }

  const handleNameChange = (val) => {
    const cleaned = sanitizeName(val)
    setName(cleaned)
    setError('')
  }

  // ── Selected Items (Multi-Select) ──
  const lineSeq = useRef(0)
  const [selected, setSelected] = useState([])
  // A tile tapped after today's time for it is over: the note offering Advance Booking (2026-12-10)
  const [overPick, setOverPick] = useState(null)
  // Only the clock closes a pooja time (client, 2026-11-20 — no more "Print & Send"): a fixed time
  // can be booked until it starts; after that it is greyed out and the devotee picks another.
  const safePick = (entry, date) => pickSlot(entry, date)

  // ── Payment State ──
  const [mode, setMode] = useState('Cash')
  const [utr, setUtr] = useState('')   // UPI transaction ID — mandatory for an online payment (2026-11-20)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [bill, setBill] = useState(null)

  // ── Duplicate Warnings (ALL duplicates are blocked) ──
  const [dupWarnings, setDupWarnings] = useState([])
  const [dupChecking, setDupChecking] = useState(false)
  // Same pooja already booked for this devotee today / that day — a warning, not a block
  const [sameDay, setSameDay] = useState([])

  // All duplicates are now blocked - no confirmation/bypass allowed
  const noDuplicates = dupWarnings.length === 0
  // Blocked cart lines by lineId, so the cart row itself is marked — the cart can
  // hold the same pooja on two plans (Daily + Monthly) and only one is blocked.
  const blockedLines = useMemo(() => new Map(dupWarnings.map((w) => [w.lineId, w])), [dupWarnings])
  // Poojas this devotee already holds a plan for: tagged on the tiles, a ticked blocked tile turns red (2026-11-26)
  const blockedKeys = new Set(selected.filter((i) => blockedLines.has(i.lineId)).map((i) => i.key))

  const selectedKey = selected.map(c => `${c.pooja_id}-${c.plan_id}-${c.scheduled_date}`).join(',')
  const mobileFor10 = mobile.trim().length === 10 ? mobile.trim() : null
  const heldPlans = useActivePlans(devotee?.id, devotee?.id ? null : mobileFor10)

  // Check duplicates for long-term items
  useEffect(() => {
    if ((!devotee?.id && !mobileFor10) || !selected.length) { setDupWarnings([]); setSameDay([]); setDupChecking(false); return }
    // Every item is checked: long-term plans against the devotee's active plan of
    // the same kind, single-day ones (Daily) against an active Monthly / N-day plan
    // that already performs the pooja on that date.
    const itemsToCheck = selected

    let cancelled = false
    setDupChecking(true)
    const checkAll = async () => {
      const warnings = []
      const repeats = []
      for (const item of itemsToCheck) {
        try {
          const res = await BookingsAPI.checkDuplicate({ devotee_id: devotee?.id, mobile: mobileFor10, pooja_id: item.pooja_id, plan_id: item.plan_id, scheduled_date: item.scheduled_date })
          if (!res.has_duplicate && res.same_day) repeats.push({ lineId: item.lineId, message: res.same_day.message })
          if (res.has_duplicate) {
            warnings.push({
              lineId: item.lineId,
              pooja_name: item.pooja_name,
              name_te: item.name_te,
              plan_name: item.plan_name,
              covered_by: res.covered_by,
              existing_ticket: res.ticket_no || res.existing_booking,
              booked_on: res.booked_on,
              valid_until: res.valid_until || calcExpiry(res.booked_on, item.plan_name),
            })
          }
        } catch { /* ignore */ }
      }
      // The same overlap inside this cart: a Daily item on a day a Monthly item
      // for the same pooja (also in the cart) will already perform it.
      // planSpan().days: 1 = a single performance (Daily), >1 = once a day for that
      // many days (Monthly, N-day); Yearly and Life Long plans have no days.
      for (const item of selected) {
        if (planSpan(item).days !== 1 || !item.scheduled_date || warnings.some((w) => w.lineId === item.lineId)) continue
        const cover = selected.find((m) => m.lineId !== item.lineId && m.pooja_id === item.pooja_id
          && planSpan(m).days > 1 && m.scheduled_date
          && m.scheduled_date <= item.scheduled_date && item.scheduled_date <= planValidUntil(m, m.scheduled_date))
        if (cover) {
          warnings.push({
            lineId: item.lineId, pooja_name: item.pooja_name, name_te: item.name_te, plan_name: item.plan_name,
            covered_by: cover.plan_name, in_cart: true, valid_until: planValidUntil(cover, cover.scheduled_date),
          })
        }
      }
      if (cancelled) return
      setDupWarnings(warnings)
      setSameDay(repeats)
      setDupChecking(false)
    }
    checkAll()
    return () => { cancelled = true }
  }, [devotee?.id, mobileFor10, selectedKey])

  // ── Toggle Selection ──
  const toggleSelect = async (entry) => {
    const isSelected = selected.some(s => s.key === entry.key)
    if (isSelected) {
      setSelected(prev => prev.filter(s => s.key !== entry.key))
    } else {
      // Yearly Thrice: the devotee picks the 3 pooja dates — that is Advance Booking (decision D5)
      if (/thrice/i.test(entry.plan_name || '')) {
        setError(tr('Yearly Thrice: book it from Advance Booking — the devotee picks the 3 pooja dates.'))
        return
      }
      // Check committee pricing
      let amount = Number(entry.fee) || 0
      if (entry.category === 'Festival') {
        const fw = festivalFor(entry)
        if (fw?.past || (fw?.date && fw.date !== todayISO())) {   // over, or not started yet
          setError(closedMsg(entry))
          return
        }
        if (!(amount > 0)) {
          const festFee = Number(fw?.fest?.plan_fees?.[String(entry.plan_id)] || 0)
          if (festFee > 0) amount = festFee
        }
      }
      if ((entry.committee || entry.fee == null) && !(amount > 0)) {
        setError(tr('Awaiting committee decision on pricing.'))
        return
      }

      // Counter lines are for today
      const scheduled_date = todayISO()
      if (isPournamiPlan(entry)) {
        const block = counterPournamiBlock(entry, pournamiDates)
        if (block) { setError(block); return }
      }

      // Fixed timings: today's time is over → not added; the note offers Advance Booking (never moved to
      // another day — Monthly / Life Long too, 2026-12-10)
      if (overToday(entry)) {
        setError('')
        setOverPick(entry)
        return
      }
      setOverPick(null)
      // Vehicle poojas depend on the poojari — tell the devotee before billing
      if (entry.category === 'Vehicle' && !(await confirmDialog({ title: tr('Vehicle Pooja'), message: tr(NOTE_VEHICLE) + '\n\n' + tr('Please inform the devotee before booking.'), confirmLabel: tr('OK, Continue') }))) return

      setSelected(prev => [...prev, {
        ...entry,
        amount,
        lineId: ++lineSeq.current,
        scheduled_date,
        time_slot: safePick(entry, scheduled_date),
        vehicle_no: '',
      }])
      setError('')
    }
  }

  const removeSelected = (lineId) => {
    setSelected(prev => prev.filter(s => s.lineId !== lineId))
    setError('')
  }

  const updateItemMeta = (lineId, field, value) => {
    setSelected(prev => prev.map(s => {
      if (s.lineId !== lineId) return s
      const next = { ...s, [field]: value }
      if (field === 'scheduled_date') next.time_slot = safePick(next, value)   // keep the slot valid for the new date
      if (field === 'scheduled_date' || field === 'time_slot') next.batch_slot = ''   // half-hour list follows the new date / time
      return next
    }))
  }

  const total = selected.reduce((s, x) => s + Number(x.amount || 0), 0)

  // Items requiring booking details
  const itemsNeedingBookingDetails = selected.filter(s => requiresBookingDetails(s.category, s.plan_name))
  const vehicleItems = selected.filter(s => s.category === 'Vehicle')

  // Check if there's meaningful data entered
  const hasMeaningfulData = selected.length > 0 || mobile.trim() || name.trim() ||
    gothram || nakshatram || rasi || beneficiary || participants.length > 0 ||
    specialNotes || vehicleItems.some(v => v.vehicle_no)

  // ── Full Reset ──
  const fullReset = () => {
    clearDevotee()
    setCountryCode('+91')
    setSevaQ('')
    setCat('All')
    setSelected([])
    setMode('Cash')
    setUtr('')
    setError('')
    setSankalpamExpanded(false)
    setDupWarnings([])
    setOverPick(null)
    setShowResetConfirm(false)
  }

  // Handle Reset button click
  const handleResetClick = () => {
    if (hasMeaningfulData) {
      setShowResetConfirm(true)
    } else {
      fullReset()
    }
  }

  // `entry`: the pooja whose time is over today — passed on (pooja_id / plan_id) for Advance Booking to
  // pick it, if it reads them
  const openAdvance = async (entry) => {
    if (hasMeaningfulData && !(await confirmDialog({ title: tr('Leave this bill?'), message: tr('The bill being prepared here is not saved and will be lost.'), confirmLabel: tr('Leave') }))) return
    // NewBooking's Back / "Back to …" return here, not to Bookings (2026-12-08)
    const pick = entry?.pooja_id ? { pooja_id: entry.pooja_id, plan_id: entry.plan_id } : {}
    navigate('/admin/bookings/new', { state: { back: { to: '/admin/counter', label: 'Back to Counter Billing' }, ...pick } })
  }

  // ── Checkout ──
  const billingRef = useRef(false)   // one click bills once (FORM-RULES 2026-12-09)
  // ── Phone / tablet bar with the Total and Bill (UI audit 2026-12-16, P-7) ──
  // The cart's own Total & Bill sit below the whole pooja list on a phone. The bar shows them at the bottom
  // of the screen while poojas are in the cart; it hides when the cart's own footer is on screen (no double
  // Bill), while a field has the on-screen keyboard, and from 1024 px. Its Bill runs the same checkout();
  // a refusal brings the cart's message into view.
  const cartFooterRef = useRef(null)
  const [footerOnScreen, setFooterOnScreen] = useState(false)
  const [typing, setTyping] = useState(false)
  const barBill = useRef(false)
  useEffect(() => {
    const el = cartFooterRef.current
    if (!el || typeof IntersectionObserver === 'undefined') return
    const io = new IntersectionObserver(([e]) => setFooterOnScreen(e.isIntersecting), { threshold: 0.6 })
    io.observe(el)
    return () => io.disconnect()
  }, [selected.length > 0])
  useEffect(() => {
    const isField = (t) => t instanceof Element && t.matches('input:not([type=checkbox]):not([type=radio]):not([type=button]), textarea, select, [contenteditable="true"]')
    const onIn = (e) => setTyping(isField(e.target))
    const onOut = () => setTyping(false)
    document.addEventListener('focusin', onIn); document.addEventListener('focusout', onOut)
    return () => { document.removeEventListener('focusin', onIn); document.removeEventListener('focusout', onOut) }
  }, [])
  useEffect(() => {
    if (barBill.current && !busy) {
      barBill.current = false
      if (error) cartFooterRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
    }
  }, [error, busy])
  const showBar = selected.length > 0 && !footerOnScreen && !typing

  const checkout = async () => {
    if (busy || billingRef.current) return
    setError('')
    if (!name.trim()) { setError(tr('Please enter the devotee name.')); return }
    const nameCheck = validateName(name)
    if (!nameCheck.valid) { setError(nameCheck.error); return }
    // Validate mobile number - must be exactly 10 digits for Indian numbers
    const mobileTrimmed = mobile.trim()
    if (countryCode === '+91') {
      if (mobileTrimmed.length !== 10) {
        setError(tr('Please Enter 10 digits Mobile Number'))
        setMobileError(tr('Please Enter 10 digits Mobile Number'))
        return
      }
      const mobileValidation = validatePhone(mobileTrimmed)
      if (!mobileValidation.valid) {
        setError(mobileValidation.error)
        setMobileError(tr('Invalid Mobile Number'))
        return
      }
    } else if (!mobileTrimmed) {
      setError(tr('Enter the mobile number.'))
      return
    }
    if (!selected.length) { setError(tr('Select at least one pooja.')); return }
    if (!devotee && lookedUpMobile !== mobileTrimmed) { setError(tr('Checking devotee details, please try again.')); return }
    if (dupChecking) { setError(tr('Checking existing plans, please wait.')); return }

    // Validate per-item requirements (Vehicle number is optional)
    for (const item of selected) {
      if (item.category === 'Occasion' && !item.scheduled_date) {
        setError(tr('Select date for') + ` ${teTerm(item.pooja_name)}`)
        return
      }
      const lineDate = item.scheduled_date || todayISO()
      if (item.time_slots?.length && !item.time_slot && openSlotsOf(item, lineDate).length > 0) {
        setError(`${tr('Choose a time slot for')} ${teTerm(item.pooja_name)} — ${tr('ask the devotee which time they want.')}`)
        return
      }
      // Its time passed while in the cart (every pooja, Monthly / Life Long too — 2026-12-10)
      if (item.time_slots?.length && (!item.time_slot || slotIsOver(item.time_slot, lineDate))) {
        setError(overMsg(item))
        return
      }
    }

    // Check for duplicates - ALL duplicates are blocked
    if (!noDuplicates) {
      setError(tr('Cannot proceed - Active plan duplicate detected. Please remove duplicate items from cart.'))
      return
    }
    // Online payment: the UPI transaction ID (UTR) is mandatory, as in Advance Booking (2026-11-20)
    const online = mode === 'UPI/QR Code'
    if (online && !/^[A-Za-z0-9]{6,40}$/.test(utr.trim())) {
      setError(tr('Enter the UPI transaction ID (UTR) — 6 to 40 letters and digits.'))
      return
    }
    // Already booked the same pooja that day: allowed (e.g. for family), but confirm it is intended
    if (sameDay.length && !(await confirmDialog({ title: tr('Already booked'), confirmLabel: tr('Book again'),
      message: sameDay.map((w) => tr(w.message)).join('\n') + '\n\n' + tr('Book this pooja again?') }))) return

    billingRef.current = true
    setBusy(true)
    const originalItems = [...selected]

    try {
      const items = originalItems.map((item) => ({
        devotee_id: devotee?.id ?? undefined,
        devotee_name: name.trim(),
        // A foreign number goes with its country code — the server takes digits alone only as an Indian mobile
        mobile: countryCode === '+91' || !mobile.trim() ? mobile.trim() : `${countryCode}${mobile.trim()}`,
        pooja_id: item.pooja_id,
        plan_id: item.plan_id,
        plan_name: item.plan_name,
        seva_name: item.pooja_name,
        category: item.category || undefined,
        amount: Number(item.amount),
        scheduled_date: item.scheduled_date || todayISO(),
        time_slot: item.time_slot || undefined,
        // Half-hour pooja list the counter picked (today or a later date); none = the earliest open one
        batch_slot: item.batch_slot || undefined,
        vehicle_no: item.vehicle_no?.trim() || undefined,
        gothram: gothram.trim() || undefined,
        nakshatram: nakshatram.trim() || undefined,
        rasi: rasi.trim() || undefined,
        beneficiary_name: beneficiary.trim() || undefined,
        participants: participants.length > 0 ? JSON.stringify(participants) : undefined,
        special_notes: specialNotes.trim() || undefined,
        source: 'Counter',
      }))

      // One online payment (one UTR) pays the whole cart, so it is booked all together or not at all —
      // a half-billed cart could never be re-billed with the same UTR.
      const result = await BookingsAPI.bulkQuickCreate({ items, payment_method: mode,
        ...(online ? { txn_ref: utr.trim(), atomic: true } : {}) })
      if (!result || typeof result !== 'object') throw new Error('Invalid response')
      if (online && (result.failed_count || 0) > 0) {
        const f = result.failed?.[0]
        const lineName = originalItems[f?.index]?.pooja_name
        setError(`${tr('Nothing was billed')} — ${lineName ? `${teTerm(lineName)}: ` : ''}${f?.error || tr('Unknown error')}`)
        billingRef.current = false
        setBusy(false)
        return
      }

      // Which cart lines the server refused, by name: "Pooja: reason; Pooja: reason"
      const failedLines = (result.failed || []).map((f) => {
        const lineName = originalItems[f?.index]?.pooja_name
        return `${lineName ? `${teTerm(lineName)}: ` : ''}${f?.error || tr('Unknown error')}`
      }).join('; ')
      const successItems = result.success || []
      // Every line refused: nothing was billed, so no receipt is opened (one used to print for ₹0)
      if (!successItems.length) {
        setError(`${tr('Nothing was billed')} — ${failedLines || tr('Unknown error')}`)
        billingRef.current = false
        setBusy(false)
        return
      }
      const done = successItems.map((s) => {
        const cartItem = originalItems[s.index] || {}
        return {
          ...cartItem,
          pooja_name: cartItem.pooja_name || s.seva_name || 'Seva',
          plan_name: cartItem.plan_name || s.plan_name || 'Daily',
          // The receipt shows what the server charged, not the cart's price
          amount: s.amount ?? cartItem.amount ?? 0,
          booking: { id: s.id, booking_code: s.booking_code, ticket_no: s.ticket_no, receipt_no: s.receipt_no, seva_name: s.seva_name, plan_name: s.plan_name, amount: s.amount, valid_until: s.valid_until, scheduled_date: s.scheduled_date, time_slot: s.time_slot, batch_slot: s.batch_slot, festival_id: s.festival_id, bill_no: s.bill_no },
        }
      })

      const failedCount = result.failed_count || 0

      setBill({
        lines: done,
        total: done.reduce((s, x) => s + Number(x.amount || 0), 0),
        name: name.trim(),
        mobile: mobile.trim(),
        mode,
        utr: online ? utr.trim() : '',
        ref: done[0]?.booking?.receipt_no || done[0]?.booking?.booking_code,
        billNo: result.bill_no || '',   // several poojas: one Bill No., the slip's one QR verifies them all
        paidAt: stampNow(),
        failed: failedCount,
        _gothram: gothram || devotee?.gothram || '',
        _nakshatram: nakshatram || devotee?.nakshatram || '',
        _rasi: rasi,
        _beneficiary: beneficiary,
        _participants: participants,
        _specialNotes: specialNotes,
      })

      // The devotee (registered on the mobile if new) and their Gothram / Nakshatram / Rasi for next time
      // are saved by the server with the booking (2026-12-10 — a blank never wipes a saved value)

      if (failedCount) {
        const failedIdx = new Set((result.failed || []).map((f) => f.index))
        setSelected(originalItems.filter((_, i) => failedIdx.has(i)))
        setError(`${done.length} ${tr('item(s) billed')}; ${failedCount} ${tr('failed')}. ${failedLines || tr('Unknown error')}`)
      } else {
        setSelected([])
        clearDevotee()
        setSankalpamExpanded(false)
        setUtr('')
      }
    } catch (err) {
      setError(getErrorMessage(err, tr('Billing failed.')))
    }

    billingRef.current = false
    setBusy(false)
  }

  return (
    <div className="phone-text min-h-screen bg-gradient-to-br from-amber-50/80 via-orange-50/40 to-amber-50/60">
      <div className="px-4">
        <PageHeader
          title={tr("Counter Billing")}
          action={
            <div className="flex flex-wrap items-center justify-end gap-2">
              <span className="text-xs px-2 py-1 rounded-full bg-amber-100 text-amber-800 font-medium">{tr('Counter')} 1 · {tr(role)}</span>
              {/* Another date? Advance Booking (decision D9) — asks first if a bill is half-filled */}
              {canAdvance && <button type="button" onClick={() => openAdvance()} className="btn-maroon !py-2"><CalendarPlus size={15} />{' '}<T>Advance Booking</T></button>}
            </div>
          }
        />
      </div>

      {catalogErr && <div className="mx-4 mt-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm px-4 py-2">{catalogErr}</div>}

      <div className={`grid grid-cols-1 lg:grid-cols-[58fr_42fr] gap-3 px-4 pb-4 ${selected.length > 0 ? 'max-lg:pb-24' : ''}`}>
        {/* ══════════════════════════════════════════════════════════════════════════
            LEFT PANEL: Combined Devotee Details + Pooja Selection (Single Scrollable Card)
        ══════════════════════════════════════════════════════════════════════════ */}
        <div className="bg-white rounded-xl border border-amber-200/60 shadow-sm flex flex-col h-[calc(100vh-140px)] overflow-hidden">
          {/* Scrollable Content */}
          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {/* ── Devotee Details Section ── */}
            <div>
              <h3 className="text-sm font-semibold text-gray-800 mb-3 flex items-center gap-2">
                <User size={14} className="text-amber-600" />
                <T>Devotee Details</T>
              </h3>

              {/* Mobile + Name — one under the other on a phone (2-18: the mobile box showed "900") */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="relative">
                  <label className="text-xs font-medium text-gray-600 mb-1 block"><T>Mobile</T> *</label>
                  <div className="flex">
                    <CountryCodeSelect value={countryCode} onChange={(e) => setCountryCode(e.target.value)} className="!rounded-r-none !text-xs !py-2" />
                    <input
                      value={mobile}
                      onChange={(e) => handleMobileChange(e.target.value)}
                      onKeyDown={mobPick.onKeyDown}
                      placeholder={tr("Enter Mobile Number")}
                      maxLength={getCountryDigits(countryCode)}
                      className={`input flex-1 !rounded-l-none !text-sm !py-2 ${mobileError ? 'border-red-400' : ''}`}
                    />
                  </div>
                  {mobileError && <p className="text-[10px] text-red-600 mt-0.5">{mobileError}</p>}
                  {showMobileDropdown && mobileResults?.length > 0 && (
                    <div className="absolute z-20 mt-1 w-full bg-white border border-gray-200 rounded-lg shadow-lg overflow-hidden">
                      <div className="px-3 py-1.5 bg-gray-50 border-b text-[10px] text-gray-600 font-medium"><T>Select to auto-fill</T></div>
                      {mobileResults.map((d, i) => (
                        <button key={d.id} type="button" onClick={() => pickDevotee(d)} {...mobPick.rowProps(i)} className={`pick-row ${mobPick.rowClass(i)} w-full text-left px-3 py-2 text-sm flex items-center justify-between border-b border-gray-50 last:border-0`}>
                          <span className="pick-name font-medium text-gray-800">{personName(d, lang)}</span>
                          <span className="text-gray-500 text-xs">{d.mobile}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
                <div>
                  <label className="text-xs font-medium text-gray-600 mb-1 block"><T>Name</T> *</label>
                  <input maxLength={120} value={name} onChange={(e) => handleNameChange(e.target.value)} placeholder={tr("Devotee Name")} className="input !text-sm !py-2" />
                </div>
              </div>

              {/* Existing Devotee Strip */}
              {devotee && (
                <div className="mt-2 border border-gray-200 bg-cream-50 rounded-lg px-3 py-1.5">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-1.5 text-xs text-emerald-700">
                      <Check size={12} className="text-emerald-600 shrink-0" />
                      <span className="font-medium"><T>Existing devotee</T></span>
                      <span className="text-[10px] text-gray-600">· {personName(devotee, lang)}{devotee.code ? ` (${devotee.code})` : ''}</span>
                    </div>
                    <button onClick={clearDevotee} className="text-gray-400 hover:text-red-600"><X size={14} /></button>
                  </div>
                </div>
              )}

              {/* New Devotee Strip */}
              {isNewDevotee && (
                <div className="mt-2 border border-blue-200 bg-blue-50 rounded-lg px-3 py-1.5">
                  <div className="flex items-center gap-1.5 text-xs text-blue-700">
                    <UserPlus size={12} className="text-blue-600 shrink-0" />
                    <span className="font-medium"><T>New devotee</T></span>
                    <span className="text-[10px] text-blue-600"><T>will be registered on billing</T></span>
                  </div>
                </div>
              )}

              {/* Sankalpam - Collapsible */}
              <div className={`mt-2 border rounded-lg overflow-hidden ${hasSankalpamData ? 'border-emerald-300 bg-emerald-50/20' : 'border-gray-200'}`}>
                <button type="button" onClick={() => setSankalpamExpanded(!sankalpamExpanded)} className="w-full flex items-center justify-between px-3 py-2 text-left hover:bg-gray-50/50">
                  <div className="flex items-center gap-2">
                    <FileText size={12} className="text-amber-600" />
                    <span className="text-xs font-medium text-gray-700"><T>Sankalpam</T></span>
                    {hasSankalpamData ? (
                      <span className="text-[10px] text-emerald-600 flex items-center gap-1"><CheckCircle2 size={10} /> <T>Added</T></span>
                    ) : (
                      <span className="text-[10px] text-gray-400">(<T>Optional</T>)</span>
                    )}
                  </div>
                  {sankalpamExpanded ? <ChevronUp size={14} className="text-gray-400" /> : <ChevronDown size={14} className="text-gray-400" />}
                </button>
                {sankalpamExpanded && (
                  <div className="px-3 pb-3 space-y-2">
                    <div className="grid grid-cols-3 gap-2">
                      <div>
                        <label className="text-[10px] font-medium text-gray-500 mb-1 block"><T>Gothram</T></label>
                        <Combobox value={gothram} onChange={(e) => setGothram(e.target.value)} options={GOTHRAMS} placeholder={tr("Select")} className="!py-1.5 !text-xs" />
                      </div>
                      <div>
                        <label className="text-[10px] font-medium text-gray-500 mb-1 block"><T>Nakshatram</T></label>
                        <Combobox value={nakshatram} onChange={(e) => setNakshatram(e.target.value)} options={NAKSHATRAMS} placeholder={tr("Select")} className="!py-1.5 !text-xs" />
                      </div>
                      <div>
                        <label className="text-[10px] font-medium text-gray-500 mb-1 block"><T>Rasi</T></label>
                        <Combobox value={rasi} onChange={(e) => setRasi(e.target.value)} options={RASHIS} placeholder={tr("Select")} className="!py-1.5 !text-xs" />
                      </div>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[10px] font-medium text-gray-500 mb-1 block"><T>Beneficiary</T></label>
                        <input value={beneficiary} onChange={(e) => setBeneficiary(e.target.value)} placeholder={tr("For whom")} className="input !text-xs !py-1.5" />
                      </div>
                      <div>
                        <label className="text-[10px] font-medium text-gray-500 mb-1 block"><T>Participants</T></label>
                        <ParticipantsInput participants={participants} setParticipants={setParticipants} devotee={devotee} />
                      </div>
                    </div>
                    <div>
                      <label className="text-[10px] font-medium text-gray-500 mb-1 block"><T>Special Notes</T></label>
                      <input value={specialNotes} onChange={(e) => setSpecialNotes(e.target.value)} placeholder={tr("Any special instructions...")} className="input !text-xs !py-1.5" />
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* ── Divider ── */}
            <div className="border-t border-gray-200" />

            {/* ── Pooja Selection Section ── */}
            <div>
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-sm font-semibold text-gray-800 flex items-center gap-2">
                  <Flame size={14} className="text-amber-600" />
                  <T>Select Pooja</T>
                  {selected.length > 0 && <span className="ml-2 text-xs px-2 py-0.5 rounded-full bg-maroon-100 text-maroon-700 font-medium">{selected.length} {tr('selected')}</span>}
                </h3>
                <div className="relative w-44">
                  <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-gray-400" />
                  <input value={sevaQ} onChange={(e) => setSevaQ(e.target.value)} placeholder={tr("Search...")} className="input !pl-8 !py-1.5 !text-xs" />
                </div>
              </div>

              {/* Category Filters */}
              <div className="flex gap-1.5 mb-3 overflow-x-auto pb-1 scrollbar-thin">
                {CATS.map((c) => (
                  <button key={c} onClick={() => setCat(c)} className={`px-2.5 py-1 rounded-full text-xs font-medium whitespace-nowrap transition-all ${cat === c ? 'bg-maroon-700 text-white shadow-sm' : 'bg-gray-100 text-gray-600 hover:bg-maroon-50 hover:text-maroon-700'}`}>
                    {tr(c)}
                  </button>
                ))}
              </div>

              {/* Pooja Grid */}
              {catalog.length === 0 && !catalogErr && (
                <div className="flex items-center justify-center py-8 text-gray-500">
                  <Loader2 size={20} className="animate-spin mr-2" />
                  <span className="text-sm"><T>Loading poojas...</T></span>
                </div>
              )}
              {/* Today's time for the tapped pooja is over: book it in Advance Booking (2026-12-10) */}
              {overPick && (
                <div className="mb-2 rounded-lg bg-amber-50 border border-amber-300 px-3 py-2 text-xs text-amber-800 flex flex-wrap items-center gap-2" role="alert">
                  <AlertTriangle size={14} className="shrink-0" />
                  <span className="flex-1 min-w-[12rem]"><span className="font-semibold">{lang === 'te' && overPick.name_te ? overPick.name_te : overPick.pooja_name}:</span> {tr(OVER_NOTE)}</span>
                  {canAdvance && (
                    <button type="button" onClick={() => openAdvance(overPick)} className="btn-maroon !py-1 !px-2.5 !text-xs">
                      <CalendarPlus size={13} />{' '}<T>Open Advance Booking</T>
                    </button>
                  )}
                  <button type="button" onClick={() => setOverPick(null)} className="text-amber-700 hover:text-red-600" aria-label={tr('Close')}><X size={14} /></button>
                </div>
              )}
              <div className="grid grid-cols-1 min-[420px]:grid-cols-2 gap-2">
                {filtered.map((s) => {
                  const isSelected = selected.some(sel => sel.key === s.key)
                  const blocked = isSelected && blockedKeys.has(s.key)
                  const held = activeTag(heldPlans, s.pooja_id, (d) => stamp(fmtDate(d)))
                  // Today's time is over: greyed out; a tap shows the Advance Booking note (a ticked one can still be removed)
                  const over = !isSelected && overToday(s)
                  return (
                    <button
                      key={s.key}
                      onClick={() => toggleSelect(s)}
                      title={over ? tr(OVER_NOTE) : undefined}
                      className={`relative flex items-start gap-2 border-2 rounded-lg px-2.5 py-2 text-left transition-all ${over ? 'border-gray-100 bg-gray-50 opacity-60' : blocked ? 'border-red-500 bg-red-50 shadow-sm' : isSelected ? 'border-maroon-500 bg-maroon-50/50 shadow-sm' : 'border-gray-200 hover:border-amber-300 hover:bg-amber-50/30'}`}
                    >
                      <div className={`w-4 h-4 rounded border-2 flex items-center justify-center shrink-0 mt-0.5 ${blocked ? 'border-red-600 bg-red-600' : isSelected ? 'border-maroon-600 bg-maroon-600' : 'border-gray-300'}`}>
                        {isSelected && <Check size={10} className="text-white" />}
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className={`text-sm font-medium leading-tight line-clamp-2 break-words ${blocked ? 'text-red-700' : 'text-gray-800'}`}>{blocked && <AlertTriangle size={12} className="inline -mt-0.5 mr-1" />}{lang === 'te' && s.name_te ? s.name_te : s.pooja_name}</div>
                        {held && <div className="mt-0.5 inline-flex items-center gap-1 rounded-full bg-red-50 border border-red-300 text-red-700 text-[10px] font-semibold px-1.5 py-px"><span className="w-1.5 h-1.5 rounded-full bg-red-500" />{held}</div>}
                        <div className="flex items-center gap-1 mt-0.5">
                          <span className="text-[10px] text-gray-500">{tr(s.plan_name)}</span>
                          {s.category === 'Vehicle' && <Car size={10} className="text-gray-400" />}
                          {s.category === 'Festival' && <CalendarDays size={10} className="text-gray-400" />}
                          {isPournamiPlan(s) && <Moon size={10} className="text-gray-400" />}
                        </div>
                        {over && <div className="mt-0.5 text-[10px] font-semibold text-amber-700 flex items-center gap-1"><Clock size={10} className="shrink-0" />{tr('Time over today')}</div>}
                      </div>
                      <span className="text-sm font-semibold text-amber-700 shrink-0">₹{Number(s.fee || 0).toLocaleString('en-IN')}</span>
                    </button>
                  )
                })}
                {filtered.length === 0 && catalog.length > 0 && <p className="text-sm text-gray-500 col-span-2 text-center py-8"><T>No matching poojas.</T></p>}
              </div>
            </div>
          </div>
        </div>

        {/* ══════════════════════════════════════════════════════════════════════════
            RIGHT PANEL: Compact Bill Summary + Payment
        ══════════════════════════════════════════════════════════════════════════ */}
        <div className="bg-white rounded-xl border border-amber-200/60 shadow-sm flex flex-col h-[calc(100vh-140px)]">
          {/* Compact Header */}
          <div className="flex-shrink-0 px-4 py-3 border-b border-gray-100 bg-gradient-to-r from-maroon-700 to-maroon-800 rounded-t-xl">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3">
                <ReceiptIcon size={18} className="text-white" />
                <h3 className="text-white font-semibold text-base"><T>Current Booking</T></h3>
                {selected.length > 0 && (
                  <span className="text-white/80 text-sm">({selected.length})</span>
                )}
              </div>
              <button
                onClick={handleResetClick}
                className="flex items-center gap-1 px-2 py-1 rounded border border-white/30 bg-white/10 text-white/90 text-xs font-medium hover:bg-white/20 transition-colors"
              >
                <RotateCcw size={12} />
                <T>Reset</T>
              </button>
            </div>
          </div>

          {/* Scrollable Body */}
          <div className="flex-1 min-h-0 overflow-y-auto p-3 space-y-3">
            {/* Devotee */}
            <div className="border border-gray-200 rounded-lg p-3">
              <div className="flex items-center justify-between mb-1">
                <span className="text-xs font-semibold text-gray-500 uppercase tracking-wide"><T>Devotee</T></span>
                {devotee ? (
                  <span className="text-xs text-emerald-700 font-medium flex items-center gap-1"><Check size={12} /><T>Existing devotee</T></span>
                ) : isNewDevotee ? (
                  <span className="text-xs text-blue-700 font-medium flex items-center gap-1"><UserPlus size={12} /><T>New devotee</T></span>
                ) : null}
              </div>
              {name.trim() || mobile.trim() ? (
                <>
                  <div className="text-sm font-semibold text-gray-800 truncate">
                    {name.trim() ? personName({ name: name.trim() }, lang) : '—'}
                    {devotee?.code && <span className="text-xs text-gray-500 font-normal"> ({devotee.code})</span>}
                  </div>
                  <div className="text-xs text-gray-500">{mobile.trim() ? `${countryCode} ${mobile.trim()}` : '—'}</div>
                </>
              ) : (
                <div className="text-xs text-gray-400"><T>Enter mobile number and name</T></div>
              )}
            </div>

            {/* Sankalpam */}
            <div className="border border-gray-200 rounded-lg p-3">
              <div className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-1"><T>Sankalpam</T></div>
              {hasSankalpamData || savedGothram || savedNakshatram ? (
                <div className="space-y-0.5 text-[13px] text-gray-700">
                  {(gothram || nakshatram || rasi) && <div className="font-medium">{[gothram, nakshatram, rasi].filter(Boolean).join(' · ')}</div>}
                  {(savedGothram || savedNakshatram) && <div className="text-gray-500">{[savedGothram, savedNakshatram].filter(Boolean).join(' · ')} <span className="text-xs">(<T>saved</T>)</span></div>}
                  {beneficiary.trim() && <div><span className="text-gray-500"><T>In the name of</T>:</span> {beneficiary.trim()}</div>}
                  {participants.length > 0 && <div><span className="text-gray-500"><T>Participants</T>:</span> {participants.map((p) => personName({ name: p.name }, lang)).join(', ')}</div>}
                  {specialNotes.trim() && <div className="text-gray-500 italic truncate">{specialNotes.trim()}</div>}
                </div>
              ) : (
                <div className="text-xs text-gray-400"><T>Not added</T></div>
              )}
            </div>

            {/* Poojas */}
            <div className="border border-gray-200 rounded-lg p-3">
              <div className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-1"><T>Poojas</T> ({selected.length})</div>
              {selected.length === 0 ? (
                <div className="text-xs text-gray-400"><T>Tick poojas on the left</T></div>
              ) : (
                <div className="space-y-1.5">
                  {selected.map((item) => {
                    const blocked = blockedLines.has(item.lineId)
                    return (
                    <div key={item.lineId} className={`flex items-center justify-between rounded-lg px-3 py-2 ${blocked ? 'bg-red-50 border border-red-300' : 'bg-gray-50'}`}>
                      <div className="min-w-0 flex-1">
                        <div className={`text-sm font-medium truncate ${blocked ? 'text-red-800' : 'text-gray-800'}`}>{lang === 'te' && item.name_te ? item.name_te : tr(item.pooja_name)} <span className={`text-xs font-normal ${blocked ? 'text-red-600' : 'text-gray-500'}`}>· {tr(item.plan_name)}</span></div>
                        <div className="text-[11px] text-gray-500 flex items-center gap-1">
                          <CalendarDays size={11} className="shrink-0" />{cartLineWhen(item, festivalFor(item)?.fest?.end_date)}
                          {item.category === 'Vehicle' && item.vehicle_no && <span className="text-amber-600">· {item.vehicle_no}</span>}
                        </div>
                        {(() => { const f = festivalFor(item)?.fest; const m = f && festDaysLeftMsg(item, item.scheduled_date || todayISO(), f, (d) => stamp(fmtDate(d)), teTerm(f.name)); return m ? <div className="text-[11px] font-semibold text-amber-700 flex items-start gap-1 mt-0.5"><AlertTriangle size={11} className="shrink-0 mt-0.5" />{m}</div> : null })()}
                        {item.time_slots?.length > 0 && <CartLineSlot item={item} onChange={(v) => updateItemMeta(item.lineId, 'time_slot', v)} />}
                        <CartLineBatch item={item} onChange={(v) => updateItemMeta(item.lineId, 'batch_slot', v)} />
                        {!blocked && sameDay.some((w) => w.lineId === item.lineId) && <div className="text-[11px] font-semibold text-amber-700 flex items-center gap-1 mt-0.5"><AlertTriangle size={11} className="shrink-0" />{tr('Already booked that day — will ask to confirm')}</div>}
                        {blocked && <div className="text-[11px] font-semibold text-red-700 flex items-center gap-1 mt-0.5"><AlertTriangle size={11} className="shrink-0" />{blockedLines.get(item.lineId).in_cart ? tr('Blocked — already covered in this cart') : tr('Blocked — active plan exists')}</div>}
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <span className="text-sm font-semibold text-gray-700">₹{Number(item.amount || 0).toLocaleString('en-IN')}</span>
                        <button onClick={() => removeSelected(item.lineId)} aria-label={tr('Remove')} className={`w-6 h-6 rounded bg-white border grid place-items-center hover:text-red-500 hover:border-red-300 ${blocked ? 'border-red-300 text-red-500' : 'border-gray-200 text-gray-400'}`}>
                          <X size={12} />
                        </button>
                      </div>
                    </div>
                    )
                  })}
                </div>
              )}
            </div>

            {/* Duplicate Warnings - ALL duplicates are blocked */}
            {dupWarnings.length > 0 && (
              <div className="space-y-1.5">
                {dupWarnings.map((w) => (
                  <div key={w.lineId} className="rounded-lg px-3 py-2 border bg-red-50 border-red-300">
                    <div className="flex items-start gap-1.5">
                      <AlertTriangle size={14} className="shrink-0 mt-0.5 text-red-600" />
                      <div className="text-xs flex-1">
                        <div className="font-semibold text-red-800">{w.in_cart ? tr('Already Covered in Cart - Blocked') : tr('Active Plan Exists - Blocked')}</div>
                        <div className="text-red-700 font-medium">{lang === 'te' && w.name_te ? w.name_te : tr(w.pooja_name)}{w.plan_name ? ` · ${tr(w.plan_name)}` : ''}</div>
                        {w.covered_by && (
                          <div className="text-[11px] text-red-700 mt-0.5">
                            {w.in_cart ? tr(`Covered by the ${w.covered_by} plan in this cart`) : tr(`Covered by the active ${w.covered_by} plan`)}
                          </div>
                        )}
                        {(w.existing_ticket || w.valid_until) && (
                          <div className="text-[11px] text-red-600 mt-0.5">
                            {w.existing_ticket && <>{tr('Existing ticket')}: <span className="font-mono">{w.existing_ticket}</span></>}
                            {w.existing_ticket && w.valid_until && ' · '}
                            {w.valid_until && <>{tr('Valid until')}: {/^\d{4}-\d{2}-\d{2}/.test(w.valid_until) ? stamp(fmtDate(w.valid_until)) : w.valid_until}</>}
                          </div>
                        )}
                        <div className="flex items-center justify-between gap-2 mt-1">
                          <span className="text-[11px] text-red-600"><T>Remove this item from cart to proceed</T></span>
                          <button type="button" onClick={() => removeSelected(w.lineId)} className="shrink-0 px-2 py-0.5 rounded border border-red-300 bg-white text-[11px] font-semibold text-red-700 hover:bg-red-100"><T>Remove</T></button>
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* Vehicle Details - Compact */}
            {vehicleItems.length > 0 && (
              <div className="border border-gray-200 rounded-lg p-3">
                <div className="flex items-center gap-1.5 mb-2">
                  <Car size={14} className="text-amber-600" />
                  <span className="text-xs font-semibold text-gray-700"><T>Vehicle Details</T></span>
                </div>
                <div className="space-y-1.5.5">
                  {vehicleItems.map((item) => (
                    <div key={item.lineId}>
                      <div className="text-[11px] text-gray-500 mb-0.5">{teTerm(item.pooja_name)}</div>
                      <input
                        value={item.vehicle_no || ''}
                        onChange={(e) => updateItemMeta(item.lineId, 'vehicle_no', sanitizeVehicle(e.target.value))}
                        placeholder={tr("e.g. TS 09 AB 1234")}
                        className="input !text-sm !py-1 w-full"
                        maxLength={12}
                      />
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Booking Details - Compact */}
            {itemsNeedingBookingDetails.length > 0 && (
              <div className="border border-amber-200 bg-amber-50/30 rounded-lg p-3">
                <div className="flex items-center gap-1.5 mb-2">
                  <CalendarDays size={14} className="text-amber-600" />
                  <span className="text-xs font-semibold text-gray-700"><T>Booking Schedule</T></span>
                </div>
                <div className="space-y-3">
                  {itemsNeedingBookingDetails.map((item) => (
                    <BookingItemDetails
                      key={item.lineId}
                      item={item}
                      updateMeta={(field, value) => updateItemMeta(item.lineId, field, value)}
                      pournamiDates={pournamiDates}
                      festivalFor={festivalFor}
                      lang={lang}
                    />
                  ))}
                </div>
              </div>
            )}

            {/* Payment Method - Inline */}
            {selected.length > 0 && (
              <div className="border border-gray-200 rounded-lg p-3">
                <div className="flex items-center gap-3 mb-2">
                  <IndianRupee size={14} className="text-amber-600" />
                  <span className="text-xs font-semibold text-gray-700"><T>Payment</T></span>
                </div>
                <div className="flex gap-1.5">
                  {['Cash', 'UPI/QR Code'].map((m) => (
                    <button
                      key={m}
                      onClick={() => { setMode(m); setError('') }}
                      className={`flex-1 flex items-center justify-center gap-1 rounded-lg border py-1.5 text-sm font-medium transition-all ${mode === m ? 'border-amber-500 bg-amber-50 text-amber-800' : 'border-gray-200 text-gray-600 hover:border-amber-300'}`}
                    >
                      {tr(m === 'UPI/QR Code' ? 'Online' : m)}
                    </button>
                  ))}
                </div>
                {mode === 'UPI/QR Code' && (
                  <div className="mt-2 space-y-3">
                    {total > 0 && <PaymentQr amount={total} size={160} />}
                    <div>
                      <label className="label"><T>UTR / Transaction ID *</T></label>
                      <input className="input" placeholder={tr('Enter UTR / Transaction ID')} value={utr} maxLength={40}
                        onChange={(e) => { setUtr(e.target.value.replace(/[^A-Za-z0-9]/g, '')); setError('') }} />
                      <div className="text-[0.6875rem] text-gray-400 mt-1"><T>One online payment can be used for one booking only.</T></div>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Fixed Footer - Compact Total & Checkout */}
          <div ref={cartFooterRef} className="flex-shrink-0 px-4 py-3 border-t border-gray-200 bg-gradient-to-r from-gray-50 to-white rounded-b-xl">
            {error && <div className="mb-2 bg-red-50 border border-red-200 rounded px-3 py-2 text-xs text-red-700 font-medium text-center">{error}</div>}
            {/* a greyed-out Bill says why (FORM-RULES 2026-12-09) */}
            {!error && !busy && !selected.length && <div className="mb-1 text-[0.6875rem] text-gray-400 text-right"><T>Select at least one pooja.</T></div>}
            {!error && !busy && selected.length > 0 && dupChecking && <div className="mb-1 text-[0.6875rem] text-gray-400 text-right"><T>Checking existing plans, please wait.</T></div>}
            <div className="flex items-center gap-3">
              <div className="flex-1">
                <div className="text-xs text-gray-500"><T>Total</T></div>
                <div className="text-2xl font-bold text-maroon-700">{inr(total)}</div>
              </div>
              <button onClick={checkout} disabled={busy || dupChecking || !selected.length} className="flex-1 bg-gradient-to-r from-maroon-700 to-maroon-800 text-white rounded-lg py-3 text-sm font-semibold flex items-center justify-center gap-1.5 hover:from-maroon-800 hover:to-maroon-900 disabled:opacity-50 disabled:cursor-not-allowed transition-all shadow-sm">
                {busy ? <><Loader2 size={14} className="animate-spin" /> <T>Processing...</T></> : <><Check size={14} /> <T>Bill</T></>}
              </button>
            </div>
          </div>
        </div>
      </div>

      {showBar && (
        <div className="lg:hidden print:hidden no-print fixed inset-x-0 bottom-0 z-30 border-t border-gold-300 bg-white/95 backdrop-blur shadow-[0_-4px_14px_rgba(60,20,20,0.12)] px-4 pt-2.5 pb-[max(0.625rem,env(safe-area-inset-bottom))]">
          <div className="flex items-center gap-3 max-w-xl mx-auto">
            <button type="button" onClick={() => cartFooterRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })}
              className="flex-1 min-w-0 text-left rounded-lg -m-1 p-1 hover:bg-gray-50" title={tr('Poojas')}>
              <div className="text-xs text-gray-500"><T>Total</T> · <T>Poojas</T> ({selected.length})</div>
              <div className="text-xl font-bold text-maroon-700 leading-tight">{inr(total)}</div>
            </button>
            <button type="button" onClick={() => { barBill.current = true; checkout() }} disabled={busy || dupChecking}
              className="flex-1 bg-gradient-to-r from-maroon-700 to-maroon-800 text-white rounded-lg py-3 text-sm font-semibold flex items-center justify-center gap-1.5 shadow-md disabled:opacity-60">
              {busy ? <><Loader2 size={14} className="animate-spin" /> <T>Processing...</T></> : <><Check size={14} /> <T>Bill</T></>}
            </button>
          </div>
        </div>
      )}

      {bill && <BillReceiptModal bill={bill} onClose={() => { setBill(null); if (!selected.length) setError('') }} lang={lang} />}

      {/* Reset Confirmation Dialog */}
      {showResetConfirm && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={() => setShowResetConfirm(false)}>
          <div onClick={(e) => e.stopPropagation()} className="bg-white rounded-xl shadow-xl w-full max-w-sm p-5">
            <div className="flex items-center gap-3 mb-4">
              <div className="w-10 h-10 rounded-full bg-amber-100 grid place-items-center">
                <AlertTriangle size={20} className="text-amber-600" />
              </div>
              <div>
                <h3 className="font-semibold text-gray-800"><T>Reset current billing?</T></h3>
                <p className="text-xs text-gray-500 mt-0.5"><T>All selected poojas and entered details will be cleared.</T></p>
              </div>
            </div>
            <div className="flex gap-2 justify-end">
              <button
                onClick={() => setShowResetConfirm(false)}
                className="px-4 py-2 rounded-lg border border-gray-200 text-sm font-medium text-gray-600 hover:bg-gray-50 transition-colors"
              >
                <T>Cancel</T>
              </button>
              <button
                onClick={fullReset}
                className="px-4 py-2 rounded-lg bg-maroon-700 text-white text-sm font-medium hover:bg-maroon-800 transition-colors"
              >
                <T>Reset</T>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// SUBCOMPONENTS
// ══════════════════════════════════════════════════════════════════════════════

// A cart line's fixed timing: one slot is shown read-only; several are tappable chips
// grouped Morning / Evening — today's passed slots stay visible but greyed out, and the
// chosen one is highlighted so the operator confirms it with the devotee.
function CartLineSlot({ item, onChange }) {
  const date = item.scheduled_date || todayISO()
  const open = openSlotsOf(item, date)
  const vehicle = item.category === 'Vehicle'
  const nextFree = open[0]
  if (open.length === 0) {
    return <div className="text-[11px] font-semibold text-amber-700 flex items-center gap-1 mt-0.5"><AlertTriangle size={11} className="shrink-0" />{tr(OVER_NOTE)}</div>
  }
  if (item.time_slots.length === 1) {
    return (
      <div className="text-[11px] text-gray-600 flex flex-wrap items-center gap-1 mt-0.5">
        <Clock size={11} className="shrink-0 text-amber-600" />
        <span className="font-medium">{slotLabel(item.time_slots[0])} <span className="text-gray-400">({isRange(item.time_slots[0]) ? tr('Time window') : tr('Fixed')})</span></span>
        {vehicle && <span className="text-amber-700 flex items-center gap-0.5"><AlertTriangle size={10} />{tr('Subject to poojari availability')}</span>}
      </div>
    )
  }
  const groups = ['Morning', 'Evening'].map((g) => [g, item.time_slots.filter((s) => slotPeriod(s) === g)]).filter(([, l]) => l.length)
  return (
    <div className="mt-1.5" role="radiogroup" aria-label={tr('Time Slot')}>
      <div className="text-[11px] text-gray-600 flex items-center gap-1 mb-1"><Clock size={11} className="shrink-0 text-amber-600" /><span className="font-medium">{tr('Time Slot')}</span>
        {!item.time_slot && <span className="font-semibold text-red-700">· {tr('Choose a time — ask the devotee')}</span>}</div>
      <div className="space-y-1">
        {groups.map(([g, list]) => (
          <div key={g} className="flex items-start gap-1.5">
            <span className="text-[10px] font-semibold text-gray-500 w-12 pt-1 shrink-0">{tr(g)}</span>
            <div className="flex flex-wrap gap-1">
              {list.map((s) => {
                const over = slotIsOver(s, date), on = item.time_slot === s
                const hint = !item.time_slot && s === nextFree
                return (
                  <button key={s} type="button" role="radio" aria-checked={on} disabled={over} onClick={() => onChange(s)}
                    title={over ? tr("Today's time slot for this pooja is over") : hint ? tr('Next available') : undefined}
                    className={`px-2 py-1 rounded-md text-[11px] font-semibold border transition-colors ${on ? 'bg-maroon-700 text-cream border-maroon-700' : over ? 'bg-gray-50 text-gray-300 border-gray-100 line-through cursor-not-allowed' : hint ? 'bg-amber-50 text-maroon-800 border-amber-400 ring-1 ring-amber-300 hover:bg-amber-100' : 'bg-white text-maroon-700 border-maroon-200 hover:bg-maroon-50'}`}>
                    {clock12(s)}{hint && <span className="ml-1 text-[9px] max-sm:text-[0.6875rem] font-bold uppercase text-amber-700">{tr('Next')}</span>}
                  </button>
                )
              })}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

// The half-hour pooja list this line goes on. Only the clock closes a half-hour (client, 2026-11-20:
// lists are just printed, as often as needed). A fixed-time pooja is on its own half-hour; any other
// pooja shows every half-hour not over yet on that day as chips: the earliest is the default, and the
// counter may pick a later one with the devotee. The chips follow the selected pooja / time and reload
// every minute; a picked half-hour that is over meanwhile falls back to the earliest one with a note.
function CartLineBatch({ item, onChange }) {
  const date = item.scheduled_date || todayISO()
  const slot = item.time_slots?.length ? item.time_slot : ''
  const [opt, setOpt] = useState(null)
  const [moved, setMoved] = useState(false)
  const noList = ['Festival', 'Vehicle'].includes(item.category)     // no slot, on no half-hour list
  useEffect(() => {
    if (noList) return undefined
    let live = true
    const load = () => BookingsAPI.batchOptions({ day: date, time_slot: slot || undefined, plan_id: item.plan_id }).then((d) => live && setOpt(d)).catch(() => live && setOpt(null))
    load()
    const t = date === todayISO() ? setInterval(() => document.visibilityState === 'visible' && load(), 60000) : null
    return () => { live = false; if (t) clearInterval(t) }
  }, [date, slot])
  const shown = opt && !opt.fixed ? opt.options.filter((o) => !o.over) : []
  const isOpen = (start) => shown.some((o) => o.start === start)
  const lost = !!item.batch_slot && !!opt && !opt.fixed && !isOpen(item.batch_slot)
  useEffect(() => {
    if (lost) { setMoved(true); onChange('') }
  }, [lost]) // eslint-disable-line react-hooks/exhaustive-deps
  if (noList || !opt || (item.time_slots?.length && !item.time_slot)) return null
  if (opt.error) return <div className="text-[11px] font-semibold text-amber-700 flex items-center gap-1 mt-0.5"><AlertTriangle size={11} className="shrink-0" />{tr(opt.error)}</div>
  const chosen = (!lost && item.batch_slot) || opt.auto
  const pick = (start) => { setMoved(false); onChange(start) }
  if (opt.fixed || shown.length <= 1) {
    return (
      <div className="text-[11px] text-gray-600 flex flex-wrap items-center gap-1 mt-0.5">
        <Clock size={11} className="shrink-0 text-maroon-700" />
        <span className="font-medium">{tr('Pooja slot')}:</span>
        <span className="font-semibold text-maroon-700">{halfLabel(chosen)}</span>      </div>
    )
  }
  const groups = PERIODS.map((g) => [g, shown.filter((o) => halfPeriod(o.start) === g)]).filter(([, l]) => l.length)
  return (
    <div className="mt-1.5" role="radiogroup" aria-label={tr('Pooja slot (half-hour)')}>
      <div className="text-[11px] text-gray-600 flex flex-wrap items-center gap-1 mb-1">
        <Clock size={11} className="shrink-0 text-maroon-700" />
        <span className="font-medium">{tr('Pooja slot (half-hour)')}:</span>
        <span className="font-semibold text-maroon-700">{halfLabel(chosen)}</span>
        {!item.batch_slot && <span className="text-gray-400">· {tr('Earliest open half-hour — ask the devotee')}</span>}
      </div>
      {moved && !item.batch_slot && (
        <div className="text-[11px] font-semibold text-amber-700 flex items-center gap-1 mb-1"><AlertTriangle size={11} className="shrink-0" />
          {tr('The half-hour you picked is over — the earliest open one is chosen. Confirm with the devotee.')}</div>)}
      <div className="space-y-1">
        {groups.map(([g, list]) => (
          <div key={g} className="flex items-start gap-1.5">
            <span className="text-[10px] font-semibold text-gray-500 w-12 pt-1 shrink-0">{tr(g)}</span>
            <div className="flex flex-wrap gap-1">
              {list.map((o) => {
                const on = o.start === chosen
                return (
                  <button key={o.start} type="button" role="radio" aria-checked={on} onClick={() => pick(o.start)}
                    title={halfLabel(o.start)}
                    className={`px-2 py-1 rounded-md text-[11px] font-semibold border tabular-nums transition-colors ${on ? 'bg-maroon-700 text-cream border-maroon-700' : 'bg-white text-maroon-700 border-maroon-200 hover:bg-maroon-50'}`}>
                    {halfRange(o.start)}
                  </button>
                )
              })}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

function BookingItemDetails({ item, updateMeta, pournamiDates, festivalFor, lang }) {
  const fw = item.category === 'Festival' ? festivalFor(item) : null

  return (
    <div className="bg-gray-50 rounded-lg px-3 py-2.5">
      <div className="text-xs font-medium text-gray-800 mb-2 flex items-center gap-1.5">
        {isPournamiPlan(item) && <Moon size={12} className="text-blue-600" />}
        {item.category === 'Festival' && <CalendarDays size={12} className="text-amber-600" />}
        {item.category === 'Occasion' && <Flame size={12} className="text-orange-600" />}
        {item.category === 'Long-Term' && <ShieldCheck size={12} className="text-maroon-600" />}
        {lang === 'te' && item.name_te ? item.name_te : item.pooja_name}
        <span className="text-[10px] text-gray-500 font-normal">· {tr(item.plan_name)}</span>
      </div>

      <div className="space-y-2">
        {/* Pournami plans: only almanac Pournami days */}
        {isPournamiPlan(item) && (
          <div>
            <label className="text-[10px] font-medium text-gray-600 mb-1 block flex items-center gap-1">
              <Moon size={10} /> <T>Pournami Date</T>
            </label>
            {pournamiExpiredFor(item, pournamiDates) && (
              <div className="text-[10px] text-amber-800 bg-amber-50 border border-amber-200 rounded px-2 py-1 mb-1.5 flex items-start gap-1" role="status">
                <AlertTriangle size={11} className="shrink-0 mt-0.5" />
                <span>{closedSlotMsg(item.pooja_name, item.time_slots, '')}</span>
              </div>
            )}
            {pournamiDates.length === 0 ? (
              <div className="text-[10px] text-amber-700"><T>Pournami dates could not be loaded. Refresh the page.</T></div>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {pournamiChoicesFor(item, pournamiDates).map((d) => (
                  <button key={d.event_date} onClick={() => updateMeta('scheduled_date', d.event_date)}
                    title={`${lang === 'te' && d.name_te ? d.name_te : tr(d.name)}${d.provisional ? ` · ${tr('Provisional')}` : ''}`}
                    className={`px-2 py-1 rounded text-[10px] font-medium transition-all duration-150 ${d.provisional ? 'border-dashed' : ''} ${item.scheduled_date === d.event_date ? 'bg-blue-600 text-white' : 'bg-white border border-blue-200 text-blue-700 hover:bg-blue-50'}`}>
                    {stamp(fmtDate(d.event_date))}{d.provisional ? ' *' : ''}
                  </button>
                ))}
              </div>
            )}
            {pournamiChoicesFor(item, pournamiDates).some((d) => d.provisional) && (
              <div className="text-[9px] max-sm:text-[0.75rem] text-gray-500 mt-1">* <T>Provisional — awaiting confirmation against TTD</T></div>
            )}
          </div>
        )}

        {/* Other monthly-category / occasion poojas: today only at the counter (later dates: Advance Booking) */}
        {((item.category === 'Monthly' && !isPournamiPlan(item)) || item.category === 'Occasion') && (
          <div className="text-[10px] text-gray-600"><T>Date</T>: <span className="font-medium text-gray-800">{stamp(fmtDate(item.scheduled_date))} ({tr('Today')})</span></div>
        )}

        {/* Festival: Date within window */}
        {item.category === 'Festival' && fw?.fest && (
          <div>
            <label className="text-[10px] font-medium text-gray-600 mb-1 block flex items-center gap-1">
              <CalendarDays size={10} /> <T>Festival Date</T>
              <span className="text-[9px] max-sm:text-[0.75rem] text-amber-600 ml-1">({teTerm(fw.name)}: {stamp(fmtDate(fw.fest.start_date))} – {stamp(fmtDate(fw.fest.end_date))})</span>
            </label>
            <div className="text-[10px] font-medium text-gray-800">{stamp(fmtDate(item.scheduled_date))} ({tr('Today')})</div>
          </div>
        )}

        {/* Long-Term: Show validity info */}
        {item.category === 'Long-Term' && (
          <div className="bg-emerald-50 border border-emerald-200 rounded px-2 py-1.5">
            <div className="text-[10px] text-emerald-700 flex items-center justify-between">
              <span><T>Validity</T>:</span>
              <span className="font-medium">{validityRange(item, item.scheduled_date)}</span>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

function BillReceiptModal({ bill, onClose, lang }) {
  const [showMobile] = usePrintMobile()   // "Show mobile number on print" — remembered on this computer
  const line = bill.lines?.[0] || {}
  const booking = line?.booking || {}
  const isMultiItem = (bill.lines?.length || 0) > 1
  const isDailyOnly = bill.lines?.every((l) => l.category === 'Daily') ?? false
  const modeLabel = bill.mode === 'UPI/QR Code' ? 'Online' : bill.mode

  return (
    <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4 overflow-y-auto print-modal" onClick={onClose}>
      <div onClick={(e) => e.stopPropagation()} className="bg-white rounded-xl shadow-xl w-full max-w-2xl my-auto max-h-[92vh] overflow-y-auto">
        <div className="flex items-center justify-between px-5 py-3 border-b border-gray-100 print:hidden">
          {bill.failed
            ? <span className="text-sm font-semibold text-amber-700">⚠ {tr('Partial')} — {bill.failed} {tr('item(s) not billed')}</span>
            : <div className="flex items-center gap-2">
                <div className="w-6 h-6 rounded-full bg-emerald-600 text-white grid place-items-center"><Check size={14} /></div>
                <span className="text-sm font-semibold text-emerald-700"><T>Booking Successful!</T></span>
              </div>}
          <button onClick={onClose} className="text-gray-600 hover:text-maroon-700"><X size={18} /></button>
        </div>

        <div className="p-5" id="print-area">
          {/* Several poojas: the QR is the Bill No. — Verify Ticket lists every pooja of the bill (client, 2026-11-26) */}
          <TicketShell code={(isMultiItem && bill.billNo) || booking?.booking_code || bill.ref} categories={(bill.lines || []).map((l) => l.category)}>
            {isMultiItem && bill.billNo
              ? <TF label={tr("Bill No")} value={bill.billNo} mono />
              : <TF label={tr("Receipt No")} value={bill.ref} mono />}
            {isMultiItem && bill.billNo
              ? <TF label={tr("Poojas")} value={`${bill.lines.length} ${tr('poojas')} · ${tr('one QR for all')}`} />
              : <TF label={tr("Ticket No")} value={booking?.ticket_no || booking?.booking_code} mono />}
            {/* the mobile only when "Show mobile number on print" is ticked (client, 2026-12-07) */}
            <TF label={tr("Devotee")} value={<>{personName({ name: bill.name }, lang)}{showMobile && bill.mobile && <span className="block text-[0.6875rem] text-gray-700 font-normal">{bill.mobile}</span>}</>} />

            {(bill._gothram || bill._nakshatram || bill._rasi) && (
              <TF label={tr("Sankalpam")} value={[bill._gothram, bill._nakshatram, bill._rasi].filter(Boolean).join(' · ')} wide />
            )}
            {bill._beneficiary && <TF label={tr("In the name of")} value={personName({ name: bill._beneficiary }, lang)} />}
            {bill._participants?.length > 0 && (
              <TF label={tr("Participants")} value={bill._participants.map(p => personName({ name: p.name }, lang)).join(', ')} wide />
            )}
            {bill._specialNotes && <TF label={tr("Special Notes")} value={bill._specialNotes} wide />}

            {!isMultiItem && (
              <>
                <TF label={tr("Pooja")} value={lang === 'te' && line.name_te ? line.name_te : tr(line.pooja_name || booking?.seva_name || 'Seva')} />
                <TF label={tr("Plan")} value={tr(line.plan_name || booking?.plan_name || 'Daily')} />
                <TF label={tr("Pooja Date")} value={stamp(fmtDate(booking?.scheduled_date || line.scheduled_date || todayISO()))} />
                {(booking?.time_slot || line.time_slot) && <TF label={tr("Time Slot")} value={slotLabel(booking?.time_slot || line.time_slot)} />}
                {booking?.batch_slot && <TF label={tr("Pooja slot")} value={halfLabel(booking.batch_slot)} />}
                {line.vehicle_no && <TF label={tr("Vehicle No")} value={line.vehicle_no} />}
                {festTicketNote(booking, (d) => stamp(fmtDate(d))) && <TF label={tr("Festival plan")} value={festTicketNote(booking, (d) => stamp(fmtDate(d)))} wide />}
              </>
            )}

            {isMultiItem && (
              <div className="col-span-2 bg-amber-50/50 rounded-lg p-3 -mx-1">
                <div className="text-[0.6875rem] text-gray-700 mb-2">{tr("Poojas Booked")}</div>
                <div className="space-y-1.5">
                  {bill.lines.map((l, i) => (
                    <div key={i} className="flex items-center justify-between text-[0.8125rem]">
                      <span className="text-gray-800">
                        {lang === 'te' && l.name_te ? l.name_te : tr(l.pooja_name || l.booking?.seva_name || 'Seva')}
                        <span className="text-gray-600 text-[0.6875rem] ml-1">· {tr(l.plan_name || l.booking?.plan_name || 'Daily')}</span>
                        {l.vehicle_no && <span className="text-gray-600 text-[0.6875rem] ml-1">· {l.vehicle_no}</span>}
                        <span className="text-gray-600 text-[0.6875rem] ml-1">· {stamp(fmtDate(l.booking?.scheduled_date || l.scheduled_date || todayISO()))}</span>
                        {(l.booking?.time_slot || l.time_slot) && <span className="text-gray-600 text-[0.6875rem] ml-1">· {slotLabel(l.booking?.time_slot || l.time_slot)}</span>}
                        {l.booking?.batch_slot && <span className="block text-maroon-700 text-[0.6875rem] font-semibold">{tr('Pooja slot')}: {halfLabel(l.booking.batch_slot)}</span>}
                        {lineValidity(l) && <span className="block text-blue-700 text-[0.6875rem]"><T>Validity</T>: {lineValidity(l)}</span>}
                        {festTicketNote(l.booking, (d) => stamp(fmtDate(d))) && <span className="block text-amber-800 text-[0.6875rem] font-semibold">{festTicketNote(l.booking, (d) => stamp(fmtDate(d)))}</span>}
                      </span>
                      <span className="font-semibold text-gray-700">₹{Number(l.amount || l.booking?.amount || 0).toLocaleString('en-IN')}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="bg-amber-100/60 rounded-lg px-3 py-2 col-span-2 flex items-center justify-between">
              <span className="text-[0.6875rem] text-gray-700"><T>Total Amount (₹)</T></span>
              <span className="font-extrabold text-maroon-800 text-lg">₹ {Number(bill.total || 0).toLocaleString('en-IN')}</span>
            </div>

            <TF label={tr("Payment Mode")} value={bill.utr ? `${tr(modeLabel)} · UTR ${bill.utr}` : tr(modeLabel)} />
            <TF label={tr("Payment Date & Time")} value={bill.paidAt} />

            {isMultiItem && (
              <div className="col-span-2 text-[0.6875rem] text-gray-700">
                <span className="font-medium">{tr("Ticket Numbers")}:</span>{' '}
                <span className="font-mono text-gray-700">{bill.lines.map((l) => l.booking?.ticket_no || l.booking?.booking_code).filter(Boolean).join(', ')}</span>
              </div>
            )}

            {(() => {
              if (isMultiItem) {
                return isDailyOnly ? (
                  <div className="bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 col-span-2 text-center">
                    <div className="text-[0.6875rem] font-semibold text-amber-700">⚠️ <T>Valid for Today only</T></div>
                  </div>
                ) : null
              }
              const planName = (line.plan_name || booking?.plan_name || '').toLowerCase()
              const validUntil = booking?.valid_until || line.booking?.valid_until
              const schedDate = booking?.scheduled_date || line.booking?.scheduled_date

              if (planName.includes('life')) {
                return (
                  <div className="bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2 col-span-2 text-center">
                    <div className="text-[0.6875rem] font-semibold text-emerald-700">✨ <T>Validity</T>: <T>Lifetime</T></div>
                  </div>
                )
              }
              if ((planName.includes('month') || planName.includes('year')) && (validUntil || schedDate)) {
                const fromDate = schedDate ? stamp(fmtDate(schedDate)) : stamp(fmtDate(new Date()))
                const toDate = validUntil ? stamp(fmtDate(validUntil)) : null
                return (
                  <div className="bg-blue-50 border border-blue-200 rounded-lg px-3 py-2 col-span-2">
                    <div className="flex items-center justify-between text-[0.6875rem]">
                      <span className="text-blue-600 font-medium"><T>Validity Period</T>:</span>
                      <span className="font-semibold text-blue-800">{fromDate} → {toDate || <T>As per plan</T>}</span>
                    </div>
                  </div>
                )
              }
              if (isDailyOnly) {
                return (
                  <div className="bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 col-span-2 text-center">
                    <div className="text-[0.6875rem] font-semibold text-amber-700">⚠️ <T>Valid for Today only</T></div>
                  </div>
                )
              }
              return null
            })()}

            <div className="col-span-2 text-[0.5625rem] max-sm:text-[0.75rem] text-gray-700 leading-relaxed border-t border-dashed border-amber-200 pt-3 mt-1">
              <div className="font-semibold text-gray-600 mb-1"><T>Terms & Conditions</T>:</div>
              <ol className="list-decimal list-inside space-y-0.5 pl-1">
                <li><T>Ticket is valid only for the pooja date or validity period mentioned.</T></li>
                <li><T>Refunds are subject to temple policy.</T></li>
                <li><T>Temple is not responsible for lost or damaged tickets.</T></li>
              </ol>
            </div>
          </TicketShell>
        </div>

        <div className="px-5 pt-3 print:hidden"><PrintMobileToggle /></div>
        <div className="flex gap-2 px-5 py-4 border-t border-gray-100 print:hidden">
          <button onClick={() => window.print()} className="btn-outline flex-1 justify-center"><Printer size={15} /> <T>Print Ticket</T></button>
          <button onClick={onClose} className="btn-maroon flex-1 justify-center"><Plus size={15} /> <T>New Booking</T></button>
        </div>
      </div>
    </div>
  )
}
