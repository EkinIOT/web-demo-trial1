"""core/transport_cost.py — estimasi ongkos transport per-leg + total.

Model berlapis, memakai DATA NYATA sebisanya dan hanya mengasумsi bensin kendaraan
pribadi:
  - Feri            : tarif nyata per penumpang dari ferry_edges (Rp3.500-15.000) x orang.
  - Berangkat asal  : tarif nyata per penumpang dari origin_legs (mis. Medan->koridor)
                      untuk moda umum/travel; kendaraan pribadi -> estimasi bensin.
  - Antar-tempat    : kendaraan pribadi -> estimasi bensin per km (per KENDARAAN, tak
                      dikali orang); umum -> estimasi per km sebagai perkiraan (ditandai).

Perbedaan penting yang dijaga jujur:
  - feri & travel umum = PER PENUMPANG  -> dikali jumlah orang.
  - bensin kendaraan pribadi = PER KENDARAAN -> TIDAK dikali jumlah orang.

Tarif per km (asumsi, mudah diubah di sini): Motor 2.000; Mobil 3.000-4.000.
"""
from __future__ import annotations

from functools import lru_cache

import pandas as pd

from . import config

# --- tarif per km kendaraan pribadi (ASUMSI; ditandai 'estimasi' di UI) ---------
RATE_PER_KM: dict[str, tuple[int, int]] = {
    "Motor": (1500, 1500),
    "Mobil": (2500, 2500),
    "Travel": (2500, 2500),
    "Bus": (2500, 2500),
    "Jalan kaki": (0, 0),
}
_PRIVATE = ("Motor", "Mobil", "Jalan kaki")   # moda pribadi (bensin per kendaraan)
_DEFAULT_FERRY = (3500, 15000)


def _rate(mode: str | None) -> tuple[int, int]:
    return RATE_PER_KM.get(mode or "Mobil", (3000, 4000))


@lru_cache(maxsize=1)
def _ferry_fare() -> tuple[int, int]:
    """Tarif feri per penumpang (min, max) dari data; fallback ke default."""
    try:
        fe = pd.read_parquet(config.DATA_DIR / "features/graph/ferry_edges.parquet")
        lo = int(fe["fare_min_idr"].dropna().min())
        hi = int(fe["fare_max_idr"].dropna().max())
        return (lo or _DEFAULT_FERRY[0], hi or _DEFAULT_FERRY[1])
    except Exception:
        return _DEFAULT_FERRY


@lru_cache(maxsize=1)
def _origin_legs() -> pd.DataFrame | None:
    try:
        return pd.read_parquet(config.DATA_DIR / "features/route/origin_legs.parquet")
    except Exception:
        return None


def _origin_leg_fare(origin_city: str | None) -> tuple[int, int] | None:
    """Tarif nyata per penumpang dari kota asal (min, max) bila cocok di origin_legs."""
    if not origin_city:
        return None
    df = _origin_legs()
    if df is None or len(df) == 0:
        return None
    key = str(origin_city).lower()
    hit = df[df["origin_city"].str.lower().apply(lambda c: c in key or key in c)]
    if len(hit) == 0:
        return None
    return int(hit["fare_min_idr"].min()), int(hit["fare_max_idr"].max())


@lru_cache(maxsize=1)
def _travel_matrix() -> pd.DataFrame | None:
    try:
        tm = pd.read_parquet(config.DATA_DIR / "features/pair/travel_matrix.parquet")
        return tm[["from_entity_id", "to_entity_id", "network_km", "requires_ferry"]]
    except Exception:
        return None


def _leg_lookup(a: str, b: str) -> tuple[float | None, bool]:
    """Jarak jaringan (km) + apakah butuh feri antara dua entity, dari travel_matrix."""
    tm = _travel_matrix()
    if tm is None or not a or not b:
        return None, False
    hit = tm[(tm["from_entity_id"] == a) & (tm["to_entity_id"] == b)]
    if len(hit) == 0:
        hit = tm[(tm["from_entity_id"] == b) & (tm["to_entity_id"] == a)]
    if len(hit) == 0:
        return None, False
    row = hit.iloc[0]
    return float(row["network_km"]), bool(row["requires_ferry"])


def leg_cost(distance_km: float, requires_ferry: bool, mode: str | None,
             group_size: int | None) -> dict:
    """Ongkos satu leg. Kembalikan {min, max, basis}.

    Feri: tarif per penumpang x orang. Darat: per km (kendaraan pribadi per kendaraan).
    """
    g = max(1, int(group_size or 1))
    if requires_ferry:
        fmin, fmax = _ferry_fare()
        return {"min": fmin * g, "max": fmax * g, "basis": "feri (tarif data)"}
    rmin, rmax = _rate(mode)
    d = float(distance_km or 0)
    return {"min": int(rmin * d), "max": int(rmax * d), "basis": "estimasi bensin per km"}


