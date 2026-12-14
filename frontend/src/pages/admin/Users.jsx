import React, { useEffect, useState, useMemo, useRef } from 'react'
import {
  Plus, Pencil, X, Search, Eye, EyeOff, Save, Trash2,
  Users as UsersIcon, UserCheck, UserX, ShieldCheck,
} from 'lucide-react'
import { useFilterableSortableTable, SortFilterPanel, SortableFilterableTh } from '../../components/common/SortableTable.jsx'
import { PageTitle, StatTile, KpiGrid, Pill, num, fmtStamp } from '../../components/admin/ui.jsx'
import { TableStates, LOAD_ERROR } from '../../components/common/states.jsx'
import { UsersAPI, PoojarisAPI, getErrorMessage } from '../../api/client.js'
import { useAuth } from '../../auth/AuthContext.jsx'
import { Select, Combobox, Toggle } from '../../components/common/Field.jsx'
import { alertDialog, confirmDialog, toast } from '../../components/common/Dialog.jsx'
import { T, tr, personName, loginId, initialsOf, useLang } from '../../i18n/LanguageContext.jsx'
import { sanitizeName, sanitizePhone, validateName, validatePhone, validateEmail, validatePassword, getPasswordStrength } from '../../lib/validation.js'
import { useFilterParams } from '../../hooks/useUrlState.js'
import ResetButton from '../../components/common/ResetButton.jsx'

const AVATAR_TONES = ['bg-maroon-700', 'bg-blue-600', 'bg-emerald-600', 'bg-violet-600', 'bg-amber-600', 'bg-rose-600']
const initials = (n) => initialsOf(n)
const tone = (n) => AVATAR_TONES[(n || '').length % AVATAR_TONES.length]
const emptyUser = () => ({ name: '', email: '', mobile: '', role: '', is_active: true, twofa_enabled: false, password: '', confirm: '', poojari_id: '', designation: '' })
// Offered for a Committee user; any other title can be typed (2026-12-11). The server sends the same list.
const DESIGNATIONS = ['Chairman', 'Vice Chairman', 'Secretary', 'Joint Secretary', 'Treasurer', 'Trustee', 'Member']
// Officers are users of the Officer role with NO login (2026-12-12 — the separate Officers tab went): no e-mail,
// password or 2FA; the mobile is optional. They are the "Officer" picked on hundi counts and auctions.
const OFFICER = 'Officer'

