# 09 · 实现规格与接口契约（v1.0）

> 本文是 P2+ 编码的唯一契约。路由层、服务层、前端、部署脚本都以本文为准；实现偏离契约时先改本文。
> 生成日期：2026-11-30

## 1. 范围与原则

- 交付一个可在单机 Docker Compose 上运行的完整系统：FastAPI 后端 + RQ 解析 worker + Vue3 H5 + PostgreSQL/pgvector + Redis + nginx。
- **本地与 CI 用 SQLite + Mock 模型跑全量测试**；生产用 PostgreSQL/pgvector + DashScope。两者共用同一套代码，靠环境变量切换。
- 本地无飞书应用时用开发登录（`DEV_AUTH=1`）打通全流程；生产关闭。
- 安全底线：凭据只进 `.env`（600、git 忽略）；家长越权一律 404；文件只经鉴权 API 出口；AI 输出过 XSS 白名单。

## 2. 代码结构

```
backend/
  app/
    main.py config.py db.py models.py schemas.py deps.py security.py
    storage.py errors.py vector.py seed.py
    ai/{client.py,prompts.py}
    routers/{auth,me,textbooks,jobs,exercises,attempts,qa,mistakes,stats,parent,admin,files,invites,health}.py
    services/{retrieval,tutor,ocr,tts,pdf_parser,chunker,mastery,weekly,usage,audit}.py
    workers/{runner.py,jobs.py,worker.py}
  tests/
web/            # Vue3 + Vite + Vant4 + KaTeX
deploy/         # compose / nginx / Dockerfile / 运维脚本
docs/
```

## 3. 环境变量（新增/变更）

| 变量 | 默认 | 说明 |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/app.db` | 生产：`postgresql+psycopg://edu:***@edu-postgres:5432/edu_tutor` |
| `REDIS_URL` | 空 | 为空则解析任务同步执行（本地/测试） |
| `AI_MOCK` | `1` | `0` 时走 DashScope，必须同时给 `DASHSCOPE_API_KEY` |
| `DEV_AUTH` | `1` | 仅本地；生产必须 `0` |
| `APP_SECRET_KEY` | — | 主密钥，派生 JWT/邀请码/文件签名三把子密钥 |
| `DAILY_BUDGET_CNY` | 30 | 全站日预算硬闸，超出返回 503 |
| `PER_USER_DAILY_EXPLAIN` | 30 | 单学生每日讲解次数 |
| `RATE_LIMIT_PER_MINUTE` | 30 | 单用户每分钟模型调用上限 |

## 4. 鉴权与权限

- 飞书免登：`GET /api/auth/feishu/login?next=/` → 302 到飞书授权页（带一次性 `state`，存 `auth_states`，10 分钟失效）。
  `POST /api/auth/feishu/callback` 校验 state → code 换 token → 拉 user_info → upsert `users` → 签发 JWT。
- 本地开发：`POST /api/auth/dev {open_id,name,role}` 仅 `DEV_AUTH=1` 可用。
- 管理员账号：`POST /api/auth/password {username,password}`；密码只存 scrypt 哈希（`users.password_hash`），失败按 `username@ip` 计数，10 分钟 ≥5 次返回 429；用于管理员引导与应急后台。
- JWT：access 15 分钟（`Authorization: Bearer`），refresh 7 天、每次刷新轮换、旧会话立即吊销（`auth_sessions`）。
- 角色：`student` / `parent` / `admin`。首个管理员由 `DEV_ADMIN_OPEN_ID` 或 `python -m app.seed --admin <open_id>` 指定。
- 家长访问孩子数据必须走 `ensure_access_to_student`（SQL 层关联 `parent_student`）；越权统一 404，并写审计。
- 角色权限矩阵：

