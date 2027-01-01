"""美股 ETF 資料來源探測（暫時）。"""
import json, re, time, requests, os, io, zipfile
UA={"User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126 Safari/537.36"}
SEC={"User-Agent":os.environ.get("SEC_CONTACT") or "tw-stock-valuation github actions"}
def g(n,u,h=UA,k=600,pat=None):
    try:
        r=requests.get(u,headers=h,timeout=40)
        print(f"## {n} {r.status_code} {len(r.content)}B {r.headers.get('content-type')}\n{r.text[:k]!r}")
        if pat:
            for p in pat: print('   ',p,[x[:300] for x in re.findall(p,r.text)[:6]])
        return r
    except Exception as e: print("##",n,"ERR",str(e)[:150])
r=g("iex-hist","https://iextrading.com/api/1.0/hist",k=100)
try:
    d=r.json(); ks=sorted(d); print(len(ks),ks[0],ks[-1]); 
    for x in d[ks[-1]]: print({k:v for k,v in x.items() if k!='link'},x['link'][:80])
    for x in d[ks[0]]: print({k:v for k,v in x.items() if k!='link'})
except Exception as e: print(e)
g("iex-terms","https://iextrading.com/trading/market-data/",k=10,pat=[r'href="([^"]*(?:[Tt]erm|legal|hist)[^"]*)"'])
g("iex-hist-terms","https://iextrading.com/iex-historical-data-terms/",k=3000)
# SEC
g("ftd","https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data",SEC,k=10,pat=[r'href="([^"]+\.zip)"'])
for n,u in [("nport","https://www.sec.gov/files/dera/data/form-n-port-data-sets/2026q3_nport.zip"),("rr","https://www.sec.gov/files/dera/data/mutual-fund-prospectus-risk/return-summary-data-sets/2026q3_rr1.zip")]:
    t=time.time(); r=requests.get(u,headers=SEC,timeout=600,stream=True); p=f"/tmp/{n}.zip"
    with open(p,"wb") as f:
        for c in r.iter_content(1<<20): f.write(c)
    z=zipfile.ZipFile(p); print("##",n,os.path.getsize(p),round(time.time()-t))
    for i in z.infolist():
        print(i.filename,i.file_size)
        if i.filename.endswith(('.tsv','.txt')):
            with z.open(i) as f: print('   ',[f.readline().decode('utf8','replace')[:700] for _ in range(3)])
