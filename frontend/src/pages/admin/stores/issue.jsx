import React, { useEffect, useMemo, useRef, useState } from 'react'
import { X, Printer, Search, Plus, Trash2, Undo2, Send } from 'lucide-react'
import { fmtDate, fmtStamp, Pill, parseAsUTC } from '../../../components/admin/ui.jsx'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { Select, DateField, Combobox } from '../../../components/common/Field.jsx'
import { toast } from '../../../components/common/Dialog.jsx'
import { T, tr, getLang, gramUnit } from '../../../i18n/LanguageContext.jsx'
import { useTemple } from '../../../lib/SiteContext.jsx'
import TempleHeading from '../../../components/common/TempleHeading.jsx'
import { addDaysISO } from '../../../lib/planTerms.js'
import { staffName, HowMany, BundleBadge, itemsText } from './shared.jsx'
import ResetButton from '../../../components/common/ResetButton.jsx'
import CommitteeMemberSelect from '../../../components/admin/CommitteeMemberSelect.jsx'

const today = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
const qty = (n) => Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 3 })
const errText = (ex, fallback) => tr(getErrorMessage(ex, fallback)).replace(/^Value error, /, '')
const changed = () => window.dispatchEvent(new Event('stores:changed'))   // sidebar badges
const emptyIssue = () => ({ issued_to: '', poojari_id: '', purpose: '', return_by: '', notes: '' })

