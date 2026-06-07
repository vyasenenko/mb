# =============================================================================
# Pickup Operations Platform — local development
# =============================================================================
# Backend API:  http://localhost:8000  (Swagger: /docs)
# Frontend:     http://localhost:3000
# Postgres:     localhost:5432
# MinIO:        http://localhost:9000  (console :9001)
# =============================================================================

SHELL         := /bin/bash
.SHELLFLAGS   := -eu -o pipefail -c
.DEFAULT_GOAL := help

include make/vars.mk

.PHONY: help
help: ## Сгруппированный справочник целей
	@$(PYTHON) "$(ROOT)/scripts/make_help.py" "$(ROOT)"

# --- Bootstrap & health ---

.PHONY: doctor
doctor: ## [local] Проверить docker, compose и наличие .env
	@command -v docker >/dev/null 2>&1 || { echo "docker не найден"; exit 1; }
	@docker compose version >/dev/null 2>&1 || { echo "docker compose v2 не найден"; exit 1; }
	@echo "$(CYAN)docker OK$(RST) — $$(docker --version)"
	@echo "$(CYAN)compose OK$(RST) — $$(docker compose version --short 2>/dev/null || docker compose version)"
	@if [ -f "$(ENV_FILE)" ]; then \
		echo "$(CYAN).env OK$(RST) — $(ENV_FILE)"; \
	else \
		echo "$(DIM).env отсутствует — выполните: make env-init$(RST)"; \
	fi

.PHONY: env-init
env-init: ## [local] Создать .env из .env.example (без перезаписи существующих ключей)
	@$(PYTHON) "$(ROOT)/scripts/sync_env.py" \
		--example "$(ENV_EXAMPLE)" \
		--env "$(ENV_FILE)" \
		--backup-dir "$(ENV_BACKUP_DIR)" \
		--create
	@echo ""
	@echo "$(CYAN)Готово.$(RST) Проверьте значения: make check-env"

# --- Environment ---

.PHONY: check-env
check-env: ## [local] Сравнить .env с .env.example (приоритеты P0–P3, canary rules)
	@$(PYTHON) "$(ROOT)/scripts/check_env.py" \
		--example "$(ENV_EXAMPLE)" \
		--env "$(ENV_FILE)" \
		--show-extra \
		--backend-config "$(BACKEND_DIR)/app/config.py" \
		--color "$(CHECK_ENV_COLOR)" \
		$(CHECK_ENV_ARGS)

.PHONY: check-env-all
check-env-all: check-env check-env-frontend ## Backend + frontend env parity check

.PHONY: sync-env
sync-env: ## [local] Добавить недостающие ключи из .env.example в .env (с backup)
	@$(PYTHON) "$(ROOT)/scripts/sync_env.py" \
		--example "$(ENV_EXAMPLE)" \
		--env "$(ENV_FILE)" \
		--backup-dir "$(ENV_BACKUP_DIR)" \
		--create

.PHONY: sync-env-dry
sync-env-dry: ## [local] Показать, какие ключи будут добавлены, без записи
	@$(PYTHON) "$(ROOT)/scripts/sync_env.py" \
		--example "$(ENV_EXAMPLE)" \
		--env "$(ENV_FILE)" \
		--backup-dir "$(ENV_BACKUP_DIR)" \
		--create \
		--dry-run

.PHONY: sync-env-rewrite
sync-env-rewrite: ## [local] Пересобрать .env по шаблону, сохранив значения (с backup)
	@$(PYTHON) "$(ROOT)/scripts/sync_env.py" \
		--example "$(ENV_EXAMPLE)" \
		--env "$(ENV_FILE)" \
		--backup-dir "$(ENV_BACKUP_DIR)" \
		--create \
		--mode rewrite

.PHONY: sync-env-rewrite-dry
sync-env-rewrite-dry: ## [local] Показать rewrite-план без записи
	@$(PYTHON) "$(ROOT)/scripts/sync_env.py" \
		--example "$(ENV_EXAMPLE)" \
		--env "$(ENV_FILE)" \
		--backup-dir "$(ENV_BACKUP_DIR)" \
		--create \
		--mode rewrite \
		--dry-run

