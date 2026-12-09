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