| 能力 | student | parent | admin |
|---|---|---|---|
| 教材列表（本年级） | ✓ | ✓（看孩子年级） | ✓ 全部 |
| 教材上传/解析 | ✗ | ✗ | ✓ |
| 作业上传/确认/讲解 | ✓ | ✗ | ✗ |
| 查看讲解 | 自己 | 已绑定孩子 | 全部 |
| 错题/掌握度 | 自己 | 已绑定孩子（只读） | 全部 |
| 邀请码 | 为自己生成 | ✗ | 任意学生 |
| 用户年级/角色管理 | ✗ | ✗ | ✓ |

## 5. 接口清单

统一前缀 `/api`；错误体 `{"detail": "…", "code": "…"}`；分页参数 `limit/offset`。

### 5.1 鉴权

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/auth/feishu/login?next=/` | 302 到飞书授权页 |
| GET | `/auth/feishu/callback` | 浏览器授权回跳：校验 state 后 302 到 `/#/login?code=&state=`（不在 URL 里放 token） |
| POST | `/auth/feishu/callback` | `{code,state}` → TokenPair |
| POST | `/auth/password` | 本地账号：`{username,password}` → TokenPair（scrypt 校验，10 分钟内 5 次失败锁定） |
| POST | `/auth/dev` | 仅开发：`{open_id,name,role}` → TokenPair |
| POST | `/auth/refresh` | `{refresh_token}` → TokenPair（轮换） |
| POST | `/auth/logout` | `{refresh_token}` → 204 |

`TokenPair = {access_token, refresh_token, token_type:"bearer", expires_in}`

### 5.1.1 公开配置

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/public/config` | 无需鉴权；返回 `app_name`、`feishu_app_id`、`public_base_url`，供前端运行时启用飞书免登（appId 不进构建产物） |

### 5.2 我

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/me` | `{user, children, unread_mistakes}` |
| PATCH | `/me` | 改 `name`；`grade/edition` 仅当当前为空或管理员 |

### 5.3 教材

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/textbooks/upload/init` | admin；`{filename,size,sha256,subject,grade,edition,volume,title}` → `{upload_id,part_size,parts}` |
| PUT | `/textbooks/upload/{upload_id}/{part}` | admin；原始字节体，8MB/片 |
| POST | `/textbooks/upload/{upload_id}/complete` | admin；`{parts}` → `{job_id,textbook}` |
| GET | `/textbooks` | 学生按年级+版本过滤；admin 全部 |
| GET | `/textbooks/{id}` | 含 `pages_done/pages_total/chunks` |
| POST | `/textbooks/{id}/parse` | admin；重跑（已 done 页跳过） |
| POST | `/textbooks/{id}/pages/{page_no}/retry` | admin；单页重试 |
| DELETE | `/textbooks/{id}` | admin；软下线 |

### 5.4 任务

`GET /jobs/{id}` → `{id,kind,ref_id,status,progress,total,error,result}`，`status ∈ queued/running/done/failed`，`kind ∈ parse / ocr / tts`。

### 5.5 问答（SSE）

`POST /qa/stream {question,subject?,textbook_id?}` → `text/event-stream`：

```
event: meta   data: {"citations":[Citation...],"hits":3}
event: delta  data: {"text":"…"}
event: done   data: {"text":"完整回答","citations":[...]}
event: error  data: {"message":"…"}
```

- 检索无命中：向量相似度低且词法重叠不足（`RETRIEVAL_MIN_SCORE` 为兜底参数，不直接与 RRF 分数比较）：`meta` 空引用，`delta` 输出「教材未覆盖该内容」，`done`。
- nginx 必须 `proxy_buffering off` 且响应头 `X-Accel-Buffering: no`。

### 5.6 作业

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/exercises` | multipart `files`（1~9 张，≤8MB/张）；Pillow 重编码去 EXIF；同 `sha256` 幂等 |
| POST | `/exercises/{id}/ocr` | 返回 `{ocr_text,questions:[{no,stem,student_answer,bbox,confidence}]}` |
| POST | `/exercises/{id}/confirm` | `{questions}` → 存确认结果，状态 `confirmed` |
| POST | `/exercises/{id}/analyze` | SSE：`stage`（ocr/retrieval/generating）→ `done {attempts}` |
| GET | `/exercises/{id}` | 含 `image_urls`（签名 URL）与 attempts |
| GET | `/exercises` | 本人最近记录 |

