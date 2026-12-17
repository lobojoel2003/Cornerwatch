# Common developer tasks. Run `make help` for the list.
PYTHON ?= python
VERSION := $(shell $(PYTHON) -c 'import cornerwatch; print(cornerwatch.__version__)')

.PHONY: help install db run demo test lint format check samples docker up down release-check

help:  ## Show this help
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

install:  ## Install Python dependencies for development
	$(PYTHON) -m pip install -r requirements-dev.txt

run:  ## Start the development server (DJANGO_DEBUG=1)
	DJANGO_DEBUG=1 $(PYTHON) manage.py migrate
	DJANGO_DEBUG=1 $(PYTHON) manage.py runserver

demo:  ## Load the Riverbend demo data
	DJANGO_DEBUG=1 $(PYTHON) manage.py load_demo

test:  ## Run the test suite with coverage
	$(PYTHON) -m pytest --cov --cov-report=term

lint:  ## Lint and check formatting
	ruff check .
	ruff format --check .

format:  ## Format the code
	ruff check --fix .
	ruff format .

check:  ## Django system and migration checks
	$(PYTHON) manage.py makemigrations --check --dry-run --settings=tests.settings
	DJANGO_DEBUG=1 $(PYTHON) manage.py check

samples:  ## Regenerate the sample import files
	DJANGO_DEBUG=1 $(PYTHON) manage.py load_demo --write-samples samples

docker:  ## Build the Docker image with version and build number
	docker build -t cornerwatch:$(VERSION) \
		--build-arg VERSION=$(VERSION) \
		--build-arg CORNERWATCH_BUILD=$$(git rev-list --count HEAD) \
		--build-arg CORNERWATCH_COMMIT=$$(git rev-parse HEAD) \
		--build-arg CORNERWATCH_BUILT_AT=$$(date -u +%Y-%m-%dT%H:%M:%SZ) .

up:  ## Start Cornerwatch and PostGIS with docker compose
	docker compose up --build

down:  ## Stop docker compose
	docker compose down

release-check:  ## Check that the version has a CHANGELOG entry
	@$(PYTHON) scripts/changelog.py $(VERSION) > /dev/null && echo "v$(VERSION) is ready to tag"
