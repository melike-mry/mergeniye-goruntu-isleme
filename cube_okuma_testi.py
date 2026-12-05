"""
Cube Orange (ArduSub) bağlantı testi - YALNIZCA OKUR.

Bu program Cube'a HİÇBİR MESAJ GÖNDERMEZ: motor, mod veya kilit (arm)
komutu yoktur. Sadece Cube'un kendiliğinden yayınladığı mesajları dinler
ve ekrana yazar.

Kullanım (Mac Terminal, .venv açıkken):
    python cube_okuma_testi.py                 # USB portunu kendisi arar
    python cube_okuma_testi.py /dev/cu.usbmodem1101
    python cube_okuma_testi.py /dev/cu.usbmodem1101 115200
    python cube_okuma_testi.py /dev/cu.usbmodem1101 canli   # basıncı Ctrl+C'ye kadar canlı izle

Önce:
    - QGroundControl / Mission Planner kapalı olmalı (aynı portu kullanırlar).
    - Araç kilitli (disarmed) olmalı.
"""

import glob
import sys
import time

from pymavlink import mavutil

DINLEME_SURESI = 10      # saniye
VARSAYILAN_HIZ = 115200  # USB'de hız genelde önemsizdir


def portu_bul():
    adaylar = sorted(glob.glob("/dev/cu.usbmodem*") + glob.glob("/dev/ttyACM*"))
    if not adaylar:
        print("USB'de Cube bulunamadı. Kablo takılı mı? Portları görmek için:")
        print("    ls /dev/cu.usb*")
        sys.exit(1)
    if len(adaylar) > 1:
        print("Birden fazla port var, ilki deneniyor:", adaylar)
    return adaylar[0]


def canli_basinc(baglanti):
    """Basınç sensörlerini Ctrl+C'ye kadar her saniye yazar (yalnızca okur)."""
    print("Canlı basınç izleme. Durdurmak için Ctrl+C.\n")
    print("   saat     | 1. sensör (hPa, °C) | 2. sensör (hPa, °C) | 3. sensör (hPa, °C)")
    son = {}
    sonraki_yazim = time.time()
    try:
        while True:
            m = baglanti.recv_match(
                type=["SCALED_PRESSURE", "SCALED_PRESSURE2", "SCALED_PRESSURE3"],
                blocking=True, timeout=1)
            if m is not None:
                son[m.get_type()] = m
            if time.time() >= sonraki_yazim:
                sonraki_yazim += 1
                hucre = []
                for tip in ("SCALED_PRESSURE", "SCALED_PRESSURE2", "SCALED_PRESSURE3"):
                    b = son.get(tip)
                    hucre.append(f"{b.press_abs:8.2f}  {b.temperature / 100:5.1f}"
                                 if b else "      -         ")
                print(f"  {time.strftime('%H:%M:%S')}  | " + "   | ".join(hucre))
    except KeyboardInterrupt:
        print("\nİzleme durduruldu. Cube'a hiçbir mesaj gönderilmedi.")


