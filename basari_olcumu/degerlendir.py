"""
Başarı ölçümü: takipçinin verdiği olayları (olaylar.csv) elle hazırlanmış
etiketlerle (etiketler.csv) karşılaştırır.

Kullanım (pt_model_test klasöründe, .venv açıkken):
    python basari_olcumu/degerlendir.py
        -> sonuclar/ içinde videonun sonuna kadar işlenmiş EN YENİ çalıştırmayı alır
    python basari_olcumu/degerlendir.py sonuclar/cizgi_..../olaylar.csv
        -> belirli bir çalıştırmayı değerlendirir

etiketler.csv sütunları (elle doldurulur):
    gercek_mi      : evet / hayir   (boş = henüz bakılmadı)
    gercek_sinif   : nesnenin gerçek sınıfı (sistem yanlış dediyse düzeltin)
    ayni_nesne_no  : bu satır başka bir satırla aynı fiziksel nesneyse o satırın no'su
    Kaçırılan nesneler için yeni satır ekleyin: no, baslangic_s, bitis_s,
    gercek_mi=evet, gercek_sinif doldurulur; sistem sütunları boş kalabilir.

Eşleştirme yalnızca ZAMANA göredir: olayın saniyesi bir etiketin
[baslangic_s - TOLERANS, bitis_s + TOLERANS] aralığındaysa o etikete aittir.
Birden fazla etiket uyarsa, başlangıcı olaydaki nesnenin ilk görüldüğü ana en
yakın olan seçilir. Görüntüdeki konuma bakılmaz; aynı anda iki nesne
görünüyorsa eşleşme yine de yanlış olabilir.

Olay türleri:
    dogru        : gerçek bir nesne için verilen ilk olay
    tekrar       : aynı nesne için ikinci, üçüncü... olay
    yanlis_alarm : "hayir" işaretli bir etikete düşen olay
    bilinmiyor   : hiçbir etikete düşmeyen ya da etiketi boş olan olay
                   (yanlış alarm SAYILMAZ; bakılıp etikete eklenmeli)
"""

import csv
import glob
import os
import sys

TOLERANS = 1.0   # saniye
KLASOR = os.path.dirname(os.path.abspath(__file__))
ETIKET_DOSYASI = os.path.join(KLASOR, "etiketler.csv")


