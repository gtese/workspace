#!/usr/bin/env python3
"""把 Keycloak(AD) 群组成员同步成 New API 用户分组。

配置文件（默认 /opt/tri-newapi/ad-group-sync.json）：
{
  "mappings": [
    {"ad_group": "Group_AgenticFlow", "gateway_group": "vip"}
  ]
}

规则：
  - AD 组成员 → 网关用户分组设为 gateway_group；
  - 网关里还没有该用户时自动建号（绑定 Keycloak sub，后续 OIDC 登录直接认领）；
  - 之前同步过、后来移出 AD 组的用户 → 若其网关分组仍等于目标分组，降回 default；
  - 状态文件记录每个 AD 组上次同步到的成员（默认 /opt/tri-newapi/ad-group-sync-state.json）。
  - 管理员账号（role>=10）的 role 不动，只动 group。

用法（在 122 上以 root 运行）：
    ad-sync-group.py --dry-run                       # 只看会改什么
    ad-sync-group.py                                 # 按配置文件同步
    ad-sync-group.py --ad-group Group_X --gateway-group vip   # 临时单条同步（不写配置）
    ad-sync-group.py --no-create                     # 不给未注册用户建号
"""
import argparse
import json
import os
import pathlib
import ssl
import subprocess
import sys
import time
import urllib.parse
import urllib.request

DEFAULTS = {"KC_URL": "https://sso.tri.local", "KC_REALM": "tri"}
CONFIG_DEFAULT = "/opt/tri-newapi/ad-group-sync.json"
STATE_DEFAULT = "/opt/tri-newapi/ad-group-sync-state.json"
CA_CANDIDATES = [
    "/opt/tri-newapi/certs/tri.local_ca.crt",
    str(pathlib.Path.home() / ".mm" / "tri-ca.crt"),
    "certs/tri.local_ca.crt",
]


def log(*a):
    print(time.strftime("[%Y-%m-%d %H:%M:%S]"), *a)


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


