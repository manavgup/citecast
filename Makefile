# Tests empty this database. It is separate from the one that `make start` uses.
export DATABASE_URL ?= postgresql+psycopg://citecast:citecast@localhost:5432/citecast_test

# Real voices if they have been fetched, or else test tones.
export SPEECH_PROVIDER ?= $(if $(wildcard speech-files/kokoro-v1.0-lengths.onnx),kokoro,fake)

.PHONY: voices listener model-check measure start start-local stop verify-start evidence setup check
# About 350 MB, once.
voices:
	uv run --with onnx==1.24.0 python -m tools.get_voices

# One tiny request to the model that .env names. Says in plain words what is wrong.
model-check:
	docker compose run --build --rm --no-deps -T api python -m api.models.check

# Asks your own model the questions in measure.toml, about a podcast that you published, while the
# app is running. The table is for you to judge. Nothing goes anywhere but to your model.
measure:
	@test -f measure.toml || { cp samples/measure.example.toml measure.toml; \
	  echo "Write your questions in measure.toml, and run this again."; exit 1; }
	@if docker compose ps --status running --services 2>/dev/null | grep -qx api; \
	  then docker compose exec -T api python -m api.questions.measure < measure.toml > measure.md; \
	  else uv run --no-default-groups --group speech python -m tools.measure < measure.toml > measure.md; fi
	@cat measure.md; echo "The table is in measure.md"

# About 640 MB, once. For spoken questions, and to check finished audio with tools/listen_back.py.
listener:
	uv run python -m tools.get_listener

start:
	mkdir -p speech-files
	docker compose up --build --wait

# Without Docker or administrator rights. Stays in front, and Ctrl-C stops it (tools/start_local.py).
start-local:
	uv run --no-default-groups --group speech python -m tools.start_local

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
	docker compose logs test-data | grep "Sample episode loaded"
	@echo "Waiting for the audio of both sample episodes"
	for try in $$(seq 300); do \
	  test "$$(curl -fsS -b /tmp/citecast-cookie http://localhost:8000/episodes | grep -o '"title"' | wc -l)" -ge 2 && exit 0; \
	  sleep 2; done; docker compose logs worker-background; exit 1
	docker compose exec -T api python -c "from api.storage import store; store().put(b'{}', 'json')"
	docker compose logs worker-live | grep "live worker is ready"
	docker compose logs worker-background | grep "background worker is ready"
	test "$$(docker compose ps --status running --services | sort | tr '\n' ' ')" = "api db web worker-background worker-live "

# Pictures and logs from the running app, for the evidence page (docs/review.md).
evidence: SHELL := bash
evidence: .SHELLFLAGS := -eo pipefail -c
evidence:
	rm -rf reports/evidence
	mkdir -p reports/evidence/logs
	cd web && node evidence/screens.mjs ../reports/evidence/screens 2>&1 | tee "../reports/evidence/logs/01 Screens opened in a browser.log"
	# Studio needs a model, so the app starts again with the test model. Whatever happens then,
	# also Ctrl-C, the trap puts it back as it was.
	trap 'trap "" INT TERM; docker compose up --wait' EXIT; trap 'exit 130' INT TERM; \
	  MODEL_PROVIDER=fake ALLOW_TEST_MODEL=yes EMBEDDING_PROVIDER=none docker compose up --wait; \
	  cd web; node evidence/studio.mjs ../reports/evidence/screens 2>&1 \
	    | tee "../reports/evidence/logs/01b From an upload to a podcast, with the test model.log"; cd ..
	docker compose exec -T api python - < tools/show_playlist.py 2>&1 | tee "reports/evidence/logs/02 The playlist engine on the sample episode.log"
	$(MAKE) --no-print-directory verify-start 2>&1 | tee "reports/evidence/logs/03 Checks on the running app.log"
	MODEL_PROVIDER=fake ALLOW_TEST_MODEL=yes TRANSCRIBER=fake docker compose up --wait
	cd web && node evidence/questions.mjs ../reports/evidence/screens 2>&1 | tee "../reports/evidence/logs/05 Questions about a podcast made from a document.log"
	docker compose logs --no-color --tail 40 api worker-live worker-background > "reports/evidence/logs/04 Log of the API and the workers.log"

setup:
	uv sync
	npm --prefix web ci
	docker compose run --rm roles

# The same checks that run on a pull request, apart from the security scan and the clean start.
check:
	uv run ruff format --check .
	uv run ruff check .
	uv run pyright
	uv run pytest -m "not voices" --junitxml=reports/python.xml
	uv run --group listen pytest -m voices --junitxml=reports/voices.xml
	python3 -m tools.check_specs
	uv run python -m tools.audit
	npm --prefix web audit --audit-level=moderate
	uv run python -m tools.check_licences
	npm --prefix web run format
	npm --prefix web run lint
	npm --prefix web run types
	npm --prefix web test -- --reporter=default --reporter=junit --outputFile.junit=../reports/web.xml
	uv run python -m tools.proof --python reports/python.xml --python reports/voices.xml --web reports/web.xml --job M2.1=github-only
	npm --prefix web run build
