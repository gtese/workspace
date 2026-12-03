# xunzhu · 内网教材知识库 + 作业拍照辅导系统

面向一个年级（约 15 名学生）的教材知识库问答与作业拍照辅导系统。部署在企业内网 Ubuntu 服务器上，以飞书网页应用（H5）为唯一入口，模型能力通过阿里云百炼 DashScope 调用（无本地 GPU）。

> 项目仓库：<https://github.com/gtese/xunzhu>（`~/deepseek/workspace` 为开发源，发布用 `sync-xunzhu.sh` 单向镜像）。

## 当前状态

| 项 | 状态 |
|---|---|
| 阶段 | **已部署到生产机 172.16.50.166（2026-11-30）**，真实 DashScope/飞书凭据验证通过；对外可用性待 ICP 与公网端口确认 |
| 后端 | FastAPI + SQLAlchemy，路由 / 鉴权 / 权限 / 上传 / SSE / 管理端已实现并测试 |
| 服务层 | 三档 PDF 解析、章节切分、混合检索、教学推理、OCR、TTS、错题与学情、周报 |
| 前端 | Vue3 + Vant4 + KaTeX H5，16 个页面，飞书免登三级兜底 |
| 队列 | RQ `parse` 队列（超时 3600s，页级幂等/断点续跑）+ 解析 worker |
| 数据 | 生产 PostgreSQL 16 + pgvector 0.8.7；本地测试 SQLite（同一套代码按 dialect 切换） |
| 部署 | 六服务 Docker Compose，唯一对外端口 52066，TLS 已由 P1 落地 |
| 测试 | 后端 pytest 127 项、前端 vitest 12 项、E2E 32 项、部署静态校验 70 项 |
| 外部待确认 | ICP 备案覆盖 `edu.v2txt.cn`、公网 52066 入向放行与 4G 实测 |

## 功能

- **学生**：飞书免登 → 拍照/相册上传作业 → OCR 分题回显与人工确认 → 分步讲解（引用教材页码）→ 语音朗读 → 错题本与到期复习 → 掌握度。
- **家长**：邀请码绑定 → 只读查看孩子作业/讲解/错题/掌握度 → 周报；越权一律 404。
- **管理员**：教材分片上传与解析进度（页级/成本/单页重试）、学生年级与版本绑定、邀请码、成本台账、审计日志；支持网站账号登录（管理员可在「用户」页创建学生/家长账号，或给飞书用户补设用户名密码），不依赖飞书也能在浏览器使用。教材分片上传单册上限 **1GB**（8MB/片，断点续传）。
- **安全**：一次性 state + 15 分钟 access + 7 天 refresh 轮换；短签名文件 URL；图片去 EXIF；AI 输出 DOMPurify 白名单；日预算/配额/限流；家长关系强校验与审计。

## 快速开始（本地，无需 Docker / 飞书 / 真实模型）

```bash
# 1. 后端
cd backend
python3 -m venv .venv && ./.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env          # 已含随机 APP_SECRET_KEY 的本地 .env 可直接用；.env 不入库
./.venv/bin/python -m app.seed          # 创建管理员/学生/家长演示账号
./.venv/bin/python -m app.seed_demo     # 生成可检索的演示教材（物理·牛顿定律）
./.venv/bin/uvicorn app.main:app --port 8001 --reload

# 2. 前端（另一个终端）
cd web && npm install && npm run dev      # http://127.0.0.1:5173
```

登录：本地 `DEV_AUTH=1`，前端 `/login` 输入 `dev-student` / `dev-parent` / `dev-admin` 即可；也可直接调 `POST /api/auth/dev`。

```bash
# 一键验证
cd backend && ./.venv/bin/python -m pytest          # 127 passed
./.venv/bin/python scripts/e2e_mock.py              # 32 checks
cd ../web && npm run test && npm run build          # 12 passed + 构建
cd .. && bash scripts/validate_static.sh            # 70/70
```

## 架构

```
飞书客户端（PC / 手机）
  │ HTTPS  https://edu.v2txt.cn:52066
  ▼
edu-nginx（TLS 终结 / SSE / 安全头 / 限流）
  ├─ /            → edu-web（Vue3 dist，hash 路由）
  └─ /api/        → edu-api（FastAPI，2 workers，SSE 内联讲解）
edu-net（独立 bridge，与现有 v2txt 栈零共享）
  ├─ edu-postgres  pgvector/pgvector:pg16  127.0.0.1:5433
  ├─ edu-redis     redis:7-alpine noeviction 127.0.0.1:6380
  └─ edu-parse-worker  同一 API 镜像，RQ parse 队列（并发 1，超时 3600s）
外部：DashScope（qwen-plus / qwen-vl-max / qwen-vl-ocr / text-embedding-v3）
文件：本地卷 /opt/edu-tutor/data/files，仅经 /api/files 短签名出口
```

