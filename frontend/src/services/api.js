/**
 * src/services/api.js
 * ───────────────────
 * Centralised Axios instance for all backend API calls.
 *
 * Why a central instance?
 *   • One place to set the base URL — change it once and all calls update.
 *   • One place to add auth headers, error interceptors, etc. in later phases.
 *   • Components never hard-code 'http://127.0.0.1:8000' themselves.
 *
 * During development the Vite proxy (vite.config.js) forwards /api/* to
 * port 8000, so VITE_API_BASE_URL can be left empty or set to ''.
 * In production set VITE_API_BASE_URL to the real backend domain.
 */
import axios from 'axios'

const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '',
  headers: {
    'Content-Type': 'application/json',
  },
  timeout: 10000, // 10 seconds — avoids hanging requests
})

// ── Response interceptor (Phase 9 will add auth token refresh here) ──────────
api.interceptors.response.use(
  (response) => response,
  (error) => {
    // Log unexpected errors during development
    if (import.meta.env.DEV) {
      console.error('[API Error]', error.response?.status, error.message)
    }
    return Promise.reject(error)
  }
)

export default api
