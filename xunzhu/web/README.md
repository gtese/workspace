# xunzhu-web · H5 前端（团队 C）

Vue 3 + Vite + Vant 4 + vue-router（hash）+ marked + DOMPurify + KaTeX 的移动端 H5，飞书 WebView 内使用。

## 本地开发

```bash
cd web
cp .env.example .env.local   # 可选；默认走同源 /api 代理
npm install
npm run dev                  # http://localhost:5173
```

Vite dev server 会把 `/api` 代理到 `http://127.0.0.1:8001`（可用 `VITE_API_PROXY` 覆盖）。
后端本地启动示例（在 `backend/`，需 `DEV_AUTH=1`）：

```bash
APP_ENV=development DEV_AUTH=1 AI_MOCK=1 uvicorn app.main:app --host 127.0.0.1 --port 8001
```

## 构建 / 测试

```bash
cd web
npm run build    # 产物 dist/
npm run test     # vitest：SSE 帧解析 / Markdown 消毒 / 引用解析
```

- 构建产物在 `web/dist/`，由部署团队的 `web/Dockerfile` 多阶段构建进 nginx（本目录不改该 Dockerfile）。
- `npm run build` 不做 `vue-tsc` 类型检查（控制类型工作量）；生产构建以 Vite 编译结果为准。
- 生产默认同源 `/api`，不依赖 `VITE_API_BASE`。

## 环境变量（构建期注入）

见 [.env.example](.env.example)。

| 变量 | 说明 |
|---|---|
| `VITE_API_BASE` | 后端根地址，不含 `/api`；空 = 同源 `/api` |
| `VITE_API_PROXY` | 仅 Vite dev 的 `/api` 代理目标，默认 `http://127.0.0.1:8001` |
| `VITE_FEISHU_APP_ID` | 飞书企业自建应用 appId；用于 `tt.requestAuthCode` 免登 |
| `VITE_BASE_PATH` | 子路径部署前缀，如 `/h5/`；根路径留空 |

> Docker 构建若需传入上述变量，需要 Dockerfile 声明对应 `ARG` 后再构建；当前生产同源部署无需设置。

## 路由（hash 模式）

| 路由 | 角色 | 说明 |
|---|---|---|
| `/login` | 公开 | 飞书免登 / 开发登录兜底 |
| `/` | 学生 | 今日待复习、最近作业、快捷入口 |
| `/qa` | 学生 | 教材问答（SSE 流式 + 引用角标） |
| `/exercise/new` | 学生 | 拍照/相册上传（压缩、进度、重试） |
| `/exercise/:id/confirm` | 学生 | OCR 确认卡（低置信度标黄、原图对照） |
| `/exercise/:id/result` | 学生 | 分步讲解（折叠、引用、朗读、再讲） |
| `/mistakes` | 学生 | 错题本（待复习 / 全部 / 已掌握） |
| `/mistakes/review` | 学生 | 先自测再看解析，四档反馈 |
| `/me` | 全部 | 资料、邀请码、家长绑定、管理员入口、退出 |
| `/parent` | 家长 | 切换孩子、最近作业 |
| `/parent/child/:sid` | 家长 | 作业 / 错题 / 掌握度 Tab |
| `/parent/child/:sid/weekly` | 家长 | 学习周报 |
| `/admin` | 管理员 | 数据看板 |
| `/admin/textbooks` | 管理员 | 分片上传、断点续传、解析轮询 |
| `/admin/users` | 管理员 | 用户年级 / 角色 / 状态 |
| `/admin/invites` | 管理员 | 邀请码 |

路由守卫：未登录 → `/login`；角色不匹配 → `/`（家长/管理员再由首页落到各自工作台）。

## 关键实现

- **SSE**：`src/api/sse.ts` 使用 `fetch + ReadableStream`，`src/utils/sse.ts` 纯函数解析 `event:/data:` 帧（支持跨 chunk、CRLF、多行 data、末尾 flush）；401 自动 refresh 一次后重放，不使用 `EventSource`。
- **登录态**：`localStorage` 保存 access/refresh；axios 401 单飞 refresh 一次；失败清态跳登录。
- **飞书免登**：
  1. 优先动态加载飞书 H5 JS-SDK，`window.tt.requestAuthCode` 拿 code；
  2. 后端 302 回跳 `/#/login?code=...&state=...` 时，登录页从 **hash 内 `route.query`**（不是 `window.location.search`）读取并调用 `POST /api/auth/feishu/callback`；
  3. 任一失败均落到手动登录（开发 `open_id` + `/api/auth/dev`），不自动循环。
- **Markdown**：`marked → DOMPurify 白名单（禁 img/style/script，禁 javascript:）→ 引用角标替换 → KaTeX auto-render`；KaTeX `trust:false`、`maxExpand:1000`、`throwOnError:false`，公式颜色继承正文。
- **引用**：`[教材 P57 §2.3]` 渲染为可点击角标，弹层展示页码/章节/教材/命中片段引文。
- **图片**：上传前 canvas 压缩长边 ≤2000、JPEG q0.85；确认页优先使用本会话原图 blob，刷新后回退后端签名 `image_urls`；签名过期（img error/401/403）显示占位与「刷新链接」。
- **四态**：`StateView` 统一 loading 骨架 / empty / error（含下一步动作）/ offline；全局断网提示条。
- **主题**：Vant `ConfigProvider` 跟随系统深色模式；主色 `#2f6fed`，圆角 12px，正文 15~16px；无外部图片 CDN，图标用 Vant 内置。

## 后端契约备注（以 `docs/09` 为准，实现时发现）

- 教材分片：`POST /textbooks/upload/init` 的 `parts` 是**分片数量**，`PUT .../{part}` 的 part 从 **1 开始**，`complete` 传 `{parts: 数量, sha256}`。前端已按此实现。
- 教材列表不返回页级进度，管理端对前 30 本补 `GET /textbooks/{id}` 详情展示页数/切片。
- `GET /exercises`（列表）不含 attempts；学生首页/家长作业列表按 `questions` 数量展示，讲解详情走 `GET /exercises/{id}` 或家长错题/attempt 接口。
- `POST /exercises/{id}/analyze` 仅接受 `confirmed/failed`；因此「再讲一遍」在 `done` 状态会被后端 409 拒绝，前端已给出明确提示（后端开放重讲后即可生效）。
- 飞书 SDK 的 `requestAuthCode` 没有 `state`；后端当前 `POST /auth/feishu/callback` 强校验 state。当前可用的飞书链路是后端 302 回跳 `/#/login?code&state`；纯 SDK code 需要后端支持 state 可选或提供 state 下发接口。
- 后端 SQLite 的时间字符串为无时区 UTC，前端 `parseDate` 统一补 `Z` 解析，避免相对时间偏差。

## 目录

```
web/
  src/api/        # axios、SSE、接口封装、类型
  src/components/ # MarkdownView / StateView / AttemptSteps / Tabbar / OfflineBar
  src/pages/      # 页面
  src/router/     # hash 路由与角色守卫
  src/stores/     # 登录态 / 原图缓存
  src/utils/      # SSE 解析、Markdown 消毒、引用、图片、时间
  src/tests/      # vitest
```
