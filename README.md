# EDI/XML Transaction Validator & Troubleshooting Tool

> A full-stack B2B integration platform for validating EDI (X12) and XML transactions in real time.

## Tech Stack

| Layer    | Technology                              |
|----------|-----------------------------------------|
| Backend  | Python 3.13, FastAPI, Uvicorn           |
| Database | PostgreSQL + SQLAlchemy (Phase 3)       |
| Frontend | React 18, Vite, Tailwind CSS            |

---

## Project Structure

```
b2b-transaction-validator/
├── backend/
│   ├── app/
│   │   ├── main.py          ← FastAPI entry point
│   │   ├── api/             ← Route handlers
│   │   ├── core/            ← Config, settings
│   │   ├── database/        ← DB engine & session (Phase 3)
│   │   ├── models/          ← ORM models (Phase 2)
│   │   ├── schemas/         ← Pydantic schemas (Phase 2)
│   │   ├── services/        ← Business logic
│   │   ├── parsers/         ← EDI & XML parsers (Phase 3-4)
│   │   ├── validators/      ← Validation rules (Phase 3-4)
│   │   ├── troubleshooting/ ← Error classification (Phase 7)
│   │   ├── reports/         ← Report generation (Phase 8)
│   │   └── utils/           ← Shared utilities
│   ├── tests/
│   ├── uploads/
│   ├── requirements.txt
│   └── .env
├── frontend/
│   ├── src/
│   │   ├── pages/           ← Page components
│   │   ├── components/      ← Reusable UI components
│   │   ├── layouts/         ← Layout wrappers
│   │   ├── services/        ← Axios API client
│   │   ├── hooks/           ← Custom React hooks
│   │   └── assets/          ← Images, icons
│   ├── tailwind.config.js
│   └── vite.config.js
├── .gitignore
├── .env.example
└── README.md
```

---

## Quick Start

### 1 — Backend

```powershell
# From the project root
cd backend

# Activate virtual environment
.\venv\Scripts\Activate.ps1

# Start the FastAPI server
uvicorn app.main:app --reload --port 8000
```

- API root: http://127.0.0.1:8000
- Swagger docs: http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/api/health

### 2 — Frontend

```powershell
# In a second terminal, from the project root
cd frontend
npm install      # first time only
npm run dev
```

- Frontend: http://localhost:5173

### 3 — Run Tests

```powershell
# Inside backend/ with venv activated
pytest tests/ -v
```

---

## Development Phases

| Phase | Feature                              | Status  |
|-------|--------------------------------------|---------|
| 1     | Project scaffolding & health check   | ✅ Done |
| 2     | Data models & DB migrations          | ⏳ Next |
| 3     | EDI Validator engine                 | 🔜      |
| 4     | XML Validator engine                 | 🔜      |
| 5     | REST API endpoints                   | 🔜      |
| 6     | Frontend Dashboard                   | 🔜      |
| 7     | File upload & batch processing       | 🔜      |
| 8     | Reporting & export                   | 🔜      |
| 9     | Authentication & multi-tenancy       | 🔜      |
| 10    | Polish & production readiness        | 🔜      |