def oku(yol):
    with open(yol, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def tamamlanmis_mi(olay_yolu):
    """Çalıştırmanın ozet.txt dosyası videonun sonuna ulaşıldığını söylüyor mu?"""
    ozet = os.path.join(os.path.dirname(olay_yolu), "ozet.txt")
    if not os.path.exists(ozet):
        return False
    with open(ozet, encoding="utf-8", errors="ignore") as f:
        return "Video sonuna ulaşıldı" in f.read()


def en_yeni_olaylar():
    """Videonun SONUNA KADAR işlenmiş en yeni çalıştırmayı seçer.
    Yarıda durdurulmuş kısa çalıştırmalar atlanır (etiketler tüm videoyu kapsar)."""
    adaylar = sorted(glob.glob(os.path.join(os.path.dirname(KLASOR), "sonuclar", "*", "olaylar.csv")),
                     key=os.path.getmtime, reverse=True)
    for yol in adaylar:
        if tamamlanmis_mi(yol):
            return yol
        print(f"Atlandı (video sonuna ulaşılmamış): {os.path.dirname(yol)}")
    print("Video sonuna kadar işlenmiş bir çalıştırma bulunamadı. Görüntü işleme programını"
          " videonun tamamı için çalıştırın ya da olaylar.csv yolunu elle verin.")
    sys.exit(1)


def evet_mi(deger):
    return deger.strip().lower() in ("evet", "e", "1", "yes")


def hayir_mi(deger):
    return deger.strip().lower() in ("hayir", "hayır", "h", "0", "no")


def main():
    olay_yolu = sys.argv[1] if len(sys.argv) > 1 else en_yeni_olaylar()
    if not tamamlanmis_mi(olay_yolu):
        print("UYARI: Bu çalıştırma videonun sonuna ulaşmamış; sonraki bölümdeki nesneler"
              " 'kaçırılan' görünecek.")
    etiketler = oku(ETIKET_DOSYASI)
    olaylar = oku(olay_yolu)
    print(f"Etiketler : {ETIKET_DOSYASI}")
    print(f"Olaylar   : {olay_yolu}\n")

    # --- Etiketleri nesnelere dönüştür (ayni_nesne_no ile birleştir) ---
    no_kok = {}
    for e in etiketler:
        no = e["no"].strip()
        hedef = e.get("ayni_nesne_no", "").strip()
        no_kok[no] = hedef if hedef else no
    def kok(no):
        gorulen = set()
        while no_kok.get(no, no) != no and no not in gorulen:
            gorulen.add(no)
            no = no_kok[no]
        return no

    satirlar = []
    for e in etiketler:
        satirlar.append({
            "no": e["no"].strip(), "nesne": kok(e["no"].strip()),
            "bas": float(e["baslangic_s"]), "bit": float(e["bitis_s"]),
            "durum": "evet" if evet_mi(e["gercek_mi"]) else
                     "hayir" if hayir_mi(e["gercek_mi"]) else "bos",
            "sinif": e["gercek_sinif"].strip(),
        })
    bos = [s["no"] for s in satirlar if s["durum"] == "bos"]
    if bos:
        print(f"UYARI: {len(bos)} etiket satırı henüz doldurulmamış (gercek_mi boş): "
              f"{', '.join(bos[:15])}{' ...' if len(bos) > 15 else ''}")
        print("       Sonuçlar yalnızca doldurulmuş satırlara göredir.\n")

    nesneler = {}
    for s in satirlar:
        if s["durum"] != "evet":
            continue
        n = nesneler.setdefault(s["nesne"], {"bas": s["bas"], "bit": s["bit"],
                                             "sinif": s["sinif"], "olaylar": []})
        n["bas"] = min(n["bas"], s["bas"])
        n["bit"] = max(n["bit"], s["bit"])
        if s["no"] == s["nesne"] and s["sinif"]:
            n["sinif"] = s["sinif"]

    # --- Her olayı bir etikete eşle ---
    sonuc_olaylar = []
    for o in olaylar:
        t = float(o["video_saniye"])
        # Nesnenin ilk görüldüğü an (olay, birkaç kare sonra verilir).
        kare, ilk_kare = float(o["kare"]), float(o.get("ilk_gorulen_kare") or o["kare"])
        fps = kare / t if t > 0 else 30.0
        ilk_t = t - (kare - ilk_kare) / fps
        uyanlar = [s for s in satirlar if s["bas"] - TOLERANS <= t <= s["bit"] + TOLERANS]
        # Aynı anda birden fazla etiket uyuyorsa, başlangıcı nesnenin ilk
        # görüldüğü ana en yakın olanı seç.
        uyanlar.sort(key=lambda s: abs(s["bas"] - ilk_t))
        tur, nesne_no = "bilinmiyor", ""
        if uyanlar:
            s = uyanlar[0]
            if s["durum"] == "evet":
                n = nesneler[s["nesne"]]
                tur = "dogru" if not n["olaylar"] else "tekrar"
                o = dict(o, _satir_bas=s["bas"])
                n["olaylar"].append(o)
                nesne_no = s["nesne"]
            elif s["durum"] == "hayir":
                tur = "yanlis_alarm"
                nesne_no = s["no"]
        sonuc_olaylar.append((o, tur, nesne_no))

    # --- Özet ---
    yakalanan = [k for k, n in nesneler.items() if n["olaylar"]]
    kacan = [k for k, n in nesneler.items() if not n["olaylar"]]
    sinif_dogru = [k for k in yakalanan
                   if nesneler[k]["olaylar"][0]["sinif"] == nesneler[k]["sinif"]]
    # Gecikme, olayın eşleştiği etiket satırının başlangıcından ölçülür
    # (aynı nesne görüntüden çıkıp yeniden girdiyse önceki görünüm sayılmaz).
    gecikmeler = sorted(float(nesneler[k]["olaylar"][0]["video_saniye"])
                        - nesneler[k]["olaylar"][0]["_satir_bas"] for k in yakalanan)
    say = {t: sum(1 for _, x, _ in sonuc_olaylar if x == t)
           for t in ("dogru", "tekrar", "yanlis_alarm", "bilinmiyor")}

    print("=== NESNELER (etikette 'evet' olanlar) ===")
    print(f"  Gerçek nesne sayısı        : {len(nesneler)}")
    print(f"  Yakalanan (en az 1 olay)   : {len(yakalanan)}")
    print(f"  Kaçırılan                  : {len(kacan)}")
    print(f"  İlk olayda sınıfı doğru    : {len(sinif_dogru)} / {len(yakalanan)}")
    if gecikmeler:
        orta = gecikmeler[len(gecikmeler) // 2]
        print(f"  Olay gecikmesi (nesne görüntüye girdikten sonra): ortanca {orta:.1f} sn, "
              f"en fazla {gecikmeler[-1]:.1f} sn")
    print("\n=== OLAYLAR ===")
    print(f"  Toplam olay                : {len(olaylar)}")
    print(f"  Doğru                      : {say['dogru']}")
    print(f"  Tekrar (aynı nesne)        : {say['tekrar']}")
    print(f"  Yanlış alarm               : {say['yanlis_alarm']}")
    print(f"  Bilinmiyor (bakılmalı)     : {say['bilinmiyor']}")

    if kacan:
        print("\nKaçırılan nesneler:")
        for k in kacan:
            n = nesneler[k]
            print(f"  etiket {k:>3}: {n['bas']:.1f}-{n['bit']:.1f} sn  {n['sinif']}")
    sinif_yanlis = [k for k in yakalanan if k not in sinif_dogru]
    if sinif_yanlis:
        print("\nSınıfı yanlış verilenler:")
        for k in sinif_yanlis:
            n = nesneler[k]
            print(f"  etiket {k:>3}: gerçek {n['sinif']}, sistem {n['olaylar'][0]['sinif']} "
                  f"({float(n['olaylar'][0]['video_saniye']):.1f} sn)")
    tekrarlar = [(o, no) for o, x, no in sonuc_olaylar if x == "tekrar"]
    if tekrarlar:
        print("\nTekrar olaylar (aynı nesne için ikinci kez verilen):")
        for o, no in tekrarlar:
            gercek = nesneler[no]["sinif"]
            durum = "sınıf doğru" if o["sinif"] == gercek else f"SINIF YANLIŞ (gerçek {gercek})"
            print(f"  olay {o['olay_no']:>3}: {float(o['video_saniye']):.1f} sn  {o['sinif']}"
                  f"  -> etiket {no} ile aynı nesne, {durum}")
    for tur, baslik in (("yanlis_alarm", "Yanlış alarmlar"), ("bilinmiyor", "Bilinmeyen olaylar")):
        liste = [(o, no) for o, x, no in sonuc_olaylar if x == tur]
        if liste:
            print(f"\n{baslik}:")
            for o, no in liste:
                ek = f" (etiket {no})" if no else ""
                print(f"  olay {o['olay_no']:>3}: {float(o['video_saniye']):.1f} sn  {o['sinif']}{ek}")

    cikti = os.path.join(os.path.dirname(olay_yolu), "degerlendirme.csv")
    with open(cikti, "w", newline="", encoding="utf-8") as f:
        y = csv.writer(f)
        y.writerow(["olay_no", "video_saniye", "sistem_sinifi", "tur", "etiket_no", "gercek_sinif"])
        for o, tur, no in sonuc_olaylar:
            gercek = nesneler[no]["sinif"] if tur in ("dogru", "tekrar") else ""
            y.writerow([o["olay_no"], o["video_saniye"], o["sinif"], tur, no, gercek])
    print(f"\nOlay bazında sonuç: {cikti}")


if __name__ == "__main__":
    main()
