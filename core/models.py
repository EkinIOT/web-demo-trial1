"""core/models.py — dataclass bersama, IDENTIK dengan notebook 10/11/12.

Dipusatkan di sini agar seluruh dashboard memakai definisi yang sama; wrapper notebook
mengimpor dari sini alih-alih mendefinisikan ulang (mencegah drift kontrak).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import OFFICIAL_CITIES, VALID_ASPECTS, VALID_ENTITY_TYPES, DEFAULT_K


@dataclass
class TripPreferences:
    """Preferensi opsional (progressive disclosure). Semua punya default —
    user bisa Generate tanpa mengisi; isi lebih banyak → hasil lebih detail."""
    gateway_key: str = "parapat"          # gerbang masuk pilihan user
    has_lodging: bool = False              # True bila user sudah punya penginapan
    lodging_included_in_budget: bool = True  # budget termasuk penginapan?
    arrival_hour: str = "14:00"            # jam tiba di kawasan Toba
    meals_per_day: int = 3                 # jumlah makan/hari
    departure_date: str | None = None      # tanggal berangkat "YYYY-MM-DD"; None = hari ini
    # override alokasi budget oleh user (None = pakai perhitungan otomatis)
    lodging_alloc_override: int | None = None
    activities_alloc_override: int | None = None
    transport_override: str | None = None  # None = sistem sarankan dari jarak/rombongan

    # --- field adaptif (dipakai parser prompt & lapisan percakapan Adaptif B) ------
    overnight_override: bool | None = None      # None = ikuti durasi; True/False = paksa
    start_hour_override: str | None = None      # "HH:MM" jendela hari (mis. dari prompt)
    end_hour_override: str | None = None
    avoid_ferry: bool = False                   # True = hindari leg ber-ferry
    must_visit_ids: list = field(default_factory=list)      # entity_id wajib dikunjungi
    exclude_kabupaten: list = field(default_factory=list)   # kabupaten yang dikecualikan
    avoid_places: list = field(default_factory=list)        # kota/area (bukan kabupaten)
    group_size: int | None = None               # jumlah orang (utk transport & budget)
    max_distance_km: float | None = None         # batas jarak wisata dari base camp (default 40)

    # --- preferensi kualitatif & fitur (soft; memengaruhi ranking / hidden gem) -----
    budget_is_per_person: bool = False           # True = budget dinyatakan per orang
    themes: list = field(default_factory=list)   # alam/budaya/religi/foto/healing/dst
    cuisine_prefs: list = field(default_factory=list)  # lokal/batak/seafood/dst
    crowd: str | None = None                     # "ramai" | "sepi" | None
    lodging_type: str | None = None              # hotel/homestay/villa/dekat danau
    want_hidden_gem: bool | None = None          # True = selipkan hidden gem
    best_only: bool = False                      # True = jangan selipkan hidden gem


@dataclass
class RecommendationQuery:
    """Output notebook 10, input notebook 11. Field & guard identik dengan notebook."""
    origin_id: str | None = None
    origin_city: str | None = None
    max_distance_km: float | None = None
    budget_idr: int | None = None
    aspect_prefs: dict[str, float] = field(default_factory=dict)
    include_types: list[str] | None = None
    exclude_ids: list[str] = field(default_factory=list)
    exclude_kabupaten: list[str] = field(default_factory=list)
    k: int = DEFAULT_K

    def __post_init__(self) -> None:
        if self.origin_id is not None and self.origin_city is not None:
            raise ValueError("Isi salah satu: origin_id ATAU origin_city.")
        if self.origin_city is not None and self.origin_city not in OFFICIAL_CITIES:
            raise ValueError(f"origin_city harus salah satu dari {OFFICIAL_CITIES}.")
        if self.include_types is not None:
            bad = set(self.include_types) - set(VALID_ENTITY_TYPES)
            if bad:
                raise ValueError(f"include_types tak dikenal: {bad}")
        self.aspect_prefs = {a: float(w) for a, w in self.aspect_prefs.items()
                             if a in VALID_ASPECTS and w > 0}


@dataclass
class ItineraryQuery:
    """Input notebook 12. Field identik dengan notebook 12."""
    days: int
    start_hour: str = "08:00"
    end_hour: str = "18:00"
    overnight: bool = True
    avoid_ferry: bool = False
    origin_id: str | None = None
    must_visit: list[str] = field(default_factory=list)