export default function Users() {
  const { lang } = useLang()
  const { user } = useAuth()
  const isAdmin = ['Admin', 'Administrator'].includes(user?.role)
  const [rows, setRows] = useState([])
  const [stats, setStats] = useState(null)
  const [roles, setRoles] = useState([])
  const [designations, setDesignations] = useState(DESIGNATIONS)
  const [drawer, setDrawer] = useState(null)
  const [showPw, setShowPw] = useState(false)
  const [err, setErr] = useState('')
  // Save User is disabled while a save is in flight — a double click made two users
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)
  const [fieldErrors, setFieldErrors] = useState({})
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')

  // filters - persisted in URL for state preservation across navigation
  const {
    q, setQ, role, setRole, status, setStatus, page, setPage,
  } = useFilterParams({
    q: '', role: '', status: '', page: 1,
  })
  const [perPage, setPerPage] = useState(10)
  // Poojari Master records — a Poojari login is linked to one so "My Poojas" can show its bookings.
  const [poojariList, setPoojariList] = useState([])
  useEffect(() => {
    PoojarisAPI.master().then((r) => setPoojariList(r.items || [])).catch(() => setPoojariList([]))
  }, [])
  // (2026-12-11) No Committee Member Master: a Committee user IS a committee member — the approval
  // lists on Hundi, Auction, Other Sales and Stores show the active Committee users.

  const load = () => {
    setLoading(true); setLoadErr('')
    return Promise.all([
      UsersAPI.list(), UsersAPI.stats().catch(() => null), UsersAPI.meta().catch(() => null),
    ]).then(([list, s, meta]) => {
      // Deduplicate items by ID to prevent duplicate rows
      const rawItems = list || []
      const seen = new Set()
      const uniqueItems = rawItems.filter(item => {
        if (seen.has(item.id)) return false
        seen.add(item.id)
        return true
      })
      setRows(uniqueItems)
      if (s) setStats(s); if (meta) setRoles(meta.roles); if (meta?.designations?.length) setDesignations(meta.designations)
    })
      .catch((ex) => { setLoadErr(getErrorMessage(ex, LOAD_ERROR)); setRows([]) })
      .finally(() => setLoading(false))
  }
  useEffect(() => { load() }, [])

  // A poojari can hold one login (2026-12-11): the list offers active poojaris no other login holds,
  // plus the one this user already holds
  const poojariChoices = useMemo(() => {
    const mine = drawer?.data?.id
    const taken = new Set(rows.filter((u) => u.poojari_id && u.id !== mine).map((u) => u.poojari_id))
    const current = Number(drawer?.original?.poojari_id || 0)
    return poojariList.filter((p) => p.id === current || (p.active && !taken.has(p.id)))
  }, [poojariList, rows, drawer?.data?.id, drawer?.original?.poojari_id])

  const filtered = useMemo(() => rows.filter((u) => {
    if (q && !`${personName(u, lang)} ${u.username} ${u.email || ''} ${u.mobile || ''}`.toLowerCase().includes(q.toLowerCase())) return false
    if (role && u.role !== role) return false
    if (status === 'Active' && !u.is_active) return false
    if (status === 'Inactive' && u.is_active) return false
    return true
  }), [rows, q, role, status])

  // Status as text so the Status column filter can match 'Active' / 'Inactive'
  const tableRows = useMemo(() => filtered.map((u) => ({ ...u, status: u.is_active ? 'Active' : 'Inactive' })), [filtered])

  // Sortable table columns with filtering support
  const sortColumns = useMemo(() => [
    { key: 'name', label: 'Full Name', type: 'text' },
    { key: 'username', label: 'Username', type: 'text' },
    { key: 'email', label: 'Email / Mobile', type: 'text' },
    // Role is filtered by the "Select Role" dropdown above, not a second column filter (2026-12-08)
    { key: 'role', label: 'Role', type: 'text' },
    { key: 'status', label: 'Status', type: 'text', filterable: true, filterOptions: ['Active', 'Inactive'] },
    { key: 'last_login', label: 'Last Login', type: 'date' },
  ], [])
  const {
    filteredSortedRows,
    sorts, handleColumnClick, removeSort, clearSorts, getSortIndex, getSortDirection,
    filters, toggleFilterValue, clearFilter, clearAllFilters, getFilterValues,
  } = useFilterableSortableTable(tableRows, sortColumns, [{ key: 'last_login', direction: 'desc' }])

  // Sort and column-filter the whole list first, then cut the page out of it, so sorting and
  // the Status column filter cover every user, not just the visible page.
  const totalPages = Math.max(1, Math.ceil(filteredSortedRows.length / perPage))
  const pageNum = Math.min(page, totalPages)
  const paged = filteredSortedRows.slice((pageNum - 1) * perPage, pageNum * perPage)
  const from = filteredSortedRows.length ? (pageNum - 1) * perPage + 1 : 0
  const to = Math.min(pageNum * perPage, filteredSortedRows.length)
  const prevSortsRef = useRef(sorts)
  const prevFiltersRef = useRef(filters)
  useEffect(() => {
    if (prevSortsRef.current === sorts && prevFiltersRef.current === filters) return
    prevSortsRef.current = sorts
    prevFiltersRef.current = filters
    setPage(1)
  }, [sorts, filters]) // eslint-disable-line react-hooks/exhaustive-deps

  async function openCreate() {
    setErr(''); setDrawer({ mode: 'create', data: emptyUser() })
  }
  function openEdit(u) {
    setErr('')
    // `original` lets Reset restore this user's saved details, keeping the id (2026-12-08)
    const data = { id: u.id, username: u.username, employee_id: u.employee_id, name: u.name, name_te: u.name_te || '', email: u.email, mobile: u.mobile || '', role: u.role, is_active: u.is_active, twofa_enabled: !!u.twofa_enabled, password: '', confirm: '', poojari_id: u.poojari_id || '', designation: u.designation || '' }
    setDrawer({ mode: 'edit', data, original: data })
  }
  // The 2FA setup code for the user's authenticator app — shown from the row's "2FA" button, and straight
  // after a save that switches it on, so nobody is locked out (QA 2026-12-13, 1-7)
  async function showTotp(u, justOn = false) {
    try {
      const t = await UsersAPI.totp(u.id)
      alertDialog({
        title: tr('2FA setup for') + ` ${u.username}`,
        message: (justOn ? tr('Two-factor sign-in is now on. Add this to the user\'s authenticator app before they next sign in.') + ' ' : '')
          + tr('Enter the secret manually in Google Authenticator / Authy, or add it via the otpauth link. Without this the user CANNOT log in.'),
        mono: `${tr('Secret:')} ${t.secret}\n\n${t.otpauth_uri}`,
      })
    } catch (ex) { toast(getErrorMessage(ex, tr('Could not fetch the 2FA setup.')), 'error') }
  }
  const setD = (patch) => setDrawer((d) => ({ ...d, data: { ...d.data, ...patch } }))

  async function save(e) {
    e.preventDefault()
    if (savingRef.current) return
    const d = drawer.data

    // Validate fields
    const errors = {}
    const nameResult = validateName(d.name)
    if (!nameResult.valid) errors.name = nameResult.error

    // The role was required only by the browser's English bubble (QA 2026-12-13, 1-19)
    if (!d.role) errors.role = tr('Choose a role.')
    const officer = d.role === OFFICER
    const phoneResult = validatePhone(d.mobile)
    if (!phoneResult.valid && !(officer && !(d.mobile || '').trim())) errors.mobile = phoneResult.error   // optional for an officer
    // required for every login (was only the browser's bubble — QA 2026-12-13, 1-19)
    if (!officer && !(d.mobile || '').trim()) errors.mobile = tr('Mobile number is required.')

    // Email is optional - only validate format if entered
    if (!officer && d.email && d.email.trim()) {
      const emailResult = validateEmail(d.email)
      if (!emailResult.valid) errors.email = emailResult.error
    }

    // Password validation (DEF-011: must have letters AND numbers)
    if (!officer && (drawer.mode === 'create' || d.password)) {
      const pwdResult = validatePassword(d.password, { required: drawer.mode === 'create' })
      if (!pwdResult.valid) errors.password = pwdResult.error
    }

    if (Object.keys(errors).length > 0) {
      setFieldErrors(errors)
      setErr(tr('Please fix the errors above.'))
      return
    }
    setFieldErrors({})

    if (!officer && (drawer.mode === 'create' || d.password) && d.password !== d.confirm) { setErr(tr('Passwords do not match.')); return }
    // the linked master record the server requires (FORM-RULES 2026-12-09)
    if (d.role === 'Poojari' && !d.poojari_id) { setErr(tr('Select the Poojari Master record this login belongs to (Linked Poojari).')); return }
    savingRef.current = true; setSaving(true)
    try {
      // Access comes from the role (Role & Access) — there are no per-user module ticks (2026-12-11)
      const payload = { name: d.name, name_te: d.name_te?.trim() || null, email: officer ? null : d.email?.trim() || null, mobile: d.mobile?.trim() || null, role: d.role, is_active: d.is_active,
        poojari_id: d.role === 'Poojari' && d.poojari_id ? Number(d.poojari_id) : null,
        designation: d.role === 'Committee' ? (d.designation || '').trim() || null : null,
        twofa_enabled: officer ? false : !!d.twofa_enabled }
      const turnedOn = !officer && d.twofa_enabled && !(drawer.mode === 'edit' && drawer.original?.twofa_enabled)
      if (drawer.mode === 'create') {
        const u = await UsersAPI.create(officer ? payload : { ...payload, password: d.password })
        setDrawer(null); load()
        // Receipt after save (FORM-RULES): the login name is made from the full name, so show it
        if (officer) alertDialog({
          title: tr('Officer added'),
          message: tr('An officer has no login. They can now be chosen as the Officer on hundi counts and auctions.'),
          mono: `${tr('Name:')} ${personName(u, lang)}\n${tr('Role:')} ${tr(u.role)}\n${tr('Employee ID:')} ${u.employee_id}`,
        })
        else {
          await alertDialog({
            title: tr('User created'),
            message: tr('Give these sign-in details to the user. They must set a new password at the first sign-in.'),
            mono: `${tr('Name:')} ${personName(u, lang)}\n${tr('Role:')} ${tr(u.role)}${u.designation ? ` (${tr(u.designation)})` : ''}\n${tr('Login ID:')} ${u.username}\n${tr('Employee ID:')} ${u.employee_id}`,
          })
          if (turnedOn) showTotp(u, true)
        }
      } else {
        const u = await UsersAPI.update(d.id, { ...payload, ...(d.password && !officer ? { password: d.password } : {}) })
        setDrawer(null); load(); toast(tr('User saved.'))
        if (turnedOn) showTotp(u, true)
      }
    } catch (ex) {
      // Handle Pydantic validation errors (array of objects) or string errors
      let errMsg = tr('Failed to save user.')
      if (typeof ex.detail === 'string') {
        errMsg = ex.detail
      } else if (Array.isArray(ex.detail) && ex.detail.length > 0) {
        errMsg = ex.detail.map(e => e.msg || e.message).join(', ')
      } else if (ex.message) {
        errMsg = ex.message
      }
      setErr(errMsg)
    } finally { savingRef.current = false; setSaving(false) }
  }
  async function remove(u) { if (await confirmDialog({ title: tr('Delete user') + ` "${personName(u, lang)}"?`, message: u.role === OFFICER ? tr('Hundi counts and auctions that name this officer keep the name.') : tr('They will no longer be able to sign in.'), tone: 'danger', confirmLabel: tr('Delete') })) { try { await UsersAPI.remove(u.id); toast(tr('User deleted.')); load() } catch (ex) { toast(getErrorMessage(ex, tr('Failed')), 'error') } } }

  return (
    <div>
      <PageTitle title={tr("User Management")} subtitle={tr("Manage system users, roles and access.")} />


      {/* user counts are the status filter (2026-11-15) */}
      <KpiGrid variant="chips" label={tr('Users by status')}>
        <StatTile icon={UsersIcon} color="#2563eb" title={tr("All")} value={stats ? num(stats.total) : '—'} sub={tr("All registered users")} active={!status} onClick={() => setStatus('')} />
        <StatTile icon={UserCheck} color="#059669" title={tr("Active")} value={stats ? num(stats.active) : '—'} sub={tr("Currently active users")} active={status === 'Active'} onClick={() => setStatus('Active')} />
        <StatTile icon={UserX} color="#dc2626" title={tr("Inactive")} value={stats ? num(stats.inactive) : '—'} sub={tr("Currently inactive users")} active={status === 'Inactive'} onClick={() => setStatus('Inactive')} />
      </KpiGrid>

      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        <div className="px-5 py-4 flex flex-wrap items-end gap-4">
          <div className="flex-1 min-w-[14rem]">
            <label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>Search</T></label>
            <div className="relative"><Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr("Search by name, email or mobile…")} className="input !pl-9" /></div>
          </div>
          <div className="min-w-[10rem]"><label className="block text-[0.75rem] text-gray-500 mb-1.5"><T>Select Role</T></label><Select value={role} onChange={(e) => setRole(e.target.value)} className="input"><option value="">{tr("All Roles")}</option>{roles.map((r) => <option key={r}>{r}</option>)}</Select></div>
          {isAdmin && <button onClick={openCreate} className="btn-maroon !py-2.5"><Plus size={16} />{' '}<T>Add New User</T></button>}
        </div>

        <SortFilterPanel
          sorts={sorts}
          filters={filters}
          columns={sortColumns}
          onToggleSort={handleColumnClick}
          onRemoveSort={removeSort}
          onClearSorts={clearSorts}
          onClearFilter={clearFilter}
          onClearAllFilters={clearAllFilters}
        />
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="bg-amber-50/40 text-left text-[0.6875rem] uppercase tracking-wide text-gray-700">
              <th className="px-4 py-3 font-semibold whitespace-nowrap">{tr('#')}</th>
              {/* the login ID sits under the name (fits a laptop at large text) */}
              {sortColumns.filter((col) => col.key !== 'username').map((col) => (
                <SortableFilterableTh
                  key={col.key}
                  colKey={col.key}
                  label={tr(col.label)}
                  type={col.type}
                  filterable={col.filterable}
                  filterOptions={col.filterOptions}
                  onSort={handleColumnClick}
                  sortIndex={getSortIndex(col.key)}
                  sortDirection={getSortDirection(col.key)}
                  multiSort={sorts.length > 1}
                  filterValues={getFilterValues(col.key)}
                  onToggleFilter={toggleFilterValue}
                  onClearFilter={clearFilter}
                />
              ))}
              <th className="px-4 py-3 font-semibold whitespace-nowrap">{tr('Actions')}</th>
            </tr></thead>
            <tbody className="divide-y divide-gray-100">
              {paged.map((u, i) => (
                <tr key={u.id} className="hover:bg-gray-50/60">
                  <td className="px-4 py-3 text-gray-400">{(pageNum - 1) * perPage + i + 1}</td>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2.5">
                      <div className={`w-8 h-8 rounded-full ${tone(u.name)} text-white grid place-items-center text-[0.6875rem] font-bold`}>{initials(u.name)}</div>
                      <div className="min-w-0">
                        <span className="font-semibold text-gray-800">{personName(u, lang)}</span>
                        {u.role === 'Administrator' && <span className="ml-1.5 text-[0.625rem] font-semibold text-maroon-700 bg-maroon-50 rounded px-1.5 py-0.5"><T>Admin</T></span>}
                        {u.role === OFFICER ? <div className="text-[0.75rem] text-gray-400 italic"><T>No login</T></div>
                          : <div className="font-mono text-[0.75rem] text-gray-500">{loginId(u.username)}</div>}
                      </div>
                    </div>
                  </td>
                  <td className="px-4 py-3"><div className="text-gray-700 text-[0.8125rem] break-all">{u.email}</div><div className="text-[0.6875rem] text-gray-400">{u.mobile || '—'}</div></td>
                  <td className="px-4 py-3 text-gray-600">{tr(u.role)}{u.role === 'Committee' && u.designation && <div className="text-[0.6875rem] text-gray-400">{tr(u.designation)}</div>}</td>
                  <td className="px-4 py-3"><Pill tone={u.is_active ? 'green' : 'red'}>{u.is_active ? tr('Active') : tr('Inactive')}</Pill></td>
                  <td className="px-4 py-3 text-gray-500 text-[0.8125rem]">{u.role === OFFICER ? '—' : fmtStamp(u.last_login)}</td>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2 relative">
                      {isAdmin && <button onClick={() => openEdit(u)} title={tr("Edit")} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-maroon-600 hover:bg-maroon-50"><Pencil size={15} /></button>}
                      {/* Edit and Delete as icon buttons, like the other master screens (no ⋮ menu repeating Edit) */}
                      {isAdmin && <button onClick={() => remove(u)} title={tr("Delete")} aria-label={tr("Delete")} className="w-8 h-8 grid place-items-center rounded-lg border border-gray-200 text-gray-800 hover:text-red-600 hover:border-red-300"><Trash2 size={15} /></button>}
                      {isAdmin && u.twofa_enabled && <button onClick={() => showTotp(u)} title={tr("Show 2FA setup secret")} className="px-2 h-8 rounded-lg border border-amber-200 text-amber-700 text-[0.6875rem] font-bold hover:bg-amber-50"><T>2FA</T></button>}
                    </div>
                  </td>
                </tr>
              ))}
              {filteredSortedRows.length === 0 && <TableStates colSpan={7} loading={loading} error={loadErr} onRetry={load} empty={tr("No users found.")} />}
            </tbody>
          </table>
        </div>
        <div className="px-5 py-3.5 border-t border-gray-100 flex flex-col sm:flex-row items-center justify-between gap-3">
          <span className="text-[0.8125rem] text-gray-500">{tr('Showing')} {from} {tr('to')} {to} {tr('of')} {num(filteredSortedRows.length)} {tr('users')}</span>
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-1.5">
              <button onClick={() => setPage(Math.max(1, pageNum - 1))} disabled={pageNum <= 1} className="px-2.5 h-8 rounded-lg border border-gray-200 text-[0.8125rem] text-gray-500 disabled:opacity-40">‹</button>
              {Array.from({ length: totalPages }, (_, i) => i + 1).slice(Math.max(0, pageNum - 2), Math.max(0, pageNum - 2) + 3).map((n) => (
                <button key={n} onClick={() => setPage(n)} className={`w-8 h-8 grid place-items-center rounded-lg text-[0.8125rem] font-semibold ${n === pageNum ? 'bg-maroon-700 text-cream' : 'border border-gray-200 text-gray-600 hover:bg-gray-50'}`}>{n}</button>
              ))}
              <button onClick={() => setPage(Math.min(totalPages, pageNum + 1))} disabled={pageNum >= totalPages} className="px-2.5 h-8 rounded-lg border border-gray-200 text-[0.8125rem] text-gray-500 disabled:opacity-40">›</button>
            </div>
            <Select value={perPage} onChange={(e) => { setPerPage(Number(e.target.value)); setPage(1) }} className="input !w-28 !py-1.5 text-[0.8125rem]">
              {[10, 25, 50].map((n) => <option key={n} value={n}>{n} / {tr('page')}</option>)}
            </Select>
          </div>
        </div>
      </div>

      {drawer && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="absolute inset-0 bg-black/30" onClick={() => setDrawer(null)} />
          <form onSubmit={save} noValidate className="relative w-full max-w-md bg-white h-full overflow-y-auto shadow-2xl flex flex-col">   {/* save() checks every field (QA 2026-12-13, 1-19) */}
            <div className="px-6 py-5 border-b border-gray-100 flex items-start justify-between">
              <h3 className="font-serif text-xl font-bold text-maroon-800">{drawer.mode === 'create' ? tr('Add New User') : tr('Edit User')}</h3>
              <button type="button" onClick={() => setDrawer(null)} className="text-gray-400 hover:text-maroon-700"><X size={20} /></button>
            </div>
            <div className="px-6 py-5 space-y-4 flex-1">
              {drawer.mode === 'edit' && (
                <div className="grid grid-cols-2 gap-3 text-[0.8125rem] bg-gray-50 border border-gray-100 rounded-lg px-3 py-2">
                  <div><div className="text-[0.6875rem] text-gray-400"><T>Login ID</T></div>{drawer.data.role === OFFICER ? <div className="text-gray-500 italic"><T>No login</T></div> : <div className="font-mono text-gray-800">{drawer.data.username}</div>}</div>
                  <div><div className="text-[0.6875rem] text-gray-400"><T>Employee ID</T></div><div className="font-mono text-gray-800">{drawer.data.employee_id}</div></div>
                </div>
              )}
                <>
                  <div>
                    <label className="label"><T>Full Name *</T></label>
                    <input required maxLength={120} className={`input ${fieldErrors.name ? 'border-red-400' : ''}`} placeholder={tr("Full Name")} value={drawer.data.name} onChange={(e) => { setFieldErrors((p) => ({ ...p, name: null })); setD({ name: sanitizeName(e.target.value) }) }} />
                    {fieldErrors.name && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors.name}</div>}
                  </div>
                  <div><label className="label"><T>Full Name (Telugu)</T></label><input maxLength={160} className="input font-telugu" placeholder={tr("Full Name (Telugu)")} value={drawer.data.name_te || ''} onChange={(e) => setD({ name_te: sanitizeName(e.target.value) })} /><div className="text-[0.6875rem] text-gray-400 mt-1"><T>Shown when the user selects తెలుగు. Leave blank to keep the English spelling.</T></div></div>
                  {drawer.data.role !== OFFICER && <div>
                    <label className="label"><T>Email ID</T></label>
                    <input type="text" inputMode="email" autoComplete="email" maxLength={160} className={`input ${fieldErrors.email ? 'border-red-400' : ''}`} placeholder={tr("Enter email address (optional)")} value={drawer.data.email} onChange={(e) => { setFieldErrors((p) => ({ ...p, email: null })); setD({ email: e.target.value }) }} />
                    {fieldErrors.email && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors.email}</div>}
                  </div>}
                  <div>
                    <label className="label">{drawer.data.role === OFFICER ? tr('Mobile Number') : tr('Mobile Number *')}</label>
                    <div className="flex">{/* staff mobiles are Indian numbers only — the server refuses any other (QA 2026-12-13, 1-9) */}<span className="input !w-auto !rounded-r-none border-r-0 bg-gray-50 text-gray-600 shrink-0 select-none">+91</span><input required={drawer.data.role !== OFFICER} inputMode="numeric" className={`input flex-1 !rounded-l-none ${fieldErrors.mobile ? 'border-red-400' : ''}`} placeholder={tr("Mobile Number")} maxLength={10} value={drawer.data.mobile} onChange={(e) => {
                      const cleaned = sanitizePhone(e.target.value)
                      setD({ mobile: cleaned })
                      if (cleaned.length === 10) {
                        const validation = validatePhone(cleaned)
                        setFieldErrors((p) => ({ ...p, mobile: validation.valid ? null : tr('Invalid Mobile Number') }))
                      } else if (cleaned.length >= 1 && cleaned.length < 10) {
                        setFieldErrors((p) => ({ ...p, mobile: tr('Please Enter 10 digits Mobile Number') }))
                      } else {
                        setFieldErrors((p) => ({ ...p, mobile: null }))
                      }
                    }} /></div>
                    {fieldErrors.mobile && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors.mobile}</div>}
                  </div>
                  <div><label className="label"><T>Role *</T></label><Select required className={`input ${fieldErrors.role ? 'border-red-400' : ''}`} value={drawer.data.role} onChange={(e) => { setFieldErrors((p) => ({ ...p, role: null })); setD({ role: e.target.value }) }}><option value="">{tr("Select Role")}</option>
                      {/* a saved user cannot move into or out of Officer (no login) — add a new user instead */}
                      {roles.filter((r) => drawer.mode === 'create' || (drawer.original?.role === OFFICER) === (r === OFFICER)).map((r) => <option key={r} value={r}>{tr(r)}</option>)}</Select>
                    {fieldErrors.role && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors.role}</div>}
                    <div className="text-[0.6875rem] text-gray-400 mt-1">{drawer.data.role === OFFICER
                      ? tr('An officer has no login — no email or password. Officers are chosen as the Officer on hundi counts and auctions.')
                      : tr('What this user can open comes from the role (Role & Access).')}</div></div>
                  {drawer.data.role === 'Poojari' && (
                    <div><label className="label"><T>Linked Poojari *</T></label>
                      <Select required className="input" value={drawer.data.poojari_id} onChange={(e) => setD({ poojari_id: e.target.value })}>
                        <option value="">{tr('Select Poojari')}</option>
                        {poojariChoices.map((p) => <option key={p.id} value={p.id}>{personName(p, lang)} ({p.code}){p.active ? '' : ` · ${tr('Inactive')}`}</option>)}
                      </Select>
                      <div className="text-[0.7rem] text-gray-400 mt-0.5"><T>Bookings assigned to this poojari appear in this user's "My Poojas".</T></div>
                    </div>
                  )}
                  {drawer.data.role === 'Committee' && (
                    <div><label className="label"><T>Designation</T></label>
                      <Combobox value={drawer.data.designation || ''} onChange={(e) => setD({ designation: e.target.value })}
                        options={designations} placeholder={tr('Select or type designation')} className="input" />
                      <div className="text-[0.7rem] text-gray-400 mt-0.5"><T>This person appears in the list of committee members on Hundi, Auction, Other Sales and Stores. When chosen there, the approval comes to this login.</T></div>
                    </div>
                  )}
                  <div><label className="label"><T>Status *</T></label><Select className="input" value={drawer.data.is_active ? 'Active' : 'Inactive'} onChange={(e) => setD({ is_active: e.target.value === 'Active' })}><option value="Active">{tr("Active")}</option><option value="Inactive">{tr("Inactive")}</option></Select></div>
                  {drawer.data.role !== OFFICER && <>
                  {/* two-factor sign-in (QA 2026-12-13, 1-7): the setup code opens right after saving */}
                  <div className="flex items-start justify-between gap-3 rounded-lg border border-gray-200 px-3 py-2.5">
                    <div><div className="text-[0.875rem] font-semibold text-gray-800"><T>Two-factor sign-in</T></div>
                      <div className="text-[0.6875rem] text-gray-500 mt-0.5">{drawer.data.twofa_enabled
                        ? tr('A 6-digit code from an authenticator app is asked after the password. The setup code is shown when you save.')
                        : tr('Off: the password alone signs in. Switching it off later removes the old setup code.')}</div></div>
                    <Toggle checked={!!drawer.data.twofa_enabled} onChange={(e) => setD({ twofa_enabled: e.target.checked })} aria-label={tr('Two-factor sign-in')} />
                  </div>
                  <div><label className="label">{tr("Password")} {drawer.mode === 'create' && '*'}</label>
                    <div className="relative"><input required={drawer.mode === 'create'} type={showPw ? 'text' : 'password'} className={`input pr-9 ${fieldErrors.password ? 'border-red-400' : ''}`} placeholder={drawer.mode === 'edit' ? tr('Leave blank to keep unchanged') : tr('Enter password')} value={drawer.data.password} onChange={(e) => { setFieldErrors((p) => ({ ...p, password: null })); setD({ password: e.target.value }) }} />
                      <button type="button" onClick={() => setShowPw(!showPw)} className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-400">{showPw ? <EyeOff size={15} /> : <Eye size={15} />}</button></div>
                    {fieldErrors.password && <div className="text-[0.7rem] text-red-500 mt-0.5">{fieldErrors.password}</div>}
                    {drawer.data.password && !fieldErrors.password && <div className={`text-[0.6875rem] mt-0.5 ${getPasswordStrength(drawer.data.password).color}`}><T>Password strength:</T> {tr(getPasswordStrength(drawer.data.password).label)}</div>}
                    <div className="text-[0.6875rem] text-gray-400 mt-1"><T>Password must be at least 6 characters with letters and numbers.</T></div>
                  </div>
                  <div><label className="label">{tr("Confirm Password")} {drawer.mode === 'create' && '*'}</label>
                    <div className="relative"><input required={drawer.mode === 'create'} type={showPw ? 'text' : 'password'} className="input pr-9" placeholder={tr("Confirm password")} value={drawer.data.confirm} onChange={(e) => setD({ confirm: e.target.value })} />
                      <Eye size={15} className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-300" /></div>
                  </div>
                  </>}
                </>
              {err && <div className="text-[0.8125rem] text-red-600 bg-red-50 border border-red-100 rounded-lg px-3 py-2">{err}</div>}
            </div>
            <div className="px-6 py-4 border-t border-gray-100 sticky bottom-0 bg-white">
              <div className="flex gap-3">
                {/* Reset · Save User (FORM-RULES 2026-12-09): Reset asks first and is greyed out while saving */}
                <ResetButton disabled={saving} onReset={() => { setErr(''); setFieldErrors({}); setDrawer({ ...drawer, data: drawer.mode === 'edit' ? { ...drawer.original } : emptyUser() }) }} className="flex-1 justify-center" />
                <button type="submit" disabled={saving} className="btn-maroon flex-1 justify-center disabled:opacity-50"><Save size={15} />{' '}{saving ? tr('Saving…') : tr('Save User')}</button>
              </div>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
