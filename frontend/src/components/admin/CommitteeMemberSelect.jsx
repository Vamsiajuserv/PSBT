import React, { useEffect, useState } from 'react'
import { CommitteeApproversAPI } from '../../api/client.js'
import { Select } from '../common/Field.jsx'
import { T, tr, personName, useLang } from '../../i18n/LanguageContext.jsx'

// The ONE committee member who approves a request (client rule, 2026-12-10): picked from the
// Committee Member Master — never typed. Only that member's login (or the Administrator, on their
// behalf) can approve it; a member with no login → the Administrator approves.
// Used by Other Sales, the stores approvals and (as a plain list) the Hundi officer.

let cache = null                       // one request per page load
export function getCommitteeMembers() {
  if (!cache) cache = CommitteeApproversAPI.list().then((r) => r.items || []).catch(() => { cache = null; return [] })
  return cache
}
export function useCommitteeMembers() {
  const [members, setMembers] = useState([])
  useEffect(() => {
    let live = true
    getCommitteeMembers().then((items) => { if (live) setMembers(items) })
    return () => { live = false }
  }, [])
  return members
}

const optionLabel = (x, lang, showLogin = true) =>
  `${personName(x, lang)}${x.designation ? ` (${tr(x.designation)})` : ''}${showLogin && !x.has_login ? ` — ${tr('no login')}` : ''}`

/** The same picker as a promptDialog field: `...await memberField(lang)` (value: the member id). */
export async function memberField(lang, label = 'Committee member to approve') {
  const members = await getCommitteeMembers()
  return { k: 'committee_member_id', label, type: 'select', required: true, placeholder: '— Choose a committee member —',
    options: members.map((x) => ({ value: String(x.id), label: optionLabel(x, lang) })),
    note: 'Only this member (or the Administrator, on their behalf) can approve it.' }
}

/**
 * value / onChange(id as string). label defaults to "Committee member to approve *".
 * hint=false hides the line under it; showLogin=false hides "— no login" (e.g. the Hundi officer).
 */
export default function CommitteeMemberSelect({ value, onChange, label = 'Committee member to approve *', hint = true,
  showLogin = true, error, className = '', placeholder = '— Choose a committee member —' }) {
  const { lang } = useLang()
  const members = useCommitteeMembers()
  const m = members.find((x) => String(x.id) === String(value))
  return (
    <div className={className}>
      {label && <label className="label"><T>{label}</T></label>}
      <Select className="input" value={value ?? ''} onChange={(e) => onChange(e.target.value)} required>
        <option value="">{tr(placeholder)}</option>
        {members.map((x) => (
          <option key={x.id} value={x.id}>{optionLabel(x, lang, showLogin)}</option>
        ))}
      </Select>
      {error ? <div className="text-[0.6875rem] mt-1 text-red-600">{error}</div>
        : hint && showLogin && (
          <div className={`text-[0.6875rem] mt-1 ${m && !m.has_login ? 'text-amber-700' : 'text-gray-500'}`}>
            {m && !m.has_login ? tr('This member has no login — the Administrator approves on their behalf.')
              : tr('Only this member (or the Administrator) can approve it.')}
          </div>)}
    </div>
  )
}

/** "Waiting for R. Rao" under a pending request, so everyone sees who must act. */
export function ApproverNote({ row, className = '' }) {
  const { lang } = useLang()
  if (!row?.committee_member_id) return null
  const name = lang === 'te' && row.committee_member_name_te ? row.committee_member_name_te : row.committee_member_name
  return <div className={`text-[0.6875rem] text-gray-500 ${className}`}>{tr('Approver')}: {name}
    {row.committee_member_has_login === false ? ` (${tr('no login — Administrator approves')})` : ''}</div>
}

/** May this login approve / reject a row waiting for `row.committee_member_id`? (the server decides; this
 *  only hides buttons that would be refused). Older rows with no member: any Committee member / Administrator. */
export function canApprove(user, row, recordedBy) {
  if (!user || !row) return false
  if (recordedBy && String(recordedBy).toLowerCase() === String(user.username || '').toLowerCase()) return false
  const admin = ['Admin', 'Administrator'].includes(user.role)
  if (!row.committee_member_id) return admin || user.role === 'Committee'
  return admin || (user.role === 'Committee' && String(user.committee_member_id) === String(row.committee_member_id))
}
