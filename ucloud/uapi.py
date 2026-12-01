#!/usr/bin/env python3
"""UCloud UAPI 命令行工具：签名 + 调用 + 常用快捷命令。

凭据来源（优先级从高到低）：
  1. 环境变量 UCLOUD_PUBLIC_KEY / UCLOUD_PRIVATE_KEY
  2. ~/.mm/ucloud（KEY=VALUE 格式，建议 chmod 600）

用法示例：
  ./uapi.py call GetRegion
  ./uapi.py call DescribeUHostInstance --region cn-bj2 --param Limit=10
  ./uapi.py regions
  ./uapi.py projects
  ./uapi.py balance
  ./uapi.py inv                      # 扫描主要地域的常用资源
  ./uapi.py call StopUHostInstance --region cn-bj2 --param UHostId=uhost-xxx --yes
"""
import argparse
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

API_URL = os.environ.get("UCLOUD_API_URL", "https://api.ucloud.cn/")
CRED_FILE = os.path.expanduser(os.environ.get("UCLOUD_CRED_FILE", "~/.mm/ucloud"))
WRITE_ACTIONS = (
    "Create", "Delete", "Terminate", "Reboot", "Poweroff", "Stop", "Reset",
    "Modify", "Resize", "Reinstall", "Update", "Bind", "Unbind", "Allocate",
    "Release", "Attach", "Detach", "Import", "Export", "Set", "Grant", "Revoke",
)


