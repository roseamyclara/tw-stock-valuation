import json, pathlib, time, requests
OUT = pathlib.Path(__file__).resolve().parent.parent / "relations_raw" / "open"; OUT.mkdir(parents=True, exist_ok=True)
for n, u in {"L03": "https://openapi.twse.com.tw/v1/opendata/t187ap03_L", "O03": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O", "R03": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_R", "P03": "https://openapi.twse.com.tw/v1/opendata/t187ap03_P", "P11": "https://openapi.twse.com.tw/v1/opendata/t187ap11_P"}.items():
    for a in range(4):
        try:
            d = requests.get(u, timeout=90).json(); (OUT / f"{n}.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":"))); print(n, len(d), d[0]); break
        except Exception as e: print(n, repr(e)[:150]); time.sleep(20)
    time.sleep(5)
