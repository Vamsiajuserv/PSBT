/**
 * Alerts open the exact record (2026-12-10): an alert link carries `?focus=<id or code>`.
 *
 *   useFocusRow()            — in a screen an alert links to. Waits for the row with
 *                              data-focus-id="<focus>" to render, scrolls it into view, gives it the
 *                              amber `focus-row` band (fades in ~4 s; index.css), then drops `focus`
 *                              from the URL (replace — Back and the filters are not touched).
 *   data-focus-id={code}     — on each row (<tr>, card) the screen lists.
 *   usePushKey()             — for a screen whose list is not loaded through useFilterParams: changes
 *                              whenever a link is opened while already on the screen (a PUSH, even to the
 *                              same URL, e.g. the same alert clicked twice) — put it in the load effect.
 *
 * Rows without data-focus-id are still found by their text (the code shown in the row), so a screen
 * that forgot the attribute still works for codes like DON-…, HUN-….
 */
import { useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate, useNavigationType } from 'react-router-dom'

const WAIT_MS = 12000      // the list may still be loading
const POLL_MS = 200
const SHOW_MS = 4200       // the band's fade (index.css) + a little

const visible = (el) => el && el.isConnected && el.getClientRects().length > 0

function findRow(focus, byText) {
  const esc = window.CSS?.escape ? window.CSS.escape(focus) : focus.replace(/["\\]/g, '\\$&')
  const tagged = [...document.querySelectorAll(`[data-focus-id="${esc}"]`)].find(visible)
  if (tagged || !byText) return tagged || null
  // fallback: a table row showing this code as a whole word
  const word = new RegExp(`(^|[^A-Za-z0-9/-])${focus.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}($|[^A-Za-z0-9/-])`)
  return [...document.querySelectorAll('tbody tr')].find((tr) => visible(tr) && word.test(tr.textContent || '')) || null
}

function flash(el) {
  el.classList.remove('focus-row')
  void el.offsetWidth                       // restart the animation
  el.classList.add('focus-row')
  el.scrollIntoView({ block: 'center', behavior: 'smooth' })
}

export function useFocusRow() {
  const location = useLocation()
  const navigate = useNavigate()
  const focus = new URLSearchParams(location.search).get('focus')
  const timers = useRef([])
  const clearAll = () => { timers.current.forEach(clearTimeout); timers.current = [] }
  const later = (fn, ms) => { timers.current.push(setTimeout(fn, ms)) }

  useEffect(() => () => clearAll(), [])   // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!focus) return
    clearAll()
    document.querySelectorAll('.focus-row').forEach((x) => x.classList.remove('focus-row'))
    const started = Date.now()
    const dropFocus = () => {
      const p = new URLSearchParams(window.location.search)
      if (p.get('focus') !== focus) return
      p.delete('focus')
      const s = p.toString()
      navigate(`${window.location.pathname}${s ? `?${s}` : ''}${window.location.hash}`, { replace: true, state: window.history.state?.usr })
    }
    let last = null
    const look = () => {
      const el = findRow(focus, Date.now() - started > 1500)
      // the same row on two looks in a row = the list has settled (not the old list about to reload)
      if (el && el === last) {
        flash(el)
        dropFocus()
        // the list re-rendered the row (a reload) → band the new one
        let until = Date.now() + SHOW_MS
        let cur = el
        const keep = () => {
          if (Date.now() > until) { document.querySelectorAll('.focus-row').forEach((x) => x.classList.remove('focus-row')); return }
          if (!cur.isConnected) {
            const again = findRow(focus, true)
            if (again) { flash(again); cur = again; until = Date.now() + SHOW_MS }
          }
          later(keep, POLL_MS * 2)
        }
        later(keep, POLL_MS * 2)
        return
      }
      last = el
      if (Date.now() - started < WAIT_MS) later(look, POLL_MS)
      else dropFocus()                       // not on this screen any more (e.g. already dealt with)
    }
    later(look, POLL_MS)
  }, [focus, location.key]) // eslint-disable-line react-hooks/exhaustive-deps
}

export function usePushKey() {
  const location = useLocation()
  const navType = useNavigationType()
  const [n, setN] = useState(0)
  const first = useRef(true)
  useEffect(() => {
    if (first.current) { first.current = false; return }
    if (navType === 'PUSH') setN((x) => x + 1)
  }, [location.key]) // eslint-disable-line react-hooks/exhaustive-deps
  return n
}

export default useFocusRow
