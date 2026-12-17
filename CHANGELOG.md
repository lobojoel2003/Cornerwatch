# Changelog

All notable changes to Cornerwatch are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Every image also
carries a build number (the commit count on the release branch) and the commit
it was built from; see `/version.json` on a running instance.

## [Unreleased]

## [1.0.0] - 2026-12-17

The first release: Cornerwatch matches upcoming road work to the survey monuments
inside it and follows each monument until its corner record is filed.

### Added

- **Importers** for monument layers, paving lists and reference layers from zipped
  shapefiles, GeoJSON and CSV (longitude/latitude, projected x/y with an EPSG code, or
  WKT). Column names are recognised automatically and can be mapped by hand. Rows that
  share a project number are merged into one work zone; street centerlines are
  buffered into work zones of a configurable width. Every import is recorded with
  row-level errors.
- **Spatial matching** in PostGIS of every open project to the monuments inside its
  work zone (plus a configurable buffer), safe to repeat when geometry changes, without
  losing field work.
- **Monument lifecycle** per project: identified, requested, referenced, reset, record
  filed, or excluded with a reason, with a full audit timeline.
- **MapLibre map** with each project's work zone coloured by urgency, a countdown to
  its start date, and monuments coloured by status, served as vector tiles straight
  from PostGIS. Optional raster basemap; works without any third-party tile service.
- **Perpetuation requests** emailed to the project engineer with the monument list,
  coordinates, a CSV attachment, a field-packet link and a signed acknowledgment link.
  Daily `cornerwatch_reminders` command for projects that start soon.
- **Offline field packet** for surveyors: monuments with descriptions, coordinates,
  known ties and photos; a form for ties and photos that queues observations on the
  device (IndexedDB) and uploads them when the connection returns, idempotently.
- **Corner records**: upload pre- and post-construction records; a project can be
  closed only when every monument has its post-construction record.
- Dashboard, project and monument pages, CSV/GeoJSON exports, roles (Coordinator, Field
  surveyor, Viewer), Django admin, health and version endpoints.
- Riverbend demo dataset (`load_demo`) and sample import files in `samples/`.
- Docker image (multi-architecture) with build metadata, docker compose setup, CI on
  PostGIS, continuous delivery of `edge` images and tagged releases to GHCR.

[Unreleased]: https://github.com/lobojoel2003/Cornerwatch/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/lobojoel2003/Cornerwatch/releases/tag/v1.0.0
