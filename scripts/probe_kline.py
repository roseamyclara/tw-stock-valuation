"""暫時：探測三市場歷史日行情最早可查到哪一天。"""
import json, time
from scrapling.fetchers import FetcherSession
from util import UA
def show(label, url, s):
    time.sleep(3)
    t=time.time()
    try:
        r=s.get(url)
        b=r.body if isinstance(r.body,bytes) else r.body.encode()
    except Exception as e:
        print(label,'ERR',repr(e)[:200],flush=True);return
    print('##',label,r.status,len(b),f'{time.time()-t:.1f}s',flush=True)
    for enc in ('utf-8','cp950'):
        try: txt=b.decode(enc);break
        except UnicodeDecodeError: txt=b.decode('cp950','replace')
    try: d=json.loads(txt)
    except ValueError:
        print('   TEXT',repr(txt[:700]));return
    print('   keys',list(d)[:12],'stat',d.get('stat'),'date',d.get('date') or d.get('reportDate'))
    tabs=d.get('tables') or ([d] if d.get('data') else [])
    if d.get('aaData'): print('   aaData',len(d['aaData']),d['aaData'][:2])
    for x in tabs:
        rows=x.get('data') or []
        if rows: print('   T',x.get('title'),x.get('date'),len(rows),x.get('fields'),rows[0],rows[-1])
with FetcherSession(impersonate=None,stealthy_headers=False,headers={'User-Agent':UA,'Accept-Language':'zh-TW,zh;q=0.9'},timeout=40,retries=1) as s:
    tp='https://www.tpex.org.tw/'
    for d in ['2007/03/01','2007/04/02','2007/04/20','2007/04/23','2007/05/02','2007/06/01','2007/06/15','2007/06/29','2007/01/03']:
        show('otc '+d, f'{tp}www/zh-tw/afterTrading/otc?date={d}&type=EW&response=json', s)
    for d in ['20030801','20040102','20040802','20050103','20050301','20050601','20051003','20060102','20060703','20061201']:
        for k in range(2):
            show('EMdes010 '+d, f'{tp}www/zh-tw/emerging/dailyDl?name=EMdes010.{d}-C.csv', s)
            break
    for code in ['5009','4205','6176','4303','6121']:
        for d in ['1994/06/01','1996/06/01','1999/06/01','2002/06/01','2004/06/01']:
            show(f'tradingStock {code} '+d, f'{tp}www/zh-tw/afterTrading/tradingStock?code={code}&date={d}&response=json', s)
    for d in ['2002/06/01','2004/06/01','2006/06/01']:
        for code in ['3008','6452','1565','3105']:
            show(f'emhist {code} '+d, f'{tp}www/zh-tw/emerging/historical?date={d}&code={code}&response=json', s)
