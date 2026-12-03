#!/usr/bin/env python3
"""
启用/禁用 New API 的 Keycloak OIDC 登录（幂等）。

前置：
  1) Keycloak 已建 client（deploy/scripts/ensure_oidc_client.py 或手工），
     回调 https://api.tri.local/oauth/oidc；
  2) client secret 已保存为 600 文件（默认 /opt/tri-newapi/oidc-client.secret）。

凭据来源：
  - root 口令：环境变量 NEWAPI_ROOT_PASSWORD，或 ~/.mm/newapi 的 NEWAPI_ROOT_PASSWORD
  - CA：默认 /etc/pki/tls/certs/tri.local_ca.crt（不存在则用系统信任库）

用法：
  ./enable_oidc.py --dry-run          # 只打印将写入的配置
  ./enable_oidc.py                    # 写入并启用
  ./enable_oidc.py --disable          # 关闭 OIDC（root 口令仍可登录）
"""
import argparse
import json
import os
import pathlib
import ssl
import sys
import urllib.request

DEFAULT_URL = "https://api.tri.local"
DEFAULT_WELL_KNOWN = "https://sso.tri.local/realms/tri/.well-known/openid-configuration"
DEFAULT_CLIENT_ID = "newapi"
DEFAULT_CA = "/etc/pki/tls/certs/tri.local_ca.crt"
DEFAULT_SECRET_FILE = "/opt/tri-newapi/oidc-client.secret"


def load_root_password():
    pw = os.environ.get("NEWAPI_ROOT_PASSWORD")
    if pw:
        return pw
    mm = pathlib.Path.home() / ".mm" / "newapi"
    if mm.exists():
        for line in mm.read_text(encoding="utf-8").splitlines():
            if line.startswith("NEWAPI_ROOT_PASSWORD="):
                return line.split("=", 1)[1].strip()
    sys.exit("缺少 root 口令：设置 NEWAPI_ROOT_PASSWORD 或写入 ~/.mm/newapi")


def ssl_context(ca_path):
    if ca_path and pathlib.Path(ca_path).exists():
        return ssl.create_default_context(cafile=ca_path)
    return ssl.create_default_context()


def http(ctx, method, url, token=None, data=None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
        raw = r.read()
        return r.status, (json.loads(raw) if raw else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--well-known", default=DEFAULT_WELL_KNOWN)
    ap.add_argument("--client-id", default=DEFAULT_CLIENT_ID)
    ap.add_argument("--client-secret-file", default=DEFAULT_SECRET_FILE)
    ap.add_argument("--ca", default=DEFAULT_CA)
    ap.add_argument("--display-name", default="统一身份")
    ap.add_argument("--disable", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    ctx = ssl_context(args.ca)
    base = args.url.rstrip("/")

    st, login = http(ctx, "POST", base + "/api/user/login",
                     data={"username": "root", "password": load_root_password()})
    if st != 200 or not login.get("success"):
        sys.exit(f"root 登录失败：{login.get('message') if isinstance(login, dict) else st}")
    token = login["data"]["access_token"]

    def set_option(key, value):
        st, resp = http(ctx, "PUT", base + "/api/option/", token=token,
                        data={"key": key, "value": value})
        ok = isinstance(resp, dict) and resp.get("success")
        print(f"  {'✓' if ok else '✗'} {key} = {'<hidden>' if 'secret' in key else value}")
        if not ok:
            sys.exit(f"写入 {key} 失败：{resp}")

    if args.disable:
        print("关闭 OIDC")
        set_option("oidc.enabled", False)
        print("完成：OIDC 已关闭，root 口令登录不受影响")
        return

    secret_file = pathlib.Path(args.client_secret_file)
    if not secret_file.exists():
        sys.exit(f"缺少 client secret 文件：{secret_file}")
    secret = secret_file.read_text(encoding="utf-8").strip()
    if not secret:
        sys.exit(f"client secret 文件为空：{secret_file}")

    st, wk = http(ctx, "GET", args.well_known)
    if st != 200:
        sys.exit(f"获取 well-known 失败：{st}")
    for k in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint"):
        if not wk.get(k):
            sys.exit(f"well-known 缺少 {k}")

    plan = [
        ("oidc.client_id", args.client_id),
        ("oidc.client_secret", secret),
        ("oidc.display_name", args.display_name),
        ("oidc.well_known", args.well_known),
        ("oidc.authorization_endpoint", wk["authorization_endpoint"]),
        ("oidc.token_endpoint", wk["token_endpoint"]),
        ("oidc.user_info_endpoint", wk["userinfo_endpoint"]),
        ("oidc.enabled", True),
    ]
    if args.dry_run:
        print("dry-run，将写入：")
        for k, v in plan:
            print(f"  {k} = {'<hidden>' if 'secret' in k else v}")
        return

    print("启用 OIDC")
    for k, v in plan:
        set_option(k, v)
    print("完成：刷新 https://api.tri.local 登录页应出现“统一身份”按钮")


if __name__ == "__main__":
    main()
