<p align="center">
  <img src="docs/images/banner.svg" alt="Cornerwatch: protecting survey monuments from road work" width="100%">
</p>

<p align="center">
  <a href="https://github.com/lobojoel2003/Cornerwatch/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/lobojoel2003/Cornerwatch/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/lobojoel2003/Cornerwatch/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/lobojoel2003/Cornerwatch?color=0f6b6e"></a>
  <a href="https://github.com/lobojoel2003/Cornerwatch/pkgs/container/cornerwatch"><img alt="Container image" src="https://img.shields.io/badge/ghcr.io-cornerwatch-16303d?logo=docker&logoColor=white"></a>
  <img alt="Python 3.12 | 3.13" src="https://img.shields.io/badge/python-3.12%20%7C%203.13-3776AB?logo=python&logoColor=white">
  <img alt="Django 5.2 LTS" src="https://img.shields.io/badge/django-5.2%20LTS-0C4B33?logo=django&logoColor=white">
  <img alt="PostGIS" src="https://img.shields.io/badge/PostGIS-3-336791?logo=postgresql&logoColor=white">
  <a href="LICENSE"><img alt="License: AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-e0b55a"></a>
</p>

**Cornerwatch matches upcoming road projects to the survey monuments inside them and follows
each monument until its corner record is filed.** Load the monument layer and the year's paving
list, and the map shows every project with the monuments in its work zone and a countdown to its
start. Cornerwatch emails the project engineer a perpetuation request, gives the field surveyor
an offline packet with photos and ties for every monument, and closes a project only when the
post-construction corner records are uploaded.

<p align="center">
  <img src="docs/images/map.png" alt="Map of Riverbend's paving program: work zones coloured by urgency with countdown badges, monuments coloured by status, and a sidebar of projects sorted by what needs action" width="100%">
  <br><sub>The work-zone map with the bundled Riverbend demo (a fictional town). Countdown badges show days to construction; monuments are coloured by where they are in the lifecycle.</sub>
</p>

## Contents

