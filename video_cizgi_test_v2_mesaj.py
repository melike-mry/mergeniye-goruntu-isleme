from pathlib import Path
from datetime import datetime
import csv
import time

import cv2
import numpy as np
from ultralytics import YOLO

from takip import NesneTakipci   # aynı klasördeki takip.py
from arac_mesaji import mesaj_olustur, mesaj_metni   # aynı klasördeki arac_mesaji.py

SURUM = "v2 + takip + renk profili + arac mesaji (v2, sekil-hat iliskisi) + cihaz secimi"


# ===================== AYARLAR =====================

VIDEO_YOLU = "video.mp4"

KLASOR = Path(__file__).resolve().parent
MODEL_YOLU = KLASOR / "best.pt"

GUVEN_ESIGI = 0.25

# Modelin çalışacağı donanım:
#   "cpu" : işlemci (her bilgisayarda çalışır)
#   "mps" : Apple Silicon Mac'in grafik işlemcisi (yalnızca Mac)
# "mps" kullanılamıyorsa program uyarı verip "cpu" ile devam eder.
CIHAZ = "mps"

# Önizleme penceresi. Ekransız çalışırken (SSH ile Orange Pi gibi) False yapın.
# False iken Q ile çıkılamaz; durdurmak için Terminal'de Ctrl+C (özet yine yazılır).
ONIZLEME = True

# ---- Hat rengi ----
# Hattın rengi her yıl şartnameye göre değişebilir. Hangi profil kullanılacak:
HAT_RENGI = "siyah"

# Her profil, HSV renk aralıklarından oluşur (OpenCV: H 0-179, S 0-255, V 0-255).
# Bir piksel aralıklardan HERHANGİ BİRİNE uyarsa hat adayı sayılır.
# Değerler mutlaka gerçek görüntüden ölçülmeli (hsv_olcum.py).
HAT_PROFILLERI = {
    "siyah": {
        # video.mp4 ölçümü:
        #   hat               H 96-101, S 202-255, V 62-87
        #   lacivert fayans   H 105-109,           V 90-103
        #   bacak gölgeleri             S 139-185
        "araliklar": [((0, 190, 0), (103, 255, 90))],
        "olculdu": True,
    },
    "kirmizi": {
        # Kırmızı, ton ölçeğinin iki ucundadır; iki aralık gerekir.
        # HENÜZ ÖLÇÜLMEDİ: değerler gerçek kamera kaydından ölçülünce yazılacak.
        "araliklar": None,
        "olculdu": False,
    },
}

# Kontur noktalarının bu orandan fazlası görüntü kenarındaysa aday elenir
# (görüntünün kenarı boyunca uzanan koyu bant, yüzey, gölge).
MAX_KENAR_ORANI = 0.25

# Çizgi aramasına görüntünün hangi yüksekliğinden başlanacağı.
# 0.0 = tüm görüntü. Aşağı bakan kamerada hat görüntünün her yerinde olabilir.
ROI_BASLANGIC = 0.0

MIN_ALAN_ORANI = 0.001

# Uzun kenar / kısa kenar oranı.
# Koyu, yuvarlak lekeleri elemek için kullanılır.
MIN_UZUNLUK_ORANI = 2.0

# Hattın görünen uzunluğu en az görüntünün uzun kenarının bu oranı kadar olmalı.
MIN_HAT_UZUNLUGU = 0.25

# Anomali hattın üstünde durunca hat parçalara bölünür.
# Aynı doğru üzerindeki parçalar birleştirilir.
PARCA_MIN_ORAN = 1.5
PARCA_MIN_UZUNLUK = 0.10
PARCA_MAX_UZAKLIK = 0.06    # görüntü genişliğine oranla
PARCA_MAX_ACI_FARKI = 15    # derece

# Hat dikeye göre bu açıdan daha yatıksa sapma hesaplanmaz.
YATAY_ACI_SINIRI = 70

MERKEZ_TOLERANSI = 0.12

ONIZLEME_GENISLIK = 960
ONIZLEME_YUKSEKLIK = 600
PENCERE_ADI = "Cizgi ve Anomali Testi"

# ===================================================


