from scrapling.fetchers import Fetcher
import time
for d in ["20100129","20091231","20090831","20080630","20070131"]:
    for n in ["EMdes010"]:
        r=Fetcher.get(f"https://www.tpex.org.tw/www/zh-tw/emerging/dailyDl?name={n}.{d}-C.csv",timeout=60)
        t=r.body.decode("cp950","replace") if isinstance(r.body,bytes) else str(r.body)
        print("==",d,r.status,len(t)); print("\n".join(t.splitlines()[:8])); time.sleep(3)