### 5.7 讲解与语音

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/attempts/{id}` | 讲解详情（权限：本人/家长/管理员） |
| POST | `/attempts/{id}/tts` | → `{audio_url|null,text}`；Mock 模式 `audio_url=null` |

### 5.8 错题与学情

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/mistakes` | 支持 `mastered`/`kp_id` 过滤 |
| GET | `/mistakes/review-plan` | 今日到期 |
| POST | `/mistakes/{id}/review` | `{result: again/hard/good/easy}`，按 1/2/4/7/15 天调度 |
| GET | `/stats/overview` | 做题数/正确率/待复习/连续天数 |
| GET | `/stats/mastery` | 知识点掌握度 + 薄弱 Top3 |

### 5.9 家长

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/parent/bind` | `{code}` 一次性邀请码绑定 |
| GET | `/parent/children` | 已绑定孩子 |
| GET | `/parent/children/{sid}/exercises` | |
| GET | `/parent/children/{sid}/attempts/{aid}` | |
| GET | `/parent/children/{sid}/mistakes` | |
| GET | `/parent/children/{sid}/mastery` | |
| GET | `/parent/children/{sid}/weekly-report` | 本周/上周报告 |

### 5.10 邀请码

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/invites` | 学生为自己生成；admin 可带 `student_id`；返回明文码一次 |
| GET | `/invites` | 学生看自己未用码；admin 看全部 |

### 5.11 管理端（全部 admin）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/admin/users?role=&q=` | |
| POST | `/admin/users` | 创建网站账号：`{username,password,role,grade,edition,name}`；学生必须填年级 |
| POST | `/admin/users/{id}/password` | 设置/重置网站登录：`{password,username?}`（飞书用户可补用户名） |
| PATCH | `/admin/users/{id}` | 改 grade/edition/role/status，写审计 |
| GET | `/admin/stats` | 用户/教材/作业/成本/失败任务 |
| GET | `/admin/usage?days=30` | 按日成本 |
| GET | `/admin/audit?limit=50` | 审计日志 |

### 5.12 文件

`GET /files/{key:path}?uid=&exp=&sig=` → 校验 HMAC 签名（5 分钟）与对象归属，`Content-Disposition: inline`（`?download=1` 为 attachment），`X-Content-Type-Options: nosniff`。

- 带 `Authorization` 时签名只认当前用户；不带时按 URL 中的 `uid` 校验，并按该 uid 复核对象归属。
- 这是给 `<img>`/音频播放器用的能力链接：任何拿到链接的人在 5 分钟内可访问，属于预期行为。

## 6. 数据不变量

- `textbooks.file_sha256` 唯一；`textbook_pages(textbook_id,page_no)` 唯一；`doc_chunks(textbook_id,chunk_index)` 唯一（`chunk_index` 从 0 开始全局递增）。
- `exercises(user_id,image_sha256)` 唯一；`attempts(exercise_id,q_no)` 同题只保留一条有效讲解（重生成置 `superseded=true`）；一次作答只落一条 `mistakes`（其余知识点只更新掌握度）。
- 引用必须来自本次检索命中的 chunk；`citations` 存 `chunk_id/quote/page_no/heading_path` 快照。
- 状态机：`exercise.uploaded → ocr_ready → confirmed → analyzing → done|failed`，非法迁移 409。
- 删除一律软删（`is_active=false` / `status=deleted`），保留审计。

## 7. 前端契约

- 路由（hash 模式，避免 WebView 深链 404）：
  `/login`、`/`、`/qa`、`/exercise/new`、`/exercise/:id/confirm`、`/exercise/:id/result`、`/mistakes`、`/mistakes/review`、`/me`、`/parent`、`/parent/child/:sid`、`/parent/child/:sid/weekly`、`/admin`、`/admin/textbooks`、`/admin/users`、`/admin/invites`。
