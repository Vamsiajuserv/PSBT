// Stores & Inventory menu — ONE definition for every role, in the order the work happens:
// receive → keep in the store → sell → check & close → report → set up.
// Used by the sidebar (AdminLayout: the Stores Officer's flat menu and the "Stores & Inventory"
// group for everyone else) and by the tab bar on the merged screens (StoresTabs).
//
// An entry with `tabs` is ONE menu line for several screens shown as tabs on one page.
// Each tab keeps its own route, so links, bookmarks and access rules are unchanged; the menu
// line opens the first tab the user may see and is highlighted on any of them.
import {
  LayoutDashboard, Boxes, Tag, FilePlus2, Store, ClipboardCheck, MapPin,
  CalendarCheck, ArrowRightLeft, FileBarChart,
} from 'lucide-react'
import { canAccessKey, keyOf } from '../auth/access.js'

// Tab groups: [route, label]. Labels are English keys, translated where they are shown.
export const STORES_TABS = {
  // Stock Register (client, 2026-12-02): tagged pieces and consumables are one menu line, two tabs
  stock: [
    ['/admin/stores/register', 'General Stock'],          // was "Tagged Items" (2026-12-10)
    ['/admin/stores/consumables', 'Consumable Stock'],    // was "Consumables" (2026-12-10)
  ],
  sales: [
    ['/admin/stores/unsold', 'Unsold Items'],
    ['/admin/stores/open-sale', 'On Sale'],   // Open Sale split in two (client, 2026-12-07)
    ['/admin/stores/sold', 'Sold'],
  ],
  reports: [      // Stock Report split in two (client, 2026-12-08)
    ['/admin/stores/report', 'General Stock Report'],                   // "… Report" (2026-12-10): not the same
    ['/admin/stores/report/consumables', 'Consumable Stock Report'],    // screens as the Stock Register's tabs
  ],
}

export const STORES_SECTIONS = [
  { items: [{ to: '/admin/stores/overview', label: 'Stores Overview', icon: LayoutDashboard }] },
  { heading: 'Stock Entry', items: [     // "Receive" → "Stock Entry", "Receive & Tag" → "Donation Items" (2026-12-10)
    { to: '/admin/stores/pending', label: 'Donation Items', icon: Tag },
    { to: '/admin/stores/manual', label: 'Purchased Items', icon: FilePlus2 },
  ] },
  { heading: 'In the Store', items: [
    // `also`: an item's history (Item Tracker) counts as the Stock Register in the menu
    { tabs: 'stock', label: 'Stock Register', icon: Boxes, also: ['/admin/stores/item'] },
    { to: '/admin/stores/issue', label: 'Items Lent Out', icon: ArrowRightLeft },
  ] },
  { heading: 'Sales', items: [
    { tabs: 'sales', label: 'Sales from Stock', icon: Store },
  ] },
  { heading: 'Reports', items: [
    { tabs: 'reports', label: 'Stock Reports', icon: FileBarChart },
    // Item Tracker left the menu (client, 2026-12-07): a piece's history opens by clicking its ID
    // (the Stock Register's search finds a piece by ID or sticker scan — "Track item" box removed 2026-12-08)
  ] },
  { heading: 'Setup', items: [
    { to: '/admin/stores/locations', label: 'Store Locations', icon: MapPin },
  ] },
  // Check & Close last (client request 2026-11-12)
  { heading: 'Check & Close', items: [
    // Stock Check removed (client, 2026-11-27): Missing Items is its own line, renamed — the Committee's
    // place to approve write-offs and gold / silver weight changes
    { to: '/admin/stores/missing', label: 'Write-offs & Approvals', icon: ClipboardCheck },
    { to: '/admin/stores/day-closing', label: 'Stores Day Closing', icon: CalendarCheck },
  ] },
]

// The tabs of a group this user may open.
export const visibleTabs = (user, group) => (STORES_TABS[group] || []).filter(([to]) => canAccessKey(user, keyOf(to)))

// The sections as this user sees them: entries they may open, each with a resolved `to`
// (a tab entry opens its first visible tab) and `match` (every route it stands for).
// Sections left empty are dropped.
export function storesSectionsFor(user) {
  return STORES_SECTIONS.map((sec) => ({
    ...sec,
    items: sec.items.map((it) => {
      if (!it.tabs) return canAccessKey(user, keyOf(it.to)) ? { ...it, match: [it.to] } : null
      const tabs = visibleTabs(user, it.tabs)
      return tabs.length ? { ...it, to: tabs[0][0], match: tabs.map(([to]) => to) } : null
    }).filter(Boolean),
  })).filter((sec) => sec.items.length)
}

// Is this menu entry the current page? (a tab entry: any of its tabs; deep links like
// /admin/stores/item/PAN-00042 count for their screen)
export const entryActive = (entry, pathname) =>
  [...entry.match, ...(entry.also || [])].some((to) => pathname === to || pathname.startsWith(to + '/'))
