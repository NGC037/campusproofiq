# CampusProof IQ — Native Windows 11 Environment Setup

> **Phase:** 1.1 — Backend Foundation & Python 3.14.2 Bootstrap  
> **Architecture:** Native Windows 11 (No Docker / No Docker Compose, `DEC-022`)  
> **Runtime:** Python 3.14.2 + FastAPI + SQLAlchemy 2.0 + Psycopg 3 + Alembic + PostgreSQL 18.3

---

## 1. Prerequisites

| Tool | Expected Version | Verify Command |
|---|---|---|
| Python (via Windows launcher) | `3.14.2` | `py -3.14 --version` |
| PostgreSQL Windows service | `18.3` (`postgresql-x64-18`) | `psql --version` / `pg_isready` |
| Node.js (Phase 1.6+) | `24.x` LTS/Current | `node --version` |
| pnpm (Phase 1.6+) | `11.x` | `pnpm --version` |

---

## 2. Create & Activate Python 3.14.2 Virtual Environment

From the repository root (`C:\Users\Neha\campusproofiq`):

```bat
py -3.14 -m venv .venv
.venv\Scripts\activate
python --version
```

Expected output:

```text
Python 3.14.2
```

Upgrade pip and install Phase 1.1 backend + dev dependencies:

```bat
python -m pip install --upgrade pip
python -m pip install -e ".\backend[dev]"
```

For exact reproducible installs from the tested snapshot:

```bat
python -m pip install -r backend\requirements.lock.txt
```

---

## 3. Environment Configuration

Copy the template to `.env` (gitignored — never commit `.env`):

```bat
copy .env.example .env
```

Set `DATABASE_URL` locally in `.env` using the **Psycopg 3** driver scheme:

```text
DATABASE_URL=postgresql+psycopg://<user>:<password>@127.0.0.1:5432/<database>
```

- **Do not** paste real credentials into chat, issues, or documentation.
- When `DATABASE_URL` is blank in `development` / `test`, the API still boots and `GET /api/v1/health/live` returns `200`, while `GET /api/v1/health/ready` honestly returns `503` (`"database": "unconfigured"`).
- In `staging` / `production`, startup fails fast if `DATABASE_URL` is missing, `DEBUG=true`, or `CORS_ALLOWED_ORIGINS` includes `*`.

---

## 4. Running the Backend Locally

From `backend/` (with `.venv` activated):

```bat
cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Verify health endpoints:

- Liveness: `http://127.0.0.1:8000/api/v1/health/live`
- Readiness: `http://127.0.0.1:8000/api/v1/health/ready`
- Interactive OpenAPI docs (non-production only): `http://127.0.0.1:8000/docs`

> **Windows Async Note (Psycopg 3):** Psycopg 3's asynchronous interface requires `SelectorEventLoop` on Windows rather than the default `ProactorEventLoop`. When running live async DB queries from custom scripts/tests on Windows, pass `loop_factory=asyncio.SelectorEventLoop` to `asyncio.Runner` (or configure Uvicorn with `--loop` / `asyncio.SelectorEventLoop`). Verify live async queries against PostgreSQL 18.3 once local DB credentials are configured in Phase 1.2.

---

## 5. Quality Checks & Tests

From `backend/` (with `.venv` activated):

```bat
ruff check app tests migrations
mypy app migrations/env.py
pytest
```

---

## 6. Alembic Migrations (Phase 1.2+)

Alembic is wired to **synchronous Psycopg 3** using `DATABASE_URL` from `app.core.config.Settings` (zero hardcoded credentials in `alembic.ini`). No migrations exist in Phase 1.1.

Once database credentials are configured in `.env` and migrations are introduced in Phase 1.2:

```bat
cd backend
alembic current
alembic upgrade head
```

---

## 7. Security Notes

- Never commit `.env`, `.venv/`, private keys, or real student PII.
- Confirm your local `postgresql-x64-18` service's `pg_hba.conf` and firewall restrict remote access as appropriate.
- Redis, Celery/RQ/ARQ, Docker, MFA, and external cloud SDKs are **not** part of Phase 1.1.
