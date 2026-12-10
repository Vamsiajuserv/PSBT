/**
 * useUrlState Hook
 *
 * Persists filter/search state in URL search parameters.
 * This ensures state survives navigation, page refresh, and can be bookmarked/shared.
 *
 * Usage:
 *   const [filters, setFilters] = useUrlState({
 *     q: '',
 *     status: '',
 *     start: '',
 *     end: '',
 *     page: 1,
 *   })
 *
 *   // Update a single filter
 *   setFilters({ q: 'search term' })
 *
 *   // Update multiple filters
 *   setFilters({ start: '2024-01-01', end: '2024-01-31' })
 *
 *   // Reset to defaults
 *   setFilters({ q: '', status: '', start: '', end: '', page: 1 })
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigationType, useSearchParams } from 'react-router-dom'

/**
 * Custom hook for URL-based state persistence
 * @param {Object} defaults - Default values for each filter key
 * @returns {[Object, Function]} - Current state and setter function
 */
// `blankable`: keys whose default is not blank but which the user may clear on purpose — e.g. a
// register that opens on "this month" (start/end) yet can be set to all dates: the cleared value is
// kept in the URL as an empty `start=` so it is not taken back to the default (2026-11-26).
export function useUrlState(defaults, { blankable = [] } = {}) {
  const [searchParams, setSearchParams] = useSearchParams()

  // Stabilize defaults reference to prevent unnecessary re-renders
  const defaultsRef = useRef(defaults)
  defaultsRef.current = defaults
  const blankRef = useRef(blankable)
  blankRef.current = blankable

  // Parse current URL params into state object
  const state = useMemo(() => {
    const result = {}
    const defs = defaultsRef.current
    for (const key of Object.keys(defs)) {
      const urlValue = searchParams.get(key)
      const defaultValue = defs[key]

      if (urlValue === '' && blankRef.current.includes(key)) {
        result[key] = ''                 // cleared on purpose (blankable)
      } else if (urlValue === null || urlValue === '') {
        // Use default value if not in URL
        result[key] = defaultValue
      } else if (typeof defaultValue === 'number') {
        // Parse numbers
        result[key] = parseInt(urlValue, 10) || defaultValue
      } else {
        // String values
        result[key] = urlValue
      }
    }
    return result
  }, [searchParams])

  // The params as of the latest update, not the latest render. react-router's
  // functional setSearchParams hands every call the params from the last render,
  // so two setters in one handler (setType(x); setStatus('')) did not compose —
  // the second wrote back the old value of the first.
  const latest = useRef(searchParams)
  latest.current = searchParams

  // Update URL params (only includes non-default values to keep URLs clean)
  const setState = useCallback((updates) => {
    const newParams = new URLSearchParams(latest.current)
    const defs = defaultsRef.current

    for (const [key, value] of Object.entries(updates)) {
      const defaultValue = defs[key]

      if (blankRef.current.includes(key) && (value === '' || value === null) && defaultValue !== '') {
        newParams.set(key, '')          // cleared on purpose — not the default
      } else if (value === defaultValue || value === '' || value === null || value === undefined) {
        // Remove param if it matches default (keeps URLs clean)
        newParams.delete(key)
      } else {
        newParams.set(key, String(value))
      }
    }

    latest.current = newParams
    setSearchParams(newParams, { replace: true }) // Use replace to avoid polluting browser history
  }, [setSearchParams])

  // Reset all filters to defaults
  const resetState = useCallback(() => {
    latest.current = new URLSearchParams()
    setSearchParams({}, { replace: true })
  }, [setSearchParams])

  return [state, setState, resetState]
}

/**
 * Helper hook for pages that need individual filter setters
 * Returns individual state values and setters that work like useState
 *
 * Usage:
 *   const { q, setQ, start, setStart, end, setEnd, resetFilters } = useFilterParams({
 *     q: '',
 *     start: '',
 *     end: '',
 *   })
 */
