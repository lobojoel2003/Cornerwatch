# Deploying Cornerwatch

Cornerwatch is a Django application backed by PostgreSQL with PostGIS. The published
container image includes GDAL 3.10, gunicorn and the static files.

## With Docker

```bash
docker pull ghcr.io/lobojoel2003/cornerwatch:1.0.0
```

| Tag | Meaning |
| --- | --- |
| `1.0.0`, `1.0`, `1`, `latest` | Released versions (semantic versioning) |
| `1.0.0-build.N` | A release pinned to its build number |
| `edge` | The latest green build of `main` |
| `sha-<commit>` | One exact commit of `main` |

The quickest start is the compose file attached to every release:

```bash
curl -LO https://github.com/lobojoel2003/Cornerwatch/releases/download/v1.0.0/cornerwatch-1.0.0-docker-compose.yml
docker compose -f cornerwatch-1.0.0-docker-compose.yml up
```

It starts PostGIS and Cornerwatch with the Riverbend demo. For real use set at least:

```bash
CORNERWATCH_DEMO=0
DJANGO_SECRET_KEY=<long random string>
DJANGO_ALLOWED_HOSTS=cornerwatch.example.gov
DJANGO_CSRF_TRUSTED_ORIGINS=https://cornerwatch.example.gov
DJANGO_SECURE=1
CORNERWATCH_SITE_URL=https://cornerwatch.example.gov
```

and an SMTP server (`EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`,
`EMAIL_USE_TLS`). All settings are listed in [`.env.example`](../.env.example).

The container runs migrations on start (`CORNERWATCH_MIGRATE=1`), listens on port 8000
and reports health at `/healthz`. Mount a volume at `/data/media` for photos and corner
records, and terminate TLS at your proxy (it must send `X-Forwarded-Proto`).

## First user

```bash
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py setup_roles --user alice --role Coordinator
```

Roles:

| Role | Can |
| --- | --- |
| Coordinator | Import data, edit projects, send requests, upload records, exclude monuments, close projects |
| Field surveyor | Record visits, ties and photos; upload corner records |
| Viewer | See everything, change nothing |

## Daily reminders

Run once a day (cron, a Kubernetes CronJob, or the `reminders` compose profile):

```bash
python manage.py cornerwatch_reminders            # remind engineers who were already asked
python manage.py cornerwatch_reminders --send-initial  # also send first requests automatically
```

Set `CORNERWATCH_COORDINATOR_EMAIL` to also receive a digest of projects at risk.

## Basemap

By default the map draws only your reference layers (street centerlines, parcels),
which needs no third-party service and works offline. To add a raster basemap, set
`CORNERWATCH_BASEMAP_TILES` to an XYZ URL your agency is allowed to use, such as your
GIS department's tile service, and `CORNERWATCH_BASEMAP_ATTRIBUTION`.

## Without Docker

Install Python 3.12+, GDAL 3.9+ and the packages in `requirements.txt`, set the
environment variables above, then:

```bash
python manage.py migrate
python manage.py collectstatic --noinput
gunicorn cornerwatch.wsgi:application --config docker/gunicorn.conf.py
```
