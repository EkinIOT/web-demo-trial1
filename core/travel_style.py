"""core/travel_style.py — terapkan gaya perjalanan (kepadatan stop/hari).

Gaya perjalanan mengontrol TEMPO: berapa stop nyaman per hari. Berbeda dari Top-K
(berapa tempat direkomendasikan). Santai=3/hari, Seimbang=5/hari, Padat=tanpa batas.

Ini menyelesaikan keanehan "12 stop dijejalkan lalu 5 dibuang": alih-alih menjejalkan
sebanyak yang muat jam operasional, batasi sesuai tempo yang user pilih.
"""
from __future__ import annotations

import pandas as pd

from . import config


def apply_style_cap(itin: pd.DataFrame, travel_style: str) -> tuple[pd.DataFrame, int]:
    """Batasi jumlah stop per hari sesuai gaya. Kembalikan (itinerary_terpotong, n_dropped).

    Stop yang melebihi batas per hari dibuang (dari yang terakhir/skor terendah di hari itu).
    Padat (batas None) tak mengubah apa pun. n_dropped = berapa stop dibuang.
    """
    if itin is None or len(itin) == 0:
        return itin, 0
    max_per_day = config.TRAVEL_STYLE_MAX_STOPS.get(travel_style)
    if max_per_day is None:                      # Padat: tanpa batas
        return itin, 0

    kept_parts = []
    dropped = 0
    for day in sorted(itin["day"].unique()):
        grp = itin[itin["day"] == day].sort_values("order")
        # penginapan (lodging) tak dihitung sbg "stop wisata" — selalu dipertahankan
        non_lodging = grp[grp["entity_type"] != "lodging"]
        lodging = grp[grp["entity_type"] == "lodging"]
        if len(non_lodging) > max_per_day:
            dropped += len(non_lodging) - max_per_day
            non_lodging = non_lodging.head(max_per_day)
        kept_parts.append(pd.concat([non_lodging, lodging]))

    result = pd.concat(kept_parts).sort_values(["day", "order"]).reset_index(drop=True)
    return result, dropped
