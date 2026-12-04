"""抓 AstraFlow 推理请求日志（ListUMInferRequestLogs），聚合用量。"""
import hashlib, json, os, re, time, datetime, urllib.parse, urllib.request

def load(path):
    d={}
    for line in open(os.path.expanduser(path),encoding='utf-8'):
        line=line.strip()
        if not line or line.startswith('#'): continue
        m=re.match(r'^([A-Za-z0-9_]+)\s*=\s*(.+)$',line)
        if m: d[m.group(1)]=m.group(2).strip()
    return d
C=load('~/.mm/ucloud'); PK=C['UCLOUD_PUBLIC_KEY']; SK=C['UCLOUD_PRIVATE_KEY']
PROJECT='org-gfahnx'

def call(action, **kw):
    p={'Action':action,'PublicKey':PK}; p.update({k:v for k,v in kw.items() if v is not None})
    items=sorted((k,str(v)) for k,v in p.items())
    p['Signature']=hashlib.sha1((''.join(k+v for k,v in items)+SK).encode()).hexdigest()
    data=urllib.parse.urlencode(p).encode()
    req=urllib.request.Request('https://api.ucloud.cn/',data=data,headers={'Content-Type':'application/x-www-form-urlencoded'})
    for i in range(4):
        try:
            with urllib.request.urlopen(req,timeout=60) as r:
                j=json.loads(r.read().decode())
            return j
        except Exception:
            time.sleep(1.5)
    return {'RetCode':-1,'Message':'retry exhausted','Action':action}

def zones(region):
    j=call('ListZones', Region=region)
    return [z['Zone'] for z in (j.get('Zones') or [])]

def count(region, zone, start, end):
    j=call('ListUMInferRequestLogs', Region=region, Zone=zone, ProjectId=PROJECT,
           StartTime=start, EndTime=end, Limit=10, Offset=0)
    if j.get('RetCode')!=0: return None, j
    return (j.get('Data') or {}).get('Summary',{}).get('TotalRequests',0), j

if __name__=='__main__':
    now=int(time.time()*1000)
    start=int(datetime.datetime(2026,11,1).timestamp()*1000)
    regions=[r['Region'] for r in call('ListUMInferRegions', ProjectId=PROJECT).get('Data') or []]
    print('regions:', regions)
    all_items=[]; summary={}
    for region in regions:
        for zone in zones(region):
            n, j = count(region, zone, start, now)
            if n is None:
                print(f'  {region}/{zone}: err {str(j)[:100]}'); continue
            print(f'  {region}/{zone}: {n} requests')
            summary[f'{region}/{zone}']=n
            off=0
            while off < n:
                j=call('ListUMInferRequestLogs', Region=region, Zone=zone, ProjectId=PROJECT,
                       StartTime=start, EndTime=now, Limit=100, Offset=off)
                if j.get('RetCode')!=0:
                    print('    page err', off, str(j)[:120]); break
                items=(j.get('Data') or {}).get('Items') or []
                if not items: break
                all_items.extend(items); off+=len(items)
                if off % 1000 == 0: print('    fetched', off)
    json.dump(all_items, open('/tmp/af_logs.json','w'), ensure_ascii=False, indent=1)
    json.dump(summary, open('/tmp/af_logs_summary.json','w'), ensure_ascii=False, indent=1)
    print('total items', len(all_items), 'summary', summary)