def onizleme_hazirla(goruntu):
    """Görüntüyü kırpmadan sabit boyutlu önizlemeye yerleştir."""
    h, w = goruntu.shape[:2]

    oran = min(
        ONIZLEME_GENISLIK / w,
        ONIZLEME_YUKSEKLIK / h,
    )

    yeni_w = max(1, round(w * oran))
    yeni_h = max(1, round(h * oran))

    kucuk = cv2.resize(
        goruntu,
        (yeni_w, yeni_h),
        interpolation=cv2.INTER_AREA,
    )

    tuval = np.zeros(
        (ONIZLEME_YUKSEKLIK, ONIZLEME_GENISLIK, 3),
        dtype=np.uint8,
    )

    x = (ONIZLEME_GENISLIK - yeni_w) // 2
    y = (ONIZLEME_YUKSEKLIK - yeni_h) // 2

    tuval[y:y + yeni_h, x:x + yeni_w] = kucuk

    return tuval


def _parca_bilgisi(kontur):
    (_, _), (kenar_a, kenar_b), _ = cv2.minAreaRect(kontur)
    uzun = max(kenar_a, kenar_b)
    kisa = max(min(kenar_a, kenar_b), 1.0)
    return uzun, uzun / kisa


def _dogru(noktalar):
    vx, vy, x0, y0 = cv2.fitLine(
        noktalar.astype(np.float32), cv2.DIST_L2, 0, 0.01, 0.01
    ).flatten()
    return float(vx), float(vy), float(x0), float(y0)


def _parcalari_birlestir(parcalar, genislik, uzun_kenar):
    """Aynı doğru üzerindeki kısa parçaları tek hat olarak birleştir."""
    if len(parcalar) < 2:
        return None

    parcalar = sorted(parcalar, key=lambda p: p[1], reverse=True)
    ana = parcalar[0][0]
    vx, vy, x0, y0 = _dogru(ana.reshape(-1, 2))
    ana_aci = np.degrees(np.arctan2(vy, vx)) % 180

    secilen = [ana]
    toplam = parcalar[0][1]

    for kontur, uzun in parcalar[1:]:
        pvx, pvy, _, _ = _dogru(kontur.reshape(-1, 2))
        aci = np.degrees(np.arctan2(pvy, pvx)) % 180
        fark = min(abs(aci - ana_aci), 180 - abs(aci - ana_aci))

        m = cv2.moments(kontur)
        if m["m00"] == 0:
            continue
        cx, cy = m["m10"] / m["m00"], m["m01"] / m["m00"]
        uzaklik = abs((cx - x0) * vy - (cy - y0) * vx)

        if (fark <= PARCA_MAX_ACI_FARKI
                and uzaklik <= genislik * PARCA_MAX_UZAKLIK):
            secilen.append(kontur)
            toplam += uzun

    if len(secilen) < 2 or toplam < uzun_kenar * MIN_HAT_UZUNLUGU:
        return None

    return secilen


def hat_maskesi(hsv):
    """Seçili profildeki renk aralıklarına uyan pikselleri işaretle."""
    araliklar = HAT_PROFILLERI[HAT_RENGI]["araliklar"]
    maske = None
    for alt, ust in araliklar:
        m = cv2.inRange(hsv, np.array(alt, dtype=np.uint8),
                        np.array(ust, dtype=np.uint8))
        maske = m if maske is None else cv2.bitwise_or(maske, m)
    return maske


def profili_kontrol_et():
    if HAT_RENGI not in HAT_PROFILLERI:
        raise ValueError(
            f"Bilinmeyen hat rengi: {HAT_RENGI}. "
            f"Seçenekler: {', '.join(HAT_PROFILLERI)}"
        )
    profil = HAT_PROFILLERI[HAT_RENGI]
    if not profil["olculdu"] or not profil["araliklar"]:
        raise ValueError(
            f'"{HAT_RENGI}" profilinin renk değerleri henüz ölçülmedi. '
            "Önce gerçek görüntüden ölçüp HAT_PROFILLERI içine yazın."
        )


