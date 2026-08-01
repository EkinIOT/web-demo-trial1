"""components/_compat.py — kompatibilitas lintas-versi Streamlit.

Streamlit >=1.40 mengganti use_container_width dengan width='stretch'.
Helper ini memilih argumen yang benar sesuai versi terpasang, agar dashboard
jalan baik di Streamlit lama maupun baru tanpa error/peringatan.
"""
from __future__ import annotations

import streamlit as st

# apakah versi ini sudah pakai API width baru?
_V = tuple(int(x) for x in st.__version__.split(".")[:2])
_USE_WIDTH = _V >= (1, 40)


def full_width() -> dict:
    """Kwargs 'lebar penuh' yang benar utk versi Streamlit terpasang."""
    return {"width": "stretch"} if _USE_WIDTH else {"use_container_width": True}
