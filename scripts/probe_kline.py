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
    tw='https://www.twse.com.tw/rwd/zh/afterTrading/'
    for d in ['19990105','20000104','20030102','20040210','20040211','20040212','20050103','20100104','20261224']:
        show('MI '+d, f'{tw}MI_INDEX?date={d}&type=ALLBUT0999&response=json', s)
    for d in ['19930101','19990101','20030101','20091201','20100101']:
        show('STOCK_DAY 2330 '+d, f'{tw}STOCK_DAY?date={d}&stockNo=2330&response=json', s)
    show('FMSRFK', f'{tw}FMSRFK?date=19930101&stockNo=2330&response=json', s)
    tp='https://www.tpex.org.tw/'
    for d in ['1999/01/05','2003/08/01','2005/01/03','2006/01/02','2007/01/02','2007/04/23','2007/07/02','2008/01/02','2010/01/04']:
        roc=f'{int(d[:4])-1911}/{d[5:]}'
        show('wn1430 '+d, f'{tp}web/stock/aftertrading/otc_quotes_no1430/stk_wn1430_result.php?l=zh-tw&d={roc}&se=EW', s)
    for d in ['2003/08/01','2007/01/02','2007/07/02']:
        show('dailyQuotes '+d, f'{tp}www/zh-tw/afterTrading/dailyQuotes?date={d}&response=json', s)
        show('otc '+d, f'{tp}www/zh-tw/afterTrading/otc?date={d}&type=EW&response=json', s)
    for d in ['1994/01/01','1999/01/01','2003/08/01','2006/12/01','2026/12/01']:
        show('tradingStock 5347 '+d, f'{tp}www/zh-tw/afterTrading/tradingStock?code=5347&date={d}&response=json', s)
    for d in ['20020102','20030102','20050103','20070102','20080102','20090105','20100104','20110103','20120102','20130102','20261224']:
        show('EMdes010 '+d, f'{tp}www/zh-tw/emerging/dailyDl?name=EMdes010.{d}-C.csv', s)
    for d in ['2005/01/03','2010/01/04','2026/12/01']:
        show('emhist '+d, f'{tp}www/zh-tw/emerging/historical?date={d}&code=6945&response=json', s)
