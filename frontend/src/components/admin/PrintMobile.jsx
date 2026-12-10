// "Show mobile number on print" (client, 2026-12-07). Printed tickets and receipts leave the
// devotee's mobile out unless this is ticked. The choice is remembered on this computer
// (localStorage) and shared by every printout.
// 2026-12-10 (client): devotee mobile numbers go into NO download or print (Excel / PDF / CSV / print,
// tickets and receipts too) unless an ADMIN ticks "Include mobile numbers". Counter Staff and every
// other role never get them in a file or printout. On screen nothing changes: Counter Staff still sees
// full numbers where it did (canSeeMobile); other roles get them masked by the server (app/privacy.py).
import React, { useEffect, useState } from 'react'
import { useAuth } from '../../auth/AuthContext.jsx'
import { tr } from '../../i18n/LanguageContext.jsx'

const KEY = 'psbt.printMobile'
const EVENT = 'psbt:print-mobile'
// Who may put mobile numbers into a download / print (when ticked)
export const canPrintMobile = (user) => ['Admin', 'Administrator'].includes(user?.role)
// Who sees full mobile numbers ON SCREEN (unchanged — backend FULL_MOBILE_ROLES)
// On screen and in search: every role that deals with devotees / buyers (mirrors app/privacy.py, 2026-12-10)
export const canSeeMobile = (user) => ['Admin', 'Administrator', 'Counter Staff', 'Committee', 'Stores Officer', 'Accountant'].includes(user?.role)
// THE check for every download / print path: an admin who ticked "Include mobile numbers"
export const includeMobile = (user) => printMobileOn(user)

// The saved choice for this user, read at print time (prints built as HTML outside React)
export function printMobileOn(user) {
  if (!canPrintMobile(user)) return false
  try { return localStorage.getItem(KEY) === '1' } catch { return false }
}

/** [show, setShow] — every printout on screen follows the same saved choice. */
export function usePrintMobile() {
  const { user } = useAuth()
  const [on, setOn] = useState(() => printMobileOn(user))
  useEffect(() => {
    const sync = () => setOn(printMobileOn(user))
    sync()
    window.addEventListener(EVENT, sync)
    window.addEventListener('storage', sync)
    return () => { window.removeEventListener(EVENT, sync); window.removeEventListener('storage', sync) }
  }, [user])
  const set = (v) => {
    try { localStorage.setItem(KEY, v ? '1' : '0') } catch { /* private mode: this page only */ }
    setOn(!!v && canPrintMobile(user))
    window.dispatchEvent(new Event(EVENT))
  }
  return [on, set]
}

/** The tick box, placed beside a Print / Download button. Nothing for roles without the option. */
export function PrintMobileToggle({ className = '' }) {
  const { user } = useAuth()
  const [on, set] = usePrintMobile()
  if (!canPrintMobile(user)) return null
  return (
    <label className={`inline-flex items-center gap-2 text-[0.8125rem] text-gray-700 cursor-pointer select-none print:hidden ${className}`}>
      <input type="checkbox" className="w-4 h-4 accent-maroon-700" checked={on} onChange={(e) => set(e.target.checked)} />
      {tr('Include mobile numbers')}
    </label>
  )
}
