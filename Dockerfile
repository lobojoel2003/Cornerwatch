# syntax=docker/dockerfile:1.7
#
# Cornerwatch production image.
# Debian trixie ships GDAL 3.10, which lets Django block file and network access
# while parsing spatial references from uploaded files.

ARG PYTHON_VERSION=3.13
# Override to use a registry mirror, e.g. public.ecr.aws/docker/library/python:3.13-slim-trixie
ARG BASE_IMAGE=python:${PYTHON_VERSION}-slim-trixie
FROM ${BASE_IMAGE}

ARG VERSION=dev
ARG CORNERWATCH_BUILD=""
ARG CORNERWATCH_COMMIT=""
ARG CORNERWATCH_BUILT_AT=""
ARG CORNERWATCH_CHANNEL=dev

LABEL org.opencontainers.image.title="Cornerwatch" \
      org.opencontainers.image.description="Match upcoming road work to the survey monuments inside it and follow each one until its corner record is filed." \
      org.opencontainers.image.source="https://github.com/lobojoel2003/Cornerwatch" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${CORNERWATCH_COMMIT}" \
      org.opencontainers.image.created="${CORNERWATCH_BUILT_AT}" \
      io.cornerwatch.build-number="${CORNERWATCH_BUILD}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_STATIC_ROOT=/app/staticfiles \
    DJANGO_MEDIA_ROOT=/data/media \
    CORNERWATCH_BUILD=${CORNERWATCH_BUILD} \
    CORNERWATCH_COMMIT=${CORNERWATCH_COMMIT} \
    CORNERWATCH_BUILT_AT=${CORNERWATCH_BUILT_AT} \
    CORNERWATCH_CHANNEL=${CORNERWATCH_CHANNEL}

RUN apt-get update \
 && apt-get install -y --no-install-recommends gdal-bin \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 --shell /usr/sbin/nologin cornerwatch

WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY --chown=cornerwatch:cornerwatch . .

RUN DJANGO_SECRET_KEY=collectstatic-only python manage.py collectstatic --noinput --verbosity 0 \
 && mkdir -p /data/media \
 && chown -R cornerwatch:cornerwatch /data /app/staticfiles \
 && chmod +x docker/entrypoint.sh

USER cornerwatch
VOLUME ["/data/media"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD ["python", "docker/healthcheck.py"]

ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["gunicorn", "cornerwatch.wsgi:application", "--config", "docker/gunicorn.conf.py"]
