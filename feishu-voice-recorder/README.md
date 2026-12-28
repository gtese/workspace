# Trace Voice · 飞书录音纪要

在飞书工作台打开一个**网页应用**，手机录音（30–90 分钟会议，每 30 秒自动落盘上传），1–5 分钟后拿到带时间戳、发言人分段、待办的结构化纪要，推送飞书卡片、同步飞书云文档、回调公司网站、可选邮件发送。

> 入口用**网页应用（H5）**而不是小程序——飞书官方已将小程序标记为"不再升级迭代、推荐网页应用"，且新企业可能无法创建小程序入口。详见 [ADR-001](docs/04-技术决策记录.md)。
>
> **当前真实状态、可交付范围与发布门禁以 [docs/15-当前状态与发布门禁.md](docs/15-当前状态与发布门禁.md) 为准**；历史文档只保留决策过程。

## 现在能跑什么

本地 mock 模式（无需任何凭据、只允许绑定 localhost）即可跑通：**录音 → 分段上传 → 合并 → 转写 → 纪要 → 飞书卡片（落盘模拟）→ 签名音频播放**。

```bash
cd feishu-voice-recorder/backend
FM_SYNC_PIPELINE=true ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# 打开 http://127.0.0.1:8000/
```

> 安全闸：`FM_FEISHU_MODE=mock` 只能用于本地 HTTP（localhost/127.0.0.1）。生产域名、非回环监听或 HTTPS 下以 mock 启动会被**硬拒绝**；运行时请求也会返回 503，不会出现"任何人自报 open_id"的绕过。

- 录音页：`/`（WAV 编码、每 30 秒自动分段并先写入 IndexedDB 再上传、断点续传、切后台/锁屏恢复提示、飞书免登；默认标题 `AI录音-日期-用户名`）
- 屏幕常亮：开始/继续录音时调用飞书网页应用 API `tt.setKeepScreenOn({keepScreenOn:true})`（Android/iOS 客户端 3.44.0+），结束/放弃/离开时置 false；同时保留浏览器 Screen Wake Lock 兜底，两者都不可用时明确提示手动关闭自动锁屏
- 录音记录：首页「录音记录」区块（时间筛选、按标题与转写/纪要全文搜索、移除）
- 主结果页：`/d/{id}`（摘要/要点/结论/待办/风险 + 引用跳转原文、转写全文、音频播放、编辑纪要、版本历史、局部重新生成、术语表）
- 分享：**默认组织内登录可见**；外部限时链接需显式创建（1/7/30 天，默认 7 天，可设允许下载/复制，支持敏感等级与访问审计）
- **必须登录飞书**：生产模式身份来自 HttpOnly Cookie 会话（`fm_session`），未登录返回 401；旧的无状态 Bearer 会话仅作迁移兼容，支持退出登录与单用户吊销
- 说话人改名：详情页点「发言人1」改成真实姓名，映射持久化
- 系统录音上传兜底：录音页提供「上传录音并生成纪要」，支持 wav/m4a/mp3/webm（服务端 ffmpeg 转 16k 单声道 WAV，≤120MB）；iPhone 锁屏/切后台会暂停网页录音，长会议可用系统「语音备忘录」录完后上传
- 录制完整性保护：切后台/锁屏会立即落盘并提示；服务端对比「会话跨度 vs 实际采集音频」，大段缺失时在详情页、飞书文档、卡片、邮件标注「录音不完整」并计入运维指标 `incomplete_capture_24h`
- 任务可靠性：租约/心跳、超时自动恢复、自动重试上限、死信与人工重试、取消；文档/卡片/邮件/网站回调幂等，文档被人工修改时不静默覆盖
- 运维可观测：`/health` 只暴露最小状态（status/version/db_ok）；完整业务指标在 `GET /api/v1/ops/health`（需 `X-Ops-Token`），外部探针 `backend/scripts/ops_probe.py`；每日自动备份与 `scripts/restore_drill.py` 恢复演练
- API 文档：`/docs`（FastAPI 自动生成）
- 测试：`cd backend && ../.venv/bin/python -m pytest -q`（当前 121 个用例，最终以实际运行输出为准）
- 浏览器 E2E：`cd backend && FM_E2E_BASE=http://127.0.0.1:8777 ../.venv/bin/python tests/e2e/test_recorder_browser.py`（另有 resume / retry / share / speakers 四个脚本）

## 界面一览

| 录音 | 纪要详情 |
|---|---|
| <img src="docs/screenshots/01-recorder.png" width="300"> | <img src="docs/screenshots/02-detail.png" width="300"> |

| 我的纪要（旧版，现已并入首页） | 飞书卡片（预览） |
|---|---|
| <img src="docs/screenshots/04-mine.png" width="300"> | <img src="docs/screenshots/03-feishu-card.png" width="300"> |

> 首次接入前先跑 `cd backend && ../.venv/bin/python scripts/doctor.py`，它会告诉你还缺什么凭据。
>
> 截图用 `backend/scripts/seed_demo.py` 的虚构数据生成；界面文案可能已随版本更新。
>
> 发布前扫描：`python backend/scripts/release_scan.py`（禁止提交的真实密钥/生产信息见 [docs/16-私有交付清单.md](docs/16-私有交付清单.md)）。

## 文档

