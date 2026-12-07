// Back to the top of the page. Staff screens scroll inside AdminLayout's content panel
// (#page-scroll), not the browser window — scrolling only the window did nothing there, so a
// new screen opened at the old scroll position (2026-12-07). Public pages scroll the window.
export const PAGE_SCROLL_ID = 'page-scroll'

export function scrollPageTop(behavior = 'auto') {
  window.scrollTo({ top: 0, behavior })
  document.getElementById(PAGE_SCROLL_ID)?.scrollTo({ top: 0, behavior })
}