/** Issue In Store pieces on one slip. `preset` = pieces already picked (from the Stock Register). */
export function IssueDrawer({ preset = [], onClose, onDone }) {
  const [meta, setMeta] = useState({ purposes: [], poojaris: [] })
  const [picked, setPicked] = useState(preset)
  // Bundles (2026-11-27): how many of each picked bundle go out — starts at all of them
  const [howMany, setHowMany] = useState(() => Object.fromEntries(preset.filter((i) => i.bundle).map((i) => [i.id, String(i.pieces)])))
  const [q, setQ] = useState('')
  const [found, setFound] = useState([])
  // Return date optional (2026-11-15): most things come back the same day; blank = never overdue
  const [f, setF] = useState(emptyIssue)
  const [saving, setSaving] = useState(false)
  const busy = useRef(false)                    // one click saves once
  const [err, setErr] = useState('')
  const [slip, setSlip] = useState(null)

  useEffect(() => { StoresAPI.issueMeta().then(setMeta).catch(() => {}) }, [])
  useEffect(() => {
    const t = setTimeout(() => {
      if (q.trim().length < 2) { setFound([]); return }
      StoresAPI.items({ q: q.trim(), status: 'In Store', size: 20 }).then((r) => setFound(r.items || [])).catch(() => setFound([]))
    }, 300)
    return () => clearTimeout(t)
  }, [q])
  const pickedIds = useMemo(() => new Set(picked.map((p) => p.id)), [picked])

  // The "Issued to" box lists the Poojari Master; any other name can be typed
  const poojariOptions = meta.poojaris.map((p) => ({ value: p.name, label: getLang() === 'te' ? (p.name_te || staffName(p.name)) : p.name }))
  const setIssuedTo = (name) => {
    const pj = meta.poojaris.find((p) => p.name === name)
    setF({ ...f, issued_to: name, poojari_id: pj ? pj.id : '' })
  }

  async function save(e) {
    e.preventDefault()
    if (busy.current) return
    // every field checked here first (2026-12-09); the server refuses the same
    if (!picked.length) { setErr(tr('Pick at least one item.')); return }
    const badN = picked.find((i) => i.bundle && !(Number.isInteger(Number(howMany[i.id])) && Number(howMany[i.id]) >= 1 && Number(howMany[i.id]) <= i.pieces))
    if (badN) { setErr(`${badN.tag_id}: ${tr('enter how many items — 1 to')} ${badN.pieces}.`); return }
    if (f.issued_to.trim().length < 2) { setErr(tr('Enter who the items are issued to.')); return }
    if (f.purpose.trim().length < 2) { setErr(tr('Choose or type the purpose.')); return }
    if (f.return_by && f.return_by < today()) { setErr(tr('The return date cannot be in the past.')); return }
    if (f.return_by && f.return_by > addDaysISO(today(), 365)) { setErr(tr('The return date can be at most 1 year ahead.')); return }
    busy.current = true; setSaving(true); setErr('')
    try {
      const pieces = Object.fromEntries(picked.filter((i) => i.bundle).map((i) => [i.id, Number(howMany[i.id])]))
      const s = await StoresAPI.issue({ ids: picked.map((p) => p.id), issued_to: f.issued_to.trim(), poojari_id: f.poojari_id || null,
        purpose: f.purpose.trim(), return_by: f.return_by || null, notes: f.notes.trim() || null, pieces })
      toast(`${s.code}: ${s.lines.reduce((n, l) => n + (l.pieces || 1), 0)} ${tr('item(s) issued to')} ${staffName(s.issued_to)}`)
      changed(); setSlip(s); onDone?.(s)
    } catch (ex) { setErr(errText(ex, 'Could not issue these items.')) }
    finally { busy.current = false; setSaving(false) }
  }

  if (slip) return <PieceIssueSlip slip={slip} onClose={onClose} />
  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="absolute inset-0 bg-black/30" onClick={() => !saving && onClose()} />
      <form onSubmit={save} className="relative w-full max-w-2xl bg-white h-full overflow-y-auto shadow-2xl flex flex-col">
        <div className="px-6 py-5 border-b border-gray-100 flex items-start justify-between">
          <div><h3 className="font-serif text-xl font-bold text-maroon-800"><T>Issue items</T></h3>
            <p className="text-[0.8125rem] text-gray-500 mt-0.5"><T>Lend items out of the store. They stay the temple's stock and must come back by the return date.</T></p></div>
          <button type="button" onClick={onClose} className="text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={20} /></button>
        </div>
        <div className="px-6 py-5 space-y-4 flex-1">
          <div><label className="label"><T>Items *</T></label>
            <div className="relative"><Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
              <input className="input !pl-9" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr('Search In Store items: SLV-…, PAN-…, description')} /></div>
            {found.length > 0 && (
              <div className="mt-1 border border-gray-200 rounded-lg max-h-48 overflow-y-auto divide-y divide-gray-100">
                {found.filter((i) => !pickedIds.has(i.id) && !(i.bundle && i.pieces < 1)).map((i) => (
                  <button type="button" key={i.id} onClick={() => { setPicked([...picked, i]); if (i.bundle) setHowMany((h) => ({ ...h, [i.id]: String(i.pieces) })); setQ('') }}
                    className="w-full text-left px-3 py-2 text-[0.8125rem] hover:bg-cream/60 flex items-center gap-2">
                    <Plus size={13} className="text-maroon-700" /><span className="font-mono font-semibold text-maroon-700">{i.tag_id}</span>
                    <span>{tr(i.description || i.item_name)}</span> <BundleBadge item={i} />
                    {i.weight_g != null && <span className="text-gray-500">· {qty(i.weight_g)} {gramUnit()}</span>}
                    <span className="ml-auto text-gray-400">{tr(i.location || '')}</span>
                  </button>))}
              </div>)}
            <div className="mt-2 flex flex-wrap gap-2">
              {picked.map((i) => (
                <span key={i.id} className="inline-flex items-center gap-1.5 rounded-full bg-maroon-50 text-maroon-800 px-3 py-1 text-[0.78rem]">
                  <span className="font-mono font-semibold">{i.tag_id}</span> {tr(i.description || i.item_name)}
                  {i.weight_g != null && <span className="text-maroon-700/70">· {qty(i.weight_g)} {gramUnit()}</span>}
                  <HowMany item={i} value={howMany[i.id] ?? ''} onChange={(v) => setHowMany((h) => ({ ...h, [i.id]: v }))} />
                  <button type="button" onClick={() => setPicked(picked.filter((x) => x.id !== i.id))} aria-label={tr('Remove')}><Trash2 size={12} /></button>
                </span>))}
              {!picked.length && <span className="text-[0.75rem] text-gray-400"><T>No items picked yet.</T></span>}
            </div>
          </div>
          <div className="grid sm:grid-cols-2 gap-4">
            <div><label className="label"><T>Issued to *</T></label>
              <Combobox required value={f.issued_to} onChange={(e) => setIssuedTo(e.target.value)} options={poojariOptions}
                placeholder={tr('Poojari, or type a name')} className="input" /></div>
            <div><label className="label"><T>Purpose *</T></label>
              <Combobox required value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })}
                options={meta.purposes.map((p) => ({ value: p, label: tr(p) }))} placeholder={tr('Select or type')} className="input" /></div>
            <div><label className="label"><T>Return by (optional)</T></label>
              <DateField value={f.return_by} min={today()} max={addDaysISO(today(), 365)} onChange={(e) => setF({ ...f, return_by: e.target.value })} className="input" /></div>
            <div><label className="label"><T>Notes</T></label>
              <input className="input" maxLength={500} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} placeholder={tr('e.g. For Karthika deepotsavam')} /></div>
          </div>
        </div>
        {/* Reset · Issue (form rules, 2026-12-09): no Cancel — the drawer's X and a click outside close it */}
        <div className="px-6 py-4 border-t border-gray-100 sticky bottom-0 bg-white">
        {err && <div className="text-[0.75rem] text-red-600 mb-2">{err}</div>}
        {!err && !picked.length && <div className="text-[0.6875rem] text-gray-400 text-right mb-2"><T>Pick at least one item.</T></div>}
        <div className="flex gap-3">
          {/* Reset (client, 2026-11-20): back to a freshly opened slip (pieces picked from the Stock Register stay picked) */}
          <ResetButton onReset={() => { setPicked(preset); setQ(''); setFound([]); setF(emptyIssue()); setErr('') }} disabled={saving} className="justify-center !px-3 shrink-0" />
          <button disabled={saving || !picked.length} className="btn-maroon flex-1 justify-center disabled:opacity-60">
            <Send size={15} className="mr-1" />{saving ? tr('Saving…') : `${tr('Issue')} ${picked.reduce((n, i) => n + (i.bundle ? (Number(howMany[i.id]) || 0) : 1), 0)} ${tr('item(s)')}`}</button>
        </div>
        </div>
      </form>
    </div>
  )
}

