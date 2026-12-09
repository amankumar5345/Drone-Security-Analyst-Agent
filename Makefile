.PHONY: install build test api web check
install:
	pip install -r requirements-api.txt && cd web && npm ci
build:
	python scripts/build.py
build-llm:
	python scripts/build.py --llm
test:
	python -m pytest -q
api:
	uvicorn api.main:app --reload --port 8000
web:
	cd web && npm run dev
check:
	python scripts/check_providers.py
