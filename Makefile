.PHONY: setup test lint web run
setup:
	cd backend && python -m venv .venv && .venv/bin/pip install -e '.[dev]'
	cd frontend && npm ci
test:
	cd backend && .venv/bin/python -m pytest -q -p no:logging
lint:
	cd backend && .venv/bin/ruff check .
web:
	cd frontend && npm run build
run: web
	cd backend && STATIC_DIR=../frontend/dist .venv/bin/uvicorn app.main:app --port 8000
