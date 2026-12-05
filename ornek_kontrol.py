"""
Kontrol yazılımının görüntü işleme modülünü nasıl kullanacağını gösteren ÖRNEK.

Bu program hiçbir hareket komutu üretmez ve Cube'a bağlanmaz. Yalnızca her
kareyi GoruntuIsleyici'ye verip dönen bilgiyi ekrana ve dosyaya yazar.
Kontrol yazılımı, aşağıda "BURADA" yazan yerde bu bilgiyi kendi hareket
kararına çevirecektir.

Kullanım (pt_model_test klasöründe, .venv açıkken):
    python ornek_kontrol.py              # video.mp4 ile
    python ornek_kontrol.py video.mp4
    python ornek_kontrol.py 0            # 0 numaralı kamera ile
Durdurmak için Ctrl+C.
"""

import sys
import time

import cv2

from goruntu_isleme import GoruntuIsleyici


def main():
    kaynak = sys.argv[1] if len(sys.argv) > 1 else "video.mp4"
    kamera_mi = kaynak.isdigit()
    kamera = cv2.VideoCapture(int(kaynak) if kamera_mi else kaynak)
    if not kamera.isOpened():
        raise SystemExit(f"Kaynak açılamadı: {kaynak}")
    fps = kamera.get(cv2.CAP_PROP_FPS) or 30.0

    isleyici = GoruntuIsleyici()
    print("Model cihazı:", isleyici.cihaz, "| Hat rengi profili:", isleyici.hat_rengi)

    kare_sayisi = 0
    son_yazim = 0.0
    with open("ornek_kontrol_mesajlari.jsonl", "w", encoding="utf-8") as kayit:
        try:
            while True:
                ok, kare = kamera.read()
                if not ok:
                    break
                kare_sayisi += 1
                if kamera_mi:
                    mesaj = isleyici.isle(kare)              # zaman: işleyicinin saati
                else:
                    mesaj = isleyici.isle(kare, (kare_sayisi - 1) / fps, "video")
                kayit.write(isleyici.metne_cevir(mesaj) + "\n")

                # ---- BURADA kontrol yazılımı mesajı kullanır ----
                hat = mesaj["hat"]
                for takip_id in mesaj["yeni_olaylar"]:
                    a = next(x for x in mesaj["anomaliler"] if x["takip_id"] == takip_id)
                    print(f"  YENİ ANOMALİ: ID{takip_id} {a['sinif']}, "
                          f"hat ilişkisi {a['hat_iliskisi']['durum']}")
                simdi = time.monotonic()
                if simdi - son_yazim >= 1.0:
                    son_yazim = simdi
                    if hat["bulundu"]:
                        sapma = "-" if hat["sapma"] is None else f"{hat['sapma']:+.2f}"
                        print(f"kare {kare_sayisi:6d} | hat: {hat['yon']:<11} sapma {sapma}"
                              f" açı {hat['aci_derece']:+.0f}° | doğrulanmış anomali:"
                              f" {len(mesaj['anomaliler'])}")
                    else:
                        print(f"kare {kare_sayisi:6d} | hat bulunamadı | doğrulanmış anomali:"
                              f" {len(mesaj['anomaliler'])}")
        except KeyboardInterrupt:
            pass
    kamera.release()
    print(f"\n{kare_sayisi} kare işlendi. Mesajlar: ornek_kontrol_mesajlari.jsonl")
    print("Hiçbir hareket komutu üretilmedi, Cube'a bağlanılmadı.")


if __name__ == "__main__":
    main()
