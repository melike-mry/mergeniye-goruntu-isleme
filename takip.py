"""
Anomali tespitleri için takip ve doğrulama katmanı.

Neden var?
  Model tek tek karelerde hata yapabiliyor:
  - aynı nesneyi bir karede bulup sonraki karede kaçırıyor,
  - aynı nesneye karede kareye farklı sınıf adı veriyor,
  - görüntü kenarındaki küçük parçalara düşük güvenle etiket veriyor.
  Bu katman tek kareye güvenmez; nesneyi kareler boyunca takip eder.

Nasıl çalışır?
  1. Aynı karede aynı yere konmuş kutular tek kutuya indirilir.
  2. Her kutu, önceki karedeki takiplerle örtüşmesine (IoU) göre eşleştirilir.
     Eşleştirmede sınıf adına bakılmaz, çünkü sınıf karede kareye değişebiliyor.
  3. Bir takip, nesne en az DOGRULAMA_KARE kez TAM görülünce (kutu görüntü
     kenarına değmeden) DOGRULANDI olur. Kenara değen kutular takibi sürdürür
     ama doğrulamaya sayılmaz; çünkü kısmen görünen nesnede sınıf güvenilmez.
     Her takip için yalnızca bir kez "olay" üretilir.
  4. Sınıf adı, son SINIF_PENCERESI görülmenin güven ağırlıklı oylamasıyla
     verilir. Görüntü kenarına değen kutuların oyu daha az sayılır.
  5. Nesne görülmezse takip KAYIP_TOLERANSI kare boyunca bekletilir
     (durum: GORULMUYOR). Bu sürede konum bilgisi "güncel" değildir.
     Süre dolunca takip silinir; eski bilgi geçerli sayılmaz.

  6. (İsteğe bağlı, TEKRAR_SURESI_KARE > 0 ise) Doğrulanmış bir nesne
     kaybolduktan kısa süre sonra, kaybolduğu YERE YAKIN bir yerde yeni bir
     takip başlarsa (ve ikisi hiç aynı anda görülmediyse), yenisi "aynı
     nesnenin tekrar görünmesi" sayılır: DOGRULANDI olur ama YENİ OLAY
     ÜRETİLMEZ; durumda "onceki_takip_id" doldurulur.
     "Yakın", kutu merkezleri arasındaki farkın görüntü genişliği/yüksekliğine
     ORANIDIR; gerçek mesafe değildir. Yalnızca süreye bakan kural denendi ve
     gerçek yeni nesneleri de bastırdığı için reddedildi (5 Aralık ölçümü).

Bu katman modelin hatalarını düzeltmez; yalnızca kısa süreli hataların
karara dönüşmesini zorlaştırır.
"""

from collections import deque

# ===================== AYARLAR =====================

ESLESME_IOU = 0.3          # kutu ile takip bu kadar örtüşürse aynı nesne sayılır
AYNI_KARE_IOU = 0.6        # aynı karede bu kadar örtüşen kutular tek nesnedir
DOGRULAMA_KARE = 5         # nesne kaç kez TAM görülünce doğrulanır
DOGRULAMA_PENCERESI = 10   # ...ve bu görülmeler en fazla kaç karelik süre içinde olmalı
KAYIP_TOLERANSI = 15       # nesne kaç kare görülmezse takip silinir (30 fps'de 0,5 sn)
SINIF_PENCERESI = 15       # sınıf oylamasında son kaç görülme kullanılır
KENAR_PAYI = 2             # kutu görüntü kenarına bu kadar pikselden yakınsa "kısmi"
KISMI_OY_AGIRLIGI = 0.3    # kısmi kutuların oyu bu oranla çarpılır
TEKRAR_SURESI_KARE = 60    # 0 = kapalı. >0: kaybolan doğrulanmış nesneden sonra bu kadar
                           # kare (30 fps'de 2 sn) içinde başlayan takip "tekrar" olabilir
