# macos-smb-automount

macOS 客户端登录后自动挂载 `smb://172.16.20.14/data_usershome`，AD 用户凭 Kerberos 票据免密访问，并把本人子目录链接到 `~/nasdisk`。

## 前提

1. Mac 已绑定 AD 且启用 Kerberos SSO：`klist` 能看到 `krbtgt/...` 票据。
2. NAS 已加入 AD 并启用 Kerberos：`smbutil view //172.16.20.14` 不弹密码就能列共享。
3. 用户用 AD 账号**图形登录**（LaunchAgent 只在图形会话里运行）。

## 安装（每台机器一次）

```bash
sudo sh install-nas-automount.sh
```

安装内容：`/usr/local/bin/nas-automount.sh` + `/Library/LaunchAgents/com.company.nas.automount.plist`。
当前用户立即生效，其他用户下次登录生效；之后每 5 分钟检查一次，掉线自动重挂。

## 使用

```bash
cd ~/nasdisk                                # 本人目录
cd /Volumes/data_usershome/<AD用户名>        # 或直接走挂载点
```

## 验证

```bash
klist | head -3
mount | grep data_usershome
ls ~/nasdisk
cat ~/Library/Logs/nas-automount.log
```

## 卸载

```bash
sudo sh install-nas-automount.sh --uninstall
umount "/Volumes/data_usershome"    # 可选：立即断开
```

## 常见问题

| 现象 | 原因 |
| --- | --- |
| 首次挂载弹密码框 | NAS 未启用 Kerberos/AD 集成，或本机未绑定 AD；临时可在弹框勾选“在钥匙串中记住” |
| 登录后没挂载 | 该会话没拿到票据：`klist` 检查，重新登录或 `kinit`；纯 SSH 会话不触发 LaunchAgent |
| 挂载点是 `data_usershome-1` | 已有一个同名卷挂着，脚本会自动识别该后缀并链接正确路径 |
| 访问报权限错误 | 票据过期或 NAS 端 ACL 未放行，`klist` 后重新登录 |
| 断网后 `ls ~/nasdisk` 卡住/超时 | 旧挂载点已失效：`umount -f "/Volumes/data_usershome"`（或 `diskutil unmount force`），下一轮 5 分钟后会自动重挂 |

脚本不保存任何密码：认证全部依赖 Kerberos 票据或用户自己的钥匙串。
