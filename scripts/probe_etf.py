"""美股 ETF 資料來源探測（暫時）。"""
import json, re, sys, time
import requests
import os
UA={"User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126 Safari/537.36"}
SEC={"User-Agent":os.environ.get("SEC_CONTACT") or "tw-stock-valuation github actions"}
U=[
("yahoo","https://query1.finance.yahoo.com/v8/finance/chart/SPY?range=1mo&interval=1d&events=div,split",UA),
("yahoo-spark","https://query1.finance.yahoo.com/v8/finance/spark?symbols=SPY,QQQ,XBI&range=5d&interval=1d",UA),
("yahoo-robots","https://query1.finance.yahoo.com/robots.txt",UA),
("nasdaq-etf","https://api.nasdaq.com/api/screener/etf?tableonly=true&limit=25&download=true",UA),
("nasdaq-hist","https://api.nasdaq.com/api/quote/SPY/historical?assetclass=etf&fromdate=2026-12-01&limit=5&todate=2027-01-01",UA),
("cboe-hist","https://cdn.cboe.com/api/global/delayed_quotes/charts/historical/SPY.json",UA),
("cboe-quote","https://cdn.cboe.com/api/global/delayed_quotes/quotes/SPY.json",UA),
("nasdaqtraded","https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqtraded.txt",UA),
("stooq","https://stooq.com/q/d/l/?s=spy.us&i=d",UA),
("sec-mf","https://www.sec.gov/files/company_tickers_mf.json",SEC),
("sec-nport-page","https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets",SEC),
("sec-rr-page","https://www.sec.gov/data-research/sec-markets-data/mutual-fund-prospectus-riskreturn-summary-data-sets",SEC),
("sec-series","https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=S000029732&type=NPORT-P&output=atom&count=5",SEC),
("globalx","https://www.globalxetfs.com/funds/aiq/",UA),
("ishares","https://www.ishares.com/us/products/239726/ishares-core-sp-500-etf",UA),
("ark","https://assets.ark-funds.com/fund-documents/funds-etf-csv/ARK_GENOMIC_REVOLUTION_ETF_ARKG_HOLDINGS.csv",UA),
("spdr","https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/us/holdings-daily-us-en-xbi.xlsx",UA),
("vaneck","https://www.vaneck.com/us/en/investments/semiconductor-etf-smh/",UA),
("firsttrust","https://www.ftportfolios.com/Retail/Etf/EtfHoldings.aspx?Ticker=FDN",UA),
("invesco","https://www.invesco.com/us/financial-products/etfs/product-detail?audienceType=Investor&ticker=QQQ",UA),
("stockanalysis-robots","https://stockanalysis.com/robots.txt",UA),
]
for n,u,h in U:
    t=time.time()
    try:
        r=requests.get(u,headers=h,timeout=25)
        print(f"## {n} {r.status_code} {len(r.content)}B {time.time()-t:.1f}s {r.headers.get('content-type')}\n{r.text[:500]!r}")
        if n in("sec-nport-page","sec-rr-page"): print(re.findall(r'href="([^"]+\.zip)"',r.text)[:6])
    except Exception as e: print("##",n,"ERR",str(e)[:150])
    time.sleep(.5)
