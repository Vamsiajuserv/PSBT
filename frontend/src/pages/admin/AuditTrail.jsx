import React, { useEffect, useState, useCallback, useMemo, useRef } from 'react'
import { ScrollText, Activity, LogIn, Users, Search, RotateCcw, ArrowUp, ArrowDown, ChevronsUpDown } from 'lucide-react'
import { PageTitle, StatTile, KpiGrid, Pill, num, fmtStamp, FilterPanel } from '../../components/admin/ui.jsx'
import { TableStates, LOAD_ERROR } from '../../components/common/states.jsx'
import { AuditAPI, getErrorMessage } from '../../api/client.js'
import { Select, DateField } from '../../components/common/Field.jsx'
import { useFilterableSortableTable, SortFilterPanel, SortableFilterableTh, filtersToParam } from '../../components/common/SortableTable.jsx'
import { T, tr, auditDetail, personName, loginId, useLang } from '../../i18n/LanguageContext.jsx'
import { useFilterParams } from '../../hooks/useUrlState.js'
import ExportButtons from '../../components/common/ExportButtons.jsx'
import { colFilters } from '../../lib/exportGuard.js'

const ACTION_TONE = { LOGIN: 'blue', CREATE: 'green', UPDATE: 'amber', DELETE: 'red', DENIED: 'red', LOGOUT: 'gray' }
const ACTIONS = ['LOGIN', 'CREATE', 'UPDATE', 'DELETE', 'DENIED']

// Sortable columns configuration with filtering support
const SORT_COLUMNS = [
  { key: 'ts', label: 'Timestamp', type: 'date' },
  { key: 'username', label: 'User', type: 'text' },
  { key: 'action', label: 'Action', type: 'text', filterable: true, filterOptions: ['LOGIN', 'LOGOUT', 'CREATE', 'UPDATE', 'DELETE', 'VERIFY', 'REJECT', 'RESET', 'DENIED', 'RATE_LIMIT'] },
  { key: 'status', label: 'Status', type: 'text', filterable: true, filterOptions: ['SUCCESS', 'FAILURE', 'HIT'] },
]

// On person records the detail is often just the person's name ("Praneeth Oleti").
const PERSON_ENTITIES = new Set(['Devotee', 'Poojari', 'User', 'CommitteeMember'])
const detailLabel = (r, lang) => (PERSON_ENTITIES.has(r.entity) && /^[A-Za-z][A-Za-z .]*$/.test(r.detail)
  ? personName({ name: r.detail }, lang) : auditDetail(r.detail))

// Rate-limit rows store "RateLimit:<action>:<username>" — show the action in words, keep the username.
// A login ID is shown exactly as typed in both languages (QA 2026-12-13, 1-20).
const userLabel = (u) => u
const entityLabel = (e, lang) => {
  const m = /^RateLimit:([a-z_]+)(?::(.+))?$/.exec(e)
  return m ? `${tr('Rate limit')}: ${tr(m[1])}${m[2] ? ` (${userLabel(m[2], lang)})` : ''}` : tr(e)
}

