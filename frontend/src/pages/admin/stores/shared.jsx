import React, { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useAuth } from '../../../auth/AuthContext.jsx'
import { visibleTabs } from '../../../lib/storesMenu.js'
import { canAccessKey } from '../../../auth/access.js'
import { X, Plus, Trash2, Printer, Tag } from 'lucide-react'
import { StoresAPI, getErrorMessage } from '../../../api/client.js'
import { Pill, inr, fmtDate } from '../../../components/admin/ui.jsx'
import { Select, NumberField, DateField } from '../../../components/common/Field.jsx'
import { toast } from '../../../components/common/Dialog.jsx'
import ResetButton from '../../../components/common/ResetButton.jsx'
import TabBar from '../../../components/common/TabBar.jsx'
import { T, tr, trLocal, personName, getLang, useLang, gramUnit, staffName } from '../../../i18n/LanguageContext.jsx'
export { staffName }

// Awaiting Placement: tagged (ID + sticker) but not yet put on a shelf — Place makes it In Store
export const AWAITING = 'Awaiting Placement'
// Issued: lent out on an issue slip (still stock). Missing: not found at a stock check.
export const ISSUED = 'Issued'
export const MISSING = 'Missing'
// Kept by Poojari: taken out on an issue slip and kept by the poojari / performer — out of stock (2026-11-15)
export const KEPT = 'Kept by Poojari'
// Write-off Requested: a damaged piece waiting for the Committee (cannot be issued / sold meanwhile)
export const WRITEOFF_REQ = 'Write-off Requested'
export const STATUS_TONE = { [AWAITING]: 'orange', 'In Store': 'green', [ISSUED]: 'maroon', 'In Auction': 'amber', 'In Open Sale': 'violet',
  [MISSING]: 'red', Sold: 'blue', 'Written Off': 'gray', [KEPT]: 'gray', [WRITEOFF_REQ]: 'amber', 'Used Up': 'gray', Merged: 'gray' }
// Used Up: a bundle whose every piece has gone out for good (2026-11-27)
export const STATUSES = [AWAITING, 'In Store', ISSUED, 'In Auction', 'In Open Sale', MISSING, 'Sold', 'Written Off', KEPT, WRITEOFF_REQ, 'Used Up']

// Where a piece (or a consumables receipt) came from. A counter donation shows its Donation ID
// and receipt no. ("DON-0002797 · RCPT-2797"); hundi / manual pieces keep their own code.
// The Item Tracker link for a piece. IDs can hold a "/" (a part split off a bundle: PAN-00051/2),
// so the ID is encoded — unencoded, the link matched no screen and fell back to the home page (2026-12-07).
export const itemPath = (tag) => `/admin/stores/item/${encodeURIComponent(tag)}`

export const sourceRef = (r, ref = r?.source_ref) =>
  (r?.donation_code && r.donation_code !== ref ? `${r.donation_code} · ${ref || '—'}` : ref || '—')

// A piece's donor — old pieces bought / counted by the temple were tagged with "Manual — <source>" as their
// donor; that is no donor (QA 2026-12-13, 5-13)
export const realDonor = (i) => (i?.donor_name && !/^Manual — /.test(i.donor_name) ? i.donor_name : null)

// The Source word of a piece, as the register's Source filter says it: Donated / Purchased / Opening stock
// (CLAUDE.md item 8) — Hundi for hundi valuables. manualSource: the purchased-item entry's own source text.
export function sourceWord(i, manualSource) {
  const k = i?.came_from?.kind
  if (k) return k === 'Bought' ? 'Purchased' : k === 'Donated' ? 'Donated' : k === 'Hundi' ? 'Hundi' : 'Opening stock'
  if (i?.source_type === 'Donation') return 'Donated'
  if (i?.source_type === 'Hundi') return 'Hundi'
  const src = manualSource || i?.source || (i?.donor_name || '').replace(/^Manual — /, '')
  return src === 'Temple purchase' ? 'Purchased' : 'Opening stock'
}

// "Purchased · QA5 Shop · Bill QA5-B1" / "Opening stock · MSE-0025" — the Source line of a manual piece
export function manualSourceText(i, manualSource) {
  const c = i?.came_from || {}
  const word = sourceWord(i, manualSource)
  if (word === 'Purchased') return [tr('Purchased'), c.who || i?.shop_name, (c.bill || i?.bill_no) && `${tr('Bill')} ${c.bill || i.bill_no}`].filter(Boolean).join(' · ')
  return [tr(word), c.ref || i?.source_ref].filter(Boolean).join(' · ')
}

// Consumables received by source. The balance stays one per item; this only says where the
// stock came from: "Donated 200 · Purchased 55 (₹3,000) · Opening & other 30" (zero parts left out).
export const sourceSplit = (donated, purchased, other, amount) => [
  donated ? `${tr('Donated')} ${num3(donated)}` : '',
  purchased ? `${tr('Purchased')} ${num3(purchased)}${amount ? ` (${inr(amount)})` : ''}` : '',
  other ? `${tr('Opening stock')} ${num3(other)}` : '',      // was "Opening & other" (2026-12-10)
].filter(Boolean).join(' · ')
const num3 = (n) => Number(n).toLocaleString('en-IN', { maximumFractionDigits: 3 })

// Deity-Used Items: worn / used by the deity (alankaram, festival) — offered first at auction.
export const DeityBadge = ({ item }) => (item?.deity_used
  ? <span title={item.deity_used_note ? `${tr('Used for')} ${tr(item.deity_used_note)}` : ''} className="inline-flex items-center px-2 py-0.5 rounded-full text-[0.625rem] max-sm:text-[0.75rem] font-semibold bg-amber-100 text-amber-800 border border-amber-300 whitespace-nowrap">{tr('Used for deity')}</span>
  : null)

// Tagging, moving, recording use: Store Manager and Administrator. Counter Staff, Committee and Accountant
// only view stock (client, 2026-11-27); the Committee verifies manual entries.
export const canWriteStores = (user) => ['Admin', 'Administrator', 'Store Manager'].includes(user?.role)
export const isAdminUser = (user) => ['Admin', 'Administrator'].includes(user?.role)
// Print a lost sticker again (same ID): store work — not the counter (client, 2026-11-27)
export const canPrintStickers = (user) => user?.role !== 'Counter Staff'
export const isStoresOfficer = (user) => user?.role === 'Store Manager'
// Cancel a consumable use, change the consumables start date: Administrator or Store Manager
export const canManageStores = (user) => isAdminUser(user) || isStoresOfficer(user)
// Open Sale: the Committee alone fixes the price; Counter Staff / Administrator sell (money).
export const isCommitteeUser = (user) => user?.role === 'Committee'
export const canSellOrDamage = (user) => ['Admin', 'Administrator', 'Counter Staff'].includes(user?.role)
// Ask to write a damaged piece off: Store Manager + Administrator; a Committee member approves (2026-11-15)
export const canDamageStock = (user) => canManageStores(user)
// Issue & Return: custody of the store — Store Manager and Administrator only
export const canIssueStock = (user) => canManageStores(user)
// Missing Items: mark found / report lost — Store Manager, Administrator;
// approve or reject a lost write-off — Committee and Administrator (never who reported it)
export const canFollowMissing = (user) => ['Admin', 'Administrator', 'Store Manager'].includes(user?.role)
export const canDecideLost = (user) => isAdminUser(user) || user?.role === 'Committee'
// Receive at store: the Store Manager (or Admin) counts a counter receipt in; the Committee
// (or Admin) closes a shortage — never whoever counted it
export const canReceiveStock = (user) => canManageStores(user)
export const canCloseShortage = (user) => isAdminUser(user) || user?.role === 'Committee'
// Place an Awaiting Placement piece in a location: Store Manager, Administrator
export const canPlaceStock = (user) => ['Admin', 'Administrator', 'Store Manager'].includes(user?.role)
// Purchase requests: the Store Manager (or Admin) raises / marks received; the Committee (or
// Admin) approves — never whoever raised it. Festival kits: Store Manager + Admin.
export const canApprovePurchase = (user) => isAdminUser(user) || user?.role === 'Committee'

