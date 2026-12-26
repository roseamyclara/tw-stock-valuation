"""暫時：把整理好的 K 線和站上既有資料、官方另一支報表對照。"""
import json,sys,random,collections
from datetime import date
import kline as K
from util import DATA_DIR,read_json
def load(code,years):
    p=K.OUT/'d'/f'{code}.json'
    rows={d:(m,r) for d,m,r in K.decode_base(json.loads(p.read_text()))} if p.exists() else {}
    rows.update(years.get(code,{}));return dict(sorted(rows.items()))
idx=read_json(K.OUT/'index.json');Y={}
for y in idx['years']:
    for c,d in K.read_year(y).items():Y.setdefault(c,{}).update(d)
only=set(idx.get('only') or []);site={r['c']:r for r in read_json(DATA_DIR/'latest.json') if not only or r['c'] in only};S={c:load(c,Y) for c in site}
bad=[]
print('檔數',len(S),'沒資料',[c for c in S if not S[c]][:60])
# 1 基本合理性
odd=collections.Counter();ex={}
for c,rows in S.items():
    prev=None
    for d,(m,(o,h,l,k,v)) in rows.items():
        if min(o,h,l,k)<=0 or v<0:odd['非正']+=1;ex.setdefault('非正',(c,d,rows[d]))
        if h<l:odd['高<低']+=1;ex.setdefault('高<低',(c,d,rows[d]))
        if m!='e' and not(l<=min(o,k) and h>=max(o,k)):odd['開收超出高低 '+m]+=1;ex.setdefault('開收超出高低 '+m,(c,d,rows[d]))
        if m=='e' and not(l<=k<=h):odd['興櫃均價超出高低']+=1;ex.setdefault('興櫃均價超出高低',(c,d,rows[d]))
        if prev and prev[0]==m!='e' and abs(k/prev[1]-1)>.105:odd['單日變動超過 10.5% '+m]+=1
        prev=(m,k)
print('異常',dict(odd));print(ex)
# 2 與 performance_history（收、高、低）
perf=read_json(DATA_DIR/'performance_history.json');n=dif=miss=0;exs=[]
for d,mk in perf.items():
    for name,m in(('listed','l'),('otc','o')):
        for c,(k,h,l) in mk.get(name,{}).items():
            if c not in S:continue
            r=S[c].get(d)
            if not r:
                if S[c] and d>=min(S[c]):miss+=1;exs.append((c,d,'缺'))
                continue
            n+=1
            if [round(k*100),round(h*100),round(l*100)]!=[r[1][3],r[1][1],r[1][2]]:dif+=1;exs.append((c,d,(k,h,l),r))
print('每日行情快取：相符',n-dif,'不同',dif,'缺',miss,exs[:8])
# 3 與 2013 年起每月底收盤（另一次抓取）
n=dif=miss=0;exs=[];by=collections.Counter()
for p in sorted((DATA_DIR/'ps_reconstructed').glob('20??.json')):
    for ym,o in json.loads(p.read_text()).items():
        for c,row in o['s'].items():
            if c not in S or not row[1]:continue
            r=S[c].get(o['d'])
            if not r and (not S[c] or o['d']<min(S[c])):continue
            if not r:miss+=1;by[('缺',o['d'],row[4])]+=1;continue
            n+=1
            if round(row[1]*100)!=r[1][3]:dif+=1;by[('不同',o['d'],row[4])]+=1;exs.append((c,o['d'],row[1],r))
print('2013 起月底收盤：相符',n-dif,'不同',dif,'缺',miss,by.most_common(12),exs[:8])
# 4 最新價與站上股價
dif=[(c,s['p'],S[c][max(S[c])]) for c,s in site.items() if s.get('p') and S[c] and max(S[c])==idx['asOf'] and round(s['p']*100)!=S[c][max(S[c])][1][3]]
print('最新一天有成交的個股，股價與站上不同',len(dif),dif[:12])
# 4b 疑似換股：相鄰成交日價格比異常
for c,rows in S.items():
    prev=None
    for d,(m,r) in rows.items():
        if prev:
            k=r[3]/prev[1][3];gap=(date.fromisoformat(d)-date.fromisoformat(prev[0])).days
            if k<.62 or k>1.6:print('  大跳動',c,site[c]['n'],prev[0],prev[1],'→',d,m,r,f'比 {k:.3f} 隔 {gap} 天')
        prev=(d,r)
# 5 起點與交易日覆蓋
first=collections.Counter();cal=collections.defaultdict(set)
for c,rows in S.items():
    if rows:first[(site[c]['m'],min(rows)[:4])]+=1
    for d,(m,_) in rows.items():cal[m].add(d)
