// ── Lightweight API client for the PSBT-Portal backend ──────────────────────
// All calls go through the Vite dev proxy (/api → FastAPI).
//
// Phase 1 Security (FE-001): JWT is now stored in HttpOnly cookie by the backend.
// The cookie is automatically sent with each request via credentials: 'include'.
//
// INF-004 Security Note: localStorage token is used ONLY for session state detection
// (checking if user has logged in). Actual authentication uses the HttpOnly cookie
// which cannot be accessed by JavaScript (XSS protection). The Authorization header
// fallback exists for development/testing scenarios where cookies may not work.
// In production, all authentication happens via the secure HttpOnly cookie.

// tr() is only called when an error occurs, after both modules have loaded, so
// the circular import with LanguageContext (which imports TranslateAPI) is safe.
import { tr } from '../i18n/LanguageContext.jsx'
const TOKEN_KEY = 'psbt_token'

// In production the built site calls the API at its absolute Azure URL
// (VITE_API_BASE_URL, injected at build time). In local dev this is unset, so
// calls stay relative ("/api") and go through the Vite proxy → 127.0.0.1:8099.
const API_BASE = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/+$/, '')

// ── Configuration ──
const REQUEST_TIMEOUT_MS = 30000 // 30 seconds timeout
const MAX_RETRIES = 3
const RETRY_DELAY_MS = 1000 // Initial retry delay (doubles each attempt)
const RETRIABLE_STATUS_CODES = [408, 429, 500, 502, 503, 504] // Status codes that trigger retry

export const getToken = () => localStorage.getItem(TOKEN_KEY)
export const setToken = (t) => (t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY))

export class ApiError extends Error {
  constructor(status, detail, isNetworkError = false, isTimeout = false) {
    super(detail || `Request failed (${status})`)
    this.status = status
    this.detail = detail
    this.isNetworkError = isNetworkError
    this.isTimeout = isTimeout
  }
}

// ── Extract error message from API response ──
// FastAPI validation errors return an array of objects: [{type, loc, msg, input, ctx}]
// Regular errors return a string. This function safely extracts a displayable message.
export function getErrorMessage(ex, fallback = 'An error occurred.') {
  const detail = ex?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && detail.length > 0) {
    // Join all validation error messages
    const msgs = detail.map((d) => d?.msg).filter(Boolean)
    return msgs.length > 0 ? msgs.join('; ') : fallback
  }
  return ex?.message || fallback
}

// ── User-friendly error messages ──
function getNetworkErrorMessage(error) {
  if (error.name === 'AbortError') {
    return tr('Request timed out. Please check your connection and try again.')
  }
  if (!navigator.onLine) {
    return tr('You appear to be offline. Please check your internet connection.')
  }
  if (error.message?.includes('Failed to fetch') || error.message?.includes('NetworkError')) {
    return tr('Unable to connect to the server. Please check your connection or try again later.')
  }
  return tr('A network error occurred. Please try again.')
}

function getHttpErrorMessage(status) {
  switch (status) {
    case 400: return 'Invalid request. Please check your input and try again.'
    case 401: return 'Your session has expired. Please log in again.'
    case 403: return 'You do not have permission to perform this action.'
    case 404: return 'The requested resource was not found.'
    case 408: return 'Request timed out. Please try again.'
    case 409: return 'This operation conflicts with existing data.'
    case 422: return 'Invalid data provided. Please check your input.'
    case 429: return 'Too many requests. Please wait a moment and try again.'
    case 500: return 'Server error. Our team has been notified.'
    case 502: return 'Server temporarily unavailable. Please try again shortly.'
    case 503: return 'Service temporarily unavailable. Please try again shortly.'
    case 504: return 'Server timeout. Please try again.'
    default: return `Request failed (${status})`
  }
}

// ── Sleep helper for retry delays ──
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

