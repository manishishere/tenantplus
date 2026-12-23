# TenantPlus

TenantPlus is a rental management platform for tenants and landlords in Nepal. It covers the full tenancy: finding a property, applying, signing an agreement, paying rent, requesting repairs, and moving out.

**Live app:** [tenantplus.vercel.app](https://tenantplus.vercel.app)

## Features

- **Accounts:** tenant and landlord roles, email verification codes, password reset, and identity document review
- **Properties:** listings with photos, search, saved properties, and listing verification
- **Applications and agreements:** rental applications, digital agreements with signatures, PDF documents, and renewals
- **Payments:** rent and advance payments through eSewa, with payment history
- **Utilities:** monthly bills and meter readings
- **Maintenance:** repair requests with photos, priority, and status tracking
- **Communication:** tenant and landlord chat, formal notices, and disputes
- **Inspections:** move-in and move-out condition checklists
- **Administration:** platform dashboard and user directory

## Tech stack

| Layer | Technology |
| --- | --- |
| Frontend | React 19, React Router 7, Vite 8, Axios |
| Backend | Python 3.12, Django 5.2, Django REST Framework |
| Authentication | JWT access tokens with refresh tokens in HttpOnly cookies |
| Database | SQLite for development, PostgreSQL for production |
| Background jobs | Django Q2 |
| Email | Brevo API or SMTP |
| Hosting | Vercel (frontend), Render (API) |

## Getting started

### Prerequisites

- Python 3.12
- Node.js 22.12 or later
- Git

### 1. Set up the backend

```bash
git clone https://github.com/manishishere/tenantplus.git
cd tenantplus

python3.12 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo       # Optional: sample data
python manage.py runserver
```

The API runs at `http://127.0.0.1:8000`. Local development needs no configuration: it uses SQLite and prints emails, including verification codes, in the terminal.

`seed_demo` creates one tenant and one landlord account. Their sign-in details are in [`seed_demo.py`](backend/accounts/management/commands/seed_demo.py). The command only runs with `DEBUG=True` and SQLite.

### 2. Set up the frontend

In a second terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open `http://localhost:5173`. The development server forwards `/api` requests to the backend.

## Configuration

Set these as environment variables, or in a `.env` file in the repository root. Never commit secrets.

### Backend

| Variable | Required in production | Description |
| --- | --- | --- |
| `DEBUG` | Yes | Set to `False` |
| `SECRET_KEY` | Yes | Long, random Django secret key |
| `DATABASE_URL` | Yes | PostgreSQL connection URL |
| `ALLOWED_HOSTS` | Yes, except on Render | Comma-separated API hostnames |
| `FRONTEND_URL` | Yes | Public frontend URL |
| `CORS_ALLOWED_ORIGINS` | No | Comma-separated origins; defaults to `FRONTEND_URL` |
| `CSRF_TRUSTED_ORIGINS` | No | Comma-separated origins; defaults to `CORS_ALLOWED_ORIGINS` |
| `BREVO_API_KEY` | For email through Brevo | Brevo API key, not an SMTP key |
| `DEFAULT_FROM_EMAIL` | For email | Verified sender, such as `TenantPlus <noreply@example.com>` |
| `ESEWA_MERCHANT_ID` | For payments | eSewa merchant code |
| `ESEWA_SECRET_KEY` | For payments | eSewa signing key |
| `ESEWA_PAYMENT_URL` | For payments | eSewa payment form URL |
| `ESEWA_VERIFY_URL` | For payments | eSewa transaction status URL |
| `MEDIA_ROOT` | For uploaded files | Directory on persistent storage |

To use SMTP instead of Brevo, leave `BREVO_API_KEY` unset and configure `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, and `EMAIL_HOST_PASSWORD`. Leave `EMAIL_BACKEND` unset unless you need to override the automatic choice.

### Frontend

| Variable | Description |
| --- | --- |
| `VITE_API_BASE_URL` | Public HTTPS API URL ending in `/api`; required for production builds |

## Testing

```bash
# Backend, from the repository root
python manage.py test

# Frontend, from frontend/
npm run lint
npm run build
```

## Deployment

### API on Render

| Setting | Value |
| --- | --- |
| Build command | `bash build.sh` |
| Start command | `bash scripts/start-api.sh` |
| Health check path | `/api/health/` |

The start script applies database migrations before starting Gunicorn. Background jobs run inside web requests by default. To use a separate worker, run `python manage.py qcluster` and set `Q_CLUSTER_WORKER_RUNNING=True` on the API service.

### Frontend on Vercel

Import the repository into Vercel. The included `vercel.json` files define the build, security headers, and the `/api` proxy. If the API address changes, update `VITE_API_BASE_URL` and the proxy destination in both `vercel.json` files.

## Project structure

```text
tenantplus/
├── backend/          Django apps and project settings
├── frontend/         React application
├── docs/             Documentation and Postman collection
├── scripts/          Setup and startup scripts
├── build.sh          Render build script
├── manage.py         Django command-line entry point
└── requirements.txt  Python dependencies
```

## API documentation

Import the [Postman collection](docs/postman/TenantPlus_Complete.postman_collection.json) to explore the API. See the [Postman guide](docs/postman/README.md) for details.
