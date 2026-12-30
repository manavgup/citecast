.PHONY: start stop setup check
start:
	docker compose up --build --wait

stop:
	docker compose down

setup:
	uv sync
	npm --prefix web ci

# The same checks that run on a pull request, apart from the security scan.
check:
	uv run ruff format --check .
	uv run ruff check .
	uv run pyright
	uv run pytest --junitxml=reports/python.xml
	python3 -m tools.check_specs
	uv run pip-audit
	npm --prefix web audit --audit-level=moderate
	uv run python -m tools.check_licences
	npm --prefix web run format
	npm --prefix web run lint
	npm --prefix web run types
	npm --prefix web test -- --reporter=default --reporter=junit --outputFile.junit=../reports/web.xml
	uv run python -m tools.proof reports/python.xml reports/web.xml
	npm --prefix web run build