// ── Core request function with timeout, retry, and error handling ──
async function request(path, { method = 'GET', body, auth = true, retries = 0 } = {}) {
  const headers = { 'Content-Type': 'application/json' }
  // Phase 1 Security (FE-001): Token is now sent via HttpOnly cookie (credentials: 'include')
  // Keep Authorization header as fallback for backwards compatibility during migration
  if (auth && getToken()) headers.Authorization = `Bearer ${getToken()}`

  // Create AbortController for timeout
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)

  let res
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
      // Phase 1 Security (FE-001): Include credentials (cookies) with requests
      credentials: 'include',
    })
  } catch (error) {
    clearTimeout(timeoutId)

    // Handle timeout (AbortError)
    if (error.name === 'AbortError') {
      // Retry on timeout for GET requests
      if (method === 'GET' && retries < MAX_RETRIES) {
        await sleep(RETRY_DELAY_MS * Math.pow(2, retries))
        return request(path, { method, body, auth, retries: retries + 1 })
      }
      throw new ApiError(408, getNetworkErrorMessage(error), false, true)
    }

    // Handle network errors (no response at all)
    // Retry on network error for idempotent methods (GET, PUT, DELETE)
    if (['GET', 'PUT', 'DELETE'].includes(method) && retries < MAX_RETRIES) {
      await sleep(RETRY_DELAY_MS * Math.pow(2, retries))
      return request(path, { method, body, auth, retries: retries + 1 })
    }

    throw new ApiError(0, getNetworkErrorMessage(error), true, false)
  } finally {
    clearTimeout(timeoutId)
  }

  // Handle 204 No Content
  if (res.status === 204) return null

  // Parse JSON response safely
  let data = null
  try {
    const text = await res.text()
    if (text) {
      data = JSON.parse(text)
    }
  } catch {
    // If response is not valid JSON but status is OK, return null
    if (res.ok) return null
    // JSON parse failed for non-OK response - continue to error handling below
  }

  // Handle success
  if (res.ok) return data

  // Handle retriable errors with automatic retry
  if (RETRIABLE_STATUS_CODES.includes(res.status) && retries < MAX_RETRIES) {
    // Don't retry POST requests as they may not be idempotent
    if (method !== 'POST') {
      await sleep(RETRY_DELAY_MS * Math.pow(2, retries))
      return request(path, { method, body, auth, retries: retries + 1 })
    }
  }

  // Handle 401 - auto sign-out
  // An expired/invalid session must clear BOTH the token and the cached user,
  // then bounce to the staff login — otherwise the admin shell keeps rendering
  // tokenless and every call 401s into a permanent "Loading…".
  // Guard the redirect so the login page (which 401s on bad credentials) doesn't loop.
  // Phase 1 Security (FE-001): Cookie is cleared by backend on logout, but we still
  // clear localStorage for backwards compatibility and user cache cleanup.
  if (res.status === 401) {
    const hadSession = !!(getToken() || localStorage.getItem('psbt_user'))
    setToken(null)
    localStorage.removeItem('psbt_user')
    if (!window.location.pathname.startsWith('/staff-login')) {
      // Say why on the login page (QA 2026-12-13, 1-15)
      if (hadSession) sessionStorage.setItem('psbt_logout_reason', signOutReason(data?.detail))
      window.location.replace('/staff-login')
    }
  }

  // Build user-friendly error message
  const detail = data?.detail || getHttpErrorMessage(res.status)
  // Server messages are English; show them in the active language (pass-through in English).
  // 422s carry a list of field errors — Pydantic prefixes our own validator
  // messages with "Value error, ", which would otherwise miss the dictionary.
  const shown = typeof detail === 'string' ? tr(detail)
    : Array.isArray(detail) ? detail.map((d) => (d?.msg ? { ...d, msg: tr(String(d.msg).replace(/^Value error, /, '')) } : d))
    : detail
  throw new ApiError(res.status, shown)
}

// A short, plain reason for being signed out, from the server's 401 message (QA 2026-12-13, 1-15)
function signOutReason(detail) {
  const d = typeof detail === 'string' ? detail : ''
  if (/password change/i.test(d)) return 'Your password was changed. Please sign in with the new password.'
  if (/logged out/i.test(d)) return 'You were signed out. Please sign in again.'
  if (/inactive or not found/i.test(d)) return 'Your account is switched off. Please contact the Administrator.'
  return 'Your session has expired. Please sign in again.'
}

export const api = {
  get: (p) => request(p),
  post: (p, body, opts) => request(p, { method: 'POST', body, ...opts }),
  put: (p, body) => request(p, { method: 'PUT', body }),
  del: (p, body) => request(p, body === undefined ? { method: 'DELETE' } : { method: 'DELETE', body }),
}

