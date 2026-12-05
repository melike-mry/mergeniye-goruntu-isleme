"""
Şekil ile hat arasındaki geometrik ilişki.

Bu modül yalnızca ÖLÇER; neyin yarışmada "anomali" sayılacağına karar
vermez. O karar şartnameye göre kontrol tarafında verilmelidir.

Ölçülenler (her doğrulanmış şekil için):
  durum        "UZERINDE"  : hat (doğru olarak uzatıldığında) şeklin kutusundan geçiyor
               "YANINDA"   : hat kutudan geçmiyor
               "BILINMIYOR": yakın zamanda bulunmuş bir hat yok
  uzaklik      Kutu merkezinin hatta dik uzaklığı / görüntü genişliği.
               0: merkez tam hattın üstünde. Gerçek mesafe DEĞİLDİR.
  taraf        Hattın yakın ucundan uzak ucuna bakıldığında kutu merkezi
               "SAG" mı "SOL" mu (uzaklık çok küçükse "UZERINDE").
  hat_yasi_kare  Kullanılan hat kaç kare önce bulundu (0 = bu karede).

Dikkat:
- Hat yanlış seçildiyse (ör. bacak, gölge) ilişki de yanlış olur.
- Eski bir hat kullanıldığında (hat_yasi_kare > 0) kamera bu arada
  hareket etmiş olabilir; değer yaklaşık kabul edilmelidir.
"""

import numpy as np

# Hat bu kadar kareden eskiyse kullanılmaz (30 fps'de 0,5 sn).
MAX_HAT_YASI = 15

# Merkez, hatta görüntü genişliğinin bu oranından yakınsa taraf "UZERINDE" sayılır.
TARAF_TOLERANSI = 0.02


def hat_iliskisi(kutu, yakin, uzak, hat_yasi, genislik):
    """
    kutu       : (x1, y1, x2, y2) piksel
    yakin, uzak: hattın görüntüdeki iki ucu (piksel) veya None
    hat_yasi   : hat kaç kare önce bulundu (None = hiç yok)
    """
    if yakin is None or hat_yasi is None or hat_yasi > MAX_HAT_YASI:
        return {"durum": "BILINMIYOR", "uzaklik": None,
                "taraf": None, "hat_yasi_kare": hat_yasi}

    p = np.array(yakin, dtype=float)
    q = np.array(uzak, dtype=float)
    yon = q - p
    boy = np.linalg.norm(yon)
    if boy < 1e-6:
        return {"durum": "BILINMIYOR", "uzaklik": None,
                "taraf": None, "hat_yasi_kare": hat_yasi}
    yon /= boy

    def isaretli_uzaklik(nokta):
        # + : hattın sağı (yakın -> uzak yönüne bakarken), - : solu
        v = np.array(nokta, dtype=float) - p
        return float(yon[0] * v[1] - yon[1] * v[0])

    x1, y1, x2, y2 = kutu
    merkez = ((x1 + x2) / 2, (y1 + y2) / 2)
    d_merkez = isaretli_uzaklik(merkez)

    # Doğru kutudan geçiyor mu? Köşeler doğrunun iki tarafına düşüyorsa geçer.
    koseler = [isaretli_uzaklik(k) for k in
               ((x1, y1), (x2, y1), (x1, y2), (x2, y2))]
    kesiyor = min(koseler) <= 0 <= max(koseler)

    uzaklik = abs(d_merkez) / genislik
    if uzaklik <= TARAF_TOLERANSI:
        taraf = "UZERINDE"
    else:
        taraf = "SAG" if d_merkez > 0 else "SOL"

    return {
        "durum": "UZERINDE" if kesiyor else "YANINDA",
        "uzaklik": round(uzaklik, 4),
        "taraf": taraf,
        "hat_yasi_kare": hat_yasi,
    }
