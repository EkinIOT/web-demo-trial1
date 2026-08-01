"""core/nb12_wrapper.py — bungkus notebook 12 (Itinerary Optimizer)."""
from __future__ import annotations

from dataclasses import asdict

import pandas as pd

from . import nb_exec
from .nb_cwd import notebook_cwd
from .models import ItineraryQuery

_STOP = ("EVAL_QUERIES: dict", "validation_results = validate", "=== DEFINITION")


def build(topk: pd.DataFrame, iq: ItineraryQuery, art: dict) -> tuple[pd.DataFrame, dict]:
    """Jalankan build_itinerary nb12 (notebook memuat artifact sendiri).

    Membersihkan NA di kolom yang nb12 evaluasi sbg boolean/numerik, karena nb12 divalidasi
    dgn data tanpa NA. NA di requires_ferry -> False (default aman: anggap tak butuh ferry).
    Ini di WRAPPER, tak menyentuh nb11/nb12 yang final.
    """
    topk = topk.copy()
    # KUNCI: nb12 partition_days memakai kolom 'lake_side_dominant'. Bila output nb11 tak
    # memuatnya (atau NA), sorted(set(...)) di nb12 gagal saat origin di pulau. Isi dari
    # artifact profile (sumber tervalidasi), default 'mainland' bila tetap kosong.
    if art is not None and "profile" in art and "entity_id" in topk.columns:
        prof = art["profile"]
        if "lake_side_dominant" in prof.columns:
            side_map = dict(zip(prof["entity_id"], prof["lake_side_dominant"]))
            existing = topk["lake_side_dominant"] if "lake_side_dominant" in topk.columns else None
            filled = topk["entity_id"].map(side_map)
            if existing is not None:
                filled = existing.where(existing.notna(), filled)
            topk["lake_side_dominant"] = filled.astype("object").where(filled.notna(), "mainland").astype(str)
    if "lake_side_dominant" not in topk.columns:
        topk["lake_side_dominant"] = "mainland"

    # requires_ferry: NA -> False (nb12 mengevaluasi ini sbg boolean)
    if "requires_ferry" in topk.columns:
        topk["requires_ferry"] = topk["requires_ferry"].fillna(False).astype(bool)
    # Pembersihan MENYELURUH: nb12 divalidasi dgn data tanpa NA. Output nb11 kita bisa punya
    # NA (Arrow/nullable) di berbagai kolom -> nb12 tersandung. Bersihkan semua kolom di sini
    # (di WRAPPER, tak menyentuh nb11/nb12 final).
    for col in topk.columns:
        if col == "requires_ferry":
            continue
        s = topk[col]
        dt = str(s.dtype).lower()
        is_stringy = (s.dtype == object or "string" in dt or "category" in dt or "arrow" in dt)
        if is_stringy:
            default = "Toba" if col == "kabupaten" else (
                "mainland" if "lake_side" in col else "")
            topk[col] = s.astype("object").where(s.notna(), default)
        elif pd.api.types.is_numeric_dtype(s) or "int" in dt or "float" in dt:
            topk[col] = pd.to_numeric(s, errors="coerce").astype("float64").fillna(0.0)

    with notebook_cwd():
        g = nb_exec.load_namespace("12_", _STOP)
        NBItinQuery = g["ItineraryQuery"]
        iq_nb = NBItinQuery(**asdict(iq))
        return g["build_itinerary"](topk, iq_nb)
