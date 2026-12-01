/**
 * src/main.jsx
 * ────────────
 * React application bootstrap.
 *
 * StrictMode wraps the app to surface potential problems during development
 * (extra render cycles, deprecated API warnings, etc.).
 * It has zero effect on the production build.
 */
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import './index.css'
import App from './App.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    {/* BrowserRouter enables client-side routing via react-router-dom */}
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
)