const errText = (ex, fallback) => tr(getErrorMessage(ex, fallback)).replace(/^Value error, /, '')


const place = (s) => tr(s || '—')
// Text the staff typed: its Telugu only when it is a known phrase, else exactly as typed (QA 2026-12-13, 5-18)
const asTyped = (s) => trLocal(s) || s
// Who a piece came from: a donor's name, or (a purchased / opening-stock piece) the Source word — old pieces say
// "Manual — Temple purchase" (QA 2026-12-13, 5-13)
const fromWho = (w) => (/^Manual — /.test(w) ? tr(w === 'Manual — Temple purchase' ? 'Purchased' : 'Opening stock')
  : ['Purchased', 'Opening stock', '—'].includes(w) ? tr(w) : staffName(w))
// "Taken from MSE-0018: 1.5 Kg, best before 15 Dec 2026; MSE-0019: 1 Kg" — the fixed words in Telugu,
// codes and figures unchanged (QA 2026-12-13, 6-12)
export function batchText(text) {
  if (!text || getLang() !== 'te') return text
  return String(text).replace(/^Taken from /, `${tr('Taken from')} `)
    .replace(/(\d[\d.,]*) ([A-Za-z][A-Za-z ()]*?)(?=,|;|$)/g, (w, n, u) => `${n} ${tr(u)}`)
    .replace(/, best before (\d{2}) ([A-Za-z]{3}) (\d{4})/g, (w, d, mon, y) => `, ${tr('best before')} ${d} ${tr(mon)} ${y}`)
}

// Why pieces left / came back into a bundle (the backend's own words; codes and names stay)
function bundleWhy(s) {
  let m
  if (s === 'write-off asked') return tr('Write-off asked')
  if (s === 'Open Sale') return tr('Open Sale')
  if ((m = s.match(/^write-off rejected — (\S+)$/))) return `${tr('Write-off rejected')} — ${m[1]}`
  if ((m = s.match(/^found — (\S+)$/))) return `${tr('Found')} — ${m[1]}`
  if ((m = s.match(/^(?:auction|Open Sale) (\S+)$/))) return `${tr(s.startsWith('auction') ? 'Auction' : 'Open Sale')} ${m[1]}`
  if ((m = s.match(/^unsold in (\S+)$/))) return `${tr('Unsold')} — ${m[1]}`
  if ((m = s.match(/^(.+) did not pay in (\S+)$/))) return `${staffName(m[1])} — ${tr('Did not pay')} — ${m[2]}`
  if ((m = s.match(/^not found at stock check (\S+)$/))) return `${tr('Not found at stock check')} — ${m[1]}`
  // a return merged back: "ISS-0013 · Damaged on return · <note typed by staff>"
  if ((m = s.match(/^(ISS-\d+) · (Good|Damaged on return)( · .*)?$/))) return `${m[1]} · ${tr(m[2])}${m[3] || ''}`
  return null
}

/** Telugu for the sentences the backend writes into an item's history and the
 *  consumables ledger ("price ₹20 set by the committee; stays at Store Room").
 *  Free text staff typed (a write-off reason) is shown as written. */
export function storeDetail(text) {
  if (!text || getLang() !== 'te') return text
  const s = String(text)
  let m
  const why = bundleWhy(s)
  if (why) return why
  // A bundle (2026-11-27): "Bundle of 8 — From RCPT-12 (Ravi K) — placed in Shelf A"
  if ((m = s.match(/^Bundle of (\d+) — (.+)$/))) return `${tr('Bundle of')} ${m[1]} — ${storeDetail(m[2])}`
  if ((m = s.match(/^(\d+) of (\d+) → (\S+) — (.+)$/))) return `${m[1]} / ${m[2]} → ${m[3]} — ${storeDetail(m[4])}`
  if ((m = s.match(/^(\d+) piece\(s\) from (\S+) — (.+)$/))) return `${m[1]} ${tr('pieces')} · ${m[2]} — ${storeDetail(m[3])}`
  if ((m = s.match(/^(\d+) back from (\S+) — (.+)$/))) return `${m[1]} ${tr('pieces')} · ${m[2]} — ${storeDetail(m[3])}`
  if ((m = s.match(/^into (\S+)$/))) return `${tr('Back into bundle')} ${m[1]}`
  if ((m = s.match(/^issue (\S+)$/))) return `${tr('Issue')} ${m[1]}`
  if ((m = s.match(/^kept — (\S+)$/))) return `${tr('Kept by poojari')} — ${m[1]}`
  // Gold / silver value: tagged at another value, or a piece corrected later
  if ((m = s.match(/^(₹\S+) instead of (₹\S+) \(receipt value\) — (.*)$/))) return `${m[1]} (${tr('receipt value')} ${m[2]}) — ${m[3]}`
  if (/^(Description|Size \/ colour|Weight|Purity|Value) .* → /.test(s)) {
    const cut = s.lastIndexOf(' — ')
    const parts = (cut > 0 ? s.slice(0, cut) : s).split(' · ').map((x) => x.replace(/^(Description|Size \/ colour|Weight|Purity|Value) /, (w, k) => `${tr(k)} `))
    return parts.join(' · ') + (cut > 0 ? ` — ${s.slice(cut + 3)}` : '')   // the reason: as the staff typed it (5-18)
  }
  if ((m = s.match(/^(\S+) on (\d{4}-\d{2}-\d{2}) — base (.+)$/))) return `${m[1]} · ${fmtDate(m[2])} · ${tr('Base price')} ${m[3]}`
  if ((m = s.match(/^to (.+) for (\S+) in (\S+) \(approved\)$/))) return `${tr('Buyer')}: ${staffName(m[1])} · ${m[2]} · ${m[3]} (${tr('Approved')})`
  if ((m = s.match(/^to (.+) for (\S+) — (\S+), (\w+)$/))) return `${tr('Buyer')}: ${staffName(m[1])} · ${m[2]} — ${m[3]}, ${tr(m[4])}`
  if ((m = s.match(/^in (\S+), back to (.+) \(approved\)$/))) return `${m[1]} · ${tr('Back to store')}: ${place(m[2])} (${tr('Approved')})`
  if ((m = s.match(/^price (\S+) set by the committee; stays at (.+)$/))) return `${tr('Price')} ${m[1]} — ${tr('fixed by the committee')}; ${tr('Location')}: ${place(m[2])}`
  if ((m = s.match(/^(\S+) → (\S+) \(committee\)$/))) return `${m[1]} → ${m[2]} (${tr('Committee')})`
  if ((m = s.match(/^taken off Open Sale by the committee; at (.+)$/))) return `${tr('Taken off Open Sale by the committee')}; ${tr('Location')}: ${place(m[1])}`
  if ((m = s.match(/^From (\S+) \((.+)\) — placed in (.+)$/))) return `${m[1]} (${fromWho(m[2])}) — ${tr('Placed in')}: ${place(m[3])}`
  // Tagged without a location, then placed: "From RCPT-12 (Ravi K)" · "in Rack 2 · top shelf"
  if ((m = s.match(/^From (\S+) \((.+)\)$/))) return `${m[1]} (${fromWho(m[2])})`
  if ((m = s.match(/^in ([^·]+?)( · .*)?$/)) && !/^in \S+-\d/.test(s)) return `${tr('Placed in')}: ${place(m[1])}${m[2] || ''}`
  // Issue & Return, Missing Items
  if ((m = s.match(/^to (.+) for (.+?)( · [\d.]+ g)? — (ISS-\d+), return by (\d{4}-\d{2}-\d{2})$/)))
    return `${staffName(m[1])} — ${tr(m[2])}${m[3] ? ` ·${m[3].slice(2)} ${gramUnit()}` : ''} · ${m[4]} · ${tr('Return by')} ${fmtDate(m[5])}`
  if ((m = s.match(/^(ISS-\d+) · (Good|Damaged on return)( · .*)? — back to (.+)$/)))
    return `${m[1]} · ${tr(m[2])}${m[3] || ''} — ${tr('Back to store')}: ${place(m[4])}`
  if ((m = s.match(/^(Lost|Damaged) — (.+) \(approved by (.+)\)$/))) return `${tr(m[1])} — ${asTyped(m[2])} (${tr('Approved by')} ${staffName(m[3])})`
  if ((m = s.match(/^Damaged — (.+)$/))) return `${tr('Damaged')} — ${asTyped(m[1])}`
  if ((m = s.match(/^Used for (.+)$/))) return `${tr('Used for')}: ${asTyped(m[1])}`
  if (s === 'Every piece of this bundle has gone out') return tr(s)
  // Kept by the poojari: "ISS-0013 · <issued to> · <note>"
  if ((m = s.match(/^(ISS-\d+) · ([^·]+?)( · .*)?$/)) && !/^(Good|Damaged on return)$/.test(m[2])) return `${m[1]} · ${staffName(m[2])}${m[3] || ''}`
  if ((m = s.match(/^Found at (.+) \((\S+)\)$/))) return `${tr('Found at')}: ${place(m[1])} (${m[2]})`
  if ((m = s.match(/^MISSING at (.+) \((\S+)\) — to be followed up$/))) return `${tr('Missing at')}: ${place(m[1])} (${m[2]}) — ${tr('to be followed up')}`
  if ((m = s.match(/^(.+) — (\S+); back to (.+)$/))) return `${tr(m[1])} — ${m[2]}; ${tr('Back to store')}: ${place(m[3])}`
  // Consumables ledger: "<purpose> — issued to <name> · <notes>" and "<source> — <reason> (verified by <name>)"
  if ((m = s.match(/^(.+) — (.+) \(verified by (.+)\)$/))) return `${tr(m[1])} — ${m[2]} (${tr('Verified by')} ${staffName(m[3])})`
  if ((m = s.match(/^(.+?)(?: — issued to (.+?))?( · .*)?$/)) && (m[2] || trLocal(m[1]) || / · Taken from /.test(s))) return `${asTyped(m[1])}${m[2] ? ` — ${tr('Issued to')}: ${staffName(m[2])}` : ''}${(m[3] || '').replace(/ · (Taken from .*?)(?= · cancelled by |$)/, (w, b) => ` · ${batchText(b)}`)}`
  // Moved: "<from> → <to>"
  if ((m = s.match(/^(.+) → (.+)$/))) return `${place(m[1])} → ${place(m[2])}`
  // Anything else is text the staff typed (a write-off / rejection reason): shown as typed, never spelt
  // out in Telugu letters (QA 2026-12-13, 5-18) — a known phrase still gets its Telugu
  return asTyped(s)
}
const qty =(n) => (n == null ? '' : Number(n).toLocaleString('en-IN', { maximumFractionDigits: 3 }))

