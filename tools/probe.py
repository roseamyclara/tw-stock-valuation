"""向 E 點通要幾家公司的資產負債表，確認「其他流動負債」等科目名稱與金額（一次請求）"""
import json,pathlib,sys
sys.path.insert(0,'src/scripts')
import build_operating_leads as O
from bs4 import BeautifulSoup
codes=['2317','2345','6121','2606','1101']; fin=['2881','2801','2850']
meta={r['c']:r for r in json.loads(pathlib.Path('src/docs/data/latest.json').read_text())}
h=O.Http(); m=O.discover_metric_codes(h); out={}
for batch in (codes,fin):
    f=[(k,'20263' if k=='ys' else v) for k,v in O.common_fields(m['balance_sheet'],'新台幣仟元')]+[('companyId',O.display_name(c,meta)) for c in batch]
    t=h.post('/compare/report',f).text
    out['+'.join(batch)]={'labels':[x for x in dict.fromkeys(' '.join(c.stripped_strings) for c in BeautifulSoup(t,'html.parser').find_all(['th','td'])) if '負債' in x][:80]}
    try: out['+'.join(batch)]['parsed']=O.parse_balance_sheet(t,'2026Q3',set(batch))
    except Exception as e: out['+'.join(batch)]['error']=str(e); out['+'.join(batch)]['head']=t[:600]
pathlib.Path('raw/probe.json').write_text(json.dumps(out,ensure_ascii=False,indent=1))
