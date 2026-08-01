"""core/cities.py — pemetaan kota asal wisatawan -> gerbang masuk terdekat.

Kota-kota di LUAR kawasan Danau Toba (Medan, Sibolga, dll) tak ada di dataset (322 entity
hanya di kawasan Toba). Modul ini memetakan kota asal ke GERBANG MASUK terdekat via
koordinat — deterministik. Kota tak dikenal -> None (sistem minta user pilih gerbang manual,
jujur tanpa menebak).
"""
from __future__ import annotations

from math import atan2, cos, radians, sin, sqrt

# koordinat kota-kota utama Sumatera Utara (asal wisatawan Danau Toba yang realistis).
# Sumber: koordinat pusat kota. Ditambah bila perlu.
CITY_COORDS: dict[str, tuple[float, float]] = {
    "medan": (3.5952, 98.6722),
    "medan amplas": (3.5470, 98.7180),
    "sibolga": (1.7427, 98.7792),
    "pematangsiantar": (2.9600, 99.0600),
    "siantar": (2.9600, 99.0600),
    "tarutung": (2.0200, 98.9700),
    "padangsidimpuan": (1.3800, 99.2700),
    "berastagi": (3.1900, 98.5100),
    "kabanjahe": (3.1000, 98.4900),
    "balige": (2.3300, 99.0700),
    "dolok sanggul": (2.2800, 98.7800),
    "sidikalang": (2.7400, 98.3100),
    "parapat": (2.6600, 98.9400),
    "pangururan": (2.6100, 98.7200),
    "samosir": (2.5900, 98.8300),
    "tebing tinggi": (3.3285, 99.1625),
    "kisaran": (2.9833, 99.6167),
    "rantau prapat": (2.1000, 99.8300),
    "gunungsitoli": (1.2880, 97.6180),
    "binjai": (3.6000, 98.4854),
}

# koordinat 4 gerbang masuk (mewakili kabupaten masing-masing)
GATEWAY_COORDS: dict[str, tuple[float, float]] = {
    "parapat": (2.66, 98.94),      # Simalungun — gerbang timur
    "balige": (2.33, 99.07),       # Toba — gerbang selatan
    "pangururan": (2.61, 98.72),   # Samosir — pulau
    "tarutung": (2.02, 98.97),     # Tapanuli Utara — gerbang barat daya
}


