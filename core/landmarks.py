"""core/landmarks.py — origin berbasis landmark/institusi + resolusi nama tempat.

Dua tanggung jawab:

1. ORIGIN LANDMARK. Selain nama kota (cities.py), user sering menyebut titik awal
   berupa institusi/landmark: "Institut Teknologi Del", "Bandara Silangit", dll. Modul
   ini memetakannya ke koordinat lalu ke gerbang masuk terdekat. Tak dikenal -> None
   (biar cities.py atau default yang menangani; tak pernah menebak).

2. RESOLUSI NAMA TEMPAT (must-visit). User menyebut tempat spesifik ("Huta Ginjang")
   atau nama kawasan ("Balige", "Tao Silalahi"). Keduanya diperlakukan beda:
     - nama cocok ke SATU entity   -> must-visit keras (di-pin).
     - nama cocok ke BANYAK entity -> preferensi KAWASAN (boost, bukan pin tunggal).
     - tak cocok                   -> dilaporkan jujur sebagai unmatched.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import atan2, cos, radians, sin, sqrt

from .cities import GATEWAY_COORDS, normalize_city


# koordinat landmark/institusi umum sebagai titik awal (di luar daftar kota cities.py).
# Ditambah sesuai kebutuhan. Sumber: koordinat lokasi publik.
LANDMARK_COORDS: dict[str, tuple[float, float]] = {
    "institut teknologi del": (2.3856, 99.1447),   # Sitoluama, Laguboti, Toba
    "it del": (2.3856, 99.1447),
    "itdel": (2.3856, 99.1447),
    "del": (2.3856, 99.1447),
    "bandara silangit": (2.2597, 98.9917),         # Siborong-borong, Tapanuli Utara
    "silangit": (2.2597, 98.9917),
    "bandara sisingamangaraja": (2.2597, 98.9917),
    "pelabuhan ajibata": (2.6510, 98.9190),        # penyeberangan ke Samosir
    "ajibata": (2.6510, 98.9190),
    "pelabuhan tigaras": (2.7360, 98.7770),
    "tigaras": (2.7360, 98.7770),
    "tomok": (2.6480, 98.8380),                    # dermaga Samosir sisi timur
    "tuktuk": (2.6620, 98.8330),                   # kawasan wisata Samosir
    "tuk tuk": (2.6620, 98.8330),
}

# alias tambahan yang menunjuk landmark yang sama (dinormalisasi saat lookup)
_LANDMARK_HINT_TOKENS: tuple[str, ...] = (
    "institut teknologi del", "it del", "itdel",
    "bandara silangit", "silangit", "pelabuhan ajibata", "ajibata",
    "tigaras", "tomok", "tuktuk", "tuk tuk",
)


@dataclass
class PlaceMatch:
    """Hasil resolusi satu nama tempat yang disebut user."""
    query: str
    ids: list[str] = field(default_factory=list)     # entity_id yang cocok
    kabupaten: str | None = None                     # kabupaten dominan bila seragam
    kind: str = "unmatched"                          # "pinned" | "area" | "unmatched"


def _haversine(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Jarak km antara dua (lat, lon)."""
    R = 6371.0
    la1, lo1, la2, lo2 = map(radians, [a[0], a[1], b[0], b[1]])
    dla, dlo = la2 - la1, lo2 - lo1
    x = sin(dla / 2) ** 2 + cos(la1) * cos(la2) * sin(dlo / 2) ** 2
    return R * 2 * atan2(sqrt(x), sqrt(1 - x))


def resolve_landmark_origin(text: str) -> dict | None:
    """Cari landmark/institusi sebagai titik awal di dalam teks -> gerbang terdekat.

    Kembalikan {origin_name, kind:'landmark', gateway_key, distance_km} atau None.
    Dicari nama terpanjang dulu agar "institut teknologi del" menang atas "del".
    """
    t = normalize_city(text)
    hit = None
    for name in sorted(LANDMARK_COORDS, key=len, reverse=True):
        if name in t:
            hit = name
            break
    if hit is None:
        return None
    coord = LANDMARK_COORDS[hit]
    best_gw, best_dist = None, float("inf")
    for gw, gcoord in GATEWAY_COORDS.items():
        d = _haversine(coord, gcoord)
        if d < best_dist:
            best_gw, best_dist = gw, d
    return {"origin_name": hit.title(), "kind": "landmark",
            "gateway_key": best_gw, "distance_km": round(best_dist, 0)}