def main():
    argumanlar = [a for a in sys.argv[1:] if a != "canli"]
    canli = "canli" in sys.argv[1:]
    port = argumanlar[0] if len(argumanlar) > 0 else portu_bul()
    hiz = int(argumanlar[1]) if len(argumanlar) > 1 else VARSAYILAN_HIZ
    print(f"Port: {port}  Hız: {hiz}")

    baglanti = mavutil.mavlink_connection(port, baud=hiz)

    # Cube içinde heartbeat gönderen birden fazla bileşen olabilir (ör. gimbal).
    # Asıl otopilotun heartbeat'i, autopilot alanı "INVALID" (8) olmayandır.
    print("Otopilot heartbeat'i bekleniyor (en fazla 10 sn)...")
    kaynaklar = {}
    hb = None
    bitis = time.time() + 10
    while time.time() < bitis:
        m = baglanti.recv_match(type="HEARTBEAT", blocking=True, timeout=1)
        if m is None:
            continue
        kaynaklar[(m.get_srcSystem(), m.get_srcComponent())] = (m.type, m.autopilot)
        if m.autopilot != mavutil.mavlink.MAV_AUTOPILOT_INVALID:
            hb = m
            break
    print("Heartbeat gönderen kaynaklar (sistem, bileşen) -> (tip, otopilot):", kaynaklar)
    if hb is None:
        print("Otopilot heartbeat'i gelmedi. Port veya hız yanlış olabilir,"
              " ya da port başka bir programda açık.")
        sys.exit(1)

    kilitli_degil = bool(hb.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
    print("Bağlantı tamam.")
    print(f"  Sistem / bileşen  : {hb.get_srcSystem()} / {hb.get_srcComponent()}")
    print(f"  Araç tipi         : {hb.type} (12 = denizaltı)")
    print(f"  Otopilot          : {hb.autopilot} (3 = ArduPilot)")
    print(f"  Mod               : {mavutil.mode_string_v10(hb)}")
    print(f"  Kilit durumu      : {'AÇIK (ARMED) - DİKKAT' if kilitli_degil else 'kilitli (disarmed)'}")

    if canli:
        print()
        canli_basinc(baglanti)
        return

    print(f"\n{DINLEME_SURESI} saniye dinleniyor...\n")
    sayac = {}
    son = {}
    adli = {}
    bitis = time.time() + DINLEME_SURESI
    while time.time() < bitis:
        msg = baglanti.recv_match(blocking=True, timeout=1)
        if msg is None:
            continue
        tip = msg.get_type()
        if tip == "BAD_DATA":
            continue
        sayac[tip] = sayac.get(tip, 0) + 1
        son[tip] = msg
        if tip == "NAMED_VALUE_FLOAT":
            adli[msg.name] = msg.value

    if not sayac:
        print("Heartbeat dışında mesaj gelmedi. Cube veri akışı göndermiyor"
              " olabilir; bu bir sonraki adımda ayarlanır.")
        return

    print("Gelen mesaj tipleri (adet / 10 sn):")
    for tip, adet in sorted(sayac.items(), key=lambda x: -x[1]):
        print(f"  {tip:28s} {adet}")

    print("\nBazı değerler (son gelen):")
    if "ATTITUDE" in son:
        a = son["ATTITUDE"]
        import math
        print(f"  Roll / Pitch / Yaw : {math.degrees(a.roll):6.1f}  "
              f"{math.degrees(a.pitch):6.1f}  {math.degrees(a.yaw):6.1f} derece")
    if "VFR_HUD" in son:
        v = son["VFR_HUD"]
        print(f"  Pusula (heading)   : {v.heading} derece")
        print(f"  Derinlik (alt)     : {v.alt:.2f} m (ArduSub'da yüzey 0, aşağı negatif)")
    if "SYS_STATUS" in son:
        s = son["SYS_STATUS"]
        if s.voltage_battery != 65535:
            print(f"  Batarya            : {s.voltage_battery / 1000:.2f} V")
    basinc_adlari = {
        # Hangi numaranın iç barometre, hangisinin dış derinlik sensörü olduğu
        # Cube'un BARO parametrelerine bağlıdır; burada varsayılmaz.
        "SCALED_PRESSURE": "1. basınç sensörü",
        "SCALED_PRESSURE2": "2. basınç sensörü",
        "SCALED_PRESSURE3": "3. basınç sensörü",
    }
    basinc_var = False
    for tip, ad in basinc_adlari.items():
        if tip in son:
            basinc_var = True
            b = son[tip]
            print(f"  {ad}:")
            print(f"      mutlak basınç : {b.press_abs:.2f} hPa (mbar)")
            print(f"      fark basıncı  : {b.press_diff:.2f} hPa")
            print(f"      sıcaklık      : {b.temperature / 100:.2f} °C")
    if not basinc_var:
        print("  Basınç mesajı (SCALED_PRESSURE*) gelmedi.")
    if adli:
        print("  NAMED_VALUE_FLOAT değerleri (ad = son değer):")
        for ad, deger in sorted(adli.items()):
            print(f"      {ad:12s} = {deger:.3f}")
    if "STATUSTEXT" in son:
        print(f"  Son durum mesajı   : {son['STATUSTEXT'].text}")

    print("\nTest bitti. Cube'a hiçbir mesaj gönderilmedi.")


if __name__ == "__main__":
    main()
