# xunzhu 开发与运维入口
# 说明：
#   - 本机（无 Docker）可用：make test / make validate / make dev
#   - build/deploy/smoke/backup 需在目标机 /opt/edu-tutor 或已配置 Docker 的环境执行
#   - deploy/docker-compose.yml 的相对路径以项目根为基准（--project-directory .）
SHELL := /bin/bash
.DEFAULT_GOAL := help

COMPOSE ?= docker compose -f deploy/docker-compose.yml --project-directory .
VENV := backend/.venv
ifeq ($(wildcard $(VENV)/bin/python),)
RUNPY := python3
else
RUNPY := $(abspath $(VENV)/bin/python)
endif

.PHONY: help dev test lint build deploy smoke backup preflight validate ps logs

help:
	@echo "xunzhu Makefile"
	@echo ""
	@echo "  make dev        启动后端本地开发服务 (127.0.0.1:8001)"
	@echo "  make test       后端 pytest"
	@echo "  make lint       后端 ruff"
	@echo "  make validate   静态校验（bash -n / compose / nginx / Dockerfile）"
	@echo "  make build      构建 edu-api 与 edu-web 镜像"
	@echo "  make deploy     部署/升级（目标机 /opt/edu-tutor）"
	@echo "  make smoke      HTTPS 冒烟（目标机）"
	@echo "  make backup     PostgreSQL + files 加密备份（目标机）"
	@echo "  make preflight  上线前检查（目标机）"
	@echo "  make ps         查看容器状态"
	@echo "  make logs       跟随全部日志"

dev:
	cd backend && $(RUNPY) -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8001

test:
	cd backend && $(RUNPY) -m pytest

lint:
	cd backend && $(RUNPY) -m ruff check app tests

build:
	$(COMPOSE) build

deploy:
	@echo "在目标机 /opt/edu-tutor 执行（或设置 EDU_HOME）"
	bash scripts/deploy.sh

smoke:
	bash scripts/smoke.sh

backup:
	bash scripts/backup.sh

preflight:
	bash scripts/preflight.sh

validate:
	bash scripts/validate_static.sh

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f --tail=100