def psql(sql):
    p = subprocess.run(
        ["podman", "exec", "-i", "tri-newapi-db", "psql", "-tA", "-F", "|",
         "-v", "ON_ERROR_STOP=1", "-U", "newapi", "-d", "newapi", "-f", "-"],
        input=sql, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError("psql 失败: " + p.stderr.strip()[:400])
    return [line for line in p.stdout.splitlines() if line.strip()]


def q(s):
    """SQL 字面量转义（单引号）。"""
    return "'" + str(s).replace("'", "''") + "'"


class KC:
    def __init__(self, env):
        self.base = env["KC_URL"].rstrip("/")
        self.realm = env["KC_REALM"]
        self.ctx = make_ctx()
        data = urllib.parse.urlencode({
            "grant_type": "password", "client_id": "admin-cli",
            "username": env["KC_ADMIN_USER"], "password": env["KC_ADMIN_PASSWORD"],
        }).encode()
        req = urllib.request.Request(
            f"{self.base}/realms/master/protocol/openid-connect/token", data=data, method="POST")
        with urllib.request.urlopen(req, timeout=20, context=self.ctx) as r:
            self.token = json.loads(r.read())["access_token"]

    def get(self, path):
        req = urllib.request.Request(f"{self.base}{path}")
        req.add_header("Authorization", "Bearer " + self.token)
        req.add_header("Accept", "application/json")
        with urllib.request.urlopen(req, timeout=30, context=self.ctx) as r:
            raw = r.read()
            return json.loads(raw) if raw else None

    def groups(self):
        out = []
        queue = [None]
        while queue:
            pid = queue.pop(0)
            qs = f"?parent={urllib.parse.quote(pid)}" if pid else ""
            for g in self.get(f"/admin/realms/{self.realm}/groups{qs}") or []:
                out.append((g["name"], g["id"]))
                for sub in g.get("subGroups") or []:
                    queue.append(sub["id"])
        return out

    def group_members(self, gid, limit=5000):
        return self.get(f"/admin/realms/{self.realm}/groups/{gid}/members?max={limit}") or []


def gateway_users():
    """返回 {(id): row}，按 oidc_id / username / email 建索引。"""
    rows = psql("select id||'|'||username||'|'||coalesce(email,'')||'|'||coalesce(oidc_id,'')||'|'||"
                "coalesce(\"group\",'')||'|'||role from users where deleted_at is null;")
    out = []
    for line in rows:
        p = line.split("|")
        if len(p) >= 6:
            out.append({"id": p[0], "username": p[1], "email": p[2], "oidc_id": p[3],
                        "group": p[4], "role": p[5]})
    return out


def find_user(gw, kc_user):
    for u in gw:
        if u["oidc_id"] and u["oidc_id"] == kc_user["id"]:
            return u
    name = (kc_user.get("username") or "").lower()
    email = (kc_user.get("email") or "").lower()
    for u in gw:
        if u["username"].lower() == name:
            return u
    for u in gw:
        if email and u["email"].lower() == email:
            return u
    return None


def new_user_quota():
    try:
        rows = psql("select value from options where key='QuotaForNewUser';")
        if rows:
            return int(rows[0])
    except Exception:
        pass
    return 9000000000000


def create_user(kc_user, target_group):
    """按 OIDC 首次登录的形态建号（空密码、绑定 Keycloak sub）。"""
    name = kc_user.get("username") or ""
    email = kc_user.get("email") or ""
    q_quota = new_user_quota()
    sql = (
        "insert into users (username,password,display_name,role,status,email,oidc_id,quota,used_quota,"
        "\"group\",created_at,auth_version) values ("
        f"{q(name)},'',{q(name)},1,1,{q(email)},{q(kc_user['id'])},{q_quota},0,{q(target_group)},"
        f"extract(epoch from now())::bigint,1);"
    )
    psql(sql)


def main():
    ap = argparse.ArgumentParser(description="同步 Keycloak(AD) 群组成员到 New API 用户分组")
    ap.add_argument("--config", default=CONFIG_DEFAULT)
    ap.add_argument("--state", default=STATE_DEFAULT)
    ap.add_argument("--ad-group")
    ap.add_argument("--gateway-group")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-create", action="store_true", help="不为未注册用户建号")
    args = ap.parse_args()

    if args.ad_group or args.gateway_group:
        if not (args.ad_group and args.gateway_group):
            sys.exit("--ad-group 与 --gateway-group 需同时提供")
        mappings = [{"ad_group": args.ad_group, "gateway_group": args.gateway_group}]
    else:
        cfg_path = pathlib.Path(args.config)
        if not cfg_path.exists():
            log(f"配置文件不存在：{cfg_path}（无可同步内容）")
            return
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception as e:
            sys.exit(f"配置文件解析失败：{e}")
        mappings = cfg.get("mappings") or []
        if not mappings:
            log("没有配置映射，跳过")
            return

    env = load_env()
    kc = KC(env)
    groups = dict(kc.groups())

    state = {}
    sp = pathlib.Path(args.state)
    if sp.exists():
        try:
            state = json.loads(sp.read_text(encoding="utf-8"))
        except Exception:
            state = {}

    gw = gateway_users()
    changed = 0
    for m in mappings:
        ad_group = m["ad_group"]
        target_group = m["gateway_group"]
        if ad_group not in groups:
            log(f"跳过：AD 中找不到组 {ad_group}")
            continue
        members = kc.group_members(groups[ad_group])
        current_names = set()
        names = []
        for ku in members:
            uname = ku.get("username") or ""
            current_names.add(uname.lower())
            gu = find_user(gw, ku)
            if gu is None:
                if args.no_create:
                    log(f"  [跳过] {uname} 未在网关注册（--no-create）")
                    continue
                if not args.dry_run:
                    create_user(ku, target_group)
                    log(f"  [新建] {uname} → {target_group}")
                else:
                    log(f"  [将新建] {uname} → {target_group}")
                changed += 1
                names.append(uname)
                gw = gateway_users() if not args.dry_run else gw
                continue
            names.append(gu["username"])
            if gu["group"] != target_group:
                if args.dry_run:
                    log(f"  [将改] {gu['username']}: {gu['group']} → {target_group}")
                else:
                    psql(f"update users set \"group\"={q(target_group)} where id={q(gu['id'])};")
                    log(f"  [改] {gu['username']}: {gu['group']} → {target_group}")
                changed += 1

        # 移出 AD 组的旧成员：若当前仍是目标组，降回 default
        prev = state.get(ad_group) or []
        for old in prev:
            if old.lower() in current_names:
                continue
            gu = next((u for u in gw if u["username"].lower() == old.lower()), None)
            if gu and gu["group"] == target_group:
                if args.dry_run:
                    log(f"  [将降级] {gu['username']}: {target_group} → default（已不在 {ad_group}）")
                else:
                    psql(f"update users set \"group\"='default' where id={q(gu['id'])};")
                    log(f"  [降级] {gu['username']}: {target_group} → default（已不在 {ad_group}）")
                changed += 1
        state[ad_group] = names

    if not args.dry_run and mappings:
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps(state, ensure_ascii=False, indent=3), encoding="utf-8")
    log(f"完成：{len(mappings)} 条映射，变更 {changed} 处" + ("（dry-run，未落库）" if args.dry_run else ""))


if __name__ == "__main__":
    main()
