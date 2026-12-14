import React, { createContext, useContext, useEffect, useRef, useState } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { AuthAPI, getToken, setToken } from '../api/client.js'
import { toast } from '../components/common/Dialog.jsx'

const AuthCtx = createContext(null)
const USER_KEY = 'psbt_user'
// Why this tab was signed out / switched, shown once on the login page or as a toast (QA 2026-12-13, 1-4 / 1-15)
export const LOGOUT_REASON_KEY = 'psbt_logout_reason'
const SWITCH_NOTICE_KEY = 'psbt_switch_notice'

function loadUser() {
  try { return JSON.parse(localStorage.getItem(USER_KEY)) } catch { return null }
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(loadUser)
  const [ready, setReady] = useState(false)
  const userRef = useRef(user)
  userRef.current = user

  // On boot, if we have a token, confirm it's still valid.
  useEffect(() => {
    let alive = true
    async function boot() {
      if (getToken()) {
        try {
          const me = await AuthAPI.me()
          if (alive) applyUser(me)
        } catch (ex) {
          // Only a rejected session signs out; a network blip or server error on
          // reload keeps the cached user (the next call retries).
          if (alive && ex?.status === 401) signOut()
        }
      } else if (loadUser()) {
        // A cached user with no token is a stale/expired session — treat as
        // signed-out so the guard sends them to login instead of rendering the
        // admin shell tokenless (which would 401 every request).
        if (alive) signOut()
      }
      if (alive) setReady(true)
      const notice = sessionStorage.getItem(SWITCH_NOTICE_KEY)
      if (alive && notice) {
        sessionStorage.removeItem(SWITCH_NOTICE_KEY)
        setTimeout(() => toast(notice, 'info'), 0)
      }
    }
    boot()
    return () => { alive = false }
  }, [])

  // One browser, one signed-in staff member (QA 2026-12-13, 1-4). The session (token + user) is shared by
  // every tab, so when another tab signs out or signs in as someone else this tab follows at once — it
  // must never show one person's menu while acting as another.
  useEffect(() => {
    function onStorage(e) {
      if (e.storageArea !== localStorage || (e.key !== USER_KEY && e.key !== null)) return
      const next = loadUser()
      const cur = userRef.current
      if (!next) {
        if (cur) sessionStorage.setItem(LOGOUT_REASON_KEY, 'You were signed out in another tab.')
        setUser(null)       // RequireAuth sends a staff screen to the login page
      } else if (cur && cur.id !== next.id) {
        sessionStorage.setItem(SWITCH_NOTICE_KEY, 'Someone signed in as another user in another tab — this tab now shows that user.')
        window.location.replace('/admin')      // fresh start: the old user's menus, lists and filters go
      } else {
        setUser(next)       // same person (e.g. a new token after a password change) or a sign-in elsewhere
      }
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  function applyUser(u) {
    localStorage.setItem(USER_KEY, JSON.stringify(u))
    setUser(u)
  }

  // Completes a successful login: store token + user.
  function completeLogin({ access_token, user: u }) {
    setToken(access_token)
    if (u) applyUser(u)
    return u
  }

  function signOut() {
    setToken(null)
    localStorage.removeItem(USER_KEY)
    setUser(null)
  }

  // User-initiated sign out: end the server session first (revokes the token and
  // clears the cookie); a failure there must not keep the user signed in here.
  async function logout() {
    try { await AuthAPI.logout() } catch { /* already expired / offline — sign out locally anyway */ }
    signOut()
  }

  // Update user state (e.g., after password change)
  function updateUser(u) {
    applyUser(u)
  }

  // Back-compat: session object mirrors old shape ({ type:'staff', role, name })
  const session = user ? { type: 'staff', role: user.role, name: user.name, email: user.email } : null

  return (
    <AuthCtx.Provider value={{ user, session, ready, completeLogin, logout, updateUser }}>
      {children}
    </AuthCtx.Provider>
  )
}

export const useAuth = () => useContext(AuthCtx)

// Route guard — redirects staff to the staff login when not authenticated.
export function RequireAuth({ children }) {
  const { user, ready } = useAuth()
  const location = useLocation()
  if (!ready) return null   // avoid a flash of the login page during boot
  if (!user) return <Navigate to="/staff-login" replace state={{ from: location.pathname }} />
  return children
}

// Convenience: does the current user have a given module (Admin = all).
export function useHasModule() {
  const { user } = useAuth()
  return (mod) => {
    if (!user) return false
    if (['Admin', 'Administrator'].includes(user.role)) return true
    return (user.modules || '').split(',').map((m) => m.trim()).includes(mod)
  }
}
