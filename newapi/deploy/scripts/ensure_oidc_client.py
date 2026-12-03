#!/usr/bin/env python3
"""
在 Keycloak（sso.tri.local，realm tri）幂等创建 New API 的 OIDC client。

凭据来源（优先级）：
  1) 环境变量 KC_ADMIN_USER / KC_ADMIN_PASSWORD（KC_URL / KC_REALM 可选）
  2) ~/.mm/keycloak 中的 KC_URL / KC_REALM / KC_ADMIN_USER / KC_ADMIN_PASSWORD

用法：
  ./ensure_oidc_client.py [--out-file /opt/tri-newapi/oidc-client.secret]

只读取 client secret 并写入 600 文件，不在终端回显密钥。
"""
import argparse
import json
import os
import pathlib
import ssl
import sys
import urllib.parse
import urllib.request

DEFAULTS = {
    "KC_URL": "https://sso.tri.local",
    "KC_REALM": "tri",
    "CLIENT_ID": "newapi",
    "REDIRECT_URI": "https://api.tri.local/oauth/oidc",
    "WEB_ORIGIN": "https://api.tri.local",
}


def load_env():
    env = dict(DEFAULTS)
    mm = pathlib.Path.home() / ".mm" / "keycloak"
    if mm.exists():
        for line in mm.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("KC_URL", "KC_REALM", "KC_ADMIN_USER", "KC_ADMIN_PASSWORD", "CLIENT_ID"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    missing = [k for k in ("KC_ADMIN_USER", "KC_ADMIN_PASSWORD") if not env.get(k)]
    if missing:
        sys.exit(f"缺少 {', '.join(missing)}：请写 ~/.mm/keycloak 或设置环境变量")
    return env


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-file", default="/opt/tri-newapi/oidc-client.secret")
    args = ap.parse_args()

    env = load_env()
    ctx = ssl.create_default_context()
    base = env["KC_URL"].rstrip("/")
    realm = env["KC_REALM"]

    def http(method, path, token=None, data=None):
        url = base + path
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", "Bearer " + token)
        with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)

    st, tok = http(
        "POST",
        "/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": env["KC_ADMIN_USER"],
            "password": env["KC_ADMIN_PASSWORD"],
        },
    )
    if st != 200:
        sys.exit(f"Keycloak 管理员登录失败：{st}")
    token = tok["access_token"]

    cid = env["CLIENT_ID"]
    st, existing = http("GET", f"/admin/realms/{realm}/clients?clientId={urllib.parse.quote(cid)}", token=token)
    spec = {
        "clientId": cid,
        "name": "New API 内部 AI 网关",
        "enabled": True,
        "protocol": "openid-connect",
        "publicClient": False,
        "standardFlowEnabled": True,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "serviceAccountsEnabled": False,
        "redirectUris": [env["REDIRECT_URI"]],
        "webOrigins": [env["WEB_ORIGIN"]],
        "attributes": {"pkce.code.challenge.method": "S256"},
    }
    if not existing:
        st, _ = http("POST", f"/admin/realms/{realm}/clients", token=token, data=spec)
        if st not in (201, 204):
            sys.exit(f"创建 client 失败：{st}")
        st, existing = http("GET", f"/admin/realms/{realm}/clients?clientId={urllib.parse.quote(cid)}", token=token)
        print(f"已创建 client {cid}")
    else:
        uuid = existing[0]["id"]
        st, _ = http("PUT", f"/admin/realms/{realm}/clients/{uuid}", token=token, data={**existing[0], **spec})
        if st not in (204, 200):
            sys.exit(f"更新 client 失败：{st}")
        print(f"已更新 client {cid}（幂等）")

    st, secret = http("GET", f"/admin/realms/{realm}/clients/{existing[0]['id']}/client-secret", token=token)
    if st != 200 or not secret.get("value"):
        sys.exit(f"读取 client secret 失败：{st}")
    out = pathlib.Path(args.out_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(secret["value"] + "\n", encoding="utf-8")
    out.chmod(0o600)
    print(f"client={cid} 回调={env['REDIRECT_URI']}")
    print(f"secret 已写入 {out}（600，请勿回显/入库）")
    print("下一步：控制台 → 系统设置 → 身份验证 → OIDC 填入 client 与 secret")


if __name__ == "__main__":
    main()
