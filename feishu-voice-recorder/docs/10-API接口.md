# API 接口

Base：`https://voice.example.com:5266`；文档页：`/docs`；OpenAPI：`/openapi.json`。
当前版本与发布门禁见 [15-当前状态与发布门禁.md](15-当前状态与发布门禁.md)。

## 鉴权

| 模式 | 规则 |
|---|---|
| 生产（`FM_FEISHU_MODE=real`） | 必须登录：`POST /api/v1/auth/feishu-login` 后由服务端下发 `HttpOnly; SameSite=Lax` Cookie `fm_session`（HTTPS 下带 `Secure`），7 天有效；缺失/过期返回 401 |
| 兼容旧客户端 | 仍接受 `Authorization: Bearer fm_...`（无状态签名，7 天）；支持退出登录与单用户吊销（按签发时间一刀切失效） |
| 开发（`FM_FEISHU_MODE=mock`） | 仅允许本地 HTTP + 环回监听；可用 `X-Employee-Open-Id` 模拟身份，缺省 `demo` |
| 分享：组织内 | `GET /api/v1/org/recordings/{id}`，需登录，仅 `share_mode=org` 且未撤销、非机密 |
| 分享：外部 | `/s/<id>?exp&sig` 与 `GET /api/v1/shared/{id}?exp&sig`，需显式开启 `external` 且未过期/未撤销、非机密 |
| 媒体文件 | `/media/...` 需 `exp+sig`，默认 1 小时；分享关闭“允许下载”时不返回音频直链 |

前端不保存 token（`localStorage.fm_token` 已移除）。

## 接口

### 系统 / 认证

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 公开最小状态：`{status, version, db_ok}` |
| GET | `/api/v1/feishu/app-id` | 前端登录用 App ID 与模式 |
| POST | `/api/v1/auth/feishu-login` | `{code}` → `{open_id,name,mock}` + 设置 HttpOnly Cookie |
| POST | `/api/v1/auth/logout` | 吊销当前用户全部会话并清 Cookie |
| GET | `/api/v1/me` | 当前员工信息（含 `is_admin`） |

### 录音与任务

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/recordings` | `{title, scene}` 创建会话；受配额限制 |
| GET | `/api/v1/recordings` | 我的录音列表（最近 100） |
| GET | `/api/v1/recordings/{id}` | 详情（转写、纪要、音频、文档、`segment_indexes/gaps`、`attempt_count`、`summary_version`、`doc_conflict`、`session_span_seconds/capture_gap_seconds/capture_warning`） |
| POST | `/api/v1/recordings/{id}/segments?idx=N` | 上传分段（multipart `file`，wav/m4a/mp3/webm，≤120MB）；同 idx 幂等覆盖 |
| POST | `/api/v1/recordings/{id}/finish` | 提交处理；返回 `{id,status,segment_count,gaps}` |
| POST | `/api/v1/recordings/{id}/rerun` | 重新生成（复用音频/文档，不重复创建） |
| POST | `/api/v1/recordings/{id}/cancel` | 取消（排队直接取消；处理中在阶段边界停止） |
| POST | `/api/v1/recordings/{id}/retry` | 人工重试（重置重试计数后排队） |
| DELETE | `/api/v1/recordings/{id}` | 移除录音，返回下游副本清理结果（飞书文档尝试删除；卡片/邮件/回调不可撤回） |
| POST | `/api/v1/recordings/{id}/send` | `{receive_id, receive_id_type}` 转发卡片 |
| PUT | `/api/v1/recordings/{id}/speakers` | `{mapping: {"发言人1":"张三"}}` 改名 |

### 纪要编辑与可信

| 方法 | 路径 | 说明 |
|---|---|---|
| PUT | `/api/v1/recordings/{id}/summary` | 人工编辑纪要，保存为新版本 |
| POST | `/api/v1/recordings/{id}/summary/regenerate` | `{section: summary\|key_points\|decisions\|todos\|risks, instruction?}` 局部重新生成 |
| GET | `/api/v1/recordings/{id}/summary/revisions` | 版本历史（最新在前） |
| GET | `/api/v1/glossary` | 我的术语表 |
| PUT | `/api/v1/glossary` | `{term, note}` 新增/覆盖术语 |
| DELETE | `/api/v1/glossary/{term}` | 删除术语 |

### 分享与数据治理

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/recordings/{id}/share` | 当前分享设置与链接（首次默认组织内登录可见） |
| POST | `/api/v1/recordings/{id}/share` | `{mode: org\|external, days: 1\|7\|30, allow_download, allow_copy}` |
| PUT | `/api/v1/recordings/{id}/policy` | `{sensitivity: normal\|sensitive\|confidential}`；机密同时关闭分享 |
| GET | `/api/v1/recordings/{id}/share/accesses` | 最近 50 条访问审计 |
| POST | `/api/v1/recordings/{id}/share/revoke` | 撤销分享 |
| DELETE | `/api/v1/recordings/{id}/share/revoke` | 恢复分享 |
| GET | `/api/v1/org/recordings/{id}` | 组织内登录只读查看（需登录） |
| GET | `/api/v1/shared/{id}?exp&sig` | 外部只读详情（需 external + 未过期 + 未撤销；访问写审计） |

### 检索与统计

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/search?q=` | 标题/转写/纪要全文搜索，返回片段 |
| GET | `/api/v1/stats` | 录音数、总分钟、`cost_yuan`（无真实账单字段时为 `null`）与 `cost_note` |

## 运维接口（需 `X-Ops-Token: $FM_OPS_TOKEN`）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/ops/health` | 业务指标快照（任务滞留/失败率/死信/重试率/文档落位/文档冲突/录音不完整 `incomplete_capture_24h`/磁盘/凭据可读/备份新鲜度/耗时 P50-P95/成本） |
| GET | `/api/v1/ops/metrics` | 同上，供看板使用 |
| POST | `/api/v1/ops/revoke-sessions` | `{open_id}` 单用户吊销全部会话（写 `admin_audits`） |
| POST | `/api/v1/ops/drive-cleanup` | `{open_id, execute}` 云盘目录整理（需用户身份权限） |

## 限流

按 open_id + 动作的令牌桶，超限返回 `429` + `Retry-After: 30`。
默认：创建 20/min、分段 120/min、提交 20/min、分享/删除/发送 30/min、改名 60/min、纪要编辑 30/min、术语表 30/min（突发上限见 `app/ratelimit.py`）。

## 状态码

- `400` 参数/音频格式错误/分享策略不允许
- `401` 未登录或会话失效
- `403` 无权限（分享未开启/已撤销/已过期/机密）
- `404` 不存在或无权访问（不区分）
- `409` 处理中，禁止重复提交/删除
- `413` 单段超过 120MB
- `429` 限流或月度配额已用完
- `503` 服务配置不安全（mock 暴露在非本地地址）
