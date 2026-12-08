NODE_PATH_PREFIX := $(HOME)/.local/node/bin
export PATH := $(NODE_PATH_PREFIX):$(PATH)

.PHONY: install build serve dev-api dev-ui check check-py check-ui

install:
	uv sync
	cd frontend && npm install

build:
	cd frontend && npm run build

serve: build
	uv run open-checker serve

dev-api:
	uv run open-checker serve --reload

dev-ui:
	cd frontend && npm run dev

check: check-py check-ui

check-py:
	uv run ruff check src tests
	uv run ruff format --check src tests
	uv run ty check --error-on-warning
	uv run pytest -q

check-ui:
	cd frontend && npm run lint && npx tsc -b && npm test
