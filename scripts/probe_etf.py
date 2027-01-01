"""美股 ETF 資料來源探測（暫時）：證管會 FTD 收盤價對 ETF 的涵蓋率、N-PORT 欄位。"""
import csv, io, os, re, time, zipfile, requests, json
from collections import defaultdict
SEC={"User-Agent":os.environ.get("SEC_CONTACT") or "tw-stock-valuation github actions"}
B="https://www.sec.gov"
def get(u): 
    r=requests.get(B+u if u[0]=="/" else u,headers=SEC,timeout=300); r.raise_for_status(); time.sleep(.2); return r
nt=requests.get("https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqtraded.txt",timeout=60).text
etf={}
for r in csv.DictReader(io.StringIO(nt),delimiter="|"):
    if r["ETF"]=="Y" and r["Test Issue"]=="N": etf[r["Symbol"]]=r["Security Name"]
print("## ETFs",len(etf))
page=get("/data-research/sec-markets-data/fails-deliver-data").text
zs=re.findall(r'href="([^"]+cnsfails\d{6}[ab]?\.zip)"',page); print("## files",len(zs),zs[0],zs[-1])
days=defaultdict(dict)
for u in zs[:8]:
    z=zipfile.ZipFile(io.BytesIO(get(u).content)); 
    txt=z.read(z.namelist()[0]).decode("latin1").splitlines()
    if u==zs[0]: print(txt[:3],txt[-3:])
    for l in txt[1:]:
        p=l.split("|")
        if len(p)>=6 and p[2] in etf and p[5] not in(".",""): days[p[0]][p[2]]=p[5]
ds=sorted(days); print("## days",len(ds),ds[0],ds[-1])
print([(d,len(days[d])) for d in ds][-25:])
cnt=defaultdict(int)
for d in ds:
    for s in days[d]: cnt[s]+=1
n=len(ds); print("## ever",len(cnt),[sum(1 for c in cnt.values() if c>=n*q) for q in (.9,.7,.5,.3,.1)])
for s in "SPY QQQ XBI ARKG IBB HELX BBC BBP GNOM CNCR IDNA QTUM ARKX JEDI UFO SBIO PBE PTH AGNG IHF CNRG DRNZ ITA VNQ XLRE IYR MSOS BUG WCLD AIQ BOTZ ROBO URA URNM NLR LIT REMX COPX GDX SIL PICK XME JETS PEJ KBE KRE KIE IAK BITO IBIT".split():
    print(s,cnt.get(s,0),etf.get(s,"--none")[:60],[days[d].get(s) for d in ds[-8:]])
print("##end")
