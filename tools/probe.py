"""向 E 點通要「附註有合約負債」那些公司的其他流動／非流動負債（自動檢查用），一次 10 家"""
import json,pathlib,sys,glob
sys.path.insert(0,'src/scripts')
import build_operating_leads as O
meta={r['c']:r for r in json.loads(pathlib.Path('src/docs/data/latest.json').read_text())}
need={}
for f in glob.glob('src/docs/data/operating/*.json'):
    d=json.loads(pathlib.Path(f).read_text())
    for p,r in d['periods'].items():
        if any(r.get(k+'Source')=='notes' for k in ('contractCurrent','contractNoncurrent','contractTotal')): need.setdefault(p,[]).append(d['c'])
h=O.Http(); m=O.discover_metric_codes(h); out={}; bad=[]
for p in sorted(need,reverse=True):
    for b in O.chunks(sorted(need[p]),10):
        try: got=O.fetch_balance_sheet(h,p,b,meta,m['balance_sheet'])
        except Exception as e: bad.append([p,b,str(e)[:100]]); continue
        for c,v in got.items(): out.setdefault(p,{})[c]=[v['otherCurrentLiabilities'],v['otherNoncurrentLiabilities'],v['otherLiabilities'],v['companyReturned']]
print({p:len(v) for p,v in need.items()},bad)
pathlib.Path('raw/probe.json').write_text(json.dumps({'need':{p:len(v) for p,v in need.items()},'bad':bad,'out':out},ensure_ascii=False))
