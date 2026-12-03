#!/usr/bin/env python3
"""用 UCloud UAPI 公钥/私钥签名抓取 AstraFlow 模型价格（无需浏览器登录）。

凭据从 ~/.mm/ucloud 读取（UCLOUD_PUBLIC_KEY / UCLOUD_PRIVATE_KEY），不进仓库、不回显。

用法：
  python3 fetch_prices_signed.py --project org-xxxx --out raw_prices_YYYY-MM-DD.json
  python3 fetch_prices_signed.py --list-projects          # 只列项目，确认 ProjectId

UCloud 签名算法：把参数按 key 排序后拼成 "k1v1k2v2..." + PrivateKey，取 SHA1 十六进制。
"""
import argparse
import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request

CONF = os.path.expanduser('~/.mm/ucloud')
ACTION = 'GetUFSquareModelPrices'


def load_conf(path=CONF):
    conf = {}
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        m = re.match(r'^([A-Z0-9_]+)\s*=\s*(.+)$', line)
        if m:
            conf[m.group(1)] = m.group(2).strip()
    if not (conf.get('UCLOUD_PUBLIC_KEY') and conf.get('UCLOUD_PRIVATE_KEY')):
        raise SystemExit(f'{path} 缺少 UCLOUD_PUBLIC_KEY / UCLOUD_PRIVATE_KEY')
    return conf


def sign(params, private_key):
    items = sorted((k, str(v)) for k, v in params.items() if v is not None)
    return hashlib.sha1((''.join(k + v for k, v in items) + private_key).encode()).hexdigest()


def call(conf, action, **extra):
    params = {'Action': action, 'PublicKey': conf['UCLOUD_PUBLIC_KEY']}
    params.update({k: v for k, v in extra.items() if v is not None})
    params['Signature'] = sign(params, conf['UCLOUD_PRIVATE_KEY'])
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request('https://api.ucloud.cn/', data=data,
                                 headers={'Content-Type': 'application/x-www-form-urlencoded'})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode())


def page(conf, project, offset, limit=100):
    for attempt in range(5):
        try:
            j = call(conf, ACTION, ProjectId=project, Limit=limit, Offset=offset)
            if j.get('RetCode') == 0:
                return j
            msg = str(j.get('Message') or '')
            if 'deadline' not in msg and j.get('RetCode') != 222201:
                raise SystemExit(f'RetCode {j.get("RetCode")}: {msg}')
        except SystemExit:
            raise
        except Exception as e:
            print(f'  retry offset={offset}: {e!r}'[:160])
        time.sleep(2)
    raise SystemExit(f'抓取失败：offset {offset} 重试 5 次仍失败')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--project', default='')
    ap.add_argument('--out', default='raw_prices.json')
    ap.add_argument('--list-projects', action='store_true')
    args = ap.parse_args()

    conf = load_conf()
    if args.list_projects:
        j = call(conf, 'GetProjectList')
        print('RetCode', j.get('RetCode'), j.get('Message'))
        for p in j.get('ProjectSet') or []:
            print(f"  {p.get('ProjectId'):24s} {p.get('ProjectName')}")
        return

    if not args.project:
        raise SystemExit('需要 --project org-xxxx（用 --list-projects 查询）')

    first = page(conf, args.project, 0)
    total = first['TotalCount']
    models = list(first['Models'])
    print(f'total={total}')
    off = 100
    while off < total:
        j = page(conf, args.project, off)
        models.extend(j['Models'])
        print(f'  offset {off} -> {len(models)}/{total}')
        off += 100

    out = {'TotalCount': total, 'Models': models, 'fetchedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z')}
    json.dump(out, open(args.out, 'w'), ensure_ascii=False, indent=1)
    print(f'saved {args.out}: {len(models)}/{total} models')


if __name__ == '__main__':
    main()
