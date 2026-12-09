# Google Antigravity IDE 共享部署（桌面 VM）

2026-12-09 新增，安装包为 Google 官方 Linux x64 版。

## 已部署内容

| 项 | 值 |
|---|---|
| 版本 | Antigravity IDE `2.10.0`（官方 Linux tar.gz） |
| 安装目录 | `/eda/apps/antigravity`（NFS，107 可写） |
| 启动器 | `/eda/apps/antigravity/bin/antigravity` |
| 主机入口 | `/usr/local/bin/antigravity`（131-134 已建立） |
| 用户数据 | `~/.config/Antigravity IDE`、`~/.antigravity-ide`（每用户独立） |
| 网络 | 通过企业代理 `172.16.10.253:3128` 访问 Google 登录/API；更新检查可能因代理失败，但不影响使用 |

## 使用

在有图形桌面的 VM（131-134）终端里：

```bash
antigravity
```

- 首次启动会引导用 **Google 账号 / Gemini 订阅** 登录；
- 登录后即可使用 Gemini 模型和 Agent 功能；
- 关闭窗口即退出；再次 `antigravity` 启动。

## 说明

- 启动器固定加 `--no-sandbox`：共享 NFS 挂载带 `nosuid`，Electron 的 setuid sandbox 不可用；
- 服务器没有直连外网，应用通过企业代理访问 Google；首次登录要能打开 Google 登录页；
- 更新检查会报 `ERR_TUNNEL_CONNECTION_FAILED`，属于更新域名被代理拦截，不影响模型使用；
- Antigravity 是 Google 的闭源桌面应用，账号/数据按 Google 条款处理；不要用共享账号，使用本人公司/个人 Google 账号；
- 只安装 IDE；暂未安装 Antigravity CLI/扩展。

## 新增主机

```bash
sudo ln -sfn /eda/apps/antigravity/bin/antigravity /usr/local/bin/antigravity
```

## Antigravity CLI（命令行版）

| 项 | 值 |
|---|---|
| 版本 | `1.5.27`（官方 linux-x64） |
| 共享路径 | `/eda/apps/antigravity/cli/antigravity` |
| 启动命令 | `agy`（131-134 已建 `/usr/local/bin/agy`，同时提供 `antigravity-cli`） |
| 登录 | 首次运行 `agy`，选择 `1. Google OAuth`，按提示用 Google 账号登录（使用 Gemini 订阅额度） |
| 用户数据 | CLI 自己的配置目录（每用户独立，如 `~/.antigravity`/`~/.config`） |

### 使用

```bash
agy                         # 交互式 TUI（首次在此登录）
agy -p "只回复：ok"          # 非交互单轮
agy models                  # 查看可用模型
agy usage                   # 查看账号额度
agy --help                  # 全部参数
```

- 首次登录必须能访问 Google 登录/API（经企业代理）；终端会显示 `Select login method`，选 Google OAuth 后按提示完成；
- 登录后即可用 `agy -p ...` 在脚本/命令行里非交互调用；
- 常用参数：`--model`、`--effort`、`--sandbox`、`--dangerously-skip-permissions`、`--add-dir`；
- CLI 会自动检查更新，但共享安装目录为 root 只读（NFS ro），更新会失败；需要升级时由管理员替换 `/eda/apps/antigravity/cli/antigravity`；
- CLI 与 IDE 使用各自的登录状态与用户数据，互不影响。
