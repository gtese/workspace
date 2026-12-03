# 08 · 交付报告（v1.3，2026-11-30）

> 交付范围：需求分析 + 合理性建议/优化意见 + 可运行系统代码（Mock 全链路验证）+ 部署运维脚本与文档。
> 生产部署未执行（按约定）：需先闭环备案、公网端口、飞书应用凭据、DashScope Key 等外部条件。

## 1. 结论

| 项 | 结论 |
|---|---|
| 需求分析 | ✅ 已完成，见 [06-requirements-analysis-v2.md](06-requirements-analysis-v2.md) |
| 合理性建议/优化意见 | ✅ 已完成（四方评审 + 采纳台账 + 上线门禁），见 [07-review-and-optimization.md](07-review-and-optimization.md) |
| 后端 | ✅ FastAPI 应用 + 服务层 + worker，测试全绿 |
| 前端 | ✅ Vue3 H5，构建与单测通过 |
| 部署 | ✅ 六服务 Compose + nginx + 运维脚本，静态校验 70/70 |
| 本地 E2E | ✅ 32 项检查通过（Mock 模型、SQLite、无外部网络） |
| 生产上线 | ✅ 已部署到 172.16.50.166（2026-11-30），真实 DashScope/飞书凭据验证通过 |

## 2. 交付物清单

### 2.1 代码

| 模块 | 位置 | 说明 |
|---|---|---|
| 后端应用 | `backend/app/` | 46 个 Python 模块：路由、鉴权、权限、上传、SSE、检索、解析、讲解、TTS、学情 |
| 测试 | `backend/tests/` | 17 个测试文件，110 项用例 |
| 本地 E2E | `backend/scripts/e2e_mock.py` | 登录→问答→上传→OCR→确认→讲解→错题→家长→管理端→签名文件 |
| 前端 | `web/` | 16 个页面、API/SSE/路由/鉴权/四态组件、KaTeX + DOMPurify |
| 部署 | `deploy/`、`scripts/`、`Makefile` | Compose、nginx、Dockerfile、备份/恢复/巡检/保留期/通知 |
| 安全扫描 | `scripts/security_check.py` | 提交前扫描明文凭据与禁止入库文件 |

### 2.2 文档

| 文档 | 内容 |
|---|---|
| [06-requirements-analysis-v2.md](06-requirements-analysis-v2.md) | 角色/FR/NFR/验收场景/缺口处置 |
| [07-review-and-optimization.md](07-review-and-optimization.md) | 架构/安全/体验评审、采纳台账、优化收益、上线门禁 |
| [09-implementation-spec.md](09-implementation-spec.md) | 实现契约（接口/数据不变量/SSE/错误码） |
| [10-deployment-runbook.md](10-deployment-runbook.md) | 部署、升级、回滚、备份恢复、证书、监控、故障 |
| [SECURITY.md](SECURITY.md) | 凭据位置、安全控制、合规约定 |

## 3. 验证结果（本地，Mock 模式）

| 项 | 命令 | 结果 |
|---|---|---|
| 后端测试 | `cd backend && ./.venv/bin/python -m pytest` | **132 passed** |
| 后端 Lint | `./.venv/bin/python -m ruff check app tests` | 通过 |
| 前端构建 | `cd web && npm run build` | 通过（dist 约 800KB，gzip 约 250KB） |
| 前端单测 | `cd web && npm run test` | **12 passed**（SSE 帧、Markdown 消毒、引用解析、大文件 SHA-256） |
| 端到端 | `./.venv/bin/python scripts/e2e_mock.py` | **32 checks PASS** |
| 部署静态校验 | `bash scripts/validate_static.sh` | **70/70 PASS** |
| 敏感信息 | `python scripts/security_check.py` | 通过 |

E2E 覆盖：开发登录 → 教材列表 → 问答 SSE（meta/delta/done + 引用）→ 作业图片上传（重编码）→ OCR 切题 → 确认 → 讲解 SSE（steps≥2 + 引用）→ 错题自动入本 → 家长周报/回看 → 越权 404 → 管理端统计/学生 403 → 签名图片可下载/无签名拒绝。

## 4. 本地运行

