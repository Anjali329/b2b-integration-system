/**
 * src/App.jsx
 * ───────────
 * Root application component.
 *
 * Uses react-router-dom v6 Routes to map URL paths to page components.
 * Phase 1 has only the Home page. More routes will be added in Phase 6.
 */
import { Routes, Route } from 'react-router-dom'
import Home from './pages/Home'
import './App.css'

function App() {
  return (
    <Routes>
      {/* Phase 1: Home page only */}
      <Route path="/" element={<Home />} />

      {/* Catch-all: redirect unknown paths back to home */}
      <Route path="*" element={<Home />} />
    </Routes>
  )
}

export default App