.PHONY: set-env
set-env: ## [local] Установить KEY в .env: KEY=NAME SET_ENV_VALUE=... или SET_ENV_VALUE_FILE=...
	@test -n "$(KEY)" || { echo "KEY is required"; exit 2; }
	@if [ -n "$(SET_ENV_VALUE_FILE)" ]; then \
		$(PYTHON) "$(ROOT)/scripts/set_env_value.py" \
			--file "$(ENV_FILE)" \
			--key "$(KEY)" \
			--value-file "$(SET_ENV_VALUE_FILE)" \
			--format dotenv \
			--backup-dir "$(ENV_BACKUP_DIR)" \
			--create; \
	elif [ -n "$(SET_ENV_VALUE)" ]; then \
		SET_ENV_VALUE="$(SET_ENV_VALUE)" $(PYTHON) "$(ROOT)/scripts/set_env_value.py" \
			--file "$(ENV_FILE)" \
			--key "$(KEY)" \
			--value-env SET_ENV_VALUE \
			--format dotenv \
			--backup-dir "$(ENV_BACKUP_DIR)" \
			--create; \
	else \
		echo "SET_ENV_VALUE or SET_ENV_VALUE_FILE is required"; \
		exit 2; \
	fi

.PHONY: set-postgres-password
set-postgres-password: env-init ## [local] Сгенерировать POSTGRES_PASSWORD в .env (openssl)
	@export VALUE="$$(openssl rand -hex 24)"; \
	$(PYTHON) "$(ROOT)/scripts/set_env_value.py" \
		--file "$(ENV_FILE)" \
		--key POSTGRES_PASSWORD \
		--value-env VALUE \
		--format dotenv \
		--backup-dir "$(ENV_BACKUP_DIR)" \
		--create

.PHONY: apply-env-bundle
apply-env-bundle: ## [local] Применить env bundle: ENV_BUNDLE=dev-local
	@test -n "$(ENV_BUNDLE)" || { echo "ENV_BUNDLE is required (make apply-env-bundle --list via script)"; exit 2; }
	@$(PYTHON) "$(ROOT)/scripts/apply_env_bundle.py" "$(ENV_BUNDLE)"

.PHONY: apply-env-bundle-dry
apply-env-bundle-dry: ## [local] Dry-run env bundle: ENV_BUNDLE=dev-local
	@test -n "$(ENV_BUNDLE)" || { echo "ENV_BUNDLE is required"; exit 2; }
	@$(PYTHON) "$(ROOT)/scripts/apply_env_bundle.py" "$(ENV_BUNDLE)" --dry-run

.PHONY: list-env-bundles
list-env-bundles: ## [local] Список доступных env bundles
	@$(PYTHON) "$(ROOT)/scripts/apply_env_bundle.py" --list

.PHONY: check-env-frontend
check-env-frontend: ## [local] Сравнить frontend/.env.local с frontend/.env.example
	@$(PYTHON) "$(ROOT)/scripts/check_env.py" \
		--example "$(FRONTEND_DIR)/.env.example" \
		--env "$(FRONTEND_DIR)/.env.local" \
		--allow-empty NEXT_PUBLIC_API_URL \
		--color "$(CHECK_ENV_COLOR)" \
		$(CHECK_ENV_ARGS)

.PHONY: sync-env-frontend
sync-env-frontend: ## [local] Добавить недостающие frontend ключи в frontend/.env.local
	@$(PYTHON) "$(ROOT)/scripts/sync_env.py" \
		--example "$(FRONTEND_DIR)/.env.example" \
		--env "$(FRONTEND_DIR)/.env.local" \
		--backup-dir "$(ENV_BACKUP_DIR)" \
		--create

# --- Docker Compose ---

.PHONY: up
up: ## [docker] Поднять postgres, minio, backend, frontend
	$(COMPOSE) -f $(COMPOSE_FILE) up -d --build
	@echo ""
	@echo "$(CYAN)Готово.$(RST)"
	@echo "$(DIM)  • API:      http://localhost:8000$(RST)"
	@echo "$(DIM)  • Swagger:  http://localhost:8000/docs$(RST)"
	@echo "$(DIM)  • Frontend: http://localhost:3000$(RST)"
	@echo "$(DIM)  • Postgres: localhost:5432$(RST)"
	@echo "$(DIM)  • MinIO:    http://localhost:9000 (console :9001)$(RST)"
	@echo ""

.PHONY: down
down: ## [docker] Остановить и удалить контейнеры (тома сохраняются)
	$(COMPOSE) -f $(COMPOSE_FILE) down

.PHONY: stop
stop: ## [docker] Остановить контейнеры без удаления
	$(COMPOSE) -f $(COMPOSE_FILE) stop

.PHONY: ps
ps: ## [docker] Список контейнеров
	$(COMPOSE) -f $(COMPOSE_FILE) ps -a

.PHONY: build
build: ## [docker] Собрать образы без запуска
	$(COMPOSE) -f $(COMPOSE_FILE) build

.PHONY: rebuild
rebuild: ## [docker] Пересобрать backend и перезапустить стек
	$(COMPOSE) -f $(COMPOSE_FILE) build backend
	$(COMPOSE) -f $(COMPOSE_FILE) up -d