// ── Endpoint helpers ────────────────────────────────────────────────────────
export const AuthAPI = {
  login: (username, password) => api.post('/auth/login', { username, password }, { auth: false }),
  verify2fa: (challenge_token, code) => api.post('/auth/verify-2fa', { challenge_token, code }, { auth: false }),
  me: () => api.get('/auth/me'),
  changePassword: (current_password, new_password) => api.post('/auth/change-password', { current_password, new_password }),
  // Ends the session on the server too (token revoked, HttpOnly cookie cleared)
  logout: () => api.post('/auth/logout'),
}

export const DevoteesAPI = {
  list: (params = {}) => api.get('/devotees' + qs(params)),
  lookup: (params = {}) => api.get('/devotees/lookup' + qs(params)),
  // Auction / Open Sale buyer box: devotees + outsiders who bought before (2026-11-27)
  buyerLookup: (params = {}) => api.get('/devotees/buyer-lookup' + qs(params)),
  stats: () => api.get('/devotees/stats'),
  get: (id) => api.get(`/devotees/${id}`),
  summary: (id) => api.get(`/devotees/${id}/summary`),
  history: (id) => api.get(`/devotees/${id}/history`),
  detail: (id) => api.get(`/devotees/${id}/detail`),
  create: (b) => api.post('/devotees', b),
  update: (id, b) => api.put(`/devotees/${id}`, b),
  remove: (id) => api.del(`/devotees/${id}`),
  addFamily: (id, b) => api.post(`/devotees/${id}/family`, b),
  removeFamily: (id, fid) => api.del(`/devotees/${id}/family/${fid}`),
}

export const PoojasAPI = {
  grouped: () => api.get('/poojas/grouped'),
  list: (params = {}) => api.get('/poojas' + qs(params)),
  admin: () => api.get('/poojas/admin'),
  stats: () => api.get('/poojas/stats'),
  get: (id) => api.get(`/poojas/${id}`),
  updatePlan: (planId, b) => api.put(`/poojas/plans/${planId}`, b),
  create: (b) => api.post('/poojas', b),
  update: (id, b) => api.put(`/poojas/${id}`, b),
  setActive: (id, active) => api.put(`/poojas/${id}/active`, { active }),
  remove: (id) => api.del(`/poojas/${id}`),
  // Festival Pricing - for Committee role
  allPlans: () => api.get('/poojas/plans/all'),
  updateCommitteeFee: (planId, fee) => api.put(`/poojas/plans/${planId}/committee-fee`, { fee }),
}

export const BookingsAPI = {
  list: (params = {}) => api.get('/bookings' + qs(params)),
  slotOptions: (params = {}) => api.get('/bookings/slot-options' + qs(params)),
  // Half-hour pooja lists a booking of this pooja time can go on (auto = the one it gets now)
  batchOptions: (params = {}) => api.get('/bookings/batch-options' + qs(params)),
  stats: () => api.get('/bookings/stats'),
  create: (b) => api.post('/bookings', b),
  // Optimized endpoint: combines create + payment in single call (for Counter)
  quickCreate: (b) => api.post('/bookings/quick-create', b),
  // Bulk optimized: process multiple cart items in single request
  bulkQuickCreate: (b) => api.post('/bookings/bulk-quick-create', b),
  lookup: (ticket) => api.get('/bookings/lookup' + qs({ ticket })),
  checkDuplicate: (params) => api.get('/bookings/check-duplicate' + qs(params)),
  activePlans: (params) => api.get('/bookings/active-plans' + qs(params)),
  complete: (id) => api.post(`/bookings/${id}/complete`),
  undoPerformed: (id) => api.post(`/bookings/${id}/undo-performed`),
  reschedule: (id, body) => api.post(`/bookings/${id}/reschedule`, body),
  cancel: (id, body = {}) => api.post(`/bookings/${id}/cancel`, body),
  remove: (id) => api.del(`/bookings/${id}`),
  eligibleToday: (params = {}) => api.get('/bookings/eligible/today' + qs(params)),
}

