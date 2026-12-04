#!/usr/bin/env python3
"""抓阿里云百炼逐条账单（含模型名、计费项、用量），按月存 raw/aliyun_sfm_<cycle>.json。"""
import base64, hashlib, hmac, json, os, re, time, urllib.parse, urllib.request, uuid, datetime

def load(path):
    d={}
    for line in open(os.path.expanduser(path), encoding='utf-8'):
        line=line.strip()
        if not line or line.startswith('#'): continue
        m=re.match(r'^([A-Za-z0-9_]+)\s*=\s*(.+)$', line)
        if m: d[m.group(1)]=m.group(2).strip()
    return d

C=load('~/.mm/aliyun-ak-2'); AK=C['ALIYUN_AK_ID']; SK=C['ALIYUN_AK_SECRET']
def pe(s): return urllib.parse.quote(str(s), safe='~')
def sign(p, secret):
    canon='&'.join(f'{pe(k)}={pe(v)}' for k,v in sorted(p.items()))
    return base64.b64encode(hmac.new((secret+'&').encode(), ('GET&%2F&'+pe(canon)).encode(), hashlib.sha1).digest()).decode()
def call(action, **kw):
    p={'Action':action,'Format':'JSON','Version':'2017-12-14','AccessKeyId':AK,
       'SignatureMethod':'HMAC-SHA1','SignatureVersion':'1.0','SignatureNonce':str(uuid.uuid4()),
       'Timestamp':datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}
    p.update(kw); p['Signature']=sign(p,SK)
    url='https://business.aliyuncs.com/?'+urllib.parse.urlencode(p)
    for _ in range(3):
        try:
            with urllib.request.urlopen(url, timeout=40) as r:
                return json.loads(r.read().decode())
        except Exception:
            time.sleep(1.5)
    raise SystemExit('aliyun api failed: '+action)

def collect(cycle, product='sfm'):
    items=[]; token=None
    while True:
        kw={'BillingCycle':cycle,'MaxResults':300,'ProductCode':product,'IsBillingItem':'true'}
        if token: kw['NextToken']=token
        d=call('DescribeInstanceBill', **kw).get('Data') or {}
        items.extend(d.get('Items') or [])
        token=d.get('NextToken')
        if not token: break
    return items

if __name__=='__main__':
    for cycle in ['2026-07','2026-08','2026-09','2026-10','2026-11','2026-12']:
        items=collect(cycle)
        json.dump(items, open(f'raw/aliyun_sfm_{cycle}.json','w'), ensure_ascii=False, indent=1)
        print(cycle, len(items), 'items')