//
// Draft / applied filters (2026-12-10) — pass `{ draft: ['q', 'start', 'end', …] }` for a screen with an
// Apply button. Then:
//   • the URL holds the APPLIED filters only (shareable, survives Back);
//   • `q`, `start`, … and their setters (setQ, setStart) are the DRAFT the fields are bound to — typing
//     changes nothing on the list until apply();
//   • `applied` is the applied values (all keys) — use it for the list, Download, Print and file names;
//   • `appliedKey` changes on apply(), setFilters()/resetFilters() (Clear), Back, and whenever a link is
//     opened while already on the page (a PUSH navigation, e.g. an alert link — even to the same URL):
//     put it in the list's load effect;
//   • keys not in `draft` (page, sort, tabs) still go straight to the URL;
//   • `pending` = how many draft fields differ from the applied ones.
// URL params the hook does not know (e.g. ?focus=<id>) are left as they are.
export function useFilterParams(defaults, opts = {}) {
  const [state, setState, resetState] = useUrlState(defaults, opts)
  const draftKeys = opts?.draft || []
  const draftRef = useRef(draftKeys)
  draftRef.current = draftKeys
  const pick = (obj) => Object.fromEntries(draftRef.current.map((k) => [k, obj[k]]))

  const appliedDraftKey = JSON.stringify(pick(state))
  const [draft, setDraft] = useState(() => pick(state))
  // Back / a link / Clear changed the applied filters → the fields show them again
  useEffect(() => { setDraft(JSON.parse(appliedDraftKey)) }, [appliedDraftKey])

  // Bumped whenever the filters are (re)applied, so the same values still reload the list
  const [tick, setTick] = useState(0)
  const location = useLocation()
  const navType = useNavigationType()
  const firstNav = useRef(true)
  useEffect(() => {
    if (firstNav.current) { firstNav.current = false; return }
    if (navType === 'PUSH') { setDraft(JSON.parse(appliedDraftKey)); setTick((t) => t + 1) }
  }, [location.key]) // eslint-disable-line react-hooks/exhaustive-deps

  const draftLatest = useRef(draft)
  draftLatest.current = draft

  // Create individual setters for each key
  const setters = useMemo(() => {
    const result = {}
    for (const key of Object.keys(defaults)) {
      // Create setter name like setQ, setStart, setStatus
      const setterName = 'set' + key.charAt(0).toUpperCase() + key.slice(1)
      result[setterName] = (value) => {
        // Handle both direct values and event objects
        const newValue = value?.target !== undefined ? value.target.value : value
        if (draftRef.current.includes(key)) {
          draftLatest.current = { ...draftLatest.current, [key]: newValue }
          setDraft((d) => ({ ...d, [key]: newValue }))
        } else setState({ [key]: newValue })
      }
    }
    return result
  }, [defaults, setState])

  // Writes straight to the URL (applies at once) — e.g. Clear, a quick "Today" chip
  const setFilters = useCallback((updates) => {
    const d = {}
    for (const k of draftRef.current) if (k in updates) d[k] = updates[k] ?? ''
    if (Object.keys(d).length) {
      draftLatest.current = { ...draftLatest.current, ...d }
      setDraft((cur) => ({ ...cur, ...d }))
    }
    setState(updates)
    if (draftRef.current.length) setTick((t) => t + 1)
  }, [setState])

  // Apply Filters: the draft becomes the applied filters (plus `extra`, e.g. { page: 1 })
  const apply = useCallback((extra = {}) => {
    const d = { ...draftLatest.current }
    for (const k of Object.keys(d)) if (typeof d[k] === 'string') d[k] = d[k].trim()
    draftLatest.current = d
    setDraft(d)
    setState({ ...d, ...extra })
    setTick((t) => t + 1)
  }, [setState])

  const resetFilters = useCallback(() => {
    const d = Object.fromEntries(draftRef.current.map((k) => [k, defaultsBlank(defaults, k)]))
    draftLatest.current = d
    setDraft(d)
    resetState()
    setTick((t) => t + 1)
  }, [defaults, resetState])

  const pending = draftKeys.filter((k) => String(draft[k] ?? '').trim() !== String(state[k] ?? '')).length

  return {
    ...state,
    ...(draftKeys.length ? draft : {}),
    ...setters,
    applied: state,
    appliedKey: `${appliedDraftKey}#${tick}`,
    apply,
    pending,
    setFilters,
    resetFilters,
  }
}

const defaultsBlank = (defaults, k) => defaults[k] ?? ''

export default useUrlState
