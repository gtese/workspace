#!/usr/bin/env python3
"""检索 AD（经 Keycloak 联合同步）的用户与群组，并可对照网关用户分组。

AD 本身不直接开放 LDAP 给本机；Keycloak（sso.tri.local, realm tri）已把 AD 用户和
AD 组同步进来，本脚本通过 Keycloak 管理 API 读取，只读、不改动任何数据。

用法（在 122 上运行，或在装了相同凭据的机器上运行）：
    ad-users.py --search linyi          # 按用户名/邮箱模糊搜索 AD 用户
    ad-users.py --user linyiyao         # 查看某人的 AD 组 + 网关分组
    ad-users.py --groups                # 列出 AD 组（加 --count 显示成员数）
    ad-users.py --groups Agentic        # 按关键字过滤 AD 组
    ad-users.py --members Group_VIP     # 列出某 AD 组成员及其网关分组

凭据来源（优先级）：
    1) 环境变量 KC_ADMIN_USER / KC_ADMIN_PASSWORD（KC_URL / KC_REALM 可选）
    2) ~/.mm/keycloak 或 /root/.mm/keycloak 中的 KC_* 键
"""
import argparse
import json
import os
import pathlib
import ssl
import subprocess
import sys
import urllib.parse
import urllib.request

DEFAULTS = {"KC_URL": "https://sso.tri.local", "KC_REALM": "tri"}
CA_CANDIDATES = [
    "/opt/tri-newapi/certs/tri.local_ca.crt",
    str(pathlib.Path.home() / ".mm" / "tri-ca.crt"),
    "certs/tri.local_ca.crt",
]


