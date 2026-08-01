"""core/lodging.py — base camp & pembagian budget adaptif.

Dua tanggung jawab:
1. LODGING KELUAR DARI TOP-K. Penginapan bukan destinasi wisata — ia dipilih terpisah
   sebagai base camp (dalam budget, dekat klaster), tidak diranking bersama atraksi.
2. BUDGET ADAPTIF. Bagi budget per unit sebenarnya: penginapan × malam, makan × hari ×
   frekuensi, sisanya aktivitas. Cegah ketimpangan lewat gerbang peringatan.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .costing import DEFAULT_COST_BY_TYPE

# biaya makan rata-rata per orang sekali makan (Rp) — asumsi, tercatat
MEAL_COST_IDR: int = 35_000
# ambang ketimpangan: penginapan tak boleh > proporsi ini dari budget
LODGING_SHARE_WARN: float = 0.60


@dataclass
class BudgetPlan:
    """Hasil pembagian budget adaptif."""
    total: int
    lodging_alloc: int
    meals_alloc: int
    activities_alloc: int
    nights: int
    days: int
    meals_per_day: int
    imbalanced: bool
    insufficient: bool = False
    tier: str = "sehat"            # "tak_cukup" | "ketat" | "sehat" | "longgar"
    cheapest_lodging: int = 0
    options: list = None
    note: str = ""

    def __post_init__(self):
        if self.options is None:
            self.options = []


TIGHT_ACTIVITY_PER_DAY: int = 50_000
GENEROUS_SURPLUS: int = 300_000


def split_budget(total_idr: int | None, days: int, meals_per_day: int = 3,
                 lodging_included: bool = True,
                 cheapest_lodging_idr: int | None = None,
                 lodging_override: int | None = None,
                 activities_override: int | None = None) -> "BudgetPlan | None":
    """Bagi budget adaptif, menangani SEMUA tingkat budget secara jujur.

    Alur (gabungan seluruh diskusi desain):
      1. Sisihkan PENGINAPAN TERMURAH dulu (floor cost, tak terhindarkan).
      2. Sisihkan makan (kebutuhan tetap).
      3. Sisa -> aktivitas. Bila longgar: bagi rata penginapan+aktivitas.
      4. Bila budget < penginapan+makan: TAK CUKUP + opsi jalan keluar.
    cheapest_lodging_idr: harga penginapan termurah nyata (dari data).
    """
    if total_idr is None:
        return None
    total = int(total_idr)
    nights = max(0, days - 1)
    meals_alloc = days * meals_per_day * MEAL_COST_IDR
    cheapest = int(cheapest_lodging_idr) if cheapest_lodging_idr is not None else 30_000
    lodging_floor = (cheapest * nights) if (lodging_included and nights > 0) else 0

    # Kasus 1: TAK CUKUP bahkan utk penginapan termurah + makan
    minimum_needed = lodging_floor + meals_alloc
    if total < minimum_needed:
        options = []
        if nights > 0:
            options.append("Kurangi jadi 1 hari (tanpa menginap) untuk hilangkan biaya penginapan")
        options.append(f"Naikkan budget ke minimal Rp{minimum_needed:,}")
        if lodging_included and nights > 0:
            options.append("Tandai 'sudah punya penginapan' bila menginap di tempat teman/keluarga")
        return BudgetPlan(
            total=total, lodging_alloc=min(lodging_floor, total), meals_alloc=meals_alloc,
            activities_alloc=0, nights=nights, days=days, meals_per_day=meals_per_day,
            imbalanced=False, insufficient=True, tier="tak_cukup",
            cheapest_lodging=cheapest, options=options,
            note=(f"Budget Rp{total:,} tak cukup untuk {days} hari. "
                  f"Perlu minimal Rp{minimum_needed:,} "
                  f"(penginapan termurah Rp{lodging_floor:,} + makan Rp{meals_alloc:,})."))

    surplus = total - lodging_floor - meals_alloc
    activity_per_day = surplus / max(1, days)
    tier = "sehat"
    note = ""

    if activity_per_day < TIGHT_ACTIVITY_PER_DAY:
        # KETAT: penginapan termurah, semua sisa ke aktivitas
        tier = "ketat"
        lodging_alloc = lodging_floor
        activities_alloc = surplus
        note = ("Budget aktivitas terbatas -- itinerary memprioritaskan destinasi gratis & murah. "
                "Banyak tempat di Danau Toba gratis, jadi perjalanan tetap menyenangkan.")
    elif lodging_included and nights > 0:
        # SEHAT/LONGGAR: penginapan SEPADAN budget (~40% dari dana setelah makan),
        # bukan termurah. Ini mencegah "Rp1jt tapi hostel Rp30k".
        after_meals = total - meals_alloc
        lodging_target = int(after_meals * 0.40)                # target kelas penginapan
        # jangan di bawah floor (termurah nyata) atau di atas cap ketimpangan
        lodging_alloc = max(lodging_floor, min(lodging_target, int(total * LODGING_SHARE_WARN)))
        activities_alloc = total - meals_alloc - lodging_alloc
        if surplus > GENEROUS_SURPLUS:
            tier = "longgar"
            note = "Budget memungkinkan penginapan lebih nyaman & aktivitas lebih kaya."
        else:
            note = "Penginapan dipilih sepadan dengan budget Anda."
    else:
        # penginapan terpisah / trip 1 hari
        lodging_alloc = 0
        activities_alloc = surplus

    imbalanced = lodging_alloc > total * LODGING_SHARE_WARN

    # ---- override oleh user (editing manual) — dgn validasi batas ----------------
    if lodging_override is not None or activities_override is not None:
        # makan tetap (kebutuhan pasti); user membagi sisa (total - makan) antara nginap & aktivitas
        divisible = max(0, total - meals_alloc)
        lo = lodging_override if lodging_override is not None else lodging_alloc
        ac = activities_override if activities_override is not None else activities_alloc
        # jaga batas: tak negatif, tak melebihi dana yang bisa dibagi
        lo = max(0, min(int(lo), divisible))
        ac = max(0, min(int(ac), divisible))
        # bila keduanya diisi & jumlah > divisible, prioritaskan penginapan lalu sisakan utk aktivitas
        if lo + ac > divisible:
            ac = max(0, divisible - lo)
        lodging_alloc = lo
        activities_alloc = ac
        tier = "manual"
        imbalanced = lodging_alloc > total * LODGING_SHARE_WARN
        note = "Alokasi diatur manual oleh Anda."
        if lodging_alloc == 0 and lodging_included and nights > 0:
            note += " Catatan: penginapan Rp0 — pastikan Anda sudah punya tempat menginap."

    return BudgetPlan(
        total=total, lodging_alloc=lodging_alloc, meals_alloc=meals_alloc,
        activities_alloc=activities_alloc, nights=nights, days=days,
        meals_per_day=meals_per_day, imbalanced=imbalanced, insufficient=False,
        tier=tier, cheapest_lodging=cheapest, note=note)


def pick_base_camp(reco, profile, lodging_budget_per_night,
                   anchor_entity_id, matrix) -> dict | None:
    """Pilih 1 base camp (lodging) — SEPADAN BUDGET, bukan asal termurah.

    Kriteria (gabungan diskusi): pilih penginapan yang harganya MENDEKATI alokasi
    (lodging_budget_per_night), dgn rating baik, dan dekat ke gerbang. Budget besar ->
    penginapan lebih nyaman (bukan hostel termurah). Budget kecil (alokasi rendah) ->
    otomatis dapat yang murah.
    """
    if profile is None or len(profile) == 0:
        return None
    lodg = profile[profile["entity_type"] == "lodging"].copy()
    if len(lodg) == 0:
        return None

    has_price = "price_min_idr" in lodg.columns
    target = float(lodging_budget_per_night) if lodging_budget_per_night else None

    # rating (bayesian bila ada, else average) utk tie-break kualitas
    rating_col = None
    for c in ("bayesian_rating", "average_rating", "rating"):
        if c in lodg.columns:
            rating_col = c
            break

    # jarak ke gerbang
    # jarak base camp: ke PUSAT MASSA tempat wisata (bukan cuma gerbang), agar base camp
    # dekat ke tempat yang benar-benar dikunjungi. Kalau wisata di Samosir, base camp di
    # Samosir. Rata-rata jarak lodging -> tiap tempat rekomendasi.
    dist_map = {}
    reco_ids = list(reco["entity_id"]) if reco is not None and "entity_id" in reco.columns else []
    if reco_ids and matrix is not None and len(matrix):
        # untuk tiap lodging, rata-rata jarak ke semua tempat wisata rekomendasi
        m = matrix[(matrix["to_entity_id"].isin(reco_ids))
                   & (matrix["mode"] != "unreachable")]
        avg_to_reco = m.groupby("from_entity_id")["network_km"].mean().to_dict()
        dist_map = avg_to_reco
    elif anchor_entity_id and matrix is not None and len(matrix):
        # fallback: jarak ke gerbang bila tak ada rekomendasi
        d = matrix[(matrix["from_entity_id"] == anchor_entity_id)
                   & (matrix["mode"] != "unreachable")]
        dist_map = d.set_index("to_entity_id")["network_km"].to_dict()
    lodg = lodg.assign(_dist=lodg["entity_id"].map(dist_map))

    if has_price and target is not None:
        # SKOR: utamakan harga mendekati target (dari BAWAH lebih baik: jangan over-budget),
        # lalu rating tinggi, lalu dekat gerbang.
        price = lodg["price_min_idr"].astype("Float64").astype(float)
        # dalam budget = harga <= target*1.15 (toleransi 15% agar tak terlalu kaku)
        in_range = lodg[price <= target * 1.15].copy()
        if len(in_range) == 0:
            # tak ada yg <= target -> pilih termurah yang ada (budget tak cukup utk kelas ini)
            in_range = lodg.copy()
        pr = in_range["price_min_idr"].astype("Float64").astype(float)
        # jarak harga ke target (makin dekat makin baik), dinormalisasi
        in_range = in_range.assign(_pricegap=(pr - target).abs())
        # skor gabungan: pricegap kecil (0.5) + rating tinggi (0.3) + dekat (0.2)
        maxgap = in_range["_pricegap"].max() or 1
        in_range = in_range.assign(_pscore=1 - in_range["_pricegap"] / (maxgap + 1e-6))
        if rating_col:
            rt = in_range[rating_col].astype("Float64").astype(float).fillna(3.5) / 5.0
            in_range = in_range.assign(_rscore=rt)
        else:
            in_range = in_range.assign(_rscore=0.7)
        maxd = in_range["_dist"].max() or 1
        in_range = in_range.assign(_dscore=1 - in_range["_dist"].fillna(maxd) / (maxd + 1e-6))
        in_range = in_range.assign(
            _score=0.35 * in_range["_pscore"] + 0.25 * in_range["_rscore"] + 0.40 * in_range["_dscore"])
        lodg = in_range.sort_values("_score", ascending=False)
    else:
        # tanpa harga/target: terdekat ke gerbang
        lodg = lodg.sort_values("_dist", na_position="last")

    pick = lodg.iloc[0]
    price = pick.get("price_min_idr", None)
    price = None if pd.isna(price) else int(price)
    display_name = pick.get("display_name", pick["entity_id"])
    rating = None
    if rating_col and not pd.isna(pick.get(rating_col)):
        rating = round(float(pick[rating_col]), 1)
    return {
        "entity_id": pick["entity_id"],
        "display_name": display_name,
        "kabupaten": pick.get("kabupaten", None),
        "price_per_night": price,
        "rating": rating,
        "distance_from_gateway_km": (round(float(pick["_dist"]), 1)
                                     if pd.notna(pick.get("_dist")) else None),
    }


def strip_lodging_from_topk(reco: pd.DataFrame) -> pd.DataFrame:
    """Buang lodging dari Top-K — penginapan bukan destinasi wisata.

    Mengembalikan Top-K hanya berisi attraction & restaurant, rank di-nomori ulang.
    """
    if reco is None or len(reco) == 0:
        return reco
    out = reco[reco["entity_type"] != "lodging"].copy()
    if "rank" in out.columns:
        out["rank"] = range(1, len(out) + 1)
    return out.reset_index(drop=True)


def rebase_days_from_basecamp(itin: pd.DataFrame, base_camp: dict | None,
                              matrix: pd.DataFrame | None,
                              start_hour: str = "08:00") -> pd.DataFrame:
    """Koreksi jarak & waktu hari 2+ agar dimulai dari BASE CAMP (bukan stop terakhir kemarin).

    Opsi B: tak menyentuh urutan/partisi nb12. Hanya membetulkan:
      - travel_distance_km & travel_minutes stop PERTAMA tiap hari (>1) = base_camp -> stop
      - menggeser arrive/leave time hari itu sesuai leg pertama yang baru
    Hari 1 tak diubah (mulai dari gerbang, sudah benar).

    Mengembalikan itinerary baru (copy). Bila base_camp/matrix None, kembalikan apa adanya.
    """
    if base_camp is None or matrix is None or len(itin) == 0:
        return itin
    bc_id = base_camp.get("entity_id")
    if bc_id is None:
        return itin

    # lookup jarak/waktu/ferry dari base camp
    from_bc = matrix[(matrix["from_entity_id"] == bc_id) & (matrix["mode"] != "unreachable")]
    dist_bc = from_bc.set_index("to_entity_id")["network_km"].to_dict()
    time_bc = from_bc.set_index("to_entity_id")["duration_min_excl_wait"].to_dict()
    ferry_bc = from_bc.set_index("to_entity_id")["requires_ferry"].to_dict()

    out = itin.copy().reset_index(drop=True)
    start_min = _hhmm_to_min(start_hour)
    days = sorted(out["day"].unique())

    for day in days:
        if day == days[0]:
            continue  # hari 1 dari gerbang — tak diubah
        day_idx = out.index[out["day"] == day].tolist()
        if not day_idx:
            continue
        first = day_idx[0]
        first_eid = out.at[first, "entity_id"]

        # leg pertama: base camp -> stop pertama hari ini
        new_dist = dist_bc.get(first_eid)
        new_time = time_bc.get(first_eid)
        if new_dist is None or new_time is None:
            continue  # unreachable dari base camp — biarkan apa adanya
        new_ferry = bool(ferry_bc.get(first_eid, False))

        old_travel = float(out.at[first, "travel_minutes"] or 0)
        # geser waktu: hari mulai jam start_hour dari base camp
        arrive_min = start_min + float(new_time)
        # perbarui leg pertama
        out.at[first, "travel_distance_km"] = round(float(new_dist), 2)
        out.at[first, "travel_minutes"] = round(float(new_time), 1)
        out.at[first, "requires_ferry"] = new_ferry
        vmin = float(out.at[first, "visit_duration_min"] or 0)
        out.at[first, "arrive_time"] = _min_to_hhmm(arrive_min)
        out.at[first, "leave_time"] = _min_to_hhmm(arrive_min + vmin)

        # geser stop berikutnya di hari itu mengikuti pergeseran (jaga selisih antar-stop)
        prev_leave = arrive_min + vmin
        for idx in day_idx[1:]:
            travel = float(out.at[idx, "travel_minutes"] or 0)
            arr = prev_leave + travel
            v = float(out.at[idx, "visit_duration_min"] or 0)
            out.at[idx, "arrive_time"] = _min_to_hhmm(arr)
            out.at[idx, "leave_time"] = _min_to_hhmm(arr + v)
            prev_leave = arr + v

    return out
