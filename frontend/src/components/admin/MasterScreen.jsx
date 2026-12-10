import React, { useEffect, useRef, useState, useMemo } from 'react'
import { Plus, Pencil, Trash2, X, Save, Search, Info, ArrowUp, ArrowDown, ChevronsUpDown } from 'lucide-react'
import { PageTitle, StatTile, KpiGrid, Pill, num } from './ui.jsx'
import { useSortableTable, SortPanel, SortIndicator, UnsortedIndicator } from '../common/SortableTable.jsx'
import { TableStates, LOAD_ERROR } from '../common/states.jsx'
import { useAuth } from '../../auth/AuthContext.jsx'
import { Select, DateField, Checkbox, NumberField, CountryCodeSelect, getCountryDigits } from '../common/Field.jsx'
import { confirmDialog, toast } from '../common/Dialog.jsx'
import { T, tr, personName, useLang } from '../../i18n/LanguageContext.jsx'
import { sanitizeName, sanitizePhone, validateName, validatePhone, validateEmail } from '../../lib/validation.js'
import { getErrorMessage } from '../../api/client.js'
import ResetButton from '../common/ResetButton.jsx'

// Generic list + drawer master screen.
// config: { title, subtitle, api, statCards, columns, fields, searchPlaceholder, addLabel, entity, sortColumns }
// Tick-list for a multiselect field. No inner scroll box: the list uses the panel's
// space in two columns and the panel itself scrolls, so no option is cut off or
// hidden below a fold. Long lists (Festival → Associated Poojas) get a search and
// a selected count.
const SEARCH_FROM = 9
function MultiCheck({ options, value, onChange }) {
  const [q, setQ] = useState('')
  const needle = q.trim().toLowerCase()
  const shown = needle ? options.filter((o) => tr(o.label).toLowerCase().includes(needle) || String(o.label).toLowerCase().includes(needle)) : options
  const toggle = (v) => onChange(value.includes(v) ? value.filter((x) => x !== v) : [...value, v])
  return (
    <div className="border border-gray-200 rounded-lg p-2">
      {options.length >= SEARCH_FROM && (
        <div className="flex items-center gap-2 mb-2">
          <div className="relative flex-1">
            <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-gray-400" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr('Search…')} aria-label={tr('Search…')}
              className="input !py-1.5 !pl-8 !text-[0.8125rem]" />
          </div>
          <span className="shrink-0 text-[0.75rem] text-gray-500">{value.length} {tr('selected')}</span>
          {value.length > 0 && <button type="button" onClick={() => onChange([])} className="shrink-0 text-[0.75rem] font-semibold text-gray-400 hover:text-red-600">{tr('Clear')}</button>}
        </div>
      )}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-3 gap-y-1">
        {shown.map((o) => (
          <label key={o.value} className="flex items-start gap-2 text-[0.8125rem] text-gray-700 px-1 py-0.5 cursor-pointer">
            <span className="mt-0.5 shrink-0"><Checkbox checked={value.includes(o.value)} onChange={() => toggle(o.value)} /></span>
            <span className="min-w-0 break-words">{tr(o.label)}</span>
          </label>
        ))}
      </div>
      {options.length === 0 && <div className="text-[0.75rem] text-gray-400 px-1"><T>No options.</T></div>}
      {options.length > 0 && shown.length === 0 && <div className="text-[0.75rem] text-gray-400 px-1">{tr('No matches')}</div>}
    </div>
  )
}

