"""core/nb11_wrapper.py — bungkus notebook 11 (Recommendation Engine)."""
from __future__ import annotations

from dataclasses import asdict

import pandas as pd

from . import nb_exec
from .nb_cwd import notebook_cwd
from .models import RecommendationQuery

_STOP = ("validation_results = validate_engine", "=== DEFINITION", "recommendation_sample =")


def recommend(query: RecommendationQuery, art: dict) -> pd.DataFrame:
    """Jalankan recommend_destinations nb11 (notebook memuat artifact sendiri)."""
    with notebook_cwd():
        g = nb_exec.load_namespace("11_", _STOP)
        NBQuery = g["RecommendationQuery"]
        q_nb = NBQuery(**asdict(query))
        return g["recommend_destinations"](q_nb)
