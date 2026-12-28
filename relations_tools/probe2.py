import pathlib, sys, re, pymupdf
from doc import Doc
OUT = pathlib.Path(__file__).resolve().parent.parent / "relations_raw" / "probe2"; OUT.mkdir(parents=True, exist_ok=True)
D = Doc()
for code, kind in [("4174","F17"),("6945","F17"),("2330","F17"),("2317","F17"),("1101","F17"),("2915","F17"),("5347","F17"),("8069","F17"),("6696","F17"),
                   ("7832","F04"),("6696","F04"),("7850","F04"),("7876","F04"),("1260","F04"),("7794","F04"),("1240","F17"),("2881","F17")]:
    try:
        L = D.listing(code, 115)
        fs = [x[0] for x in L if x[0].upper().endswith(kind + ".PDF")]
        print(code, kind, fs, flush=True)
        if not fs: continue
        b = D.pdf(code, fs[-1])
        if kind == "F04":
            d = pymupdf.open(stream=b, filetype="pdf"); keep = [i for i, p in enumerate(d) if re.search("前十名|前十大", re.sub(r"\s", "", p.get_text()))]
            print("   pages", len(d), keep, flush=True)
            ks = sorted({j for i in keep for j in (i, i + 1) if j < len(d)})[:8]
            if ks: d.select(ks); b = d.tobytes(garbage=4, deflate=True)
        (OUT / f"{code}_{kind}.pdf").write_bytes(b)
    except Exception as e: print(code, kind, "ERR", e, flush=True)