def _norm(s: str) -> str:
    """Normalisasi nama untuk pencocokan (huruf kecil, buang tanda baca ganda)."""
    return " ".join(str(s).lower().replace(",", " ").split())


def resolve_place(name: str, entity_core) -> PlaceMatch:
    """Cocokkan satu nama tempat ke entity. Bedakan tempat spesifik vs nama kawasan.

    entity_core: DataFrame dgn kolom entity_id, display_name, entity_type, kabupaten
                 (opsional normalized_name / alias_names).
    Aturan:
      - hanya cocokkan ke attraction & restaurant (penginapan bukan tujuan wisata).
      - 1 kandidat  -> kind='pinned' (must-visit keras).
      - >1 kandidat -> kind='area'   (preferensi kawasan; kabupaten diisi bila seragam).
      - 0 kandidat  -> kind='unmatched'.
    """
    q = _norm(name)
    if not q or entity_core is None or len(entity_core) == 0:
        return PlaceMatch(query=name)

    df = entity_core
    if "entity_type" in df.columns:
        df = df[df["entity_type"].isin(["attraction", "restaurant"])]

    # bangun kolom nama gabungan utk dicocokkan
    def name_blob(r) -> str:
        parts = [str(getattr(r, "display_name", "")),
                 str(getattr(r, "normalized_name", "")),
                 str(getattr(r, "canonical_name", ""))]
        return _norm(" ".join(p for p in parts if p and p != "nan"))

    tokens = [tok for tok in q.split() if len(tok) >= 3]
    matched_ids: list[str] = []
    matched_kab: list[str] = []
    for r in df.itertuples():
        blob = name_blob(r)
        # cocok bila seluruh token nama muncul di blob (mis. "huta ginjang", "silalahi")
        if tokens and all(tok in blob for tok in tokens):
            matched_ids.append(r.entity_id)
            kab = getattr(r, "kabupaten", None)
            if kab is not None and str(kab) != "nan":
                matched_kab.append(str(kab))

    if not matched_ids:
        return PlaceMatch(query=name)

    # kabupaten dominan bila seluruh match seragam
    kab = None
    if matched_kab and len(set(matched_kab)) == 1:
        kab = matched_kab[0]

    kind = "pinned" if len(matched_ids) == 1 else "area"
    return PlaceMatch(query=name, ids=matched_ids, kabupaten=kab, kind=kind)


def resolve_places(names: list[str], entity_core) -> dict:
    """Resolusi banyak nama tempat sekaligus.

    Kembalikan {
      must_visit_ids: [entity_id],       # dari nama yang unik (pinned)
      area_ids:       [entity_id],       # gabungan dari nama kawasan (soft boost)
      area_kabupaten: [kabupaten],       # kabupaten dari nama kawasan (bila seragam)
      matches:        [PlaceMatch],      # detail tiap nama (utk penjelasan jujur)
      unmatched:      [nama],            # nama yang tak ketemu
    }
    """
    must_visit_ids: list[str] = []
    area_ids: list[str] = []
    area_kab: list[str] = []
    matches: list[PlaceMatch] = []
    unmatched: list[str] = []

    for nm in names:
        m = resolve_place(nm, entity_core)
        matches.append(m)
        if m.kind == "pinned":
            must_visit_ids.extend(m.ids)
        elif m.kind == "area":
            area_ids.extend(m.ids)
            if m.kabupaten:
                area_kab.append(m.kabupaten)
        else:
            unmatched.append(nm)

    # dedup jaga urutan
    def _dedup(xs):
        seen, out = set(), []
        for x in xs:
            if x not in seen:
                seen.add(x); out.append(x)
        return out

    return {
        "must_visit_ids": _dedup(must_visit_ids),
        "area_ids": _dedup(area_ids),
        "area_kabupaten": _dedup(area_kab),
        "matches": matches,
        "unmatched": unmatched,
    }
