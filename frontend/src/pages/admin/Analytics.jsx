import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  TrendingUp, TrendingDown, BarChart3, PieChart, Activity, ArrowUpRight, ArrowDownRight,
  Calendar, Filter, RotateCcw, Search, Flame, HandHeart, HandCoins, Gavel, Recycle, UtensilsCrossed,
  IndianRupee, Users, ChevronDown, Download, ShoppingBag,
} from 'lucide-react'
import { AnalyticsAPI } from '../../api/client.js'
import { DateField, Select } from '../../components/common/Field.jsx'
import { toast } from '../../components/common/Dialog.jsx'
import FitText from '../../components/common/FitText.jsx'
import { KpiGrid, PageTitle, fmtDate, inr as inrShared } from '../../components/admin/ui.jsx'
import { T, tr, teTerm, shortUnit } from '../../i18n/LanguageContext.jsx'
import { useFilterParams } from '../../hooks/useUrlState.js'

// The growth % compares the current period so far with the same number of days
// at the start of the previous one (backend /analytics/comparison).
const COMPARE_LABEL = { day: 'vs Yesterday', week: 'vs Same Days Last Week', month: 'vs Same Days Last Month', year: 'vs Same Days Last Year' }
// Calendar dates in IST (toISOString() is UTC — still yesterday before 5:30 AM IST).
const ymdIST = (d) => d.toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
const daysAgoIST = (days) => ymdIST(new Date(Date.now() - days * 24 * 60 * 60 * 1000))
const fmtRange = (r) => (r ? (r.start === r.end ? fmtDate(r.start) : `${fmtDate(r.start)} – ${fmtDate(r.end)}`) : '')

const inr = inrShared   // the shared rule: paise shown as 2 decimals, Indian grouping (QA 2026-12-13)
const num = (n) => Number(n || 0).toLocaleString('en-IN')
// null = nothing to compare with (the previous range had no money) — shown as "—" (QA 2026-12-13, 7-11)
// Axis / tooltip date: "13 Nov" for a day, "Nov 2026" for a month — not the raw "11-13" (QA 2026-12-13, 7-26)
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const axisDate = (s) => {
  const m = String(s || '').match(/^(\d{4})-(\d{2})(?:-(\d{2}))?/)
  if (!m) return s
  const mon = tr(MONTHS[Number(m[2]) - 1] || m[2])
  return m[3] ? `${m[3]} ${mon}` : `${mon} ${m[1]}`
}
const pct = (n) => (n == null ? '—' : (n >= 0 ? '+' : '') + n.toFixed(1) + '%')
const shortNum = (n) => {
  if (n >= 10000000) return (n / 10000000).toFixed(1) + shortUnit('Cr')
  if (n >= 100000) return (n / 100000).toFixed(1) + shortUnit('L')
  if (n >= 1000) return (n / 1000).toFixed(1) + shortUnit('K')
  return num(n)
}

const COLORS = {
  pooja: '#2563eb',
  donation: '#059669',
  hundi: '#d97706',
  auction: '#7c3aed',
  annadanam: '#ea580c',
  waste: '#10b981',
  open_sale: '#be185d',
}
const ICONS = {
  pooja: Flame,
  donation: HandHeart,
  hundi: HandCoins,
  auction: Gavel,
  annadanam: UtensilsCrossed,
  waste: Recycle,
  open_sale: ShoppingBag,
}
const LABELS = {
  pooja: 'Pooja Bookings',
  donation: 'Donations',
  hundi: 'Hundi (cash)',
  auction: 'Auctions',
  annadanam: 'Annadanam',
  waste: 'Other Sales',
  open_sale: 'Open Sale (Stores)',
}
// Every money head, in screen order (Open Sale too — QA 2026-12-13, 7-5)
const METRIC_KEYS = ['pooja', 'donation', 'hundi', 'auction', 'annadanam', 'waste', 'open_sale']

