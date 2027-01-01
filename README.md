# Smart Home Automation Dashboard

## Overview
Flask dashboard for simulated smart-home devices (lights, fans, AC, locks, CCTV). Set `AUTH_REQUIRED=1` to require login for protected routes.

Database support:
- `SQLite` (default fallback)
- `PostgreSQL` (recommended for proper multi-device/shared usage)

## Deploy on Vercel (Flask App)

This repo is now prepared for Vercel with:
- `.vercelignore` (smaller upload bundle)
- Vercel-safe defaults in `app.py`:
  - SQLite fallback disabled by default on Vercel
  - Background IoT simulation disabled by default on Vercel

### 1. Push code to GitHub/GitLab

Vercel deploys from your repo.

### 2. Import project in Vercel

1. Vercel Dashboard -> `Add New...` -> `Project`
2. Import this repository
3. Framework preset: `Other`
4. Leave build command empty (Flask Python runtime auto-detected)

### 3. Set environment variables in Vercel

Add these in Project -> `Settings` -> `Environment Variables`:

```bash
DATABASE_URL=postgresql+psycopg2://...
SECRET_KEY=<generate-a-long-random-value>
ADMIN_EMAIL=admin@example.com
ADMIN_PASSWORD=<set-a-unique-strong-password>
AUTH_REQUIRED=1
DB_FALLBACK_TO_SQLITE=0
AUTO_BOOTSTRAP_DB_ON_STARTUP=1
ENABLE_IOT_SIMULATION=0
```

Set `SECRET_KEY` and `ADMIN_PASSWORD` to private, unique values in the host's environment settings. Do not use the example placeholders. Startup bootstrap creates missing tables, the initial admin account, and seed devices idempotently.

After deployment, sign in at `/login`, then open `/dashboard` or `/mobile`.

Notes:
- Use PostgreSQL on Vercel (do not rely on SQLite in serverless).
- SSE/background simulation is not reliable in serverless runtime; polling-based dashboard APIs still work.

The Flask app serves its UI directly. This repository does not include a Netlify build configuration or the standalone Arduino serial bridge script; deploy the Flask app on a Python-capable host.

## Database Setup (Proper PostgreSQL Flow)

### 1. Install PostgreSQL
macOS (Homebrew):
```bash
brew install postgresql
brew services start postgresql
```

Or Docker:
```bash
docker run --name smart-home-postgres \
  -e POSTGRES_PASSWORD=replace-with-a-strong-password \
  -p 5432:5432 \
  -d postgres:16
```

### 2. Create DB + App User
```bash
psql postgres
CREATE USER smart_home_user WITH PASSWORD 'StrongPass123!';
CREATE DATABASE smart_home_db OWNER smart_home_user;
GRANT ALL PRIVILEGES ON DATABASE smart_home_db TO smart_home_user;
\q
```

### 3. Install Project Dependencies
```bash
cd /Users/mac/Desktop/smart-home-dashboard
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 4. Point App to PostgreSQL
Use `DATABASE_URL` (preferred):
```bash
export DATABASE_URL="postgresql+psycopg2://smart_home_user:StrongPass123!@localhost:5432/smart_home_db"
```

Alternative env parts (if `DATABASE_URL` is not set):
```bash
export POSTGRES_USER="smart_home_user"
export POSTGRES_PASSWORD="StrongPass123!"
export POSTGRES_HOST="localhost"
export POSTGRES_PORT="5432"
export POSTGRES_DB="smart_home_db"
```

### 5. Initialize/Seed Schema (Safe by Default)
For a protected deployment, configure a unique admin password before initializing:
```bash
export ADMIN_EMAIL="admin@example.com"
export ADMIN_PASSWORD="replace-with-a-unique-strong-password"
```

Set `SECRET_KEY` as well before starting with `AUTH_REQUIRED=1`.

```bash
venv/bin/python db_init.py
```

This is idempotent:
- Creates missing tables
- Creates the admin user if missing and `ADMIN_PASSWORD` is configured
- Adds missing seed devices
- Does **not** drop data by default

Useful options:
```bash
# Dangerous: reset all tables
venv/bin/python db_init.py --reset

# Reset existing admin password
venv/bin/python db_init.py --reset-admin-password --admin-password "NewStrongPassword"

# Update status values for already seeded devices
venv/bin/python db_init.py --update-existing-devices
```

### 6. Run the App
```bash
export FLASK_APP=app
venv/bin/flask run --host=127.0.0.1 --port=5001 --no-reload
```

Auth mode:
```bash
# default: open dashboard mode (no login required)
export AUTH_REQUIRED=0

# protected mode: configure SECRET_KEY and ADMIN_PASSWORD first
export AUTH_REQUIRED=1
```

Open:
- Desktop: `http://127.0.0.1:5001`
- Mobile: `http://127.0.0.1:5001/mobile`

## Arduino API

The standalone USB serial bridge script is not included. A device or trusted client can send JSON directly:

```json
{"cmd":"LED1","action":"ON"}
```

```bash
curl -X POST http://127.0.0.1:5001/api/arduino/command \
  -H 'Content-Type: application/json' \
  -d '{"cmd":"LED1","action":"ON"}'
```

Sensor updates use `/api/arduino/sensor`:
```json
{"type":"temp","location":"living","value":27.8}
```

For deployments with `AUTH_REQUIRED=1`, configure `ARDUINO_API_TOKEN` and send it in an `X-Arduino-Token` header:

```bash
curl -X POST https://YOUR-FLASK-APP/api/arduino/command \
  -H 'Content-Type: application/json' \
  -H 'X-Arduino-Token: YOUR_CONFIGURED_TOKEN' \
  -d '{"cmd":"LED1","action":"ON"}'
```

Set `ARDUINO_CORS_ORIGINS` only when a browser-based client needs cross-origin access.

## Notes
- If your password contains special URL chars (`@`, `#`, `%`), URL-encode it in `DATABASE_URL`.
- Database configuration resolution order:
  1. `DATABASE_URL`
  2. `POSTGRES_*` env parts
  3. `sqlite:///smart_home.db`