export const DonationsAPI = {
  list: (params = {}) => api.get('/donations' + qs(params)),
  stats: () => api.get('/donations/stats'),
  create: (b) => api.post('/donations', b),
  // Administrator only: soft-void with a mandatory reason (kept on the record + audit trail)
  void: (id, reason) => api.del(`/donations/${id}`, { reason }),
}

export const PoojaHistoryAPI = {
  list: (params = {}) => api.get('/pooja-history' + qs(params)),
  stats: () => api.get('/pooja-history/stats'),
  detail: (id) => api.get(`/pooja-history/${id}`),
}

export const DonationCategoriesAPI = {
  list: (params = {}) => api.get('/donation-categories' + qs(params)),
  stats: () => api.get('/donation-categories/stats'),
  create: (b) => api.post('/donation-categories', b),
  update: (id, b) => api.put(`/donation-categories/${id}`, b),
  remove: (id) => api.del(`/donation-categories/${id}`),
  reset: () => api.post('/donation-categories/reset'),
}

export const HundiAPI = {
  list: (params = {}) => api.get('/hundi' + qs(params)),
  stats: () => api.get('/hundi/stats'),
  officers: () => api.get('/hundi/officers'),                         // "Officer" picker (2026-12-11)
  create: (b) => api.post('/hundi', b),
  verify: (id) => api.put(`/hundi/${id}/verify`),
  reject: (id, b) => api.put(`/hundi/${id}/reject`, b),
  deposit: (id, b) => api.put(`/hundi/${id}/deposit`, b),
  depositAccount: () => api.get('/hundi/deposit-account'),   // Settings → Bank Details, masked
  store: (id, b) => api.put(`/hundi/${id}/store`, b),
  resubmit: (id, b) => api.put(`/hundi/${id}/resubmit`, b),
  void: (id, reason) => api.del(`/hundi/${id}`, { reason }),   // Administrator, before verification
  setup: () => api.get('/hundi/setup'),                        // linked committee logins, store locations
}
export const AuctionAPI = {
  list: (params = {}) => api.get('/auctions' + qs(params)),
  stats: () => api.get('/auctions/stats'),
  create: (b) => api.post('/auctions', b),
  update: (id, b) => api.put(`/auctions/${id}`, b),
  remove: (id) => api.del(`/auctions/${id}`),
  // the committee member present (or the Administrator) approves / rejects the RESULT (2026-12-10)
  verify: (id) => api.post(`/auctions/${id}/verify`),
  reject: (id, reason) => api.post(`/auctions/${id}/reject`, { reason }),
  members: () => api.get('/auctions/members'),
  officers: () => api.get('/auctions/officers'),                     // "Officer" picker (2026-12-11)                       // "member present" picker
  payment: (id, b) => api.post(`/auctions/${id}/payment`, b),
  edit: (id, b) => api.put(`/auctions/${id}/edit`, b),
  reauction: (id, b) => api.post(`/auctions/${id}/reauction`, b),
  createStock: (b) => api.post('/auctions/stock', b),
  lotResult: (id, b) => api.put(`/auctions/${id}/lot-result`, b),
  salePayment: (id, sid, b) => api.post(`/auctions/${id}/sales/${sid}/payment`, b),
  notPaid: (id, reason) => api.post(`/auctions/${id}/not-paid`, { reason }),          // Administrator
  saleNotPaid: (id, sid, reason) => api.post(`/auctions/${id}/sales/${sid}/not-paid`, { reason }),
}

