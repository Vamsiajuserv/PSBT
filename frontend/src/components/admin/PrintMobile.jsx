// "Show mobile number on print" (client, 2026-12-07). Printed tickets and receipts leave the
// devotee's mobile out unless this is ticked. The choice is remembered on this computer
// (localStorage) and shared by every printout. Only Counter Staff and the Administrator get the
// option — every other role receives the number masked (backend app/privacy.py), so it never prints.
import React, { useEffect, useState } from 'react'
import { useAuth } from '../../auth/AuthContext.jsx'
import { tr } from '../../i18n/LanguageContext.jsx'

const KEY = 'psbt.printMobile'
const EVENT = 'psbt:print-mobile'
export const canPrintMobile = (user) => ['Admin', 'Administrator', 'Counter Staff'].includes(user?.role)

// The saved choice for this user, read at print time (prints built as HTML outside React)
export const printMobileOn = (user) => {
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

/** The tick box, placed beside a Print button. Nothing for roles without the option. */
export function PrintMobileToggle({ className = '' }) {
  const { user } = useAuth()
  const [on, set] = usePrintMobile()
  if (!canPrintMobile(user)) return null
  return (
    <label className={`inline-flex items-center gap-2 text-[0.8125rem] text-gray-700 cursor-pointer select-none print:hidden ${className}`}>
      <input type="checkbox" className="w-4 h-4 accent-maroon-700" checked={on} onChange={(e) => set(e.target.checked)} />
      {tr('Show mobile number on print')}
    </label>
  )
}