def load_creds():
    pk = os.environ.get("UCLOUD_PUBLIC_KEY")
    sk = os.environ.get("UCLOUD_PRIVATE_KEY")
    if pk and sk:
        return pk, sk
    if not os.path.exists(CRED_FILE):
        sys.exit(f"未找到凭据：请设置环境变量或创建 {CRED_FILE}（KEY=VALUE 两行）")
    kv = {}
    with open(CRED_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()
    try:
        return kv["UCLOUD_PUBLIC_KEY"], kv["UCLOUD_PRIVATE_KEY"]
    except KeyError:
        sys.exit(f"{CRED_FILE} 缺少 UCLOUD_PUBLIC_KEY / UCLOUD_PRIVATE_KEY")


def sign(params, private_key):
    """Signature = SHA1(按参数名升序拼接的 key+value + PrivateKey)。"""
    items = sorted((k, str(v)) for k, v in params.items() if k != "Signature")
    raw = "".join(k + v for k, v in items)
    return hashlib.sha1((raw + private_key).encode("utf-8")).hexdigest()


def call(action, params=None, timeout=30):
    pk, sk = load_creds()
    p = {"Action": action, "PublicKey": pk}
    p.update({k: v for k, v in (params or {}).items() if v is not None})
    p["Signature"] = sign(p, sk)
    body = urllib.parse.urlencode(p).encode()
    req = urllib.request.Request(
        API_URL,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch(action, params=None):
    """调用并校验 RetCode，非 0 直接报错退出。"""
    try:
        res = call(action, params)
    except urllib.error.HTTPError as e:
        sys.exit(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:500]}")
    except urllib.error.URLError as e:
        sys.exit(f"网络错误：{e.reason}")
    if res.get("RetCode") != 0:
        sys.exit(f"{action} 失败 RetCode={res.get('RetCode')}: {res.get('Message')}")
    return res


def is_write(action):
    return action.startswith(WRITE_ACTIONS)


def emit(data, raw):
    text = json.dumps(data, ensure_ascii=False, indent=2 if raw else 0)
    print(text)


def cmd_regions(args):
    res = fetch("GetRegion")
    from collections import defaultdict
    zones = defaultdict(list)
    for r in res.get("Regions", []):
        zones[r["Region"]].append((r["RegionName"], r.get("RegionId")))
    if args.raw:
        return emit(res, True)
    print(f"共 {len(zones)} 个地域 / {len(res.get('Regions', []))} 个可用区")
    for reg in sorted(zones):
        zs = zones[reg]
        default = " (默认)" if any(z[0] == reg + "-01" for z in zs) else ""
        print(f"  {reg:<14} {len(zs):>2} 区  {', '.join(z[0] for z in zs)}{default}")


def cmd_projects(args):
    res = fetch("GetProjectList")
    if args.raw:
        return emit(res, True)
    print(f"{res.get('ProjectCount', 0)} 个项目")
    for p in res.get("ProjectSet", []):
        flag = " 默认" if p.get("IsDefault") else ""
        print(f"  {p['ProjectId']:<16} {p['ProjectName']}{flag} 资源数={p.get('ResourceCount')}")


def cmd_balance(args):
    res = fetch("GetBalance")
    info = res.get("AccountInfo", {})
    if args.raw:
        return emit(res, True)
    for k, v in info.items():
        print(f"  {k:<18} {v}")


def cmd_hosts(args):
    params = {"Limit": args.limit, "Offset": args.offset}
    if args.region:
        params["Region"] = args.region
    res = fetch("DescribeUHostInstance", params)
    if args.raw:
        return emit(res, True)
    hosts = res.get("UHostSet", [])
    print(f"{res.get('TotalCount', 0)} 台云主机")
    for h in hosts:
        print(f"  {h.get('UHostId')}  {h.get('Name')}  {h.get('State')}  "
              f"{h.get('CPU')}C/{h.get('Memory')}MB  {h.get('IPSet', [{}])[0].get('IP', '-') if h.get('IPSet') else '-'}")


DEFAULT_SCAN = ["cn-bj2", "cn-sh2", "cn-gd", "hk", "us-ca", "sg"]
SCAN_ACTIONS = [
    ("DescribeUHostInstance", "UHostSet", "云主机"),
    ("DescribeEIP", "EIPSet", "弹性IP"),
    ("DescribeULB", "ULBSet", "负载均衡"),
    ("DescribeUDisk", "DataSet", "云硬盘"),
    ("DescribeUDBInstance", "DataSet", "数据库"),
    ("DescribeUK8SCluster", "DataSet", "K8s集群"),
]

def cmd_inv(args):
    regions = args.region or DEFAULT_SCAN
    total = 0
    for region in dict.fromkeys(regions):
        lines = []
        for action, key, label in SCAN_ACTIONS:
            try:
                res = call(action, {"Region": region, "Limit": 50})
            except Exception:
                continue
            if res.get("RetCode") == 0 and res.get(key):
                lines.append(f"{label} {len(res[key])}")
                total += len(res[key])
        print(f"{region:<10} {'  '.join(lines) if lines else '无资源/未开通'}")
    print(f"\n合计资源对象：{total}")


def cmd_call(args):
    params = {}
    if args.region:
        params["Region"] = args.region
    if args.zone:
        params["Zone"] = args.zone
    if args.project:
        params["ProjectId"] = args.project
    for kv in args.param or []:
        if "=" not in kv:
            sys.exit(f"参数需为 key=value 形式：{kv}")
        k, v = kv.split("=", 1)
        params[k] = v
    if is_write(args.action) and not args.yes:
        sys.exit(f"'{args.action}' 是写操作（会创建/修改/删除资源）。确认无误请追加 --yes。")
    res = fetch(args.action, params)
    emit(res, True)


def main():
    ap = argparse.ArgumentParser(description="UCloud UAPI 命令行工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("call", help="调用任意 Action")
    p.add_argument("action")
    p.add_argument("--region")
    p.add_argument("--zone")
    p.add_argument("--project", help="ProjectId")
    p.add_argument("--param", action="append", metavar="k=v")
    p.add_argument("--yes", action="store_true", help="允许写操作")
    p.set_defaults(func=cmd_call)

    for name, fn, hlp in [
        ("regions", cmd_regions, "地域与可用区"),
        ("projects", cmd_projects, "项目列表"),
        ("balance", cmd_balance, "账户余额"),
        ("hosts", cmd_hosts, "云主机列表"),
        ("inv", cmd_inv, "跨地域资源盘点"),
    ]:
        p = sub.add_parser(name, help=hlp)
        p.add_argument("--region", action="append" if name == "inv" else "store")
        p.add_argument("--raw", action="store_true")
        if name == "hosts":
            p.add_argument("--limit", type=int, default=20)
            p.add_argument("--offset", type=int, default=0)
        p.set_defaults(func=fn)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
