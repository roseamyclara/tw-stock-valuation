"""把 E 點通的其他（非）流動負債補進有附註金額的期別，再跑自動檢查。用法：review.py <repo> [--dry]"""
import collections,json,os,sys
REPO=sys.argv[1]; sys.path.insert(0,REPO+'/scripts')
import contract_review as V
from build_operating_leads import load_docs,save_docs,build_latest,read_json,write_json,DATA_DIR,LATEST_OUT
H=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
O=json.load(open(H+'/raw/probe.json'))['out']; N=('otherCurrentLiabilities','otherNoncurrentLiabilities','otherLiabilities')
meta={str(r['c']):r for r in read_json(DATA_DIR/'latest.json',[]) if len(str(r.get('c') or ''))==4 and str(r['c']).isdigit()}
docs=load_docs(sorted(meta)); n=collections.Counter(); close=[]
for c,d in docs.items():
    for p,r in d['periods'].items():
        if not (r.get('contractHold') or any(r.get(k+'Source')=='notes' for k in V.FIELDS)): continue
        v=(O.get(p) or {}).get(c); n['附註期別']+=1; n['E點通有回']+=bool(v and v[3])
        for k,x in zip(N,v or []):
            if x is not None: r[k]=x
        s=V.shown(r); lim=(r.get(N[0]) or 0)+(r.get(N[1]) or 0) or r.get(N[2])
        if s and lim: close.append((s[1]/lim,c,meta[c]['n'],p))
        elif s: n['沒有可比的科目']+=1; print('沒有科目',c,p,v)
h=V.review_docs(docs); print(n,'最接近上限',sorted(close,reverse=True)[:8])
for c,ps in sorted(h.items()):
    for p in ps: q=docs[c]['periods'][p]['contractHold']; print(c,meta[c]['n'],p,{k:v for k,v in q.items() if k!='values'})
assert h==V.review_docs(docs)
if '--dry' not in sys.argv:
    save_docs(sorted(meta),meta,docs); write_json(LATEST_OUT,build_latest(meta,docs),compact=True)