/** The printed issue slip: pieces (with weights), issued to, purpose, return by, two signatures. */
export function PieceIssueSlip({ slip, onClose }) {
  const temple = useTemple()
  const row = (k, v) => v ? <div className="flex justify-between gap-3"><span className="text-gray-500">{k}:</span><span className="font-semibold text-right">{v}</span></div> : null
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/40 no-print" onClick={onClose} />
      <div className="relative bg-white rounded-xl shadow-2xl w-full max-w-md max-h-[92vh] flex flex-col">
        <div id="print-area" className="px-6 py-5 relative overflow-y-auto">
          <div className="text-center border-b border-dashed border-gray-300 pb-3 mb-3">
            <TempleHeading nameClass="font-serif text-lg font-bold text-maroon-800" placeClass="text-sm text-gray-600" />
            <div className="font-semibold text-gray-800 mt-2"><T>Store Issue Slip — Items</T></div>
          </div>
          <div className="space-y-2 text-[0.875rem]">
            {row(tr('Slip No'), slip.code)}
            {row(tr('Issued on'), fmtStamp(slip.issued_at))}
            {row(tr('Issued to'), staffName(slip.issued_to))}
            {row(tr('Purpose'), tr(slip.purpose))}
            {slip.return_by && <div className="flex justify-between text-base font-bold border-y border-gray-200 py-2"><span><T>Return by</T>:</span><span className="text-maroon-700">{fmtDate(slip.return_by)}</span></div>}
          </div>
          <table className="w-full text-[0.8125rem] mt-3">
            <thead><tr className="text-left text-[0.6875rem] uppercase text-gray-500 border-b border-gray-200">
              <th className="py-1.5">{tr('ID')}</th><th className="py-1.5">{tr('Item')}</th><th className="py-1.5 text-right">{tr('Weight')}</th><th className="py-1.5 text-right">{tr('Returned')}</th></tr></thead>
            <tbody>{slip.lines.map((l) => (
              <tr key={l.id} className="border-b border-gray-100">
                <td className="py-1.5 font-mono font-semibold">{l.tag_id}</td>
                <td className="py-1.5">{tr(l.description || l.item_name)}{itemsText(l)}</td>
                <td className="py-1.5 text-right">{l.weight_g != null ? `${qty(l.weight_g)} ${gramUnit()}` : '—'}</td>
                <td className="py-1.5 text-right text-[0.75rem]">{l.returned_at ? `${fmtDate(parseAsUTC(l.returned_at))}${l.condition === 'Damaged' ? ` · ${tr('Damaged')}` : l.condition === 'Kept' ? ` · ${tr('Kept by poojari')}` : ''}${l.condition !== 'Kept' && l.kept > 0 ? ` · ${l.back} ${tr('back')} · ${l.kept} ${tr('kept by poojari')}` : ''}` : '☐'}</td>
              </tr>))}</tbody>
          </table>
          <div className="mt-3 space-y-2 text-[0.875rem]">
            {row(tr('Issued by'), staffName(slip.issued_by))}
            {row(tr('Notes'), slip.notes)}
          </div>
          <div className="grid grid-cols-2 gap-6 mt-10 text-center text-[0.75rem] text-gray-600">
            <div className="border-t border-gray-400 pt-1"><T>Issued by (signature)</T></div>
            <div className="border-t border-gray-400 pt-1"><T>Received by (signature)</T></div>
          </div>
        </div>
        <div className="px-5 py-4 border-t border-gray-100 flex gap-3 no-print">
          <button onClick={onClose} className="btn-outline flex-1 justify-center"><T>Close</T></button>
          <button onClick={() => window.print()} className="btn-maroon flex-1 justify-center"><Printer size={16} className="mr-1" /><T>Print</T></button>
        </div>
      </div>
    </div>
  )
}

