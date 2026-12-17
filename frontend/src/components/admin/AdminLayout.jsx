import React, { useState, useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { Outlet, NavLink, useNavigate, useLocation } from 'react-router-dom'
import {
  LayoutDashboard, Users as UsersIcon, Flame, HandHeart, Landmark, Gavel,
  Recycle, FileBarChart, ShieldCheck, Settings as SettingsIcon,
  Menu, LogOut, Bell, Calendar, Clock, ChevronDown, ChevronRight, ChevronLeft, KeyRound, Wallet,
  Receipt, ClipboardList, ScanLine, TrendingUp, Boxes,
  Tag, Droplets, FilePlus2, Undo2, Store, ClipboardCheck, History, MapPin, CalendarCheck, ArrowRightLeft, SearchX,
  ShoppingCart, PackageOpen, Coins, Sparkles,
} from 'lucide-react'
import { useAuth } from '../../auth/AuthContext.jsx'
import { canAccessKey, keyOf } from '../../auth/access.js'
import { useLang, T, tr, clock12, personName, initialsOf, getLang } from '../../i18n/LanguageContext.jsx'
import { getFontScale, setFontScale } from '../../lib/fontScale.js'
import ChangePasswordModal from './ChangePasswordModal.jsx'
import AlertBell from './AlertBell.jsx'
import { useAlertUnread } from '../../lib/alerts.js'
import { StoresAPI } from '../../api/client.js'
import { PAGE_SCROLL_ID } from '../../lib/scrollTop.js'
import { useTempleName } from '../../lib/templeName.js'
import { storesSectionsFor, entryActive } from '../../lib/storesMenu.js'

// Stores & Inventory badges: donations / custodies still waiting for ID tagging, and pieces
// that came back unsold. Refreshed on every page change and whenever stock changes
// ('stores:changed'), so neither can be forgotten.
const PENDING_TO = '/admin/stores/pending'
const UNSOLD_TO = '/admin/stores/unsold'
const OPEN_SALE_TO = '/admin/stores/open-sale'
const REGISTER_TO = '/admin/stores/register'   // badge: pieces tagged but not yet placed
const ISSUE_TO = '/admin/stores/issue'         // red badge: issued pieces past their return date
const MISSING_TO = '/admin/stores/missing'     // red badge: open missing cases
const CONSUMABLES_TO = '/admin/stores/consumables'   // red badge: batches expiring within 7 days (or expired)
const RED_BADGES = new Set([ISSUE_TO, MISSING_TO, CONSUMABLES_TO])
// The client does not want the count badges on the Stores & Inventory menu (2026-11-10).
// false = no badges and no count requests; set true to bring them back.
const SHOW_STORES_BADGES = false
function useStoresBadges(user, pathname) {
  const [counts, setCounts] = useState({})
  const allowed = SHOW_STORES_BADGES && canAccessKey(user, keyOf(REGISTER_TO))   // any Stores user (Counter has no Receive & Tag)
  useEffect(() => {
    if (!allowed) return undefined
    let alive = true
    const load = () => Promise.all([StoresAPI.pendingCount().catch(() => null), StoresAPI.unsoldCount().catch(() => null),
      StoresAPI.openSaleCount().catch(() => null), StoresAPI.awaitingCount().catch(() => null),
      StoresAPI.issueCount().catch(() => null), StoresAPI.missingCount().catch(() => null),
      StoresAPI.expiryCount().catch(() => null)])
      .then(([p, u, o, a, i, m, e]) => alive && setCounts({ [PENDING_TO]: p?.total || 0, shortages: p?.shortages || 0, [UNSOLD_TO]: u?.total || 0, [OPEN_SALE_TO]: o?.total || 0,
        [REGISTER_TO]: a?.total || 0, [ISSUE_TO]: i?.overdue || 0, [MISSING_TO]: m?.total || 0,
        [CONSUMABLES_TO]: e?.total || 0 }))
    load()
    window.addEventListener('stores:changed', load)
    return () => { alive = false; window.removeEventListener('stores:changed', load) }
  }, [allowed, pathname])
  return allowed ? counts : {}
}
// Receive & Tag turns red while a receive shortage is open
const isRed = (to, counts) => RED_BADGES.has(to) || (to === PENDING_TO && counts.shortages > 0)
const badgeTitle = (to, t, counts = {}) => (to === PENDING_TO && counts.shortages > 0 ? `${counts.shortages} ${t('shortage(s) open')}` : to === UNSOLD_TO ? t('Unsold pieces in store') : to === OPEN_SALE_TO ? t('Pieces on Open Sale')
  : to === REGISTER_TO ? t('Awaiting placement') : to === ISSUE_TO ? t('Overdue returns')
  : to === MISSING_TO ? t('Waiting for approval') : to === CONSUMABLES_TO ? t('Expiring soon')
  : t('Waiting to be tagged'))
const Badge = ({ n, title, red }) => (n > 0
  ? <span title={title} className={`shrink-0 min-w-[1.25rem] h-5 px-1.5 rounded-full text-[0.6875rem] font-bold grid place-items-center ${red ? 'bg-red-500 text-white' : 'bg-gold-400 text-maroon-900'}`}>{n}</span>
  : null)

// Icons-only sidebar (UI audit 2026-12-16, item 4): the waiting count shows as a dot on the icon (the number is in the
// tooltip), and a tooltip shows on mouse hover AND keyboard focus — the browser's own title tooltip never shows on focus.
const Dot = ({ n, red }) => (n > 0
  ? <span aria-hidden="true" className={`absolute top-1 right-1.5 w-2 h-2 rounded-full ring-2 ring-maroon-800 ${red ? 'bg-red-500' : 'bg-gold-400'}`} />
  : null)
function useIconTips(collapsed) {
  const [tip, setTip] = useState(null)
  useEffect(() => { if (!collapsed) setTip(null) }, [collapsed])
  const props = (text) => (collapsed ? {
    onMouseEnter: (e) => setTip({ text, top: e.currentTarget.getBoundingClientRect() }),
    onFocus: (e) => setTip({ text, top: e.currentTarget.getBoundingClientRect() }),
    onMouseLeave: () => setTip(null),
    onBlur: () => setTip(null),
  } : {})
  // rendered on <body>: the sidebar's transform would otherwise trap and clip a fixed tooltip
  const node = tip && createPortal(
    <div role="tooltip" className="fixed z-[70] pointer-events-none max-w-[18rem] rounded-md bg-maroon-900 text-cream text-[0.8125rem] leading-snug px-2.5 py-1.5 shadow-lg ring-1 ring-gold-400/40"
      style={{ left: tip.top.right + 8, top: tip.top.top + tip.top.height / 2, transform: 'translateY(-50%)' }}>
      {tip.text}
    </div>, document.body)
  return [props, node]
}
const tipText = (label, n, what) => (n > 0 ? `${label} · ${n} ${what}` : label)

// Stores & Inventory: one menu definition for every role (lib/storesMenu.js), in the order
// the work happens. The Store Manager gets it as a flat menu under small headings — everything
// one click away; everyone else gets it as the "Stores & Inventory" group, with the same headings.
// Badges on a merged entry (tabs) add up its tabs.
const entryBadge = (entry, badgeFor) => entry.match.reduce((sum, to) => sum + badgeFor(to), 0)
const entryRed = (entry, counts, badgeFor) => entry.match.some((to) => badgeFor(to) > 0 && isRed(to, counts))
const entryBadgeTitle = (entry, t, counts, badgeFor) => badgeTitle(entry.match.find((to) => badgeFor(to) > 0) || entry.to, t, counts)

const NAV = [
  { to: '/admin', label: tr('Dashboard'), icon: LayoutDashboard, end: true },
  { to: '/admin/counter', label: tr('Counter Billing'), icon: Receipt },
  { to: '/admin/my-poojas', label: tr('Pooja Queue'), poojariLabel: tr('My Poojas'), icon: ClipboardList },
  { to: '/admin/verify-ticket', label: tr('Verify Ticket'), icon: ScanLine },
  { to: '/admin/alerts', label: tr('Alerts'), icon: Bell, alerts: true },   // every role; red unread badge
  { to: '/admin/devotees', label: tr('Devotee Management'), icon: UsersIcon },
  {
    label: tr('Pooja Management'), icon: Flame,
    children: [
      { to: '/admin/bookings', label: tr('Bookings') },
      { to: '/admin/pooja-master', label: tr('Pooja Master') },
      { to: '/admin/poojari-schedule', label: tr('Poojari Schedule') },
      { to: '/admin/poojari-master', label: tr('Poojari Master') },
      { to: '/admin/pooja-history', label: tr('Pooja History') },
      { to: '/admin/calendar', label: tr('Calendar') },
    ],
  },
  {
    label: tr('Donation Management'), icon: HandHeart,
    children: [
      { to: '/admin/donations', label: tr('Donations') },
      { to: '/admin/donation-master', label: tr('Donation Master') },
    ],
  },
  {
    label: tr('Hundi Management'), icon: Landmark,
    children: [
      { to: '/admin/hundi', label: tr('Hundi Collections') },
      { to: '/admin/hundi-items', label: tr('Hundi Item Master') },
    ],
  },
  {
    label: tr('Auction Management'), icon: Gavel,
    children: [
      { to: '/admin/auction', label: tr('Auctions') },
      { to: '/admin/auction-items', label: tr('Auction Item Master') },
    ],
  },
  { label: tr('Stores & Inventory'), icon: Boxes, stores: true },
  {
    label: tr('Other Material Sales'), icon: Recycle,
    children: [
      { to: '/admin/waste-sales', label: tr('Other Sales') },
      { to: '/admin/vendors', label: tr('Vendor Master') },
      { to: '/admin/waste-materials', label: tr('Other Material Master') },
    ],
  },
  { to: '/admin/reports', label: tr('Reports'), icon: FileBarChart },
  { to: '/admin/analytics', label: tr('Analytics & Trends'), icon: TrendingUp },
  { to: '/admin/daily-closing', label: tr('Daily Closing'), icon: Wallet },
  { to: '/admin/users', label: tr('User Management'), icon: ShieldCheck },
  { to: '/admin/roles', label: tr('Role & Access'), icon: KeyRound },
  {
    label: tr('Settings'), icon: SettingsIcon,
    children: [
      { to: '/admin/settings', label: tr('System Settings') },
      { to: '/admin/notifications', label: tr('SMS / Email Settings') },
      { to: '/admin/audit', label: tr('Audit Trail') },
      { to: '/admin/backup', label: tr('Backup & Restore') },
    ],
  },
]

const todayLabel = () =>
  new Date().toLocaleDateString('en-GB', { timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', year: 'numeric', weekday: 'short' })
    .replace(/[A-Za-z]{3,}/g, (w) => tr(w))
const timeLabel = () =>
  clock12(new Date().toLocaleTimeString('en-US', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', second: '2-digit' }))

// Live clock hook - updates every second
function useLiveClock() {
  const [time, setTime] = useState(timeLabel)
  useEffect(() => {
    const timer = setInterval(() => setTime(timeLabel()), 1000)
    return () => clearInterval(timer)
  }, [])
  return time
}

function FontSizeToggle() {
  const [level, setLevel] = useState(getFontScale())
  const pick = (l) => setLevel(setFontScale(l))
  const btn = (l, node, title) => (
    <button onClick={() => pick(l)} title={tr(title)} aria-label={tr(title)}
      className={`px-2 py-1 leading-none outline-none transition-none ${level === l ? 'bg-[#D4AF37] text-[#4A0515]' : 'text-[#FFF1C7] hover:bg-white/10 active:bg-[#D4AF37] active:text-[#4A0515]'}`}>
      {node}
    </button>
  )
  return (
    <div className="inline-flex items-stretch rounded-full border border-[#D4AF37] overflow-hidden font-bold">
      {btn('small', <span className="text-[0.625rem]">{getLang() === 'te' ? 'అ−' : 'A−'}</span>, 'Smaller text')}
      {btn('normal', <span className="text-[0.8125rem]">{getLang() === 'te' ? 'అ' : 'A'}</span>, 'Default text size')}
      {btn('large', <span className="text-[1rem]">{getLang() === 'te' ? 'అ+' : 'A+'}</span>, 'Larger text')}
    </div>
  )
}

function SidebarNav({ onNavigate, collapsed }) {
  const location = useLocation()
  const { user } = useAuth()
  const { t } = useLang()
  const storesBadges = useStoresBadges(user, location.pathname)
  const alertUnread = useAlertUnread()
  const badgeFor = (to) => storesBadges[to] || 0
  const [tipProps, tipNode] = useIconTips(collapsed)

  const nav = NAV.map((n) => {
    if (n.stores) {
      const sections = storesSectionsFor(user)
      const children = sections.flatMap((sec) => [...(sec.heading ? [{ heading: sec.heading }] : []), ...sec.items])
      return children.some((c) => !c.heading) ? { ...n, children } : null
    }
    if (n.children) {
      const kids = n.children.filter((c) => canAccessKey(user, keyOf(c.to)))
      // Poojari / Counter Staff / Accountant / Committee: a group with a single reachable screen becomes
      // a direct link (e.g. Calendar, Donations, Hundi Collections, Auctions, Waste Sales)
      if (['Poojari', 'Counter Staff', 'Accountant', 'Committee'].includes(user?.role) && kids.length === 1) {
        return { to: kids[0].to, label: kids[0].label, icon: kids[0].to === '/admin/calendar' ? Calendar : n.icon }
      }
      return kids.length ? { ...n, children: kids } : null
    }
    if (!canAccessKey(user, keyOf(n.to))) return null
    return n.poojariLabel && user?.role === 'Poojari' ? { ...n, label: n.poojariLabel } : n
  }).filter(Boolean)

  const isTopLevelRoute = nav.some((n) => !n.children && (
    n.end ? location.pathname === n.to : location.pathname === n.to || location.pathname.startsWith(n.to + '/')
  ))
  const activeGroup = isTopLevelRoute ? null : nav.find((n) => n.children?.some((c) => (c.match ? entryActive(c, location.pathname) : c.to && location.pathname.startsWith(c.to))))
  // Accordion: only one section open at a time. On every page change only the current
  // page's section stays open — a single-link page (Dashboard, Daily Closing…) closes it.
  const [openGroup, setOpenGroup] = useState(activeGroup?.label ?? null)
  useEffect(() => { setOpenGroup(activeGroup?.label ?? null) }, [location.pathname])

  // Expanded: long labels (e.g. "Committee Member Master", Telugu names) wrap onto a
  // second line instead of being clipped by the fixed sidebar width. Collapsed: one
  // line, so the hidden zero-width label cannot grow tall.
  const labelClass = collapsed ? 'opacity-0 w-0 overflow-hidden whitespace-nowrap' : 'opacity-100 flex-1 min-w-0 whitespace-normal break-words leading-snug'

  if (user?.role === 'Store Manager') {
    return (
      <nav className={`flex-1 overflow-y-auto overflow-x-hidden sidebar-scroll py-2 transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${collapsed ? 'px-0' : 'px-3'}`}>
        {storesSectionsFor(user).map((sec, i) => (
          <div key={sec.heading || i} className={i ? 'mt-3' : ''}>
            {sec.heading && (collapsed
              ? <div className="mx-auto my-1 w-5 border-t border-white/15" aria-hidden="true" />
              : <div className="px-3 pb-1 text-[0.65625rem] font-semibold uppercase tracking-wider text-gold-200/70">{t(sec.heading)}</div>)}
            <div className="space-y-0.5">
              {sec.items.map((n) => {
                const Icon = n.icon
                const active = entryActive(n, location.pathname)
                return (
                  <NavLink key={n.label} to={n.to} onClick={onNavigate} {...tipProps(tipText(t(n.label), entryBadge(n, badgeFor), entryBadgeTitle(n, t, storesBadges, badgeFor)))}
                    className={`relative w-full flex items-center py-2 rounded-lg text-[0.84375rem] font-medium transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${
                        collapsed ? 'justify-center px-0' : 'gap-3 px-3'
                      } ${active ? 'bg-ivory text-maroon-800 font-semibold' : 'text-cream/85 hover:bg-white/10'}`}>
                    <Icon size={collapsed ? 16 : 18} className="shrink-0" />
                    <span className={`transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${labelClass}`}>{t(n.label)}</span>
                    {!collapsed ? <Badge n={entryBadge(n, badgeFor)} title={entryBadgeTitle(n, t, storesBadges, badgeFor)} red={entryRed(n, storesBadges, badgeFor)} />
                      : <Dot n={entryBadge(n, badgeFor)} red={entryRed(n, storesBadges, badgeFor)} />}
                  </NavLink>
                )
              })}
              {i === 0 && (
                <NavLink to="/admin/alerts" onClick={onNavigate} {...tipProps(tipText(t('Alerts'), alertUnread, t('Unread alerts')))}
                  className={({ isActive }) => `relative w-full flex items-center py-2 rounded-lg text-[0.84375rem] font-medium transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${
                    collapsed ? 'justify-center px-0' : 'gap-3 px-3'} ${isActive ? 'bg-ivory text-maroon-800 font-semibold' : 'text-cream/85 hover:bg-white/10'}`}>
                  <Bell size={collapsed ? 16 : 18} className="shrink-0" />
                  <span className={`transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${labelClass}`}>{t('Alerts')}</span>
                  {!collapsed ? <Badge n={alertUnread} title={t('Unread alerts')} red /> : <Dot n={alertUnread} red />}
                </NavLink>
              )}
            </div>
          </div>
        ))}
        {tipNode}
      </nav>
    )
  }

  return (
    <nav className={`flex-1 overflow-y-auto overflow-x-hidden sidebar-scroll py-2 space-y-0.5 transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${collapsed ? 'px-0' : 'px-3'}`}>
      {nav.map((n) => {
        const Icon = n.icon
        if (n.children) {
          const links = n.children.filter((c) => !c.heading)
          const groupActive = links.some((c) => (c.match ? entryActive(c, location.pathname) : location.pathname.startsWith(c.to)))
          const isOpen = !collapsed && openGroup === n.label
          const firstChild = links[0]
          const waiting = links.reduce((s, c) => s + (c.match ? entryBadge(c, badgeFor) : badgeFor(c.to)), 0)
          // icons only: the group icon opens its first screen; the tooltip names every screen in the group
          const groupTip = tipText(`${t(n.label)}: ${links.map((c) => t(c.label)).join(', ')}`, waiting, t('Waiting for action'))

          return (
            <div key={n.label}>
              <NavLink
                to={collapsed ? firstChild.to : undefined}
                onClick={(e) => {
                  if (!collapsed) {
                    e.preventDefault()
                    setOpenGroup(isOpen ? null : n.label)
                    // Auto-scroll to show expanded menu items when opening
                    if (!isOpen) {
                      setTimeout(() => {
                        const menuDiv = e.target.closest('div[class*="key"]') || e.target.closest('div')
                        if (menuDiv) {
                          menuDiv.scrollIntoView({ behavior: 'smooth', block: 'end' })
                        }
                      }, 350)
                    }
                  } else {
                    onNavigate()
                  }
                }}
                {...tipProps(groupTip)}
                className={`relative w-full flex items-center py-2 rounded-lg text-[0.84375rem] font-medium transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] cursor-pointer ${
                  collapsed ? 'justify-center px-0' : 'gap-3 px-3'
                } ${
                  groupActive ? 'bg-ivory text-maroon-800 font-semibold' : 'text-cream/85 hover:bg-white/10'
                }`}
              >
                <Icon size={collapsed ? 16 : 18} className="shrink-0" />
                <span className={`text-left transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${labelClass}`}>{t(n.label)}</span>
                {!collapsed && !isOpen && <Badge n={waiting} title={t('Waiting for action')} />}
                {collapsed && <Dot n={waiting} />}
                <span className={`shrink-0 transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${collapsed ? 'opacity-0 w-0' : 'opacity-100'}`}>
                  {isOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                </span>
              </NavLink>
              {/* a closed group's links are invisible: keep them out of Tab order and screen readers (inert) */}
              <div {...(isOpen ? {} : { inert: '' })} className={`transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] overflow-hidden ${isOpen ? 'max-h-[48rem] opacity-100' : 'max-h-0 opacity-0'}`}>
                <div className="mt-0.5 mb-1 ml-3 pl-3 border-l border-white/15 space-y-0.5">
                  {n.children.map((c) => c.heading ? (
                    <div key={'h-' + c.heading} className="pl-3 pt-2 pb-0.5 text-[0.625rem] font-semibold uppercase tracking-wider text-gold-200/60">{t(c.heading)}</div>
                  ) : (
                    <NavLink key={c.to + c.label} to={c.to} onClick={onNavigate}
                      className={({ isActive }) => {
                        const on = c.match ? entryActive(c, location.pathname) : isActive
                        return `flex items-center gap-2 pl-3 pr-2 py-2 rounded-lg text-[0.8125rem] transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${
                          on ? 'bg-maroon-900/70 text-gold-200 font-semibold border-l-2 border-gold-400 -ml-[0.8125rem] pl-[1.5rem]' : 'text-cream/70 hover:text-cream hover:bg-white/5'
                        }`
                      }}
                    >
                      <span className="w-1 h-1 rounded-full bg-current opacity-60 shrink-0" />
                      <span className="min-w-0 flex-1 break-words leading-snug">{t(c.label)}</span>
                      {c.match
                        ? <Badge n={entryBadge(c, badgeFor)} title={entryBadgeTitle(c, t, storesBadges, badgeFor)} red={entryRed(c, storesBadges, badgeFor)} />
                        : <Badge n={badgeFor(c.to)} title={badgeTitle(c.to, t, storesBadges)} red={isRed(c.to, storesBadges)} />}
                    </NavLink>
                  ))}
                </div>
              </div>
            </div>
          )
        }

        return (
          <NavLink key={n.to} to={n.to} end={n.end} onClick={() => { setOpenGroup(null); onNavigate() }}
            {...tipProps(n.alerts ? tipText(t(n.label), alertUnread, t('Unread alerts')) : t(n.label))}
            className={({ isActive }) =>
              `relative w-full flex items-center py-2 rounded-lg text-[0.84375rem] font-medium transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${
                collapsed ? 'justify-center px-0' : 'gap-3 px-3'
              } ${
                isActive ? 'bg-ivory text-maroon-800 font-semibold' : 'text-cream/85 hover:bg-white/10'
              }`
            }
          >
            <Icon size={collapsed ? 16 : 18} className="shrink-0" />
            <span className={`transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${labelClass}`}>{t(n.label)}</span>
            {!collapsed && n.alerts && <Badge n={alertUnread} title={t('Unread alerts')} red />}
            {collapsed && n.alerts && <Dot n={alertUnread} red />}
          </NavLink>
        )
      })}
      {tipNode}
    </nav>
  )
}

export default function AdminLayout() {
  const [open, setOpen] = useState(false)
  // From 1024 to 1279 px (a tablet held sideways, or a laptop at 125 % zoom) the open 240 px sidebar left the
  // screen ~740 px, so most lists needed a sideways scroll: there it starts as icons (UI audit 2026-12-16).
  // The ☰ button still opens it; it only changes again when the window crosses 1280 px.
  const narrowDesktop = () => window.innerWidth >= 1024 && window.innerWidth < 1280
  const [collapsed, setCollapsed] = useState(narrowDesktop)
  useEffect(() => {
    let was = narrowDesktop()
    const onResize = () => { const now = narrowDesktop(); if (now !== was) { was = now; setCollapsed(now) } }
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])
  const [marqueePaused, setMarqueePaused] = useState(false)
  const { user, logout } = useAuth()
  const { t, lang, setLang } = useLang()
  const brand = useTempleName()
  const navigate = useNavigate()
  const liveTime = useLiveClock() // Live clock that updates every second
  const name = personName(user, lang) || tr('Administrator')
  const role = user?.role || 'Admin'
  const roleLabel = tr(role === 'Admin' ? 'Administrator' : role)
  const initials = initialsOf(lang === 'te' ? (personName(user, 'en') || name) : name)

  const signOut = async () => { await logout(); navigate('/staff-login') }
  // the avatar opens a small menu: name, role, Change password, Sign out (QA 2026-12-13, 1-6)
  const [menuOpen, setMenuOpen] = useState(false)
  const [pwOpen, setPwOpen] = useState(false)
  const menuRef = useRef(null)
  useEffect(() => {
    if (!menuOpen) return
    const away = (e) => { if (menuRef.current && !menuRef.current.contains(e.target)) setMenuOpen(false) }
    const esc = (e) => { if (e.key === 'Escape') setMenuOpen(false) }
    document.addEventListener('mousedown', away); document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc) }
  }, [menuOpen])

  return (
    <div className="h-screen h-dvh bg-cream flex overflow-hidden">
      {/* Keyboard: the first Tab offers a jump past the header and the menu (~57 stops) to the page (UI audit 2026-12-16) */}
      <a href="#main-content" onClick={(e) => { e.preventDefault(); const m = document.getElementById('main-content'); m?.focus({ preventScroll: true }); m?.scrollIntoView({ block: 'start' }) }}
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[100] focus:rounded-lg focus:bg-white focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-maroon-800 focus:shadow-lg focus:ring-2 focus:ring-gold-400">
        {tr('Skip to main content')}</a>
      {/* ── Sidebar ── */}
      <aside className={`fixed lg:static inset-y-0 left-0 z-50 shrink-0 bg-gradient-to-b from-maroon-800 to-maroon-900 text-cream flex flex-col overflow-x-hidden transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${open ? 'translate-x-0 w-60' : '-translate-x-full lg:translate-x-0'} ${collapsed ? 'lg:w-[2.75rem]' : 'w-60'}`}>
        {/* Logo Section */}
        <div className={`border-b border-white/10 relative text-center transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${collapsed ? 'py-2 px-0' : 'px-5 pt-4 pb-4'}`}>
          {/* Toggle button - when expanded */}
          {!collapsed && (
            <button
              onClick={() => { setOpen(false); setCollapsed(true) }}
              className="hidden lg:flex absolute top-3 right-3 items-center justify-center bg-gold-400 text-maroon-800 hover:bg-gold-300 shadow-md transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] rounded w-8 h-8"
              title={tr("Collapse sidebar")}
              aria-label={tr("Collapse sidebar")}>
              <Menu size={16} />
            </button>
          )}
          {/* Toggle button - when collapsed */}
          {collapsed && (
            <button
              onClick={() => { setOpen(false); setCollapsed(false) }}
              className="hidden lg:flex mx-auto items-center justify-center bg-gold-400 text-maroon-800 hover:bg-gold-300 shadow-md transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] rounded w-7 h-7 mb-1"
              title={tr("Expand sidebar")}
              aria-label={tr("Expand sidebar")}>
              <Menu size={14} />
            </button>
          )}
          {/* Logo - always centered */}
          <img
            src="/images/temple-logo.png"
            alt={brand.title}
            className={`drop-shadow-md rounded-full bg-white object-contain mx-auto transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] ${collapsed ? 'w-7 h-7 p-0.5' : 'w-20 h-20 p-1'}`}
          />
          {/* Temple name - hidden when collapsed */}
          <div className={`transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] overflow-hidden ${collapsed ? 'max-h-0 opacity-0 mt-0' : 'max-h-24 opacity-100 mt-1'}`}>
            <div className="font-serif font-bold text-gold-200 text-[0.9375rem] leading-tight">{brand.title}</div>
            <div className="text-[0.65625rem] text-cream/55 leading-tight mt-1">{brand.place}<br /><T>Hyderabad, Telangana</T></div>
          </div>
        </div>

        <SidebarNav onNavigate={() => setOpen(false)} collapsed={collapsed} />

        {/* Footer - hidden when collapsed */}
        <div className={`border-t border-white/10 text-center transition-all duration-700 ease-[cubic-bezier(0.22,0.61,0.36,1)] overflow-hidden ${collapsed ? 'max-h-0 py-0 opacity-0' : 'max-h-16 py-3 px-3 opacity-100'}`}>
          <div className="marquee-container" onClick={() => setMarqueePaused(true)} onMouseLeave={() => setMarqueePaused(false)}>
            <div className={`marquee-text font-script text-gold-200 text-xl leading-tight ${marqueePaused ? 'paused' : ''}`}>
              {tr('Sab Ka Malik Ek Hai')}
            </div>
          </div>
        </div>
      </aside>

      {open && <div className="fixed inset-0 bg-black/40 z-40 lg:hidden" onClick={() => setOpen(false)} role="button" aria-label={tr("Close navigation menu")} tabIndex={0} onKeyDown={(e) => e.key === 'Escape' && setOpen(false)} />}

      {/* ── Main ── */}
      {/* scrollbar-gutter: the scrollbar's space is always kept, so a page that grows or shrinks
          (switching tabs, paging) never shifts sideways when the scrollbar appears / disappears */}
      <div id={PAGE_SCROLL_ID} className="flex-1 flex flex-col min-w-0 overflow-y-auto [scrollbar-gutter:stable]">
        <header className="h-[4.25rem] min-h-[4.25rem] shrink-0 bg-gradient-to-b from-maroon-800 to-maroon-900 border-t border-b border-[#D4AF37] flex items-center justify-between px-4 lg:px-6 sticky top-0 z-30" style={{ boxShadow: '0 2px 8px rgba(74, 5, 21, 0.15)' }}>
          {/* Left: Menu + Temple Name (shortens with … rather than pushing the controls off-screen) */}
          <div className="flex items-center gap-2 min-w-0 flex-1 mr-2">
            <button className="lg:hidden text-[#E5B94F] hover:text-[#FFF1C7] focus:outline-none focus:ring-2 focus:ring-[#D4AF37] focus:ring-offset-1 focus:ring-offset-[#5A071A] rounded p-1" title={tr("Menu")} aria-label={tr("Open navigation menu")}
              onClick={() => setOpen((o) => !o)}><Menu size={22} /></button>
            {/* Phones show the logo, not "Shri…" (UI audit 2026-12-16, P-4); the full name is its alt / tooltip and stays in the menu */}
            <img src="/images/temple-logo.png" alt={brand.title} title={brand.title} className="sm:hidden w-9 h-9 shrink-0 rounded-full bg-white p-0.5 object-contain drop-shadow" />
            <span className="hidden sm:inline font-serif font-bold text-gold-100 text-[1.125rem] 2xl:text-[1.375rem] whitespace-nowrap truncate min-w-0 lg:ml-2" title={brand.title}>{brand.title}</span>
          </div>

          {/* Right: All controls — never shrink; the less important ones hide on narrower screens */}
          <div className="flex items-center gap-2 lg:gap-4 shrink-0">
            {/* Date opens the Calendar only for roles that can open it (2026-12-08) */}
            {!canAccessKey(user, 'calendar')
              ? <span className="hidden md:flex items-center gap-1.5 text-[0.875rem] text-[#FFF1C7] whitespace-nowrap"><Calendar size={15} className="text-[#E5B94F]" /> {todayLabel()}</span>
              : <button onClick={() => navigate('/admin/calendar')} title={tr("Open Calendar")} className="hidden md:flex items-center gap-1.5 text-[0.875rem] text-[#FFF1C7] whitespace-nowrap hover:text-white hover:bg-white/10 rounded-lg px-2 py-1 -mx-2 transition-all duration-300 cursor-pointer"><Calendar size={15} className="text-[#E5B94F]" /> {todayLabel()}</button>}
            <span className="hidden xl:flex items-center gap-1.5 text-[0.875rem] text-[#FFF1C7] whitespace-nowrap tabular-nums"><Clock size={15} className="text-[#E5B94F]" /> {liveTime}</span>
            <div className="inline-flex items-center rounded-full border border-[#D4AF37] overflow-hidden text-[0.6875rem] font-bold" role="group" aria-label={tr("Language selection")}>
              <button onClick={() => setLang('en')} title={tr("English")} aria-label={tr("English")} aria-pressed={lang === 'en'} className={`px-2.5 sm:px-2 py-1.5 sm:py-1 outline-none transition-none ${lang === 'en' ? 'bg-[#D4AF37] text-[#4A0515]' : 'text-[#FFF1C7] hover:bg-white/10 active:bg-[#D4AF37] active:text-[#4A0515]'}`}>EN</button>
              <button onClick={() => setLang('te')} title="తెలుగు" aria-label={tr("Switch to Telugu")} aria-pressed={lang === 'te'} className={`px-2.5 sm:px-2 py-1.5 sm:py-1 font-telugu outline-none transition-none ${lang === 'te' ? 'bg-[#D4AF37] text-[#4A0515]' : 'text-[#FFF1C7] hover:bg-white/10 active:bg-[#D4AF37] active:text-[#4A0515]'}`}>తెలుగు</button>
            </div>
            {/* Staff alerts — every role; live over SSE */}
            {/* until the first-login password change is done the server refuses everything else (QA 2026-12-13, 1-2) */}
            {!user?.must_change_password && <AlertBell showSettingsLink={canAccessKey(user, 'notifications')} />}
            <div className="hidden sm:block"><FontSizeToggle /></div>
            <div className="flex items-center gap-2 pl-2 lg:pl-3 border-l border-[#D4AF37]/30">
              <div className="relative" ref={menuRef}>
                <button type="button" onClick={() => setMenuOpen((o) => !o)} disabled={!!user?.must_change_password}
                  title={`${name} · ${t(roleLabel)}`} aria-label={tr('My account')} aria-haspopup="menu" aria-expanded={menuOpen}
                  className="flex items-center gap-2 rounded-lg px-1 py-0.5 hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-[#D4AF37] disabled:cursor-default disabled:hover:bg-transparent">
                  <span className="w-9 h-9 rounded-full bg-[#D4AF37] text-[#4A0515] grid place-items-center text-xs font-bold shadow-sm">{initials}</span>
                  <span className="hidden xl:block text-right leading-tight">
                    <span className="block text-[0.875rem] font-bold text-[#FFF1C7] whitespace-nowrap">{name}</span>
                    <span className="block text-[0.75rem] text-[#E8D9B5] whitespace-nowrap">{t(roleLabel)}</span>
                  </span>
                  <ChevronDown size={14} className="hidden sm:block text-[#E5B94F]" />
                </button>
                {menuOpen && (
                  <div role="menu" className="absolute right-0 top-full mt-2 w-60 rounded-xl bg-white border border-gold-200 shadow-xl z-[60] overflow-hidden">
                    <div className="px-4 py-3 border-b border-gold-100 bg-cream/60">
                      <div className="text-[0.875rem] font-bold text-maroon-800 truncate">{name}</div>
                      <div className="text-[0.75rem] text-gray-500 truncate">{t(roleLabel)}{user?.username ? ` · ${user.username}` : ''}</div>
                    </div>
                    <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); setPwOpen(true) }}
                      className="w-full flex items-center gap-2.5 px-4 py-2.5 text-[0.875rem] text-gray-700 hover:bg-gold-50 text-left">
                      <KeyRound size={16} className="text-maroon-700" /><T>Change password</T></button>
                    <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); signOut() }}
                      className="w-full flex items-center gap-2.5 px-4 py-2.5 text-[0.875rem] text-red-700 hover:bg-red-50 text-left border-t border-gold-100">
                      <LogOut size={16} /><T>Sign out</T></button>
                  </div>
                )}
              </div>
              <button onClick={signOut} title={tr("Sign out")} aria-label={tr("Sign out")} className="text-[#FFF1C7] hover:text-white focus:outline-none focus:ring-2 focus:ring-[#D4AF37] focus:ring-offset-1 focus:ring-offset-[#5A071A] rounded p-2 sm:p-1"><LogOut size={16} /></button>
            </div>
          </div>
        </header>

        <main id="main-content" tabIndex={-1} className="focus:outline-none flex-1 px-4 lg:px-6 pt-2 lg:pt-3 pb-[max(2.5rem,env(safe-area-inset-bottom))] max-w-[100rem] w-full mx-auto">
          {!user?.must_change_password && <Outlet context={{ role }} />}
        </main>
      </div>

      <ChangePasswordModal open={pwOpen} onClose={() => setPwOpen(false)} />
    </div>
  )
}
