// Browser-side memory for POST /api/translate (UI audit 2026-12-16, translation T-1).
//
// Why: the Telugu screen asked the server again for every text the server could not translate (names, typed text)
// on every re-render — 7 letters typed in a search box = 7 identical requests — and the office shares one
// 30-calls-a-minute limit per IP. Now:
//   • every answer is remembered per text AND per target language, including "no translation" (expires after
//     NONE_TTL, so a translator configured later is picked up);
//   • a text already on its way to the server is not asked for again (no duplicate in-flight requests);
//   • a failed call (offline, 429, 5xx) is not retried for FAIL_BACKOFF — the screen keeps its fallback meanwhile;
//   • when the server says no translator is configured (provider "glossary" — its glossary is already in the
//     browser's dictionary), nothing is sent at all;
//   • a batch never breaks the server's input rules (≤ 100 texts, each ≤ 500 characters — one bad text used to
//     make the server refuse the whole batch).
// Texts are kept in memory only (cleared on reload / tab close): names and other data are never written to the
// browser's storage. Only the provider answer ("glossary" / "azure", no data) is kept per tab in sessionStorage, so a
// reload does not ask again.
// The server's own rate limit is unchanged.
import { TranslateAPI } from '../api/client.js'

export const NONE_TTL = 30 * 60 * 1000       // "no translation" is asked again after 30 minutes
// A translation found here is also kept by LanguageContext's own page cache for the tab's lifetime (as before), so
// within one tab it is not asked again; a reload asks again (once) and the server answers from its own table.
export const FOUND_TTL = 12 * 60 * 60 * 1000
export const FAIL_BACKOFF = 60 * 1000        // after a failed call, wait a minute before asking again
export const PROVIDER_TTL = 10 * 60 * 1000   // re-check the server's provider every 10 minutes
export const MAX_BATCH = 100                 // = routers/translate.py MAX_TEXTS
export const MAX_LEN = 500                   // = routers/translate.py MAX_TEXT_LEN
const MAX_ENTRIES = 5000

const memo = new Map()      // `${target}\u0001${text}` → { v: string | null, until: ms }
const inflight = new Set()  // same keys, while a request is out
const key = (target, text) => `${target}\u0001${text}`
const PKEY = 'psbt_translate_provider'
let provider = (() => {     // { name, until } | null
  try { const v = JSON.parse(sessionStorage.getItem(PKEY) || 'null'); return v && v.until > Date.now() && typeof v.name === 'string' ? v : null } catch { return null }
})()
let providerAsk = null      // the running provider request, shared

export const stats = { requests: 0, texts: 0, skippedNoTranslator: 0, failures: 0 }   // for tests / diagnostics

function remember(target, text, v, ttl) {
  if (memo.size >= MAX_ENTRIES) memo.delete(memo.keys().next().value)   // oldest first
  memo.set(key(target, text), { v, until: Date.now() + ttl })
}

// 'found' (with v) · 'none' (asked, nothing better than the text) · 'unknown' (not asked yet, or expired)
export function lookup(text, target = 'te') {
  const k = key(target, text)
  const hit = memo.get(k)
  if (hit && hit.until > Date.now()) return hit.v ? { state: 'found', v: hit.v } : { state: 'none' }
  if (hit) memo.delete(k)
  return inflight.has(k) ? { state: 'none' } : { state: 'unknown' }
}

// Is a translator configured on the server? 'glossary' = no (nothing to gain by asking). If the check itself
// fails, assume one may be configured — the per-text memory still keeps requests to one per text.
async function providerName() {
  if (provider && provider.until > Date.now()) return provider.name
  if (!providerAsk) {
    providerAsk = TranslateAPI.provider()
      .then((r) => { const name = r?.provider || 'unknown'; provider = { name, until: Date.now() + PROVIDER_TTL }
        try { sessionStorage.setItem(PKEY, JSON.stringify(provider)) } catch { /* private mode */ }
        return name })
      .catch(() => { provider = { name: 'unknown', until: Date.now() + FAIL_BACKOFF }; return 'unknown' })
      .finally(() => { providerAsk = null })
  }
  return providerAsk
}

// Ask for the texts not known yet; onFound({ text: translation }) gets the real translations.
export async function request(texts, onFound, target = 'te') {
  const todo = []
  for (const text of new Set(texts)) {
    if (typeof text !== 'string' || !text.trim()) continue
    if (lookup(text, target).state !== 'unknown') continue
    if (text.length > MAX_LEN) { remember(target, text, null, NONE_TTL); continue }   // the server would refuse it
    todo.push(text)
  }
  if (!todo.length) return
  todo.forEach((t) => inflight.add(key(target, t)))
  try {
    if ((await providerName()) === 'glossary') {
      stats.skippedNoTranslator += todo.length
      todo.forEach((t) => remember(target, t, null, Math.min(NONE_TTL, PROVIDER_TTL)))
      return
    }
    for (let i = 0; i < todo.length; i += MAX_BATCH) {
      const batch = todo.slice(i, i + MAX_BATCH)
      stats.requests += 1; stats.texts += batch.length
      try {
        const res = await TranslateAPI.translate(batch, target)
        const map = res?.translations || {}
        const add = {}
        for (const t of batch) {
          const v = map[t]
          if (typeof v === 'string' && v && v !== t) { add[t] = v; remember(target, t, v, FOUND_TTL) }
          else remember(target, t, null, NONE_TTL)
        }
        if (Object.keys(add).length) onFound(add)
      } catch {
        stats.failures += 1
        batch.forEach((t) => remember(target, t, null, FAIL_BACKOFF))   // offline / 429 / 5xx: keep the fallback a minute
      } finally {
        batch.forEach((t) => inflight.delete(key(target, t)))
      }
    }
  } finally {
    todo.forEach((t) => inflight.delete(key(target, t)))
  }
}

// Tests only
export function _reset() { memo.clear(); inflight.clear(); provider = null; try { sessionStorage.removeItem(PKEY) } catch { /* */ } providerAsk = null; Object.keys(stats).forEach((k) => { stats[k] = 0 }) }