/** "3 / 5 pieces" or "30 / 50 g" or, for hundi, per counted line. */
export function progressText(p) {
  if (!p) return '—'
  if (p.mode === 'lines') return p.lines.map((l) => `${tr(l.item_name)}: ${l.mode === 'weight' ? `${qty(l.done)} / ${qty(l.needed)} ${gramUnit()}` : l.mode === 'value' ? `${l.pieces} ${tr('pcs')}` : `${qty(l.done)} / ${qty(l.needed)}`}`).join(' · ')
  return p.mode === 'weight' ? `${qty(p.done)} / ${qty(p.needed)} ${gramUnit()}` : `${qty(p.done)} / ${qty(p.needed)}`
}

/** Tagged categories and active locations, loaded once per screen. */
export function useStoresMeta() {
  const [categories, setCategories] = useState([])
  const [locations, setLocations] = useState([])
  useEffect(() => {
    StoresAPI.categories().then((r) => setCategories(r.items || [])).catch(() => setCategories([]))
    StoresAPI.locations().then((r) => setLocations(r.items || [])).catch(() => setLocations([]))
  }, [])
  const activeLocations = useMemo(() => locations.filter((l) => l.active), [locations])
  return { categories, locations, activeLocations }
}

// ── Bundle badge (2026-11-27): one tag for several pieces ──
// Bundle wording (2026-12-12): "Bundle of 10" while all are on the tag, "Bundle of 10 · 4 left" after some went
// (the old "Bundle · 0 of 10 in store" read as if pieces were lost); a part taken out of a bundle says so
export function BundleBadge({ item }) {
  if (!item) return null
  const cls = 'inline-flex items-center px-2 py-0.5 rounded-full text-[0.625rem] max-sm:text-[0.75rem] font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200 whitespace-nowrap'
  if (item.bundle) {
    const all = item.pieces === item.tagged_pieces
    return <span title={tr('One tag for several pieces')} className={cls}>
      {tr('Bundle of')} {item.tagged_pieces}{all ? '' : ` · ${item.pieces} ${tr('left')}`}</span>
  }
  if (item.bundle_id && item.pieces > 1) return <span title={tr('Taken out of a bundle')} className={cls}>{item.pieces} {tr('pieces')} · {tr('from a bundle')}</span>
  return null
}

// ── How many pieces of a bundle (2026-11-27): "How many? [ 3 ] of 8" — a single piece shows nothing ──
export const bundleLeft = (item) => (item?.bundle ? item.pieces : null)
export function HowMany({ item, value, onChange }) {
  if (!item?.bundle) return null
  return (
    <span className="inline-flex items-center gap-1 text-[0.75rem] text-indigo-800">
      {tr('How many?')}
      <input type="number" min="1" max={item.pieces} step="1" value={value} onChange={(e) => onChange(e.target.value)}
        aria-label={tr('How many?')} className="w-14 rounded border border-indigo-300 px-1.5 py-0.5 text-[0.78rem] bg-white" />
      {tr('of')} {item.pieces}
    </span>
  )
}
export const piecesText = (l) => (l?.pieces > 1 ? ` · ${l.pieces} ${tr('pieces')}` : '')
// Issue & Return says "items" (client, 2026-11-27): " · 3 items" for part of a bundle
export const itemsText = (l) => (l?.pieces > 1 ? ` · ${l.pieces} ${tr('items')}` : '')