TEKRAR_MAX_UZAKLIK = 0.4   # ...ve ilk kutusunun merkezi, eskisinin son kutusunun merkezine
                           # görüntü boyutuna oranla bu kadar yakınsa (oran, mesafe değil)

# ===================================================


def iou(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    kesisim = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    alan_a = (a[2] - a[0]) * (a[3] - a[1])
    alan_b = (b[2] - b[0]) * (b[3] - b[1])
    birlesim = alan_a + alan_b - kesisim
    return kesisim / birlesim if birlesim > 0 else 0.0


class Takip:
    def __init__(self, takip_id, kutu, kare_no):
        self.id = takip_id
        self.kutu = kutu
        self.ilk_kutu = kutu
        self.ilk_kare = kare_no
        self.son_gorulme = kare_no
        self.gorulme_kareleri = deque(maxlen=DOGRULAMA_KARE)
        self.oylar = deque(maxlen=SINIF_PENCERESI)   # (sınıf, ağırlık)
        self.son_guven = 0.0
        self.kismi = False
        self.dogrulandi = False
        self.onceki_takip_id = None   # tekrar sayıldıysa önceki takibin numarası

    def guncelle(self, kare_no, kutu, adaylar, kismi):
        """adaylar: bu kutu için [(sınıf, güven), ...]"""
        self.kutu = kutu
        self.son_gorulme = kare_no
        if not kismi:
            self.gorulme_kareleri.append(kare_no)   # yalnızca tam görülmeler
        self.kismi = kismi
        self.son_guven = max(g for _, g in adaylar)
        agirlik = KISMI_OY_AGIRLIGI if kismi else 1.0
        for sinif, guven in adaylar:
            self.oylar.append((sinif, guven * agirlik))

    def sinif(self):
        """Güven ağırlıklı oylama: (sınıf, oy payı 0-1)."""
        toplam = {}
        for s, a in self.oylar:
            toplam[s] = toplam.get(s, 0.0) + a
        if not toplam:
            return None, 0.0
        kazanan = max(toplam, key=toplam.get)
        hepsi = sum(toplam.values())
        return kazanan, (toplam[kazanan] / hepsi if hepsi > 0 else 0.0)

    def dogrulama_kosulu(self):
        g = self.gorulme_kareleri
        return (len(g) >= DOGRULAMA_KARE
                and g[-1] - g[0] < DOGRULAMA_PENCERESI)


class NesneTakipci:
    def __init__(self, genislik, yukseklik):
        self.w = genislik
        self.h = yukseklik
        self.takipler = []
        self.sonraki_id = 1
        self.dogrulanmis_gecmis = {}   # takip_id -> (son görüldüğü kare, son kutu)

    def _kismi_mi(self, kutu):
        x1, y1, x2, y2 = kutu
        return (x1 <= KENAR_PAYI or y1 <= KENAR_PAYI
                or x2 >= self.w - KENAR_PAYI or y2 >= self.h - KENAR_PAYI)

    @staticmethod
    def _ayni_kareyi_birlestir(tespitler):
        """Aynı nesneye konmuş birden fazla kutuyu tek kutuda topla."""
        tespitler = sorted(tespitler, key=lambda t: t[2], reverse=True)
        gruplar = []
        for kutu, sinif, guven in tespitler:
            for g in gruplar:
                if iou(g["kutu"], kutu) >= AYNI_KARE_IOU:
                    g["adaylar"].append((sinif, guven))
                    break
            else:
                gruplar.append({"kutu": kutu, "adaylar": [(sinif, guven)]})
        return gruplar

    def _onceki_nesne(self, yeni):
        """Yeni doğrulanan takip, kısa süre önce kaybolan doğrulanmış bir nesnenin
        tekrar görünmesi olabilir mi? Olabilirse o takibin numarasını döndürür."""
        if TEKRAR_SURESI_KARE <= 0:
            return None
        aday, en_yakin = None, None
        yx = (yeni.ilk_kutu[0] + yeni.ilk_kutu[2]) / 2 / self.w
        yy = (yeni.ilk_kutu[1] + yeni.ilk_kutu[3]) / 2 / self.h
        for takip_id, (son_kare, son_kutu) in self.dogrulanmis_gecmis.items():
            if takip_id == yeni.id:
                continue
            bosluk = yeni.ilk_kare - son_kare
            # Eski nesne, yenisi ilk görüldüğünde artık görülmüyor olmalı
            # (aynı anda görüldülerse iki ayrı nesnedir).
            if not 0 < bosluk <= TEKRAR_SURESI_KARE:
                continue
            ex = (son_kutu[0] + son_kutu[2]) / 2 / self.w
            ey = (son_kutu[1] + son_kutu[3]) / 2 / self.h
            uzaklik = ((yx - ex) ** 2 + (yy - ey) ** 2) ** 0.5
            if uzaklik <= TEKRAR_MAX_UZAKLIK and (en_yakin is None or uzaklik < en_yakin):
                aday, en_yakin = takip_id, uzaklik
        return aday

    def guncelle(self, kare_no, tespitler):
        """
        tespitler: [((x1, y1, x2, y2), sınıf_adı, güven), ...]
        Dönüş: (durum listesi, bu karede doğrulanan yeni olaylar)
        """
        gruplar = self._ayni_kareyi_birlestir(tespitler)

        # IoU'su en yüksek çiftlerden başlayarak eşleştir.
        ciftler = []
        for ti, t in enumerate(self.takipler):
            for gi, g in enumerate(gruplar):
                o = iou(t.kutu, g["kutu"])
                if o >= ESLESME_IOU:
                    ciftler.append((o, ti, gi))
        ciftler.sort(reverse=True)

        eslesen_t, eslesen_g = set(), set()
        for _, ti, gi in ciftler:
            if ti in eslesen_t or gi in eslesen_g:
                continue
            eslesen_t.add(ti)
            eslesen_g.add(gi)
            g = gruplar[gi]
            self.takipler[ti].guncelle(
                kare_no, g["kutu"], g["adaylar"], self._kismi_mi(g["kutu"]))

        for gi, g in enumerate(gruplar):
            if gi in eslesen_g:
                continue
            t = Takip(self.sonraki_id, g["kutu"], kare_no)
            self.sonraki_id += 1
            t.guncelle(kare_no, g["kutu"], g["adaylar"],
                       self._kismi_mi(g["kutu"]))
            self.takipler.append(t)

        # Uzun süre görülmeyen takipleri sil.
        self.takipler = [
            t for t in self.takipler
            if kare_no - t.son_gorulme <= KAYIP_TOLERANSI
        ]

        yeni_olaylar = []
        durumlar = []
        for t in self.takipler:
            if not t.dogrulandi and t.dogrulama_kosulu():
                t.dogrulandi = True
                t.onceki_takip_id = self._onceki_nesne(t)
                if t.onceki_takip_id is None:
                    sinif, pay = t.sinif()
                    yeni_olaylar.append({
                        "takip_id": t.id, "sinif": sinif, "sinif_payi": pay,
                        "kutu": t.kutu, "kismi": t.kismi,
                        "ilk_kare": t.ilk_kare,
                    })
                # onceki_takip_id doluysa: muhtemelen aynı nesne, olay üretilmez.
            if t.dogrulandi:
                self.dogrulanmis_gecmis[t.id] = (t.son_gorulme, t.kutu)

            sinif, pay = t.sinif()
            gorulmeyen = kare_no - t.son_gorulme
            if gorulmeyen > 0:
                durum = "GORULMUYOR"
            elif t.dogrulandi:
                durum = "DOGRULANDI"
            else:
                durum = "ADAY"
            durumlar.append({
                "takip_id": t.id, "durum": durum,
                "sinif": sinif, "sinif_payi": pay,
                "son_guven": t.son_guven, "kutu": t.kutu,
                "kismi": t.kismi, "gorulmeyen_kare": gorulmeyen,
                "dogrulandi": t.dogrulandi,
                "onceki_takip_id": t.onceki_takip_id,
            })

        return durumlar, yeni_olaylar
