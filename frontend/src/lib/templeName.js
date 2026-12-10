import { useTemple } from './SiteContext.jsx'
import { getLang, useLang } from '../i18n/LanguageContext.jsx'

// The temple's name and the small place line printed under it — the ONE source for
// every screen header, receipt, ticket, slip and printout (client, 2026-12-10).
// Admin → Settings → Basic Information can change all four; these are the defaults.
export const TEMPLE_NAME = 'Shri Shirdi Sai Prem Samaj'
export const TEMPLE_NAME_TE = 'శ్రీ షిర్డీ సాయి ప్రేమ్ సమాజ్'
export const TEMPLE_PLACE = 'Dwarakapuri Colony, Punjagutta'
export const TEMPLE_PLACE_TE = 'ద్వారకాపురి కాలనీ, పంజాగుట్ట'

// An old name still in a browser's cached site data must not come back on a print.
const OLD_NAME = /sai\s*baba\s*temple|సాయిబాబా\s*(దేవస్థానం|ఆలయం)/i
const pick = (v, fallback) => {
  const s = String(v || '').trim()
  return s && !OLD_NAME.test(s) ? s : fallback
}

// { name, nameTe, place, placeTe } from the site's temple profile (useTemple()), defaults filled in.
export function templeNames(temple) {
  return {
    name: pick(temple?.name, TEMPLE_NAME),
    nameTe: pick(temple?.nameTelugu, TEMPLE_NAME_TE),
    place: pick(temple?.locality, TEMPLE_PLACE),
    placeTe: pick(temple?.localityTe, TEMPLE_PLACE_TE),
  }
}

// { title, place } in one language ('te' or 'en'; default: the language on screen now).
export function templeHeading(temple, lang = getLang()) {
  const n = templeNames(temple)
  return lang === 'te' ? { title: n.nameTe, place: n.placeTe } : { title: n.name, place: n.place }
}

// Hook: the four names plus { title, place } in the language on screen.
export function useTempleName() {
  const temple = useTemple()
  const { lang } = useLang()
  return { ...templeNames(temple), ...templeHeading(temple, lang) }
}

const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))

// The heading of an HTML print window: the name, and the place line under it in a smaller font.
// Styles are inline so it fits any print page; pass `size` (px) for the name.
export function templeHeaderHtml(temple, { lang = getLang(), size = 18, color = '#8b4513' } = {}) {
  const h = templeHeading(temple, lang)
  return `<div style="font-size:${size}px;font-weight:700;color:${color};line-height:1.3">${esc(h.title)}</div>`
    + `<div style="font-size:${Math.max(10, Math.round(size * 0.6))}px;color:#555;margin-top:2px">${esc(h.place)}</div>`
}
