"""core/loaders.py — muat artifact parquet sekali (cache-able).

Dipisah dari logika agar app.py bisa membungkus dengan @st.cache_resource. Bila artifact
tak ada di disk, load_all mengembalikan None dan dashboard beralih ke mode dummy.
"""
from __future__ import annotations

import functools

import pandas as pd

from . import config


@functools.lru_cache(maxsize=1)
def load_all() -> dict[str, pd.DataFrame] | None:
    """Muat seluruh artifact pipeline. None bila artifact inti tak tersedia.

    Mengembalikan dict: profile, matrix, origin_legs, node_registry, entity_core,
    ferry_edges, ferry_paths — atau None (mode dummy).
    """
    if not config.artifacts_available():
        return None

    art: dict[str, pd.DataFrame] = {}
    art["profile"] = pd.read_parquet(config.PROFILE_PATH)
    art["matrix"] = pd.read_parquet(config.MATRIX_PATH)
    # artifact opsional — muat bila ada, biarkan kosong bila tidak (Sprint 1 tak wajib semua)
    for key, path in (
        ("origin_legs", config.ORIGIN_LEGS_PATH),
        ("node_registry", config.NODE_REGISTRY_PATH),
        ("entity_core", config.ENTITY_CORE_PATH),
        ("ferry_edges", config.FERRY_EDGES_PATH),
        ("ferry_paths", config.FERRY_PATHS_PATH),
    ):
        art[key] = pd.read_parquet(path) if path.exists() else pd.DataFrame()
    return art
