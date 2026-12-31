# Tests empty this database. It is separate from the one that `make start` uses.
export DATABASE_URL ?= postgresql+psycopg://citecast:citecast@localhost:5432/citecast_test

.PHONY: start stop verify-start setup check
start:
	docker compose up --build --wait

stop:
	docker compose down

# Asks each running part to prove that it works.
verify-start:
	curl -fsS http://localhost:3000 | grep -q Citecast
	curl -fsS http://localhost:8000/ready
	docker compose exec -T api python -m api.check_role
	test "$$(curl -s -o /dev/null -w '%{http_code}' http://localhost:8000/me)" = 401
	curl -fsS -c /tmp/citecast-cookie -H 'Content-Type: application/json' -d '{"name": "ana", "password": "citecast"}' http://localhost:8000/sessions
	curl -fsS -b /tmp/citecast-cookie http://localhost:8000/me | grep -q ana
	docker compose logs test-data | grep "Sample episode ready"
	docker compose exec -T api python -c "from api.storage import store; store().put(b'{}', 'json')"
	docker compose logs worker-live | grep "live worker is ready"
	docker compose logs worker-background | grep "background worker is ready"
	test "$$(docker compose ps --status running --services | sort | tr '\n' ' ')" = "api db web worker-background worker-live "

setup:
	uv sync
	npm --prefix web ci
	docker compose run --rm roles

# The same checks that run on a pull request, apart from the security scan and the clean start.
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
	uv run python -m tools.proof --python reports/python.xml --web reports/web.xml --job M2.1=github-only
	npm --prefix web run build
