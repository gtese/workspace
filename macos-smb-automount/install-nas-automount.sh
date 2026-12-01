#!/bin/sh
# install-nas-automount.sh —— NAS 共享自动挂载（AD 用户免密）
# 用法：
#   sudo sh install-nas-automount.sh              安装（当前用户立即生效，其他用户下次登录生效）
#   sudo sh install-nas-automount.sh --uninstall  卸载
#
# 前提：Mac 已绑定 AD 且 Kerberos SSO 可用（klist 有 krbtgt 票据），NAS 已加入 AD/启用 Kerberos。
# 安装内容：/usr/local/bin/nas-automount.sh + /Library/LaunchAgents/com.company.nas.automount.plist
set -eu

AGENT_ID="com.company.nas.automount"
WORKER="/usr/local/bin/nas-automount.sh"
PLIST="/Library/LaunchAgents/${AGENT_ID}.plist"
TARGET_USER=${SUDO_USER:-$(id -un)}
TARGET_UID=$(id -u "$TARGET_USER")

[ "$(id -u)" -eq 0 ] || { echo "请用 sudo 运行：sudo sh $0"; exit 1; }

if [ "${1:-}" = "--uninstall" ]; then
	launchctl bootout "gui/${TARGET_UID}/${AGENT_ID}" 2>/dev/null || true
	rm -f "$PLIST" "$WORKER"
	echo "已卸载。已挂载的卷不会自动断开，可手动执行：umount \"/Volumes/data_usershome\""
	exit 0
fi

mkdir -p /usr/local/bin /Library/LaunchAgents

cat > "$WORKER" <<'WORKER_EOF'
#!/bin/sh
# nas-automount.sh —— 以当前登录用户身份挂载 NAS 共享，并把本人目录链接到 ~/nasdisk
# 由 LaunchAgent com.company.nas.automount 在登录时调用，也可手动执行。
SHARE="smb://172.16.20.14/data_usershome"
NAME="data_usershome"
[ "$(id -u)" -eq 0 ] && { echo "请以当前登录用户身份运行（不要加 sudo）" >&2; exit 2; }
LOG="$HOME/Library/Logs/nas-automount.log"
mkdir -p "$(dirname "$LOG")" 2>/dev/null
log() { printf '%s %s\n' "$(date '+%F %T')" "$*" >>"$LOG" 2>/dev/null; }

# 已挂载的话返回挂载点；同名卷可能带 -1 之类的后缀
mount_point() {
	mount | awk -v n="$NAME" '
		index($0, "(smbfs") {
			for (i = 1; i < NF; i++)
				if ($i == "on" && $(i + 1) ~ ("/" n "(-[0-9]+)?$")) { print $(i + 1); exit }
		}'
}

MNT=$(mount_point)
if [ -z "$MNT" ]; then
	log "挂载 $SHARE"
	osascript -e "mount volume \"$SHARE\"" >/dev/null 2>&1 || log "mount volume 失败（无票据或需要交互）"
	MNT=$(mount_point)
fi
if [ -z "$MNT" ] || [ ! -d "$MNT" ]; then
	log "未挂载到 /Volumes/$NAME，退出"
	exit 1
fi

# 共享内的目录名 = AD 的 sAMAccountName，取自 Kerberos principal，而不是本地用户名
smb_user() {
	u=$(klist 2>/dev/null | awk '/^Default principal/ {print $3; exit}' | cut -d'@' -f1)
	if [ -z "$u" ]; then
		u=$(dscl . -read "/Users/$USER" RecordName 2>/dev/null | awk '$1 == "RecordName:" {print $2; exit}')
	fi
	[ -n "$u" ] || u=$USER
	printf '%s' "$u"
}

U=$(smb_user)
D=""
for d in "$MNT"/*; do
	[ -d "$d" ] || continue
	b=${d##*/}
	if [ "$(printf %s "$b" | tr '[:upper:]' '[:lower:]')" = "$(printf %s "$U" | tr '[:upper:]' '[:lower:]')" ]; then
		D=$d
		break
	fi
done
if [ -z "$D" ]; then
	D="$MNT/$U"
	log "共享内没有与 $U 匹配的目录，链接目标预置为 $D"
fi

if ln -sfn "$D" "$HOME/nasdisk" 2>/dev/null; then
	log "OK $D -> $HOME/nasdisk"
else
	log "创建软链失败：$HOME/nasdisk"
	exit 1
fi
WORKER_EOF

chmod 755 "$WORKER"

cat > "$PLIST" <<PLIST_EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key>
	<string>${AGENT_ID}</string>
	<key>ProgramArguments</key>
	<array>
		<string>${WORKER}</string>
	</array>
	<key>LimitLoadToSessionType</key>
	<string>Aqua</string>
	<key>RunAtLoad</key>
	<true/>
	<key>StartInterval</key>
	<integer>300</integer>
	<key>ThrottleInterval</key>
	<integer>60</integer>
</dict>
</plist>
PLIST_EOF

chmod 644 "$PLIST"
plutil -lint "$PLIST"

launchctl bootout "gui/${TARGET_UID}/${AGENT_ID}" 2>/dev/null || true
launchctl bootstrap "gui/${TARGET_UID}" "$PLIST"
i=0
while [ "$i" -lt 15 ] && ! mount | grep -q " on /Volumes/data_usershome (smbfs"; do
	sleep 1
	i=$((i + 1))
done

echo "安装完成。"
echo "  挂载点：/Volumes/data_usershome"
echo "  命令行：cd ~/nasdisk   或   cd /Volumes/data_usershome/<你的AD用户名>"
echo "  日志：  ~/Library/Logs/nas-automount.log"
echo "  卸载：  sudo sh $0 --uninstall"
if mount | grep -q " on /Volumes/data_usershome (smbfs"; then
	echo "  状态：  已挂载"
else
	echo "  状态：  当前会话未挂载（确认用 AD 账号图形登录，且 klist 有 krbtgt 票据）"
fi
