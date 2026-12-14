.DEFAULT_GOAL := help
.PHONY: help setup lint format typecheck test

help: ## List the available targets
	@awk 'BEGIN { FS = ":.*## " } /^[a-z-]+:.*## / { printf "  %-10s %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

setup: ## Install the dependencies on Python 3.12 and activate the git hooks in .githooks
	uv sync
	git config core.hooksPath .githooks

lint: ## Check the code with ruff and the layers' imports with import-linter, without changing it
	uv run ruff check
	uv run ruff format --check
	uv run lint-imports

format: ## Fix what ruff can fix and reformat the code
	uv run ruff check --fix
	uv run ruff format

typecheck: ## Type-check the package with mypy strict
	uv run mypy

test: ## Run the tests and report the package's coverage, failing below the floor in pyproject.toml
	uv run pytest tests/ --cov