// ── Sticker sheet (written by hand for now; prints on A4) ───────────────────
export function StickerSheet({ items, title, onClose, manualSource }) {
  const { lang } = useLang()
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/40 no-print" onClick={onClose} />
      <div className="relative bg-white rounded-xl shadow-2xl w-full max-w-3xl max-h-[90vh] flex flex-col">
        <div className="px-5 py-4 border-b border-gray-100 flex items-center justify-between no-print">
          <div><h3 className="font-serif text-lg font-bold text-maroon-800"><T>Sticker List</T></h3>
            <div className="text-[0.75rem] text-gray-500">{title} · {items.length} {tr('sticker(s)')} · <T>Copy each ID onto its sticker</T></div></div>
          <button onClick={onClose} className="text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={18} /></button>
        </div>
        <div className="overflow-y-auto p-5">
          <div id="print-area">
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
              {items.map((i) => (
                <div key={i.tag_id} className="border-2 border-dashed border-gray-400 rounded-lg p-3 text-[0.75rem] leading-snug break-inside-avoid">
                  <div className="font-mono font-bold text-[1.05rem] text-maroon-800">{i.tag_id}</div>
                  {/* a bundle's sticker says how many pieces it was tagged with — the same sticker on every reprint */}
                  {i.tagged_pieces > 1 && <div className="font-bold text-maroon-700">{tr('Bundle')} · {i.tagged_pieces} {tr('pieces')}</div>}
                  <div className="font-semibold text-gray-800">{tr(i.description || i.item_name)}</div>
                  {(i.details || i.weight_g) && <div className="text-gray-600">{[tr(i.details), i.weight_g ? `${qty(i.weight_g)} ${gramUnit()}` : ''].filter(Boolean).join(' · ')}</div>}
                  {realDonor(i) ? <div className="text-gray-700"><T>Donor</T>: <b>{personName({ name: realDonor(i) }, lang)}</b></div>
                    : i.source_type === 'Manual' && <div className="text-gray-700"><T>Source</T>: <b>{tr(sourceWord(i, manualSource))}</b></div>}
                  {i.donation_code && <div className="text-gray-700"><T>Donation</T>: <b className="font-mono">{i.donation_code}</b> ({tr('Receipt')} {i.source_ref})</div>}
                  <div className="text-gray-500">{i.donation_code ? fmtDate(i.received_on) : `${i.source_ref} · ${fmtDate(i.received_on)}`}</div>
                  <div className="text-gray-500">{i.location ? tr(i.location) : i.status === AWAITING ? tr('Awaiting placement') : '—'}</div>
                </div>
              ))}
            </div>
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

// ── Tag Items drawer: one row per piece, IDs are created on save ────────────
// No purity for gold / silver (client, 2026-11-20)
const blankRow = (extra = {}) => ({ description: '', details: '', weight_g: '', est_value: '', location_id: '', category_id: '', ...extra })

/**
 * source: { type: 'Donation' | 'Hundi' | 'Manual', id }
 * onDone(items) is called after pieces are tagged (the drawer then shows their stickers).
 */
export function TagItemsDrawer({ source, onClose, onDone }) {
  const { lang } = useLang()
  const { categories, activeLocations } = useStoresMeta()
  const tagged = useMemo(() => categories.filter((c) => c.tracking === 'Tagged'), [categories])
  const [src, setSrc] = useState(null)
  const [rows, setRows] = useState([])
  const [bulk, setBulk] = useState({ description: '', details: '', est_value: '', location_id: '' })
  const [saving, setSaving] = useState(false)
  const busy = useRef(false)                    // one click saves once
  const [err, setErr] = useState('')
  const [stickers, setStickers] = useState(null)
  const [loadErr, setLoadErr] = useState('')
  // Bundle tags (client, 2026-11-27): one ID for a group of pieces (8 panchas = PAN-00041) instead of one each
  const [bundleMode, setBundleMode] = useState(false)
  // Reset (client, 2026-11-20): bumping `start` rebuilds the rows exactly as when the form opened
  const [start, setStart] = useState(0)
  const resetTags = () => { setBulk({ description: '', details: '', est_value: '', location_id: '' }); setRows([]); setBundleMode(false); setErr(''); setStart((n) => n + 1) }

  const isHundi = source.type === 'Hundi'
  const p = src?.progress
  useEffect(() => {
    StoresAPI.source(source.type, source.id).then((s) => {
      setSrc(s)
      const p = s.progress
      if (isHundi) {
        // One starter row for every counted valuables line that is not fully tagged
        setRows(p.lines.filter((l) => !l.complete).map((l) => {
          const left = l.mode === 'weight' ? Math.max(0, +(l.needed - l.done).toFixed(3)) : 0
          return blankRow({ hundi_line_id: l.line_id, ...(left ? { weight_g: String(left) } : {}) })
        }))
      } else if (p.mode === 'weight') {
        // Gold / silver from the counter: what it is carries over from the receipt, and the piece
        // starts at the weight still to tag (no purity / rate valuation — client, 2026-11-20)
        const left = Math.max(0, +(p.needed - p.done).toFixed(3))
        setRows(p.complete ? [] : [blankRow({ description: s.item_desc || '',
          ...(left ? { weight_g: String(left) } : {}) })])
      } else {
        // cloth, utensils…: the devotee's description and value (÷ pieces) carry over from the receipt
        const left = Math.max(0, Math.round(p.needed - p.done))
        setRows(Array.from({ length: Math.min(left, 200) }, () => blankRow({ description: s.item_desc || '',
          ...(s.piece_value != null ? { est_value: String(s.piece_value) } : {}) })))
      }
    }).catch((ex) => setLoadErr(errText(ex, 'Could not load this source.')))
  }, [source.type, source.id, isHundi, start])

  // Hundi: suggest the tagged category named like the counted item type (Gold → Gold, Silver → Silver)
  useEffect(() => {
    if (!isHundi || !src || !tagged.length) return
    setRows((rs) => rs.map((r) => {
      if (r.category_id) return r
      const line = src.progress.lines.find((l) => l.line_id === r.hundi_line_id)
      const match = tagged.find((c) => c.name.toLowerCase() === (line?.item_type || '').toLowerCase())
      return match ? { ...r, category_id: String(match.id) } : r
    }))
  }, [isHundi, src, tagged])

  // Start every row at the place the goods already are: the hundi custody location or the
  // manual entry's location (staff can still change it per piece)
  useEffect(() => {
    if (!src || !activeLocations.length) return
    const home = src.location_id ? activeLocations.find((l) => l.id === src.location_id)
      : activeLocations.find((l) => l.name.toLowerCase() === (src.store_location || '').trim().toLowerCase())
    if (!home) return
    setBulk((b) => (b.location_id ? b : { ...b, location_id: String(home.id) }))
    setRows((rs) => (rs.some((r) => !r.location_id) ? rs.map((r) => (r.location_id ? r : { ...r, location_id: String(home.id) })) : rs))
  }, [src, activeLocations])

  // The receipt value of a piece (cloth, utensils…: the devotee's value ÷ pieces). Gold / silver
  // pieces get no grams × rate × purity value here any more (client, 2026-11-20) — the server
  // fills a piece's value itself when it is left blank.
  const expectedOf = (r) => (!isHundi && src?.piece_value != null && !src?.weight
    ? src.piece_value * (bundleMode ? Math.max(1, Number(r?.pieces) || 1) : 1) : null)   // a bundle: its pieces' share
  const setRow = (i, patch) => setRows((rs) => rs.map((r, j) => {
    if (j !== i) return r
    const n = { ...r, ...patch }
    if ('est_value' in patch) n.autoValue = patch.autoValue ?? false
    else if (('weight_g' in patch || 'pieces' in patch) && r.autoValue !== false) {
      const e = expectedOf(n)
      if (e != null) n.est_value = String(e)
    }
    return n
  }))
  const removeRow = (i) => setRows((rs) => rs.filter((_, j) => j !== i))
  // Rows for the donated / counted pieces cannot be removed — every piece must be tagged; one really
  // missing is reported from the Stock Register ⋯ "Report missing" (client, 2026-11-26; 2026-12-14). Only a piece added here by
  // mistake ("Add piece") can be removed again.
  const addRow = (extra = {}) => setRows((rs) => [...rs, blankRow({ location_id: bulk.location_id, ...extra, added: true })])
  const applyAll = () => setRows((rs) => rs.map((r) => ({
    ...r,
    ...(bulk.description ? { description: bulk.description } : {}),
    ...(bulk.details ? { details: bulk.details } : {}),
    ...(bulk.est_value !== '' ? { est_value: bulk.est_value } : {}),
    ...(bulk.location_id ? { location_id: bulk.location_id } : {}),
  })))

  const lineOf = (r) => src?.progress.lines?.find((l) => l.line_id === r.hundi_line_id)
  const isWeightRow = (r) => (isHundi ? lineOf(r)?.mode === 'weight' || !!tagged.find((c) => String(c.id) === String(r.category_id))?.weight : !!src?.weight)
  const weightAdding = rows.reduce((s, r) => s + Number(r.weight_g || 0), 0)

  const differs = (r) => { const e = expectedOf(r); return e != null && r.est_value !== '' && Math.abs(Number(r.est_value) - e) >= 1 }

  // Bundles: only cloth, utensils… counted in pieces (never gold / silver or hundi), with 2+ pieces left
  const leftCount = src && src.progress?.mode === 'count' ? Math.max(0, Math.round(src.progress.needed - src.progress.done)) : 0
  const canBundle = !isHundi && !!src && !src.weight && src.progress?.mode === 'count' && !src.progress.complete && leftCount > 1
  const bundled = rows.reduce((n, r) => n + (Math.round(Number(r.pieces)) || 0), 0)
  const homeLoc = () => bulk.location_id || rows.find((r) => r.location_id)?.location_id || ''
  const pickMode = (bundle) => {
    if (bundle === bundleMode) return
    setBundleMode(bundle)
    if (bundle) {
      // one bundle with every piece left; the receipt value carries over for the whole bundle
      setRows([blankRow({ description: src.item_desc || '', pieces: String(leftCount), location_id: homeLoc(),
        ...(src.piece_value != null ? { est_value: String(src.piece_value * leftCount) } : {}) })])
    } else setStart((n) => n + 1)           // back to one row per piece
  }
  const addBundle = () => setRows((rs) => [...rs, blankRow({ description: src?.item_desc || '', pieces: String(Math.max(1, leftCount - bundled)),
    location_id: homeLoc(), added: true,
    ...(src?.piece_value != null ? { est_value: String(src.piece_value * Math.max(1, leftCount - bundled)) } : {}) })])

  async function save() {
    if (!rows.length || busy.current) return
    // every field checked here first (form rules, 2026-12-09); the server refuses the same
    // Every piece goes on a shelf when it is tagged (Awaiting Placement removed, 2026-11-15): the server refuses a blank
    if (rows.some((r) => !r.location_id)) { setErr(tr('Choose the store location for every piece.')); return }
    const missing = rows.findIndex((r) => (isHundi && !r.category_id) || (isWeightRow(r) && !(Number(r.weight_g) > 0)))
    if (missing >= 0) {
      setErr(`${tr('Row')} ${missing + 1}: ${tr('fill in the category and weight (g) where asked.')}`)
      return
    }
    if (!isHundi && src?.weight && p && weightAdding > p.needed - p.done + 0.01) {
      setErr(`${tr('These pieces')}: ${qty(weightAdding)} g · ${tr('left to tag')}: ${qty(p.needed - p.done)} g`); return
    }
    if (bundleMode) {
      const bad = rows.findIndex((r) => !(Number(r.pieces) >= 1) || !Number.isInteger(Number(r.pieces)))
      if (bad >= 0) { setErr(`${tr('Bundle')} ${bad + 1}: ${tr('enter how many pieces are in it.')}`); return }
      if (bundled > leftCount) { setErr(`${tr('Only')} ${leftCount} ${tr('piece(s) are left to tag — the bundles have')} ${bundled}.`); return }
    }
    const noReason = rows.findIndex((r) => differs(r) && !(r.value_note || '').trim())
    if (noReason >= 0) {
      setErr(`${tr('Row')} ${noReason + 1}: ${tr('the value differs from the receipt value — write why, or use the receipt value.')}`)
      return
    }
    busy.current = true; setSaving(true); setErr('')
    try {
      const res = await StoresAPI.tag({
        source_type: source.type, source_id: source.id,
        rows: rows.map((r) => ({
          category_id: r.category_id ? Number(r.category_id) : null, hundi_line_id: r.hundi_line_id || null,
          description: r.description || null, details: r.details || null,
          weight_g: r.weight_g !== '' ? Number(r.weight_g) : null,
          est_value: r.est_value !== '' ? Number(r.est_value) : null, location_id: r.location_id ? Number(r.location_id) : null,
          value_note: differs(r) ? (r.value_note || '').trim() : null,
          pieces: bundleMode ? Math.max(1, Math.round(Number(r.pieces) || 1)) : 1,
        })),
      })
      const tagged = res.items.reduce((n, i) => n + (i.tagged_pieces || 1), 0)
      toast(`${tagged} ${tr('piece(s) tagged')}: ${res.items[0].tag_id}${res.items.length > 1 ? ` … ${res.items[res.items.length - 1].tag_id}` : ''}`)
      window.dispatchEvent(new Event('stores:changed'))   // sidebar badge
      setStickers(res.items)
      onDone?.(res.items)
    } catch (ex) {
      setErr(errText(ex, 'Could not tag these pieces.'))
    } finally { busy.current = false; setSaving(false) }
  }

  if (stickers) return <StickerSheet items={stickers} title={src ? sourceRef(src) : ''} onClose={onClose} manualSource={src?.source} />

  // Closing without tagging everything: say where the pieces wait, so nothing is forgotten
  const close = () => {
    if (src && p && !p.complete) {
      const left = p.mode === 'lines' ? progressText(p) : p.mode === 'weight' ? `${qty(p.needed - p.done)} ${gramUnit()}` : `${Math.round(p.needed - p.done)} ${tr('piece(s)')}`
      toast(`${sourceRef(src)}: ${left} ${tr('waiting in Stores → Donation Items')}`, 'info')
      window.dispatchEvent(new Event('stores:changed'))
    }
    onClose()
  }
  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="absolute inset-0 bg-black/30" onClick={() => !saving && close()} />
      <div className="relative w-full max-w-3xl bg-white h-full overflow-y-auto shadow-2xl flex flex-col">
        <div className="px-6 py-5 border-b border-gray-100 flex items-start justify-between">
          <div><h3 className="font-serif text-xl font-bold text-maroon-800"><T>Tag Items</T></h3>
            <p className="text-[0.8125rem] text-gray-500 mt-0.5">{bundleMode
              ? <T>Each bundle gets one ID. Write the ID on one sticker, tie it to the bundle and keep it at the location chosen.</T>
              : <><T>Each piece gets its own ID. Write the ID on a sticker and keep the piece at the location chosen.</T></>}</p></div>
          <button onClick={close} disabled={saving} className="text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={20} /></button>
        </div>
        {loadErr && <div className="m-6 text-red-700 bg-red-50 border border-red-100 rounded-lg px-4 py-3 text-sm">{loadErr}</div>}
        {src && (
          <div className="px-6 py-5 space-y-5 flex-1">
            <div className="flex flex-wrap items-center justify-between gap-2 bg-gray-50 rounded-lg px-4 py-3 text-[0.8125rem]">
              <div><b>{src.source_type === 'Manual' && !realDonor(src) ? manualSourceText(src) : personName({ name: realDonor(src) }, lang)}</b>{src.donor_mobile ? ` · ${src.donor_mobile}` : ''} · {tr(src.item_name)}
                {src.quantity != null && <> · <b>{qty(src.quantity)} {tr(src.unit || '')}</b></>} · <span className="font-mono">{sourceRef(src)}</span>
                {src.rate_per_g == null && src.piece_value != null && <div className="text-[0.6875rem] text-gray-500 mt-0.5">{tr('Value per piece')} = {inr(src.piece_value)} ({src.source_type === 'Manual'
                  ? <>{tr('bill amount')} {inr(src.bill_amount)}</>   /* a bought item: the shop bill ÷ quantity (QA 2026-12-13, 5-5) */
                  : <>{tr('value stated by the devotee')} {inr(src.est_value)}</>} ÷ {qty(src.quantity)})</div>}</div>
              <Pill tone={p.complete ? 'green' : 'amber'}>{p.complete ? tr('All tagged') : `${tr('Tagged')} ${progressText(p)}`}</Pill>
            </div>
            {p.receive && p.receive.state !== 'Received' && (
              <div className="text-[0.75rem] rounded-lg px-3 py-2 bg-red-50 border border-red-100 text-red-700">
                {p.mode === 'lines'
                  ? <>{tr('Short at store')}{p.receive.short_code ? ` · ${p.receive.short_code}` : ''}</>
                  : <>{tr('Counter receipt')}: {qty(p.receive.billed)} · {tr('received at store')}: {qty(p.receive.received)}{p.receive.short_code ? ` · ${p.receive.short_code}` : ''}</>}
                {' '}— {tr('only what the store received can be tagged.')}</div>
            )}
            {!isHundi && src.id_prefix && !p.complete && (
              <div className="text-[0.75rem] text-gray-500"><T>New IDs will start with</T> <span className="font-mono font-semibold text-maroon-700">{src.id_prefix}-</span> <T>and continue the running number.</T></div>
            )}

            {p.complete && (src.items || []).length > 0 && (
              <div className="text-sm text-gray-700"><T>Every piece from this source is already tagged.</T>{' '}
                <button className="text-maroon-700 font-semibold hover:underline" onClick={() => setStickers(src.items)}><T>Show sticker list</T></button></div>
            )}

            {canBundle && (
              <div className="border border-gray-200 rounded-lg p-3">
                <div className="text-[0.8125rem] font-semibold text-gray-700 mb-2"><T>How do you want to tag?</T></div>
                <div className="flex flex-col sm:flex-row gap-2 text-[0.8125rem]">
                  <label className={`flex-1 flex items-start gap-2 rounded-lg border px-3 py-2 cursor-pointer ${!bundleMode ? 'border-maroon-400 bg-maroon-50/40' : 'border-gray-200'}`}>
                    <input type="radio" name="tagmode" checked={!bundleMode} onChange={() => pickMode(false)} className="mt-0.5 accent-maroon-700" />
                    <span><b><T>One tag per piece</T></b><span className="block text-[0.75rem] text-gray-500">{leftCount} {tr('IDs')}, {leftCount} {tr('stickers')}</span></span></label>
                  <label className={`flex-1 flex items-start gap-2 rounded-lg border px-3 py-2 cursor-pointer ${bundleMode ? 'border-maroon-400 bg-maroon-50/40' : 'border-gray-200'}`}>
                    <input type="radio" name="tagmode" checked={bundleMode} onChange={() => pickMode(true)} className="mt-0.5 accent-maroon-700" />
                    <span><b><T>Bundle tags</T></b><span className="block text-[0.75rem] text-gray-500"><T>One ID and one sticker for a group of pieces</T></span></span></label>
                </div>
              </div>
            )}

            {!p.complete && rows.length > 0 && !isHundi && !bundleMode && (
              <div className="grid grid-cols-2 sm:grid-cols-[2fr_1fr_1fr_1.2fr_auto] gap-2 items-end border border-gold-200 bg-cream/50 rounded-lg p-3">
                <div className="col-span-2 sm:col-span-1"><label className="label"><T>Description for all</T></label><input className="input" maxLength={200} value={bulk.description} onChange={(e) => setBulk({ ...bulk, description: e.target.value })} placeholder={tr('e.g. Pancha, silk border')} /></div>
                <div><label className="label"><T>Size / colour</T></label><input className="input" maxLength={120} value={bulk.details} onChange={(e) => setBulk({ ...bulk, details: e.target.value })} /></div>
                <div><label className="label"><T>Value ₹</T></label><NumberField min="0" step="1" value={bulk.est_value} onChange={(e) => setBulk({ ...bulk, est_value: e.target.value })} placeholder={(src.piece_value ?? src.default_value) != null ? String(src.piece_value ?? src.default_value) : ''} /></div>
                <div><label className="label"><T>Location</T></label><Select className="input" value={bulk.location_id} onChange={(e) => setBulk({ ...bulk, location_id: e.target.value })}><option value="">{tr('Select')}</option>{activeLocations.map((l) => <option key={l.id} value={l.id}>{tr(l.name)}</option>)}</Select></div>
                <button type="button" onClick={applyAll} className="btn-outline justify-center !py-2 whitespace-nowrap"><T>Apply to all rows</T></button>
              </div>
            )}

            {isHundi ? p.lines.filter((l) => !l.complete).map((l) => (
              <div key={l.line_id} className="border border-gray-200 rounded-lg">
                <div className="flex items-center justify-between px-3 py-2 bg-gray-50 border-b border-gray-100 text-[0.8125rem]">
                  <span><b>{tr(l.item_name)}</b> · {tr(l.item_type)} · {l.quantity != null ? `${qty(l.quantity)} ${tr(l.unit || '')}` : inr(l.value)}</span>
                  <span className="text-gray-500">{progressText({ mode: 'lines', lines: [l] })}</span>
                </div>
                <div className="p-3 space-y-2">
                  {rows.map((r, i) => r.hundi_line_id === l.line_id && (
                    <TagRow key={i} r={r} i={i} weight={l.mode === 'weight'} categories={tagged} hundi locations={activeLocations} setRow={setRow} removeRow={removeRow} expected={expectedOf(r)} />
                  ))}
                  <button type="button" onClick={() => addRow({ hundi_line_id: l.line_id, category_id: rows.find((x) => x.hundi_line_id === l.line_id)?.category_id || '' })} className="text-[0.78rem] font-semibold text-maroon-700 inline-flex items-center gap-1"><Plus size={13} /><T>Add piece</T></button>
                </div>
              </div>
            )) : !p.complete && (
              <div className="space-y-2">
                {rows.map((r, i) => <TagRow key={i} r={r} i={i} weight={!!src.weight} bundle={bundleMode} locations={activeLocations} setRow={setRow} removeRow={removeRow} defaultValue={src.default_value} expected={expectedOf(r)} />)}
                {bundleMode && (
                  <div className="flex items-center justify-between text-[0.78rem]">
                    <button type="button" onClick={addBundle} disabled={bundled >= leftCount} className="font-semibold text-maroon-700 inline-flex items-center gap-1 disabled:opacity-40"><Plus size={13} /><T>Add another bundle</T></button>
                    <span className={bundled > leftCount ? 'text-red-600 font-semibold' : bundled === leftCount ? 'text-emerald-700 font-semibold' : 'text-gray-500'}>
                      {tr('Bundled')}: {bundled} {tr('of')} {leftCount} {tr('pieces')}{bundled === leftCount ? ' ✔' : ''}</span>
                  </div>
                )}
                {src.weight && (
                  <div className="flex items-center justify-between text-[0.78rem]">
                    <button type="button" onClick={() => addRow()} className="font-semibold text-maroon-700 inline-flex items-center gap-1"><Plus size={13} /><T>Add piece</T></button>
                    <span className={weightAdding > p.needed - p.done + 0.01 ? 'text-red-600 font-semibold' : 'text-gray-500'}>{tr('These pieces')}: {qty(weightAdding)} g · {tr('left to tag')}: {qty(p.needed - p.done)} g</span>
                  </div>
                )}
              </div>
            )}
            {!activeLocations.length && <div className="text-[0.8125rem] text-red-700 bg-red-50 rounded-lg px-3 py-2"><T>No store locations yet. Ask the administrator to add them under Store Locations.</T></div>}
          </div>
        )}
        {/* Reset · Tag later · Tag (form rules, 2026-12-09): no Close / Cancel — the drawer's X closes it;
            "Tag later" stays as the second action (it says where the untagged pieces wait) */}
        {p && !p.complete && (
        <div className="px-6 py-4 border-t border-gray-100 sticky bottom-0 bg-white">
          {err && <div className="text-[0.75rem] text-red-600 mb-2">{err}</div>}
          {!err && !saving && (!rows.length || (bundleMode && bundled > leftCount)) && <div className="text-[0.6875rem] text-gray-400 text-right mb-2">{!rows.length
            ? tr('Add a piece to tag.') : `${tr('Only')} ${leftCount} ${tr('piece(s) are left to tag — the bundles have')} ${bundled}.`}</div>}
          <div className="flex gap-3">
          <ResetButton onReset={resetTags} disabled={saving} className="justify-center !px-3 shrink-0" />
          <button onClick={close} disabled={saving} className="btn-outline flex-1 justify-center disabled:opacity-40"><T>Tag later</T></button>
            <button disabled={saving || !rows.length || (bundleMode && bundled > leftCount)} onClick={save} className="btn-maroon flex-1 justify-center disabled:opacity-60">
              <Tag size={15} className="mr-1" />{saving ? tr('Saving…') : bundleMode
                ? `${tr('Tag')} ${rows.length} ${tr('bundle(s)')} (${bundled} ${tr('pieces')})` : `${tr('Tag')} ${rows.length} ${tr('piece(s)')}`}</button>
          </div>
        </div>
        )}
      </div>
    </div>
  )
}