def origin_roundtrip_cost(origin_city: str | None, origin_distance_km: float | None,
                          mode: str | None, group_size: int | None) -> dict:
    """Ongkos berangkat dari kota asal, PULANG-PERGI. {min, max, basis}."""
    g = max(1, int(group_size or 1))
    d = float(origin_distance_km or 0)
    if d <= 0:
        return {"min": 0, "max": 0, "basis": "asal di dalam kawasan"}
    # moda umum/travel + kota tercakup -> tarif nyata per penumpang
    if mode not in _PRIVATE:
        fare = _origin_leg_fare(origin_city)
        if fare:
            return {"min": fare[0] * g * 2, "max": fare[1] * g * 2,
                    "basis": "tarif travel data (PP)"}
    # kendaraan pribadi -> bensin per kendaraan, PP
    rmin, rmax = _rate(mode)
    return {"min": int(rmin * d * 2), "max": int(rmax * d * 2),
            "basis": "estimasi bensin (PP)"}


def summarize(itinerary: pd.DataFrame, origin_city: str | None,
              origin_distance_km: float | None, mode: str | None,
              group_size: int | None, round_trip: bool = True,
              base_camp_id: str | None = None) -> dict:
    """Hitung ongkos transport seluruh trip + tempel kolom ongkos per-leg ke itinerary.

    base_camp_id: bila diberi & trip menginap, ongkos transfer ke/dari base camp tiap
    malam (stop terakhir -> base camp, base camp -> stop pertama besok) ikut dihitung
    dari travel_matrix (jarak + feri nyata).
    """
    ferry_min = ferry_max = land_min = land_max = 0
    n_ferry = 0
    per_leg_mid = []
    per_leg_basis = []

    for _, r in itinerary.iterrows():
        c = leg_cost(r.get("travel_distance_km", 0), bool(r.get("requires_ferry", False)),
                     mode, group_size)
        per_leg_mid.append(int((c["min"] + c["max"]) / 2))
        per_leg_basis.append(c["basis"])
        if r.get("requires_ferry", False):
            ferry_min += c["min"]; ferry_max += c["max"]; n_ferry += 1
        else:
            land_min += c["min"]; land_max += c["max"]

    itinerary = itinerary.copy()
    itinerary["transport_cost_idr"] = per_leg_mid
    itinerary["transport_cost_basis"] = per_leg_basis

    # transfer ke/dari base camp tiap malam (bila menginap)
    bc_km = 0.0
    bc_legs = 0
    bc_ferry = 0
    if base_camp_id and "day" in itinerary.columns:
        days_sorted = sorted(itinerary["day"].unique())
        for i in range(len(days_sorted) - 1):
            d, dn = days_sorted[i], days_sorted[i + 1]
            g1 = itinerary[itinerary["day"] == d].sort_values("order")
            g2 = itinerary[itinerary["day"] == dn].sort_values("order")
            if len(g1) == 0 or len(g2) == 0:
                continue
            last_id = g1.iloc[-1]["entity_id"]
            first_id = g2.iloc[0]["entity_id"]
            for a, b in ((last_id, base_camp_id), (base_camp_id, first_id)):
                km, fer = _leg_lookup(a, b)
                if km is None:
                    continue
                c = leg_cost(km, fer, mode, group_size)
                bc_km += km; bc_legs += 1
                if fer:
                    ferry_min += c["min"]; ferry_max += c["max"]; bc_ferry += 1; n_ferry += 1
                else:
                    land_min += c["min"]; land_max += c["max"]

    origin = origin_roundtrip_cost(origin_city, origin_distance_km, mode, group_size) \
        if round_trip else {"min": 0, "max": 0, "basis": "-"}

    total_min = ferry_min + land_min + origin["min"]
    total_max = ferry_max + land_max + origin["max"]

    assumptions = []
    if mode in _PRIVATE and mode != "Jalan kaki":
        rmin, rmax = _rate(mode)
        rtxt = f"Rp{rmin:,}" if rmin == rmax else f"Rp{rmin:,}-{rmax:,}"
        assumptions.append(f"Ongkos {mode.lower()} pribadi diperkirakan {rtxt}/km "
                           "(bensin, per kendaraan).")
    if n_ferry:
        fmin, fmax = _ferry_fare()
        assumptions.append(f"Feri Rp{fmin:,}-{fmax:,}/orang x {max(1, int(group_size or 1))} "
                           f"orang x {n_ferry} penyeberangan (tarif data).")
    if bc_legs:
        assumptions.append(f"Termasuk transfer ke/dari base camp: {bc_legs} kali "
                           f"(~{bc_km:.0f} km).")

    return {
        "total_min": total_min, "total_max": total_max,
        "total_mid": int((total_min + total_max) / 2),
        "origin": origin, "ferry_min": ferry_min, "ferry_max": ferry_max,
        "land_min": land_min, "land_max": land_max, "n_ferry": n_ferry,
        "base_camp_km": round(bc_km, 0), "base_camp_legs": bc_legs,
        "mode": mode, "group_size": max(1, int(group_size or 1)),
        "assumptions": assumptions, "itinerary": itinerary,
    }
