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

def dusen_trend(d):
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
    return en[3] if en else None

def yatay_kanal(d):
    """En az 100 işlem günlük yatay bant: direnç en az 3, destek en az 2 temas, genişlik en çok %35."""
    d = d[(d["Low"] > 0) & (d["Close"] > 0)]
    N = len(d)
    H, L, C = (d[x].to_numpy(float) for x in ("High", "Low", "Close"))

    def temas(maske):  # birbirinden en az 10 gün ayrı dokunuşlar
        adet, son_i = 0, -99
        for i in np.flatnonzero(maske):
            if i - son_i >= 10:
                adet, son_i = adet + 1, i
        return adet

    for W in (300, 250, 200, 150, 100):  # en uzun bant önce
        a, b = N - 10 - W, N - 10
        if a < 0:
            continue
        h, l, c = H[a:b], L[a:b], C[a:b]
        R, S = np.quantile(h, 0.97), np.quantile(l, 0.03)
        if R / S > 1.35 or ((c > R * 1.01) | (c < S * 0.99)).mean() > 0.03:
            continue
        egim = np.polyfit(np.arange(W), np.log(c), 1)[0]
        if abs(egim * W) > 0.6 * np.log(R / S):
            continue
        ust, alt = temas((h >= R * 0.97) & (h <= R * 1.02)), temas((l >= S * 0.98) & (l <= S * 1.03))
        if ust < 3 or alt < 2:
            continue
        son_c = C[-1]
        if son_c > R * 1.005:
            i = N - 1
            while i > 0 and C[i - 1] > R * 1.005:
                i -= 1
            if i < b:  # eski kırılım
                continue
            durum, kimlik = "yesil", "yesil:" + d.index[i]
        elif son_c >= S * 0.98:
            durum = "turuncu" if son_c >= R * 0.97 else "sari"
            kimlik = f"{durum}:{R:.1f}"
        else:
            continue
        return {"t1": d.index[a], "r": float(R), "s": float(S), "d": durum, "n": ust, "id": kimlik}
    return None

def tarama(d, gun_acik=False):
    """Beş ışık. Her değer, durumun kimliğidir; ışık kapatılınca yeni kimlik gelene kadar sönük kalır."""
    d = d[(d["High"] > 0) & (d["Low"] > 0) & (d["Close"] > 0)]
    t, y = dusen_trend(d), yatay_kanal(d)
    if not t and not y:
        return None
    N, C = len(d), d["Close"].to_numpy(float)
    V, tarih = d["Volume"].to_numpy(float), d.index
    seviyeler = []  # her kırılım türü için seviye dizisi
    if t:
        a, b = tarih.get_loc(t["t1"]), tarih.get_loc(t["t2"])
        egim = np.log(t["p2"] / t["p1"]) / (b - a)
        seviyeler.append(t["p1"] * np.exp(egim * (np.arange(N) - a)))
        t["id"] = t["d"] + ":" + t["t1"]
    if y:
        seviyeler.append(np.full(N, y["r"]))

    def seri_basi(maske):  # sonda kesintisiz doğru olan dizinin ilk günü
        if not len(maske) or not maske[-1]:
            return None
        i = len(maske) - 1
        while i > 0 and maske[i - 1]:
            i -= 1
        return i

    h = k = ""
    for tur, seviye in zip([x for x in (t, y) if x], seviyeler):
        ustte = C > seviye * 1.005
        i = seri_basi(ustte)
        if i is None or i < N - 10:
            continue
        if tur is t:
            t["id"] = "yesil:" + tarih[i]
        if V[i] >= 1.5 * V[i - 20:i].mean() > 0:
            h = tarih[i]
        biten = ustte[:-1] if gun_acik else ustte  # seans sürerken bugün "kapanış" sayılmaz
        if biten[-2:].all():
            k = tarih[i]
    s = d["Close"]
    i = seri_basi(((s > s.rolling(21).mean()) & (s > s.rolling(50).mean())).to_numpy())
    o = tarih[i] if i is not None else ""
    return {"t": t, "y": y, "h": h, "k": k, "o": o}

tamam, son, trend = [], {}, {}
for s in semboller:
    d = oku(s)
    if len(d) < 2:
        continue
    tamam.append(s)
    son[s] = round(float(d["Close"].iloc[-1]), 4)
    tr = tarama(d, d.index[-1] == bugun and (simdi.hour, simdi.minute) < (18, 30))
    if tr:
        trend[s] = tr
(out / "semboller.json").write_text(json.dumps(tamam))
(out / "son.json").write_text(json.dumps(son))
(out / "degisim.json").write_text(json.dumps(degisim))
(out / "trend.json").write_text(json.dumps(trend))
print(f"Trend/kanal bulunan: {len(trend)} hisse")
(out / "zaman.json").write_text(json.dumps(datetime.now(TR).strftime("%d.%m %H:%M")))
