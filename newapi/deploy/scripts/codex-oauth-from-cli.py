#!/usr/bin/env python3
"""把 Codex CLI 的 ~/.codex/auth.json 转成 New API「ChatGPT Subscription (Codex)」
渠道需要的密钥 JSON（可直接粘贴到渠道的「API 密钥」输入框）。

用法：
    python3 codex-oauth-from-cli.py [--file ~/.codex/auth.json] [--pretty]

前置：
    本机已执行 `codex login` 并选择「Sign in with ChatGPT」（OAuth 模式），
    auth.json 里应有 tokens.access_token / tokens.refresh_token / tokens.account_id。
    如果 auth.json 是 API Key 模式（只有 OPENAI_API_KEY），本脚本会提示先登录。
"""
import argparse
import base64
import datetime
import json
import os
import sys


def jwt_exp(token: str):
    """从 JWT 里取 exp（秒）。不是 JWT 或解析失败返回 None。"""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload))
        exp = data.get("exp")
        return int(exp) if exp else None
    except Exception:
        return None


def iso(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=os.path.expanduser("~/.codex/auth.json"))
    ap.add_argument("--pretty", action="store_true", help="格式化输出（默认单行，方便粘贴）")
    args = ap.parse_args()

    try:
        with open(args.file, encoding="utf-8") as f:
            src = json.load(f)
    except FileNotFoundError:
        sys.exit(f"找不到 {args.file}，请先运行 codex login")
    except json.JSONDecodeError as e:
        sys.exit(f"{args.file} 不是合法 JSON：{e}")

    tokens = src.get("tokens") or {}
    access = (tokens.get("access_token") or "").strip()
    refresh = (tokens.get("refresh_token") or "").strip()
    account = (tokens.get("account_id") or "").strip()
    id_token = (tokens.get("id_token") or "").strip()

    if not access or not refresh:
        mode = src.get("auth_mode", "unknown")
        sys.exit(
            f"{args.file} 里没有 OAuth tokens（auth_mode={mode}）。\n"
            "请先执行：codex login  → 选择 Sign in with ChatGPT，完成后再运行本脚本。"
        )

    exp = jwt_exp(access)
    now = datetime.datetime.now(datetime.timezone.utc)
    out = {
        "id_token": id_token,
        "access_token": access,
        "refresh_token": refresh,
        "account_id": account,
        "last_refresh": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "type": "codex",
    }
    if exp:
        out["expired"] = iso(exp)
    # 邮箱不是必填，能从 id_token 里取到就带上
    try:
        payload = id_token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        email = json.loads(base64.urlsafe_b64decode(payload)).get("email")
        if email:
            out["email"] = email
    except Exception:
        pass

    indent = 2 if args.pretty else None
    print(json.dumps(out, ensure_ascii=False, indent=indent))
    print(
        f"\n[信息] access_token 到期：{out.get('expired', '未知')}；"
        f"account_id：{account or '（空）'}\n"
        "[提醒] refresh_token 每次刷新都会轮换：网关接管后不要再用同一账号在本机 Codex CLI 登录，"
        "否则两边会互相把对方的 refresh_token 刷失效。",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