def siyah_cizgiyi_bul(kare):
    h, w = kare.shape[:2]
    roi_y = int(h * ROI_BASLANGIC)
    roi = kare[roi_y:, :]
    roi_h = roi.shape[0]
    uzun_kenar = max(roi_h, w)

    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)

    maske = hat_maskesi(hsv)

    kernel = np.ones((3, 3), dtype=np.uint8)
    maske = cv2.morphologyEx(maske, cv2.MORPH_OPEN, kernel)
    maske = cv2.morphologyEx(maske, cv2.MORPH_CLOSE, kernel)

    konturlar, _ = cv2.findContours(
        maske, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE,
    )

    roi_alani = roi_h * w
    min_alan = roi_alani * MIN_ALAN_ORANI

    adaylar = []
    parcalar = []

    for kontur in konturlar:
        alan = cv2.contourArea(kontur)
        if alan < min_alan or alan > roi_alani * 0.65:
            continue

        # Görüntü kenarı boyunca uzanan bölgeyi ele.
        nk = kontur.reshape(-1, 2)
        kenarda = ((nk[:, 0] <= 1) | (nk[:, 0] >= w - 2) |
                   (nk[:, 1] <= 1) | (nk[:, 1] >= roi_h - 2))
        if np.mean(kenarda) > MAX_KENAR_ORANI:
            continue

        uzun, oran = _parca_bilgisi(kontur)

        # Yönü ne olursa olsun (dikey, yatay, çapraz) uzun ve ince olanı al.
        if oran >= MIN_UZUNLUK_ORANI and uzun >= uzun_kenar * MIN_HAT_UZUNLUGU:
            adaylar.append(kontur)
        elif oran >= PARCA_MIN_ORAN and uzun >= uzun_kenar * PARCA_MIN_UZUNLUK:
            parcalar.append((kontur, uzun))

    kesik = False
    if adaylar:
        secilenler = [max(adaylar, key=cv2.contourArea)]
    else:
        secilenler = _parcalari_birlestir(parcalar, w, uzun_kenar)
        if secilenler is None:
            return None, roi_y
        kesik = True

    noktalar = np.vstack(
        [k.reshape(-1, 2) for k in secilenler]
    ).astype(np.float32)
    if len(noktalar) < 10:
        return None, roi_y

    # Konturun noktalarından bir doğru geçir (her yönde çalışır).
    vx, vy, x0, y0 = _dogru(noktalar)

    # Doğruyu yalnızca hattın görüldüğü aralıkta çiz.
    t = (noktalar[:, 0] - x0) * vx + (noktalar[:, 1] - y0) * vy
    t1, t2 = np.percentile(t, 5), np.percentile(t, 95)
    p1 = (x0 + vx * t1, y0 + vy * t1)
    p2 = (x0 + vx * t2, y0 + vy * t2)

    # "Yakın" uç = görüntünün altına (araca) daha yakın olan uç.
    yakin, uzak = (p1, p2) if p1[1] >= p2[1] else (p2, p1)

    aci = float(np.degrees(np.arctan2(
        uzak[0] - yakin[0],
        yakin[1] - uzak[1],
    )))

    if abs(aci) > YATAY_ACI_SINIRI:
        # Hat neredeyse yatay: merkeze göre sapma anlamlı değil.
        sapma = None
        yon = "HAT YATAY"
    else:
        # Sapma: hattın, aranan bölgenin orta satırını kestiği nokta.
        orta_y = roi_h / 2
        orta_x = x0 + (orta_y - y0) * vx / vy if abs(vy) > 1e-6 else x0
        sapma = float(np.clip((orta_x - w / 2) / (w / 2), -1.0, 1.0))

        if sapma < -MERKEZ_TOLERANSI:
            yon = "SOLA YONEL"
        elif sapma > MERKEZ_TOLERANSI:
            yon = "SAGA YONEL"
        else:
            yon = "MERKEZDE"

    tam_konturlar = []
    for k in secilenler:
        k = k.copy()
        k[:, 0, 1] += roi_y
        tam_konturlar.append(k)

    def nokta(p):
        return (int(np.clip(p[0], 0, w - 1)),
                int(np.clip(p[1] + roi_y, 0, h - 1)))

    return {
        "konturlar": tam_konturlar,
        "yakin": nokta(yakin),
        "uzak": nokta(uzak),
        "sapma": sapma,
        "aci": aci,
        "yon": yon,
        "kesik": kesik,
    }, roi_y


def cihazi_sec():
    if CIHAZ != "mps":
        return CIHAZ
    try:
        import torch
        if torch.backends.mps.is_available():
            return "mps"
    except Exception:
        pass
    print("UYARI: MPS kullanılamıyor, model CPU ile çalışacak.")
    return "cpu"


