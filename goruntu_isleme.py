"""
Görüntü işleme modülü - kontrol yazılımı bunu AYNI PYTHON PROGRAMI içinde kullanır.

Bu modül yalnızca görüntüyü işler ve bir sözlük (araç mesajı) döndürür.
Cube'a, motorlara ya da başka bir yere HİÇBİR KOMUT GÖNDERMEZ.
Hareket kararını ve Cube'a gidecek komutları kontrol yazılımı üretir.

Kullanım:
    from goruntu_isleme import GoruntuIsleyici

    isleyici = GoruntuIsleyici()          # model bir kez yüklenir (birkaç saniye)
    while True:
        ok, kare = kamera.read()           # OpenCV BGR görüntü
        if not ok:
            break
        mesaj = isleyici.isle(kare)        # her kare için bir kez çağrılır
        hat = mesaj["hat"]                 # bulundu, sapma, aci_derece, yon, kesik
        anomaliler = mesaj["anomaliler"]   # yalnızca doğrulanmış nesneler
        yeni = mesaj["yeni_olaylar"]       # bu karede ilk kez doğrulananlar

Mesajın alanları arac_mesaji.py dosyasının başında açıklanmıştır (sürüm 2).
Bu, video_cizgi_test_v2_mesaj.py ile AYNI hesaplardır; o dosyadaki çizgi
fonksiyonları ve ayarları (renk profili, eşikler, model yolu) buradan kullanılır.

Önemli sınırlamalar:
    - Sapma ve konumlar görüntüdeki piksel oranlarıdır, gerçek mesafe DEĞİLDİR.
    - Güven ve sınıf payı doğruluk oranı DEĞİLDİR.
    - Eşikler şimdiye kadar yalnızca 144x256 dikey test videosunda denendi.
"""

import time

from ultralytics import YOLO

import video_cizgi_test_v2_mesaj as v2      # çizgi bulma ve ayarlar
from takip import NesneTakipci
from arac_mesaji import mesaj_olustur, mesaj_metni


class GoruntuIsleyici:
    def __init__(self, model_yolu=None, cihaz=None):
        """
        model_yolu: None ise video_cizgi_test_v2_mesaj.py'deki MODEL_YOLU (best.pt)
        cihaz     : None ise o dosyadaki CIHAZ ayarı ("mps" yoksa "cpu"'ya düşer)
        """
        v2.profili_kontrol_et()
        yol = model_yolu or v2.MODEL_YOLU
        self.model = YOLO(str(yol))
        self.cihaz = cihaz or v2.cihazi_sec()
        self.hat_rengi = v2.HAT_RENGI
        self.sifirla()

    def sifirla(self):
        """Takibi ve hat hafızasını sıfırlar (ör. yeni bir göreve başlarken)."""
        self.takipci = None
        self.boyut = None
        self.kare_no = 0
        self.baslangic = time.monotonic()
        self.son_hat_uclari = None
        self.son_hat_karesi = None
        # Ekrana çizim / hata ayıklama için son karenin ayrıntıları:
        self.son_hat_bilgisi = None
        self.son_durumlar = []
        self.son_tespitler = []

    def isle(self, kare, goruntu_zamani_s=None, zaman_kaynagi="kamera"):
        """
        Bir kareyi işler ve araç mesajını (dict) döndürür.

        goruntu_zamani_s: karenin alındığı an (saniye). Verilmezse isleyicinin
                          oluşturulmasından bu yana geçen süre kullanılır.
        zaman_kaynagi   : mesajda zamanın nereden geldiğini belirten metin.
        """
        t_basla = time.perf_counter()
        h, w = kare.shape[:2]
        if self.boyut is None:
            self.boyut = (w, h)
            self.takipci = NesneTakipci(w, h)
        elif self.boyut != (w, h):
            raise ValueError(
                f"Kare boyutu değişti: {self.boyut} -> {(w, h)}. "
                "Kamera ayarı değiştiyse sifirla() çağırın.")

        self.kare_no += 1
        if goruntu_zamani_s is None:
            goruntu_zamani_s = time.monotonic() - self.baslangic
            zaman_kaynagi = "isleyici_saati"

        bilgi, _ = v2.siyah_cizgiyi_bul(kare)

        sonuc = self.model.predict(
            source=kare, conf=v2.GUVEN_ESIGI, imgsz=640,
            device=self.cihaz, verbose=False,
        )[0]
        tespitler = []
        if sonuc.boxes is not None:
            for kutu in sonuc.boxes:
                sinif_id = int(kutu.cls.item())
                tespitler.append((tuple(kutu.xyxy[0].cpu().tolist()),
                                  self.model.names[sinif_id],
                                  float(kutu.conf.item())))

        durumlar, yeni_olaylar = self.takipci.guncelle(self.kare_no, tespitler)

        if bilgi is not None:
            self.son_hat_uclari = (bilgi["yakin"], bilgi["uzak"])
            self.son_hat_karesi = self.kare_no
        hat_referansi = None
        if self.son_hat_uclari is not None:
            hat_referansi = (*self.son_hat_uclari, self.kare_no - self.son_hat_karesi)

        islem_ms = (time.perf_counter() - t_basla) * 1000
        mesaj = mesaj_olustur(
            self.kare_no, goruntu_zamani_s, zaman_kaynagi, islem_ms, w, h,
            bilgi, durumlar, yeni_olaylar, hat_referansi,
        )

        self.son_hat_bilgisi = bilgi
        self.son_durumlar = durumlar
        self.son_tespitler = tespitler
        return mesaj

    @staticmethod
    def metne_cevir(mesaj):
        """Mesajı tek satırlık JSON metnine çevirir (kayıt için)."""
        return mesaj_metni(mesaj)
