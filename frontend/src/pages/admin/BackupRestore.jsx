import React, { useEffect, useState } from 'react'
import {
  Database, HardDriveDownload, RotateCcw, Table2, Download, Upload, ShieldCheck,
  CheckCircle2, AlertTriangle, X, Loader2, ArrowUp, ArrowDown, ChevronsUpDown,
} from 'lucide-react'
import { PageTitle, StatTile, KpiGrid, Pill, num, fmtStamp } from '../../components/admin/ui.jsx'
import { BackupAPI, getToken, getErrorMessage } from '../../api/client.js'
import { useAuth } from '../../auth/AuthContext.jsx'
import { useSortableTable, SortPanel } from '../../components/common/SortableTable.jsx'
import { T, tr, personName, useLang } from '../../i18n/LanguageContext.jsx'

// Sortable columns configuration
const SORT_COLUMNS = [
  { key: 'kind', label: 'Type', type: 'text' },
  { key: 'total_records', label: 'Records', type: 'number' },
  { key: 'created_by', label: 'Created By', type: 'text' },
  { key: 'created_at', label: 'Date', type: 'date' },
]

export default function BackupRestore() {
  const { lang } = useLang()
  const { user } = useAuth()
  const isAdmin = ['Admin', 'Administrator'].includes(user?.role)
  const [items, setItems] = useState([])
  const [stats, setStats] = useState(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [restore, setRestore] = useState(null)  // { snapshot, validation } or { result }

  // Sorting
  const { sortedRows, sorts, handleColumnClick, removeSort, clearSorts, getSortIndex, getSortDirection } = useSortableTable(items, SORT_COLUMNS, [{ key: 'created_at', direction: 'desc' }])

  const load = () => Promise.all([BackupAPI.list(), BackupAPI.stats().catch(() => null)])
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
  useEffect(() => { if (isAdmin) load() }, [isAdmin])

  async function createBackup() {
    setBusy(true); setMsg('')
    try { const r = await BackupAPI.create(); setMsg(tr('Backup created') + ` — ${r.total_records} ${tr('records')}.`); load() }
    catch (ex) { setMsg(getErrorMessage(ex, tr('Backup failed.'))) } finally { setBusy(false) }
  }

  async function download(b) {
    try {
      const res = await fetch(BackupAPI.download(b.id), { headers: { Authorization: `Bearer ${getToken()}` } })
      if (!res.ok) {
        // Never save an error page as the backup file
        let detail = ''
        try { detail = (await res.json())?.detail } catch { /* not JSON */ }
        setMsg(typeof detail === 'string' && detail ? tr(detail) : tr('Download failed.'))
        return
      }
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a'); a.href = url; a.download = b.filename; a.click(); URL.revokeObjectURL(url)
    } catch { setMsg(tr('Download failed.')) }
  }

  async function onFile(e) {
    const file = e.target.files?.[0]; e.target.value = ''
    if (!file) return
    setMsg('')
    try {
      const snapshot = JSON.parse(await file.text())
      const validation = await BackupAPI.validate(snapshot)
      setRestore({ snapshot, validation, filename: file.name })
    } catch (ex) { setMsg(getErrorMessage(ex?.detail ? ex : null, tr('Invalid backup file — could not read or validate.'))) }
  }

  async function confirmRestore() {
    setBusy(true)
    try {
      const r = await BackupAPI.restore(restore.snapshot)
      setRestore({ result: r }); load()
    } catch (ex) { setMsg(getErrorMessage(ex, tr('Restore failed.'))); setRestore(null) } finally { setBusy(false) }
  }

  if (!isAdmin) return (
    <div>
      <PageTitle title={tr("Backup & Restore")} subtitle={tr("Configuration backup and controlled restore.")} />
      <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-10 text-center text-gray-600">
        <ShieldCheck size={36} className="mx-auto mb-3 opacity-40" /> {tr('Backup & Restore is restricted to the Administrator role.')}
      </div>
    </div>
  )

  return (
    <div>
      <PageTitle title={tr("Backup & Restore")} subtitle={tr("Back up the whole database — settings and every record — and restore it through a validated, controlled workflow.")}
        actions={<button onClick={createBackup} disabled={busy} className="btn-maroon !py-2.5 disabled:opacity-50">{busy ? <Loader2 size={16} className="animate-spin" /> : <HardDriveDownload size={16} />} {tr('Create Backup')}</button>} />

      <KpiGrid variant="note">
        <StatTile icon={Database} color="#8a1c1c" bg="bg-maroon-50" title={tr("Total Backups")} value={stats ? num(stats.total_backups) : '—'} sub={tr("Snapshots taken")} />
        <StatTile icon={RotateCcw} color="#2563eb" bg="bg-blue-50" title={tr("Restores")} value={stats ? num(stats.restores) : '—'} sub={tr("Restore operations")} />
        <StatTile icon={Table2} color="#7c3aed" bg="bg-violet-50" title={tr("Tables")} value={stats ? num(stats.tables) : '—'} sub={tr("Full backup (config + records)")} />
        <StatTile icon={ShieldCheck} color="#059669" bg="bg-emerald-50" title={tr("Last Backup")} value={stats?.last_backup ? fmtStamp(stats.last_backup).split(', ')[0] : '—'} sub={tr("Most recent")} />
      </KpiGrid>

      {msg && <div className="mb-4 text-[0.8125rem] text-emerald-700 bg-emerald-50 border border-emerald-100 rounded-lg px-4 py-2.5">{msg}</div>}

      {/* Restore panel */}
      <div className="bg-amber-50/50 border border-amber-100 rounded-xl p-5 mb-5">
        <div className="flex items-center gap-2 text-maroon-700 mb-2"><Upload size={18} /><h3 className="font-serif text-lg font-bold"><T>Restore from File</T></h3></div>
        <p className="text-[0.8125rem] text-gray-500 mb-3"><T>Upload a backup file. It will be validated and summarised before any changes are applied. Restore performs a controlled insert/update — it never deletes existing data.</T></p>
        <label className="btn-outline cursor-pointer inline-flex"><Upload size={15} />{' '}<T>Upload Backup File</T><input type="file" accept="application/json,.json" className="hidden" onChange={onFile} /></label>
      </div>

      {/* Backup history */}
      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-gray-100"><h3 className="font-serif text-lg font-bold text-maroon-800"><T>Backup History</T></h3></div>
        <SortPanel sorts={sorts} columns={SORT_COLUMNS} onToggle={handleColumnClick} onRemove={removeSort} onClear={clearSorts} />
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
              <th className="px-4 py-3 font-semibold whitespace-nowrap">{tr('File Name')}</th>
              {['kind', 'total_records'].map((key) => {
                const col = SORT_COLUMNS.find(c => c.key === key)
                const sortIdx = getSortIndex(col.key)
                const sortDir = getSortDirection(col.key)
                const isSorted = sortIdx >= 0
                return (
                  <th key={col.key} onClick={(e) => handleColumnClick(col.key, e)}
                    className={`group px-4 py-3 font-semibold whitespace-nowrap cursor-pointer select-none hover:bg-gray-100/80 transition-colors ${isSorted ? 'text-maroon-700 bg-maroon-50/50' : ''}`}
                    title={tr("Click to sort (↓→↑→clear). Shift+Click for multi-column sort.")}>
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
              <th className="px-4 py-3 font-semibold whitespace-nowrap">{tr('Size')}</th>
              {['created_by', 'created_at'].map((key) => {
                const col = SORT_COLUMNS.find(c => c.key === key)
                const sortIdx = getSortIndex(col.key)
                const sortDir = getSortDirection(col.key)
                const isSorted = sortIdx >= 0
                return (
                  <th key={col.key} onClick={(e) => handleColumnClick(col.key, e)}
                    className={`group px-4 py-3 font-semibold whitespace-nowrap cursor-pointer select-none hover:bg-gray-100/80 transition-colors ${isSorted ? 'text-maroon-700 bg-maroon-50/50' : ''}`}
                    title={tr("Click to sort (↓→↑→clear). Shift+Click for multi-column sort.")}>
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
              {sortedRows.map((b) => (
                <tr key={b.id} className="hover:bg-gray-50/60">
                  <td className="px-4 py-3 font-mono text-[0.75rem] text-gray-600">{b.filename}</td>
                  <td className="px-4 py-3"><Pill tone={b.kind === 'Backup' ? 'blue' : 'violet'}>{tr(b.kind)}</Pill></td>
                  <td className="px-4 py-3 text-gray-700">{num(b.total_records)}</td>
                  <td className="px-4 py-3 text-gray-600">{b.size_kb ? `${b.size_kb} KB` : '—'}</td>
                  <td className="px-4 py-3 text-gray-600">{personName({ name: b.created_by }, lang)}</td>
                  <td className="px-4 py-3 text-gray-500 text-[0.8125rem] whitespace-nowrap">{fmtStamp(b.created_at)}</td>
                  <td className="px-4 py-3">
                    {b.kind === 'Backup' ? <button onClick={() => download(b)} title={tr("Download")} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-maroon-600 hover:bg-maroon-50"><Download size={15} /></button> : <span className="text-gray-300">—</span>}
                  </td>
                </tr>
              ))}
              {sortedRows.length === 0 && <tr><td colSpan={7} className="px-4 py-10 text-center text-gray-600"><T>No backups yet. Click "Create Backup" to take a snapshot.</T></td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      {/* Restore confirmation modal */}
      {restore && (
        <div className="fixed inset-0 bg-black/40 z-50 grid place-items-center p-4" onClick={() => !busy && setRestore(null)}>
          <div onClick={(e) => e.stopPropagation()} className="bg-white rounded-xl shadow-xl w-full max-w-lg overflow-hidden">
            {restore.result ? (
              <div className="p-6 text-center">
                <div className="w-14 h-14 mx-auto rounded-full bg-emerald-50 text-emerald-600 grid place-items-center"><CheckCircle2 size={30} /></div>
                <h3 className="font-serif text-xl font-bold text-maroon-800 mt-3"><T>Restore Complete</T></h3>
                <p className="text-[0.8125rem] text-gray-500 mt-1">{tr('{rows} rows restored across {tables} tables.').replace('{rows}', restore.result.written).replace('{tables}', restore.result.tables)}</p>
                <button onClick={() => setRestore(null)} className="btn-maroon mt-5 mx-auto"><T>Done</T></button>
              </div>
            ) : (
              <>
                <div className="px-6 py-4 border-b border-gray-100 flex items-center justify-between">
                  <h3 className="font-serif text-lg font-bold text-maroon-800"><T>Confirm Restore</T></h3>
                  <button onClick={() => setRestore(null)} className="text-gray-400 hover:text-maroon-700"><X size={18} /></button>
                </div>
                <div className="px-6 py-5">
                  <div className="text-[0.8125rem] text-gray-600 mb-3"><T>File:</T>{' '}<span className="font-mono">{restore.filename}</span> · {tr('schema')} {restore.validation.schema_version || '—'} · <span className="font-semibold">{num(restore.validation.total_records)}</span>{' '}<T>records</T></div>
                  <div className="border border-gray-100 rounded-lg divide-y divide-gray-100 max-h-56 overflow-y-auto">
                    {Object.entries(restore.validation.table_counts).map(([t, c]) => (
                      <div key={t} className="flex items-center justify-between px-3 py-2 text-[0.8125rem]"><span className="text-gray-700">{t}</span><span className="font-semibold text-gray-800">{num(c)}</span></div>
                    ))}
                  </div>
                  {restore.validation.warnings?.length > 0 && (
                    <div className="mt-3 bg-amber-50/70 border border-amber-100 rounded-lg px-3 py-2.5 text-[0.78125rem] text-amber-700 flex items-start gap-2"><AlertTriangle size={15} className="shrink-0 mt-0.5" /><div>{restore.validation.warnings.join(' ')}</div></div>
                  )}
                  {restore.validation.unknown_tables?.length > 0 && <div className="mt-2 text-[0.75rem] text-gray-400">{tr('Ignored unknown tables:')} {restore.validation.unknown_tables.join(', ')}</div>}
                  <div className="bg-blue-50/60 border border-blue-100 rounded-lg px-3 py-2.5 text-[0.78125rem] text-gray-600 mt-3"><T>Restore inserts new records and updates existing ones by their code/key. It will not delete any data.</T></div>
                </div>
                <div className="px-6 py-4 border-t border-gray-100 flex justify-end gap-3">
                  <button onClick={() => setRestore(null)} className="btn-outline"><T>Cancel</T></button>
                  <button onClick={confirmRestore} disabled={busy} className="btn-maroon disabled:opacity-50">{busy ? <Loader2 size={15} className="animate-spin" /> : <RotateCcw size={15} />} <T>Confirm Restore</T></button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
