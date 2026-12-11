import React from 'react'
import { Link } from 'react-router-dom'

// One tab / segment bar for every screen (2026-12-10). Before this each screen drew its own, in
// different sizes and colours, and the Stores tabs sat in the title row — centred only in the space
// left between the title and the buttons, so they moved from page to page.
//
//   <TabBar items={[{ value: 'a', label: tr('A'), count: 3 }, …]} value={tab} onChange={setTab} />
//   <TabBar items={[{ value: '/x', to: '/x', label: tr('X') }, …]} value={currentRoute} />   (route tabs)
//
// items: { value, label, count?, alert? (red count), to? (Link), icon? (lucide component), title? }
// size:  'md' (a page's main tabs) | 'sm' (a second bar on the page, or inside a card / drawer)
// align: 'center' (own full-width row, centred — the same place on every page) | 'start' (inline)
// iconOnlyOnPhone: show just the icon below `sm` (the label stays as the tooltip / aria-label)
//
// Labels are shown as given (translate them before passing). Both states use the same font weight,
// so a tab never changes width when picked. On a narrow phone the bar scrolls sideways instead of wrapping.
const SIZES = {
  md: { bar: 'p-1 gap-1 rounded-xl', tab: 'min-h-[44px] px-5 py-2.5 rounded-lg text-[0.9375rem]', badge: 'min-w-[1.5rem] h-6 px-1.5 text-[0.75rem]' },
  sm: { bar: 'p-0.5 gap-0.5 rounded-lg', tab: 'min-h-[36px] px-3.5 py-1.5 rounded-md text-[0.8125rem]', badge: 'min-w-[1.25rem] h-5 px-1.5 text-[0.6875rem]' },
}

export default function TabBar({ items, value, onChange, size = 'md', align = 'center', label, iconOnlyOnPhone = false, className = '' }) {
  const s = SIZES[size] || SIZES.md
  const bar = (
    <div className="max-w-full overflow-x-auto overscroll-x-contain [scrollbar-width:thin]">
      <div role="tablist" aria-label={label} className={`inline-flex flex-nowrap w-max border border-gray-200 bg-white shadow-sm ${s.bar}`}>
        {items.map((it) => {
          const on = it.value === value
          const Icon = it.icon
          const cls = `${s.tab} inline-flex items-center justify-center gap-1.5 whitespace-nowrap font-semibold transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-maroon-300 ${on ? 'bg-maroon-700 text-cream shadow-sm' : 'text-gray-600 hover:bg-gray-50 hover:text-maroon-700'}`
          const inner = (<>
            {Icon && <Icon size={size === 'sm' ? 14 : 16} aria-hidden="true" />}
            <span className={Icon && iconOnlyOnPhone ? 'hidden sm:inline' : undefined}>{it.label}</span>
            {it.count != null && it.count !== false && (
              <span className={`${s.badge} rounded-full font-bold tabular-nums grid place-items-center ${it.alert && Number(it.count) > 0 ? 'bg-red-500 text-white' : on ? 'bg-cream text-maroon-800' : 'bg-gray-100 text-gray-700'}`}>{it.count}</span>)}
          </>)
          const common = { role: 'tab', 'aria-selected': on, title: it.title || (Icon && iconOnlyOnPhone ? String(it.label) : undefined), className: cls }
          return it.to
            ? <Link key={String(it.value)} {...common} to={it.to}>{inner}</Link>
            : <button key={String(it.value)} {...common} type="button" onClick={() => onChange && onChange(it.value)}>{inner}</button>
        })}
      </div>
    </div>
  )
  if (align !== 'center') return <div className={`min-w-0 max-w-full ${className}`}>{bar}</div>
  return <div className={`w-full flex justify-center mb-4 ${className}`}>{bar}</div>
}
