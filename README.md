# Mergen – Görüntü İşleme 

TEKNOFEST İnsansız Su Altı Sistemleri (İleri) – Mergen takımı.
Hat (çizgi) takibi ve anomali (şekil) tespiti.

Bu depodaki kod Cube'a veya motorlara **komut göndermez**. Görüntü işleme
sonucunu bir sözlük (araç mesajı) olarak üretir; hareket komutlarını kontrol
yazılımı üretir.

## Dosyalar

| Dosya | Görevi |
|---|---|
| `goruntu_isleme.py` | Kontrol yazılımının kullanacağı modül (`GoruntuIsleyici`) |
| `ornek_kontrol.py` | Modülün kullanım örneği (komut üretmez) |
| `video_cizgi_test_v2_mesaj.py` | Video üzerinde tam test programı; çizgi bulma ve ayarlar burada |
| `takip.py` | Anomali takibi, doğrulama, tekrar görünme kuralı |
| `arac_mesaji.py` | Araç mesajı biçimi (sürüm 3) – alanların açıklaması dosyanın başında |
| `iliski.py` | Şekil–hat ilişkisi (UZERINDE / YANINDA / BILINMIYOR) |
| `best.pt` | YOLO modeli |
| `basari_olcumu/` | Etiketler ve başarı ölçüm programı |
| `cube_basinc.py` | Cube Orange (ArduSub) basınç/derinlik okuma testi (yalnızca okur) |
| `cube_okuma_testi.py` | Cube bağlantı ve mesaj listesi testi (yalnızca okur) |

## Kurulum

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Test videosu `video.mp4` (144x256, 30 fps, yaklaşık 14,5 dakika) depodadır.
Etiketler (`basari_olcumu/etiketler.csv`) bu videoya göre hazırlanmıştır.

## Kullanım

Kontrol yazılımı içinden:

```python
from goruntu_isleme import GoruntuIsleyici

isleyici = GoruntuIsleyici()
mesaj = isleyici.isle(kare)          # her kamera karesi için
mesaj["hat"]["sapma"], mesaj["anomaliler"], mesaj["yeni_olaylar"]
```

Video üzerinde tam test ve başarı ölçümü:

```bash
python video_cizgi_test_v2_mesaj.py      # sonuclar/ altına çıktı yazar
python basari_olcumu/degerlendir.py      # etiketlerle karşılaştırır
```

## Bilinen sınırlamalar

- Sapma ve konumlar görüntüdeki **oranlardır**, gerçek mesafe değildir.
- Model güveni ve sınıf payı **doğruluk oranı değildir**.
- Çizgi eşikleri ve renk profili yalnızca 144x256 dikey test videosunda
  denendi; aracın kamerasıyla yeniden denenmeli. Kırmızı profil ölçülmedi.
- Tekrar görünme kuralının süresi kare sayısıyla tanımlı (30 fps'de 2 sn).
- Başarı ölçümündeki etiketler tek bir video için elle (taslak olarak)
  hazırlandı; ayar ve ölçüm aynı videoyla yapıldı.
