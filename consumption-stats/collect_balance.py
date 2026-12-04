#!/usr/bin/env python3
"""取三家余额：UCloud(签名 API) / 阿里云(BSS) / DeepSeek(公开 balance 接口)，写 raw/balances.json。"""
import base64, hashlib, hmac, json, os, re, urllib.parse, urllib.request, uuid, datetime

def load(path):
    d={}
    for line in open(os.path.expanduser(path), encoding='utf-8'):
        line=line.strip()
        if not line or line.startswith('#'): continue
        m=re.match(r'^([A-Za-z0-9_]+)\s*=\s*(.+)$', line)
        if m: d[m.group(1)]=m.group(2).strip()
    return d

def ucloud_balance():
    c=load('~/.mm/ucloud'); pk, sk = c['UCLOUD_PUBLIC_KEY'], c['UCLOUD_PRIVATE_KEY']
    p={'Action':'GetBalance','PublicKey':pk}
    p['Signature']=hashlib.sha1((''.join(k+v for k,v in sorted(p.items()))+sk).encode()).hexdigest()
    req=urllib.request.Request('https://api.ucloud.cn/', data=urllib.parse.urlencode(p).encode(),
                               headers={'Content-Type':'application/x-www-form-urlencoded'})
    with urllib.request.urlopen(req, timeout=25) as r:
        j=json.loads(r.read().decode())
    return float(j['AccountInfo']['AmountAvailable'])

def aliyun_balance():
    c=load('~/.mm/aliyun-ak-2'); ak, sk = c['ALIYUN_AK_ID'], c['ALIYUN_AK_SECRET']
    def pe(s): return urllib.parse.quote(str(s), safe='~')
    p={'Action':'QueryAccountBalance','Format':'JSON','Version':'2017-12-14','AccessKeyId':ak,
       'SignatureMethod':'HMAC-SHA1','SignatureVersion':'1.0','SignatureNonce':str(uuid.uuid4()),
       'Timestamp':datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}
    canon='&'.join(f'{pe(k)}={pe(v)}' for k,v in sorted(p.items()))
    p['Signature']=base64.b64encode(hmac.new((sk+'&').encode(), ('GET&%2F&'+pe(canon)).encode(), hashlib.sha1).digest()).decode()
    with urllib.request.urlopen('https://business.aliyuncs.com/?'+urllib.parse.urlencode(p), timeout=25) as r:
        j=json.loads(r.read().decode())
    return float(str(j['Data']['AvailableAmount']).replace(',',''))

def deepseek_balance():
    key=load('~/.mm/deepseek')['DEEPSEEK_API_KEY']
    req=urllib.request.Request('https://api.deepseek.com/user/balance',
                               headers={'Authorization':'Bearer '+key,'Accept':'application/json'})
    with urllib.request.urlopen(req, timeout=25) as r:
        j=json.loads(r.read().decode())
    info={i['currency']: float(i['total_balance']) for i in j.get('balance_infos', [])}
    return info.get('CNY'), info

if __name__=='__main__':
    out={'ucloud':{'balance_cny':ucloud_balance()},
         'aliyun':{'balance_cny':aliyun_balance()},
         'deepseek':{}}
    ds, info = deepseek_balance()
    out['deepseek']={'balance_cny':ds,'detail':info}
    json.dump(out, open('raw/balances.json','w'), ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))
