import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App.jsx'
import { AuthProvider } from './auth/AuthContext.jsx'
import ErrorBoundary from './components/common/ErrorBoundary.jsx'
import { initFontScale } from './lib/fontScale.js'
import { initFormMessages } from './lib/formInvalid.js'
import { initTableScroll } from './lib/tableScroll.js'
import './index.css'

initFontScale()
initFormMessages()   // the app's own required-field line, never the browser's English bubble (QA 2026-12-13)

initTableScroll()   // wide tables: pinned Actions column + edge hint while they scroll sideways (UI audit 2026-12-16)

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <ErrorBoundary>
      <BrowserRouter>
        <AuthProvider>
          <App />
        </AuthProvider>
      </BrowserRouter>
    </ErrorBoundary>
  </React.StrictMode>,
)