// Stores & Inventory — tagged pieces, locations, manual entries
export const StoresAPI = {
  categories: () => api.get('/stores/categories'),
  locations: () => api.get('/stores/locations'),
  createLocation: (b) => api.post('/stores/locations', b),
  updateLocation: (id, b) => api.put(`/stores/locations/${id}`, b),
  pending: () => api.get('/stores/pending'),
  pendingCount: () => api.get('/stores/pending/count'),
  unsold: (params = {}) => api.get('/stores/unsold' + qs(params)),
  unsoldCount: () => api.get('/stores/unsold/count'),
  openSale: (params = {}) => api.get('/stores/open-sale' + qs(params)),
  openSaleSales: (params = {}) => api.get('/stores/open-sale/sales' + qs(params)),
  openSaleCount: () => api.get('/stores/open-sale/count'),
  moveToOpenSale: (b) => api.post('/stores/open-sale/move', b),
  openSalePrice: (id, price) => api.put(`/stores/open-sale/${id}/price`, { price }),
  openSaleBack: (id) => api.post(`/stores/open-sale/${id}/back`),
  openSaleSell: (id, b) => api.post(`/stores/open-sale/${id}/sell`, b),
  source: (type, id) => api.get(`/stores/source/${type}/${id}`),
  tag: (b) => api.post('/stores/tag', b),
  items: (params = {}) => api.get('/stores/items' + qs(params)),
  itemsByType: (params = {}) => api.get('/stores/items/by-type' + qs(params)),   // Stock Register "By item"
  summary: (params = {}) => api.get('/stores/summary' + qs(params)),
  activity: (limit = 10) => api.get('/stores/activity' + qs({ limit })),
  item: (key) => api.get(`/stores/items/${encodeURIComponent(key)}`),
  move: (id, b) => api.post(`/stores/items/${id}/move`, b),
  writeOff: (id, reason, pieces, committee_member_id) => api.post(`/stores/items/${id}/write-off`, { reason, committee_member_id, ...(pieces ? { pieces } : {}) }),
  reportMissing: (id, reason, pieces) => api.post(`/stores/items/${id}/missing`, { reason, ...(pieces ? { pieces } : {}) }),
  place: (b) => api.post('/stores/items/place', b),
  awaitingCount: () => api.get('/stores/awaiting/count'),
  dayClosing: (date) => api.get('/stores/day-closing' + qs({ date })),
  closeDay: (b) => api.post('/stores/day-closing/close', b),
  reopenDay: (b) => api.post('/stores/day-closing/reopen', b),
  dayClosingHistory: () => api.get('/stores/day-closing/history'),
  // Issue & Return register
  issueMeta: () => api.get('/stores/issue/meta'),
  issueSummary: () => api.get('/stores/issue/summary'),
  issueCount: () => api.get('/stores/issue/count'),
  issueSlips: (params = {}) => api.get('/stores/issue' + qs(params)),
  issueSlip: (id) => api.get(`/stores/issue/${id}`),
  issue: (b) => api.post('/stores/issue', b),
  returnIssue: (id, b) => api.post(`/stores/issue/${id}/return`, b),
  // Missing Items
  missing: (params = {}) => api.get('/stores/missing' + qs(params)),
  missingSummary: () => api.get('/stores/missing/summary'),
  missingCount: () => api.get('/stores/missing/count'),
  markFound: (id, b) => api.post(`/stores/missing/${id}/found`, b),
  reportLost: (id, reason, committee_member_id) => api.post(`/stores/missing/${id}/report-lost`, { reason, committee_member_id }),
  approveLost: (id) => api.post(`/stores/missing/${id}/approve`),
  rejectLost: (id, reason) => api.post(`/stores/missing/${id}/reject`, { reason }),
  // Receive at store: count a counter receipt in before tagging; shortages
  correctItem: (id, b) => api.put(`/stores/items/${id}/correct`, b),
  setDeityUsed: (id, b) => api.put(`/stores/items/${id}/deity-used`, b),
  deityUsedSummary: (params = {}) => api.get('/stores/deity-used/summary' + qs(params)),
  receiveSummary: () => api.get('/stores/receive/summary'),
  shortages: (params = {}) => api.get('/stores/receive/shortages' + qs(params)),
  receive: (donationId, b) => api.post(`/stores/receive/${donationId}`, b),
  receiveRest: (donationId, b) => api.post(`/stores/receive/${donationId}/rest`, b),
  closeShortage: (receiptId, note) => api.post(`/stores/receive/receipt/${receiptId}/close-short`, { note }),
  receiveHundi: (hundiId, b) => api.post(`/stores/receive/hundi/${hundiId}`, b),
  receiveHundiRest: (hundiId, b) => api.post(`/stores/receive/hundi/${hundiId}/rest`, b),
  manual: (params = {}) => api.get('/stores/manual' + qs(params)),
  createManual: (b) => api.post('/stores/manual', b),
  verifyManual: (id) => api.post(`/stores/manual/${id}/verify`),
  rejectManual: (id, reason) => api.post(`/stores/manual/${id}/reject`, { reason }),
  consumables: (params = {}) => api.get('/stores/consumables' + qs(params)),   // date_from + date_to: period figures
  report: (params) => api.get('/stores/report' + qs(params)),
  reportDetail: (params) => api.get('/stores/report/detail' + qs(params)),
  // Stock Reports in the Reports style (2026-12-12)
  stockReportsCatalog: () => api.get('/stores/reports/catalog'),
  stockReportsGenerate: (params) => api.get('/stores/reports/generate' + qs(params)),
  expectedAt: (location_id) => api.get('/stores/checks/expected' + qs({ location_id })),
  recordCheck: (b) => api.post('/stores/checks', b),
  checks: (params = {}) => api.get('/stores/checks' + qs(params)),
  ledger: (cid) => api.get(`/stores/consumables/${cid}/ledger`),
  consumableHistory: (params = {}) => api.get('/stores/consumables/history' + qs(params)),
  recordUse: (b) => api.post('/stores/consumables/use', b),
  moveConsumable: (b) => api.post('/stores/consumables/move', b),
  useSlip: (id) => api.get(`/stores/consumables/use/${id}`),
  cancelUse: (id, reason) => api.post(`/stores/consumables/use/${id}/cancel`, { reason }),
  setConsumablesStart: (start_date) => api.put('/stores/consumables/start-date', { start_date }),
  // Physical count (2026-11-15): a shortage waits for a committee member
  countStock: (cid, b) => api.post(`/stores/consumables/${cid}/count`, b),
  countPending: () => api.get('/stores/consumables/count/pending'),
  approveShortage: (id) => api.post(`/stores/consumables/use/${id}/approve`),
  rejectShortage: (id, reason) => api.post(`/stores/consumables/use/${id}/reject`, { reason }),
  // Batches & expiry (consumables)
  batches: (params = {}) => api.get('/stores/consumables/batches' + qs(params)),
  expiryCount: () => api.get('/stores/consumables/expiry/count'),
  setBatchExpiry: (kind, id, expiry_date) => api.put(`/stores/consumables/batches/${kind}/${id}/expiry`, { expiry_date }),
  writeOffExpired: (cid, b) => api.post(`/stores/consumables/${cid}/write-off-expired`, b),
}

