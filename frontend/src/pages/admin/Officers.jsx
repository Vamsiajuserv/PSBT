import React, { useEffect, useState } from 'react'
import { Plus, Pencil, Trash2, X, Save } from 'lucide-react'
import { Pill, num } from '../../components/admin/ui.jsx'
import { TableStates, LOAD_ERROR } from '../../components/common/states.jsx'
import { OfficersAPI, getErrorMessage } from '../../api/client.js'
import { Select } from '../../components/common/Field.jsx'
import { confirmDialog, toast } from '../../components/common/Dialog.jsx'
import { T, tr, personName, useLang } from '../../i18n/LanguageContext.jsx'
import { sanitizeName, sanitizePhone, validateName, validatePhone } from '../../lib/validation.js'

// User Management → Officers (client, 2026-12-11). The temple officers present at hundi counts and who
// receive the items and conduct the auctions. NOT logins — just names, so each hundi count and auction
// records who the officer was (audit). Hundi and Auction pick the officer from the active ones here.
// An officer already named on a record cannot be deleted or renamed — switch them off instead.
const empty = () => ({ name: '', name_te: '', mobile: '', active: true })

export default function Officers() {
  const { lang } = useLang()
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')
  const [drawer, setDrawer] = useState(null)
  const [errs, setErrs] = useState({})
  const [err, setErr] = useState('')
  const [saving, setSaving] = useState(false)

  const load = () => {
    setLoading(true); setLoadErr('')
    return OfficersAPI.list().then((r) => setRows(r.items || []))
      .catch((ex) => { setLoadErr(getErrorMessage(ex, LOAD_ERROR)); setRows([]) })
      .finally(() => setLoading(false))
  }
  useEffect(() => { load() }, [])

  const open = (o) => {
    setErr(''); setErrs({})
    setDrawer(o ? { mode: 'edit', id: o.id, used: o.used, data: { name: o.name, name_te: o.name_te || '', mobile: o.mobile || '', active: o.active } }
      : { mode: 'create', data: empty() })
  }
  const setD = (patch) => setDrawer((d) => ({ ...d, data: { ...d.data, ...patch } }))

  async function save(e) {
    e.preventDefault()
    if (saving) return
    const d = drawer.data
    const fe = {}
    const n = validateName(d.name); if (!n.valid) fe.name = n.error
    const m = validatePhone(d.mobile); if (!m.valid) fe.mobile = m.error
    if (Object.keys(fe).length) { setErrs(fe); setErr(tr('Please fix the errors above.')); return }
    setErrs({}); setErr(''); setSaving(true)
    const body = { name: d.name.trim(), name_te: d.name_te.trim() || null, mobile: d.mobile.trim() || null, active: d.active }
    try {
      if (drawer.mode === 'create') { await OfficersAPI.create(body); toast(tr('Officer added.')) }
      else { await OfficersAPI.update(drawer.id, body); toast(tr('Officer saved.')) }
      setDrawer(null); load()
    } catch (ex) { setErr(getErrorMessage(ex, tr('Failed to save the officer.'))) } finally { setSaving(false) }
  }

  async function remove(o) {
    if (!(await confirmDialog({ title: `${tr('Delete officer')} "${personName(o, lang)}"?`, message: tr('They will no longer be in the Officer list on Hundi and Auction.'), tone: 'danger', confirmLabel: tr('Delete') }))) return
    try { await OfficersAPI.remove(o.id); toast(tr('Officer deleted.')); load() } catch (ex) { toast(getErrorMessage(ex, tr('Failed')), 'error') }
  }

  const nameLocked = drawer?.mode === 'edit' && drawer.used > 0

  return (
    <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
      <div className="px-5 py-4 flex flex-wrap items-center gap-4">
        <div className="flex-1 min-w-[14rem] text-[0.8125rem] text-gray-500">
          <T>The officer present at hundi counts, who receives the items and conducts the auctions. Officers do not sign in — they are chosen on Hundi and Auction so each record shows who the officer was.</T>
        </div>
        <button onClick={() => open(null)} className="btn-maroon !py-2.5"><Plus size={16} />{' '}<T>Add Officer</T></button>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="bg-amber-50/40 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
            <th className="px-4 py-3 font-semibold">{tr('#')}</th>
            <th className="px-4 py-3 font-semibold">{tr('Name')}</th>
            <th className="px-4 py-3 font-semibold">{tr('Mobile')}</th>
            <th className="px-4 py-3 font-semibold">{tr('Status')}</th>
            <th className="px-4 py-3 font-semibold">{tr('Named on')}</th>
            <th className="px-4 py-3 font-semibold">{tr('Actions')}</th>
          </tr></thead>
          <tbody className="divide-y divide-gray-100">
            {rows.map((o, i) => (
              <tr key={o.id} className="hover:bg-gray-50/60">
                <td className="px-4 py-3 text-gray-400">{i + 1}</td>
                <td className="px-4 py-3 font-semibold text-gray-800">{personName(o, lang)}</td>
                <td className="px-4 py-3 text-gray-600">{o.mobile || '—'}</td>
                <td className="px-4 py-3"><Pill tone={o.active ? 'green' : 'red'}>{o.active ? tr('Active') : tr('Inactive')}</Pill></td>
                <td className="px-4 py-3 text-gray-600">{o.used ? `${num(o.used)} ${tr('records')}` : '—'}</td>
                <td className="px-4 py-3">
                  <div className="flex items-center gap-2">
                    <button onClick={() => open(o)} title={tr('Edit')} aria-label={tr('Edit')} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-maroon-600 hover:bg-maroon-50"><Pencil size={15} /></button>
                    {/* an officer named on records is switched off, never deleted — the records keep the name */}
                    {!o.used && <button onClick={() => remove(o)} title={tr('Delete')} aria-label={tr('Delete')} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-800 hover:text-red-600 hover:border-red-300"><Trash2 size={15} /></button>}
                  </div>
                </td>
              </tr>
            ))}
            {rows.length === 0 && <TableStates colSpan={6} loading={loading} error={loadErr} onRetry={load} empty={tr('No officers yet. Add the officers so Hundi and Auction can record who was present.')} />}
          </tbody>
        </table>
      </div>

      {drawer && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="absolute inset-0 bg-black/30" onClick={() => !saving && setDrawer(null)} />
          <form onSubmit={save} className="relative w-full max-w-md bg-white h-full overflow-y-auto shadow-2xl flex flex-col">
            <div className="px-6 py-5 border-b border-gray-100 flex items-start justify-between">
              <h3 className="font-serif text-xl font-bold text-maroon-800">{drawer.mode === 'create' ? tr('Add Officer') : tr('Edit Officer')}</h3>
              <button type="button" onClick={() => setDrawer(null)} className="text-gray-400 hover:text-maroon-700"><X size={20} /></button>
            </div>
            <div className="px-6 py-5 space-y-4 flex-1">
              <div>
                <label className="label"><T>Full Name *</T></label>
                <input required maxLength={120} disabled={nameLocked} className={`input ${errs.name ? 'border-red-400' : ''}`} placeholder={tr('Full Name')} value={drawer.data.name}
                  onChange={(e) => { setErrs((p) => ({ ...p, name: null })); setD({ name: sanitizeName(e.target.value) }) }} />
                {errs.name && <div className="text-[0.7rem] text-red-500 mt-0.5">{errs.name}</div>}
                {nameLocked && <div className="text-[0.6875rem] text-gray-400 mt-1"><T>Already named on hundi counts or auctions, so the name cannot change. Switch this officer off and add the new name instead.</T></div>}
              </div>
              <div><label className="label"><T>Full Name (Telugu)</T></label>
                <input maxLength={160} className="input font-telugu" placeholder={tr('Full Name (Telugu)')} value={drawer.data.name_te} onChange={(e) => setD({ name_te: sanitizeName(e.target.value) })} /></div>
              <div><label className="label"><T>Mobile Number</T></label>
                <input inputMode="numeric" maxLength={10} className={`input ${errs.mobile ? 'border-red-400' : ''}`} placeholder={tr('Mobile Number (optional)')} value={drawer.data.mobile}
                  onChange={(e) => { setErrs((p) => ({ ...p, mobile: null })); setD({ mobile: sanitizePhone(e.target.value) }) }} />
                {errs.mobile && <div className="text-[0.7rem] text-red-500 mt-0.5">{errs.mobile}</div>}</div>
              <div><label className="label"><T>Status *</T></label>
                <Select className="input" value={drawer.data.active ? 'Active' : 'Inactive'} onChange={(e) => setD({ active: e.target.value === 'Active' })}>
                  <option value="Active">{tr('Active')}</option><option value="Inactive">{tr('Inactive')}</option>
                </Select>
                <div className="text-[0.6875rem] text-gray-400 mt-1"><T>Only active officers can be chosen on Hundi and Auction. Old records keep the name.</T></div></div>
              {err && <div className="text-[0.8125rem] text-red-600 bg-red-50 border border-red-100 rounded-lg px-3 py-2">{err}</div>}
            </div>
            <div className="px-6 py-4 border-t border-gray-100 sticky bottom-0 bg-white">
              <button type="submit" disabled={saving} className="btn-maroon w-full justify-center disabled:opacity-50"><Save size={15} />{' '}{saving ? tr('Saving…') : tr('Save Officer')}</button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
