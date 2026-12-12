import React, { useEffect, useState } from 'react'
import { HundiAPI, AuctionAPI } from '../../api/client.js'
import { Select } from '../common/Field.jsx'
import { T, tr, personName, useLang } from '../../i18n/LanguageContext.jsx'

// The officer present at a hundi count, or who receives the items and conducts an auction (client,
// 2026-12-11): picked from the active officers (users of the Officer role, no login — 2026-12-12) — never typed.
// Only recorded: the officer approves nothing. `from` = 'hundi' | 'auction' (whose list API to ask).
// Asked afresh each time the form opens, so an officer just added in User Management shows at once
function getOfficers(from) {
  const api = from === 'auction' ? AuctionAPI : HundiAPI
  return api.officers().then((r) => r.items || []).catch(() => [])
}

export default function OfficerSelect({ value, onChange, from = 'hundi', label = 'Officer *', error, className = '' }) {
  const { lang } = useLang()
  const [officers, setOfficers] = useState([])
  const [loaded, setLoaded] = useState(false)
  useEffect(() => {
    let live = true
    getOfficers(from).then((items) => { if (live) { setOfficers(items); setLoaded(true) } })
    return () => { live = false }
  }, [from])
  return (
    <div className={className}>
      {label && <label className="label"><T>{label}</T></label>}
      <Select className="input" value={value ?? ''} onChange={(e) => onChange(e.target.value)} required>
        <option value="">{tr('— Choose the officer —')}</option>
        {officers.map((x) => <option key={x.id} value={x.id}>{personName(x, lang)}</option>)}
      </Select>
      {error ? <div className="text-[0.6875rem] mt-1 text-red-600">{error}</div>
        : loaded && !officers.length && (
          <div className="text-[0.6875rem] mt-1 text-amber-700">
            {tr('No officers yet — the Administrator adds them in User Management with the role Officer.')}
          </div>)}
    </div>
  )
}
