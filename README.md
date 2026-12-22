# TenantPlus

TenantPlus is a Django REST API and React/Vite single-page application.

## Layout

- [backend/](backend) - Django REST Framework API, apps, settings, migrations, and SQLite database for local development.
- [frontend/](frontend) - React client application.
- [docs/](docs) - Shared project documentation and API collections.
- [manage.py](manage.py) - Root entry point for Django management commands.

## Development

Run Django commands from the repository root:

```powershell
python manage.py runserver
python manage.py check
python manage.py migrate
```

## Production deployment

Deploy the `frontend/` directory on Vercel and set `VITE_API_BASE_URL` to the
public HTTPS API base URL, including `/api` (for example,
`https://api.example.com/api`). The frontend build fails if this is missing or
not HTTPS. The Django API must run on a separate Django-compatible host with a
persistent production database.

Configure the API host with `DEBUG=False`, a strong `SECRET_KEY`, `DATABASE_URL`,
`ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, and `CSRF_TRUSTED_ORIGINS`. Configure
email and eSewa credentials for the production services you enable.