export const RefundsAPI = {
  list: (params = {}) => api.get('/refunds' + qs(params)),
  create: (b) => api.post('/refunds', b),
}
export const AnnadanamAPI = {
  list: (params = {}) => api.get('/annadanam' + qs(params)),
  stats: () => api.get('/annadanam/stats'),
  create: (b) => api.post('/annadanam', b),
  void: (id, reason) => api.del(`/annadanam/${id}`, { reason }),   // Administrator, with a reason
}

export const UsersAPI = {
  list: () => api.get('/users'),
  meta: () => api.get('/users/meta'),
  stats: () => api.get('/users/stats'),
  create: (b) => api.post('/users', b),
  update: (id, b) => api.put(`/users/${id}`, b),
  totp: (id) => api.get(`/users/${id}/totp`),
  remove: (id) => api.del(`/users/${id}`),
}


export const RolesAPI = {
  list: () => api.get('/roles'),
  catalog: () => api.get('/roles/catalog'),
  stats: () => api.get('/roles/stats'),
  get: (id) => api.get(`/roles/${id}`),
  create: (b) => api.post('/roles', b),
  update: (id, b) => api.put(`/roles/${id}`, b),
}

export const PoojarisAPI = {
  list: () => api.get('/poojaris'),
  master: (params = {}) => api.get('/poojaris/master' + qs(params)),
  stats: () => api.get('/poojaris/stats'),
  create: (b) => api.post('/poojaris', b),
  update: (id, b) => api.put(`/poojaris/${id}`, b),
  remove: (id) => api.del(`/poojaris/${id}`),
  schedule: (day) => api.get('/poojaris/schedule' + qs({ day })),
  queue: (params = {}) => api.get('/poojaris/queue' + qs(params)),
  hourly: (params = {}) => api.get('/poojaris/hourly' + qs(params)),
  // Print & Send a half-hour list to the poojari (Counter Staff / Admin); Undo is Admin only
  completeDue: (body = {}) => api.post('/poojaris/queue/complete-due', body),
  assign: (booking_id, poojari_id) => api.post('/poojaris/assign', { booking_id, poojari_id }),
  setPerformer: (booking_id, performed_on, poojari_id) => api.post('/poojaris/performer', { booking_id, performed_on, poojari_id }),
  assignBulk: (booking_ids, poojari_id) => api.post('/poojaris/assign-bulk', { booking_ids, poojari_id }),
}