// ── Summary Card ──
function SummaryCard({ icon: Icon, label, amount, count, growth, growthLabel, color, onClick, active }) {
  const isPositive = growth == null || growth >= 0
  return (
    <button
      onClick={onClick}
      className={`min-w-0 overflow-hidden text-left bg-white rounded-xl border shadow-sm p-4 transition-all hover:shadow-md ${active ? 'border-maroon-400 ring-2 ring-maroon-100' : 'border-gray-100'}`}
    >
      <div className="flex items-center gap-2 min-w-0">
        <div className="w-8 h-8 rounded-full grid place-items-center shrink-0" style={{ backgroundColor: color + '15', color }}>
          <Icon size={16} />
        </div>
        <div className="text-[0.75rem] text-gray-500 leading-tight break-words min-w-0">{tr(label)}</div>
      </div>
      {/* Amount gets the full card width; FitText keeps long values readable */}
      <FitText className="mt-2 text-lg font-extrabold text-gray-800 tabular-nums leading-tight">{inr(amount)}</FitText>
      <div className="flex flex-wrap items-center justify-between gap-1 mt-3 pt-2 border-t border-gray-100">
        <span className="text-[0.75rem] text-gray-400 min-w-0 break-words">{num(count)} {tr('txns')}</span>
        <span title={growthLabel} className={`text-[0.75rem] font-semibold flex items-center gap-0.5 shrink-0 ${growth == null ? 'text-gray-400' : isPositive ? 'text-emerald-600' : 'text-red-600'}`}>
          {growth == null ? null : isPositive ? <ArrowUpRight size={14} /> : <ArrowDownRight size={14} />}
          {pct(growth)}
        </span>
      </div>
    </button>
  )
}

