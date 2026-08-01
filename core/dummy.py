"""core/dummy.py — data tiruan bila notebook 10-12 belum bisa dipanggil.

Semua fungsi di sini menghasilkan output BERBENTUK IDENTIK dengan pipeline nyata
(kolom & tipe sama), sehingga panel UI tak perlu tahu apakah data nyata atau dummy.
Dummy ditandai jelas agar tak menyesatkan saat demo.
"""
from __future__ import annotations

import pandas as pd

from .models import RecommendationQuery


def dummy_intent(text: str) -> RecommendationQuery:
    """RecommendationQuery tiruan yang wajar dari teks (tanpa LLM)."""
    low = text.lower()
    aspects: dict[str, float] = {}
    if any(w in low for w in ("pemandangan", "alam", "view", "danau")):
        aspects["view"] = 1.0
    if any(w in low for w in ("makan", "kuliner", "food")):
        aspects["food"] = 0.6
    if not aspects:
        aspects["view"] = 1.0
    city = None
    for c in ("Medan", "Sibolga", "Tebing Tinggi"):
        if c.lower() in low:
            city = c
            break
    return RecommendationQuery(origin_city=city, max_distance_km=100.0,
                               aspect_prefs=aspects, k=10)


def dummy_recommendations(k: int = 10, max_distance_km: float | None = None) -> pd.DataFrame:
    """Top-K tiruan dgn kolom IDENTIK output notebook 11.

    Menghormati max_distance_km (bila diberikan) agar mode demo tak menyesatkan —
    tanpa ini, data contoh menampilkan destinasi jauh meski user membatasi jarak.
    """
    rows = [
        ("ATTR_0007", "Puncak Huta Ginjang", "attraction", "Tapanuli Utara", 0.82, 38.0, False),
        ("ATTR_0015", "Bukit Holbung", "attraction", "Samosir", 0.79, 54.0, True),
        ("ATTR_0022", "Air Terjun Situmurun", "attraction", "Toba", 0.74, 48.0, False),
        ("RESTO_0003", "Rumah Makan Rahmat", "restaurant", "Simalungun", 0.71, 22.0, False),
        ("ATTR_0031", "Tao Silalahi", "attraction", "Dairi", 0.68, 71.0, False),
        ("ATTR_0044", "Menara Pandang Tele", "attraction", "Samosir", 0.66, 60.0, True),
        ("LODGE_0002", "Tabo Cottages", "lodging", "Samosir", 0.63, 58.0, True),
        ("RESTO_0009", "Lago Resto", "restaurant", "Toba", 0.61, 30.0, False),
        ("ATTR_0055", "Bukit Senyum", "attraction", "Humbang Hasundutan", 0.58, 44.0, False),
        ("ATTR_0061", "Sipinsur", "attraction", "Humbang Hasundutan", 0.55, 40.0, False),
    ]
    # hormati batas jarak (kolom jarak = indeks 5 di tuple)
    if max_distance_km is not None:
        rows = [row for row in rows if row[5] <= max_distance_km]
    rows = rows[:k]
    if not rows:  # semua dummy melebihi batas jarak
        return pd.DataFrame(columns=[
            "rank","entity_id","display_name","entity_type","kabupaten",
            "final_score","distance_km","requires_ferry","budget_fit",
            "has_semantic","reasons"])
    reasons = [
        ["Pemandangan sangat baik (data contoh)", "Rating termasuk 10% teratas"],
        ["Tersembunyi / jarang ramai", "Perlu menyeberang dengan ferry"],
        ["Pemandangan sangat baik (data contoh)", "Hanya 48 km dari titik asal"],
        ["Makanan sangat baik (data contoh)", "Sesuai budget"],
        ["Pemandangan sangat baik (data contoh)", "Destinasi populer"],
    ]
    df = pd.DataFrame(rows, columns=[
        "entity_id", "display_name", "entity_type", "kabupaten",
        "final_score", "distance_km", "requires_ferry"])
    df.insert(0, "rank", range(1, len(df) + 1))
    df["budget_fit"] = 1.0
    df["has_semantic"] = True
    df["reasons"] = [reasons[i % len(reasons)] for i in range(len(df))]
    return df


def dummy_itinerary(topk: pd.DataFrame, days: int = 2) -> tuple[pd.DataFrame, dict]:
    """Itinerary tiruan dgn kolom IDENTIK output notebook 12."""
    picks = topk[topk["entity_type"] != "lodging"].head(min(6, len(topk)))
    rows = []
    per_day = max(1, len(picks) // days)
    clock = [8 * 60, 8 * 60]
    for i, (_, r) in enumerate(picks.iterrows()):
        d = min(days, i // per_day + 1)
        arrive = clock[d - 1] if d - 1 < len(clock) else 8 * 60
        vmin = 90 if r["entity_type"] == "attraction" else 60
        rows.append({
            "day": d, "order": (i % per_day) + 1, "entity_id": r["entity_id"],
            "display_name": r["display_name"], "entity_type": r["entity_type"],
            "kabupaten": r["kabupaten"], "lake_side": "mainland",
            "arrive_time": f"{arrive // 60:02d}:{arrive % 60:02d}",
            "leave_time": f"{(arrive + vmin) // 60:02d}:{(arrive + vmin) % 60:02d}",
            "visit_duration_min": vmin, "travel_minutes": 30.0,
            "travel_distance_km": round(float(r["distance_km"]) / 2, 1),
            "requires_ferry": bool(r["requires_ferry"]), "ferry_wait_min": 0.0,
            "is_must_visit": False,
        })
        if d - 1 < len(clock):
            clock[d - 1] = arrive + vmin + 30
    itin = pd.DataFrame(rows)
    meta = {
        "total_distance_km": round(float(itin["travel_distance_km"].sum()), 1) if len(itin) else 0.0,
        "total_minutes": float(itin["travel_minutes"].sum() + itin["visit_duration_min"].sum()) if len(itin) else 0.0,
        "jumlah_stop": len(itin), "jumlah_ferry": int(itin["requires_ferry"].sum()) if len(itin) else 0,
        "dropped_entities": [], "dropped_must_visit": [],
    }
    return itin, meta