```bash
cd backend
python3 -m venv .venv && ./.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env
./.venv/bin/python -m app.seed && ./.venv/bin/python -m app.seed_demo
./.venv/bin/uvicorn app.main:app --port 8001 --reload

cd ../web && npm install && npm run dev
# 打开 http://127.0.0.1:5173/#/login，输入 dev-student / dev-parent / dev-admin
```

生产配置见 `deploy/.env.example`；本地 `backend/.env` 已生成随机 `APP_SECRET_KEY`，被 `.gitignore` 覆盖，**未入库**。

## 5. 生产上线步骤（摘要）

1. 同步代码到 `/opt/edu-tutor`（`docs/10` §2.1，排除 `.env`/`.venv`/`node_modules`/`data`）。
2. `install -m 600 .env.example .env` 并填真实值；`openssl rand -base64 32 > .backup_pass`（600）。
3. `bash scripts/validate_static.sh && scripts/preflight.sh`。
4. `scripts/deploy.sh`（经 docker.1ms.run 拉基础镜像、build、up、等待 healthy、本机 HTTPS 自检）。
5. `scripts/smoke.sh`；配置 cron：备份、保留期清理、5 分钟巡检 + 飞书告警。
6. 飞书开放平台创建自建应用、回填凭据、配置重定向 URL 与权限；指定首个管理员。
7. 用一册真实教材跑首轮解析，记录 `parse_stats` 并校准成本/耗时/三档占比。

## 6. 未完成 / 阻塞项（如实说明）

| 项 | 原因 | 下一步 |
|---|---|---|
| 生产环境部署 | ✅ 已完成（见 §6.1） | — |
| 真实 PostgreSQL/pgvector 验证 | ✅ 16 张表 + vector 0.8.7 已就绪；`<=>`/HNSW 待真实解析数据 | 首册解析时观察检索耗时 |
| 真实 DashScope 验证 | ✅ embedding 1024 维实测通过；对话/OCR 待首题 | 首题/首册实测首字延迟、JSON 合规率、限流 |
| 飞书端到端 | 无 App 凭据 | 创建应用后验证免登、非标准端口、消息通知 |
| 未成年人同意书/隐私政策 | 需法务/学校确认 | 上线前补齐并在首次登录留痕 |
| 定时推送周报 | 依赖飞书应用权限 | P7 |
| 镜像 digest 固定 | 需在实际拉取后确定 | 上线时锁定并记入 `docs/10` |

### 6.1 生产部署记录（2026-11-30）

