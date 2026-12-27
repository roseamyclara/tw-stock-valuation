import time, re, sys
from scrapling.fetchers import Fetcher
def show(label, r, n=700):
    b=r.body if isinstance(r.body,bytes) else str(r.body).encode()
    t=b.decode("utf-8","replace")
    print("==",label,r.status,len(b)); print(re.sub(r"\s+"," ",re.sub(r"<[^>]+>"," ",t))[:n]); sys.stdout.flush(); time.sleep(3)
    return t
G=lambda u,**k: Fetcher.get(u,timeout=60,retries=1,**k)
for y,m,k in [(102,1,"sii"),(102,1,"rotc"),(107,1,"otc")]:
    show(f"rev {y} {m} {k}",G(f"https://mopsov.twse.com.tw/nas/t21/{k}/t21sc03_{y}_{m}.csv"),500)
for y,q,k in [(102,1,"sii"),(102,4,"rotc"),(103,2,"rotc"),(107,1,"otc")]:
    r=Fetcher.post("https://mopsov.twse.com.tw/mops/web/ajax_t163sb04",data={"encodeURIComponent":"1","step":"1","firstin":"1","off":"1","isQuery":"Y","TYPEK":k,"year":str(y),"season":f"{q:02d}"},timeout=60,retries=1)
    t=show(f"inc {y} {q} {k}",r,600); print("codes",len(re.findall(r"<td[^>]*>\s*(\d{4})\s*</td>",t)),"母公司" in t,"基本每股盈餘" in t)
import urllib.request
for q in ["2018Q1","2023Q1"]:
    for u in [f"https://mopsov.twse.com.tw/server-java/FileDownLoad?step=9&fileName=tifrs-{q}.zip&filePath=/ifrs/{q[:4]}/"]:
        try:
            req=urllib.request.Request(u,headers={"User-Agent":"Mozilla/5.0"}); r=urllib.request.urlopen(req,timeout=60)
            print("zip",q,r.status,dict(r.headers)); print(r.read(200)[:60]); r.close()
        except Exception as e: print("zip",q,repr(e))
        time.sleep(3)