// ── Configurable masters ──
const crud = (base) => ({
  list: (params = {}) => api.get(base + qs(params)),
  stats: () => api.get(base + '/stats'),
  create: (b) => api.post(base, b),
  update: (id, b) => api.put(`${base}/${id}`, b),
  remove: (id) => api.del(`${base}/${id}`),
})
export const AuctionItemsAPI = crud('/auction-items')
export const HundiItemsAPI = crud('/hundi-items')
export const WasteMaterialsAPI = crud('/waste-materials')
export const CommitteeAPI = crud('/committee')
// Active members for the "committee member to approve" picker (+ has_login) — every approval form (2026-12-10)
export const CommitteeApproversAPI = { list: () => api.get('/committee/approvers') }
// Festival poojas' seasons (read-only; set in Pooja Master since 2026-12-10)
export const FestivalsAPI = { list: (params = {}) => api.get('/festivals' + qs(params)) }
export const VendorsAPI = {
  list: (params = {}) => api.get('/waste/vendors/master' + qs(params)),
  stats: () => api.get('/waste/vendors/stats'),
  create: (b) => api.post('/waste/vendors', b),
  update: (id, b) => api.put(`/waste/vendors/${id}`, b),
  remove: (id) => api.del(`/waste/vendors/${id}`),
}

export const SchedulesAPI = {
  list: (params = {}) => api.get('/schedules' + qs(params)),
  stats: () => api.get('/schedules/stats'),
  overlaps: (params = {}) => api.get('/schedules/overlaps' + qs(params)),
  create: (b) => api.post('/schedules', b),
  update: (id, b) => api.put(`/schedules/${id}`, b),
  remove: (id) => api.del(`/schedules/${id}`),
}

export const WasteAPI = {
  vendors: () => api.get('/waste/vendors'),
  createVendor: (b) => api.post('/waste/vendors', b),
  stats: () => api.get('/waste/stats'),
  sales: (params = {}) => api.get('/waste/sales' + qs(params)),
  createSale: (b) => api.post('/waste/sales', b),
  removeSale: (id, reason) => api.del(`/waste/sales/${id}`, { reason }),   // Administrator void, reason required (QA 4-9)
  verify: (id, b = {}) => api.put(`/waste/sales/${id}/verify`, b),
  reject: (id, b) => api.put(`/waste/sales/${id}/reject`, b),
}

export const TranslateAPI = {
  provider: () => api.get('/translate/provider'),
  translate: (texts, target = 'te') => api.post('/translate', { texts, target }),
}

// ── Public informational site (no auth required) ──
export const PublicAPI = {
  site: () => request('/public/site', { auth: false }),
  // Upcoming Pournami days (almanac engine, TTD panchangam) for the devotee site
  almanac: () => request('/public/almanac', { auth: false }),
}

export const DashboardAPI = { get: (params = {}) => api.get('/dashboard' + qs(params)) }
export const ReportsAPI = {
  summary: (params = {}) => api.get('/reports/summary' + qs(params)),
  catalog: () => api.get('/reports/catalog'),
  generate: (params = {}) => api.get('/reports/generate' + qs(params)),
}
export const SettingsAPI = {
  get: () => api.get('/settings'),
  config: () => api.get('/settings/config'),
  update: (b) => api.put('/settings', b),
}
export const AuditAPI = {
  list: (limit = 100) => api.get(`/audit?limit=${limit}`),
  search: (params = {}) => api.get('/audit/search' + qs(params)),
  stats: () => api.get('/audit/stats'),
  recordExport: (b) => api.post('/audit/export', b),   // a Download / Print, for the Audit Trail
}
export const DailyClosingAPI = {
  summary: (day) => api.get('/daily-closing/summary' + qs(day ? { day } : {})),
  stats: () => api.get('/daily-closing/stats'),
  list: () => api.get('/daily-closing'),
  close: (b) => api.post('/daily-closing/close', b),
  reopen: (b) => api.post('/daily-closing/reopen', b),
}
export const BackupAPI = {
  list: () => api.get('/backups'),
  stats: () => api.get('/backups/stats'),
  create: () => api.post('/backups', {}),
  download: (id) => `${API_BASE}/backups/${id}/download`,
  validate: (snapshot) => api.post('/backups/validate', { snapshot }),
  restore: (snapshot) => api.post('/backups/restore', { snapshot, confirm: true }),
}
export const NotificationsAPI = {
  config: () => api.get('/notifications/config'),
  updateConfig: (b) => api.put('/notifications/config', b),
  stats: () => api.get('/notifications/stats'),
  logs: (params = {}) => api.get('/notifications/logs' + qs(params)),
  templates: () => api.get('/notifications/templates'),
  test: (b) => api.post('/notifications/test', b),
}

