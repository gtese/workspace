SHELL := /bin/bash
COMPOSE ?= podman-compose
IMAGE_TAG ?= latest
BUILD_SHA ?= $(shell git rev-parse --short HEAD 2>/dev/null || echo unknown)

.PHONY: build up down restart logs ps health backup restore restore-drill ops-probe test lint release-scan mock
build:
	BUILD_SHA=$(BUILD_SHA) $(COMPOSE) build

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

restart:
	$(COMPOSE) restart

logs:
	$(COMPOSE) logs -f --tail=200

ps:
	$(COMPOSE) ps

health:
	curl -fsS "$${FM_PUBLIC_BASE_URL:-http://127.0.0.1:5266}/health"

backup:
	$(COMPOSE) exec -T api python scripts/backup.py

restore:
	@echo "用法：先校验并解压：make restore-drill；再按运维手册做恢复切换"

restore-drill:
	$(COMPOSE) exec -T api python scripts/restore_drill.py

ops-probe:
	python3 backend/scripts/ops_probe.py --base-url "$${FM_PUBLIC_BASE_URL:-http://127.0.0.1:5266}"

test:
	cd backend && ../.venv/bin/python -m pytest -q

lint:
	.venv/bin/python -m ruff check backend

release-scan:
	.venv/bin/python backend/scripts/release_scan.py

mock:
	@echo "mock 模式请使用 deploy/env.example 的默认 provider（mock）并复制为 .env"