def _haversine(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Jarak km antara dua (lat, lon)."""
    R = 6371.0
    la1, lo1, la2, lo2 = map(radians, [a[0], a[1], b[0], b[1]])
    dla, dlo = la2 - la1, lo2 - lo1
    x = sin(dla / 2) ** 2 + cos(la1) * cos(la2) * sin(dlo / 2) ** 2
    return R * 2 * atan2(sqrt(x), sqrt(1 - x))


def normalize_city(name: str) -> str:
    """Normalisasi nama kota utk pencocokan (huruf kecil, rapikan spasi)."""
    return " ".join(str(name).lower().strip().split())


def nearest_gateway(lat: float, lon: float) -> dict:
    """Cari gerbang terdekat dari sembarang koordinat (lat, lon).

    Dipakai agar kota/tempat asal APA PUN (termasuk di luar CITY_COORDS, mis. koordinat
    dari LLM) bisa dipetakan ke salah satu dari 4 gerbang. Kembalikan
    {gateway_key, distance_km}.
    """
    best_gw, best_dist = None, float("inf")
    for gw, gcoord in GATEWAY_COORDS.items():
        d = _haversine((float(lat), float(lon)), gcoord)
        if d < best_dist:
            best_gw, best_dist = gw, d
    return {"gateway_key": best_gw, "distance_km": round(best_dist, 0)}


def resolve_city_to_gateway(city_name: str) -> dict | None:
    """Petakan nama kota -> gerbang terdekat. None bila kota tak dikenal.

    Kembalikan {city, gateway_key, distance_km} atau None (biar sistem minta user pilih).
    """
    key = normalize_city(city_name)
    if key not in CITY_COORDS:
        # coba pencocokan sebagian (mis. "medan amplas" mengandung "medan")
        for known in CITY_COORDS:
            if known in key or key in known:
                key = known
                break
        else:
            return None
    ccoord = CITY_COORDS[key]
    best_gw, best_dist = None, float("inf")
    for gw, gcoord in GATEWAY_COORDS.items():
        d = _haversine(ccoord, gcoord)
        if d < best_dist:
            best_gw, best_dist = gw, d
    return {"city": key.title(), "gateway_key": best_gw,
            "distance_km": round(best_dist, 0)}


def suggest_transport(distance_km: float, group_size: int | None = None) -> dict:
    """Sarankan transport adaptif berdasar jarak DAN jumlah orang.

    Jarak jauh -> kendaraan nyaman. Rombongan besar (>=4) -> mobil/travel lebih masuk akal
    daripada motor (tak muat). Rombongan sangat besar (>=7) -> sarankan travel/bus.
    Kembalikan {recommended, reason, alternatives}.
    """
    n = group_size or 1

    # rombongan besar mendominasi keputusan: motor tak muat banyak orang
    if n >= 7:
        return {"recommended": "Travel",
                "reason": f"Rombongan {n} orang — travel/bus paling praktis & ekonomis.",
                "alternatives": ["Bus", "Mobil"]}
    if n >= 4:
        return {"recommended": "Mobil",
                "reason": f"Rombongan {n} orang — mobil muat semua & nyaman untuk bepergian bersama.",
                "alternatives": ["Travel"]}

    # rombongan kecil (1-3): jarak yang menentukan
    if distance_km >= 80:
        return {"recommended": "Mobil",
                "reason": f"Jarak {distance_km:.0f} km cukup jauh — mobil/travel paling nyaman.",
                "alternatives": ["Travel", "Bus"]}
    if distance_km >= 40:
        return {"recommended": "Mobil",
                "reason": f"Jarak {distance_km:.0f} km — mobil nyaman, motor bisa untuk yang terbiasa.",
                "alternatives": ["Motor", "Travel"]}
    return {"recommended": "Motor",
            "reason": f"Jarak {distance_km:.0f} km relatif dekat — motor fleksibel & hemat.",
            "alternatives": ["Mobil"]}


def extract_city_from_text(text: str) -> str | None:
    """Cari nama kota yang dikenal di dalam teks prompt bebas.

    Mencari pola 'dari <kota>', 'di <kota>', 'berada di <kota>', atau sekadar nama kota
    yang cocok dgn CITY_COORDS. Kembalikan nama kota (ternormalisasi) atau None.
    """
    t = normalize_city(text)
    # urutkan kota dari nama terpanjang agar "medan amplas" cocok sebelum "medan"
    for city in sorted(CITY_COORDS, key=len, reverse=True):
        if city in t:
            return city
    return None


# kabupaten di kawasan Danau Toba (tujuan wisata)
KABUPATEN_LIST: tuple[str, ...] = (
    "Dairi", "Humbang Hasundutan", "Samosir", "Simalungun", "Tapanuli Utara", "Toba",
)


def extract_destination_kabupaten(text: str) -> str | None:
    """Deteksi kabupaten TUJUAN spesifik dari prompt (mis. 'ke Samosir' -> 'Samosir').

    Kembalikan nama kabupaten atau None bila tak spesifik. Catatan: 'Danau Toba' adalah
    KAWASAN umum, bukan kabupaten Toba — jadi jangan salah deteksi sebagai filter sempit.
    """
    t = normalize_city(text)
    # "danau toba" = kawasan umum -> jangan anggap tujuan kabupaten spesifik
    t_clean = t.replace("danau toba", "").replace("kawasan toba", "")
    for kab in KABUPATEN_LIST:
        if kab.lower() in t_clean:
            return kab
    return None


def transport_options_for_leg(distance_km: float, requires_ferry: bool,
                              group_size: int | None = None) -> dict:
    """Sarankan transport untuk SATU leg (stop A -> stop B).

    Mempertimbangkan: butuh ferry?, jarak, jumlah orang. Kembalikan
    {primary, options[], note}. 'options' = daftar moda yang masuk akal untuk leg ini.
    """
    n = group_size or 1
    note = ""
    if requires_ferry:
        # leg menyeberang danau: wajib ferry untuk kendaraan + penumpang
        note = "Menyeberang danau — gunakan kapal feri (kendaraan bisa diangkut)."
        primary = "Feri"
        options = ["Feri (mobil + penumpang)", "Feri penyeberangan orang"]
        return {"primary": primary, "options": options, "note": note}

    # leg darat
    if distance_km <= 5:
        primary = "Jalan kaki" if n <= 2 else "Motor"
        options = ["Jalan kaki", "Motor", "Becak/ojek"]
        note = "Jarak dekat — bisa jalan kaki atau ojek."
    elif distance_km <= 20:
        primary = "Mobil" if n >= 4 else "Motor"
        options = ["Motor", "Mobil", "Angkot"]
    else:
        primary = "Mobil" if n >= 4 else "Mobil"
        options = ["Mobil", "Travel", "Motor (jauh)"]
        note = f"Jarak {distance_km:.0f} km — kendaraan bermotor disarankan."
    return {"primary": primary, "options": options, "note": note}
