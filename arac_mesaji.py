"""
Görüntü işlemeden araç kontrolüne giden mesaj (TASLAK, sürüm 3).

Her işlenen kare için bir mesaj üretilir. Şimdilik mesajlar bir dosyaya
(JSON Lines: her satırda bir mesaj) yazılır. Kontrol ekibinin kullandığı
iletişim yolu (ROS kanalı vb.) belli olunca aynı içerik oraya aktarılacak.

ÖNEMLİ:
- Konumlar görüntüdeki piksel konumunun oranıdır, GERÇEK MESAFE DEĞİLDİR.
  Gerçek mesafe için kamera kalibrasyonu, kameranın araç üzerindeki konumu
  ve açısı, araç derinliği / zemine uzaklık gibi ek bilgiler gerekir.
- "son_guven" modelin güven skorudur; doğruluk oranı değildir.
- Yalnızca ŞU AN görülen ve DOĞRULANMIŞ anomaliler gönderilir.
  Görülmeyen nesnenin eski konumu gönderilmez.

Alanlar
-------
mesaj_surumu        Biçim değişirse artar.
kare                İşlenen kare numarası.
goruntu_zamani_s    Görüntünün zamanı (saniye). Videoda video saati;
                    canlı kamerada görüntünün alındığı an olmalı.
zaman_kaynagi       "video" veya "kamera".
islem_suresi_ms     Görüntünün okunmasından mesajın hazırlanmasına kadar
                    geçen süre. Mesajın ne kadar "bayat" olduğunu gösterir.
goruntu             {"genislik", "yukseklik"} piksel.

hat.bulundu         true / false
hat.sapma           -1 ... +1. Hattın, görüntünün orta satırında görüntü
                    merkezine göre yatay konumu. + : hat sağda, - : solda.
                    Hat neredeyse yataysa veya bulunamadıysa null.
hat.aci_derece      Hattın dikeyle yaptığı açı. 0: tam ileri doğru,
                    + : ileri doğru sağa yatık, - : sola yatık. Bulunamadıysa null.
hat.yon             "MERKEZDE", "SOLA YONEL", "SAGA YONEL", "HAT YATAY",
                    "CIZGI KAYIP" (görüntü işleme önerisidir, motor komutu değildir).
hat.kesik           Hat, parçaların birleştirilmesiyle mi bulundu.

anomaliler[]        Şu an görülen, doğrulanmış nesneler:
  takip_id          Aynı nesne kareler boyunca aynı numarayı taşır.
  sinif             Son görülmelerin oylamasıyla belirlenen sınıf.
  sinif_payi        0-1. Oylamada kazanan sınıfın payı (düşükse sınıf belirsiz).
  son_guven         Bu karedeki model güven skoru.
  merkez_x, merkez_y  -1 ... +1. Kutu merkezinin görüntü merkezine göre konumu.
                    x: + sağ, y: + aşağı (görüntünün alt tarafı).
  alan_orani        Kutu alanı / görüntü alanı. Yakınlık hakkında kaba
                    bir ipucu verir; mesafe değildir.
  kismi             Kutu görüntü kenarına değiyor mu (nesne kısmen görünüyor).
  hat_iliskisi      Şeklin hatta göre konumu (ayrıntı: iliski.py):
    durum           "UZERINDE" / "YANINDA" / "BILINMIYOR"
    uzaklik         Kutu merkezinin hatta dik uzaklığı / görüntü genişliği.
    taraf           "SAG" / "SOL" / "UZERINDE" (hattın yakın ucundan uzağına bakarken)
    hat_yasi_kare   Kullanılan hat kaç kare önce bulundu (0 = bu karede).
                    Neyin anomali sayılacağına bu alanlara bakarak karar vermek
                    kontrol tarafının (şartnameye göre) işidir.
  onceki_takip_id   (sürüm 3) Bu nesne, kısa süre önce kaybolan ve kaybolduğu yere
                    yakın bir yerde yeniden görülen bir nesne sayıldıysa, o eski
                    nesnenin takip_id'si; değilse null. Böyle bir nesne için
                    yeni_olaylar'a kayıt GELMEZ (aynı nesne iki kez sayılmasın diye).
                    Ayar: takip.py içindeki TEKRAR_SURESI_KARE / TEKRAR_MAX_UZAKLIK.
yeni_olaylar[]      Bu karede İLK KEZ doğrulanan nesnelerin takip_id'leri.
                    Her nesne için yalnızca bir kez gelir. Tekrar görünme sayılan
                    nesneler (onceki_takip_id dolu) buraya eklenmez.
"""

