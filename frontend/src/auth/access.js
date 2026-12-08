// Central access map for the admin back-office — the single source of truth for
// both the sidebar (AdminLayout) and the route guards (App.jsx). Keys are the
// route segment after "/admin/" (e.g. "donation-master"); the dashboard index
// and any unlisted screen are open to every signed-in staff member.
//
// Rules:
//   module    — the backend module the screen needs (mirrors security.MODULES /
//               RequireModule on the API, so the UI never offers a screen the
//               API will reject).
//   adminOnly — configuration / master-data screens restricted to Administrator
//               regardless of module. The requirement doc frames every master as
//               admin configuration ("Configurable poojas / plans / fees / …"),
//               and the backend's module vocabulary is too coarse to separate
//               "operate" from "configure" (e.g. Donation Master sits behind the
//               same Donations module counter staff use to record a donation).
//               adminOnly closes that gap on the client; the matching API
//               write-hardening is tracked as a follow-up.
//   roles     — role-specific workflow screens: only these roles (plus
//               Administrator) see them, even if other roles hold the module.
//               Used to give the Poojari its own queue/verify screens and to keep
//               the counter's booking screens off the Poojari's menu — both roles
//               hold the Bookings module, but their screens differ.
export const ACCESS = {
  // ── Dashboard ('' = the /admin index) ──
  // The money dashboard is meaningless to a Poojari — /admin already redirects
  // them to My Poojas, so showing a "Dashboard" nav entry that appears to do
  // nothing is a UX trap. Hide it for them. Counter Staff should use the
  // Counter module directly (Client UAT requirement).
  '': { roles: ['Accountant', 'Committee'] },

  // ── Transactional screens (visible to any role holding the module) ──
  devotees: { module: 'Devotees' },
  // Accountant: view-only list (backend grants no Bookings write) — no Advance Booking.
  bookings: { module: 'Bookings', roles: ['Counter Staff', 'Accountant'] },
  'bookings/new': { module: 'Bookings', roles: ['Counter Staff'] },   // Advance Booking wizard
  'pooja-history': { module: 'Bookings', roles: ['Counter Staff'] },
  calendar: { module: 'Bookings', excludeRoles: ['Counter Staff', 'Accountant'] },
  // Accountant and Committee keep the Counter module (view-only Waste Sales and
  // waste-sale verification, refunds in Daily Closing) but not the billing screen:
  // whoever reconciles or approves the cash must not collect it.
  counter: { module: 'Counter', excludeRoles: ['Accountant', 'Committee'] },
  donations: { module: 'Donations' },
  hundi: { module: 'Hundi' },
  annadanam: { module: 'Annadanam' },
  // The Committee opens Other Sales to verify / reject even without the Counter module
  'waste-sales': { module: 'Counter', alsoRoles: ['Committee'] },
  auction: { module: 'Auction' },
  reports: { module: 'Reports' },
  analytics: { module: 'Reports' },
  'daily-closing': { module: 'Reports' },
  audit: { module: 'Audit' },

  // ── Stores & Inventory (Stores module: Counter Staff, Committee, Accountant) ──
  // Counter Staff only view stock (client, 2026-11-27): Stock Register, Consumable Stock, Item Tracker,
  // and their billing — Unsold Items (auctions) and Open Sale. Store work screens are hidden.
  'stores/register': { module: 'Stores' },
  'stores/pending': { module: 'Stores', excludeRoles: ['Counter Staff'] },
  'stores/consumables': { module: 'Stores' },
  'stores/unsold': { module: 'Stores' },
  'stores/open-sale': { module: 'Stores' },
  'stores/sold': { module: 'Stores' },   // Open Sale's sales (2026-12-07)
  'stores/report': { module: 'Stores', excludeRoles: ['Counter Staff'] },
  'stores/report/consumables': { module: 'Stores', excludeRoles: ['Counter Staff'] },
  'stores/manual': { module: 'Stores', excludeRoles: ['Counter Staff'] },
  'stores/item': { module: 'Stores' },
  // Store Locations: Administrator + Stores Officer (backend: RequireRole(STORES_OFFICER))
  'stores/locations': { roles: ['Stores Officer'] },
  // Stores Overview: the Stores Officer's landing page
  'stores/overview': { module: 'Stores', roles: ['Stores Officer'] },
  // Stores Day Closing: Stores Officer + Administrator close it; Committee and Accountant view / print
  'stores/day-closing': { module: 'Stores', roles: ['Stores Officer', 'Committee', 'Accountant'] },
  // Issue & Return (issue/return: Stores Officer + Admin; others view) · Missing Items (Committee decides lost)
  'stores/issue': { module: 'Stores', excludeRoles: ['Counter Staff'] },
  'stores/missing': { module: 'Stores', excludeRoles: ['Counter Staff'] },
  // Purchase Requests (Stores Officer raises, Committee approves, Accountant views) · Valuables
  // Statement (view / print) · Festival Kits (Stores Officer works, Committee views)

  // ── Poojari workflow screens (Poojari + Administrator) ──
  'my-poojas': { module: 'Bookings', roles: ['Poojari'] },
  'verify-ticket': { module: 'Bookings', roles: ['Poojari'] },

  // ── Masters / configuration (Administrator only) ──
  'pooja-master': { adminOnly: true },
  'poojari-schedule': { adminOnly: true },
  'poojari-master': { adminOnly: true },
  'donation-master': { adminOnly: true },
  'hundi-items': { adminOnly: true },
  'auction-items': { adminOnly: true },
  vendors: { adminOnly: true },
  'waste-materials': { adminOnly: true },
  // Committee Member Master (members + festival pricing): Administrator only (client, 2026-11-26) —
  // the committee gives the festival price to the Administrator, who enters it here
  committee: { adminOnly: true },
  festivals: { adminOnly: true },
  almanac: { adminOnly: true },   // Pournami & festival days — yearly review against TTD
  settings: { adminOnly: true },
  users: { adminOnly: true },
  roles: { adminOnly: true },
  backup: { adminOnly: true },
  notifications: { adminOnly: true },
  // Alerts (live bell history): every signed-in role sees its own alerts
  alerts: {},
}

export function isAdminRole(user) {
  return !!user && ['Admin', 'Administrator'].includes(user.role)
}

// The "/admin/…" screen key for a nav target, e.g. "/admin/bookings" → "bookings"
// and "/admin" → "" (the dashboard).
export function keyOf(to) {
  return (to || '').replace(/^\/admin\/?/, '')
}

// Can this user reach the given screen key? Administrators reach everything;
// unlisted keys (dashboard, notifications) are open to any signed-in staff.
export function canAccessKey(user, key) {
  if (!user) return false
  if (isAdminRole(user)) return true
  const rule = ACCESS[key]
  if (!rule) return true
  if (rule.adminOnly) return false
  if (rule.alsoRoles && rule.alsoRoles.includes(user.role)) return true
  if (rule.excludeRoles && rule.excludeRoles.includes(user.role)) return false
  if (rule.roles && !rule.roles.includes(user.role)) return false
  if (rule.module && !(user.modules || '').split(',').map((m) => m.trim()).includes(rule.module)) return false
  return true
}