// ── Multi-Line Chart (SVG) ──
function MultiLineChart({ data, metrics, height = 250 }) {
  if (!data || !Object.keys(data).length) {
    return (
      <div className="h-64 flex flex-col items-center justify-center text-gray-400">
        <Activity size={32} className="mb-2 opacity-50" />
        <span className="text-sm"><T>No trend data available</T></span>
      </div>
    )
  }

  // Collect all unique dates from all metrics and sort chronologically
  const allDates = new Set()
  metrics.forEach(m => {
    if (Array.isArray(data[m])) {
      data[m].forEach(d => allDates.add(d.date))
    }
  })
  const dates = [...allDates].sort()
  if (!dates.length) return null

  // Create date-to-index map for x-positioning
  const dateIndex = Object.fromEntries(dates.map((d, i) => [d, i]))

  let maxVal = 0
  metrics.forEach(m => {
    (data[m] || []).forEach(d => { if (d.amount > maxVal) maxVal = d.amount })
  })
  maxVal = maxVal || 1

  const padding = { left: 60, right: 20, top: 20, bottom: 40 }
  const chartWidth = 800
  const chartHeight = height
  const plotWidth = chartWidth - padding.left - padding.right
  const plotHeight = chartHeight - padding.top - padding.bottom

  const xScale = (i) => padding.left + (i / Math.max(dates.length - 1, 1)) * plotWidth
  const yScale = (v) => padding.top + plotHeight - (v / maxVal) * plotHeight

  // Generate paths for each metric using actual date positions
  const paths = metrics.map(m => {
    const metricData = data[m] || []
    if (!metricData.length) return { metric: m, path: '', color: COLORS[m] }
    const points = metricData.map(d => `${xScale(dateIndex[d.date])},${yScale(d.amount)}`)
    return { metric: m, path: `M${points.join(' L')}`, color: COLORS[m] }
  }).filter(p => p.path)

  // Y-axis labels
  const yLabels = [0, maxVal * 0.25, maxVal * 0.5, maxVal * 0.75, maxVal].map(v => ({ v, y: yScale(v) }))

  // X-axis labels (show subset)
  const step = Math.ceil(dates.length / 7)
  const xLabels = dates.filter((_, i) => i % step === 0 || i === dates.length - 1)

  return (
    <div className="overflow-x-auto">
      <svg viewBox={`0 0 ${chartWidth} ${chartHeight}`} className="w-full min-w-[600px]" style={{ height }}>
        {/* Grid lines */}
        {yLabels.map(({ v, y }) => (
          <g key={v}>
            <line x1={padding.left} y1={y} x2={chartWidth - padding.right} y2={y} stroke="#e5e7eb" strokeDasharray="4" />
            <text x={padding.left - 8} y={y + 4} textAnchor="end" className="text-[10px] fill-gray-400">{shortNum(v)}</text>
          </g>
        ))}

        {/* Lines */}
        {paths.map(p => (
          <path key={p.metric} d={p.path} fill="none" stroke={p.color} strokeWidth={2.5} strokeLinecap="round" strokeLinejoin="round" />
        ))}

        {/* Data points */}
        {metrics.map(m => (data[m] || []).map((d, i) => (
          <circle key={`${m}-${i}`} cx={xScale(dateIndex[d.date])} cy={yScale(d.amount)} r={3} fill={COLORS[m]} className="hover:r-5 transition-all">
            <title>{axisDate(d.date)}: {inr(d.amount)}</title>
          </circle>
        )))}

        {/* X-axis labels */}
        {xLabels.map((label) => (
          <text key={label} x={xScale(dateIndex[label])} y={chartHeight - 10} textAnchor="middle" className="text-[10px] fill-gray-500">
            {axisDate(label)}
          </text>
        ))}
      </svg>

      {/* Legend */}
      <div className="flex flex-wrap gap-4 justify-center mt-4">
        {metrics.map(m => (
          <div key={m} className="flex items-center gap-2 text-[0.8125rem]">
            <span className="w-3 h-3 rounded-full" style={{ backgroundColor: COLORS[m] }} />
            <span className="text-gray-600">{tr(LABELS[m])}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

// ── Horizontal Bar Chart ──
function HorizontalBarChart({ items, maxItems = 10, color = '#8b1a1a' }) {
  if (!items?.length) {
    return <div className="text-center text-gray-600 py-8 text-sm"><T>No data available</T></div>
  }

  const max = Math.max(...items.map(i => i.amount), 1)
  const display = items.slice(0, maxItems)

  return (
    <div className="space-y-3">
      {display.map((item, i) => (
        <div key={item.name || i} className="group">
          <div className="flex items-center justify-between text-[0.8125rem] mb-1">
            <span className="text-gray-700 font-medium flex-1 mr-2 leading-tight">
              {item.rank && <span className="text-gray-400 mr-1.5">#{item.rank}</span>}
              {teTerm(item.name)}
            </span>
            <span className="font-semibold text-gray-800 tabular-nums shrink-0">{inr(item.amount)}</span>
          </div>
          <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
            <div
              className="h-full rounded-full transition-all group-hover:opacity-80"
              style={{ width: `${(item.amount / max) * 100}%`, backgroundColor: color }}
            />
          </div>
          {item.count !== undefined && (
            <div className="text-[0.6875rem] text-gray-400 mt-0.5">{num(item.count)} {tr('transactions')}</div>
          )}
        </div>
      ))}
    </div>
  )
}

// ── Donut Chart ──
// Centre text geometry, in the chart's 180×180 units. The hole is the ring's inner
// radius (65 − 28/2 = 51); text keeps DONUT_CLEAR units of space from the ring.
const DONUT_HOLE = 51
const DONUT_CLEAR = 6
const DONUT_MIN_FONT = 9        // below this a full amount is too small to read → short form

// Largest font size (≤ base) at which a line of text fits inside the hole. The
// text sits on `baseline`; its farthest edge from the centre (cap top or
// descender) decides how wide the circle is there. Width scales with font size,
// so `widthAtBase` (measured once at `base`) gives the width at any size.
function fitDonutFont(widthAtBase, base, baseline, center = 90) {
  const R = DONUT_HOLE - DONUT_CLEAR
  for (let fs = base; fs >= 4; fs -= 0.25) {
    const d = Math.max(Math.abs(baseline - 0.75 * fs - center), Math.abs(baseline + 0.25 * fs - center))
    const room = d < R ? 2 * Math.sqrt(R * R - d * d) : 0
    if (widthAtBase * (fs / base) <= room) return fs
  }
  return 4
}

function DonutChart({ segments, size = 180, label }) {
  const total = segments.reduce((s, seg) => s + seg.value, 0) || 1
  let cumulative = 0
  const radius = 65
  const strokeWidth = 28
  const circumference = 2 * Math.PI * radius

  // Fit the centre text to the hole: measure it, shrink as needed, and fall back
  // to the short form (₹1.0Cr) when the full amount would be unreadably small.
  const caption = label || tr('Total')
  const full = inr(total)
  const short = '₹' + shortNum(total)
  const LABEL_Y = 82, AMOUNT_Y = 103, LABEL_BASE = 11, AMOUNT_BASE = 16
  // An empty, hidden <text> React never fills: measuring writes only into it, so
  // the visible text nodes (and the hover <title>) stay React's alone.
  const probeRef = useRef(null)
  const [fit, setFit] = useState({ key: '', label: LABEL_BASE, amount: AMOUNT_BASE, compact: false })
  const fitKey = `${caption}|${full}`
  useLayoutEffect(() => {
    let alive = true
    const measure = () => {
      const probe = probeRef.current
      if (!alive || !probe || !probe.getComputedTextLength) return
      const widthAt = (text, base, weight) => {
        probe.setAttribute('font-size', base); probe.setAttribute('font-weight', weight); probe.textContent = text
        return probe.getComputedTextLength()
      }
      const labelFs = fitDonutFont(widthAt(caption, LABEL_BASE, 400), LABEL_BASE, LABEL_Y)
      let amountFs = fitDonutFont(widthAt(full, AMOUNT_BASE, 700), AMOUNT_BASE, AMOUNT_Y)
      let compact = false
      if (amountFs < DONUT_MIN_FONT && short !== full) {
        compact = true
        amountFs = fitDonutFont(widthAt(short, AMOUNT_BASE, 700), AMOUNT_BASE, AMOUNT_Y)
      }
      probe.textContent = ''
      setFit({ key: fitKey, label: labelFs, amount: amountFs, compact })
    }
    measure()
    // Web fonts change text widths once they load.
    document.fonts?.ready?.then(measure).catch(() => {})
    return () => { alive = false }
  }, [fitKey]) // eslint-disable-line react-hooks/exhaustive-deps
  const fitted = fit.key === fitKey

  return (
    <div className="flex flex-col items-center">
      <svg width={size} height={size} viewBox="0 0 180 180">
        <circle cx="90" cy="90" r={radius} fill="none" stroke="#f3f4f6" strokeWidth={strokeWidth} />
        {segments.map((seg, i) => {
          const pct = seg.value / total
          const dashArray = `${pct * circumference} ${circumference}`
          const rotation = cumulative * 360 - 90
          cumulative += pct
          return (
            <circle
              key={i}
              cx="90" cy="90" r={radius}
              fill="none"
              stroke={seg.color}
              strokeWidth={strokeWidth}
              strokeDasharray={dashArray}
              transform={`rotate(${rotation} 90 90)`}
              className="transition-all hover:opacity-80"
            >
              <title>{tr(seg.label)}: {inr(seg.value)} ({(pct * 100).toFixed(1)}%)</title>
            </circle>
          )
        })}
        <text ref={probeRef} x="0" y="0" visibility="hidden" aria-hidden="true" />
        <text x="90" y={LABEL_Y} textAnchor="middle" fontSize={fitted ? fit.label : LABEL_BASE} className="fill-gray-500">{caption}</text>
        <text x="90" y={AMOUNT_Y} textAnchor="middle" fontSize={fitted ? fit.amount : AMOUNT_BASE} className="font-bold fill-gray-800">
          {fitted && fit.compact ? short : full}
          <title>{full}</title>
        </text>
      </svg>
      <div className="flex flex-wrap gap-3 justify-center mt-3">
        {segments.slice(0, 6).map((seg, i) => (
          <div key={i} className="flex items-center gap-1.5 text-[0.75rem]">
            <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: seg.color }} />
            <span className="text-gray-600">{tr(seg.label)}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

// ── Funnel Chart ──
function FunnelChart({ funnel, pending }) {
  const stages = [
    { key: 'collected', label: 'Collected', color: '#f59e0b' },
    { key: 'verified', label: 'Verified', color: '#3b82f6' },
    { key: 'deposited', label: 'Deposited', color: '#10b981' },
  ]
  const maxCount = Math.max(...stages.map(s => funnel[s.key]?.count || 0), 1)

  return (
    <div className="space-y-4">
      {stages.map((stage, i) => {
        const data = funnel[stage.key] || { count: 0, amount: 0 }
        const width = (data.count / maxCount) * 100
        return (
          <div key={stage.key}>
            <div className="flex items-center justify-between text-[0.8125rem] mb-1.5">
              <span className="font-medium text-gray-700">{tr(stage.label)}</span>
              <span className="font-semibold text-gray-800">{inr(data.amount)}</span>
            </div>
            <div className="h-8 bg-gray-100 rounded-lg overflow-hidden relative">
              <div
                className="h-full rounded-lg flex items-center justify-center text-white text-[0.75rem] font-semibold transition-all"
                style={{ width: `${Math.max(width, 10)}%`, backgroundColor: stage.color }}
              >
                {num(data.count)} {tr('bags')}
              </div>
            </div>
            {i < stages.length - 1 && (
              <div className="flex justify-center my-1">
                <ChevronDown size={16} className="text-gray-300" />
              </div>
            )}
          </div>
        )
      })}

      {/* Pending alerts */}
      {(pending?.verification?.count > 0 || pending?.deposit?.count > 0) && (
        <div className="mt-4 pt-4 border-t border-gray-100">
          <div className="text-[0.75rem] font-semibold text-gray-500 mb-2 uppercase tracking-wide"><T>Pending Actions</T></div>
          {pending.verification?.count > 0 && (
            <div className="flex items-center justify-between text-[0.8125rem] py-1.5 text-amber-700 bg-amber-50 rounded-lg px-3 mb-2">
              <span>{num(pending.verification.count)} {tr('awaiting verification')}</span>
              <span className="font-semibold">{inr(pending.verification.amount)}</span>
            </div>
          )}
          {pending.deposit?.count > 0 && (
            <div className="flex items-center justify-between text-[0.8125rem] py-1.5 text-blue-700 bg-blue-50 rounded-lg px-3">
              <span>{num(pending.deposit.count)} {tr('awaiting deposit')}</span>
              <span className="font-semibold">{inr(pending.deposit.amount)}</span>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ── Comparison Card ──
function ComparisonCard({ label, current, previous, growth, range }) {
  const isPositive = growth == null || growth >= 0
  return (
    <div className="bg-gray-50 rounded-lg p-4">
      <div className="text-[0.75rem] text-gray-500 mb-2">{tr(label)}</div>
      <div className="flex items-end justify-between">
        <div>
          <div className="text-xl font-bold text-gray-800">{inr(current)}</div>
          <div className="text-[0.75rem] text-gray-400">{tr(`vs ${inr(previous)} prev`)}</div>
          {range && <div className="text-[0.6875rem] text-gray-400 mt-0.5">{range}</div>}
        </div>
        <div className={`flex items-center gap-1 px-2 py-1 rounded-full text-[0.8125rem] font-semibold ${growth == null ? 'bg-gray-100 text-gray-500' : isPositive ? 'bg-emerald-100 text-emerald-700' : 'bg-red-100 text-red-700'}`}>
          {growth == null ? null : isPositive ? <TrendingUp size={14} /> : <TrendingDown size={14} />}
          {pct(growth)}
        </div>
      </div>
    </div>
  )
}

// ── Main Analytics Page ──
export default function Analytics() {
  const todayISO = ymdIST(new Date())
  const thirtyDaysAgo = daysAgoIST(30)

  // filters - persisted in URL for state preservation across navigation
  const {
    start, setStart, end, setEnd, granularity, setGranularity,
    selectedMetric, setSelectedMetric, comparisonPeriod, setComparisonPeriod, setFilters,
  } = useFilterParams({
    start: thirtyDaysAgo, end: todayISO, granularity: 'daily', selectedMetric: 'all', comparisonPeriod: 'month',
  })
  const [loading, setLoading] = useState(true)

  // Draft filter values — edits stay local until the user clicks Apply
  const [draft, setDraft] = useState({ start, end, granularity, comparisonPeriod })
  useEffect(() => { setDraft({ start, end, granularity, comparisonPeriod }) }, [start, end, granularity, comparisonPeriod])
  const setDraftField = (field, value) => setDraft((d) => ({ ...d, [field]: value }))
  const isDirty = draft.start !== start || draft.end !== end
    || draft.granularity !== granularity || draft.comparisonPeriod !== comparisonPeriod
  const applyFilters = () => {
    if (!draft.start || !draft.end) { toast(tr('Select both start and end dates'), 'error'); return }
    if (!isDirty) { load(); return }
    // One URL update for all four values (separate setters can overwrite each other)
    setFilters({ start: draft.start, end: draft.end, granularity: draft.granularity, comparisonPeriod: draft.comparisonPeriod })
  }

  const [summary, setSummary] = useState(null)
  const [trends, setTrends] = useState(null)
  const [comparison, setComparison] = useState(null)
  const [topPoojas, setTopPoojas] = useState(null)
  const [topDonations, setTopDonations] = useState(null)
  const [paymentModes, setPaymentModes] = useState(null)
  const [hundiFunnel, setHundiFunnel] = useState(null)
  const [donationBreakdown, setDonationBreakdown] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [summ, trnd, comp, topP, topD, pmodes, funnel, donBrk] = await Promise.all([
        AnalyticsAPI.summary({ start, end }),
        AnalyticsAPI.trends({ metric: 'all', granularity, start, end }),
        AnalyticsAPI.comparison({ metric: 'all', period: comparisonPeriod }),
        AnalyticsAPI.top({ type: 'poojas', limit: 10, start, end }),
        AnalyticsAPI.top({ type: 'donations', limit: 10, start, end }),
        AnalyticsAPI.paymentModes({ granularity: 'daily', start, end }),
        AnalyticsAPI.hundiFunnel({ start, end }),
        AnalyticsAPI.breakdown({ metric: 'donation', dimension: 'fund', start, end }),
      ])
      setSummary(summ)
      setTrends(trnd)
      setComparison(comp)
      setTopPoojas(topP)
      setTopDonations(topD)
      setPaymentModes(pmodes)
      setHundiFunnel(funnel)
      setDonationBreakdown(donBrk)
    } catch (err) {
      toast(tr('Failed to load analytics'), 'error')
    } finally {
      setLoading(false)
    }
  }, [start, end, granularity, comparisonPeriod])

  useEffect(() => { load() }, [load])

  const refresh = () => { load(); toast(tr('Analytics refreshed'), 'info') }

  // Presets
  const setPreset = (days) => {
    setDraft((d) => ({ ...d, start: daysAgoIST(days), end: ymdIST(new Date()) }))
  }

  // Prepare chart data
  const metricsToShow = selectedMetric === 'all'
    ? METRIC_KEYS
    : [selectedMetric]

  // Donation breakdown for donut
  const donationSegments = (donationBreakdown?.items || []).map((item, i) => ({
    label: teTerm(item.label),
    value: item.amount,
    color: ['#8b1a1a', '#ea580c', '#059669', '#2563eb', '#7c3aed', '#d97706'][i % 6],
  }))

  // Payment mode donut
  // Every mode of every head (hundi cash included) — its total is the money total (QA 2026-12-13, 7-13)
  const MODE_COLORS = { Cash: '#059669', Online: '#3b82f6', Card: '#7c3aed', Cheque: '#d97706', 'Bank Transfer': '#0891b2' }
  const paymentSegments = (paymentModes?.summary?.modes || []).filter((m) => m.amount > 0)
    .map((m) => ({ label: tr(m.mode), value: m.amount, color: MODE_COLORS[m.mode] || '#6b7280' }))
  // The tiles' % compares the selected range with the range of the same length just before it
  const growthNote = summary?.previous
    ? tr('Change % compares {current} with {previous}').replace('{current}', fmtRange(summary.range)).replace('{previous}', fmtRange(summary.previous))
    : ''

  return (
    <div className="space-y-6">
      {/* Page title, then the period controls in their own card under it (2026-12-11): in the title's
          actions they squeezed the title to nothing at 1366 and covered it */}
      <div>
      <PageTitle title={tr("Analytics & Trends")} subtitle={tr("Comprehensive insights across all temple operations")} />
            <div className="bg-white rounded-xl border border-gray-100 shadow-sm px-4 py-3 flex flex-wrap items-center gap-x-2.5 gap-y-2">
              <div className="flex gap-1.5">
                {[['7d', 7], ['30d', 30], ['90d', 90], ['1Y', 365]].map(([label, days]) => (
                  <button
                    key={label}
                    onClick={() => setPreset(days)}
                    className={`px-2.5 py-1.5 rounded-lg text-[0.8125rem] font-medium transition ${
                      draft.start === daysAgoIST(days)
                        ? 'bg-maroon-700 text-white'
                        : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
                    }`}
                  >
                    {tr(label)}
                  </button>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <DateField value={draft.start} onChange={(e) => { const v = e.target.value; setDraft((d) => ({ ...d, start: v, end: d.end && v > d.end ? '' : d.end })) }} className="input !py-1.5 !text-sm w-[9.5rem]" />
                <span className="text-gray-400">–</span>
                <DateField value={draft.end} onChange={(e) => setDraftField('end', e.target.value)} min={draft.start} className="input !py-1.5 !text-sm w-[9.5rem]" />
              </div>
              <div className="flex flex-wrap items-center gap-2 xl:ml-auto">
              <Select value={draft.granularity} onChange={(e) => setDraftField('granularity', e.target.value)} className="input !py-1.5 !text-sm w-auto min-w-[7.5rem]">
                <option value="daily">{tr('Daily')}</option>
                <option value="weekly">{tr('Weekly')}</option>
                <option value="monthly">{tr('Monthly')}</option>
              </Select>
              <Select value={draft.comparisonPeriod} onChange={(e) => setDraftField('comparisonPeriod', e.target.value)} className="input !py-1.5 !text-sm w-auto min-w-[11rem]">
                <option value="day">{tr('vs Yesterday')}</option>
                <option value="week">{tr(COMPARE_LABEL.week)}</option>
                <option value="month">{tr(COMPARE_LABEL.month)}</option>
                <option value="year">{tr(COMPARE_LABEL.year)}</option>
              </Select>
              <div className="flex items-center gap-2 shrink-0">
              <button onClick={applyFilters} disabled={loading} className="btn-maroon !py-1.5 !px-3 !text-sm shrink-0">
                <Search size={14} />{' '}<T>Apply</T>
                {isDirty && <span className="ml-1 w-1.5 h-1.5 rounded-full bg-amber-300" aria-hidden="true" />}
              </button>
              <button onClick={refresh} className="btn-outline !py-1.5 !px-3 !text-sm" disabled={loading}>
                <RotateCcw size={15} className={loading ? 'animate-spin' : ''} /> <T>Refresh</T>
              </button>
              </div>
              </div>
            </div>
      </div>

      {/* Summary Cards */}
      {summary && (
        <KpiGrid variant="cards" className="">
          {METRIC_KEYS.map(key => {
            const m = summary.metrics[key] || {}
            return (
              <SummaryCard
                key={key}
                icon={ICONS[key]}
                label={LABELS[key]}
                amount={m.amount || 0}
                count={m.count || 0}
                growth={m.growth_amount ?? null}
                growthLabel={growthNote}
                color={COLORS[key]}
                onClick={() => setSelectedMetric(selectedMetric === key ? 'all' : key)}
                active={selectedMetric === key}
              />
            )
          })}
        </KpiGrid>
      )}
      {summary && growthNote && <div className="-mt-3 text-[0.75rem] text-gray-500">{growthNote}</div>}

      {/* Total Revenue Card */}
      {summary && (
        <div className="bg-gradient-to-r from-maroon-800 to-maroon-700 rounded-xl p-6 text-white">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <div className="text-cream/70 text-sm"><T>Total Revenue</T></div>
              <div className="text-3xl font-extrabold mt-1">{inr(summary.total_revenue)}</div>
              <div className="text-cream/60 text-sm mt-1">{num(summary.total_transactions)} {tr('transactions')} · {tr('Avg')} {inr(summary.avg_transaction)}</div>
              {/* Gold / silver estimate: not money, never in the total (QA 2026-12-13, 7-1) */}
              {summary.hundi_valuables?.count > 0 && (
                <div className="text-cream/60 text-[0.75rem] mt-1">{tr('Hundi valuables (est.)')}: {inr(summary.hundi_valuables.amount)} · <T>not in the total</T></div>
              )}
            </div>
            <div className="flex flex-wrap gap-4">
              {comparison?.total && (
                <ComparisonCard
                  label={tr(COMPARE_LABEL[comparisonPeriod] || 'vs Last Month')}
                  range={comparison.current && comparison.previous ? `${fmtRange(comparison.current)} · ${fmtRange(comparison.previous)}` : ''}
                  current={comparison.total.current_amount}
                  previous={comparison.total.previous_amount}
                  growth={comparison.total.growth}
                />
              )}
            </div>
          </div>
        </div>
      )}

      {/* Trends Chart */}
      <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-5">
        <div className="flex items-center justify-between mb-4">
          <h2 className="font-serif text-lg font-bold text-gray-800 flex items-center gap-2">
            <Activity size={20} className="text-maroon-600" />
            <T>Revenue Trends</T>
          </h2>
          <Select value={selectedMetric} onChange={(e) => setSelectedMetric(e.target.value)} className="input !py-1.5 !text-sm w-auto min-w-[10rem]">
            <option value="all">{tr('All Metrics')}</option>
            {Object.entries(LABELS).map(([k, v]) => <option key={k} value={k}>{tr(v)}</option>)}
          </Select>
        </div>
        {trends && <MultiLineChart data={trends} metrics={metricsToShow} />}
      </div>

      {/* Middle Row: Top Performers + Payment Modes */}
      <div className="grid lg:grid-cols-3 gap-5">
        {/* Top Poojas */}
        <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-5 flex flex-col">
          <h3 className="font-serif text-lg font-bold text-gray-800 mb-4 flex items-center gap-2">
            <Flame size={18} className="text-blue-600" />
            <T>Top Poojas</T>
          </h3>
          {/* Height follows the Payment Mode card on desktop; the list scrolls inside */}
          <div className="relative flex-1 min-h-0">
            <div className="max-h-80 overflow-y-auto pr-2 lg:max-h-none lg:absolute lg:inset-0">
              <HorizontalBarChart items={topPoojas?.items} color={COLORS.pooja} />
            </div>
          </div>
        </div>

        {/* Top Donation Categories */}
        <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-5 flex flex-col">
          <h3 className="font-serif text-lg font-bold text-gray-800 mb-4 flex items-center gap-2">
            <HandHeart size={18} className="text-emerald-600" />
            <T>Top Donation Categories</T>
          </h3>
          {/* Height follows the Payment Mode card on desktop; the list scrolls inside */}
          <div className="relative flex-1 min-h-0">
            <div className="max-h-80 overflow-y-auto pr-2 lg:max-h-none lg:absolute lg:inset-0">
              <HorizontalBarChart items={topDonations?.items} color={COLORS.donation} />
            </div>
          </div>
        </div>

        {/* Payment Mode Split */}
        <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-5">
          <h3 className="font-serif text-lg font-bold text-gray-800 mb-4 flex items-center gap-2">
            <IndianRupee size={18} className="text-amber-600" />
            <T>Payment Mode Split</T>
          </h3>
          {paymentSegments.length > 0 && <DonutChart segments={paymentSegments} label={tr('Revenue')} />}
          {paymentModes?.summary && (
            <div className="mt-4 space-y-1.5">
              {(paymentModes.summary.modes || []).map((m) => (
                <div key={m.mode} className="flex items-center gap-2 text-[0.8125rem]">
                  <span className="w-3 h-3 rounded-full shrink-0" style={{ backgroundColor: MODE_COLORS[m.mode] || '#6b7280' }} />
                  <span className="flex-1 text-gray-700">{tr(m.mode)}</span>
                  <span className="font-semibold text-gray-800 tabular-nums">{inr(m.amount)}</span>
                  <span className="w-12 text-right text-gray-500 tabular-nums">{m.pct}%</span>
                </div>
              ))}
              <div className="flex items-center gap-2 text-[0.8125rem] pt-1.5 border-t border-gray-100 font-semibold">
                <span className="flex-1 text-gray-700"><T>Total</T></span>
                <span className="text-gray-800 tabular-nums">{inr(paymentModes.summary.total)}</span>
                <span className="w-12" />
              </div>
              <div className="text-[0.6875rem] text-gray-500"><T>All heads, hundi cash included.</T></div>
            </div>
          )}
        </div>
      </div>

      {/* Bottom Row: Donation Breakdown + Hundi Funnel */}
      <div className="grid lg:grid-cols-2 gap-5">
        {/* Donation by Category */}
        <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-5">
          <h3 className="font-serif text-lg font-bold text-gray-800 mb-4 flex items-center gap-2">
            <PieChart size={18} className="text-maroon-600" />
            <T>Donations by Category</T>
          </h3>
          <div className="flex justify-center">
            {donationSegments.length > 0 && <DonutChart segments={donationSegments} size={200} />}
          </div>
        </div>

        {/* Hundi Collection Funnel */}
        <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-5">
          <h3 className="font-serif text-lg font-bold text-gray-800 mb-4 flex items-center gap-2">
            <HandCoins size={18} className="text-amber-600" />
            <T>Hundi Collection Pipeline (cash)</T>
          </h3>
          {hundiFunnel && <FunnelChart funnel={hundiFunnel.funnel} pending={hundiFunnel.pending} />}
          {hundiFunnel?.valuables?.count > 0 && (
            <div className="mt-3 text-[0.75rem] text-gray-500">{tr('Hundi valuables (est.)')}: {inr(hundiFunnel.valuables.amount)} · <T>not in the total</T></div>
          )}
        </div>
      </div>

      {/* Revenue Share */}
      {summary?.revenue_share && (
        <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-5">
          <h3 className="font-serif text-lg font-bold text-gray-800 mb-4"><T>Revenue Distribution</T></h3>
          <div className="h-8 flex rounded-lg overflow-hidden">
            {Object.entries(summary.revenue_share).map(([key, pct]) => (
              pct > 0 && (
                <div
                  key={key}
                  className="h-full flex items-center justify-center text-white text-[0.75rem] font-semibold transition-all hover:opacity-90"
                  style={{ width: `${pct}%`, backgroundColor: COLORS[key], minWidth: pct > 5 ? 'auto' : '0' }}
                  title={`${tr(LABELS[key])}: ${pct}%`}
                >
                  {pct >= 8 && `${pct}%`}
                </div>
              )
            ))}
          </div>
          <div className="flex flex-wrap gap-4 mt-3">
            {Object.entries(summary.revenue_share).map(([key, pct]) => (
              pct > 0 && (
                <div key={key} className="flex items-center gap-2 text-[0.8125rem]">
                  <span className="w-3 h-3 rounded-full" style={{ backgroundColor: COLORS[key] }} />
                  <span className="text-gray-600">{tr(LABELS[key])}</span>
                  <span className="font-semibold text-gray-800">{pct}%</span>
                </div>
              )
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
