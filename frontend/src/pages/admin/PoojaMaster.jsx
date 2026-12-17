import React, { useEffect, useState, useMemo } from 'react'
import {
  Plus, Pencil, Trash2, X, RotateCcw, Info, Save, Trash,
  Flame, Layers, CalendarCheck, Clock, LayoutGrid, ArrowUp, ArrowDown, ChevronsUpDown,
} from 'lucide-react'
import { PageTitle, StatTile, KpiGrid, SearchInput, Pill, num } from '../../components/admin/ui.jsx'
import { PoojasAPI, getErrorMessage } from '../../api/client.js'
import { useAuth } from '../../auth/AuthContext.jsx'
import { Select, Toggle, NumberField, Combobox, DateField } from '../../components/common/Field.jsx'
import { confirmDialog, toast } from '../../components/common/Dialog.jsx'
import { useSortableTable, SortPanel } from '../../components/common/SortableTable.jsx'
import { T, tr, clock12, stamp } from '../../i18n/LanguageContext.jsx'

const fmtDay = (iso) => (iso ? stamp(new Date(`${iso}T00:00:00`).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })) : '')
import { sanitizeName, poojaFeeError } from '../../lib/validation.js'
import { TEMPLE_HOURS, fromTimeInput, normalizeSlot, sortSlots, slotPeriod, isTempleHours, todayIST } from '../../lib/slots.js'

const CAT_OPTIONS = [
  { value: 'Daily', label: 'Daily Pooja' }, { value: 'Monthly', label: 'Monthly Pooja' },
  { value: 'Long-Term', label: 'Long-Term Pooja' }, { value: 'Occasion', label: 'Special Pooja' },
  { value: 'Festival', label: 'Festival' }, { value: 'Vehicle', label: 'Vehicle Pooja' },
]
const CAT_LABEL = Object.fromEntries(CAT_OPTIONS.map((c) => [c.value, c.label]))
const VALIDITY_TYPES = ['Days', 'Months', 'One-Time', 'Life Long', 'Years']
const UNITS = ['Days', 'Months', 'Years']
const FREQUENCY_TYPES = ['Per Day', 'Per Month', 'Per Year', 'One-Time', 'Per Visit']

// ── derivations (match the reference) ────────────────────────────────────────
function catsOf(p) {
  const cats = [CAT_LABEL[p.category] || p.category]
  if (p.category === 'Daily' && p.plans.some((pl) => pl.plan_name === 'Monthly')) cats.push('Monthly Pooja')
  return cats
}
function validityDisplay(p) {
  const types = [...new Set(p.plans.map((pl) => pl.validity_type).filter(Boolean))]
  // Each validity type is a word of its own; the "(Plan Based)" suffix is too.
  const label = types.map((x) => tr(x)).join(', ')
  return p.plans.length > 1 ? `${label} (${tr('Plan Based')})` : label
}
function rateLines(p) {
  if (p.plans.length === 0) return ['—']
  if (p.plans.every((pl) => pl.committee_decided)) return ['₹0']
  if (p.plans.length === 1) return [p.plans[0].committee_decided ? '₹0' : `₹${num(p.plans[0].fee)}`]
  return p.plans.map((pl) => `${tr(pl.plan_name)} ₹${pl.committee_decided ? '0' : num(pl.fee)}`)
}
// Time Slot column: the first active plan's fixed timing (or a count when there are several)
function slotSummary(p) {
  const slots = (p.plans.find((pl) => pl.active && pl.time_slots?.length) || {}).time_slots || []
  if (slots.length === 0) return '—'
  if (slots.length === 1) return isTempleHours(slots[0]) ? `${tr('Temple hours')} (${clock12(slots[0])})` : clock12(slots[0])
  return `${slots.length} ${tr('slots')} (${clock12(slots[0])} …)`
}