function TagRow({ r, i, weight, bundle, categories = [], hundi, locations, setRow, removeRow, defaultValue, expected }) {
  const off = expected != null && r.est_value !== '' && Math.abs(Number(r.est_value) - expected) >= 1
  return (
    <div className={`grid grid-cols-2 sm:grid-cols-12 gap-2 items-end border rounded-lg p-2 ${off ? 'border-amber-300 bg-amber-50/40' : 'border-gray-100'}`}>
      {bundle
        ? <div className="col-span-2 sm:col-span-1"><label className="label"><T>Pieces *</T></label>
            <NumberField min="1" step="1" value={r.pieces} onChange={(e) => setRow(i, { pieces: e.target.value })} /></div>
        : <div className="col-span-2 sm:col-span-1 text-[0.75rem] text-gray-400 font-mono pb-2">#{i + 1}</div>}
      {hundi && (
        <div className={`col-span-2 ${weight ? 'sm:col-span-2' : 'sm:col-span-3'}`}><label className="label"><T>Category *</T></label>
          <Select className="input" value={r.category_id} onChange={(e) => setRow(i, { category_id: e.target.value })}>
            <option value="">{tr('Select')}</option>{categories.map((c) => <option key={c.id} value={c.id}>{tr(c.name)} ({c.id_prefix})</option>)}
          </Select></div>
      )}
      <div className={`col-span-2 ${hundi ? 'sm:col-span-2' : 'sm:col-span-3'}`}><label className="label"><T>Description</T></label>
        <input className="input" maxLength={200} value={r.description} onChange={(e) => setRow(i, { description: e.target.value })} /></div>
      {weight ? (<>
        {/* Purity removed (client, 2026-11-20): grams only */}
        <div className={hundi ? 'sm:col-span-2' : 'sm:col-span-3'}><label className="label"><T>Weight g *</T></label><NumberField min="0" step="0.001" value={r.weight_g} onChange={(e) => setRow(i, { weight_g: e.target.value })} /></div>
      </>) : !hundi && (
        <div className="col-span-2 sm:col-span-2"><label className="label"><T>Size / colour</T></label><input className="input" maxLength={120} value={r.details} onChange={(e) => setRow(i, { details: e.target.value })} /></div>
      )}
      {(!weight || expected != null) && <div className={weight || !hundi ? 'sm:col-span-2' : ''}><label className="label">{bundle ? <T>Bundle value ₹</T> : <T>Value ₹</T>}</label><NumberField min="0" step="1" value={r.est_value} onChange={(e) => setRow(i, { est_value: e.target.value })} placeholder={defaultValue != null ? String(defaultValue) : ''} /></div>}
      <div className={`col-span-2 ${hundi || weight ? 'sm:col-span-2' : 'sm:col-span-3'}`}><label className="label"><T>Location *</T></label>
        <Select required className="input" value={r.location_id} onChange={(e) => setRow(i, { location_id: e.target.value })}>
          <option value="">{tr('Select')}</option>{locations.map((l) => <option key={l.id} value={l.id}>{tr(l.name)}</option>)}
        </Select></div>
      {r.added
        ? <button type="button" onClick={() => removeRow(i)} title={tr('Remove row')} aria-label={tr('Remove row')} className="justify-self-end mb-1 w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-red-500 hover:border-red-300"><Trash2 size={14} /></button>
        : <span className="w-8" aria-hidden="true" />}
      {expected != null && (
        <div className="col-span-2 sm:col-span-12 text-[0.75rem] flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="text-gray-500">{tr('Receipt value')}: <b className="text-gray-800">{inr(expected)}</b></span>
          {off && <>
            <span className="text-amber-700 font-semibold">⚠ {tr('Differs from the receipt value')}</span>
            <button type="button" onClick={() => setRow(i, { est_value: String(expected), autoValue: true })} className="text-maroon-700 font-semibold hover:underline">{tr('Use receipt value')}</button>
            <input className="input !py-1 flex-1 min-w-[14rem]" maxLength={200} value={r.value_note || ''} onChange={(e) => setRow(i, { value_note: e.target.value })}
              placeholder={tr('Why is the value different? *')} />
          </>}
        </div>)}
    </div>
  )
}

// ── A donation's items (Donations list → "2 items") ─────────────────────────
/** The pieces tagged from one counter donation: ID, item, location and status, each ID
 *  linked to its history. Read-only; tagging stays in Stores → Donation Items. */
export function DonationItemsDialog({ donation, onClose }) {
  const { lang } = useLang()
  const { user } = useAuth()
  const [src, setSrc] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => {
    StoresAPI.source('Donation', donation.id).then(setSrc)
      .catch((ex) => setErr(tr(getErrorMessage(ex, "Couldn't load — check your connection and retry."))))
  }, [donation.id])
  const ref = sourceRef({ donation_code: donation.donation_code, source_ref: donation.receipt_no })
  const p = src?.progress
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/40" onClick={onClose} />
      <div className="relative bg-white rounded-xl shadow-2xl w-full max-w-3xl max-h-[90vh] flex flex-col">
        <div className="px-5 py-4 border-b border-gray-100 flex items-start justify-between gap-3">
          <div><h3 className="font-serif text-lg font-bold text-maroon-800"><T>Donated items</T> — <span className="font-mono">{ref}</span></h3>
            <div className="text-[0.75rem] text-gray-500">{personName({ name: donation.donor_name, name_te: donation.donor_name_te }, lang)} · {tr(donation.fund)}
              {p && <> · <Pill tone={p.complete ? 'green' : 'amber'}>{p.complete ? tr('All tagged') : `${tr('Tagged')} ${progressText(p)}`}</Pill></>}</div></div>
          <button onClick={onClose} className="text-gray-400 hover:text-maroon-700" aria-label={tr('Close')}><X size={18} /></button>
        </div>
        <div className="overflow-y-auto p-5">
          {err && <div className="text-red-700 bg-red-50 border border-red-100 rounded-lg px-4 py-3 text-sm">{err}</div>}
          {!src && !err && <div className="text-sm text-gray-500"><T>Loading...</T></div>}
          {src && src.items.length === 0 && (
            <div className="text-sm text-gray-600"><T>No pieces are tagged yet.</T>{' '}
              {canAccessKey(user, 'stores/pending') && <Link to="/admin/stores/pending" className="text-maroon-700 font-semibold hover:underline"><T>Donation Items</T></Link>}</div>
          )}
          {src && src.items.length > 0 && (
            <table className="w-full text-sm">
              <thead><tr className="text-left text-[0.6875rem] uppercase tracking-wide text-gray-500 border-b border-gray-100">
                {['ID', 'Item', 'Location', 'Status'].map((h) => <th key={h} className="pb-2 pr-3 font-semibold">{tr(h)}</th>)}</tr></thead>
              <tbody className="divide-y divide-gray-100">
                {src.items.map((i) => (
                  <tr key={i.id}>
                    <td className="py-2.5 pr-3 font-mono text-[0.78rem] whitespace-nowrap"><Link to={itemPath(i.tag_id)} className="text-maroon-700 font-semibold hover:underline">{i.tag_id}</Link></td>
                    <td className="py-2.5 pr-3 text-gray-800">{tr(i.description || i.item_name)}
                      {(i.details || i.weight_g) && <div className="text-[0.6875rem] text-gray-500">{[tr(i.details), i.weight_g ? `${qty(i.weight_g)} ${gramUnit()}` : ''].filter(Boolean).join(' · ')}</div>}</td>
                    <td className="py-2.5 pr-3 text-gray-700">{i.location ? tr(i.location) : '—'}</td>
                    <td className="py-2.5"><Pill tone={STATUS_TONE[i.status] || 'gray'}>{tr(i.status)}</Pill></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <div className="px-5 py-4 border-t border-gray-100 flex gap-3">
          <button onClick={onClose} className="btn-outline flex-1 justify-center"><T>Close</T></button>
          {src && src.items.length > 0 && (
            <Link to={`/admin/stores/register?q=${encodeURIComponent(donation.donation_code || donation.receipt_no)}`} className="btn-maroon flex-1 justify-center"><T>Open in Stock Register</T></Link>
          )}
        </div>
      </div>
    </div>
  )
}

// Tab bar for the Stores screens shown as one menu entry (lib/storesMenu.js → STORES_TABS). It goes in the
// title row, at the page's centre: <PageTitle middle={<StoresTabs group="…" />} … /> (2026-12-11 — it sat in
// its own row under the title, pushing the screen down; PageTitle's equal side columns keep it from moving).
// e.g. Sales from Stock (Unsold Items · On Sale · Sold). Each tab is its own route, so links and
// access rules stay as they were; only the tabs this user may open are shown, and no bar when
// there is just one.
export function StoresTabs({ group }) {
  const { user } = useAuth()
  const { pathname } = useLocation()
  useLang()
  const tabs = visibleTabs(user, group)
  if (tabs.length < 2) return null
  // the closest match wins: /admin/stores/report/consumables lights "Consumable Stock", not also "General Stock"
  const current = tabs.map(([to]) => to).filter((to) => pathname === to || pathname.startsWith(to + '/'))
    .sort((a, b) => b.length - a.length)[0]
  return <TabBar align="start" label={tr('Screens in this section')} value={current} items={tabs.map(([to, label]) => ({ value: to, to, label: tr(label) }))} />
}

// ── Period chips (This month · Last month · This year · Custom), shared by the Stock Report and
// Consumable Stock (2026-12-10). usePeriod() holds the choice; <PeriodBar> draws it; <PeriodWarning>
// says why a custom range is not used yet. Dates are IST (YYYY-MM-DD). ──
export const PERIOD_PRESETS = [['month', 'This month'], ['last', 'Last month'], ['year', 'This year'], ['custom', 'Custom']]
export const istToday = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
export const validDate = (s) => /^\d{4}-\d{2}-\d{2}$/.test(s || '')

export function presetRange(p) {
  const t = istToday()
  const y = +t.slice(0, 4), m = +t.slice(5, 7)
  const pad = (n) => String(n).padStart(2, '0')
  if (p === 'last') {
    const ly = m === 1 ? y - 1 : y, lm = m === 1 ? 12 : m - 1
    return { start: `${ly}-${pad(lm)}-01`, end: `${ly}-${pad(lm)}-${pad(new Date(Date.UTC(ly, lm, 0)).getUTCDate())}` }
  }
  if (p === 'year') return { start: `${y}-01-01`, end: t }
  return { start: `${t.slice(0, 8)}01`, end: t }
}

export function usePeriod(initial = 'month') {
  const [preset, setPreset] = useState(initial)
  const [custom, setCustom] = useState(() => presetRange(initial === 'custom' ? 'month' : initial))
  const customOk = validDate(custom.start) && validDate(custom.end) && custom.start <= custom.end
  const range = preset === 'custom' ? (customOk ? custom : null) : presetRange(preset)
  // picking Custom starts from the dates on screen
  const choose = (p) => { if (p === 'custom' && range) setCustom(range); setPreset(p) }
  return { preset, choose, custom, setCustom, customOk, range, start: range?.start, end: range?.end }
}

/** The chips and, for Custom, the From / To dates — flex children for a filters bar. */
export function PeriodBar({ period }) {
  const { preset, choose, custom, setCustom } = period
  // No field labels (2026-12-11): the chips and the date boxes sit in one compact filter row
  return (<>
    <div className="min-w-0 max-w-full">
      <TabBar size="sm" align="start" label={tr('Period')} value={preset} onChange={choose}
        items={PERIOD_PRESETS.map(([value, label]) => ({ value, label: tr(label) }))} />
    </div>
    {preset === 'custom' && (
      <div className="flex items-center gap-1.5">
        <div className="w-[9.5rem]">
          <DateField value={custom.start} max={custom.end || istToday()} title={tr('From')} placeholder={tr('From')}
            onChange={(e) => setCustom({ ...custom, start: e.target.value })} className="input !py-2 text-[0.875rem]" /></div>
        <span className="text-gray-400">–</span>
        <div className="w-[9.5rem]">
          <DateField value={custom.end} min={custom.start} title={tr('To')} placeholder={tr('To')}
            onChange={(e) => setCustom({ ...custom, end: e.target.value })} className="input !py-2 text-[0.875rem]" /></div>
      </div>)}
  </>)
}

export function PeriodWarning({ period }) {
  const { preset, custom, customOk } = period
  if (preset !== 'custom' || customOk) return null
  return (
    <div className="mb-4 text-sm text-amber-800 bg-amber-50 border border-amber-100 rounded-lg px-4 py-2.5">
      {custom.start && custom.end && validDate(custom.start) && validDate(custom.end)
        ? tr('The From date is after the To date.') : tr('Pick both dates.')}</div>)
}
