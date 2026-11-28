PYTHON ?= python3
VENV := .venv/bin/python
PORT ?= 8000

.PHONY: setup setup-runtime browser build demo run dev-api dev-ui test verify

# Production needs Python + bundled assets only once built.
setup-runtime:
	$(PYTHON) -m venv .venv
	$(VENV) -m pip install --require-hashes -r backend/requirements.txt
	npm ci --prefix frontend --no-audit --no-fund
	$(MAKE) build

setup:
	$(PYTHON) -m venv .venv
	$(VENV) -m pip install --require-hashes -r requirements-dev.txt
	npm ci --prefix frontend --no-audit --no-fund
	$(MAKE) browser build

browser:
	$(VENV) -m playwright install chromium

build:
	npm run build --prefix frontend

demo:
	$(VENV) data/generate_sample.py --output data/sample_vault
	$(VENV) -m scripts.verify_sample

run: dev-api

dev-api:
	$(VENV) -m uvicorn backend.main:app --host 127.0.0.1 --port $(PORT) --workers 1 --no-proxy-headers --no-access-log

dev-ui:
	KG_API_URL=http://127.0.0.1:$(PORT) npm run dev --prefix frontend -- --host 127.0.0.1

test:
	$(VENV) -m pytest
	npm test --prefix frontend

verify: demo test