// Fixed timings of one plan: a time, a range, or the temple hours.
function PlanSlotsEditor({ slots, onChange }) {
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [range, setRange] = useState(false)
  const [err, setErr] = useState('')
  const add = (slot) => {
    const s = normalizeSlot(slot)
    if (!s) { setErr(tr('Enter a valid time — for a range, the end must be after the start.')); return }
    setErr('')
    if (!slots.includes(s)) onChange(sortSlots([...slots, s]))
    setFrom(''); setTo('')
  }
  const addTyped = () => {
    if (!from) { setErr(tr('Pick a time first.')); return }
    add(range ? `${fromTimeInput(from)} - ${fromTimeInput(to)}` : fromTimeInput(from))
  }
  const groups = ['Morning', 'Evening'].map((g) => [g, slots.filter((s) => slotPeriod(s) === g)]).filter(([, l]) => l.length)
  return (
    <div className="mt-3">
      <label className="label"><T>Time Slots</T></label>
      {slots.length === 0 && <div className="text-[0.75rem] text-gray-400 mb-2"><T>No fixed timing — bookings offer the slots from Settings.</T></div>}
      {groups.map(([g, list]) => (
        <div key={g} className="flex items-start gap-2 mb-1.5">
          <span className="text-[0.6875rem] font-semibold text-gray-500 w-14 pt-1 shrink-0">{tr(g)}</span>
          <div className="flex flex-wrap gap-1.5">
            {list.map((s) => (
              <span key={s} className="inline-flex items-center gap-1 pl-2 pr-1 py-0.5 rounded-md bg-amber-50 border border-amber-200 text-[0.75rem] text-amber-800">
                {isTempleHours(s) ? `${tr('Temple hours')} ${clock12(s)}` : clock12(s)}
                <button type="button" onClick={() => onChange(slots.filter((x) => x !== s))} aria-label={`${tr('Remove')} ${s}`} className="text-amber-500 hover:text-red-600"><X size={12} /></button>
              </span>
            ))}
          </div>
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-2 mt-2">
        <input type="time" className="input !w-28 !py-1.5" value={from} onChange={(e) => setFrom(e.target.value)} aria-label={tr('Time')} />
        {range && <><span className="text-gray-400 text-[0.75rem]"><T>to</T></span><input type="time" className="input !w-28 !py-1.5" value={to} onChange={(e) => setTo(e.target.value)} aria-label={tr('End time')} /></>}
        <label className="flex items-center gap-1 text-[0.75rem] text-gray-600 cursor-pointer"><input type="checkbox" checked={range} onChange={(e) => setRange(e.target.checked)} /> <T>Range</T></label>
        <button type="button" onClick={addTyped} className="px-2.5 py-1.5 rounded-lg border border-maroon-300 text-maroon-700 text-[0.75rem] font-semibold hover:bg-maroon-50"><Plus size={12} className="inline -mt-0.5" /> <T>Add Slot</T></button>
        {!slots.includes(TEMPLE_HOURS) && <button type="button" onClick={() => add(TEMPLE_HOURS)} className="px-2.5 py-1.5 rounded-lg border border-gray-200 text-gray-600 text-[0.75rem] hover:bg-gray-50"><T>Temple hours</T></button>}
      </div>
      {err && <div role="alert" className="text-[0.6875rem] text-red-600 mt-1">{err}</div>}
    </div>
  )
}

// A festival pooja's season (2026-12-10, Festival Master removed): the same rules the server checks —
// both dates or none, Season to not before Season from, Active only with a season that is not over.
function seasonError(d) {
  const from = d.season_from || ''
  const to = d.season_to || ''
  if (from && !to) return { to: tr('Enter both season dates: Season from and Season to.') }
  if (to && !from) return { from: tr('Enter both season dates: Season from and Season to.') }
  if (from && to && to < from) return { to: tr('Season to cannot be before Season from.') }
  if (d.active && !from) return { from: tr('Set the season dates (Season from and Season to) and the price before making this festival pooja Active.') }
  if (d.active && to < todayIST()) return { to: tr("This pooja's season is over. Set the new season dates and price before making it Active.") }
  return {}
}

// Committee Decided removed per Item 3 - all poojas have fixed rates now
const emptyPlan = () => ({ plan_name: '', frequency: '', rate_type: 'Fixed', fee: '', validity_type: '', validity_value: '', validity_unit: '', time_slots: [], active: true })

// Helper to get primary rate for sorting
function getPrimaryRate(p) {
  if (!p.plans || p.plans.length === 0) return 0
  const firstPlan = p.plans[0]
  return firstPlan.committee_decided ? 0 : (firstPlan.fee || 0)
}

// Sortable columns configuration
const SORT_COLUMNS = [
  { key: 'name', label: 'Pooja Name', type: 'text' },
  { key: 'category', label: 'Category', type: 'text' },
  { key: 'primary_rate', label: 'Rate', type: 'number' },
  { key: 'active', label: 'Status', type: 'text' },
]

export default function PoojaMaster() {
  const { user } = useAuth()
  const canWrite = user?.role !== 'Accountant'
  const isAdmin = ['Admin', 'Administrator'].includes(user?.role)
  const [items, setItems] = useState([])
  const [stats, setStats] = useState(null)
  // filters - using local state for instant filtering
  const [q, setQ] = useState('')
  const [cat, setCat] = useState('')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const [drawer, setDrawer] = useState(null)
  const [saving, setSaving] = useState(false)   // one click saves once (FORM-RULES 6)
  const [seasonErr, setSeasonErr] = useState({})   // Season from / to messages, under the fields
  const SIZE = 15

  const load = () => Promise.all([PoojasAPI.admin(), PoojasAPI.stats().catch(() => null)])
    .then(([d, s]) => {
      // Deduplicate items by ID to prevent duplicate rows
      const rawItems = d.items || []
      const seen = new Set()
      const uniqueItems = rawItems.filter(item => {
        if (seen.has(item.id)) return false
        seen.add(item.id)
        return true
      })
      setItems(uniqueItems)
      if (s) setStats(s)
    })
  useEffect(() => { load() }, [])

  const filtered = useMemo(() => items.filter((p) => {
    if (q && !(p.name.toLowerCase().includes(q.toLowerCase()) || (p.code || '').toLowerCase().includes(q.toLowerCase()))) return false
    if (cat && !catsOf(p).includes(cat)) return false
    if (status === 'Active' && !p.active) return false
    if (status === 'Inactive' && p.active) return false
    return true
  }).map((p) => ({ ...p, primary_rate: getPrimaryRate(p) })), [items, q, cat, status])

  // Sorting
  const { sortedRows, sorts, handleColumnClick, removeSort, clearSorts, getSortIndex, getSortDirection } = useSortableTable(filtered, SORT_COLUMNS, [{ key: 'name', direction: 'asc' }])

  const pageCount = Math.max(1, Math.ceil(sortedRows.length / SIZE))
  const rows = sortedRows.slice((page - 1) * SIZE, page * SIZE)

  function openCreate() { setSeasonErr({}); setDrawer({ mode: 'create', data: { name: '', code: '', category: 'Daily', description: '', active: true, season_from: '', season_to: '', plans: [emptyPlan()] } }) }
  function openEdit(p) {
    setSeasonErr({})
    setDrawer({ mode: 'edit', season: p.season || null, data: {
      id: p.id, name: p.name, code: p.code, category: p.category, description: p.description || '',
      active: p.active, season_from: p.season?.from || '', season_to: p.season?.to || '',
      plans: p.plans.map((pl) => ({ plan_name: pl.plan_name, frequency: pl.frequency || '', rate_type: pl.committee_decided ? 'Committee' : 'Fixed', fee: pl.fee ?? '', validity_type: pl.validity_type || '', validity_value: pl.validity_value ?? '', validity_unit: pl.validity_unit || '', time_slots: pl.time_slots || [], active: pl.active }))
    } })
  }
  async function remove(p) {
    if (!(await confirmDialog({ title: tr('Delete pooja') + ` "${tr(p.name)}"?`, message: tr('This cannot be undone. Poojas with bookings must be marked Inactive instead.'), tone: 'danger', confirmLabel: tr('Delete') }))) return
    try { await PoojasAPI.remove(p.id); toast(tr('Pooja deleted.')); load() }
    catch (ex) { toast(getErrorMessage(ex, tr('Could not delete this pooja.')), 'error') }
  }
  // One click Active / Inactive (client, 2026-11-26): an inactive pooja leaves the Counter Billing and
  // Advance Booking lists; the Administrator switches a festival pooja on again before its season.
  async function toggleActive(p) {
    try {
      await PoojasAPI.setActive(p.id, !p.active)
      toast(`${tr(p.name)}: ${p.active ? tr('Inactive — hidden from Counter Billing and Advance Booking.') : tr('Active — shown in Counter Billing and Advance Booking.')}`)
      load()
    } catch (ex) { toast(getErrorMessage(ex, tr('Could not change the status.')), 'error') }
  }

  async function save(e) {
    e.preventDefault()
    const d = drawer.data
    // Validate required fields
    if (!d.name?.trim()) { toast(tr('Pooja name is required.'), 'error'); return }
    const festival = d.category === 'Festival'
    // A festival pooja's season (2026-12-10): both dates or none; Active only with a season not over
    if (festival) {
      const se = seasonError(d)
      setSeasonErr(se)
      if (se.from || se.to) { document.getElementById('pooja-season')?.scrollIntoView({ behavior: 'smooth', block: 'center' }); return }
    }
    for (let i = 0; i < d.plans.length; i++) {
      const pl = d.plans[i]
      if (!pl.plan_name?.trim()) { toast(tr('Plan') + ` ${i + 1}: ` + tr('Plan name is required.'), 'error'); return }
      if (!pl.frequency?.trim()) { toast(tr('Plan') + ` ${i + 1}: ` + tr('Frequency / Type is required.'), 'error'); return }
      // A festival pooja always has a fixed price — its season's price is the plan fee (2026-12-10)
      const fixed = festival || pl.rate_type !== 'Committee'
      if (fixed && (pl.fee === '' || pl.fee === null || pl.fee === undefined)) {
        toast(tr('Plan') + ` ${i + 1}: ` + tr(festival ? 'Rate amount is required.' : 'Rate amount is required (or select Committee Decided).'), 'error'); return
      }
      // Paise / negative amounts: the message is under that plan's Rate Amount field.
      if (fixed && poojaFeeError(pl.fee)) {
        document.getElementById(`plan-fee-${i}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' }); return
      }
      if (!pl.validity_type?.trim()) { toast(tr('Plan') + ` ${i + 1}: ` + tr('Validity Type is required.'), 'error'); return }
    }
    const payload = {
      name: d.name, code: drawer.mode === 'edit' ? undefined : (d.code || undefined), category: d.category, description: d.description,
      active: d.active,
      ...(festival ? { season_from: d.season_from || null, season_to: d.season_to || null } : {}),
      plans: d.plans.map((pl) => ({
        plan_name: pl.plan_name, frequency: pl.frequency,
        committee_decided: !festival && pl.rate_type === 'Committee',
        fee: !festival && pl.rate_type === 'Committee' ? null : (pl.fee === '' ? null : Number(pl.fee)),
        validity_type: pl.validity_type || null,
        validity_value: pl.validity_value === '' ? null : Number(pl.validity_value),
        validity_unit: pl.validity_unit || null, time_slots: pl.time_slots || [], active: pl.active,
      })),
    }
    if (saving) return
    setSaving(true)
    try {
      if (drawer.mode === 'create') await PoojasAPI.create(payload)
      else await PoojasAPI.update(d.id, payload)
      toast(drawer.mode === 'create' ? tr('Pooja created.') : tr('Pooja updated.'))
      setDrawer(null); load()
    } catch (ex) {
      toast(getErrorMessage(ex, tr('Could not save this pooja — check the details and try again.')), 'error')
    } finally { setSaving(false) }
  }
  const setPlan = (i, patch) => setDrawer((dr) => ({ ...dr, data: { ...dr.data, plans: dr.data.plans.map((pl, j) => j === i ? { ...pl, ...patch } : pl) } }))

  return (
    <div>
      <PageTitle title={tr("Pooja Master")} subtitle={tr("Poojas, plans, rates and validity.")}
        help={tr('Plans are how a pooja can be booked (Daily, Monthly, One-Time…).')}
        actions={canWrite && <button onClick={openCreate} className="btn-maroon !py-2.5"><Plus size={16} />{' '}<T>Add New Pooja</T></button>} />

      <KpiGrid variant="note">
        <StatTile icon={Flame} color="#ea580c" bg="bg-orange-50" title={tr("Total Poojas")} value={stats ? num(stats.total_poojas) : '—'} sub={tr("Configured poojas")} />
        <StatTile icon={Layers} color="#059669" bg="bg-emerald-50" title={tr("Total Plans")} value={stats ? num(stats.total_plans) : '—'} sub={tr("Across all poojas")} />
        <StatTile icon={CalendarCheck} color="#d97706" bg="bg-amber-50" title={tr("Active Plans")} value={stats ? num(stats.active_plans) : '—'} sub={tr("Currently available")} />
        <StatTile icon={Clock} color="#7c3aed" bg="bg-violet-50" title={tr("Life Long Plans")} value={stats ? num(stats.life_long_plans) : '—'} sub={tr("Long-term poojas")} />
        <StatTile icon={LayoutGrid} color="#2563eb" bg="bg-blue-50" title={tr("Pooja Categories")} value={stats ? num(stats.categories) : '—'} sub={tr("Official categories")} />
      </KpiGrid>

      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        <div className="px-5 pt-4">
          <div className="flex flex-col lg:flex-row lg:items-end gap-3 mb-4">
            <div className="flex-1 max-w-xs"><SearchInput value={q} onChange={(v) => { setQ(v); setPage(1) }} placeholder={tr("Search by Pooja Name")} /></div>
            <div><label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>Category</T></label>
              <Select value={cat} onChange={(e) => { setCat(e.target.value); setPage(1) }} className="input !w-48"><option value="">{tr("All Categories")}</option>{CAT_OPTIONS.map((c) => <option key={c.value} value={c.label}>{tr(c.label)}</option>)}</Select></div>
            <div><label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>Status</T></label>
              <Select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1) }} className="input !w-40"><option value="">{tr("All Status")}</option><option value="Active">{tr("Active")}</option><option value="Inactive">{tr("Inactive")}</option></Select></div>
          </div>
        </div>
        <SortPanel sorts={sorts} columns={SORT_COLUMNS} onToggle={handleColumnClick} onRemove={removeSort} onClear={clearSorts} />
        {/* Phone: one card per pooja — the table hid Edit / Active / Delete off-screen (QA 2026-12-13, 2-18) */}
        <div className="phone-text md:hidden divide-y divide-gray-100">
          {rows.map((p) => (
            <div key={p.id} className="px-4 py-3.5 space-y-2">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0"><div className="font-semibold text-gray-800 break-words">{tr(p.name)}</div><div className="text-[0.6875rem] font-mono text-gray-400">{p.code}</div></div>
                <div className="flex items-center gap-2 shrink-0">
                  {canWrite && <button onClick={() => openEdit(p)} title={tr("Edit")} aria-label={tr("Edit")} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-800 hover:text-maroon-700 hover:border-maroon-300"><Pencil size={15} /></button>}
                  {isAdmin && <button onClick={() => remove(p)} title={tr("Delete")} aria-label={tr("Delete")} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-800 hover:text-red-600 hover:border-red-300"><Trash2 size={15} /></button>}
                </div>
              </div>
              <div className="flex flex-wrap gap-1">
                {catsOf(p).map((c) => <span key={c} className="inline-flex px-2 py-0.5 rounded-md text-[0.6875rem] font-medium bg-maroon-50 text-maroon-700">{tr(c)}</span>)}
                {p.plans.map((pl) => <span key={pl.id ?? pl.plan_name} className="inline-flex px-2 py-0.5 rounded-md text-[0.6875rem] font-medium bg-blue-50 text-blue-700">{tr(pl.plan_name)}</span>)}
              </div>
              {p.category === 'Festival' && p.season && <div className="text-[0.6875rem] text-gray-600">{tr('Season')}: {fmtDay(p.season.from)} – {fmtDay(p.season.to)}{p.season.over ? ` (${tr('over')})` : ''}</div>}
              <div className="text-[0.8125rem] text-gray-700">{rateLines(p).map((r, i) => <div key={i}>{r}</div>)}</div>
              {isAdmin ? (
                <label className="inline-flex items-center gap-2 cursor-pointer">
                  <Toggle checked={p.active} onChange={() => toggleActive(p)} title={p.active ? tr('Click to make Inactive') : tr('Click to make Active')} aria-label={tr('Status')} />
                  <span className={`text-[0.8125rem] font-semibold ${p.active ? 'text-emerald-700' : 'text-gray-500'}`}>{p.active ? tr('Active') : tr('Inactive')}</span>
                </label>
              ) : <Pill tone={p.active ? 'green' : 'gray'}>{p.active ? tr('Active') : tr('Inactive')}</Pill>}
            </div>
          ))}
          {rows.length === 0 && <div className="px-5 py-12 text-center text-gray-600"><T>No poojas found.</T></div>}
        </div>
        <div className="hidden md:block overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
              {['name', 'category'].map((key) => {
                const col = SORT_COLUMNS.find(c => c.key === key)
                const sortIdx = getSortIndex(col.key)
                const sortDir = getSortDirection(col.key)
                const isSorted = sortIdx >= 0
                return (
                  <th key={col.key} onClick={(e) => handleColumnClick(col.key, e)}
                    className={`group px-4 2xl:px-5 py-3 font-semibold whitespace-nowrap cursor-pointer select-none hover:bg-gray-100/80 transition-colors ${isSorted ? 'text-maroon-700 bg-maroon-50/50' : ''}`}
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
              <th className="px-4 2xl:px-5 py-3 font-semibold whitespace-nowrap">{tr('Available Plans')}</th>
              {(() => {
                const col = SORT_COLUMNS.find(c => c.key === 'primary_rate')
                const sortIdx = getSortIndex(col.key)
                const sortDir = getSortDirection(col.key)
                const isSorted = sortIdx >= 0
                return (
                  <th onClick={(e) => handleColumnClick(col.key, e)}
                    className={`group px-4 2xl:px-5 py-3 font-semibold whitespace-nowrap cursor-pointer select-none hover:bg-gray-100/80 transition-colors ${isSorted ? 'text-maroon-700 bg-maroon-50/50' : ''}`}
                    title={tr("Sort")}>
                    <span className="inline-flex items-center gap-0.5">
                      {tr('Rate')}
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
              })()}
              <th className="px-4 2xl:px-5 py-3 font-semibold whitespace-nowrap">{tr('Time Slot')}</th>
              <th className="px-4 2xl:px-5 py-3 font-semibold whitespace-nowrap">{tr('Validity Type')}</th>
              {(() => {
                const col = SORT_COLUMNS.find(c => c.key === 'active')
                const sortIdx = getSortIndex(col.key)
                const sortDir = getSortDirection(col.key)
                const isSorted = sortIdx >= 0
                return (
                  <th onClick={(e) => handleColumnClick(col.key, e)}
                    className={`group px-4 2xl:px-5 py-3 font-semibold whitespace-nowrap cursor-pointer select-none hover:bg-gray-100/80 transition-colors ${isSorted ? 'text-maroon-700 bg-maroon-50/50' : ''}`}
                    title={tr("Sort")}>
                    <span className="inline-flex items-center gap-0.5">
                      {tr('Status')}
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
              })()}
              <th className="px-4 2xl:px-5 py-3 font-semibold whitespace-nowrap">{tr('Actions')}</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100">
              {rows.map((p) => (
                <tr key={p.id} className="hover:bg-gray-50/60 align-top">
                  <td className="px-4 2xl:px-5 py-3.5"><div className="font-semibold text-gray-800">{tr(p.name)}</div><div className="text-[0.6875rem] font-mono text-gray-400">{p.code}</div></td>
                  <td className="px-4 2xl:px-5 py-3.5"><div className="flex flex-wrap gap-1">{catsOf(p).map((c) => <span key={c} className="inline-flex px-2 py-0.5 rounded-md text-[0.6875rem] font-medium bg-maroon-50 text-maroon-700">{tr(c)}</span>)}</div>
                    {/* A festival pooja's season (set in this form since 2026-12-10) */}
                    {p.category === 'Festival' && (p.season
                      ? <div className={`text-[0.6875rem] mt-1 ${p.season.over ? 'text-gray-400' : 'text-gray-600'}`}>{tr('Season')}: <span className="whitespace-nowrap">{fmtDay(p.season.from)} –</span> <span className="whitespace-nowrap">{fmtDay(p.season.to)}{p.season.over ? ` (${tr('over')})` : ''}</span></div>
                      : <div className="text-[0.6875rem] mt-1 text-amber-700">{tr('No season dates')}</div>)}
                  </td>
                  <td className="px-4 2xl:px-5 py-3.5"><div className="flex flex-wrap gap-1">
                    {p.plans.slice(0, 3).map((pl) => <span key={pl.id ?? pl.plan_name} className="inline-flex px-2 py-0.5 rounded-md text-[0.6875rem] font-medium bg-blue-50 text-blue-700">{tr(pl.plan_name)}</span>)}
                    {p.plans.length > 3 && <span className="inline-flex px-2 py-0.5 rounded-md text-[0.6875rem] font-medium bg-gray-100 text-gray-500">+{p.plans.length - 3} {tr('More')}</span>}
                  </div></td>
                  <td className="px-4 2xl:px-5 py-3.5 text-[0.8125rem]">{rateLines(p).map((r, i) => <div key={i} className="text-gray-700">{r}</div>)}</td>
                  <td className="px-4 2xl:px-5 py-3.5 text-gray-700 text-[0.8125rem]">{slotSummary(p)}</td>
                  <td className="px-4 2xl:px-5 py-3.5 text-gray-500 text-[0.8125rem]">{validityDisplay(p)}</td>
                  <td className="px-4 2xl:px-5 py-3.5">
                    {isAdmin ? (
                      <label className="inline-flex items-center gap-2 cursor-pointer">
                        <Toggle checked={p.active} onChange={() => toggleActive(p)} title={p.active ? tr('Click to make Inactive') : tr('Click to make Active')} aria-label={tr('Status')} />
                        <span className={`text-[0.8125rem] font-semibold ${p.active ? 'text-emerald-700' : 'text-gray-500'}`}>{p.active ? tr('Active') : tr('Inactive')}</span>
                      </label>
                    ) : <Pill tone={p.active ? 'green' : 'gray'}>{p.active ? tr('Active') : tr('Inactive')}</Pill>}
                    {/* A festival pooja goes off by itself the day after its season (backend festival_expiry,
                        every 5 minutes) — this shows only in the minutes before that run. */}
                    {p.active && p.season?.over && (
                      <div className="mt-1.5 inline-flex flex-col rounded-md bg-amber-50 border border-amber-300 px-2 py-1 text-[0.6875rem] font-semibold text-amber-800">
                        <span>⚠ {tr('Festival over — still Active')}</span>
                      </div>
                    )}
                  </td>
                  <td className="px-4 2xl:px-5 py-3.5">
                    <div className="flex items-center gap-2">
                      {canWrite && <button onClick={() => openEdit(p)} title={tr("Edit")} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-800 hover:text-maroon-700 hover:border-maroon-300"><Pencil size={15} /></button>}
                      {isAdmin && <button onClick={() => remove(p)} title={tr("Delete")} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-800 hover:text-red-600 hover:border-red-300"><Trash2 size={15} /></button>}
                    </div>
                  </td>
                </tr>
              ))}
              {rows.length === 0 && <tr><td colSpan={8} className="px-5 py-12 text-center text-gray-600"><T>No poojas found.</T></td></tr>}
            </tbody>
          </table>
        </div>
        <div className="px-5 py-3.5 border-t border-gray-100 flex items-center justify-between">
          <span className="text-[0.8125rem] text-gray-500">{tr('Showing')} {rows.length === 0 ? 0 : (page - 1) * SIZE + 1} {tr('to')} {Math.min(page * SIZE, sortedRows.length)} {tr('of')} {sortedRows.length} {tr('poojas')}</span>
          <div className="flex items-center gap-1.5">
            <button disabled={page <= 1} onClick={() => setPage(page - 1)} className="px-3 h-8 rounded-lg border border-gray-200 text-[0.8125rem] text-gray-500 disabled:opacity-40"><T>Previous</T></button>
            <span className="w-8 h-8 grid place-items-center rounded-lg bg-maroon-700 text-cream text-[0.8125rem] font-semibold">{page}</span>
            <button disabled={page >= pageCount} onClick={() => setPage(page + 1)} className="px-3 h-8 rounded-lg border border-gray-200 text-[0.8125rem] text-gray-500 disabled:opacity-40"><T>Next</T></button>
          </div>
        </div>
      </div>

      {drawer && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="absolute inset-0 bg-black/30" onClick={() => setDrawer(null)} />
          <form onSubmit={save} className="relative w-full max-w-md bg-white h-full overflow-y-auto shadow-2xl flex flex-col">
            <div className="px-6 py-5 border-b border-gray-100 flex items-start justify-between">
              <div><h3 className="font-serif text-xl font-bold text-maroon-800">{drawer.mode === 'create' ? tr('Add New Pooja') : tr('Edit Pooja')}</h3>
                <p className="text-[0.8125rem] text-gray-500 mt-0.5"><T>Configure pooja details and available booking plans</T></p></div>
              <button type="button" onClick={() => setDrawer(null)} className="text-gray-400 hover:text-maroon-700"><X size={20} /></button>
            </div>

            <div className="px-6 py-5 space-y-5 flex-1">
              <div>
                <div className="text-[0.8125rem] font-bold text-maroon-700 mb-3"><T>1. Basic Information</T></div>
                <div className="space-y-3">
                  <div><label className="label"><T>Pooja Name *</T></label><input required className="input" placeholder={tr("Pooja Name")} value={drawer.data.name} onChange={(e) => setDrawer({ ...drawer, data: { ...drawer.data, name: sanitizeName(e.target.value) } })} /></div>
                  <div><label className="label"><T>Pooja Code</T></label>{drawer.mode === 'edit'
                    // The code is fixed once the pooja is saved (receipts and reports carry it) — QA 2026-12-13, 2-9
                    ? <input className="input bg-gray-50 text-gray-500 cursor-not-allowed" readOnly aria-readonly="true" value={drawer.data.code || ''} />
                    : <input className="input" placeholder={tr("Pooja Code")} value={drawer.data.code} onChange={(e) => setDrawer({ ...drawer, data: { ...drawer.data, code: e.target.value } })} />}</div>
                  <div><label className="label"><T>Category *</T></label><Select required className="input" value={drawer.data.category} onChange={(e) => setDrawer({ ...drawer, data: { ...drawer.data, category: e.target.value } })}>{CAT_OPTIONS.map((c) => <option key={c.value} value={c.value}>{tr(c.label)}</option>)}</Select></div>
                  <div><label className="label"><T>Description</T></label><textarea className="input min-h-[4rem]" maxLength={2000} placeholder={tr("Enter description (optional)")} value={drawer.data.description} onChange={(e) => setDrawer({ ...drawer, data: { ...drawer.data, description: e.target.value } })} /></div>
                  <div><label className="label"><T>Status</T></label>
                    <div className="flex gap-2">
                      {['Active', 'Inactive'].map((s) => { const on = drawer.data.active === (s === 'Active'); return (
                        <button type="button" key={s} onClick={() => { setSeasonErr({}); setDrawer({ ...drawer, data: { ...drawer.data, active: s === 'Active' } }) }} className={`flex-1 py-2 rounded-lg text-sm font-semibold border ${on ? 'bg-maroon-700 text-cream border-maroon-700' : 'border-gray-200 text-gray-500'}`}>{tr(s)}</button>) })}
                    </div>
                  </div>
                  {/* Festival season (2026-12-10): the only place a festival pooja's dates are set */}
                  {drawer.data.category === 'Festival' && (
                    <div id="pooja-season" className="rounded-lg border border-amber-200 bg-amber-50/50 p-3">
                      <div className="text-[0.8125rem] font-semibold text-maroon-700"><T>Festival Season</T></div>
                      <p className="text-[0.6875rem] text-gray-500 mb-2"><T>Bookable only between these dates; switches off after.</T></p>
                      <div className="grid grid-cols-2 gap-3">
                        {[['season_from', 'Season from', 'from'], ['season_to', 'Season to', 'to']].map(([k, label, ek]) => (
                          <div key={k}>
                            <label className="label"><T>{label}</T>{drawer.data.active ? ' *' : ''}</label>
                            <DateField className={`input ${seasonErr[ek] ? '!border-red-400 ring-1 ring-red-200' : ''}`}
                              min={k === 'season_to' ? drawer.data.season_from || undefined : undefined}
                              value={drawer.data[k] || ''}
                              onChange={(e) => { const v = e.target.value; setSeasonErr({}); setDrawer((dr) => ({ ...dr, data: { ...dr.data, [k]: v } })) }} />
                            {seasonErr[ek] && <div role="alert" className="text-[0.6875rem] text-red-600 mt-1">{seasonErr[ek]}</div>}
                          </div>
                        ))}
                      </div>
                      {drawer.season?.over && drawer.data.season_to === drawer.season.to && (
                        <div className="text-[0.6875rem] text-amber-800 mt-2">⚠ <T>The last season is over — enter the new season dates and price.</T></div>
                      )}
                    </div>
                  )}
                </div>
              </div>

              <div>
                <div className="text-[0.8125rem] font-bold text-maroon-700"><T>2. Available Plans</T></div>
                <p className="text-[0.75rem] text-gray-400 mb-3"><T>Add one or more plans for this pooja</T></p>
                <div className="space-y-4">
                  {drawer.data.plans.map((pl, i) => (
                    <div key={i} className="border border-gray-200 rounded-xl p-4">
                      <div className="flex items-center justify-between mb-3">
                        <span className="font-semibold text-gray-700 text-sm">{tr('Plan')} {i + 1}</span>
                        {drawer.data.plans.length > 1 && <button type="button" onClick={() => setDrawer({ ...drawer, data: { ...drawer.data, plans: drawer.data.plans.filter((_, j) => j !== i) } })} className="text-gray-300 hover:text-red-600"><Trash size={15} /></button>}
                      </div>
                      <div className="grid grid-cols-2 gap-3">
                        <div><label className="label"><T>Plan Name *</T></label><input required className="input" placeholder={tr("Daily / Monthly…")} value={pl.plan_name} onChange={(e) => setPlan(i, { plan_name: sanitizeName(e.target.value) })} /></div>
                        <div>
                          <label className="label"><T>Frequency / Type *</T></label>
                          <Combobox
                            value={pl.frequency || ''}
                            onChange={(e) => setPlan(i, { frequency: e.target.value })}
                            options={FREQUENCY_TYPES}
                            placeholder={tr("Select or type frequency")}
                            className="input"
                          />
                        </div>
                        <div id={`plan-fee-${i}`}><label className="label"><T>Rate Amount (₹) *</T></label>
                          {(() => {
                            // Shown once something is typed; an empty fee keeps its own "required" message on save.
                            const err = (drawer.data.category === 'Festival' || pl.rate_type !== 'Committee') && String(pl.fee ?? '').trim() !== '' ? poojaFeeError(pl.fee) : ''
                            return (<>
                              <NumberField required prefix="₹" placeholder={tr("Amount")} value={pl.fee} onChange={(e) => setPlan(i, { fee: e.target.value, rate_type: 'Fixed' })}
                                className={err ? '!border-red-400 ring-1 ring-red-200' : ''} />
                              {err && <div role="alert" className="text-[0.6875rem] text-red-600 mt-1">{tr(err)}</div>}
                            </>)
                          })()}
                        </div>
                        <div></div>
                        <div><label className="label"><T>Validity Type *</T></label><Select className="input" value={pl.validity_type} onChange={(e) => setPlan(i, { validity_type: e.target.value })}><option value="">{tr("Select")}</option>{VALIDITY_TYPES.map((v) => <option key={v}>{v}</option>)}</Select></div>
                        <div className="grid grid-cols-2 gap-2">
                          <div><label className="label"><T>Value</T></label><NumberField value={pl.validity_value} onChange={(e) => setPlan(i, { validity_value: e.target.value })} /></div>
                          <div><label className="label"><T>Unit</T></label><Select className="input !px-1" value={pl.validity_unit} onChange={(e) => setPlan(i, { validity_unit: e.target.value })}><option value="">—</option>{UNITS.map((u) => <option key={u}>{u}</option>)}</Select></div>
                        </div>
                      </div>
                      <PlanSlotsEditor slots={pl.time_slots || []} onChange={(time_slots) => setPlan(i, { time_slots })} />
                      <label className="flex items-center gap-2.5 text-[0.8125rem] text-gray-600 mt-3 cursor-pointer"><Toggle checked={pl.active} onChange={(e) => setPlan(i, { active: e.target.checked })} />{' '}<T>Booking Availability</T></label>
                    </div>
                  ))}
                  <button type="button" onClick={() => setDrawer({ ...drawer, data: { ...drawer.data, plans: [...drawer.data.plans, emptyPlan()] } })} className="w-full border border-dashed border-maroon-300 text-maroon-600 rounded-xl py-2.5 text-[0.8125rem] font-semibold hover:bg-maroon-50 flex items-center justify-center gap-2"><Plus size={15} />{' '}<T>Add Another Plan</T></button>
                </div>
              </div>
            </div>

            {/* no Cancel — the drawer closes with its X (FORM-RULES 3; QA 2026-12-13, 2-19) */}
            <div className="px-6 py-4 border-t border-gray-100 flex justify-end gap-3 sticky bottom-0 bg-white">
              <button disabled={saving} className="btn-maroon justify-center disabled:opacity-60"><Save size={15} />{' '}{saving ? <T>Saving…</T> : <T>Save Pooja</T>}</button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