| 文档 | 内容 |
|---|---|
| [当前状态与发布门禁](docs/15-当前状态与发布门禁.md) | **唯一事实来源**：已验证能力、未验证项、发布/回滚门禁 |
| [私有交付清单](docs/16-私有交付清单.md) | 不得公开的内容、许可证建议、公开源码前置条件 |
| [需求与方案 v0.2](docs/01-需求与方案.md) | 需求画像、架构、功能清单、选型、成本、里程碑 |
| [飞书应用配置清单](docs/02-飞书应用配置清单.md) | 自建应用创建、scope、发布流程 |
| [技术决策记录](docs/04-技术决策记录.md) | ADR，含官方文档证据链接（历史决策，现状见 15） |
| [POC 计划](docs/05-POC计划.md) | 先验证什么、怎么验证、需要什么素材 |
| [开发与部署](docs/06-开发与部署.md) | 本地运行、测试、切真实服务、Docker 部署 |
| [上线验收清单](docs/07-上线验收清单.md) | 应用/服务端/真机/质量/运维/安全 逐项勾选（部分为历史项，现状见 15） |
| [项目总览](docs/00-项目总览.md) | 架构图、功能矩阵、文档索引、关键约束 |
| [API 接口](docs/10-API接口.md) | 鉴权模式与全部 HTTP 接口 |
| [运维手册](docs/11-运维手册.md) | 服务、发布、备份、恢复演练、探针、证书、故障排查 |
| [变更日志](docs/12-变更日志.md) | 版本演进 |
| [员工使用说明](docs/08-员工使用说明.md) | 一页版：怎么用、录音贴士、分享与隐私、FAQ |
| [部署记录](docs/09-部署记录.md) | 服务器布局、systemd、SELinux、HTTPS 历史（现状见 15） |

## 结构

```
backend/app/           FastAPI 服务
  api/                 录音会话 / 分段上传 / 签名媒体 / 分享治理 / 纪要编辑 / 术语表
  asr/                 转写适配器（mock / 腾讯云 / 阿里云百炼）
  llm/                 纪要生成（mock / DeepSeek / 阿里云，带引用与 usage）
  feishu/              应用机器人卡片、云文档（复用/冲突检测/删除）
  pipeline.py          合并 → 转写 → 纪要 → 幂等分发
  worker.py            DB 队列：租约/心跳/重试/死信/取消
  monitoring.py        业务指标快照 + 看门狗
  maintenance.py       清理、备份、恢复校验
web/                   H5 录音页、详情页、旧版我的纪要
backend/scripts/       doctor / backup / restore_drill / ops_probe / release_scan / repair_folders 等
backend/tests/         单元与接口测试（pytest）；e2e/ 浏览器脚本
deploy/                Caddy 配置、入口脚本
docker-compose.yml     api + events + caddy
```

## 命令行工具

```bash
cd backend
# 直接对本地音频跑转写，输出文本 + 耗时/成本（mock 或 tencent）
../.venv/bin/python -m app.asr.cli /path/to/meeting.m4a --provider tencent --json out.json
# 上线前体检
../.venv/bin/python scripts/doctor.py
# 备份 / 恢复演练（只读校验 DB、音频、文档映射一致）
../.venv/bin/python scripts/backup.py
../.venv/bin/python scripts/restore_drill.py
# 外部业务指标探针（cron/timer 每 1-5 分钟）
../.venv/bin/python scripts/ops_probe.py --base-url https://<your-domain>:5266
# 版本追溯
BUILD_SHA=$(git rev-parse --short HEAD) docker compose build
```

## 当前状态

- 生产拓扑：rootless Podman + podman-compose（api / events / caddy），SQLite，凭据在宿主机 `~/.mm`（只读挂载，SELinux 使用共享标签 `:ro,z`）
- 任务：DB 队列 + 租约/心跳/自动重试/死信/取消；重启不丢任务；音频 30 天自动清理；转写后压缩为 m4a 并删除分段
- 分发：飞书卡片、飞书云文档（自动创建、放入「AI录音」目录并转交员工；重跑复用同一篇并检测人工修改冲突）、网站回调（带幂等键）、邮件 SMTP
- 录音可靠性：每 30 秒落盘到 IndexedDB 再上传；强退/来电最多丢当前未落盘片段（约 30 秒）。**iPhone 锁屏或切到后台时 WebKit 会暂停网页录音，期间音频不会被采集**；返回页面会提示中断，服务端会对比会话跨度与采集时长并标注缺失量（缺失音频不可恢复）。长会议请保持屏幕常亮/页面在前台，或使用系统录音后上传（**真机锁屏/后台/来电仍需人工验收，见 docs/15**）
- 转写：阿里云 `qwen-audio-3.1-asr-flash-filetrans`，带说话人分离与句级时间戳
- 分享：默认组织内登录可见；外部分享显式创建、限时、可撤销、有访问审计；机密级不可分享
- 事件：飞书长连接消费者（`feishu-events` 服务），群里 @机器人 发「录音」即回应用入口
- 登录：HttpOnly Cookie 会话 + 单用户吊销
- 下一步（需外部权限/人工确认）：飞书应用「用户身份 `drive:drive`」权限补齐；真机与真实会议质量验收；是否公开源码（先过 release_scan 与私有交付清单）
