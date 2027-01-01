# Smart Home Automation Dashboard

## Overview
Flask dashboard for simulated smart-home devices (lights, fans, AC, locks, CCTV) with login-protected APIs.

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
AUTH_REQUIRED=0
DATABASE_URL=postgresql+psycopg2://...
SECRET_KEY=change-me
DB_FALLBACK_TO_SQLITE=0
AUTO_BOOTSTRAP_DB_ON_STARTUP=0
ENABLE_IOT_SIMULATION=0
```

### 4. Deploy and initialize database

After first deploy:
1. Open `https://YOUR-VERCEL-APP.vercel.app/init_db`
2. Then open:
   - `https://YOUR-VERCEL-APP.vercel.app/dashboard`
   - `https://YOUR-VERCEL-APP.vercel.app/mobile`

Notes:
- Use PostgreSQL on Vercel (do not rely on SQLite in serverless).
- SSE/background simulation is not reliable in serverless runtime; polling-based dashboard APIs still work.

## Deploy on Netlify (Frontend) + Flask Backend

Netlify hosts the dashboard UI in this setup.  
Run the Flask API on a backend host (for example Render/Railway/Fly.io) and connect it from Netlify.

### 1. Deploy Flask backend first

Set at least these env vars on backend:
```bash
AUTH_REQUIRED=0
DATABASE_URL=postgresql+psycopg2://...
SECRET_KEY=change-me
```

Then run schema/seed once (from backend shell or CI):
```bash
python db_init.py
```

### 2. Deploy frontend to Netlify

This repo already includes `netlify.toml` + `scripts/build-netlify.sh`:
- Build command creates `dist/` (desktop + mobile + static assets)
- Build command also generates `dist/_redirects`
- Publish directory is `dist`

So in Netlify:
1. Import this repo
2. Keep default settings (Netlify reads `netlify.toml`)
3. In Site settings -> Environment variables, add:
   - `BACKEND_API_URL=https://YOUR-FLASK-BACKEND`
4. Trigger deploy (or redeploy)

### 3. Connect Netlify UI to your backend API

After `BACKEND_API_URL` is set, open normally:
- `https://YOUR-NETLIFY-SITE.netlify.app/`
- `https://YOUR-NETLIFY-SITE.netlify.app/mobile/`

Optional fallback (if env var not set yet): use `api_base` query
```text
https://YOUR-NETLIFY-SITE.netlify.app/?api_base=https://YOUR-FLASK-BACKEND
https://YOUR-NETLIFY-SITE.netlify.app/mobile/?api_base=https://YOUR-FLASK-BACKEND
```

The dashboard stores `api_base` in browser localStorage, so you only need to pass it once per browser.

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
  -e POSTGRES_PASSWORD=password \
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
```bash
venv/bin/python db_init.py
```

This is idempotent:
- Creates missing tables
- Creates admin user if missing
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
venv/bin/flask run --host=0.0.0.0 --port=5001 --no-reload
```

Auth mode:
```bash
# default: open dashboard mode (no login required)
export AUTH_REQUIRED=0

# optional: require login for dashboard and APIs
export AUTH_REQUIRED=1
```

Open:
- Desktop: `http://127.0.0.1:5001`
- Mobile: `http://127.0.0.1:5001/mobile`

Login (default seed credentials):
- Email: `admin@example.com`
- Password: `password`

## Arduino UNO Serial Bridge (USB to Flask)

If UNO is connected over USB (no direct Wi-Fi on UNO), use the bridge script:

### 1. Keep Flask running
```bash
venv/bin/flask run --host=0.0.0.0 --port=5001 --no-reload
```

### 2. List serial ports
```bash
venv/bin/python arduino_serial_bridge.py --list-ports
```

### 3. Start bridge
```bash
venv/bin/python arduino_serial_bridge.py --port /dev/tty.usbmodem1101 --baud 9600 --base-url http://127.0.0.1:5001
```

If `--port` is omitted, bridge auto-selects a likely USB serial port.

### 4. Arduino serial line format
Command lines:
```text
CMD,LED1,ON
CMD,FAN,SPEED_70
CMD,LOCK,LOCK
```

Sensor lines:
```text
SENSOR,temp,living,27.8
SENSOR,humidity,living,51.2
```

JSON lines are also supported:
```json
{"cmd":"LED1","action":"ON"}
{"type":"temp","location":"living","value":27.8}
```

## Notes
- `/init_db` is login-protected when `AUTH_REQUIRED=1`; in open mode it is accessible without login.
- If your password contains special URL chars (`@`, `#`, `%`), URL-encode it in `DATABASE_URL`.
- To verify DB URL at runtime, check `config.py` resolution order:
  1. `DATABASE_URL`
  2. `POSTGRES_*` env parts
  3. `sqlite:///smart_home.db`
## Install from PyPI

After the `v1.0.0` release is published to PyPI, install and run the dashboard with:

```bash
python -m pip install smart-home-dashboard
python -m smart_home_dashboard
```

By default the app listens on `0.0.0.0:5000`. Configure `FLASK_HOST`, `FLASK_PORT`,
`SECRET_KEY`, and `DATABASE_URL` with environment variables for your deployment.
Set `ADMIN_EMAIL` and `ADMIN_PASSWORD` before starting the app in a real deployment.

## Release and PyPI publishing

Publishing a GitHub release triggers `.github/workflows/publish-pypi.yml`, which builds
the wheel and source distribution and publishes them to PyPI using trusted publishing.
Before the first release, configure a PyPI pending trusted publisher with owner
`avestanwar12-del`, repository `smart-home-dashboard`, workflow `publish-pypi.yml`,
and environment `pypi`. No PyPI token needs to be stored in GitHub.