for m in 'loe':
    print(K.MARKETS[m],min(cal[m]),max(cal[m]),len(cal[m]))
allday=sorted(cal['l']);
for m,st in(('o','2007-07-02'),('e','2007-01-02')):
    x=[d for d in allday if d>=st and d not in cal[m]];print(K.MARKETS[m],'少的交易日',len(x),x[:40])
print('上市沒有但上櫃有',sorted(d for d in cal['o']-cal['l'] if d>='2004-02-11')[:20])
perday=collections.Counter()
for c,rows in S.items():
    for d,(m,_) in rows.items():perday[(m,d)]+=1
for m in 'loe':
    ds=sorted(d for (mm,d) in perday if mm==m);low=[]
    for i in range(1,len(ds)):
        a,b=perday[(m,ds[i-1])],perday[(m,ds[i])]
        if b<a*.8:low.append((ds[i],a,b))
    print(K.MARKETS[m],'檔數突然變少',low[:15])
print('各市場起始年',sorted(first.items()))
sz=[p.stat().st_size for p in (K.OUT/'d').glob('*.json')];print('舊檔',len(sz),sum(sz)/1e6,'MB 最大',max(sz,default=0)/1e3,'KB');sy=[p.stat().st_size for p in (K.OUT/'y').glob('*/*.json')];print('分年檔',len(sy),sum(sy)/1e6,'MB 最大',max(sy)/1e3)
for c in ('2330','6488','6945','1101','8069','5347'):
    r=S.get(c)
    if r:print(c,len(r),min(r),r[min(r)],max(r),r[max(r)])
# 6 抽查官方的「個股」報表（與全市場單日報表是不同的查詢）
if '--net' in sys.argv:
    random.seed(20261226);c=K.Client(tries=3)
    K.URLS['sd']='https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date={d:%Y%m01}&stockNo={code}&response=json'
    def sday(t):
        j=K._json(t);out={}
        for r in j.get('data') or []:
            y,mo,da=r[0].strip().split('/');row=K.row_of(r[3],r[4],r[5],r[6],r[1])
            if row:out[f'{int(y)+1911}-{mo}-{da}']=row
        return out
    for m,lo in(('l','2010-01'),('o','2007-07')):
        pool=[(code,d) for code in random.sample(sorted(S),min(400,len(S))) for d,(mm,_) in random.sample(sorted(S[code].items()),min(3,len(S[code]))) if mm==m and d>=lo]
        n=dif=0;exs=[]
        for code,d in random.sample(pool,min(10 if m=='l' else 25,len(pool))):
            dd=date.fromisoformat(d[:8]+'01')
            try:got=c.get(K.URLS['sd'].format(d=dd,code=code),sday) if m=='l' else c.month(code,dd)
            except Exception as e:print('  查詢失敗',code,d[:7],e);continue
            mine={k:v[1] for k,v in S[code].items() if k[:7]==d[:7] and v[0]==m}
            for k in sorted(set(mine)|set(got)):
                n+=1;a,b=mine.get(k),got.get(k)
                if not a or not b or a[:4]!=b[:4] or abs(a[4]-b[4])>max(2,.02*b[4]):dif+=1;exs.append((code,k,a,b))
        print(K.MARKETS[m],'個股報表抽查',n,'天，不同',dif,exs[:12])

    # 官方的面額變更、減資名單
    for name,u in (('上市面額',f'https://www.twse.com.tw/rwd/zh/change/TWTB8U?startDate=20140101&endDate=20261226&response=json'),
                   ('上市減資',f'https://www.twse.com.tw/rwd/zh/reducation/TWTAUU?startDate=20110101&endDate=20261226&response=json'),
                   ('上櫃面額',f'https://www.tpex.org.tw/www/zh-tw/bulletin/pvChgRslt?startDate=2014/01/01&endDate=2026/12/26&response=json'),
                   ('上櫃減資',f'https://www.tpex.org.tw/www/zh-tw/bulletin/revivt?startDate=2013/01/01&endDate=2026/12/26&response=json')):
        try:
            j=c.get(u,K._json);t=(j.get('tables') or [j])[0]
            print(name,j.get('stat'),t.get('fields'),len(t.get('data') or []))
            for r in t.get('data') or []:
                if '面額' in name or str(r[1]).strip() in S:print('  ',name,[str(x)[:40] for x in r[:12]])
        except Exception as e:print(name,'查詢失敗',str(e)[:160])
    c.close()
