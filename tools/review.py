"""把官方 iXBRL 的其他（非）流動負債補進有附註金額的期別，再跑自動檢查。用法：review.py <repo> [--dry]"""
import collections,glob,json,os,re,sys
REPO=sys.argv[1]; sys.path.insert(0,REPO+'/scripts')
import contract_review as V
from build_operating_leads import load_docs,save_docs,build_latest,read_json,write_json,DATA_DIR,LATEST_OUT
import build_note_disclosures as B
H=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IX={os.path.basename(f)[3:9]:json.load(open(f)) for f in glob.glob(H+'/raw/ix-*.json')}
W={'OtherCurrentLiabilities':'otherCurrentLiabilities','OtherNoncurrentLiabilities':'otherNoncurrentLiabilities'}
meta={str(r['c']):r for r in read_json(DATA_DIR/'latest.json',[]) if len(str(r.get('c') or ''))==4 and str(r['c']).isdigit()}
docs=load_docs(sorted(meta)); n=collections.Counter()
for c,d in docs.items():
    F=[x for v in IX.values() for x in ((v.get(c) or {}).get('facts',[]))]
    for p,r in d['periods'].items():
        if not (r.get('contractHold') or any(r.get(k+'Source')=='notes' for k in V.FIELDS)): continue
        n['附註期別']+=1
        for x in F:
            k=W.get(x[0].split(':')[-1])
            if k and x[1]==B.quarter_end(p) and not x[2] and re.search(r'\d',x[3]) and x[5]!='-': r.setdefault(k,int(re.sub(r'\D','',x[3]))*10**int(x[4] or 0)); 
        n['有其他流動負債']+=r.get('otherCurrentLiabilities') is not None
h=V.review_docs(docs); print(n); 
for c,ps in sorted(h.items()):
    for p in ps: print(c,meta[c]['n'],p,docs[c]['periods'][p]['contractHold'])
h2=V.review_docs(docs); assert h==h2
if '--dry' not in sys.argv:
    save_docs(sorted(meta),meta,docs); write_json(LATEST_OUT,build_latest(meta,docs),compact=True)