def main():
    video_yolu = Path(VIDEO_YOLU).expanduser()

    profili_kontrol_et()

    if not MODEL_YOLU.is_file():
        raise FileNotFoundError(
            f"Model bulunamadı: {MODEL_YOLU}"
        )

    if not video_yolu.is_file():
        raise FileNotFoundError(
            f"Video bulunamadı: {video_yolu}"
        )

    model = YOLO(str(MODEL_YOLU))
    cihaz = cihazi_sec()
    video = cv2.VideoCapture(str(video_yolu))
    yazici = None

    kare_no = 0
    cizgi_bulunan = 0
    olay_sayisi = 0
    islem_sureleri = []
    son_hat_uclari = None      # (yakin, uzak) - en son bulunan hat
    son_hat_karesi = None
    tamamlandi = False

    try:
        if not video.isOpened():
            raise RuntimeError("Video açılamadı.")

        fps = video.get(cv2.CAP_PROP_FPS)
        w = int(video.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(video.get(cv2.CAP_PROP_FRAME_HEIGHT))

        if not np.isfinite(fps) or fps <= 0 or w <= 0 or h <= 0:
            raise RuntimeError("Video boyutu veya FPS okunamadı.")

        sonuc_klasoru = (
            KLASOR / "sonuclar"
            / datetime.now().strftime("cizgi_%Y%m%d_%H%M%S_%f")
        )
        sonuc_klasoru.mkdir(parents=True, exist_ok=True)

        video_ciktisi = sonuc_klasoru / "cizgi_ve_anomali.mp4"

        yazici = cv2.VideoWriter(
            str(video_ciktisi),
            cv2.VideoWriter_fourcc(*"mp4v"),
            fps,
            (w, h),
        )

        if not yazici.isOpened():
            raise RuntimeError("Çıktı videosu oluşturulamadı.")

        takipci = NesneTakipci(w, h)

        # Tek pencere; görüntü önceden sabit boyuta hazırlanır.
        if ONIZLEME:
            cv2.namedWindow(PENCERE_ADI, cv2.WINDOW_AUTOSIZE)

        print("Sürüm:", SURUM)
        print("Hat rengi profili:", HAT_RENGI)
        print("Model cihazı:", cihaz)
        print("Model sınıfları:", model.names)
        print("Çıkmak için video penceresinde Q veya Esc tuşuna bas."
              if ONIZLEME else "Önizleme kapalı. Durdurmak için Ctrl+C.")
        print("Sonuç klasörü:", sonuc_klasoru)

        with (
            open(
                sonuc_klasoru / "cizgi_sonuclari.csv",
                "w", newline="", encoding="utf-8-sig",
            ) as cizgi_dosyasi,
            open(
                sonuc_klasoru / "anomali_sonuclari.csv",
                "w", newline="", encoding="utf-8-sig",
            ) as anomali_dosyasi,
            open(
                sonuc_klasoru / "takip_sonuclari.csv",
                "w", newline="", encoding="utf-8-sig",
            ) as takip_dosyasi,
            open(
                sonuc_klasoru / "olaylar.csv",
                "w", newline="", encoding="utf-8-sig",
            ) as olay_dosyasi,
            open(
                sonuc_klasoru / "arac_mesajlari.jsonl",
                "w", encoding="utf-8",
            ) as mesaj_dosyasi,
        ):
            takip_csv = csv.writer(takip_dosyasi)
            olay_csv = csv.writer(olay_dosyasi)
            takip_csv.writerow([
                "kare", "video_saniye", "takip_id", "durum", "sinif",
                "sinif_payi", "son_guven", "x1", "y1", "x2", "y2",
                "kismi", "gorulmeyen_kare",
            ])
            olay_csv.writerow([
                "olay_no", "kare", "video_saniye", "takip_id", "sinif",
                "sinif_payi", "x1", "y1", "x2", "y2", "ilk_gorulen_kare",
            ])
            cizgi_csv = csv.writer(cizgi_dosyasi)
            anomali_csv = csv.writer(anomali_dosyasi)

            cizgi_csv.writerow([
                "kare", "video_saniye", "cizgi_bulundu",
                "sapma", "aci_derece", "yon", "kesik",
            ])

            anomali_csv.writerow([
                "kare", "video_saniye", "sinif", "guven",
                "x1", "y1", "x2", "y2",
            ])

            while True:
                ok, kare = video.read()

                if not ok:
                    tamamlandi = True
                    break

                t_basla = time.perf_counter()   # görüntü elimize geçti
                kare_no += 1
                saniye = (kare_no - 1) / fps

                # Her iki işlem de orijinal kareyi kullanır.
                bilgi, roi_y = siyah_cizgiyi_bul(kare)

                sonuc = model.predict(
                    source=kare,
                    conf=GUVEN_ESIGI,
                    imgsz=640,
                    device=cihaz,
                    verbose=False,
                )[0]

                goruntu = sonuc.plot()
                kutular = sonuc.boxes
                anomali_sayisi = (
                    len(kutular) if kutular is not None else 0
                )

                tespitler = []
                if kutular is not None:
                    for kutu in kutular:
                        sinif_id = int(kutu.cls.item())
                        guven = float(kutu.conf.item())
                        xyxy = kutu.xyxy[0].cpu().tolist()
                        tespitler.append(
                            (tuple(xyxy), model.names[sinif_id], guven))

                        anomali_csv.writerow([
                            kare_no,
                            round(saniye, 3),
                            model.names[sinif_id],
                            round(guven, 4),
                            *[round(deger, 1) for deger in xyxy],
                        ])

                # ---- Takip ve doğrulama ----
                durumlar, yeni_olaylar = takipci.guncelle(kare_no, tespitler)

                for d in durumlar:
                    x1, y1, x2, y2 = d["kutu"]
                    takip_csv.writerow([
                        kare_no, round(saniye, 3), d["takip_id"], d["durum"],
                        d["sinif"], round(d["sinif_payi"], 3),
                        round(d["son_guven"], 4),
                        round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1),
                        int(d["kismi"]), d["gorulmeyen_kare"],
                    ])
                    # Yalnızca şu an görülen ve doğrulanmış nesneyi çiz.
                    if d["durum"] == "DOGRULANDI":
                        cv2.rectangle(goruntu, (int(x1), int(y1)),
                                      (int(x2), int(y2)), (255, 255, 255), 3)
                        cv2.putText(
                            goruntu,
                            f'ID{d["takip_id"]} {d["sinif"].replace("anomali_", "")}',
                            (int(x1) + 2, max(12, int(y1) + 12)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1,
                        )

                for o in yeni_olaylar:
                    olay_sayisi += 1
                    x1, y1, x2, y2 = o["kutu"]
                    olay_csv.writerow([
                        olay_sayisi, kare_no, round(saniye, 3), o["takip_id"],
                        o["sinif"], round(o["sinif_payi"], 3),
                        round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1),
                        o["ilk_kare"],
                    ])
                    print(f'OLAY {olay_sayisi}: {saniye:.1f} sn, ID{o["takip_id"]},'
                          f' {o["sinif"]} (oy payı {o["sinif_payi"]:.2f})')

                # ---- Araca gidecek mesaj ----
                if bilgi is not None:
                    son_hat_uclari = (bilgi["yakin"], bilgi["uzak"])
                    son_hat_karesi = kare_no
                if son_hat_uclari is not None:
                    hat_referansi = (*son_hat_uclari, kare_no - son_hat_karesi)
                else:
                    hat_referansi = None

                islem_ms = (time.perf_counter() - t_basla) * 1000
                islem_sureleri.append(islem_ms)
                mesaj = mesaj_olustur(
                    kare_no, saniye, "video", islem_ms, w, h,
                    bilgi, durumlar, yeni_olaylar, hat_referansi,
                )
                mesaj_dosyasi.write(mesaj_metni(mesaj) + "\n")

                dogrulanan = [d for d in durumlar if d["durum"] == "DOGRULANDI"]
                dogrulanan_metni = ", ".join(
                    f'ID{d["takip_id"]} {d["sinif"].replace("anomali_", "")}'
                    for d in dogrulanan
                ) or "-"

                cv2.rectangle(
                    goruntu,
                    (0, roi_y),
                    (w - 1, h - 1),
                    (0, 255, 255),
                    2,
                )

                cv2.line(
                    goruntu,
                    (w // 2, roi_y),
                    (w // 2, h - 1),
                    (255, 255, 0),
                    2,
                )

                if bilgi is not None:
                    cizgi_bulunan += 1

                    cv2.drawContours(
                        goruntu,
                        bilgi["konturlar"],
                        -1,
                        (0, 255, 0),
                        2,
                    )

                    cv2.line(
                        goruntu,
                        bilgi["yakin"],
                        bilgi["uzak"],
                        (255, 0, 255),
                        3,
                    )

                    cv2.circle(
                        goruntu,
                        bilgi["yakin"],
                        6,
                        (0, 0, 255),
                        -1,
                    )

                    durum = bilgi["yon"]
                    sapma_metni = (
                        f'{bilgi["sapma"]:+.2f}'
                        if bilgi["sapma"] is not None else "--"
                    )
                    ayrinti = (
                        f'Sapma: {sapma_metni}'
                        f' | Aci: {bilgi["aci"]:+.1f}'
                        + (" | kesik hat" if bilgi["kesik"] else "")
                    )
                    renk = (0, 255, 0)

                    cizgi_csv.writerow([
                        kare_no,
                        round(saniye, 3),
                        1,
                        (round(bilgi["sapma"], 4)
                         if bilgi["sapma"] is not None else ""),
                        round(bilgi["aci"], 2),
                        durum,
                        int(bilgi["kesik"]),
                    ])

                else:
                    durum = "CIZGI KAYIP"
                    ayrinti = "Uygun siyah hat bulunamadi"
                    renk = (0, 0, 255)

                    cizgi_csv.writerow([
                        kare_no, round(saniye, 3),
                        0, "", "", durum, 0,
                    ])

                # Bilgi panelini önizlemeye ekle.
                # Orijinal videonun üstünü kapatmaz.
                onizleme = onizleme_hazirla(goruntu)

                panel = np.zeros(
                    (120, ONIZLEME_GENISLIK, 3),
                    dtype=np.uint8,
                )

                cv2.putText(
                    panel, f"{durum} | {ayrinti}",
                    (12, 30),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65, renk, 2,
                )

                cv2.putText(
                    panel,
                    f"Kare: {kare_no} | Video: {saniye:.1f} sn"
                    f" | Anomali: {anomali_sayisi} | Q: Cikis",
                    (12, 65),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (255, 255, 255), 1,
                )

                cv2.putText(
                    panel,
                    f"Dogrulanan: {dogrulanan_metni} | Olay: {olay_sayisi}",
                    (12, 100),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (255, 255, 255), 1,
                )

                ekran = np.vstack((panel, onizleme))

                yazici.write(goruntu)

                if ONIZLEME:
                    cv2.imshow(PENCERE_ADI, ekran)
                    tus = cv2.waitKey(1) & 0xFF
                    if tus in (ord("q"), ord("Q"), 27):
                        break

                if kare_no % 100 == 0:
                    print(f"{kare_no} kare işlendi.")

    except KeyboardInterrupt:
        print("\nTest kullanıcı tarafından durduruldu.")

    finally:
        video.release()

        if yazici is not None:
            yazici.release()

        if ONIZLEME:
            cv2.destroyAllWindows()

    if kare_no:
        if islem_sureleri:
            sureler = np.array(islem_sureleri)
            sure_metni = (
                f"Kare başına işlem süresi (okuma -> mesaj): ortalama "
                f"{sureler.mean():.1f} ms, medyan {np.median(sureler):.1f} ms, "
                f"%95'lik değer {np.percentile(sureler, 95):.1f} ms "
                "(karelerin %5'i bundan yavaş)\n"
                f"Bu sürelere göre ulaşılabilecek en yüksek hız: yaklaşık "
                f"{1000 / sureler.mean():.1f} kare/sn "
                "(önizleme ve video kaydı hariç)\n"
            )
        else:
            sure_metni = ""
        ozet = (
            f"Hat rengi profili: {HAT_RENGI}\n"
            f"Model cihazı: {cihaz}\n"
            f"Durum: {'Video sonuna ulaşıldı' if tamamlandi else 'Erken durduruldu'}\n"
            f"İşlenen kare: {kare_no}\n"
            f"Çizgi bulunan kare: {cizgi_bulunan}\n"
            f"Çizgi bulunamayan kare: {kare_no - cizgi_bulunan}\n"
            f"Doğrulanan anomali olayı: {olay_sayisi}\n"
            + sure_metni +
            "\nÇizgi bulunması, çizginin doğru seçildiğini kanıtlamaz.\n"
            "Anomali güven skorları doğruluk oranı değildir.\n"
            "Olay sayısı, videodaki gerçek nesne sayısı ile karşılaştırılmadan\n"
            "doğruluk ölçüsü olarak kullanılmamalıdır.\n"
        )

        (sonuc_klasoru / "ozet.txt").write_text(
            ozet, encoding="utf-8"
        )

        print("\n" + ozet)
        print("Sonuçlar:", sonuc_klasoru)


if __name__ == "__main__":
    main()