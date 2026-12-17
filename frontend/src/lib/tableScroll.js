// Wide tables in a sideways-scroll box (UI audit 2026-12-16, P-1).
// Marks every staff-screen box that holds a table with
//   data-xover — the table is wider than the box (it scrolls sideways)
//   data-xmore — there is more to the right of what is shown
// so index.css can pin the Actions column to the right edge and show a fade / shadow only while the
// table really overflows. A table that fits is left exactly as it was. Nothing here changes data or
// behaviour: it only sets the two attributes.
const SCROLLS = /(auto|scroll)/

function boxOf(table) {
  for (let el = table.parentElement; el && el !== document.body; el = el.parentElement) {
    if (SCROLLS.test(getComputedStyle(el).overflowX)) return el
  }
  return null
}

// The last column is an "Actions" column when most of its cells hold buttons / links. It is pinned only
// while it is at most 45 % of the box, so the scrolling part always keeps more than half the width.
function actionsColumn(table, box) {
  const rows = [...table.querySelectorAll('tbody > tr')].filter((r) => r.children.length > 1)
  if (!rows.length) return false
  const withButtons = rows.filter((r) => r.lastElementChild.querySelector('button, a, [role="button"]')).length
  const width = rows[0].lastElementChild.getBoundingClientRect().width
  return withButtons >= rows.length / 2 && width <= box.clientWidth * 0.45
}

// A pinned cell must not be see-through: give it the first solid background above it (row, table, card),
// see-through colours mixed onto white.
function solidBackground(cell) {
  for (let el = cell; el && el !== document.body; el = el.parentElement) {
    const m = getComputedStyle(el).backgroundColor.match(/[\d.]+/g)
    if (!m) continue
    const [r, g, b, a = 1] = m.map(Number)
    if (a === 0) continue
    const mix = (c) => Math.round(c * a + 255 * (1 - a))
    return `rgb(${mix(r)}, ${mix(g)}, ${mix(b)})`
  }
  return '#fff'
}

function mark(box) {
  // measure without the pin: pinning widens the Actions column, which must not by itself keep the table "too wide"
  const wasPinned = box.hasAttribute('data-xpin')
  if (wasPinned) box.removeAttribute('data-xpin')
  const over = box.scrollWidth - box.clientWidth > 1
  const more = over && box.scrollWidth - box.clientWidth - box.scrollLeft > 1
  if (over) box.setAttribute('data-xover', '')
  else box.removeAttribute('data-xover')
  if (more) box.setAttribute('data-xmore', '')
  else box.removeAttribute('data-xmore')
  const table = box.querySelector('table')
  const pin = over && table && actionsColumn(table, box)
  if (pin) {
    box.setAttribute('data-xpin', '')
    for (const row of table.rows) {
      const cell = row.lastElementChild
      if (cell && row.children.length > 1) cell.style.setProperty('--xpin-bg', solidBackground(cell.parentElement))
    }
  } else box.removeAttribute('data-xpin')
}

export function initTableScroll(root = document.getElementById('root')) {
  if (!root || typeof ResizeObserver === 'undefined') return
  const boxes = new Set()
  const resize = new ResizeObserver((entries) => entries.forEach((e) => mark(e.target.closest('[data-xbox]') || e.target)))

  const scan = () => {
    for (const table of root.querySelectorAll('main table')) {
      const box = boxOf(table)
      if (!box || boxes.has(box)) continue
      boxes.add(box)
      box.setAttribute('data-xbox', '')
      resize.observe(box)
      resize.observe(table)   // rows loading / columns changing width
    }
    for (const box of boxes) {
      if (!box.isConnected) { boxes.delete(box); resize.unobserve(box); continue }
      mark(box)
    }
  }

  let timer = null
  new MutationObserver(() => { clearTimeout(timer); timer = setTimeout(scan, 120) })
    .observe(root, { childList: true, subtree: true })
  // scroll events don't bubble — listen in the capture phase for every box at once
  document.addEventListener('scroll', (e) => { if (e.target instanceof Element && e.target.hasAttribute('data-xbox')) mark(e.target) }, true)
  scan()
}
