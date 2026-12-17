# Security policy

## Supported versions

The latest minor release receives security fixes. Upgrade by pulling the newest
`ghcr.io/lobojoel2003/cornerwatch:<major>.<minor>` image.

## Reporting a vulnerability

Please report vulnerabilities privately through
[GitHub security advisories](https://github.com/lobojoel2003/Cornerwatch/security/advisories/new)
rather than in a public issue. Include the version (`/version.json`), the steps to
reproduce, and the impact you expect. You will get a reply within a week.

## Deployment notes

- Run with `DJANGO_DEBUG=0` behind HTTPS, with a long random `DJANGO_SECRET_KEY`.
- Uploaded photos and corner records are served only to signed-in users.
- Use GDAL 3.9 or newer (the published image ships 3.10) so that spatial references
  in uploaded files cannot trigger file or network access.
- Acknowledgment links in request emails are signed and expire after
  `CORNERWATCH_ACK_LINK_DAYS`.
