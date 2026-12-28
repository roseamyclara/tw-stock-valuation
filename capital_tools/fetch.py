"""暫時用：把公司基本資料與資產負債表整份抓下來，核對股本。不合併進主線。"""
import json, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
from util import get_json
T = "https://openapi.twse.com.tw/v1/opendata/"; O = "https://www.tpex.org.tw/openapi/v1/"
U = {f"p_{m}": u for m, u in {"L": T + "t187ap03_L", "P": T + "t187ap03_P", "O": O + "mopsfin_t187ap03_O", "R": O + "mopsfin_t187ap03_R"}.items()}
for k in ("ci", "basi", "bd", "fh", "ins", "mim"):
    U[f"b_L_{k}"] = f"{T}t187ap07_L_{k}"
    U[f"b_O_{k}"] = f"{O}mopsfin_t187ap07_O_{k}"
out = pathlib.Path("capital_raw"); out.mkdir(exist_ok=True)
for n, u in U.items():
    try:
        d = get_json(u, tries=4)
        (out / f"{n}.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")))
        print(n, len(d), json.dumps(d[0], ensure_ascii=False)[:700] if isinstance(d, list) and d else str(d)[:300])
    except Exception as e:
        print(n, "FAIL", e)
