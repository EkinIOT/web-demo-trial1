"""companion/opportunity_engine.py — mesin peluang wisata (Sprint 2).

Opportunity BUKAN rekomendasi baru — ia mencari aktivitas tambahan yang cocok dgn
kondisi user SAAT INI, tanpa merusak itinerary. Dua tahap:

  1. HARD GATES (boolean, membunuh kandidat): budget cukup, waktu cukup, deviasi<=detour,
     searah itinerary. Gagal satu -> gugur, tak masuk scoring.
  2. OPPORTUNITY SCORE (hanya utk yg lolos): route_compat, budget_match, review_quality,
     scenic_value, local_uniqueness. Deterministik, TANPA LLM.

CATATAN JUJUR: gate "masih buka" DIBUANG karena dataset tak punya jam buka. Menggantinya
dgn gate waktu (cukup waktu sebelum hari berakhir) yang bisa diverifikasi dari data nyata.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

# ---------------------------------------------------------------- konfigurasi (configurable)
DEFAULT_MAX_DETOUR_KM: float = 8.0        # deviasi maksimal dari rute
MIN_TIME_BUFFER_MIN: int = 60             # sisa waktu minimal utk menyisipkan opportunity
OPPORTUNITY_TYPES: tuple[str, ...] = ("coffee_shop", "hidden_gem", "scenic_view",
                                      "local_market", "photo_spot")

# bobot skor (jumlah = 1.0)
SCORE_WEIGHTS: dict[str, float] = {
    "route_compatibility": 0.30,
    "budget_match": 0.20,
    "review_quality": 0.20,
    "scenic_value": 0.15,
    "local_uniqueness": 0.15,
}


@dataclass
class Opportunity:
    """Satu peluang yang lolos hard gate + skornya."""
    entity_id: str
    display_name: str
    entity_type: str
    opp_type: str
    detour_km: float
    est_cost_idr: int
    score: float
    reasons: list[str]


def _passes_hard_gates(cand: dict, remaining_budget: int | None,
                       time_left_min: int, detour_km: float,
                       max_detour_km: float) -> tuple[bool, str]:
    """Cek 4 hard gate yg BISA diverifikasi dari data. Kembalikan (lolos, alasan_gagal)."""
    # gate 1: budget cukup
    if remaining_budget is not None and cand["est_cost"] > remaining_budget:
        return False, "budget tak cukup"
    # gate 2: waktu cukup (pengganti "masih buka" — jam buka tak ada di data)
    if time_left_min < MIN_TIME_BUFFER_MIN:
        return False, "waktu tak cukup"
    # gate 3: deviasi <= detour maksimal
    if detour_km > max_detour_km:
        return False, f"deviasi {detour_km:.1f}km > {max_detour_km}km"
    # gate 4: searah (detour wajar relatif thd max) — proxy: detour <= 70% max = searah
    if detour_km > max_detour_km * 0.7 and cand.get("_backward", False):
        return False, "tidak searah itinerary"
    return True, ""


def _opportunity_type(display_name: str, entity_type: str) -> str:
    """Tebak jenis opportunity dari nama/tipe (deterministik)."""
    n = str(display_name).lower()
    if entity_type == "restaurant" and any(k in n for k in ("kopi", "coffee", "cafe", "kafe")):
        return "coffee_shop"
    if any(k in n for k in ("puncak", "bukit", "view", "panorama", "menara", "sipinsur")):
        return "scenic_view"
    if any(k in n for k in ("pasar", "market", "umkm", "oleh")):
        return "local_market"
    if any(k in n for k in ("air terjun", "geosite", "pantai", "aek")):
        return "photo_spot"
    return "hidden_gem"


def find_opportunities(profile: pd.DataFrame, matrix: pd.DataFrame,
                       current_location: str, next_stop: str | None,
                       remaining_budget: int | None, time_left_min: int,
                       already_planned: set[str],
                       cost_lookup, max_detour_km: float = DEFAULT_MAX_DETOUR_KM,
                       top_n: int = 3) -> list[Opportunity]:
    """Cari opportunity dari sekitar lokasi user SAAT INI.

    profile/matrix : data nyata. current_location: entity_id posisi user.
    next_stop      : tujuan berikutnya (utk cek "searah"). None bila tak ada.
    already_planned: entity_id yg sudah di itinerary (jangan tawarkan ulang).
    cost_lookup    : fungsi(entity_id, entity_type)->int biaya (dari costing).
    Kembalikan Top-N opportunity terurut skor. Deterministik.
    """
    if profile is None or len(profile) == 0 or matrix is None or len(matrix) == 0:
        return []

    # jarak dari lokasi sekarang ke semua entity
    from_here = matrix[(matrix["from_entity_id"] == current_location)
                       & (matrix["mode"] != "unreachable")]
    dist_here = from_here.set_index("to_entity_id")["network_km"].to_dict()
    # jarak dari kandidat ke next_stop (utk hitung detour sebenarnya)
    to_next: dict[str, float] = {}
    if next_stop is not None:
        tn = matrix[(matrix["to_entity_id"] == next_stop)
                    & (matrix["mode"] != "unreachable")]
        to_next = tn.set_index("from_entity_id")["network_km"].to_dict()
    direct_next = dist_here.get(next_stop, 0.0) if next_stop else 0.0

    candidates: list[Opportunity] = []
    for r in profile.itertuples():
        eid = r.entity_id
        if eid in already_planned or eid == current_location:
            continue
        if r.entity_type == "lodging":       # penginapan bukan opportunity
            continue
        d_here = dist_here.get(eid)
        if d_here is None:                   # unreachable dari sini
            continue
        # detour = (here->opp->next) - (here->next). Bila tak ada next, detour = d_here.
        if next_stop is not None and eid in to_next:
            detour = (d_here + to_next[eid]) - direct_next
        else:
            detour = d_here
        detour = max(0.0, detour)

        name = getattr(r, "display_name", eid)
        etype = r.entity_type
        cost = cost_lookup(eid, etype)
        cand = {"est_cost": cost, "_backward": detour > d_here}

        ok, _ = _passes_hard_gates(cand, remaining_budget, time_left_min,
                                   detour, max_detour_km)
        if not ok:
            continue

        score, reasons = _score_opportunity(r, detour, max_detour_km, cost,
                                            remaining_budget, dist_here)
        candidates.append(Opportunity(
            entity_id=eid, display_name=name, entity_type=etype,
            opp_type=_opportunity_type(name, etype), detour_km=round(detour, 1),
            est_cost_idr=cost, score=round(score, 3), reasons=reasons,
        ))

    candidates.sort(key=lambda o: (-o.score, o.entity_id))   # deterministik
    return candidates[:top_n]


def _score_opportunity(row, detour_km: float, max_detour_km: float, cost: int,
                       remaining_budget: int | None, dist_here: dict) -> tuple[float, list[str]]:
    """Skor 0..1 dari 5 komponen. Deterministik, tanpa LLM."""
    reasons: list[str] = []

    # route_compatibility: makin kecil detour makin baik
    route_c = max(0.0, 1.0 - detour_km / max(1e-6, max_detour_km))
    if detour_km <= 2:
        reasons.append(f"Hanya {detour_km:.1f} km dari rute Anda")

    # budget_match: makin murah relatif sisa budget makin baik
    if remaining_budget and remaining_budget > 0:
        budget_m = max(0.0, 1.0 - cost / remaining_budget)
    else:
        budget_m = 1.0 if cost == 0 else 0.5
    if cost == 0:
        reasons.append("Gratis")

    # review_quality: dari bayesian_rating bila ada
    rq = getattr(row, "bayesian_rating", None)
    review_q = (float(rq) / 5.0) if (rq is not None and not pd.isna(rq)) else 0.5
    if rq is not None and not pd.isna(rq) and float(rq) >= 4.3:
        reasons.append(f"Rating tinggi ({float(rq):.1f})")

    # scenic_value: outdoor + centrality rendah (tersembunyi) = scenic
    from .weather_monitor import classify_activity
    is_outdoor = classify_activity(getattr(row, "display_name", ""), row.entity_type) == "outdoor"
    scenic_v = 0.8 if is_outdoor else 0.3

    # local_uniqueness: isolation_score tinggi = unik/tersembunyi
    iso = getattr(row, "isolation_score", None)
    local_u = float(iso) if (iso is not None and not pd.isna(iso)) else 0.5
    local_u = min(1.0, max(0.0, local_u))
    if local_u >= 0.7:
        reasons.append("Tersembunyi / jarang ramai")

    score = (SCORE_WEIGHTS["route_compatibility"] * route_c
             + SCORE_WEIGHTS["budget_match"] * budget_m
             + SCORE_WEIGHTS["review_quality"] * review_q
             + SCORE_WEIGHTS["scenic_value"] * scenic_v
             + SCORE_WEIGHTS["local_uniqueness"] * local_u)
    return score, reasons