- 统一四态：loading 骨架 / empty / error（给下一步动作）/ offline。
- SSE 用 `fetch + ReadableStream` 解析，不用 EventSource（需要 POST + Authorization）。
- Markdown 渲染：`marked` + `DOMPurify` 白名单；KaTeX `trust:false`、`maxExpand:1000`；禁止 `\href`。
- 飞书 JS-SDK：探测 `window.tt`；无 SDK 时走「手动登录」兜底，禁止自动循环。
- 图片上传前压缩：长边 ≤2000px、JPEG q0.85；保留原图用于确认卡对照（≤4MB）。

## 8. 解析管线（服务层）

1. `textbook_pages` 逐页处理：已有 `status=done` 跳过（断点续跑）。
2. 三档判定（span 级三信号并集）：
   - 字体不在正文白名单 / 缺 ToUnicode / 映射出 U+FFFD 或 PUA；
   - 页面图片块覆盖率 >60%；
   - 页字符数 < 0.35×全书中位数 或 CJK 占比 <0.5。
   命中区域合并后每页 ≤6 个裁切区走 L2（qwen-vl-max）；整页不可用降 L3（qwen-vl-ocr，200dpi）。
3. L2/L3 结果与 L1 文本按阅读顺序拼接为页级 Markdown，公式统一 `$$…$$`。
4. 切分：书签/编号识别标题 → 按节内聚，512~1024 token，overlap 128；`$$`、`\[`、`\begin{}`、`\left(` 不配对则向后合并。
5. 入库：`doc_chunks` 写 `search_text`（jieba 空格分词）与 `embedding`（1024 维），最后 `textbooks.status=ready`。
6. 成本：每页 `cost_cny` 累加写 `parse_stats`，超过 20 元/册告警日志。

## 9. 检索与教学

- 范围：`grade + edition + is_active + status=ready`。
- 向量：PG 用 `<=>` + HNSW（`ef_search=100`）；SQLite 用 numpy 余弦。词法：jieba 分词 + IDF 加权重叠。
- 用量记录 kind：`qa` / `tutor` / `ocr` / `tts` / `retrieval` / `parse`；预算与限流按这些 kind 统计（token 为估算值，仅用于预算，不等同账单）。
- RRF `k=60`，权重 向量 1.0 / 词法 0.7；同一 `heading_path` 最多 2 条；top_k=8。
- 生成：`qwen-plus` 流式 Markdown，引用格式 `[教材 P57 §2.3]`；无命中直接拒答。
- 作业：OCR（qwen-vl-max 切题 + 手写）→ 用户确认 → 检索 → 逐题 JSON（steps≥2、引用校验）→ 落库 → 更新错题/掌握度。
- 引用校验：每个 citation 必须匹配命中集合的 `page_no/heading_path`，否则丢弃并在 steps 中标注「未溯源」。

## 10. 测试与验收

- 后端：`cd backend && pytest`，覆盖鉴权、越权、上传校验、状态机、解析（用生成的 PDF）、切分、检索、讲解、错题调度、周报、预算。
- 前端：`cd web && npm run build` 通过；核心工具函数有 vitest（可选）。
- 部署：`python scripts/validate_compose.py` + 服务器 `docker compose config --quiet`。
- E2E（Mock）：登录 → 建教材（seed）→ 问答 SSE → 上传作业图 → OCR → 确认 → 讲解 → 错题 → 家长查看。
- 定义完成：`pytest` 全绿、`npm run build` 通过、`docker compose config` 通过、E2E 脚本通过、安全扫描无明文凭据。

## 11. 错误码

| code | HTTP | 场景 |
|---|---|---|
| unauthorized / token_expired | 401 | 未登录/过期 |
| forbidden | 403 | 角色不足 |
| not_found | 404 | 资源不存在或越权（家长越权也用它） |
| conflict / invalid_state | 409 | 状态机非法迁移、重复确认 |
| file_too_large / invalid_key / bad_file | 400/415 | 上传校验失败 |
| rate_limited / quota_exhausted | 429 | 限流/配额 |
| budget_exhausted | 503 | 全站预算用尽 |