import json

from iliski import hat_iliskisi

MESAJ_SURUMU = 3


def _yuvarla(deger, basamak=4):
    return None if deger is None else round(float(deger), basamak)


def mesaj_olustur(kare_no, goruntu_zamani_s, zaman_kaynagi, islem_suresi_ms,
                  genislik, yukseklik, hat_bilgisi, durumlar, yeni_olaylar,
                  hat_referansi=None):
    """
    hat_bilgisi : siyah_cizgiyi_bul() sonucu (dict) veya None
    durumlar    : NesneTakipci.guncelle() durum listesi
    yeni_olaylar: NesneTakipci.guncelle() yeni olay listesi
    hat_referansi: (yakin, uzak, hat_yasi_kare) - ilişki için kullanılacak
                   en son hat; yoksa None
    """
    if hat_referansi is None:
        hat_referansi = (None, None, None)
    ref_yakin, ref_uzak, ref_yas = hat_referansi
    if hat_bilgisi is not None:
        hat = {
            "bulundu": True,
            "sapma": _yuvarla(hat_bilgisi["sapma"]),
            "aci_derece": _yuvarla(hat_bilgisi["aci"], 2),
            "yon": hat_bilgisi["yon"],
            "kesik": bool(hat_bilgisi["kesik"]),
        }
    else:
        hat = {"bulundu": False, "sapma": None, "aci_derece": None,
               "yon": "CIZGI KAYIP", "kesik": False}

    anomaliler = []
    for d in durumlar:
        if d["durum"] != "DOGRULANDI":
            continue          # aday veya şu an görülmeyen: gönderilmez
        x1, y1, x2, y2 = d["kutu"]
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        anomaliler.append({
            "takip_id": d["takip_id"],
            "sinif": d["sinif"],
            "sinif_payi": _yuvarla(d["sinif_payi"], 3),
            "son_guven": _yuvarla(d["son_guven"]),
            "merkez_x": _yuvarla((cx - genislik / 2) / (genislik / 2)),
            "merkez_y": _yuvarla((cy - yukseklik / 2) / (yukseklik / 2)),
            "alan_orani": _yuvarla((x2 - x1) * (y2 - y1)
                                   / (genislik * yukseklik)),
            "kismi": bool(d["kismi"]),
            "hat_iliskisi": hat_iliskisi(
                d["kutu"], ref_yakin, ref_uzak, ref_yas, genislik),
            "onceki_takip_id": d.get("onceki_takip_id"),
        })

    return {
        "mesaj_surumu": MESAJ_SURUMU,
        "kare": kare_no,
        "goruntu_zamani_s": _yuvarla(goruntu_zamani_s, 3),
        "zaman_kaynagi": zaman_kaynagi,
        "islem_suresi_ms": _yuvarla(islem_suresi_ms, 1),
        "goruntu": {"genislik": genislik, "yukseklik": yukseklik},
        "hat": hat,
        "anomaliler": anomaliler,
        "yeni_olaylar": [o["takip_id"] for o in yeni_olaylar],
    }


def mesaj_metni(mesaj):
    """Mesajı tek satırlık JSON metnine çevir."""
    return json.dumps(mesaj, ensure_ascii=False, separators=(",", ":"))
