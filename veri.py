"""BIST verisi: geçmiş Yahoo'dan (günde bir), günün mumu TradingView'den (~15 dk gecikmeli)."""
import json, pathlib, shutil, sys, urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo
import numpy as np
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

def dusen_trend(d, gun_acik=False):
    """Zirveden (en az 100 işlem günü önce) iğne uçlarından geçen düşen trend; log ölçekte."""
    d = d[(d["High"] > 0) & (d["Close"] > 0)]
    N = len(d)
    if N < 130:
        return None
    H, C = np.log(d["High"].to_numpy(float)), np.log(d["Close"].to_numpy(float))
    en = None
    for pencere in (150, 250, 400, 600):
        bas = max(0, N - pencere)
        a = bas + int(H[bas:].argmax())
        if N - 1 - a < 100:
            continue
        tepeler = [j for j in range(a + 6, N - 2) if H[j] >= H[j - 5:j + 6].max()]
        for j in tepeler:
            egim = (H[j] - H[a]) / (j - a)
            if egim >= 0:
                continue
            cizgi = H[a] + egim * np.arange(N - a)
            eski_kapanis = int((C[a:-10] > cizgi[:-10] + 0.01).sum())
            tasan = int((H[a:-10] > cizgi[:-10] + 0.03).sum())
            if eski_kapanis > 2 or tasan > 0.03 * (N - a):
                continue
            temas, son_temas = 1, a
            for p in tepeler:
                if p - son_temas >= 5 and abs(H[p] - cizgi[p - a]) <= 0.02:
                    temas, son_temas = temas + 1, p
            fark = C[-1] - cizgi[-1]  # bugünkü kapanışın çizgiye uzaklığı
            if temas < 3 or H[a] - cizgi[-1] < 0.15 or fark < -0.25:
                continue
            puan = (temas, -(eski_kapanis + tasan), pencere)
            if en is None or puan > en[0]:
                durum = "yesil" if fark > 0.005 else "turuncu" if fark > -0.03 else "sari"
                en = (puan, a, egim, {"t1": d.index[a], "p1": float(d["High"].iloc[a]), "t2": d.index[j],
                             "p2": float(d["High"].iloc[j]), "d": durum, "n": temas})
    if not en:
        return None
    _, a, egim, sonuc = en
    ustte = C[a:] > H[a] + egim * np.arange(N - a) + 0.005  # çizginin üzerinde kapananlar
    V = d["Volume"].to_numpy(float)
    hacim = False
    if ustte[-1]:
        i = len(ustte) - 1
        while i > 0 and ustte[i - 1]:
            i -= 1
        k = a + i  # kırılım günü
        hacim = bool(V[k] >= 1.5 * V[k - 20:k].mean() > 0)
    biten = ustte[:-1] if gun_acik else ustte  # seans sürerken bugün "kapanış" sayılmaz
    kap = d["Close"]
    sonuc["h"] = hacim
    sonuc["k"] = bool(biten[-2:].all())
    sonuc["o"] = bool(kap.iloc[-1] > kap.tail(21).mean() and kap.iloc[-1] > kap.tail(50).mean())
    return sonuc

tamam, son, trend = [], {}, {}
for s in semboller:
    d = oku(s)
    if len(d) < 2:
        continue
    tamam.append(s)
    son[s] = round(float(d["Close"].iloc[-1]), 4)
    tr = dusen_trend(d, d.index[-1] == bugun and (simdi.hour, simdi.minute) < (18, 30))
    if tr:
        trend[s] = tr
(out / "semboller.json").write_text(json.dumps(tamam))
(out / "son.json").write_text(json.dumps(son))
(out / "degisim.json").write_text(json.dumps(degisim))
(out / "trend.json").write_text(json.dumps(trend))
print(f"Düşen trend: {len(trend)} hisse")
(out / "zaman.json").write_text(json.dumps(datetime.now(TR).strftime("%d.%m %H:%M")))