def load_env():
    env = dict(DEFAULTS)
    for p in (pathlib.Path.home() / ".mm" / "keycloak", pathlib.Path("/root/.mm/keycloak")):
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                val = v.strip().strip('"').strip("'")
                if val:  # 空值保留默认（KC_REALM 默认 tri）
                    env[k.strip()] = val
    for k in ("KC_URL", "KC_REALM", "KC_ADMIN_USER", "KC_ADMIN_PASSWORD"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    missing = [k for k in ("KC_ADMIN_USER", "KC_ADMIN_PASSWORD") if not env.get(k)]
    if missing:
        sys.exit(f"缺少 {', '.join(missing)}：请写 ~/.mm/keycloak 或设置环境变量")
    return env


def make_ctx():
    for cand in CA_CANDIDATES:
        if cand and pathlib.Path(cand).is_file():
            return ssl.create_default_context(cafile=cand)
    return ssl.create_default_context()


class KC:
    def __init__(self, env):
        self.base = env["KC_URL"].rstrip("/")
        self.realm = env["KC_REALM"]
        self.ctx = make_ctx()
        self.token = self._login(env)

    def _login(self, env):
        data = urllib.parse.urlencode({
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": env["KC_ADMIN_USER"],
            "password": env["KC_ADMIN_PASSWORD"],
        }).encode()
        req = urllib.request.Request(
            f"{self.base}/realms/master/protocol/openid-connect/token", data=data, method="POST")
        with urllib.request.urlopen(req, timeout=20, context=self.ctx) as r:
            return json.loads(r.read())["access_token"]

    def get(self, path):
        req = urllib.request.Request(f"{self.base}{path}")
        req.add_header("Authorization", "Bearer " + self.token)
        req.add_header("Accept", "application/json")
        with urllib.request.urlopen(req, timeout=25, context=self.ctx) as r:
            raw = r.read()
            return json.loads(raw) if raw else None

    def groups(self, parent=None):
        """递归取全量 AD 组：[(name, id, path)]"""
        out = []
        queue = [(parent, "")]
        while queue:
            pid, prefix = queue.pop(0)
            q = f"/admin/realms/{self.realm}/groups" + (f"?parent={urllib.parse.quote(pid)}" if pid else "")
            for g in self.get(q) or []:
                path = f"{prefix}{g['name']}"
                out.append((g["name"], g["id"], path))
                for sub in g.get("subGroups") or []:
                    queue.append((sub["id"], path + "/"))
        return out

    def users(self, **params):
        q = urllib.parse.urlencode({**params, "max": params.get("max", 50)})
        return self.get(f"/admin/realms/{self.realm}/users?{q}") or []

    def user_groups(self, uid):
        return self.get(f"/admin/realms/{self.realm}/users/{uid}/groups") or []

    def group_members(self, gid, limit=2000):
        return self.get(f"/admin/realms/{self.realm}/groups/{gid}/members?max={limit}") or []


def gateway_map():
    """网关用户 -> (group, role)，读不到（无 podman）时返回 None。"""
    sql = "select username||'|'||coalesce(\"group\",'')||'|'||role from users where deleted_at is null;"
    try:
        p = subprocess.run(
            ["podman", "exec", "-i", "tri-newapi-db", "psql", "-tA", "-F", "|",
             "-U", "newapi", "-d", "newapi", "-f", "-"],
            input=sql, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=20)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    out = {}
    for line in p.stdout.splitlines():
        parts = line.split("|")
        if len(parts) >= 3:
            out[parts[0].lower()] = (parts[1], parts[2])
    return out


def fmt_user(u, gw):
    name = u.get("username", "")
    email = u.get("email", "") or "-"
    g = "-"
    if gw is not None:
        info = gw.get(name.lower())
        g = info[0] if info else "（未注册）"
    return f"{name:18} {email:32} 网关分组: {g}"


def main():
    ap = argparse.ArgumentParser(description="检索 AD 用户/群组（经 Keycloak 只读）")
    ap.add_argument("--search", help="按用户名/邮箱模糊搜索 AD 用户")
    ap.add_argument("--user", help="查看指定 AD 用户详情")
    ap.add_argument("--groups", nargs="?", const="", help="列出 AD 组，可带关键字过滤")
    ap.add_argument("--members", help="列出指定 AD 组成员")
    ap.add_argument("--count", action="store_true", help="--groups 时显示成员数")
    ap.add_argument("--limit", type=int, default=50)
    args = ap.parse_args()

    if not any([args.search, args.user, args.groups is not None, args.members]):
        ap.print_help()
        return

    env = load_env()
    kc = KC(env)
    gw = gateway_map()
    if gw is None:
        print("提示：未读到网关数据库（仅显示 AD 信息）\n")

    if args.search:
        print(f"搜索 '{args.search}'：")
        for u in kc.users(search=args.search, max=args.limit):
            print("  " + fmt_user(u, gw))
        return

    if args.user:
        us = kc.users(username=args.user, exact="true", max=5)
        if not us:
            sys.exit(f"AD 中找不到用户 {args.user}")
        u = us[0]
        print(f"用户：{u.get('username')}  id={u.get('id')}  email={u.get('email', '-')}")
        if gw is not None:
            info = gw.get((u.get("username") or "").lower())
            print("网关：" + (f"分组={info[0]} role={info[1]}" if info else "尚未在网关注册（首次登录 OIDC 自动建号）"))
        print("AD 组：")
        for g in kc.user_groups(u["id"]):
            print("  - " + g["name"])
        return

    if args.groups is not None:
        kw = (args.groups or "").lower()
        rows = [g for g in kc.groups() if kw in g[0].lower()]
        for name, gid, path in sorted(rows, key=lambda x: x[0].lower()):
            if args.count:
                n = len(kc.group_members(gid, limit=5000))
                print(f"{name:34} 成员 {n:>4}")
            else:
                print(name)
        return

    if args.members:
        target = args.members
        found = [g for g in kc.groups() if g[0] == target or g[2] == target]
        if not found:
            cand = [g[0] for g in kc.groups() if target.lower() in g[0].lower()]
            sys.exit(f"找不到 AD 组 {target}；候选：{', '.join(cand[:10]) or '无'}")
        name, gid, _ = found[0]
        members = kc.group_members(gid)
        print(f"AD 组 {name}（{len(members)} 人）：")
        for u in members:
            print("  " + fmt_user(u, gw))


if __name__ == "__main__":
    main()
