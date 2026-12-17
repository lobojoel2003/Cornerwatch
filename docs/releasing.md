# Versioning and releases

Cornerwatch uses [semantic versioning](https://semver.org). The version lives in one
place, `cornerwatch/__init__.py`.

Every build also has:

- a **build number**: the number of commits on the branch (`git rev-list --count HEAD`),
  so the same commit always gets the same number and numbers only grow on `main`;
- the **commit** it was built from;
- a **channel**: `release`, `edge` (main) or `ci`.

A running instance shows them in the footer and at `/version.json`, for example
`v1.0.0 (build 42, 1a2b3c4d5e6f)`. Images carry the same values as OCI labels.

## Pipelines

| Workflow | Trigger | Does |
| --- | --- | --- |
| `CI` | Pull requests and pushes to `main` | Ruff, shellcheck, migrations check, `check --deploy`, tests on Python 3.12 and 3.13 against PostGIS, Docker build and compose smoke test |
| `CD` | Green CI on `main` | Pushes `ghcr.io/lobojoel2003/cornerwatch:edge`, `sha-<commit>` and `<version>-build.<n>` for amd64 and arm64, with SBOM and provenance attestation |
| `Release` | A `vX.Y.Z` tag | Checks the tag matches the code and CHANGELOG, reruns CI, pushes `X.Y.Z`, `X.Y`, `X`, `latest` and `X.Y.Z-build.<n>`, and publishes a GitHub Release with notes, source archive, sample data, a pinned compose file and checksums |

## Cutting a release

1. Move the **Unreleased** notes in `CHANGELOG.md` under a new `## [X.Y.Z] - YYYY-MM-DD`
   heading and update the comparison links at the bottom.
2. Set `__version__ = "X.Y.Z"` in `cornerwatch/__init__.py`.
3. `make release-check`
4. Commit, then tag and push:

   ```bash
   git tag -a vX.Y.Z -m "Cornerwatch X.Y.Z"
   git push origin main vX.Y.Z
   ```

The Release workflow does the rest. Tags with a suffix (`v1.1.0-rc.1`) are published as
pre-releases and do not move `latest`.
