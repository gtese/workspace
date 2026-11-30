# 敏感信息与合规约定

## 本仓库允许出现

- 架构设计、数据模型、接口定义、实施计划、风险与决策记录、运维手册
- 私网地址（`172.16.x.x`，不可路由）与域名，仅用于说明部署拓扑
- 组件选型与配置项**名称**（如 `shared_buffers=384MB`）
- 占位符：`__CHANGE_ME__`、`${VAR}`、`<PUBLIC_IP>`

## 本仓库禁止出现

| 类别 | 示例 |
|---|---|
| 服务器与系统口令 | SSH 密码、sudo 口令、AD 域账号口令 |
| 云服务密钥 | 阿里云 AccessKey ID / Secret、DashScope API Key |
| 平台凭据 | 飞书 App Secret、Verification Token、Encrypt Key |
| 数据库与中间件口令 | PostgreSQL / Redis 口令 |
| 证书私钥 | `privkey.pem` 及任何 PKCS#12 文件 |
| Token 与 Cookie | 任何形式的长期令牌、会话凭据、GitHub token |
| 学生隐私数据 | 真实姓名与学号对应关系、作业照片原图、成绩明细 |

## 凭据存放位置（本项目约定）

| 环境 | 位置 | 权限 |
|---|---|---|
| 本地开发 | `backend/.env`（已被 `.gitignore` 覆盖，**只留在本地**） | 600 |
| 生产 | 服务器 `/opt/edu-tutor/.env` | 600，属主部署账号 |
| 备份加密密码 | 服务器 `/opt/edu-tutor/.backup_pass` | 600 |
| TLS 私钥 | 服务器 `/opt/edu-tutor/certs/privkey.pem` | 600 root |

凭据**不得**上传到 GitHub、聊天、日志或文档。本地开发样例见 `backend/.env.example` 与 `deploy/.env.example`（全部为占位符）。
主密钥 `APP_SECRET_KEY` 通过 HMAC 派生 JWT / 邀请码 / 文件签名三把子密钥，避免一处泄露全链路伪造。

## 代码中的安全控制

- 鉴权：飞书 OAuth `state` 一次性 + 15 分钟 access + 7 天 refresh 轮换 + 登出吊销；本地管理员账号使用 scrypt 哈希入库，按 `用户名@IP` 计失败次数（10 分钟 5 次锁定）。
- 授权：家长访问孩子数据统一走 `parent_student` 关系校验，越权 404；管理员路由独立角色依赖。
- 上传：服务端生成 key、part 序号与 sha256 校验、PDF magic、图片重编码去 EXIF、像素/边长上限。
- 文件出口：`/api/files` 校验 HMAC 短签名（5 分钟）+ 对象归属，禁止 nginx 直出存储目录。
- AI 输出：前端 DOMPurify 白名单 + KaTeX `trust:false`；引用必须命中本次检索集合。
- 成本：日预算硬闸、单用户配额、每分钟限流，全部写 `usage_log`。
- 审计：管理端写操作、家长绑定、年级修改写 `audit_log`（不含敏感正文）。

## 提交前自检

```
git diff --cached | grep -inE 'password|passwd|secret|api[_-]?key|access[_-]?key|token|BEGIN .*PRIVATE KEY|sk-|AKIA|ghp_'
```

命中即中止提交。另可运行 `python ../scripts/security_check.py`（若存在）做全仓扫描。

## 数据合规

- 学生数据仅存于内网服务器与阿里云 DashScope 调用过程，不主动出境；DashScope 使用境内节点并按委托处理约定不留存、不训练。
- 作业原图默认保留 30 天、语音 180 天，由 `scripts/retention_cleanup.py` 定期物理删除并记审计。
- 家长仅能查看已绑定孩子的数据；管理员操作留痕。
- 未成年人个人信息处理需取得监护人同意；同意书文本与隐私政策由学校/法务确认后上线。
