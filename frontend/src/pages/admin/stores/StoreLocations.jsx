import React, { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Plus, Pencil, X } from 'lucide-react'
import { PageTitle, Pill, num } from '../../../components/admin/ui.jsx'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { TableStates } from '../../../components/common/states.jsx'
import { Select, Combobox } from '../../../components/common/Field.jsx'
import { toast } from '../../../components/common/Dialog.jsx'
import { T, tr } from '../../../i18n/LanguageContext.jsx'
import { staffName, isAdminUser } from './shared.jsx'
import { useAuth } from '../../../auth/AuthContext.jsx'

const TYPES = ['Valuables', 'Cloth', 'Utensils', 'Consumables', 'General']
const errText = (ex, fallback) => tr(getErrorMessage(ex, fallback)).replace(/^Value error, /, '')

export default function StoreLocations() {
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')
  const [drawer, setDrawer] = useState(null)
  const [saving, setSaving] = useState(false)
  const busy = useRef(false)                    // one click saves once
  // Only the Administrator adds or edits locations (client, 2026-12-10); the Store Manager only views the list
  // (the server refuses anyone else: 403)
  const { user } = useAuth()
  const canManage = isAdminUser(user)
  const canStatus = canManage

  const load = useCallback(() => {
    setLoading(true); setLoadErr('')
    return StoresAPI.locations().then((r) => setRows(r.items || []))
      .catch((ex) => { setLoadErr(errText(ex, "Couldn't load — check your connection and retry.")); setRows([]) })
      .finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])

  async function save(e) {
    e.preventDefault()
    if (busy.current || !drawer.name.trim()) return
    busy.current = true; setSaving(true)
    const body = { name: drawer.name.trim(), loc_type: (drawer.loc_type || '').trim() || null, custodian: drawer.custodian.trim() || null, active: drawer.active }
    try {
      if (drawer.id) await StoresAPI.updateLocation(drawer.id, body)
      else await StoresAPI.createLocation(body)
      toast(tr('Saved.')); setDrawer(null); load()
    } catch (ex) { toast(errText(ex, 'Could not save the location.'), 'error') }
    finally { busy.current = false; setSaving(false) }
  }

  return (
    <div>
      <PageTitle title={tr('Store Locations')} subtitle={tr('Where tagged pieces and consumables are kept.')}
        actions={canManage
          ? <button onClick={() => setDrawer({ name: '', loc_type: 'General', custodian: '', active: true })} className="btn-maroon !py-2.5"><Plus size={16} />{' '}<T>Add Location</T></button>
          : <span className="px-2.5 py-1 rounded-full text-[0.6875rem] font-semibold bg-blue-50 text-blue-700"><T>View only</T></span>} />
      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="bg-gray-50/70 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
            <th className="px-4 py-3 font-semibold">{tr('Code')}</th><th className="px-4 py-3 font-semibold">{tr('Location')}</th>
            <th className="px-4 py-3 font-semibold">{tr('Type')}</th><th className="px-4 py-3 font-semibold">{tr('Custodian')}</th>
            <th className="px-4 py-3 font-semibold">{tr('Pieces in store')}</th><th className="px-4 py-3 font-semibold">{tr('Status')}</th>
            {canManage && <th className="px-4 py-3 font-semibold">{tr('Actions')}</th>}
          </tr></thead>
          <tbody className="divide-y divide-gray-100">
            {rows.map((l) => (
              <tr key={l.id} className="hover:bg-gray-50/60">
                <td className="px-4 py-3 font-mono text-[0.78rem] text-gray-500 whitespace-nowrap">{l.code}</td>
                <td className="px-4 py-3 font-semibold text-gray-800">{tr(l.name)}</td>
                <td className="px-4 py-3 text-gray-700">{tr(l.loc_type || '—')}</td>
                <td className="px-4 py-3 text-gray-700">{staffName(l.custodian) || '—'}</td>
                {/* each number opens the register on exactly those pieces: In Store, and In Open Sale (QA 2026-12-13, 5-14) */}
                <td className="px-4 py-3 tabular-nums">{l.pieces > 0 ? (<>
                  {l.in_store > 0 && <Link to={`/admin/stores/register?location_id=${l.id}&status=${encodeURIComponent('In Store')}`} className="text-maroon-700 font-semibold hover:underline">{num(l.in_store)}</Link>}
                  {l.in_open_sale > 0 && <span className="text-[0.8125rem] text-gray-600">{l.in_store > 0 ? ' + ' : ''}<Link to={`/admin/stores/register?location_id=${l.id}&status=${encodeURIComponent('In Open Sale')}`} className="text-maroon-700 font-semibold hover:underline">{num(l.in_open_sale)}</Link> {tr('in Open Sale')}</span>}
                </>) : num(l.pieces)}</td>
                <td className="px-4 py-3"><Pill tone={l.active ? 'green' : 'gray'}>{tr(l.active ? 'Active' : 'Inactive')}</Pill></td>
                {canManage && <td className="px-4 py-3"><button onClick={() => setDrawer({ ...l, custodian: l.custodian || '', loc_type: l.loc_type || '' })} title={tr('Edit')} aria-label={tr('Edit')} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-700 hover:text-maroon-700"><Pencil size={15} /></button></td>}
              </tr>
            ))}
            {rows.length === 0 && <TableStates colSpan={canManage ? 7 : 6} loading={loading} error={loadErr} onRetry={load}
              empty={canManage ? tr('No locations yet. Add the vault, lockers and store rooms.') : tr('No locations yet. The Administrator adds them.')} />}
          </tbody>
        </table>
      </div>
      {drawer && canManage && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="absolute inset-0 bg-black/30" onClick={() => !saving && setDrawer(null)} />
          <form onSubmit={save} className="relative w-full max-w-md bg-white h-full overflow-y-auto shadow-2xl flex flex-col">
            <div className="px-6 py-5 border-b border-gray-100 flex items-start justify-between">
              <h3 className="font-serif text-xl font-bold text-maroon-800">{drawer.id ? <T>Edit Location</T> : <T>Add Location</T>}</h3>
              <button type="button" disabled={saving} onClick={() => setDrawer(null)} className="text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={20} /></button>
            </div>
            <div className="px-6 py-5 space-y-4 flex-1">
              <div><label className="label"><T>Location name *</T></label><input required maxLength={120} className="input" value={drawer.name} onChange={(e) => setDrawer({ ...drawer, name: e.target.value })} placeholder={tr('e.g. Store Room A – Rack 2')} /></div>
              <div><label className="label"><T>Type</T></label>
                {/* Pick a common type or type your own (up to 30 characters) */}
                <Combobox className="input" value={drawer.loc_type} options={TYPES.map((t) => ({ value: t, label: tr(t) }))}
                  onChange={(e) => setDrawer({ ...drawer, loc_type: e.target.value.slice(0, 30) })} placeholder={tr('Select or type')} /></div>
              <div><label className="label"><T>Custodian</T></label><input maxLength={120} className="input" value={drawer.custodian} onChange={(e) => setDrawer({ ...drawer, custodian: e.target.value })} placeholder={tr('Person responsible for this location')} /></div>
              <div><label className="label"><T>Status</T></label>
                {canStatus
                  ? <Select className="input" value={drawer.active ? 'Active' : 'Inactive'} onChange={(e) => setDrawer({ ...drawer, active: e.target.value === 'Active' })}><option value="Active">{tr('Active')}</option><option value="Inactive">{tr('Inactive')}</option></Select>
                  : <div className="flex items-center gap-2 py-1.5"><Pill tone={drawer.active ? 'green' : 'gray'}>{tr(drawer.active ? 'Active' : 'Inactive')}</Pill>
                      <span className="text-[0.75rem] text-gray-500">{tr('Only the Administrator can change this.')}</span></div>}</div>
            </div>
            {/* one main button (form rules, 2026-12-09): no Cancel — the drawer's X closes it */}
            <div className="px-6 py-4 border-t border-gray-100 sticky bottom-0 bg-white">
              {!drawer.name.trim() && <div className="text-[0.6875rem] text-gray-400 text-right mb-2"><T>Enter the location name.</T></div>}
              <button disabled={saving || !drawer.name.trim()} className="btn-maroon w-full justify-center disabled:opacity-60">{saving ? tr('Saving…') : tr('Save')}</button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