// Pournami days from the almanac engine — the one source for Counter, Advance
// Booking and Calendar. Every computed day is published (2026-12-10: no review step).
export const AlmanacAPI = {
  pournamis: (from, to) => api.get('/almanac' + qs({ from, to })),
  days: (from, to, event_type = 'all') => api.get('/almanac' + qs({ from, to, event_type })),
}

export const AnalyticsAPI = {
  trends: (params = {}) => api.get('/analytics/trends' + qs(params)),
  breakdown: (params = {}) => api.get('/analytics/breakdown' + qs(params)),
  comparison: (params = {}) => api.get('/analytics/comparison' + qs(params)),
  top: (params = {}) => api.get('/analytics/top' + qs(params)),
  paymentModes: (params = {}) => api.get('/analytics/payment-modes' + qs(params)),
  hundiFunnel: (params = {}) => api.get('/analytics/hundi-funnel' + qs(params)),
  summary: (params = {}) => api.get('/analytics/summary' + qs(params)),
}

export const PanchangamAPI = {
  status: () => api.get('/panchangam/status'),
  today: () => api.get('/panchangam/today'),
  date: (dt) => api.get(`/panchangam/date/${dt}`),
  month: (year, month) => api.get(`/panchangam/month/${year}/${month}`),
  range: (start, end) => api.get('/panchangam/range' + qs({ start, end })),
}


function qs(params) {
  const s = new URLSearchParams(
    Object.entries(params).filter(([, v]) => v !== '' && v !== undefined && v !== null),
  ).toString()
  return s ? `?${s}` : ''
}

// ── Staff alerts (header bell) — live over Server-Sent Events ──
// The stream is read with fetch() (not EventSource) so the normal login header goes with it.
export const AlertsAPI = {
  list: (limit = 30) => api.get(`/alerts?limit=${limit}`),
  read: (ids = null, category = null) => api.post('/alerts/read', { ids, category }),
  page: (p = {}) => api.get('/alerts/page' + qs(p)),
  /** Open the live stream; calls onEvent(name, data) per event. Resolves when the stream ends
   *  (server closes / network drop / signal aborted); rejects with ApiError(401) when logged out. */
  async stream({ after, signal, onEvent }) {
    const headers = { Accept: 'text/event-stream' }
    if (getToken()) headers.Authorization = `Bearer ${getToken()}`
    const res = await fetch(`${API_BASE}/alerts/stream${after != null ? `?after=${after}` : ''}`,
      { headers, credentials: 'include', signal, cache: 'no-store' })
    if (!res.ok || !res.body) throw new ApiError(res.status, `stream ${res.status}`)
    const reader = res.body.getReader()
    const dec = new TextDecoder()
    let buf = ''
    for (;;) {
      const { value, done } = await reader.read()
      if (done) return
      buf += dec.decode(value, { stream: true }).replace(/\r\n/g, '\n')
      let i
      while ((i = buf.indexOf('\n\n')) >= 0) {
        const block = buf.slice(0, i); buf = buf.slice(i + 2)
        let name = 'message'; const data = []
        for (const line of block.split('\n')) {
          if (line.startsWith('event:')) name = line.slice(6).trim()
          else if (line.startsWith('data:')) data.push(line.slice(5).trimStart())
        }
        if (data.length) { try { onEvent(name, JSON.parse(data.join('\n'))) } catch { /* bad event */ } }
      }
    }
  },
}
