# Shared variables for Pickup Operations Platform Makefile

ROOT            := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/..)
COMPOSE         := docker compose
COMPOSE_FILE    := $(ROOT)/docker-compose.yaml
BACKEND_DIR     := $(ROOT)/backend
FRONTEND_DIR    := $(ROOT)/frontend
ENV_EXAMPLE     := $(ROOT)/.env.example
ENV_FILE        := $(ROOT)/.env
ENV_BACKUP_DIR  := $(ROOT)/.env-backups
CHECK_ENV_COLOR ?= auto
PYTHON          ?= python3

# ANSI helpers (used in echo)
CYAN  := \033[36m
GREEN := \033[36m
DIM   := \033[2m
RST   := \033[0m

# Backend test runner inside compose (tests + app mounted for local iteration)
BACKEND_TEST_RUN = $(COMPOSE) -f $(COMPOSE_FILE) run --rm \
	-v $(BACKEND_DIR)/tests:/app/tests \
	-v $(BACKEND_DIR)/app:/app/app \
	backend

BACKEND_TEST_ENV = pip install -q pytest pytest-asyncio httpx ruff bcrypt pyjwt email-validator && \
	export POSTGRES_HOST=postgres POSTGRES_PORT=5432 POSTGRES_USER=agent && \
	export POSTGRES_PASSWORD=$$(printenv POSTGRES_PASSWORD) && \
	export JWT_SECRET=test-jwt-secret-with-32-byte-minimum-length DEV_AUTH_ENABLED=true \
	AUTH_RATE_LIMIT_ENABLED=false DEMO_PASSWORD_UPGRADE_ENABLED=true

BACKEND_EXEC = $(COMPOSE) -f $(COMPOSE_FILE) exec -T backend