设计决策与变更见 [docs/01](docs/01-requirements-and-decisions.md)、[docs/06](docs/06-requirements-analysis-v2.md)、[docs/07](docs/07-review-and-optimization.md)；实现契约见 [docs/09](docs/09-implementation-spec.md)。

## 目录结构

```
.
├── backend/                 # FastAPI 应用
│   ├── app/
│   │   ├── routers/         # auth/me/textbooks/jobs/exercises/attempts/qa/…
│   │   ├── services/        # 解析/切分/检索/推理/OCR/TTS/学情/周报
│   │   ├── workers/         # RQ 任务与 worker 入口
│   │   └── ai/              # DashScope 客户端 + Mock + 提示词
│   ├── tests/               # pytest（SQLite + Mock）
│   ├── scripts/e2e_mock.py  # 全链路冒烟
│   └── Dockerfile
├── web/                     # Vue3 + Vite + Vant4 + KaTeX H5
│   └── Dockerfile
├── deploy/                  # compose / nginx / .env.example
├── scripts/                 # deploy/backup/restore/smoke/preflight/retention/validate/security_check
├── docs/                    # 01–10 设计与运维文档
└── Makefile
```

## 文档索引

| 文档 | 内容 |
|---|---|
| [docs/01](docs/01-requirements-and-decisions.md) | 需求澄清过程、技术选型与否决项 |
| [docs/02](docs/02-design-v1.1.md) | 架构设计 v1.1（含 v1.2 实施变更说明） |
| [docs/03](docs/03-environment-and-progress.md) | 环境实测、扩容、底座与 P2 落地实况、验证结果 |
| [docs/04](docs/04-open-questions.md) | 未确定事项与已闭环清单 |
| [docs/05](docs/05-deployment-log-2026-11-27.md) | P0/P1 部署执行日志 |
| [docs/06](docs/06-requirements-analysis-v2.md) | **需求分析 v2**（角色/FR/NFR/验收场景/缺口处置） |
| [docs/07](docs/07-review-and-optimization.md) | **合理性建议与优化意见**（四方评审 + 采纳台账 + 上线门禁） |
| [docs/08](docs/08-delivery-report.md) | **交付报告**（范围/验证/上线步骤/遗留风险） |
| [docs/09](docs/09-implementation-spec.md) | 实现规格与接口契约 |
| [docs/10](docs/10-deployment-runbook.md) | 部署与运维手册（升级/回滚/备份/证书/监控） |

## 部署

生产机 `172.16.50.166`，根目录 `/opt/edu-tutor`，详见 [docs/10](docs/10-deployment-runbook.md)。

```bash
# 在部署机（代码已同步到 /opt/edu-tutor）
install -m 600 .env.example .env && vi .env     # 填真实值，替换所有 __CHANGE_ME__
( umask 077; openssl rand -base64 32 > .backup_pass )
bash scripts/validate_static.sh && scripts/preflight.sh
scripts/deploy.sh && scripts/smoke.sh
```

上线前必须闭环：ICP 备案覆盖 `edu.v2txt.cn`、防火墙放行 `WAN → <PUBLIC_IP>:52066`、飞书自建应用凭据、DashScope Key 与配额、真实首册解析校准。清单见 [docs/07 §8](docs/07-review-and-optimization.md)。

## 敏感信息规则

本仓库**不存放**任何服务器口令、API Key、AccessKey/SecretKey、Token、证书私钥、`.env` 实际取值、Cloudflare 凭据。

- 本地开发：`backend/.env`（600、被 `.gitignore` 覆盖、只留在本地）。
- 生产：`/opt/edu-tutor/.env`（600）与 `.backup_pass`（600）。
- 提交前：`python scripts/security_check.py`，命中即中止。
- 主密钥 `APP_SECRET_KEY` 派生 JWT / 邀请码 / 文件签名三把子密钥。

详见 [SECURITY.md](SECURITY.md)。

## 版本

- v1.0 — 初版架构设计
- v1.1 — 对外端口 52066；磁盘扩容；角色调整为「学生/家长/管理员」
- v1.2 — 底座落地：DNS/TLS/pgvector/Redis/nginx、对象存储改本地卷
- **v1.3 — 应用交付**：需求分析 v2、四方评审与优化、FastAPI 后端、Vue3 H5、解析/检索/讲解链路、六服务部署与运维脚本、测试与 E2E（2026-11-30）