- [Why](#why)
- [What it does](#what-it-does)
- [Quick start](#quick-start)
- [How the workflow runs](#how-the-workflow-runs)
- [Importing your data](#importing-your-data)
- [Configuration](#configuration)
- [Architecture](#architecture)
- [Versions, builds and releases](#versions-builds-and-releases)
- [Development](#development)
- [License](#license)

## Why

Property lines are tied to small survey monuments set in streets and fields, and paving and
utility work destroys them. California law requires a licensed land surveyor or civil engineer
to reference monuments before a street is improved or resurfaced, reset them afterwards and file
corner records with the county surveyor
([Stanislaus County FAQ](https://www.stancounty.com/publicworks/pdf/mon_preservation_faq.pdf)).

- California surveyors' guidance for inspectors says monuments have been destroyed "on a regular
  basis" and that resetting one can cost $500 to $5,000 or more
  ([CLSA handout](https://www.californiasurveyors.org/assets/MonumentPreservation/Handout%20for%20Inspectors%20%20Contractors.pdf)).
- A March 2026 audit in Clackamas County, Oregon counted about 7,430 public land corners, 350 to
  400 priority corners not visited since 1985, and four tracking systems with limited integration;
  a new tracking system is not due until the end of 2028
  ([Clackamas County audit](https://www.clackamas.us/internalaudit/public-land-corners)).

Monument records live in GIS layers, scanned corner records and one-off city apps such as
[SF-Survey-Monuments](https://github.com/blovato/SF-Survey-Monuments) (last updated in 2016).
None of them links monuments to the capital project list or tells a contractor which monuments
sit in a work zone. Cornerwatch does exactly that, and keeps going until the paperwork is done.

## What it does

### See what is at risk, and how soon

The dashboard puts the next construction starts first, with how many monuments each one still
needs referenced, what is overdue, which projects still need a request, and which are ready to
close.

<img src="docs/images/dashboard.png" alt="Dashboard with key figures, upcoming construction with countdowns and progress bars, overdue projects, projects needing a request, and recent activity" width="100%">

### Follow every monument in a project

Each project shows its work zone, a lifecycle stepper, every monument with its status, ties,
photos and records, the requests sent and acknowledged, and a full timeline.

<img src="docs/images/project.png" alt="Project page for Elm St Overlay: 9 days to start, lifecycle counts, work-zone map, monument table, engineer details, request acknowledged, close-out blocked until records are filed" width="100%">

### Ask the engineer, with everything they need

One click sends the project engineer a perpetuation request: the legal requirement in plain
language, each monument with coordinates, a CSV attachment, a link to the field packet and a
signed **Acknowledge** link that needs no account. Reminders go out automatically as the start
date approaches.

<p align="center"><img src="docs/images/email.png" alt="Perpetuation request email listing nine monuments with types and coordinates and an Acknowledge request button" width="560"></p>

### Work in the field, even without a signal

The field packet is built for a phone: description, coordinates with a **Navigate** button, the
latest ties and photos for each monument, and a form for new ties and photos. Tap **Save for
offline** before heading out; observations recorded without a connection are stored on the
device and upload when it reconnects, and each upload is stored exactly once.

<p align="center"><img src="docs/images/field-packet.png" alt="Two phone screens: a monument card with ties and a photo, and the form for recording references" width="720"></p>

### Close only when the records are filed

Upload pre- and post-construction corner records and tick the monuments each one covers. The
**Close project** button stays disabled, with the list of outstanding monuments, until every
monument has its post-construction record or has been excluded with a reason.

<img src="docs/images/close-out.png" alt="Birch St project with every monument's record filed and the Close project button enabled" width="100%">

### Everything else

- **Importers** for zipped shapefiles, GeoJSON and CSV (lon/lat, projected x/y with an EPSG
  code, or WKT), with automatic column recognition, explicit mapping and row-level error reports.
- **Spatial matching in PostGIS** with a true-distance buffer, safe to rerun when a work zone
  changes without losing field work.
- **Vector tiles** straight from PostGIS, so a county's full inventory stays fast on the map.
  No third-party tile service is required; add your own basemap if you like.
- **Roles**: Coordinator, Field surveyor and Viewer.
- **Exports** of each project's monuments to CSV and GeoJSON, plus the Django admin.
- **Health and build endpoints** (`/healthz`, `/version.json`) for monitoring.

## Quick start

With Docker:

```bash
git clone https://github.com/lobojoel2003/Cornerwatch.git
cd Cornerwatch
docker compose up --build
```

Open <http://localhost:8000> and sign in as `coordinator` with the password `cornerwatch-demo`
(also `surveyor` and `viewer`). The compose file starts PostGIS and loads the Riverbend demo; set
`CORNERWATCH_DEMO=0` to start empty.

Or run a released image without cloning:

```bash
curl -LO https://github.com/lobojoel2003/Cornerwatch/releases/download/v1.0.0/cornerwatch-1.0.0-docker-compose.yml
docker compose -f cornerwatch-1.0.0-docker-compose.yml up
```

Production deployment (HTTPS, email, first users, daily reminders) is covered in
[docs/deployment.md](docs/deployment.md).

## How the workflow runs

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Identified: inside a work zone
    Identified --> Requested: request emailed
    Requested --> Referenced: 2+ ties or pre-construction record
    Referenced --> Reset: post-construction visit
    Reset --> Filed: post-construction corner record
    Referenced --> Filed: post-construction corner record
    Identified --> Excluded: outside the limits of work
    Requested --> Excluded
    Filed --> [*]
    Excluded --> [*]
```

| Countdown colour | Meaning |
| --- | --- |
| Red | Construction has started and monuments are not referenced |
| Orange | Starts within 14 days, not referenced |
| Amber | Starts within 45 days, not referenced |
| Blue | Scheduled further out |
| Teal | Everything referenced; waiting for construction |
| Purple | Under construction; waiting for resets and records |
| Green | Every record filed; ready to close |

The full walkthrough is in [docs/workflow.md](docs/workflow.md).

## Importing your data

<img src="docs/images/import.png" alt="Import page with a choice of monuments, projects or reference layer, a file upload, coordinate system and column mapping" width="100%">

```bash
python manage.py import_monuments monuments.zip                       # shapefile with .prj
python manage.py import_monuments points.csv --srid 2227 --map identifier=POINT_ID
python manage.py import_projects paving_fy2027.geojson --fiscal-year "FY 2026-27"
python manage.py import_reference centerlines.zip --name "Street centerlines"
```

Street centerlines in a paving list become work zones 30 ft either side of the line; rows that
share a project number become one project; monuments within 25 ft of a work zone are matched.
All three distances are settings. The [`samples/`](samples) folder has a file for every format,
and [docs/importing.md](docs/importing.md) lists every recognised column.

## Configuration

Everything is set through environment variables; [`.env.example`](.env.example) lists them all.
The ones you will most likely change:

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `postgis://cornerwatch:cornerwatch@localhost:5432/cornerwatch` | PostGIS database |
| `DJANGO_SECRET_KEY` | (required) | Signing key |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Host names served |
| `CORNERWATCH_SITE_URL` | `http://localhost:8000` | Base URL for links in emails |
| `CORNERWATCH_AGENCY_NAME` | `County Surveyor's Office` | Shown in the header and emails |
| `CORNERWATCH_COORDINATOR_EMAIL` | | Reply-to for requests; receives the daily digest |
| `CORNERWATCH_STATUTE` | California B&P Code section 8771 | Law cited in requests, for agencies in other states |
| `CORNERWATCH_MATCH_BUFFER_FT` | `25` | Distance from a work zone that still counts as inside |
| `CORNERWATCH_LINE_BUFFER_FT` | `30` | Half-width used to turn centerlines into work zones |
| `CORNERWATCH_MIN_TIES` | `2` | Ties needed before a monument is referenced |
| `CORNERWATCH_CRITICAL_DAYS` / `_WARNING_DAYS` | `14` / `45` | Countdown colour bands |
| `CORNERWATCH_BASEMAP_TILES` | (none) | Optional XYZ raster basemap |

## Architecture

| Layer | Choice |
| --- | --- |
| Application | Django 5.2 LTS (AGPL-3.0), server-rendered pages, no build step |
| Database | PostgreSQL + PostGIS 3: matching with `ST_DWithin` on geography, tiles with `ST_AsMVT` |
| Map | MapLibre GL JS 5 (vendored, BSD-3), vector tiles from PostGIS, no glyph or sprite server |
| Field app | Progressive web app: service worker cache plus an IndexedDB outbox |
| Files | Shapefile, GeoJSON and CSV through GDAL; photos and corner records on disk, login required |
| Runtime | gunicorn + WhiteNoise in a multi-architecture image (amd64, arm64) |

```text
cornerwatch/   settings, URLs, build info, health and service-worker views
monuments/     monuments, reference layers, importers, vector tiles
projects/      projects, the monument lifecycle (services.py), requests, field work, records
templates/     pages, emails, service worker
static/        CSS, map and offline-form scripts, vendored MapLibre
tests/         pytest suite run against PostGIS
docs/          deployment, importing, workflow, releasing
samples/       sample import files for every supported format
```

Business rules live in one place, [`projects/services.py`](projects/services.py); views, the
offline sync endpoint, management commands and the demo loader all go through it.

| Endpoint | Purpose |
| --- | --- |
| `/api/projects.geojson` | Open projects with countdown, urgency and monument counts |
| `/api/projects/<id>.geojson` | One work zone and its monuments |
| `/tiles/monuments/{z}/{x}/{y}.pbf` | Monuments as Mapbox Vector Tiles |
| `/tiles/reference/{z}/{x}/{y}.pbf` | Reference layers as vector tiles |
| `POST /perpetuations/<id>/visits/` | Field visit with ties and photos (JSON or form); idempotent on `client_uuid` |
| `/projects/<id>/monuments.csv` / `.geojson` | Export a project's monuments |
| `/healthz`, `/version.json` | Health and build information |

## Versions, builds and releases

Cornerwatch follows [semantic versioning](https://semver.org); the version lives in
[`cornerwatch/__init__.py`](cornerwatch/__init__.py) and changes are recorded in
[CHANGELOG.md](CHANGELOG.md). Every image also carries a **build number** (the commit count, so a
commit always gets the same number) and its commit, shown in the footer and at `/version.json`:

```json
{"version": "1.0.0", "build": "42", "commit": "1a2b3c4d5e6f", "channel": "release", "label": "v1.0.0 (build 42, 1a2b3c4d5e6f)"}
```

| Pipeline | When | What |
| --- | --- | --- |
| [CI](.github/workflows/ci.yml) | Every pull request and push to `main` | Ruff, shellcheck, migration check, `check --deploy`, tests on Python 3.12 and 3.13 against PostGIS with coverage, Docker build and a compose smoke test |
| [CD](.github/workflows/cd.yml) | Green CI on `main` | Publishes `ghcr.io/lobojoel2003/cornerwatch:edge`, `:sha-<commit>` and `:<version>-build.<n>` (amd64 + arm64) with SBOM and provenance |
| [Release](.github/workflows/release.yml) | A `vX.Y.Z` tag | Verifies the tag against the code and changelog, reruns CI, publishes `:X.Y.Z`, `:X.Y`, `:X`, `:latest`, and a GitHub Release with notes, source archive, sample data, pinned compose file and checksums |

How to cut a release is in [docs/releasing.md](docs/releasing.md).

## Development

You need Python 3.12+, PostgreSQL with PostGIS and GDAL.

```bash
python -m venv .venv && . .venv/bin/activate
make install   # dependencies
make run       # migrate and start http://localhost:8000
make demo      # load the Riverbend demo
make test      # 120+ tests against PostGIS, with coverage
make lint      # ruff
```

See [CONTRIBUTING.md](CONTRIBUTING.md). Security reports go through
[SECURITY.md](SECURITY.md).

## License

Cornerwatch is free software under the [GNU Affero General Public License v3.0 or later](LICENSE).
MapLibre GL JS is bundled under its BSD-3-Clause license. The Riverbend demo data, including its
people, streets, photos and corner records, is fictional.
