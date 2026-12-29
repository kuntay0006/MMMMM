"""BIST verisi: geçmiş Yahoo'dan (günde bir), günün mumu TradingView'den (~15 dk gecikmeli)."""
import json, pathlib, shutil, sys, urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import borsapy as bp
import yfinance as yf

TR = ZoneInfo("Europe/Istanbul")
SUTUN = ["Open", "High", "Low", "Close", "Volume"]
out = pathlib.Path("site/data"); out.mkdir(parents=True, exist_ok=True)
shutil.copy("index.html", "site/index.html")

def oku(s):
    f = out / f"{s}.csv"
    return pd.read_csv(f, index_col="Date") if f.exists() else pd.DataFrame(columns=SUTUN)

def yaz(s, d):
    d.index.name = "Date"
    d.to_csv(out / f"{s}.csv", float_format="%.4f")

def liste():
    try:
        return sorted({s.strip() for s in bp.companies()["ticker"] if s.strip().isalnum()})
    except Exception as e:
        print("KAP listesi alınamadı:", e)
        return json.loads((out / "semboller.json").read_text())

def gecmis(semboller):
    adet = 0
    for i in range(0, len(semboller), 50):
        grup = semboller[i:i + 50]
        df = yf.download([s + ".IS" for s in grup], period="max", interval="1d",
                         group_by="ticker", auto_adjust=False, progress=False)
        for s in grup:
            try:
                d = df[s + ".IS"][SUTUN].dropna()
            except KeyError:
                continue
            if len(d) < 2:
                continue
            d.index = d.index.strftime("%Y-%m-%d")
            eski = oku(s).tail(10)  # Yahoo'nun atladığı son günleri koru
            eksik = eski[~eski.index.isin(d.index)]
            yaz(s, pd.concat([d, eksik]).sort_index() if len(eksik) else d)
            adet += 1
        print(f"{min(i + 50, len(semboller))}/{len(semboller)}", flush=True)
    return adet

def gunun_mumu(semboller):
    istek = urllib.request.Request(
        "https://scanner.tradingview.com/turkey/scan",
        data=json.dumps({"columns": ["name", "open", "high", "low", "close", "volume", "time", "change"],
                         "range": [0, 2000]}).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
    veri = json.load(urllib.request.urlopen(istek, timeout=30))["data"]
    istenen, adet, degisim = set(semboller), 0, {}
    for satir in veri:
        s, *deger, zaman, yuzde = satir["d"]
        if s not in istenen or zaman is None or any(x is None for x in deger):
            continue
        d = oku(s)
        if d.empty:
            continue
        gun = datetime.fromtimestamp(zaman, TR).strftime("%Y-%m-%d")
        if gun < d.index[-1]:
            continue
        d.loc[gun] = deger
        yaz(s, d)
        if yuzde is not None:
            degisim[s] = round(yuzde, 2)
        adet += 1
    return adet, degisim

simdi = datetime.now(TR)
bugun = simdi.strftime("%Y-%m-%d")
semboller = liste()
damga = out / "tam.txt"
tam = damga.read_text() if damga.exists() else ""
if not tam or (simdi.hour >= 19 and tam != bugun):
    n = gecmis(semboller)
    print(f"Geçmiş: {n} hisse")
    if n < 300:
        sys.exit("Çok az geçmiş veri geldi, site güncellenmedi.")
    damga.write_text(bugun)

n, degisim = gunun_mumu(semboller)
print(f"Günün mumu: {n} hisse")
if n < 300:
    sys.exit("TradingView'den çok az veri geldi, site güncellenmedi.")

tamam, son, ust, kap = [], {}, {}, {}
for s in semboller:
    d = oku(s)
    if len(d) < 2:
        continue
    tamam.append(s)
    son[s] = round(float(d["Close"].iloc[-1]), 4)
    kirdi = (d["Close"].tail(100) > d["High"].tail(100).rolling(20).max().shift(1)).tolist()
    if kirdi[-1]:  # 20 günlük zirve kırılımının başladığı gün
        alt = [j for j, x in enumerate(kirdi) if not x]
        kap[s] = d.index[-len(kirdi) + (alt[-1] + 1 if alt else 0)]
    k = d["Close"].tail(400)
    uzerinde = (k > k.rolling(21).mean()).tolist()
    if uzerinde[-1]:  # kesintisiz üzerinde kalmaya başladığı ilk gün
        alt = [j for j, x in enumerate(uzerinde) if not x]
        ust[s] = k.index[alt[-1] + 1 if alt else 0]
(out / "semboller.json").write_text(json.dumps(tamam))
(out / "son.json").write_text(json.dumps(son))
(out / "degisim.json").write_text(json.dumps(degisim))
(out / "kap.json").write_text(json.dumps(kap))
(out / "ust.json").write_text(json.dumps(ust))
(out / "zaman.json").write_text(json.dumps(datetime.now(TR).strftime("%d.%m %H:%M")))
