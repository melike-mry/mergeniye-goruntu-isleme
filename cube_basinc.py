"""
Cube Orange (ArduSub) - dış basınç sensöründen derinlik hesabı ve (isteğe bağlı)
Cube'a basit bir değer mesajı gönderme.

İKİ ÇALIŞMA ŞEKLİ
    oku    (varsayılan): Cube'a HİÇBİR ŞEY GÖNDERMEZ. Basıncı okur, derinliği
                         hesaplar, ekrana ve CSV dosyasına yazar.
    gonder             : Yukarıdakine ek olarak, hesaplanan derinliği saniyede bir
                         NAMED_VALUE_FLOAT mesajı ("MRG_DERIN") olarak Cube'a yollar.
                         Bu mesaj motor, mod veya kilit (arm) komutu DEĞİLDİR;
                         yalnızca adı ve sayısal değeri olan bir bilgi mesajıdır.
                         Heartbeat de gönderilmez.
                         Araç kilitli değilse (ARMED) gönderim yapılmaz.

Kullanım (Mac Terminal, .venv açıkken, QGroundControl KAPALI):
    python cube_basinc.py                              # port otomatik, sadece okur
    python cube_basinc.py /dev/cu.usbmodem1301         # sadece okur
    python cube_basinc.py /dev/cu.usbmodem1301 gonder  # okur + Cube'a gönderir
Durdurmak için Ctrl+C.

Notlar
    - İlk SIFIRLAMA_SURESI saniyede dış sensörün ortalaması "yüzey basıncı" kabul
      edilir. Bu sürede sensöre dokunmayın.
    - Derinlik = (basınç - yüzey basıncı) / (yoğunluk x g). Havada parmakla
      bastırınca çıkan "derinlik" gerçek bir derinlik değil, o basınca denk gelen
      su yüksekliğidir.
    - "5'li ort." sütunu son 5 okumanın ortalamasıdır; gönderim modunda Cube'a
      bu değer gider.
    - Sensörün sıcaklığı hızlı değişiyorsa (ör. suya yeni girdiyse) satır
      "SICAKLIK DEĞİŞİYOR" olarak işaretlenir; o anki derinlik güvenilir değildir.
    - Cube'daki ekip betiğinin yayınladığı BAR30_HAM ve BAR30_FLT değerleri
      (NAMED_VALUE_FLOAT, birim cm; ekip bilgisi) da okunur ve kaydedilir.
    - Karşılaştırma için ArduSub'ın kendi hesapladığı derinlik de yazılır.
      Bu değer GLOBAL_POSITION_INT.relative_alt alanından alınır (milimetre,
      aşağısı negatif); burada pozitif metreye çevrilir. VFR_HUD.alt
      kullanılmaz: aracın dünya konumu ayarlı olmadığında hep 0 kalıyor
      (5 Aralık QGC testi).
"""

import csv
from collections import deque
import glob
import os
import sys
import time

from pymavlink import mavutil

# ----------------------------- AYARLAR --------------------------------------
# 4 Aralık testinde bastırınca yalnızca 3. sensör (SCALED_PRESSURE3) değişti;
# bu yüzden dış derinlik sensörü olarak o seçildi. Cube'un BARO ayarları
# değişirse burası da değişmeli.
DIS_SENSOR = "SCALED_PRESSURE3"
SU_YOGUNLUGU = 997.0       # kg/m3, tatlı su. Havuz suyu farklıysa değiştirin.
YERCEKIMI = 9.80665        # m/s2
SIFIRLAMA_SURESI = 5       # saniye
GONDERIM_ADI = "MRG_DERIN" # NAMED_VALUE_FLOAT adı (en fazla 10 karakter)
# 5 Aralık bardak testinden: sensör dinlenirken tek okuma ±2,3 mm oynuyor,
# son 5 okumanın ortalaması ±1,2 mm. Bu yüzden derinlik 5 okumanın ortalaması
# olarak da verilir.
ORTALAMA_PENCERESI = 5     # okuma (saniyede bir)
# Aynı testte sıcaklık sabitken değişim ~0,01 °C/sn, sensör suda soğurken
# ~0,11 °C/sn idi ve soğurken basınç beklenen yönde artmadı. Sıcaklık bundan
# hızlı değişiyorsa derinlik "güvenilmez" işaretlenir. Eşik tek testten seçildi.
SICAKLIK_DEGISIM_ESIGI = 0.05  # °C/sn
SICAKLIK_PENCERESI = 5         # saniye
KAYIT_KLASORU = "sonuclar"
VARSAYILAN_HIZ = 115200
# ---------------------------------------------------------------------------