| 项 | 结果 |
|---|---|
| 目标机 | `172.16.50.166`（Ubuntu 24.04，Docker 29，Compose 5.8） |
| 代码同步 | `backend/` `web/` `scripts/` `docs/` + compose/nginx，保留服务器 `.env`/`certs`/`data` |
| 配置 | 在服务器 `.env` 合并 41 个新键（DATABASE_URL/REDIS_URL/预算/保留期等），仍 600；真实密钥未离开服务器 |
| 镜像 | `edu-tutor-api:local` / `edu-tutor-web:local` 构建成功（python:3.12-slim / node:22-alpine 经 docker.1ms.run） |
| 容器 | edu-api / edu-web / edu-parse-worker 启动，edu-postgres / edu-redis / edu-nginx 重建后 healthy |
| 数据库 | 16 张表创建成功，pgvector 0.8.7；DDL 用 advisory lock 串行化（避免多 worker 建表冲突） |
| 真实模型 | DashScope embedding 实测返回 1024 维、范数归一 |
| 真实飞书 | app_access_token 获取成功（code=0），登录 302 到 open.feishu.cn |
| 端点 | `/` 200、`/api/health` 200（db/storage/redis 均 true）、`/api/me` 401、`/api/auth/feishu/state` 200、静态 JS 200 |
| 首个管理员 | 已创建本地管理员账号 `admin`（scrypt 哈希入库；密码未写入仓库/文档/日志）；`POST /api/auth/password` 实测 200，`/api/me` 返回 role=admin；前端「管理员账号登录」可用 |
| nginx 稳定性 | 上游改为 `resolver 127.0.0.11 + 变量 proxy_pass`，api 容器重建后不再出现 502 |
| 首册解析成功（2026-11-30） | 157 页：L2 73 页 / L3 66 页 / 失败 0，产出 101 个 chunk，成本 3.06 元，耗时 21.7 分钟；检索问答实测命中 8 条并带教材引用 |
| 讲解 JSON 容错（2026-12-03） | 讲解报 `Expecting ',' delimiter`：模型把 LaTeX 反斜杠直接写进 JSON。根因还包括模型返回顶层步骤数组、以及推理链耗尽 token 导致空响应。已加 LaTeX 转义保护、内置 JSON 修复（截断/非法转义/顶层数组）、关闭 enable_thinking、空响应重试、友好错误文案；新增 3 项测试（共 132） |
| 网站账号与 UI（2026-12-03） | 管理员可创建学生/家长网站账号（用户名+密码）并重置密码，学生/家长可脱离飞书在浏览器登录；修复 primary plain 按钮蓝底蓝字不可见、禁用按钮低对比、次要文字与占位符过淡、暗色模式若干变量缺失、管理看板教材图标缺失等问题（已用无头 Chrome 逐页截图核对） |
| 飞书免登（2026-12-02） | 飞书内点免登报「SDK 加载超时」：旧 SDK 地址 `h5-js-sdk-1.5.4.js` 已 404。已切换官方 `lf-scm-cn.feishucdn.com/lark/op/h5-js-sdk-1.5.48.js`，并增加 OAuth 跳转兜底（SDK 失败每会话自动跳转一次） |
| 上传校验失败（2026-12-02） | 191MB PDF 选择后报「计算文件校验值失败」：nginx CSP 未允许 `wasm-unsafe-eval`，hash-wasm 的 WASM 被浏览器拦截。已加 CSP 白名单，并增加 `@noble/hashes` 纯 JS 回退（分片 FileReader 读取，兼容老 WebView/jsdom），前端单测覆盖 SHA-256 |
| 解析故障（2026-11-30） | 首册 157 页解析失败：DashScope 免费额度耗尽（`insufficient_quota`）+ `qwen-vl-max` 返回 404。已新增 401/403/404 快速失败（不再逐页重试 20 分钟）、失败 job 正确置 failed、管理端展示具体原因；2026-11-30 确认该付费工作空间覆盖 `qwen3.8-max`（文本）与 `qwen3.5-omni-plus`（视觉），切模型后 157 页教材解析恢复正常（L2/L3 混合，约 0.02 元/页） |

对外访问仍取决于：ICP 备案覆盖、公网 52066 放行、4G 实测。

## 7. 已知风险

- **单机无高可用**：可用性目标是 99%，非承诺；RPO 24h / RTO 2h。
- **解析阈值是经验值**：`0.35×中位数`、CJK 0.5、图片覆盖 60% 等需首册校准；扫描件占比高时 L3 成本和耗时会显著上升。
- **Mock 与真实模型存在行为差**：JSON 合规率、引用质量、手写识别准确率只能真实验证。
- **预算统计为估算**：token 由字符数估算，用于闸门与趋势，不等同账单；真实账单以阿里云为准。
- **签名 URL 是能力链接**：5 分钟内拿到链接者可访问，属 `<img>` 场景的预期行为。

## 8. 凭据处理

- 本地：`backend/.env`（600、git 忽略），只含随机开发密钥与占位符，**未上传**。
- 生产：`/opt/edu-tutor/.env`、`.backup_pass`（600），不在仓库、不在文档、不在对话。
- 仓库扫描：`scripts/security_check.py` 通过；`.gitignore` 覆盖 `.env`、证书、私钥、教材/作业图片、运行数据。
- 主密钥派生：JWT / 邀请码 / 文件签名三把子密钥，均由 `APP_SECRET_KEY` 单向派生。

## 9. 发布记录

| 项 | 值 |
|---|---|
| 项目仓库 | https://github.com/gtese/xunzhu |
| 发布提交 | 见仓库 `git log`（本次交付快照） |
| 发布方式 | workspace 仓库为开发源；`sync-xunzhu.sh` 用 `git archive` 导出已提交快照并线性推送到项目仓库 |
| 发布校验 | 远端 154 个文件、0 个禁止入库文件（.env/证书/图片/依赖目录） |

## 10. 版本

- v1.3 — 应用交付：需求分析 v2、四方评审、后端/前端/解析链路、部署运维、测试与 E2E（2026-11-30）