.PHONY: pull
pull: ## [docker] Обновить базовые образы
	$(COMPOSE) -f $(COMPOSE_FILE) pull

.PHONY: logs
logs: ## [docker] Логи всех сервисов (Ctrl+C — выход)
	$(COMPOSE) -f $(COMPOSE_FILE) logs -f --tail=200

.PHONY: logs-backend
logs-backend: ## [docker] Логи backend
	$(COMPOSE) -f $(COMPOSE_FILE) logs -f --tail=200 backend

.PHONY: logs-frontend
logs-frontend: ## [docker] Логи frontend
	$(COMPOSE) -f $(COMPOSE_FILE) logs -f --tail=200 frontend

.PHONY: worker-dev
worker-dev: ## [docker] Запустить worker-dev profile (Phase 01: exit 1 by design)
	$(COMPOSE) -f $(COMPOSE_FILE) --profile worker-dev up worker

.PHONY: sh-backend
sh-backend: ## [docker] Shell в контейнере backend
	$(COMPOSE) -f $(COMPOSE_FILE) exec backend sh

.PHONY: sh-postgres
sh-postgres: ## [docker] psql в контейнере postgres
	$(COMPOSE) -f $(COMPOSE_FILE) exec postgres psql -U agent -d agent_db

.PHONY: sh-frontend
sh-frontend: ## [docker] Shell в контейнере frontend
	$(COMPOSE) -f $(COMPOSE_FILE) exec frontend sh

.PHONY: install-frontend
install-frontend: ## [docker] npm install в контейнере frontend
	$(COMPOSE) -f $(COMPOSE_FILE) exec frontend npm install

# --- Database & seed ---

.PHONY: migrate
migrate: ## [docker] alembic upgrade head
	$(COMPOSE) -f $(COMPOSE_FILE) run --rm backend alembic upgrade head

.PHONY: migrate-current
migrate-current: ## [docker] Показать текущую alembic revision
	$(COMPOSE) -f $(COMPOSE_FILE) run --rm backend alembic current

.PHONY: migrate-downgrade
migrate-downgrade: ## [docker] ОПАСНО: alembic downgrade base (удаляет pickup schema)
	@echo "$(DIM)Это удалит все pickup-domain таблицы. Ctrl+C для отмены.$(RST)"
	@sleep 3
	$(COMPOSE) -f $(COMPOSE_FILE) run --rm backend alembic downgrade base

.PHONY: seed
seed: ## [docker] Seed primary demo org (demo-logistics)
	$(COMPOSE) -f $(COMPOSE_FILE) run --rm backend python -m app.cli.seed

.PHONY: seed-all-demos
seed-all-demos: ## [docker] Seed обе demo org (integration + no-integration)
	$(COMPOSE) -f $(COMPOSE_FILE) run --rm backend python -m app.cli.seed --all-demos

# --- Quality & verification ---

.PHONY: lint
lint: ## [docker] ruff check + format --check (app + tests)
	$(BACKEND_TEST_RUN) sh -c '$(BACKEND_TEST_ENV) && ruff check app tests && ruff format --check app tests'

.PHONY: test
test: ## [docker] pytest (pickup_test DB, needs postgres up)
	$(BACKEND_TEST_RUN) sh -c '$(BACKEND_TEST_ENV) && pytest -q'

.PHONY: test-quick
test-quick: ## [docker] pytest без ruff (быстрее)
	$(BACKEND_TEST_RUN) sh -c '$(BACKEND_TEST_ENV) && pytest -q --tb=short'

.PHONY: verify
verify: lint test ## [docker] Полная Phase 01 verification: ruff + pytest

.PHONY: check-api
check-api: ## [local] Smoke: /health + OpenAPI pickup routes (needs make up)
	@bash "$(ROOT)/scripts/check_api.sh"

.PHONY: check-alembic
check-alembic: ## [docker] Текущая alembic revision в running backend
	@bash "$(ROOT)/scripts/check_alembic.sh" local

# --- Danger zone ---

.PHONY: workflow-doctor
workflow-doctor: ## [local] Проверить Codex/Cursor workflow (LaunchAgent, env, CLI)
	@CURSOR_WORKFLOW_HOME="$(ROOT)/.codex-workflow" \
	 CURSOR_WORKFLOW_PROJECT="$(ROOT)" \
	 "$(ROOT)/.codex-workflow/workflow" automation-doctor pickup-platform

.PHONY: clean
clean: ## ОПАСНО: down + удалить именованные тома (БД и MinIO обнулятся)
	@echo "$(DIM)Удаляю контейнеры и тома проекта…$(RST)"
	$(COMPOSE) -f $(COMPOSE_FILE) down -v
