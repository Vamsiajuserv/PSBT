// The app's own message instead of the browser's bubble (QA 2026-12-13, 1-19 / 3-23 / 6-11).
//
// Forms whose save() checks every field (FORM-RULES: all wrong fields shown together, in plain words)
// carry `noValidate`, so their own check always runs. Every OTHER form still lets the browser block an
// empty required field — but the browser's bubble ("Please fill out this field.") is English even in
// Telugu mode and looks nothing like the app. This catches that `invalid` event once for the whole app:
// the bubble is suppressed and the same plain red line the forms use appears under the field (in the
// chosen language), the first wrong field gets the focus, and typing in it clears the line. The submit
// stays blocked exactly as before, so no form loses its only check.
import { tr } from '../i18n/LanguageContext.jsx'

const MARK = 'data-native-err'

function messageFor(el) {
  const v = el.validity || {}
  if (v.valueMissing) {
    if (el.type === 'checkbox') return tr('Please tick this box.')
    if (el.tagName === 'SELECT' || el.type === 'radio') return tr('Please choose an option.')
    return tr('Please fill in this field.')
  }
  if (v.typeMismatch && el.type === 'email') return tr('Enter a valid email address (e.g. name@gmail.com).')
  if (v.rangeUnderflow) return tr('The value must be at least {n}.').replace('{n}', el.min)
  if (v.rangeOverflow) return tr('The value can be at most {n}.').replace('{n}', el.max)
  if (v.stepMismatch) return tr('Please enter a valid number.')
  if (v.tooShort) return tr('Please enter at least {n} characters.').replace('{n}', el.minLength)
  return tr('Please check this value.')
}

// The red line sits after the field's own wrapper when the field is inside one (an input with an icon,
// a ₹ prefix…), so it never lands inside the input box.
function anchorOf(el) {
  const p = el.parentElement
  if (p && p.children.length <= 3 && /\b(relative|flex)\b/.test(p.className || '') && p.tagName !== 'FORM') return p
  return el
}

let lastFocus = 0

function onInvalid(e) {
  const el = e.target
  if (!(el instanceof HTMLElement) || !el.form) return
  e.preventDefault()                                   // no browser bubble
  const anchor = anchorOf(el)
  let line = anchor.nextElementSibling
  if (!line || !line.hasAttribute(MARK)) {
    line = document.createElement('div')
    line.setAttribute(MARK, '')
    line.setAttribute('role', 'alert')
    line.className = 'text-[0.71875rem] text-red-600 mt-1'
    anchor.insertAdjacentElement('afterend', line)
  }
  line.textContent = messageFor(el)
  el.setAttribute('aria-invalid', 'true')
  const clear = () => { line.remove(); el.removeAttribute('aria-invalid') }
  el.addEventListener('input', clear, { once: true })
  el.addEventListener('change', clear, { once: true })
  // `invalid` fires for every wrong field of the form in one go — focus only the first of them
  const now = Date.now()
  if (now - lastFocus > 300) {
    lastFocus = now
    el.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
    el.focus?.({ preventScroll: true })
  }
}

export function initFormMessages() {
  if (typeof document === 'undefined' || window.__psbtFormMessages) return
  window.__psbtFormMessages = true
  document.addEventListener('invalid', onInvalid, true)   // `invalid` does not bubble — capture it
}