/** Close pieces on a slip: back Good / Damaged (to their own shelf or another, marked Used), or Kept
 *  by the poojari — it leaves stock with the reason (never gold / silver). */
export function ReturnDialog({ slip, locations, onClose, onDone }) {
  const open = slip.lines.filter((l) => !l.returned_at)
  const [rows, setRows] = useState(() => Object.fromEntries(open.map((l) => [l.id, { tick: true, condition: 'Good', note: '', weight: '', kept: '' }])))
  const [locationId, setLocationId] = useState('')
  const [member, setMember] = useState('')       // another weight: the ONE member who approves it (2026-12-10)
  const [saving, setSaving] = useState(false)
  const busy = useRef(false)                    // one click saves once
  const [err, setErr] = useState('')
  const set = (id, patch) => setRows((r) => ({ ...r, [id]: { ...r[id], ...patch } }))
  const ticked = open.filter((l) => rows[l.id]?.tick)
  const reweighed = ticked.some((l) => l.weight_g != null && rows[l.id].weight !== '' && Math.abs(Number(rows[l.id].weight) - l.weight_g) > 0.01)
  // "Previous location" — named when every item came from the same place (client, 2026-11-27)
  const froms = [...new Set(open.map((l) => l.from_location || ''))]
  const prevLabel = froms.length === 1 && froms[0] ? `${tr('Previous location')} (${tr(froms[0])})` : tr('Previous location')

  async function save(e) {
    e.preventDefault()
    if (busy.current) return
    if (!ticked.length) { setErr(tr('Tick the items that came back.')); return }
    // gold / silver come back on the scale (2026-11-15)
    const unweighed = ticked.find((l) => l.weight_g != null && !(Number(rows[l.id].weight) > 0))
    if (unweighed) { setErr(`${unweighed.tag_id}: ${tr('weigh it and enter the weight (g).')}`); return }
    // a bundle's pieces: some kept by the poojari, the rest back (2026-11-27) — a whole number
    const notWhole = ticked.find((l) => rows[l.id].condition !== 'Kept' && l.pieces > 1 && rows[l.id].kept !== '' && !Number.isInteger(Number(rows[l.id].kept)))
    if (notWhole) { setErr(`${notWhole.tag_id}: ${tr('Enter a whole number of pieces.')}`); return }
    const keptOf = (l) => (rows[l.id].condition !== 'Kept' && l.pieces > 1 ? Number(rows[l.id].kept) || 0 : 0)
    const badKept = ticked.find((l) => keptOf(l) < 0 || keptOf(l) >= l.pieces)
    if (badKept) { setErr(`${badKept.tag_id}: ${tr('choose Kept by poojari when every item was kept.')}`); return }
    const noWhy = ticked.find((l) => (rows[l.id].condition === 'Kept' || keptOf(l) > 0) && rows[l.id].note.trim().length < 3)
    if (noWhy) { setErr(`${noWhy.tag_id}: ${tr('write why the poojari kept it.')}`); return }
    if (reweighed && !member) { setErr(tr('Another weight goes for approval — choose the committee member who will approve it.')); return }
    busy.current = true; setSaving(true); setErr('')
    try {
      const s = await StoresAPI.returnIssue(slip.id, { location_id: locationId ? Number(locationId) : null,
        committee_member_id: reweighed ? Number(member) : null,
        lines: ticked.map((l) => ({ line_id: l.id, condition: rows[l.id].condition, note: rows[l.id].note.trim() || null,
          weight_g: l.weight_g != null ? Number(rows[l.id].weight) : null, kept: keptOf(l) || null })) })
      const kept = ticked.filter((l) => rows[l.id].condition === 'Kept').length
      toast(`${s.code}: ${ticked.length - kept} ${tr('item(s) returned')}${kept ? ` · ${kept} ${tr('kept by the poojari')}` : ''}${s.out ? ` · ${s.out} ${tr('still out')}` : ''}`)
      changed(); onDone?.(s)
    } catch (ex) { setErr(errText(ex, 'Could not record the return.')) }
    finally { busy.current = false; setSaving(false) }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/40" onClick={() => !saving && onClose()} />
      <form onSubmit={save} className="relative bg-white rounded-xl shadow-2xl w-full max-w-2xl max-h-[90vh] flex flex-col">
        <div className="px-5 py-4 border-b border-gray-100 flex items-start justify-between gap-3"><div><h3 className="font-serif text-lg font-bold text-maroon-800"><T>Return items</T> — {slip.code}</h3>
          <div className="text-[0.75rem] text-gray-500">{staffName(slip.issued_to)} · {tr(slip.purpose)}{slip.return_by ? ` · ${tr('Return by')} ${fmtDate(slip.return_by)}` : ''}</div></div>
          <button type="button" disabled={saving} onClick={onClose} className="text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={20} /></button></div>
        <div className="px-5 py-4 overflow-y-auto space-y-2">
          {open.map((l) => (
            <div key={l.id} className={`grid grid-cols-12 gap-2 items-center rounded-lg border p-2 ${rows[l.id].tick ? 'border-gray-200' : 'border-gray-100 opacity-60'}`}>
              <label className="col-span-12 sm:col-span-5 flex items-center gap-2 text-[0.8125rem]">
                <input type="checkbox" checked={rows[l.id].tick} onChange={(e) => set(l.id, { tick: e.target.checked })} className="accent-maroon-700 w-4 h-4" />
                <span className="font-mono font-semibold text-maroon-700 whitespace-nowrap">{l.tag_id}</span>
                <span className="min-w-0 break-words">{tr(l.description || l.item_name)}{itemsText(l)}{l.weight_g != null ? ` · ${qty(l.weight_g)} ${gramUnit()}` : ''}</span>
              </label>
              <div className="col-span-5 sm:col-span-3">
                <Select className="input !py-1.5" value={rows[l.id].condition} onChange={(e) => set(l.id, { condition: e.target.value })} aria-label={tr('Condition')}>
                  <option value="Good">{tr('Back — good')}</option><option value="Damaged">{tr('Back — damaged')}</option>
                  {l.weight_g == null && <option value="Kept">{tr('Kept by poojari')}</option>}
                </Select></div>
              <input className="input !py-1.5 col-span-7 sm:col-span-4" maxLength={200} required={rows[l.id].condition === 'Kept' || Number(rows[l.id].kept) > 0} value={rows[l.id].note} onChange={(e) => set(l.id, { note: e.target.value })}
                placeholder={rows[l.id].condition === 'Kept' || Number(rows[l.id].kept) > 0 ? tr('Why kept * (e.g. pancha after abhishekam)') : tr('Note')} />
              {l.pieces > 1 && rows[l.id].condition !== 'Kept' && (
                <div className="col-span-12 sm:col-span-7 sm:col-start-6 flex items-center gap-2 text-[0.75rem]">
                  <span className="text-gray-600 whitespace-nowrap">{tr('Kept by poojari')}:</span>
                  <input type="number" min="0" max={l.pieces - 1} step="1" className="input !py-1 w-20" value={rows[l.id].kept} onChange={(e) => set(l.id, { kept: e.target.value })} placeholder="0" />
                  <span className="text-gray-500 whitespace-nowrap">{tr('of')} {l.pieces} — {tr('the rest come back')}</span>
                </div>)}
              {l.weight_g != null && (
                <div className="col-span-12 sm:col-span-7 sm:col-start-6 flex flex-wrap items-center gap-x-2 gap-y-1 text-[0.75rem]">
                  <span className="text-gray-600 whitespace-nowrap">{tr('Weight now (g) *')}</span>
                  {/* a usable width — the box was squeezed to ~30 px (QA 2026-12-13, 5-19) */}
                  <input type="number" min="0.001" step="0.001" required className="input !py-1.5 !w-28 shrink-0" aria-label={tr('Weight now (g) *')} value={rows[l.id].weight} onChange={(e) => set(l.id, { weight: e.target.value })} />
                  <span className="text-gray-500 whitespace-nowrap">{tr('was')} {qty(l.weight_g)} {gramUnit()}</span>
                  {rows[l.id].weight !== '' && Math.abs(Number(rows[l.id].weight) - l.weight_g) > 0.01 && <span className="text-amber-700 font-semibold whitespace-nowrap">⚠ {tr('to committee')}</span>}
                </div>)}
              <div className="col-span-12 text-[0.6875rem] text-gray-500 pl-6">{rows[l.id].condition === 'Kept' ? tr('Leaves the stock — kept in its history.')
                : l.tag_id.includes('/') ? `${tr('Back into bundle')} ${l.tag_id.split('/')[0]}` : `${tr('Back to')}: ${tr(l.from_location || '—')}`}</div>
            </div>))}
          <div className="pt-2"><label className="label"><T>Put back in</T></label>
            <Select className="input" value={locationId} onChange={(e) => setLocationId(e.target.value)}>
              <option value="">{prevLabel}</option>
              {locations.map((l) => <option key={l.id} value={l.id}>{tr(l.name)}</option>)}
            </Select></div>
          {reweighed && <CommitteeMemberSelect value={member} onChange={setMember} />}
          {ticked.some((l) => rows[l.id].condition === 'Damaged') && (
            <div className="text-[0.75rem] text-amber-800 bg-amber-50 rounded-lg px-3 py-2"><T>Damaged items come back In Store with a note in their history. Write them off from the Stock Register if they cannot be used.</T></div>)}
        </div>
        {/* one main button (form rules, 2026-12-09): no Cancel — the X and a click outside close it */}
        <div className="px-5 py-4 border-t border-gray-100">
          {err && <div className="text-[0.75rem] text-red-600 mb-2">{err}</div>}
          {!err && !ticked.length && <div className="text-[0.6875rem] text-gray-400 text-right mb-2"><T>Tick the items that came back.</T></div>}
          <button disabled={saving || !ticked.length} className="btn-maroon w-full justify-center disabled:opacity-60"><Undo2 size={15} className="mr-1" />{saving ? tr('Saving…') : `${tr('Return')} ${ticked.length} ${tr('item(s)')}`}</button>
        </div>
      </form>
    </div>
  )
}

export function SlipStatus({ s }) {
  if (s.overdue) return <Pill tone="red">{tr('Overdue')}</Pill>
  // closed with every piece kept by the poojari: nothing came back, so not "Returned" (2026-12-09)
  if (s.status === 'Returned' && s.lines?.length && s.lines.every((l) => l.condition === 'Kept')) return <Pill tone="amber">{tr('Kept by poojari')}</Pill>
  return <Pill tone={s.status === 'Returned' ? 'green' : s.status === 'Open' ? 'maroon' : 'amber'}>{tr(s.status)}</Pill>
}
