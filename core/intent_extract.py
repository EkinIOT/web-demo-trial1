"""core/intent_extract.py — parser prompt lengkap (deterministik, tanpa LLM).

Menyatukan seluruh ekstraksi dari bahasa natural menjadi satu ParsedIntent yang dipakai
pipeline. Menambal celah yang belum tertangani prompt_extract lama:

  - jendela jam    : "pukul 12.00 hingga 19.00" -> start_hour/end_hour
  - 1 hari & nginap: "tidak bermalam", "hari Sabtu", jendela jam -> days=1, overnight=False
  - "selain X"     : "selain Parapat dan Samosir" -> exclusion (bukan tujuan)
  - must-visit     : "seperti Balige, Huta Ginjang, Tao Silalahi" -> tempat/kawasan
  - origin landmark: "Institut Teknologi Del" -> gerbang (via landmarks.py)

Semua deterministik. Bila ragu, isi None dan biarkan pipeline pakai default — tak menebak.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import cities, landmarks
from . import prompt_extract as pe

KABUPATEN_LIST: tuple[str, ...] = cities.KABUPATEN_LIST


@dataclass
class ParsedIntent:
    """Hasil parsing prompt. Semua field opsional; None = tak disebut user."""
    budget_idr: int | None = None
    days: int | None = None
    overnight: bool | None = None
    start_hour: str | None = None
    end_hour: str | None = None
    group_size: int | None = None

    origin_name: str | None = None
    origin_kind: str | None = None            # "city" | "landmark" | None
    gateway_key: str | None = None
    origin_distance_km: float | None = None
    transport_suggestion: dict | None = None

    dest_kabupaten: str | None = None         # preferensi tujuan (soft)
    exclude_kabupaten: list[str] = field(default_factory=list)
    avoid_places: list[str] = field(default_factory=list)   # kota/area bukan kabupaten

    must_visit_ids: list[str] = field(default_factory=list)     # pinned (nama unik)
    area_ids: list[str] = field(default_factory=list)          # preferensi kawasan (soft)
    area_kabupaten: list[str] = field(default_factory=list)
    unmatched_places: list[str] = field(default_factory=list)

    wants_cuisine: bool = False
    meals_per_day: int | None = None
    themes: list[str] = field(default_factory=list)        # alam/budaya/religi/foto/healing/dst
    cuisine_prefs: list[str] = field(default_factory=list) # lokal/batak/seafood/dst
    crowd: str | None = None                               # "ramai" | "sepi" | None
    best_only: bool = False                                # user minta "yang terbaik/teratas"
    want_hidden_gem: bool | None = None                    # user minta tersembunyi/sepi/healing
    culinary_focus: bool = False                           # tujuan utama = kuliner
    notes: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ jendela jam
def extract_time_window(text: str) -> tuple[str | None, str | None]:
    """Tangkap jam mulai & selesai. Kembalikan (start 'HH:MM' | None, end | None).

    Menangani: 'pukul 12.00 hingga pukul 19.00', 'jam 8 sampai jam 17', '08:00-18:00',
    'berangkat pukul 12' (start saja). '12.00' & '12:00' setara.
    """
    t = text.lower()

    def _hh(nums: str, meridiem: str | None = None) -> str:
        s = nums.replace(".", ":")
        if ":" in s:
            hh, mm = s.split(":")[0], s.split(":")[1]
        else:
            hh, mm = s, "00"
        hh_i = max(0, min(23, int(re.sub(r"\D", "", hh) or 0)))
        mm_i = max(0, min(59, int(re.sub(r"\D", "", mm) or 0)))
        # terapkan pagi/siang/sore/malam
        if meridiem in ("sore", "malam") and 1 <= hh_i <= 11:
            hh_i += 12
        elif meridiem == "siang" and 1 <= hh_i <= 5:
            hh_i += 12
        return f"{hh_i:02d}:{mm_i:02d}"

    _MER = r"(pagi|siang|sore|malam)?"
    # rentang: <jam> <mulai> [meridiem] <penghubung> [pukul/jam] <jam> <selesai> [meridiem]
    rng = re.search(
        r"(?:pukul|jam)\s*(\d{1,2}(?:[.:]\d{2})?)\s*" + _MER +
        r"\s*(?:hingga|sampai|s/d|sd|-|hingga pukul|sampai pukul)\s*(?:pukul|jam)?\s*(\d{1,2}(?:[.:]\d{2})?)\s*" + _MER,
        t)
    if rng:
        return _hh(rng.group(1), rng.group(2)), _hh(rng.group(3), rng.group(4))

    # rentang tanpa kata 'pukul/jam' di depan: "08:00-18:00"
    rng2 = re.search(r"\b(\d{1,2}[.:]\d{2})\s*(?:-|hingga|sampai|s/d|sd)\s*(\d{1,2}[.:]\d{2})\b", t)
    if rng2:
        return _hh(rng2.group(1)), _hh(rng2.group(2))

    # hanya start: "berangkat pukul 12.00"
    st = re.search(r"(?:berangkat|mulai|start).{0,12}?(?:pukul|jam)\s*(\d{1,2}(?:[.:]\d{2})?)", t)
    if st:
        return _hh(st.group(1)), None
    return None, None


# ------------------------------------------------------------------ hari & menginap
_SINGLE_DAY_SIGNALS: tuple[str, ...] = (
    "tidak menginap", "tak menginap", "tanpa menginap", "tidak bermalam",
    "tak bermalam", "tanpa bermalam", "tidak sampai bermalam", "pulang hari",
    "pulang-pergi", "pulang pergi", "hari ini juga",
)
_DAY_ONLY_HINTS: tuple[str, ...] = (
    "hari sabtu", "hari minggu", "hari senin", "hari selasa", "hari rabu",
    "hari kamis", "hari jumat", "sabtu", "refreshing", "sebentar",
)


def extract_meals_per_day(text: str) -> int | None:
    """Tangkap jumlah makan per hari. Kembalikan 1..6 atau None.

    Menangani: 'makan 3 kali sehari', '2x makan', 'makan 2 kali', 'sekali makan'.
    """
    t = text.lower()
    if "sekali makan" in t or "makan sekali" in t:
        return 1
    m = (re.search(r"makan\s*(\d+)\s*(?:kali|x)", t)
         or re.search(r"(\d+)\s*(?:kali|x)\s*makan", t)
         or (re.search(r"(\d+)\s*(?:kali|x)\s*(?:se)?hari", t) if "makan" in t else None))
    if m:
        n = int(m.group(1))
        return n if 1 <= n <= 6 else None
    return None


def infer_days_overnight(text: str, has_time_window: bool) -> tuple[int | None, bool | None, str]:
    """Simpulkan (days, overnight, alasan). None bila tak bisa disimpulkan.

    Prioritas: (1) 'X hari' eksplisit, (2) 'Y malam' -> Y+1 hari & overnight,
    (3) sinyal 1 hari ('tidak bermalam'/'sehari') -> 1 hari tanpa nginap,
    (4) ada jendela jam + isyarat harian tanpa sebut malam -> 1 hari.
    PENTING: buang dulu frasa frekuensi makan ('2 kali sehari') agar 'sehari' tak salah
    dianggap durasi.
    """
    t = text.lower()
    # buang frekuensi makan supaya 'sehari' di 'makan 2 kali sehari' tak dihitung durasi
    t_dur = re.sub(r"(?:makan\s*)?\d+\s*(?:kali|x)\s*(?:se)?hari", " ", t)
    t_dur = t_dur.replace("sehari-hari", " ").replace("sehari hari", " ")

    m_hari = re.search(r"(\d+)\s*hari", t_dur)
    m_malam = re.search(r"(\d+)\s*malam", t_dur)
    if m_hari and m_malam:
        d = int(m_hari.group(1))
        return d, int(m_malam.group(1)) > 0, f"eksplisit {d} hari {m_malam.group(1)} malam"
    if m_hari:
        d = int(m_hari.group(1))
        return d, d > 1, f"eksplisit {d} hari"
    if m_malam:
        y = int(m_malam.group(1))
        return y + 1, y > 0, f"{y} malam -> {y + 1} hari"

    if any(s in t_dur for s in _SINGLE_DAY_SIGNALS) or re.search(r"\bseharian\b|\bsehari\b", t_dur):
        return 1, False, "sinyal tanpa menginap -> 1 hari"

    if has_time_window and any(h in t_dur for h in _DAY_ONLY_HINTS):
        return 1, False, "jendela jam + isyarat harian -> 1 hari"
    if has_time_window and not m_malam:
        return 1, False, "ada jendela jam, tak sebut malam -> 1 hari"

    return None, None, "tak bisa disimpulkan (pipeline pakai default)"


# ------------------------------------------------------------------ exclusion "selain X"
def extract_exclusions(text: str) -> tuple[list[str], list[str]]:
    """Tangkap penolakan 'selain/kecuali/jangan/hindari X (dan Y)'.

    Kembalikan (exclude_kabupaten, avoid_places). Nama yang cocok daftar kabupaten
    masuk exclude_kabupaten; sisanya (kota/area seperti Parapat) masuk avoid_places.
    Berhenti di koma / 'seperti' agar tak menyerap daftar must-visit.
    """
    t = text.lower()
    spans = re.findall(
        r"(?:selain|kecuali|jangan(?:\s+ke)?|hindari|bukan)\s+([^.,;:]+?)(?:\s+seperti\b|\s+yaitu\b|[.,;:]|$)",
        t)
    # kata yang BUKAN nama tempat (moda transport dsb) — jangan dianggap area dihindari
    _STOP = ("ferry", "feri", "kapal", "nyeberang", "menyeberang", "ferry ya",
             "feri ya", "ojek", "motor", "mobil", "bus", "travel", "menginap",
             "bermalam", "nginap", "hujan", "keramaian", "ramai")
    names: list[str] = []
    for sp in spans:
        # pecah pada 'dan' / '&' / '/'
        for part in re.split(r"\s+dan\s+|\s*&\s*|\s*/\s*", sp):
            p = part.strip()
            # buang kata pengait umum & partikel akhir ('ya','deh','dong','aja')
            p = re.sub(r"^(daerah|kawasan|kota|wilayah)\s+", "", p)
            p = re.sub(r"\s+(ya|deh|dong|aja|saja|sih)$", "", p)
            if p and len(p) >= 3 and p not in _STOP and not any(sw in p for sw in _STOP):
                names.append(p)

    kab_lower = {k.lower(): k for k in KABUPATEN_LIST}
    exclude_kab: list[str] = []
    avoid: list[str] = []
    for nm in names:
        matched = None
        for kl, korig in kab_lower.items():
            if kl in nm:
                matched = korig
                break
        if matched:
            if matched not in exclude_kab:
                exclude_kab.append(matched)
        else:
            if nm not in avoid:
                avoid.append(nm)
    return exclude_kab, avoid


# ------------------------------------------------------------------ must-visit "seperti X, Y"
def extract_place_phrases(text: str) -> list[str]:
    """Tangkap daftar tempat setelah 'seperti/yaitu/antara lain', juga baris ber-bullet.

    Kembalikan daftar nama tempat (mentah). Deskripsi dalam kurung dibuang agar 'dan'
    di dalamnya tak salah pecah (mis. 'Balige (wisata budaya dan kuliner)').
    """
    t = text
    names: list[str] = []

    # 1) pola "seperti/yaitu/antara lain: A, B dan C"
    m = re.search(r"(?:seperti|yaitu|antara lain|khususnya|terutama)[:\s]+(.+?)(?:\.|$)",
                  t, re.IGNORECASE | re.DOTALL)
    if m:
        blob = re.sub(r"\([^)]*\)", "", m.group(1))     # buang (deskripsi)
        for part in re.split(r",|\s+dan\s+|\n|\*|•|;", blob):
            p = part.strip(" .-*•\t")
            if p and 3 <= len(p) <= 40 and not p.lower().startswith(("kawasan", "tempat")):
                names.append(p)

    # 2) baris ber-bullet ('* Balige (...)')
    for line in t.splitlines():
        bm = re.match(r"\s*[\*\-•]\s*([^:(\n]+)", line)
        if bm:
            p = re.sub(r"\([^)]*\)", "", bm.group(1)).strip(" .-*•\t")
            if p and 3 <= len(p) <= 40 and p not in names:
                names.append(p)

    # dedup jaga urutan
    seen, out = set(), []
    for n in names:
        key = n.lower()
        if key not in seen:
            seen.add(key); out.append(n)
    return out


# ------------------------------------------------------------------ origin & tujuan adaptif
# kata-kunci konteks ASAL (kota setelahnya = titik keberangkatan)
_ORIGIN_CUES: tuple[str, ...] = (
    "titik awal keberangkatan", "titik keberangkatan", "keberangkatan dari", "berangkat dari",
    "titik awal", "asal dari", "posisi saya di", "saat ini saya berada di",
    "saat ini berada di", "saya berada di", "berlokasi di", "saat ini di",
    "posisi di", "lagi di", "saya di", "kami di", "aku di", "berada di", "tinggal di",
    "saya dari", "kami dari", "asal", "dari",
)
# kata-kunci konteks TUJUAN
_DEST_CUES: tuple[str, ...] = (
    "berlibur ke", "liburan ke", "wisata ke", "mau ke", "pergi ke", "menuju", "tujuan", "ke",
)


def _local_coords(name: str):
    """Koordinat lokal (tepercaya) utk nama kota/landmark. -> (lat, lon, kind) | None."""
    key = " ".join(str(name).lower().split())
    if key in landmarks.LANDMARK_COORDS:
        lat, lon = landmarks.LANDMARK_COORDS[key]
        return lat, lon, "landmark"
    # cocokkan sebagian utk nama kota (mis. 'medan amplas' mengandung 'medan')
    if key in cities.CITY_COORDS:
        lat, lon = cities.CITY_COORDS[key]
        return lat, lon, "city"
    for ck in sorted(cities.CITY_COORDS, key=len, reverse=True):
        if ck in key or key in ck:
            lat, lon = cities.CITY_COORDS[ck]
            return lat, lon, "city"
    return None


def _known_name_after(text: str, cues: tuple[str, ...], window: int = 45):
    """Cari nama kota/landmark yang muncul TEPAT setelah salah satu kata-kunci konteks.

    Kembalikan (name, kind, lat, lon) atau None. Nama diambil dari daftar yang dikenal
    (LANDMARK_COORDS + CITY_COORDS), jadi 'dari Medan' -> Medan, bukan menebak.
    """
    t = " ".join(str(text).lower().split())
    known = list(landmarks.LANDMARK_COORDS) + list(cities.CITY_COORDS)
    for cue in cues:
        idx = t.find(cue)
        while idx != -1:
            seg = t[idx + len(cue): idx + len(cue) + window]
            # nama terpanjang lebih dulu agar 'medan amplas' menang atas 'medan'
            hit = None
            for nm in sorted(known, key=len, reverse=True):
                if nm in seg:
                    # pastikan muncul di awal segmen (dekat cue), bukan jauh setelahnya
                    if seg.find(nm) <= 8:
                        hit = nm
                        break
            if hit:
                lc = _local_coords(hit)
                if lc:
                    return hit.title(), lc[2], lc[0], lc[1]
            idx = t.find(cue, idx + 1)
    return None


def _deterministic_origin(text: str) -> dict | None:
    """Tentukan asal tanpa LLM. Prioritas: landmark di mana pun > kota setelah kata 'dari'.

    Landmark (mis. kampus IT Del) adalah sinyal asal kuat walau tanpa 'dari'. Kota butuh
    konteks 'dari/berada di' agar tak tertukar dengan tujuan 'ke <kota>'.
    """
    lm = landmarks.resolve_landmark_origin(text)
    if lm:
        lc = _local_coords(lm["origin_name"])
        lat, lon = (lc[0], lc[1]) if lc else (None, None)
        return {"origin_name": lm["origin_name"], "origin_kind": "landmark",
                "lat": lat, "lon": lon}
    hit = _known_name_after(text, _ORIGIN_CUES)
    if hit:
        return {"origin_name": hit[0], "origin_kind": hit[1], "lat": hit[2], "lon": hit[3]}
    return None


def resolve_origin(text: str) -> dict:
    """Resolusi asal adaptif -> gerbang TERDEKAT. LLM bila ada, else deterministik.

    Kembalikan {origin_name, origin_kind, gateway_key, distance_km, destination}.
    Untuk kota di luar data lokal, koordinat dari LLM dipakai (diverifikasi wajar).
    Bila nama asal dikenal lokal, koordinat lokal yang dipakai (lebih tepat).
    """
    out = {"origin_name": None, "origin_kind": None, "gateway_key": None,
           "distance_km": None, "destination": None}

    name = kind = None
    lat = lon = None

    # 1) coba LLM (menalar 'dari' vs 'ke' + koordinat kota asal)
    try:
        from services import llm_delta
        if llm_delta.llm_available():
            info = llm_delta.extract_origin(text)
            if info and info.get("origin_name"):
                name = str(info["origin_name"]).strip()
                out["destination"] = info.get("destination")
                lc = _local_coords(name)
                if lc:                       # nama dikenal -> pakai koordinat lokal
                    lat, lon, kind = lc[0], lc[1], lc[2]
                else:                        # kota luar daftar -> pakai koordinat LLM
                    try:
                        la, lo = float(info.get("origin_lat")), float(info.get("origin_lon"))
                        if -11 <= la <= 6 and 95 <= lo <= 141:   # wajar utk Indonesia
                            lat, lon = la, lo
                    except (TypeError, ValueError):
                        pass
                    kind = "landmark" if info.get("origin_is_landmark") else "city"
    except Exception:
        pass

    # 2) fallback deterministik
    if name is None:
        det = _deterministic_origin(text)
        if det:
            name, kind = det["origin_name"], det["origin_kind"]
            lat, lon = det["lat"], det["lon"]

    if name is None:
        return out

    out["origin_name"], out["origin_kind"] = name, kind
    # gerbang terdekat dari koordinat; bila koordinat tak ada, coba peta kota lama
    if lat is not None and lon is not None:
        gw = cities.nearest_gateway(lat, lon)
        out["gateway_key"] = gw["gateway_key"]
        out["distance_km"] = gw["distance_km"]
    else:
        resolved = cities.resolve_city_to_gateway(name)
        if resolved:
            out["gateway_key"] = resolved["gateway_key"]
            out["distance_km"] = resolved["distance_km"]
    return out


def _destination_kabupaten(text: str, llm_destination: str | None = None) -> str | None:
    """Tujuan kabupaten (soft) HANYA dari konteks 'ke/menuju' atau hint LLM.

    'Danau Toba' = kawasan umum (diabaikan). Tak mengambil kabupaten dari kata asal.
    """
    # hint LLM dulu
    if llm_destination:
        d = " ".join(str(llm_destination).lower().split()).replace("danau toba", "").strip()
        for kab in KABUPATEN_LIST:
            if kab.lower() in d:
                return kab
    # deterministik: cari kabupaten setelah kata tujuan; buang span 'selain'/'seperti'
    t = re.sub(r"(?:selain|kecuali|jangan|hindari|bukan)\s+[^.,;:]+", " ", text, flags=re.IGNORECASE)
    t = re.sub(r"(?:seperti|yaitu|antara lain)[:\s]+.*", " ", t, flags=re.IGNORECASE)
    t = " ".join(t.lower().split())
    for cue in _DEST_CUES:
        idx = t.find(cue)
        while idx != -1:
            seg = t[idx + len(cue): idx + len(cue) + 30].replace("danau toba", "")
            for kab in KABUPATEN_LIST:
                if kab.lower() in seg and seg.find(kab.lower()) <= 6:
                    return kab
            idx = t.find(cue, idx + 1)
    return None


# ------------------------------------------------------------------ kuliner & kualitatif
_THEME_KW: dict[str, tuple[str, ...]] = {
    "alam": ("alam", "danau", "air terjun", "bukit", "gunung", "pantai", "hutan", "pemandangan", "view"),
    "budaya": ("budaya", "batak", "adat", "sejarah", "museum", "rumah adat", "makam raja"),
    "religi": ("religi", "rohani", "gereja", "salib", "ziarah", "doa"),
    "foto": ("foto", "instagramable", "instagram", "spot foto", "estetik", "aesthetic"),
    "healing": ("healing", "tenang", "santai", "relaks", "rileks", "damai", "sejuk"),
    "petualangan": ("petualangan", "hiking", "trekking", "mendaki", "adventure", "off road"),
    "edukasi": ("edukasi", "belajar", "wisata edukasi", "geosite", "sains"),
}


def extract_themes(text: str) -> list[str]:
    """Deteksi tema wisata yang disebut/diisyaratkan user (untuk boost ranking, soft)."""
    t = text.lower()
    out = []
    for theme, kws in _THEME_KW.items():
        if any(k in t for k in kws):
            out.append(theme)
    return out


def extract_cuisine_prefs(text: str) -> list[str]:
    """Deteksi preferensi kuliner (lokal/batak/seafood/halal/vegetarian/kopi)."""
    t = text.lower()
    prefs = []
    for key, kws in {
        "lokal": ("kuliner lokal", "makanan lokal", "khas", "khas batak"),
        "batak": ("batak", "arsik", "naniura", "saksang", "mie gomak"),
        "seafood": ("seafood", "ikan", "ikan bakar", "udang"),
        "halal": ("halal",),
        "vegetarian": ("vegetarian", "vegan", "tanpa daging"),
        "kopi": ("kopi", "coffee", "cafe", "kafe", "ngopi"),
    }.items():
        if any(k in t for k in kws):
            prefs.append(key)
    return prefs


def extract_crowd(text: str) -> str | None:
    """Preferensi keramaian: 'sepi' vs 'ramai'. None bila tak disebut."""
    t = text.lower()
    if any(k in t for k in ("sepi", "tenang", "tersembunyi", "hidden", "anti mainstream",
                            "anti-mainstream", "jauh dari keramaian", "tidak ramai", "gak ramai")):
        return "sepi"
    if any(k in t for k in ("ramai", "populer", "terkenal", "hits", "mainstream")):
        return "ramai"
    return None


def wants_best_only(text: str) -> bool:
    """True bila user minta 'yang terbaik/teratas/populer' (maka hidden gem TIDAK diselipkan)."""
    t = text.lower()
    return any(k in t for k in ("terbaik", "teratas", "paling bagus", "paling populer",
                                "top ", "populer", "rekomendasi terbaik", "yang bagus aja",
                                "mainstream", "terkenal", "wajib dikunjungi banyak orang"))


def wants_hidden_gem(text: str) -> bool | None:
    """True bila user minta tempat tersembunyi/sepi/healing/anti-mainstream. None bila netral."""
    t = text.lower()
    if any(k in t for k in ("hidden gem", "tersembunyi", "anti mainstream", "anti-mainstream",
                            "off the beaten", "jarang dikunjungi", "sepi", "healing",
                            "belum terkenal", "tempat rahasia")):
        return True
    return None


def culinary_focused(text: str) -> bool:
    """True hanya bila TUJUAN UTAMA user adalah kuliner (bukan sekadar 'kuliner lokal').

    Menyebut 'kuliner lokal' sebagai salah satu dari banyak permintaan (wisata, akomodasi,
    transportasi, kuliner) TIDAK dihitung sebagai fokus kuliner.
    """
    t = text.lower()
    return any(k in t for k in (
        "wisata kuliner", "kulineran", "food tour", "berburu kuliner", "hunting kuliner",
        "wisata makanan", "pecinta kuliner", "foodie", "mau makan enak", "cari makanan enak",
        "eksplor kuliner", "jelajah kuliner", "surga kuliner"))


# ------------------------------------------------------------------ kuliner
def wants_local_cuisine(text: str) -> bool:
    """True bila user menyebut minat kuliner/makanan lokal."""
    t = text.lower()
    return any(k in t for k in ("kuliner", "makanan", "kuline", "makan ", "resto",
                                "restoran", "cafe", "kafe", "kopi"))


# ------------------------------------------------------------------ komposisi utama
def parse_intent(text: str, entity_core=None) -> ParsedIntent:
    """Parse prompt bebas menjadi ParsedIntent lengkap. entity_core utk resolusi tempat."""
    pi = ParsedIntent()

    # budget & group (parser lama)
    pi.budget_idr = pe.extract_budget(text)
    pi.group_size = pe.extract_group_size(text)

    # jendela jam
    pi.start_hour, pi.end_hour = extract_time_window(text)

    # hari & menginap
    pi.days, pi.overnight, day_reason = infer_days_overnight(
        text, has_time_window=(pi.start_hour is not None))
    if day_reason:
        pi.notes.append(f"durasi: {day_reason}")

    # exclusion (dihitung dulu agar tak dikira tujuan)
    pi.exclude_kabupaten, pi.avoid_places = extract_exclusions(text)

    # origin (asal) + tujuan: resolver adaptif (LLM menalar 'dari' vs 'ke' bila tersedia,
    # else deterministik berbasis konteks). Kota asal apa pun -> gerbang TERDEKAT.
    origin = resolve_origin(text)
    if origin:
        pi.origin_name = origin.get("origin_name")
        pi.origin_kind = origin.get("origin_kind")
        pi.gateway_key = origin.get("gateway_key")
        pi.origin_distance_km = origin.get("distance_km")
    if pi.origin_distance_km is not None:
        pi.transport_suggestion = cities.suggest_transport(
            pi.origin_distance_km, group_size=pi.group_size)

    # tujuan kabupaten (soft) — HANYA dari konteks 'ke/menuju', bukan dari kota asal.
    dest = _destination_kabupaten(text, origin.get("destination") if origin else None)
    if dest and dest not in pi.exclude_kabupaten and dest != pi.origin_name:
        pi.dest_kabupaten = dest

    # must-visit / kawasan
    phrases = extract_place_phrases(text)
    if phrases and entity_core is not None:
        res = landmarks.resolve_places(phrases, entity_core)
        pi.must_visit_ids = res["must_visit_ids"]
        pi.area_ids = res["area_ids"]
        pi.area_kabupaten = res["area_kabupaten"]
        pi.unmatched_places = res["unmatched"]
        if pi.unmatched_places:
            pi.notes.append(f"tempat tak dikenali: {pi.unmatched_places}")

    pi.wants_cuisine = wants_local_cuisine(text)
    pi.meals_per_day = extract_meals_per_day(text)
    pi.themes = extract_themes(text)
    pi.cuisine_prefs = extract_cuisine_prefs(text)
    pi.crowd = extract_crowd(text)
    pi.best_only = wants_best_only(text)
    pi.want_hidden_gem = wants_hidden_gem(text)
    pi.culinary_focus = culinary_focused(text)
    # 'best_only' menang atas hidden gem (user minta yang teratas)
    if pi.best_only:
        pi.want_hidden_gem = False
    return pi


def wants_budget_fit(text: str) -> bool:
    """True bila user minta agar trip DISESUAIKAN dengan budget (mode hemat, tak lewat budget).

    Menangani: 'sesuaikan dengan budget', 'jangan sampai melebihi budget', 'hemat',
    'sesuai anggaran saya', 'yang penting muat di budget'.
    """
    t = text.lower()
    return any(k in t for k in (
        "sesuaikan dengan budget", "sesuaikan budget", "sesuai budget", "sesuai anggaran",
        "jangan melebihi", "jangan sampai melebihi", "jangan lebih dari budget",
        "hemat", "irit", "yang penting muat", "muat di budget", "pas di budget",
        "jangan over budget", "tetap di budget", "dalam budget"))
