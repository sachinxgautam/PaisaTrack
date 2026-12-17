# PaisaTrack – Personal Finance Manager

PaisaTrack is a Flask-based personal finance manager. This repository currently
contains a Flask application factory, SQLAlchemy and Flask-Login setup, finance
models, authenticated transaction routes, and monthly summaries.

## Requirements

- Python 3.10 or newer
- Dependencies in `requirements.txt`

## Run locally

Activate your virtual environment, then install dependencies if needed:

```powershell
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Set a secret key in your environment for persistent sessions. The app generates
a random per-process key when `SECRET_KEY` is not set, which is convenient for
local startup but will invalidate sessions after a restart.

```powershell
$env:SECRET_KEY = [guid]::NewGuid().ToString('N')
python run.py
```

By default, SQLite data is stored at `instance/paisatrack.db`. Set
`DATABASE_URL` to use another SQLAlchemy database URL. The health endpoint is
available at <http://127.0.0.1:5000/health>. It runs a database `SELECT 1` and
returns a generic `503` status if the database is unavailable.

## Supabase PostgreSQL and Vercel

For a Vercel deployment, copy the connection URI from **Supabase → Connect →
Transaction pooler** (shared pooler, port `6543`). Add it as the `DATABASE_URL`
environment variable in the Vercel project settings; also set `SECRET_KEY` to
a strong, private random value. Do not commit either value or paste the real
database password into source files. Supabase's dashboard-generated URI handles
the required username and password encoding.

The application accepts the standard `postgresql://` URI (and legacy
`postgres://` URLs), selects the installed Psycopg 3 driver, requires SSL when
no `sslmode` is specified, and configures the Supabase transaction pooler with
no client-side connection pool or prepared statements. PostgreSQL connections
have a 10-second connection timeout. For other PostgreSQL hosts, it enables
connection health checks and uses a small recyclable pool.

Local development continues to use `instance/paisatrack.db` and initializes
missing tables automatically when `DATABASE_URL` is unset. Vercel requires
`DATABASE_URL` and never falls back to SQLite. It also does not run schema DDL
when a serverless function starts. Initialize a new or reset Supabase database
once from a trusted terminal:

```text
python scripts/init_database.py --verify-registration
```

The script uses `DATABASE_URL` from the process environment or prompts for it
with input hidden. It creates missing tables and applies the existing additive
`user.name` compatibility update. It never prints the URL, drops tables, or
deletes existing records. `--verify-registration` also exercises the
registration endpoint with a uniquely named temporary account and removes only
that account after success. The equivalent Flask CLI command is
`flask --app index:app init-db` when `DATABASE_URL` is already set. For ongoing
schema evolution, use explicit reviewed migrations; `create_all()` does not
alter existing table definitions beyond that additive compatibility step.

For local testing against Supabase, set `DATABASE_URL` in the shell or IDE
process environment before starting the app. Keep the production value in
Vercel's encrypted environment-variable settings; this application does not
load database credentials from a source-controlled file.

### Vercel deployment

The root `index.py` exports the Flask WSGI app. `vercel.json` selects Vercel's
Flask framework preset and includes the app's templates in the function
bundle. The WSGI entrypoint is the root `index.py`; the preset sends application
routes to Flask. Vercel serves `public/static/` assets directly, while the Flask
static endpoint points to that same directory for local development. No custom
path rewrite is used, so Flask receives the original page and API route paths.

Before the first deployment, open the Vercel project settings and add these
environment variables for the Production environment (and Preview if needed):

- `DATABASE_URL`: copy the Supabase shared **Transaction pooler** URI from the
  Supabase Connect panel; it should use port `6543`.
- `SECRET_KEY`: a long, random, private key. Keep the same value across
  instances and deployments.
- `SESSION_COOKIE_SECURE`: `true` so session cookies are sent only over HTTPS.

All three variables must be configured in Vercel. `DATABASE_URL` must be the
Supabase shared transaction pooler URI on port `6543`; missing or non-pooler
URLs fail app initialization with a configuration error instead of selecting
SQLite. Set the variables separately for each Vercel environment you use.

Do not put real values in this repository. SQLite remains the default when
`DATABASE_URL` is unset only for local development. Vercel deployment is a
separate manual step; this repository setup does not trigger a deployment.

## Initial structure

- `app/__init__.py` creates and configures the Flask app and extensions.
- `app/models.py` defines the `User`, `Transaction`, and `Budget` models.
- `app/routes.py` contains authentication, profile, transaction, budget, and
  summary endpoints.
- `app/templates/` contains the UI templates; `public/static/` contains CSS and
  JavaScript served from Vercel's static asset directory.
- `run.py` is the local development entry point.
- `instance/` stores local SQLite data and instance-specific files.

The browser UI is available at `/login`, `/register`, and the protected
`/dashboard`, `/transactions`, `/budgets`, `/analytics`, and `/settings` pages.
Display preferences are stored locally in the browser; all financial values and
charts come from the signed-in user's database records.

## Backend API

Register at `POST /api/auth/register` with `name`, `email`, and `password`, or
sign in at `POST /api/auth/login` with `email` and `password`. Passwords must be
8–128 characters. The profile endpoint is `GET /api/auth/profile`; sign out with
`POST /api/auth/logout`.

Fetch `GET /api/auth/csrf` first and send its `csrf_token` as the
`X-CSRF-Token` header on every `POST`, `PUT`, `PATCH`, and `DELETE` request.
Registration and login responses include a fresh token for the new session.
All finance routes require an authenticated Flask-Login session. Transaction
creation accepts `amount`, `transaction_type` (`income` or `expense`), and
`category`; `description` and ISO `date` (`YYYY-MM-DD`) are optional. Amounts
must be positive and use at most two decimal places. Summary routes accept an
optional `month=YYYY-MM` query parameter and default to the current month.

- `GET` / `POST` `/api/transactions`
- `GET` / `PUT` / `PATCH` / `DELETE` `/api/transactions/<id>`
- `GET` / `POST` `/api/budgets`
- `GET` / `PUT` / `PATCH` / `DELETE` `/api/budgets/<id>`
- `GET` `/api/summary/monthly`
- `GET` `/api/summary/categories`

Run the backend tests with:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```