def portu_bul():
    adaylar = sorted(glob.glob("/dev/cu.usbmodem*") + glob.glob("/dev/ttyACM*"))
    if not adaylar:
        print("USB'de Cube bulunamadı. Portları görmek için:  ls /dev/cu.usb*")
        sys.exit(1)
    if len(adaylar) > 1:
        print("Birden fazla port var, ilki deneniyor:", adaylar)
    return adaylar[0]


def otopilotu_bekle(baglanti):
    """autopilot alanı INVALID olmayan ilk heartbeat'i döndürür."""
    bitis = time.time() + 10
    while time.time() < bitis:
        m = baglanti.recv_match(type="HEARTBEAT", blocking=True, timeout=1)
        if m is not None and m.autopilot != mavutil.mavlink.MAV_AUTOPILOT_INVALID:
            return m
    return None


def armed_mi(hb):
    return bool(hb.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)


def derinlik_hesapla(basinc_hpa, yuzey_hpa):
    return (basinc_hpa - yuzey_hpa) * 100.0 / (SU_YOGUNLUGU * YERCEKIMI)


def main():
    argumanlar = [a for a in sys.argv[1:] if a not in ("gonder", "oku")]
    gonder = "gonder" in sys.argv[1:]
    port = argumanlar[0] if argumanlar else portu_bul()
    hiz = int(argumanlar[1]) if len(argumanlar) > 1 else VARSAYILAN_HIZ

    print(f"Port: {port}  Hız: {hiz}")
    print("Çalışma şekli:", "OKU + GÖNDER (NAMED_VALUE_FLOAT)" if gonder
          else "SADECE OKU (Cube'a hiçbir şey gönderilmez)")

    # Kaynak kimliği: 255 = yer istasyonu sistemi, 191 = yardımcı bilgisayar bileşeni.
    baglanti = mavutil.mavlink_connection(port, baud=hiz,
                                          source_system=255, source_component=191)

    print("Otopilot heartbeat'i bekleniyor...")
    hb = otopilotu_bekle(baglanti)
    if hb is None:
        print("Otopilot heartbeat'i gelmedi. Port yanlış olabilir ya da port"
              " başka programda (QGroundControl) açık.")
        sys.exit(1)
    oto_sistem, oto_bilesen = hb.get_srcSystem(), hb.get_srcComponent()
    print(f"Bağlandı: sistem {oto_sistem} / bileşen {oto_bilesen}, "
          f"mod {mavutil.mode_string_v10(hb)}, "
          f"{'ARMED' if armed_mi(hb) else 'kilitli (disarmed)'}")

    if gonder and armed_mi(hb):
        print("Araç ARMED durumda. Güvenlik için gönderim yapılmayacak. Çıkılıyor.")
        sys.exit(1)

    # ---- 1) Yüzey basıncını ölç ----
    print(f"\nYüzey basıncı ölçülüyor ({SIFIRLAMA_SURESI} sn). Sensöre DOKUNMAYIN...")
    ornekler = []
    bitis = time.time() + SIFIRLAMA_SURESI
    while time.time() < bitis:
        m = baglanti.recv_match(type=DIS_SENSOR, blocking=True, timeout=1)
        if m is not None:
            ornekler.append(m.press_abs)
    if len(ornekler) < 3:
        print(f"{DIS_SENSOR} mesajı yeterince gelmedi ({len(ornekler)} adet). Çıkılıyor.")
        sys.exit(1)
    yuzey = sum(ornekler) / len(ornekler)
    oynama = max(ornekler) - min(ornekler)
    print(f"Yüzey basıncı: {yuzey:.2f} hPa  ({len(ornekler)} örnek, "
          f"en büyük-en küçük farkı {oynama:.2f} hPa)")
    if oynama > 2.0:
        print("UYARI: Sıfırlama sırasında basınç fazla oynadı; sensöre dokunulmuş"
              " olabilir. Programı yeniden başlatmanız önerilir.")

    # ---- 2) Kayıt dosyası ----
    os.makedirs(KAYIT_KLASORU, exist_ok=True)
    dosya_adi = os.path.join(KAYIT_KLASORU,
                             time.strftime("basinc_%Y%m%d_%H%M%S.csv"))
    dosya = open(dosya_adi, "w", newline="")
    yazici = csv.writer(dosya)
    yazici.writerow(["saat", "gecen_s", "basinc_hpa", "sicaklik_c",
                     "hesaplanan_derinlik_m", "ortalama_derinlik_m",
                     "sicaklik_degisimi_c_sn", "guvenilir",
                     "ardusub_derinlik_m", "bar30_ham_cm", "bar30_flt_cm",
                     "gonderildi", "armed"])

    # ---- 3) Döngü ----
    print(f"\nKayıt: {dosya_adi}")
    print("Durdurmak için Ctrl+C.\n")
    print("   saat    | basınç (hPa) | sıcaklık | derinlik | 5'li ort. | ArduSub  | BAR30_FLT | durum")
    baslangic = time.time()
    sonraki = baslangic
    son_basinc = None
    son_konum = None
    bar30 = {}   # ekip betiğinin değerleri (cm)
    simdi_armed = False
    gonderilen = 0
    son_derinlikler = deque(maxlen=ORTALAMA_PENCERESI)
    son_sicakliklar = deque()   # (zaman, sıcaklık)
    try:
        while True:
            m = baglanti.recv_match(type=[DIS_SENSOR, "GLOBAL_POSITION_INT", "HEARTBEAT", "NAMED_VALUE_FLOAT"],
                                    blocking=True, timeout=1)
            if m is not None:
                tip = m.get_type()
                if tip == DIS_SENSOR:
                    son_basinc = m
                elif (tip == "GLOBAL_POSITION_INT"
                      and m.get_srcSystem() == oto_sistem):
                    son_konum = m
                elif tip == "NAMED_VALUE_FLOAT" and m.get_srcSystem() == oto_sistem:
                    ad = m.name.decode() if isinstance(m.name, bytes) else m.name
                    ad = ad.rstrip("\x00")
                    if ad in ("BAR30_HAM", "BAR30_FLT"):
                        bar30[ad] = m.value
                elif (tip == "HEARTBEAT" and m.get_srcSystem() == oto_sistem
                      and m.get_srcComponent() == oto_bilesen):
                    simdi_armed = armed_mi(m)

            if time.time() < sonraki:
                continue
            sonraki += 1.0

            if son_basinc is None:
                print(f"  {time.strftime('%H:%M:%S')}  | basınç verisi yok")
                continue

            p = son_basinc.press_abs
            sicaklik = son_basinc.temperature / 100.0
            derinlik = derinlik_hesapla(p, yuzey)
            simdi = time.time()

            son_derinlikler.append(derinlik)
            ortalama = sum(son_derinlikler) / len(son_derinlikler)

            son_sicakliklar.append((simdi, sicaklik))
            while simdi - son_sicakliklar[0][0] > SICAKLIK_PENCERESI:
                son_sicakliklar.popleft()
            t0, s0 = son_sicakliklar[0]
            degisim = (sicaklik - s0) / (simdi - t0) if simdi - t0 >= 2 else 0.0
            guvenilir = abs(degisim) <= SICAKLIK_DEGISIM_ESIGI
            ardusub = (-son_konum.relative_alt / 1000.0) if son_konum is not None else None

            durum = "-" if guvenilir else f"SICAKLIK DEĞİŞİYOR ({degisim:+.2f} °C/sn)"
            gonderildi = False
            if gonder:
                if simdi_armed:
                    durum = "DURDU (ARMED)"
                else:
                    zaman_ms = int((time.time() - baslangic) * 1000) & 0xFFFFFFFF
                    baglanti.mav.named_value_float_send(
                        zaman_ms, GONDERIM_ADI.encode()[:10], float(ortalama))
                    gonderilen += 1
                    gonderildi = True
                    durum = f"gönderildi ({gonderilen})" + ("" if guvenilir else " / " + durum)

            ardusub_metin = f"{ardusub:6.3f} m" if ardusub is not None else "   -    "
            flt = bar30.get("BAR30_FLT")
            flt_metin = f"{flt:6.2f} cm" if flt is not None else "    -    "
            print(f"  {time.strftime('%H:%M:%S')} | {p:10.2f}   | {sicaklik:5.1f} °C"
                  f" | {derinlik:6.3f} m | {ortalama:6.3f} m  | {ardusub_metin} | {flt_metin} | {durum}")
            yazici.writerow([time.strftime("%H:%M:%S"),
                             f"{time.time() - baslangic:.1f}", f"{p:.2f}",
                             f"{sicaklik:.2f}", f"{derinlik:.4f}",
                             f"{ortalama:.4f}", f"{degisim:.3f}", int(guvenilir),
                             f"{ardusub:.3f}" if ardusub is not None else "",
                             f"{bar30['BAR30_HAM']:.3f}" if "BAR30_HAM" in bar30 else "",
                             f"{bar30['BAR30_FLT']:.3f}" if "BAR30_FLT" in bar30 else "",
                             int(gonderildi), int(simdi_armed)])
            dosya.flush()
    except KeyboardInterrupt:
        pass
    finally:
        dosya.close()
    print(f"\nDurduruldu. Kayıt: {dosya_adi}")
    if gonder:
        print(f"Cube'a gönderilen NAMED_VALUE_FLOAT sayısı: {gonderilen}")
    else:
        print("Cube'a hiçbir mesaj gönderilmedi.")


if __name__ == "__main__":
    main()
