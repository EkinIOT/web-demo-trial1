"""core/config.py — konfigurasi bersama seluruh dashboard.

Satu sumber kebenaran untuk: path artifact, konstanta domain (WAJIB identik dengan
notebook 10/11/12), dan kredensial LLM (dibaca dari environment, TIDAK PERNAH hardcode).
"""
from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------- LLM (dari env)
LLM_BASE_URL: str = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1")
LLM_API_KEY: str = os.environ.get("LLM_API_KEY", "")
LLM_MODEL: str = os.environ.get("LLM_MODEL", "gpt-4o-mini")
LLM_TEMPERATURE: float = 0.0
LLM_MAX_TOKENS: int = 600
LLM_TIMEOUT_S: float = 30.0
MAX_RETRIES: int = 3
RETRY_BACKOFF_S: float = 1.0

# ---------------------------------------------------------------- domain (samakan nb10/11/12)
VALID_ASPECTS: tuple[str, ...] = ("view", "food", "service", "cleanliness", "price")
OFFICIAL_CITIES: tuple[str, ...] = ("Medan", "Sibolga", "Tebing Tinggi")
VALID_ENTITY_TYPES: tuple[str, ...] = ("attraction", "restaurant", "lodging")
VALID_KABUPATEN: tuple[str, ...] = (
    "Dairi", "Humbang Hasundutan", "Samosir", "Simalungun", "Tapanuli Utara", "Toba",
)
DEFAULT_K: int = 10

# ---------------------------------------------------------------- transport & travel style (UI)
TRANSPORT_OPTIONS: tuple[str, ...] = ("Motor", "Mobil", "Travel", "Bus", "Jalan kaki")
TRAVEL_STYLE_OPTIONS: tuple[str, ...] = ("Santai", "Seimbang", "Padat")

# Gaya perjalanan -> maksimal stop/hari (kepadatan jadwal). None = sebanyak yang muat.
# Santai: longgar, banyak waktu tiap tempat. Padat: kejar maksimal.
TRAVEL_STYLE_MAX_STOPS: dict[str, int | None] = {
    "Santai": 3,
    "Seimbang": 5,
    "Padat": None,   # tanpa batas — sebanyak yang muat dalam jam operasional
}

# untuk hitung Top-K otomatis: berapa stop/hari yang diasumsikan tiap gaya.
# Padat pakai angka generous (8) karena "tanpa batas" tetap butuh angka utk rekomendasi.
TRAVEL_STYLE_STOPS_FOR_TOPK: dict[str, int] = {
    "Santai": 3,
    "Seimbang": 5,
    "Padat": 8,
}
# buffer: rekomendasikan sedikit lebih banyak dari kebutuhan agar ada pilihan cadangan
TOPK_BUFFER: float = 1.4
TOPK_MIN: int = 5
# nb12 (partisi) mulai tersedak pada Top-K >= 50 (terverifikasi). Cap aman di 40.
TOPK_MAX: int = 40


def compute_topk(days: int, travel_style: str) -> int:
    """Hitung Top-K otomatis dari hari × gaya (user tak perlu pilih manual).

    Contoh: 5 hari Seimbang = 5×5×1.4 = 35 rekomendasi (cukup + cadangan).
    Ini menyelesaikan cacat "Top-K total membuat trip panjang encer".
    """
    per_day = TRAVEL_STYLE_STOPS_FOR_TOPK.get(travel_style, 5)
    raw = int(round(days * per_day * TOPK_BUFFER))
    return max(TOPK_MIN, min(raw, TOPK_MAX))

# ---------------------------------------------------------------- artifact paths
# Root data dir — override via env DEL_DATA_DIR bila struktur folder berbeda.
DATA_DIR: Path = Path(os.environ.get("DEL_DATA_DIR", "../data")).resolve()
DIR_ENTITY: Path = DATA_DIR / "features" / "entity"
DIR_PAIR: Path = DATA_DIR / "features" / "pair"
DIR_ROUTE: Path = DATA_DIR / "features" / "route"
DIR_GRAPH: Path = DATA_DIR / "features" / "graph"

PROFILE_PATH: Path = DIR_ENTITY / "destination_profile.parquet"
ENTITY_CORE_PATH: Path = DIR_ENTITY / "entity_core.parquet"
MATRIX_PATH: Path = DIR_PAIR / "travel_matrix.parquet"
ORIGIN_LEGS_PATH: Path = DIR_ROUTE / "origin_legs.parquet"
NODE_REGISTRY_PATH: Path = DIR_GRAPH / "node_registry.parquet"
FERRY_EDGES_PATH: Path = DIR_GRAPH / "ferry_edges.parquet"
FERRY_PATHS_PATH: Path = DIR_PAIR / "travel_paths_ferry.parquet"


def artifacts_available() -> bool:
    """True bila artifact inti pipeline ada di disk (menentukan mode nyata vs dummy)."""
    return PROFILE_PATH.exists() and MATRIX_PATH.exists()

# gerbang default bila user tak pilih & tak terdeteksi dari prompt
DEFAULT_GATEWAY_KEY: str = "parapat"

# batas jarak wisata dari base camp (km) — default 40, user bisa ubah. Tekan ongkos transport.
MAX_KM_FROM_BASECAMP: float = 30.0
