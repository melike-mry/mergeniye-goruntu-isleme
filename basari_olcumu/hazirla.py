"""
Etiketleme taslağı (etiketler.csv) ve kontrol resimlerini hazırlar.
Bir kez çalıştırılır; etiketler elle doldurulduktan sonra tekrar çalıştırmayın,
yoksa doldurduğunuz etiketler.csv silinip yerine boş taslak yazılır.

Kullanım (basari_olcumu klasöründe):
    python hazirla.py ../sonuclar/cizgi_..../  ../video.mp4
"""
import os
if os.path.exists("etiketler.csv"):
    raise SystemExit("etiketler.csv zaten var; üzerine yazılmadı. Yeniden hazırlamak için önce dosyanın adını değiştirin.")
import sys, cv2, numpy as np, pandas as pd
klasor, video = sys.argv[1], sys.argv[2]
t = pd.read_csv(f"{klasor}/takip_sonuclari.csv", encoding="utf-8-sig")
o = pd.read_csv(f"{klasor}/olaylar.csv", encoding="utf-8-sig")
gorunen = t[t.durum != "GORULMUYOR"]
satirlar = []
for tid, g in gorunen.groupby("takip_id"):
    ol = o[o.takip_id == tid]
    if len(ol) == 0 and len(g) < 5:   # 5 kareden kısa, olay vermemiş izler alınmadı
        continue
    if len(ol):
        kare = int(ol.kare.iloc[0]); sistem = "OLAY_VERDI"; sinif = ol.sinif.iloc[0]
    else:
        kare = int(g.loc[g.son_guven.idxmax(), "kare"]); sistem = "ONAYLAMADI"
        sinif = g.sinif.mode()[0]
    k = g[g.kare == kare].iloc[0]
    satirlar.append(dict(takip_id=tid, baslangic_s=round(g.video_saniye.min(), 1),
        bitis_s=round(g.video_saniye.max(), 1), sistem=sistem, sistem_sinifi=sinif,
        kare=kare, x1=k.x1, y1=k.y1, x2=k.x2, y2=k.y2))
d = pd.DataFrame(satirlar).sort_values("baslangic_s").reset_index(drop=True)
d.insert(0, "no", range(1, len(d) + 1))

cap = cv2.VideoCapture(video)
kucuk = []
for _, r in d.iterrows():
    cap.set(cv2.CAP_PROP_POS_FRAMES, r.kare - 1)
    ok, k = cap.read()
    k = cv2.resize(k, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    renk = (0, 200, 0) if r.sistem == "OLAY_VERDI" else (0, 140, 255)
    cv2.rectangle(k, (int(r.x1 * 2), int(r.y1 * 2)), (int(r.x2 * 2), int(r.y2 * 2)), renk, 2)
    bant = np.full((54, k.shape[1], 3), 255, np.uint8)
    cv2.putText(bant, f"#{r.no}  {r.baslangic_s:.1f}-{r.bitis_s:.1f} s", (4, 18),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
    cv2.putText(bant, r.sistem_sinifi.replace("anomali_", ""), (4, 34),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
    cv2.putText(bant, "olay verdi" if r.sistem == "OLAY_VERDI" else "onaylamadi", (4, 50),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, renk, 1, cv2.LINE_AA)
    kucuk.append(np.vstack([bant, k]))
sutun = 8
for s in range(0, len(kucuk), 32):
    parca = kucuk[s:s + 32]
    while len(parca) % sutun:
        parca.append(np.full_like(kucuk[0], 255))
    satir = [np.hstack(parca[i:i + sutun]) for i in range(0, len(parca), sutun)]
    cv2.imwrite(f"etiket_resimleri_{s // 32 + 1}.jpg", np.vstack(satir), [cv2.IMWRITE_JPEG_QUALITY, 88])

e = d[["no", "baslangic_s", "bitis_s", "sistem", "sistem_sinifi"]].copy()
e["gercek_mi"] = ""          # evet / hayir
e["gercek_sinif"] = e.sistem_sinifi   # yanlışsa düzeltilecek
e["ayni_nesne_no"] = ""      # başka bir satırla aynı nesneyse o satırın no'su
e["not"] = ""
e.to_csv("etiketler.csv", index=False)
print(len(e), "satir;", (e.sistem == "OLAY_VERDI").sum(), "olay +", (e.sistem != "OLAY_VERDI").sum(), "onaylanmamis iz")
