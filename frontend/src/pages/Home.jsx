/**
 * src/pages/Home.jsx
 * ──────────────────
 * Phase 1 homepage.
 *
 * Shows:
 *   • App title and description
 *   • A live backend health-check status (fetched from GET /api/health)
 *   • Navigation placeholders for features coming in later phases
 *
 * The health check is a great first real-world test: it proves the
 * React → Vite proxy → FastAPI pipeline is wired up correctly.
 */
import { useState, useEffect } from 'react'
import api from '../services/api'

export default function Home() {
  // State for the backend health check response
  const [health, setHealth] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  useEffect(() => {
    // Fetch backend health status when the component first mounts
    api.get('/api/health')
      .then((res) => {
        setHealth(res.data)
        setError(null)
      })
      .catch((err) => {
        setError('Backend unreachable — make sure the FastAPI server is running.')
        console.error(err)
      })
      .finally(() => setLoading(false))
  }, []) // Empty dependency array → runs once on mount

  return (
    <div className="min-h-screen bg-gradient-to-br from-blue-50 to-indigo-100">
      {/* ── Header ─────────────────────────────────────────────────── */}
      <header className="bg-white shadow-sm">
        <div className="max-w-7xl mx-auto px-4 py-5 sm:px-6 lg:px-8 flex items-center gap-3">
          {/* Logo placeholder */}
          <div className="w-10 h-10 rounded-lg bg-blue-600 flex items-center justify-center">
            <span className="text-white font-bold text-lg">B2B</span>
          </div>
          <div>
            <h1 className="text-xl font-bold text-gray-900">
              EDI / XML Transaction Validator
            </h1>
            <p className="text-xs text-gray-500">B2B Integration Troubleshooting Tool</p>
          </div>
        </div>
      </header>

      {/* ── Hero ───────────────────────────────────────────────────── */}
      <main className="max-w-7xl mx-auto px-4 py-12 sm:px-6 lg:px-8">
        <div className="text-center mb-12">
          <h2 className="text-4xl font-extrabold text-gray-900 mb-4">
            Validate &amp; Troubleshoot B2B Transactions
          </h2>
          <p className="text-lg text-gray-600 max-w-2xl mx-auto">
            Upload EDI (X12) or XML files, detect errors instantly, and get
            actionable troubleshooting guidance — all in one place.
          </p>
        </div>

        {/* ── Backend Status Card ─────────────────────────────────── */}
        <div className="max-w-md mx-auto mb-12">
          <div className="bg-white rounded-xl shadow p-6 border border-gray-100">
            <h3 className="text-sm font-semibold text-gray-500 uppercase tracking-wide mb-3">
              Backend Status
            </h3>

            {loading && (
              <div className="flex items-center gap-2 text-gray-400">
                <div className="w-3 h-3 rounded-full bg-yellow-400 animate-pulse" />
                <span>Checking backend…</span>
              </div>
            )}

            {error && (
              <div className="flex items-center gap-2 text-red-600">
                <div className="w-3 h-3 rounded-full bg-red-500" />
                <span className="text-sm">{error}</span>
              </div>
            )}

            {health && (
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-green-600">
                  <div className="w-3 h-3 rounded-full bg-green-500" />
                  <span className="font-medium capitalize">{health.status}</span>
                </div>
                <div className="text-xs text-gray-400 space-y-1">
                  <p><span className="font-medium text-gray-600">App:</span> {health.app}</p>
                  <p><span className="font-medium text-gray-600">Version:</span> {health.version}</p>
                  <p><span className="font-medium text-gray-600">Time:</span> {new Date(health.timestamp).toLocaleTimeString()}</p>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* ── Feature Tiles ───────────────────────────────────────── */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
          {[
            { icon: '📄', title: 'EDI Validator', desc: 'Validate X12 835, 837, 850, 856 and 810 transaction sets (Phase 3).' },
            { icon: '🗂️', title: 'XML Validator', desc: 'Well-formedness and XSD schema validation for XML documents (Phase 4).' },
            { icon: '📊', title: 'Dashboard', desc: 'Real-time statistics on validation runs and error trends (Phase 6).' },
            { icon: '🔍', title: 'Troubleshooting', desc: 'AI-assisted error classification and fix suggestions (Phase 7).' },
            { icon: '📈', title: 'Reports', desc: 'Export validation summaries as CSV or PDF (Phase 8).' },
            { icon: '🤝', title: 'Trading Partners', desc: 'Manage partner profiles and their validation rules (Phase 5).' },
          ].map((f) => (
            <div
              key={f.title}
              className="bg-white rounded-xl shadow p-6 border border-gray-100 hover:shadow-md transition-shadow"
            >
              <div className="text-3xl mb-3">{f.icon}</div>
              <h3 className="text-lg font-semibold text-gray-800 mb-1">{f.title}</h3>
              <p className="text-sm text-gray-500">{f.desc}</p>
            </div>
          ))}
        </div>
      </main>

      {/* ── Footer ─────────────────────────────────────────────────── */}
      <footer className="mt-16 py-8 border-t border-gray-200 text-center text-xs text-gray-400">
        EDI/XML Transaction Validator — Phase 1 of 10
      </footer>
    </div>
  )
}
