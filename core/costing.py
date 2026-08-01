"""core/costing.py — estimasi biaya per kunjungan & pelacakan budget.

Dipakai baik oleh jalur nyata maupun dummy. Sumber harga: kolom price_min_idr/price_max_idr
dari destination_profile (90% terisi). Untuk entity tanpa harga, pakai asumsi default per
tipe — DITANDAI jelas agar tak menyesatkan.

Estimasi bersifat KASAR (dataset hanya punya rentang harga masuk/menu, bukan pengeluaran
aktual). Ditampilkan sebagai perkiraan, bukan angka pasti.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# asumsi default bila entity tak punya data harga (per kunjungan, Rp)
DEFAULT_COST_BY_TYPE: dict[str, int] = {
    "attraction": 15_000,   # tiket masuk rata-rata bila ada
    "restaurant": 35_000,   # sekali makan
    "lodging": 300_000,     # per malam
}


def estimate_visit_cost(entity_type: str, price_min: float | None,
                        price_max: float | None) -> tuple[int, bool]:
    """Perkiraan biaya satu kunjungan. Kembalikan (biaya_idr, is_assumed).

    Pakai HARGA MINIMUM (bukan titik-tengah) untuk attraction/restaurant: price_min
    mencerminkan tiket masuk/menu termurah yang realistis, sedangkan price_max sering
    tercemar (paket mahal, atau entity hibrida "resto & penginapan" yang price_max-nya
    tarif menginap). Untuk lodging, midpoint tetap dipakai (memang tarif kamar).
    is_assumed=True bila tak ada data harga → default per tipe.
    """
    has_min = not pd.isna(price_min)
    has_max = not pd.isna(price_max)

    if entity_type == "lodging":
        if has_min and has_max:
            return int(round((float(price_min) + float(price_max)) / 2)), False
        if has_min:
            return int(round(float(price_min))), False
        return DEFAULT_COST_BY_TYPE.get("lodging", 300_000), True

    # attraction & restaurant: pakai harga minimum (konservatif, hindari max liar)
    if has_min:
        return int(round(float(price_min))), False
    if has_max:
        return int(round(float(price_max))), False
    return DEFAULT_COST_BY_TYPE.get(entity_type, 20_000), True


def add_cost_column(itin: pd.DataFrame, profile: pd.DataFrame | None) -> pd.DataFrame:
    """Tambah kolom est_cost_idr & cost_assumed ke itinerary.

    profile: destination_profile utk lookup harga (bila None/kosong, semua pakai default).
    """
    out = itin.copy()
    price_lookup: dict[str, tuple] = {}
    if profile is not None and len(profile) and "price_min_idr" in profile.columns:
        for r in profile.itertuples():
            price_lookup[r.entity_id] = (getattr(r, "price_min_idr", None),
                                         getattr(r, "price_max_idr", None))

    costs, assumed = [], []
    for r in out.itertuples():
        pmin, pmax = price_lookup.get(r.entity_id, (None, None))
        c, is_asm = estimate_visit_cost(r.entity_type, pmin, pmax)
        costs.append(c)
        assumed.append(is_asm)
    out["est_cost_idr"] = costs
    out["cost_assumed"] = assumed
    return out


def budget_summary(itin_with_cost: pd.DataFrame, budget_idr: int | None,
                   lodging_total: int = 0, transport_total: int = 0) -> dict:
    """Ringkasan budget: total (stop + penginapan + transport), sisa, status.

    lodging_total: biaya penginapan (harga/malam x malam). transport_total: ongkos
    transport (titik tengah dari core.transport_cost). Beri 0 bila tak berlaku.

    Kembalikan: total_cost, stops_cost, lodging_cost, transport_cost, budget,
    remaining, over_budget, n_assumed.
    """
    stops = int(itin_with_cost["est_cost_idr"].sum()) if len(itin_with_cost) else 0
    lodging = int(lodging_total or 0)
    transport = int(transport_total or 0)
    total = stops + lodging + transport
    n_assumed = int(itin_with_cost["cost_assumed"].sum()) if len(itin_with_cost) else 0
    remaining = (int(budget_idr) - total) if budget_idr else None
    return {
        "total_cost": total,
        "stops_cost": stops,
        "lodging_cost": lodging,
        "transport_cost": transport,
        "budget": int(budget_idr) if budget_idr else None,
        "remaining": remaining,
        "over_budget": (remaining is not None and remaining < 0),
        "n_assumed": n_assumed,
    }


def format_idr_short(amount: int | float | None) -> str:
    """Format rupiah ringkas agar muat di kolom sempit: 652500 -> 'Rp 652rb', 3000000 -> 'Rp 3,0jt'."""
    if amount is None:
        return "—"
    a = int(round(float(amount)))
    neg = a < 0
    a = abs(a)
    if a >= 1_000_000:
        s = f"Rp {a/1_000_000:.1f}jt".replace(".0jt", "jt")
    elif a >= 1_000:
        s = f"Rp {a/1_000:.0f}rb"
    else:
        s = f"Rp {a:,}"
    return ("-" + s) if neg else s