export default function AuditTrail() {
  const { lang } = useLang()
  const [rows, setRows] = useState([])
  const [total, setTotal] = useState(0)
  const [entities, setEntities] = useState([])
  const [stats, setStats] = useState(null)
  // filters - persisted in URL for state preservation across navigation
  const {
    q, setQ, action, setAction, entity, setEntity,
    start, setStart, end, setEnd, page, setPage, setFilters, applied: A, appliedKey, apply,
  } = useFilterParams({
    q: '', action: '', entity: '', start: '', end: '', page: 1,
  }, { draft: ['q', 'action', 'entity', 'start', 'end'] })   // fields wait for Apply; the list uses A (2026-12-10)
  const [loading, setLoading] = useState(true)
  const [reloadTrigger, setReloadTrigger] = useState(0)
  const [loadErr, setLoadErr] = useState('')
  const size = 20

  // Sorting with filtering
  const {
    filteredSortedRows,
    sorts, handleColumnClick, removeSort, clearSorts, getSortIndex, getSortDirection,
    filters, toggleFilterValue, clearFilter, clearAllFilters, getFilterValues,
  } = useFilterableSortableTable(rows, SORT_COLUMNS, [], {}, { manualSort: true, manualFilter: true })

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

  // From after To finds nothing — say so instead of a silent empty list (QA 2026-12-13, 1-22)
  const badRange = !!(A.start && A.end && A.start > A.end)
  const params = () => ({ q: A.q, action: A.action, entity: A.entity, start: A.start, end: A.end, sort_by: sorts[0]?.key || 'ts', sort_dir: sorts[0]?.direction || ((A.start || A.end) ? 'asc' : 'desc'), col_filters: filtersToParam(filters) })

  const load = useCallback(async () => {
    if (badRange) { setRows([]); setTotal(0); setLoading(false); setLoadErr(''); AuditAPI.stats().then(setStats).catch(() => {}); return }
    setLoading(true); setLoadErr('')
    try {
      const [d, s] = await Promise.all([
        AuditAPI.search({ ...params(), page, size }),
        AuditAPI.stats().catch(() => null),
      ])
      setRows(d.items); setTotal(d.total); if (d.entities) setEntities(d.entities); if (s) setStats(s)
    } catch (ex) {
      setLoadErr(getErrorMessage(ex, LOAD_ERROR)); setRows([]); setTotal(0)
    } finally { setLoading(false) }
  }, [A.q, A.action, A.entity, A.start, A.end, page, sorts, filters, badRange])
  // Load on initial mount, page changes, applied filters (Apply / Clear / a link), or reload trigger
  useEffect(() => { load() }, [page, appliedKey, reloadTrigger, listTrigger]) // eslint-disable-line react-hooks/exhaustive-deps

  // The download takes every matching event (the list shows 20 a page), fetched only on click — up to
  // EXPORT_MAX; the pop-up says when the list is cut short (QA 2026-12-13, 1-22).
  const EXPORT_MAX = 5000
  const loadExportRows = async () => {
    const out = []
    for (let p = 1; out.length < Math.min(total, EXPORT_MAX); p += 1) {
      const d = await AuditAPI.search({ ...params(), page: p, size: 200 })
      out.push(...d.items)
      if (d.items.length < 200) break
    }
    return out.slice(0, EXPORT_MAX).map((r) => ({
      ts: fmtStamp(r.ts),
      user: r.actor_name ? `${personName({ name: r.actor_name, name_te: r.actor_name_te }, lang)} (${r.username})` : (r.username || '—'),
      action: tr(r.action), entity: r.entity ? entityLabel(r.entity, lang) : '—',
      detail: r.detail ? detailLabel(r, lang) : '—', status: tr(r.status), ip: r.ip || '—',
    }))
  }
  const EXPORT_COLS = [{ key: 'ts', label: tr('Timestamp') }, { key: 'user', label: tr('User') }, { key: 'action', label: tr('Action') },
    { key: 'entity', label: tr('Entity') }, { key: 'detail', label: tr('Detail') }, { key: 'status', label: tr('Status') }, { key: 'ip', label: tr('IP Address') }]

  const pages = Math.max(1, Math.ceil(total / size))
  const from = total ? (page - 1) * size + 1 : 0
  const to = Math.min(page * size, total)

  return (
    <div>
      <PageTitle title={tr("Audit Trail")} subtitle={tr("Immutable log of every action performed in the system.")}
        actions={<ExportButtons title={tr("Audit Trail")} screen="Audit Trail" columns={EXPORT_COLS} loadRows={loadExportRows}
          available={badRange ? 0 : total} start={A.start} end={A.end}
          filters={[['Search', A.q], ['Action', A.action], ['Entity', A.entity], ...colFilters(filters, SORT_COLUMNS)]} />} />

      <KpiGrid variant="note">
        <StatTile icon={ScrollText} color="#8a1c1c" bg="bg-maroon-50" title={tr("Total Events")} value={stats ? num(stats.total) : '—'} sub={tr("All logged actions")} />
        <StatTile icon={Activity} color="#2563eb" bg="bg-blue-50" title={tr("Today")} value={stats ? num(stats.today) : '—'} sub={tr("Events today")} />
        <StatTile icon={LogIn} color="#059669" bg="bg-emerald-50" title={tr("Logins")} value={stats ? num(stats.logins) : '—'} sub={tr("Total sign-ins")} />
        <StatTile icon={Users} color="#7c3aed" bg="bg-violet-50" title={tr("Active Users")} value={stats ? num(stats.users) : '—'} sub={tr("Distinct actors")} />
      </KpiGrid>

      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        <FilterPanel>
        <div className="px-5 py-5 flex flex-wrap items-end gap-3">
          <div className="flex-1 min-w-[10rem]">
            <label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>Search</T></label>
            <div className="relative"><Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr("User, entity or detail…")} className="input !pl-9" /></div>
          </div>
          <div className="w-[8rem]"><label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>Action</T></label>
            <Select value={action} onChange={(e) => setAction(e.target.value)} className="input"><option value="">{tr("All")}</option>{ACTIONS.map((a) => <option key={a} value={a}>{tr(a)}</option>)}</Select></div>
          <div className="w-[8rem]"><label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>Entity</T></label>
            <Select value={entity} onChange={(e) => setEntity(e.target.value)} className="input"><option value="">{tr("All")}</option>{entities.map((e) => <option key={e} value={e}>{entityLabel(e, lang)}</option>)}</Select></div>
          <div className="w-[8rem]"><label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>From</T></label><DateField value={start} onChange={(e) => { setStart(e.target.value); if (end && e.target.value > end) setEnd('') }} className="input" /></div>
          <div className="w-[8rem]"><label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>To</T></label><DateField value={end} onChange={(e) => setEnd(e.target.value)} min={start} className="input" /></div>
          <button onClick={() => apply({ page: 1 })} className="btn-maroon !py-2.5 shrink-0"><Search size={14} />{' '}<T>Apply</T></button>
          <button type="button" onClick={() => setFilters({ q: '', action: '', entity: '', start: '', end: '', page: 1 })} className="btn-outline !py-2.5 shrink-0"><RotateCcw size={14} />{' '}<T>Clear</T></button>
        </div>
        </FilterPanel>
        <SortFilterPanel
          sorts={sorts}
          filters={filters}
          columns={SORT_COLUMNS}
          onToggleSort={handleColumnClick}
          onRemoveSort={removeSort}
          onClearSorts={clearSorts}
          onClearFilter={clearFilter}
          onClearAllFilters={clearAllFilters}
        />

        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
              {['ts', 'username', 'action'].map((key) => {
                const col = SORT_COLUMNS.find(c => c.key === key)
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
              <th className="px-4 py-3 font-semibold whitespace-nowrap">{tr('Entity')}</th>
              <th className="px-4 py-3 font-semibold whitespace-nowrap">{tr('Detail')}</th>
              {(() => {
                const col = SORT_COLUMNS.find(c => c.key === 'status')
                const sortIdx = getSortIndex(col.key)
                const sortDir = getSortDirection(col.key)
                const isSorted = sortIdx >= 0
                return (
                  <th onClick={(e) => handleColumnClick(col.key, e)}
                    className={`group px-4 py-3 font-semibold whitespace-nowrap cursor-pointer select-none hover:bg-gray-100/80 transition-colors ${isSorted ? 'text-maroon-700 bg-maroon-50/50' : ''}`}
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
              <th className="px-4 py-3 font-semibold whitespace-nowrap">{tr('IP Address')}</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100">
              {displayRows.map((r) => (
                <tr key={r.id} className="hover:bg-gray-50/60">
                  <td className="px-4 py-3 text-gray-500 text-[0.8125rem] whitespace-nowrap">{fmtStamp(r.ts)}</td>
                  <td className="px-4 py-3">
                    {/* The person's name for readability; the username stays
                        visible because it is the identity the system authenticated. */}
                    <div className="font-semibold text-gray-800">
                      {personName({ name: r.actor_name, name_te: r.actor_name_te }, lang) || (r.username ? userLabel(r.username, lang) : '—')}
                    </div>
                    {r.actor_name && <div className="text-[0.6875rem] text-gray-400 font-mono">{loginId(r.username)}</div>}
                  </td>
                  <td className="px-4 py-3"><Pill tone={ACTION_TONE[r.action] || 'gray'}>{tr(r.action)}</Pill></td>
                  <td className="px-4 py-3 text-gray-600">{r.entity ? entityLabel(r.entity, lang) : '—'}</td>
                  <td className="px-4 py-3 text-gray-600 max-w-md truncate">{r.detail ? detailLabel(r, lang) : '—'}</td>
                  <td className="px-4 py-3"><Pill tone={r.status === 'SUCCESS' ? 'green' : 'red'}>{tr(r.status)}</Pill></td>
                  <td className="px-4 py-3 font-mono text-[0.75rem] text-gray-400">{r.ip || '—'}</td>
                </tr>
              ))}
              {displayRows.length === 0 && <TableStates colSpan={7} loading={loading} error={loadErr} onRetry={load}
                empty={badRange ? tr("The To date cannot be before the From date.") : tr("No audit events found.")} />}
            </tbody>
          </table>
        </div>
        <div className="px-5 py-3.5 border-t border-gray-100 flex items-center justify-between">
          <span className="text-[0.8125rem] text-gray-500">{tr('Showing')} {from} {tr('to')} {to} {tr('of')} {num(total)} {tr('events')}</span>
          <div className="flex items-center gap-1.5">
            <button onClick={() => setPage(Math.max(1, page - 1))} disabled={page <= 1} className="px-2.5 h-8 rounded-lg border border-gray-200 text-[0.8125rem] text-gray-500 disabled:opacity-40">‹</button>
            <span className="w-8 h-8 grid place-items-center rounded-lg bg-maroon-700 text-cream text-[0.8125rem] font-semibold">{page}</span>
            <button onClick={() => setPage(Math.min(pages, page + 1))} disabled={page >= pages} className="px-2.5 h-8 rounded-lg border border-gray-200 text-[0.8125rem] text-gray-500 disabled:opacity-40">›</button>
          </div>
        </div>
      </div>
    </div>
  )
}