export default function MasterScreen({ config }) {
  const { title, subtitle, api, statCards = [], columns, fields, searchPlaceholder = 'Search…', addLabel = 'Add New', entity = 'record', sortColumns = [] } = config
  const { user } = useAuth()
  const { lang } = useLang()
  const canWrite = user?.role !== 'Accountant'
  const isAdmin = ['Admin', 'Administrator'].includes(user?.role)

  const [items, setItems] = useState([])
  const [stats, setStats] = useState(null)
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('')
  const [drawer, setDrawer] = useState(null)
  const [err, setErr] = useState('')
  // Save is disabled while a save is in flight — a double click made two records
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)
  const [fieldErrors, setFieldErrors] = useState({})
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')

  // Sorting - use first sortColumn as default if available
  const defaultSort = sortColumns.length > 0 ? [{ key: sortColumns[0].key, direction: 'asc' }] : []
  const { sortedRows, sorts, handleColumnClick, removeSort, clearSorts, getSortIndex, getSortDirection } = useSortableTable(items, sortColumns, defaultSort)

  const load = () => {
    setLoading(true); setLoadErr('')
    // The primary list call must be caught: if it throws, we surface a distinct
    // error state (not the "no records" empty state) so staff don't think the
    // records were deleted. Stats stay best-effort.
    return Promise.all([api.list({ q: q.trim(), status }), api.stats().catch(() => null)])   // "HITM-0011 " still finds HITM-0011
      .then(([d, s]) => {
        // Deduplicate items by ID to prevent duplicate rows
        const rawItems = d.items || d
        const seen = new Set()
        const uniqueItems = rawItems.filter(item => {
          if (seen.has(item.id)) return false
          seen.add(item.id)
          return true
        })
        setItems(uniqueItems)
        if (s) setStats(s)
      })
      .catch((ex) => { setLoadErr(getErrorMessage(ex, LOAD_ERROR)); setItems([]) })
      .finally(() => setLoading(false))
  }
  // Auto-search when filters change
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t) }, [q, status]) // eslint-disable-line

  const empty = useMemo(() => {
    const o = {}
    fields.forEach((f) => { o[f.k] = f.type === 'active' ? true : f.type === 'multiselect' ? [] : f.type === 'custom' ? (f.default ?? {}) : f.type === 'number' ? '' : (f.default ?? '') })
    return o
  }, [fields])

  const setD = (patch) => setDrawer((d) => ({ ...d, data: { ...d.data, ...patch } }))
  const clearFieldError = (k) => setFieldErrors((p) => ({ ...p, [k]: null }))

  async function save(e) {
    e.preventDefault()
    if (savingRef.current) return
    setErr('')

    // Validate fields with validation types
    const errors = {}
    fields.forEach((f) => {
      if (f.type === 'name' && f.required) {
        const result = validateName(drawer.data[f.k])
        if (!result.valid) errors[f.k] = result.error
      }
      if (f.type === 'phone' && drawer.data[f.k]) {
        const result = validatePhone(drawer.data[f.k])
        if (!result.valid) errors[f.k] = result.error
      }
      if (f.type === 'email' && drawer.data[f.k]) {
        const result = validateEmail(drawer.data[f.k])
        if (!result.valid) errors[f.k] = result.error
      }
      // FORM-RULES 2026-12-09: every required field filled, numbers valid and not below 0, end date ≥ start
      const v = drawer.data[f.k]
      if (f.required && f.type !== 'name' && ['text', 'select', 'date', 'number', 'textarea', undefined].includes(f.type) && !String(v ?? '').trim()) {
        errors[f.k] = tr('This field is required.')
      }
      if (f.type === 'number' && String(v ?? '').trim() !== '' && !(Number(v) >= 0)) errors[f.k] = tr('Must be a valid number')
      if (f.type === 'date' && f.minFrom && v && drawer.data[f.minFrom] && v < drawer.data[f.minFrom]) errors[f.k] = tr('End date must be after start date')
    })

    if (Object.keys(errors).length > 0) {
      setFieldErrors(errors)
      setErr(tr('Please fix the errors above.'))
      return
    }

    setFieldErrors({})
    const d = { ...drawer.data }
    fields.forEach((f) => {
      if (f.type === 'number') d[f.k] = d[f.k] === '' ? 0 : Number(d[f.k])
      // Convert empty optional strings to null for proper backend validation
      if (['email', 'phone', 'text'].includes(f.type) && !f.required && d[f.k] === '') d[f.k] = null
    })
    savingRef.current = true; setSaving(true)
    try {
      if (drawer.mode === 'create') await api.create(d)
      else await api.update(d.id, d)
      setDrawer(null); load()
    } catch (ex) { setErr(getErrorMessage(ex, tr('Failed to save.'))) }
    finally { savingRef.current = false; setSaving(false) }
  }
  async function remove(row) { if (await confirmDialog({ title: tr(`Delete this ${entity}?`), message: tr('This cannot be undone.'), tone: 'danger', confirmLabel: tr('Delete') })) { try { await api.remove(row.id); toast(tr(`${entity} deleted.`)); load() } catch (ex) { toast(getErrorMessage(ex, tr('Failed')), 'error') } } }

  const statusOf = (row) => (row.active !== undefined ? (row.active ? 'Active' : 'Inactive') : row.status)

  return (
    <div>
      <PageTitle title={tr(title)} subtitle={tr(subtitle)}
        actions={canWrite && <button onClick={() => { setErr(''); setDrawer({ mode: 'create', data: { ...empty } }) }} className="btn-maroon !py-2.5"><Plus size={16} /> {tr(addLabel)}</button>} />

      {statCards.length > 0 && (
        /* KpiGrid picks the column count from the tile count and available width. */
        <KpiGrid variant="note">
          {statCards.map((c) => (
            <StatTile key={c.key} icon={c.icon} color={c.color} bg={c.bg} title={tr(c.title)}
              value={stats ? num(stats[c.key]) : '—'} sub={tr(c.sub)} />
          ))}
        </KpiGrid>
      )}

      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        <div className="px-5 py-5 flex flex-wrap items-end gap-3">
          <div className="flex-1 min-w-[12rem] relative"><Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr(searchPlaceholder)} className="input !pl-9" /></div>
          <div className="w-[8rem]"><label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>Status</T></label>
            <Select value={status} onChange={(e) => setStatus(e.target.value)} className="input"><option value="">{tr("All")}</option><option value="Active">{tr("Active")}</option><option value="Inactive">{tr("Inactive")}</option></Select></div>
        </div>

        {sortColumns.length > 0 && <SortPanel sorts={sorts} columns={sortColumns} onToggle={handleColumnClick} onRemove={removeSort} onClear={clearSorts} />}

        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
              {columns.map((c) => {
                const sortCol = sortColumns.find((sc) => sc.key === c.key)
                if (sortCol) {
                  const sortIdx = getSortIndex(c.key)
                  const sortDir = getSortDirection(c.key)
                  const isSorted = sortIdx >= 0
                  return (
                    <th key={c.key} onClick={(e) => handleColumnClick(c.key, e)}
                      className={`group px-4 py-3 font-semibold whitespace-nowrap cursor-pointer select-none hover:bg-gray-100/80 transition-colors ${isSorted ? 'text-maroon-700 bg-maroon-50/50' : ''}`}
                      title={tr("Click to sort (↓→↑→clear). Shift+Click for multi-column sort.")}>
                      <span className="inline-flex items-center gap-0.5">
                        {tr(c.label)}
                        {isSorted
                          ? <SortIndicator index={sortIdx} direction={sortDir} multiSort={sorts.length > 1} />
                          : <UnsortedIndicator />
                        }
                      </span>
                    </th>
                  )
                }
                return <th key={c.key} className="px-4 py-3 font-semibold whitespace-nowrap">{tr(c.label)}</th>
              })}
              {(() => {
                const sortCol = sortColumns.find((sc) => sc.key === 'active' || sc.key === 'status')
                if (sortCol) {
                  const sortIdx = getSortIndex(sortCol.key)
                  const sortDir = getSortDirection(sortCol.key)
                  const isSorted = sortIdx >= 0
                  return (
                    <th onClick={(e) => handleColumnClick(sortCol.key, e)}
                      className={`group px-4 py-3 font-semibold cursor-pointer select-none hover:bg-gray-100/80 transition-colors ${isSorted ? 'text-maroon-700 bg-maroon-50/50' : ''}`}
                      title={tr("Click to sort (↓→↑→clear). Shift+Click for multi-column sort.")}>
                      <span className="inline-flex items-center gap-0.5">
                        <T>Status</T>
                        {isSorted
                          ? <SortIndicator index={sortIdx} direction={sortDir} multiSort={sorts.length > 1} />
                          : <UnsortedIndicator />
                        }
                      </span>
                    </th>
                  )
                }
                return <th className="px-4 py-3 font-semibold"><T>Status</T></th>
              })()}
              <th className="px-4 py-3 font-semibold"><T>Actions</T></th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100">
              {sortedRows.map((row) => (
                <tr key={row.id} className="hover:bg-gray-50/60">
                  {columns.map((c) => (
                    <td key={c.key} className={`px-4 py-3.5 ${c.mono ? 'font-mono text-[0.75rem] text-gray-500' : c.strong ? 'font-semibold text-gray-800' : 'text-gray-600'}`}>
                      {c.render ? c.render(row)
                        : c.person ? personName({ name: row[c.key], name_te: row.name_te }, lang)
                        : (row[c.key] != null ? tr(String(row[c.key])) : '—')}
                    </td>
                  ))}
                  <td className="px-4 py-3.5"><Pill tone={statusOf(row) === 'Active' ? 'green' : 'gray'}>{statusOf(row)}</Pill></td>
                  <td className="px-4 py-3.5">
                    <div className="flex items-center gap-2">
                      {canWrite && <button onClick={() => { setErr(''); setDrawer({ mode: 'edit', data: { ...empty, ...row }, orig: { ...empty, ...row } }) }} title={tr("Edit")} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-maroon-600 hover:bg-maroon-50"><Pencil size={15} /></button>}
                      {isAdmin && <button onClick={() => remove(row)} title={tr("Delete")} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-800 hover:text-red-600 hover:border-red-300"><Trash2 size={15} /></button>}
                    </div>
                  </td>
                </tr>
              ))}
              {sortedRows.length === 0 && <TableStates colSpan={columns.length + 2} loading={loading} error={loadErr} onRetry={load} empty={tr(`No ${entity}s found.`)} />}
            </tbody>
          </table>
        </div>
        <div className="px-5 py-3.5 border-t border-gray-100 text-[0.8125rem] text-gray-500">{tr('Showing')} 1 {tr('to')} {items.length} {tr('of')} {items.length} {tr(entity + 's')}</div>
      </div>

      {/* Help note explaining Delete vs Inactive (Item 39) */}
      <div className="mt-4 flex items-start gap-2 text-[0.8125rem] text-gray-600 bg-blue-50/60 border border-blue-100 rounded-lg px-4 py-3">
        <Info size={16} className="text-blue-500 shrink-0 mt-0.5" />
        <div>
          <span className="font-semibold text-gray-700"><T>Delete vs Inactive:</T></span>{' '}
          <T>Use</T> <span className="font-medium text-red-600"><T>Delete</T></span> <T>to permanently remove a record (only works if no transactions are linked).</T>{' '}
          <T>Use</T> <span className="font-medium text-amber-600"><T>Inactive</T></span> <T>status to hide from dropdowns while preserving history.</T>
        </div>
      </div>

      {drawer && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="absolute inset-0 bg-black/30" onClick={() => setDrawer(null)} />
          {/* Panel fits its content (ends right after Cancel / Save); max-h-full caps it at the
              screen height, where it scrolls with the buttons sticky at the bottom. */}
          <form onSubmit={save} className="relative w-full max-w-md bg-white max-h-full self-start rounded-bl-xl overflow-y-auto shadow-2xl flex flex-col">
            <div className="px-6 py-5 border-b border-gray-100 flex items-start justify-between">
              <h3 className="font-serif text-xl font-bold text-maroon-800">{drawer.mode === 'create' ? tr(addLabel) : tr(`Edit ${entity}`)}</h3>
              <button type="button" onClick={() => setDrawer(null)} className="text-gray-400 hover:text-maroon-700"><X size={20} /></button>
            </div>
            {/* Not flex-1: Cancel / Save follow the last field instead of sitting at the bottom of the
                panel with a gap above them; they stay sticky when a long form scrolls. */}
            <div className="px-6 py-5 space-y-4">
              {fields.map((f) => (
                <div key={f.k} className={f.full ? '' : ''}>
                  <label className="label">{tr(f.label)}{f.required && ' *'}</label>
                  {f.type === 'select' ? (
                    <Select required={f.required} className="input" value={drawer.data[f.k] || ''} onChange={(e) => setD({ [f.k]: e.target.value })}>
                      <option value="">{tr("Select…")}</option>{f.options.map((o) => <option key={o}>{o}</option>)}
                    </Select>
                  ) : f.type === 'active' ? (
                    <Select className="input" value={drawer.data.active ? tr('Active') : tr('Inactive')} onChange={(e) => setD({ active: e.target.value === 'Active' })}><option value="Active">{tr("Active")}</option><option value="Inactive">{tr("Inactive")}</option></Select>
                  ) : f.type === 'textarea' ? (
                    <textarea className="input min-h-[4.5rem]" maxLength={f.maxLength || 500} value={drawer.data[f.k] || ''} onChange={(e) => setD({ [f.k]: e.target.value })} />
                  ) : f.type === 'date' ? (
                    <DateField required={f.required} className="input" min={f.minFrom ? drawer.data[f.minFrom] || undefined : undefined} value={drawer.data[f.k] || ''} onChange={(e) => { clearFieldError(f.k); setD({ [f.k]: e.target.value }) }} />
                  ) : f.type === 'number' ? (
                    <NumberField step="0.01" min="0" max="99999999" required={f.required} prefix={f.prefix} value={drawer.data[f.k]} onChange={(e) => { clearFieldError(f.k); setD({ [f.k]: e.target.value }) }} />
                  ) : f.type === 'name' ? (
                    <>
                      <input required={f.required} maxLength={f.maxLength || 120} className={`input ${fieldErrors[f.k] ? 'border-red-400' : ''}`}
                        placeholder={f.placeholder ? tr(f.placeholder) : tr(f.label)} value={drawer.data[f.k] || ''}
                        onChange={(e) => { clearFieldError(f.k); setD({ [f.k]: sanitizeName(e.target.value) }) }} />
                      {fieldErrors[f.k] && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors[f.k]}</div>}
                    </>
                  ) : f.type === 'phone' ? (
                    <>
                      <div className="flex">
                        <CountryCodeSelect value={drawer.data[`${f.k}_country_code`] || '+91'} onChange={(e) => setD({ [`${f.k}_country_code`]: e.target.value })} />
                        <input className={`input flex-1 !rounded-l-none ${fieldErrors[f.k] ? 'border-red-400' : ''}`}
                          placeholder={tr("Enter Mobile Number")} maxLength={getCountryDigits(drawer.data[`${f.k}_country_code`] || '+91')} value={drawer.data[f.k] || ''}
                          onChange={(e) => { clearFieldError(f.k); setD({ [f.k]: sanitizePhone(e.target.value) }) }} />
                      </div>
                      {fieldErrors[f.k] && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors[f.k]}</div>}
                    </>
                  ) : f.type === 'email' ? (
                    <>
                      <input type="text" inputMode="email" autoComplete="email" maxLength={f.maxLength || 100} className={`input ${fieldErrors[f.k] ? 'border-red-400' : ''}`}
                        placeholder={tr("Enter Email")} value={drawer.data[f.k] || ''} onChange={(e) => { clearFieldError(f.k); setD({ [f.k]: e.target.value }) }} />
                      {fieldErrors[f.k] && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors[f.k]}</div>}
                    </>
                  ) : f.type === 'custom' ? (
                    f.render ? f.render(drawer.data, setD) : null
                  ) : f.type === 'multiselect' ? (
                    <MultiCheck options={f.options || []} value={drawer.data[f.k] || []} onChange={(v) => setD({ [f.k]: v })} />
                  ) : (
                    <input required={f.required} maxLength={f.maxLength || 160} className={`input ${fieldErrors[f.k] ? 'border-red-400' : ''}`} placeholder={tr(f.placeholder)} value={drawer.data[f.k] || ''} onChange={(e) => { clearFieldError(f.k); setD({ [f.k]: e.target.value }) }} />
                  )}
                  {['text', 'date', 'number', 'textarea', 'select'].includes(f.type) && fieldErrors[f.k] && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors[f.k]}</div>}
                </div>
              ))}
              {err && <div className="text-[0.8125rem] text-red-600 bg-red-50 border border-red-100 rounded-lg px-3 py-2">{err}</div>}
            </div>
            {/* (Reset ·) Save (FORM-RULES 2026-12-09): no Cancel — the X / a click outside closes the drawer;
                Reset only on a long form (5+ fields to fill) */}
            <div className="px-6 py-4 border-t border-gray-100 flex gap-3 sticky bottom-0 bg-white">
              {fields.filter((f) => f.type !== 'active' && f.label).length >= 5 && (
                <ResetButton disabled={saving} className="justify-center shrink-0"
                  onReset={() => { setErr(''); setFieldErrors({}); setDrawer({ ...drawer, data: { ...(drawer.orig || empty) } }) }} />
              )}
              <button type="submit" disabled={saving} className="btn-maroon flex-1 justify-center disabled:opacity-50"><Save size={15} />{' '}{saving ? tr('Saving…') : tr('Save')}</button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
