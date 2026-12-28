"""Tüm BIST hisselerinin günlük verisini çeker, site/ klasörüne yazar."""
import json, pathlib, shutil, sys
import borsapy as bp
import yfinance as yf

out = pathlib.Path("site/data"); out.mkdir(parents=True, exist_ok=True)
shutil.copy("index.html", "site/index.html")
semboller = sorted({s.strip() for s in bp.companies()["ticker"] if s.strip().isalnum()})
tamam, son, ust = [], {}, {}
for i in range(0, len(semboller), 50):
    grup = semboller[i:i + 50]
    df = yf.download([s + ".IS" for s in grup], period="max", interval="1d",
                     group_by="ticker", auto_adjust=False, progress=False)
    for s in grup:
        try:
            d = df[s + ".IS"][["Open", "High", "Low", "Close", "Volume"]].dropna()
        except KeyError:
            continue
        if len(d) < 2:
            continue
        d.index.name = "Date"
        d.to_csv(out / f"{s}.csv", float_format="%.4f", date_format="%Y-%m-%d")
        tamam.append(s)
        son[s] = round(float(d["Close"].iloc[-1]), 4)
        uzerinde = d["Close"] > d["Close"].rolling(21).mean()
        if uzerinde.iloc[-1]:  # kesintisiz üzerinde kalmaya başladığı ilk gün
            alt = [j for j, x in enumerate(uzerinde) if not x]
            ust[s] = d.index[alt[-1] + 1 if alt else 0].strftime("%Y-%m-%d")
    print(f"{min(i + 50, len(semboller))}/{len(semboller)}", flush=True)
(out / "son.json").write_text(json.dumps(son))
(out / "ust.json").write_text(json.dumps(ust))
(out / "semboller.json").write_text(json.dumps(tamam))
print(f"{len(tamam)} hisse alındı")
if len(tamam) < 300:
    sys.exit("Çok az veri geldi, site güncellenmedi.")
