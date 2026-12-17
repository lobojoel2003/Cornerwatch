# Contributing to Cornerwatch

Thanks for helping protect survey monuments. Bug reports from county surveyors,
engineers and field crews are as valuable as code.

## Development setup

You need Python 3.12+, PostgreSQL with PostGIS 3, and GDAL.

```bash
# Ubuntu/Debian
sudo apt-get install postgresql postgis gdal-bin
createdb cornerwatch && psql -d cornerwatch -c "CREATE EXTENSION postgis;"

python -m venv .venv && . .venv/bin/activate
make install
make run      # http://localhost:8000
make demo     # optional: the Riverbend demo, sign in as coordinator / cornerwatch-demo
```

Or run everything in containers with `docker compose up --build`.

Set `DATABASE_URL` if your database is not
`postgis://cornerwatch:cornerwatch@localhost:5432/cornerwatch`.

## Before you open a pull request

```bash
make lint     # ruff lint and formatting
make test     # pytest against PostGIS, with coverage
make check    # migrations and Django system checks
```

- Business rules live in `projects/services.py`; views, commands and the demo call
  them rather than changing statuses directly. Add tests there first.
- Keep the field packet usable offline: no new third-party scripts, fonts or tiles.
- Add a line to `CHANGELOG.md` under **Unreleased**.

## Commit messages

Use the imperative mood ("Add CSV export for corner records"). Reference issues with
`Fixes #123` where it applies.

## License

By contributing you agree that your contributions are licensed under the
GNU Affero General Public License v3.0 or later.
