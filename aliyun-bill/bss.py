#!/usr/bin/env python3
"""阿里云 BSS（费用中心）OpenAPI 极简客户端：签名 + 调用。

签名算法（RPC 风格 v1）：
  1. 除 Signature 外的参数按名字典序排序，RFC3986 编码后拼成 a=1&b=2；
  2. StringToSign = GET&%2F&percentEncode(上一行)；
  3. Signature = Base64(HMAC-SHA1(StringToSign, AccessKeySecret + "&"))。

凭据：环境变量 ALIYUN_AK_ID / ALIYUN_AK_SECRET，或 ~/.mm/aliyun-ak（0600）。
"""
import base64
import datetime
import hashlib
import hmac
import json
import os
import urllib.parse
import urllib.request

ENDPOINT = os.environ.get("ALIYUN_BSS_ENDPOINT", "https://business.aliyuncs.com")
CRED_FILE = os.path.expanduser(os.environ.get("ALIYUN_CRED_FILE", "~/.mm/aliyun-ak"))


def load_creds():
    ak = os.environ.get("ALIYUN_AK_ID")
    sk = os.environ.get("ALIYUN_AK_SECRET")
    if ak and sk:
        return ak, sk
    kv = {}
    if os.path.exists(CRED_FILE):
        for line in open(CRED_FILE, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                kv[k.strip()] = v.strip()
    return kv.get("ALIYUN_AK_ID"), kv.get("ALIYUN_AK_SECRET")


def _pct(value):
    return urllib.parse.quote(str(value), safe="~")


def call(action, version="2017-12-14", timeout=30, **params):
    ak, sk = load_creds()
    if not ak or not sk:
        raise SystemExit(f"缺少阿里云凭据：请设置环境变量或创建 {CRED_FILE}")
    now = datetime.datetime.now(datetime.timezone.utc)
    p = {
        "Action": action, "Version": version, "Format": "JSON",
        "AccessKeyId": ak, "SignatureMethod": "HMAC-SHA1", "SignatureVersion": "1.0",
        "SignatureNonce": os.urandom(16).hex(),
        "Timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    p.update({k: str(v) for k, v in params.items() if v is not None})
    canonical = "&".join(f"{_pct(k)}={_pct(v)}" for k, v in sorted(p.items()))
    to_sign = "GET&" + _pct("/") + "&" + _pct(canonical)
    signature = base64.b64encode(
        hmac.new((sk + "&").encode(), to_sign.encode(), hashlib.sha1).digest()
    ).decode()
    url = f"{ENDPOINT}/?{canonical}&Signature={_pct(signature)}"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def items_of(resp):
    """BSS 返回结构不统一：Items 有时是 list，有时是 {"Item": [...]}。"""
    data = resp.get("Data") or {}
    items = data.get("Items")
    if isinstance(items, dict):
        items = items.get("Item")
    return data, (items or [])


if __name__ == "__main__":
    import sys
    act = sys.argv[1]
    kw = dict(a.split("=", 1) for a in sys.argv[2:])
    print(json.dumps(call(act, **kw), ensure_ascii=False, indent=2)[:2000])
