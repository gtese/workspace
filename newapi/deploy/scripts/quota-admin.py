#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按类别管理 New API 用户的国内 / 海外令牌额度。

背景：New API 只有“用户总钱包”和“令牌额度”，没有按模型类别的钱包。
本方案给每个用户固定两类额度令牌：
  - 国内额度（Group-CN，默认 ¥1000/月，每月 1 日重置）
  - 海外额度（Group-OS，由管理员逐人设置，不自动重置）
DeepSeek 模型单价为 0，走 default / Group-CN / Group-OS 分组均不扣额度。

用法（在 172.16.50.122 上以 root 运行）：
  ./quota-admin.py list [username]
  ./quota-admin.py set <username> domestic|overseas <元>
  ./quota-admin.py reset-domestic
"""
import argparse
import subprocess
import sys

PSQL = ["podman", "exec", "-i", "tri-newapi-db", "psql",
        "-tA", "-F", "|", "-U", "newapi", "-d", "newapi",
        "-v", "ON_ERROR_STOP=1", "-f", "-"]

QUOTA_PER_USD = 500000.0
CNY_PER_USD = 7.2
CN_GROUP = "Group-CN"
OS_GROUP = "Group-OS"
CN_NAME = "国内额度（¥1000/月）"
OS_NAME = "海外额度（管理员设置）"
CN_DEFAULT_QUOTA = 69444444  # ¥1000 = 1000 / 7.2 * 500000


def run_sql(sql):
    p = subprocess.Popen(PSQL, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         universal_newlines=True)
    out, err = p.communicate(sql)
    if p.returncode != 0:
        sys.stderr.write(err)
        sys.exit(p.returncode)
    return (out or "").strip()


def yuan_to_quota(yuan):
    return int(round(yuan * QUOTA_PER_USD / CNY_PER_USD))


def quota_to_yuan(quota):
    return quota * CNY_PER_USD / QUOTA_PER_USD


def token_for(username, group, name):
    out = run_sql(
        "SELECT t.id, t.remain_quota, t.unlimited_quota "
        "FROM tokens t JOIN users u ON u.id = t.user_id "
        "WHERE u.username = '%s' AND u.deleted_at IS NULL AND t.deleted_at IS NULL "
        "AND t.\"group\" = '%s' AND t.name = '%s';"
        % (username.replace("'", "''"), group, name))
    if not out:
        return None
    parts = out.splitlines()[0].split("|")
    return {"id": int(parts[0]), "remain": int(parts[1]),
            "unlimited": parts[2] in ("t", "true")}


def cmd_list(args):
    cond = ""
    if args.username:
        cond = "AND u.username = '%s' " % args.username.replace("'", "''")
    sql = (
        "SELECT u.id, u.username, "
        "COALESCE((SELECT remain_quota FROM tokens t WHERE t.user_id=u.id "
        "AND t.deleted_at IS NULL AND t.name='%s' AND t.\"group\"='%s' LIMIT 1), NULL), "
        "COALESCE((SELECT remain_quota FROM tokens t WHERE t.user_id=u.id "
        "AND t.deleted_at IS NULL AND t.name='%s' AND t.\"group\"='%s' LIMIT 1), NULL) "
        "FROM users u WHERE u.deleted_at IS NULL %s ORDER BY u.id;"
        % (CN_NAME, CN_GROUP, OS_NAME, OS_GROUP, cond))
    out = run_sql(sql)
    print("%-4s %-16s %14s %14s" % ("id", "username", "国内剩余", "海外剩余"))
    for line in out.splitlines():
        parts = line.split("|")
        if len(parts) < 4:
            continue
        cn = "-" if parts[2] == "" else "¥%.2f" % quota_to_yuan(int(parts[2]))
        os = "-" if parts[3] == "" else "¥%.2f" % quota_to_yuan(int(parts[3]))
        print("%-4s %-16s %14s %14s" % (parts[0], parts[1], cn, os))


def cmd_set(args):
    if args.yuan < 0:
        sys.exit("amount must be >= 0")
    group, name = (CN_GROUP, CN_NAME) if args.kind == "domestic" else (OS_GROUP, OS_NAME)
    tok = token_for(args.username, group, name)
    if tok is None:
        sys.exit("没有找到 %s 的 %s 额度令牌（名称：%s）" % (args.username, args.kind, name))
    q = yuan_to_quota(args.yuan)
    run_sql("UPDATE tokens SET remain_quota=%d, unlimited_quota=false, status=1 WHERE id=%d;"
            % (q, tok["id"]))
    print("%s %s 额度已设为 ¥%.2f（quota=%d）" % (args.username, args.kind, args.yuan, q))


def cmd_reset_domestic(args):
    out = run_sql(
        "UPDATE tokens SET remain_quota=%d, unlimited_quota=false, status=1 "
        "WHERE \"group\"='%s' AND name='%s' AND deleted_at IS NULL;"
        % (CN_DEFAULT_QUOTA, CN_GROUP, CN_NAME))
    print("reset-domestic: %s (¥1000 = quota %d)" % (out, CN_DEFAULT_QUOTA))


def main():
    ap = argparse.ArgumentParser(description="New API 国内/海外令牌额度管理")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("list", help="列出每人国内/海外剩余额度")
    p.add_argument("username", nargs="?")
    p.set_defaults(func=cmd_list)
    p = sub.add_parser("set", help="设置某人的国内或海外额度（元）")
    p.add_argument("username")
    p.add_argument("kind", choices=["domestic", "overseas"])
    p.add_argument("yuan", type=float)
    p.set_defaults(func=cmd_set)
    p = sub.add_parser("reset-domestic", help="把所有人的国内额度重置为 ¥1000")
    p.set_defaults(func=cmd_reset_domestic)
    args = ap.parse_args()
    if not getattr(args, "cmd", None):
        ap.print_help()
        sys.exit(2)
    args.func(args)


if __name__ == "__main__":
    main()
